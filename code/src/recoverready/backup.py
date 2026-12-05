"""Local restic integration with a fixed command and workspace boundary."""

from datetime import UTC, datetime
from pathlib import Path
import json
import os
import re
import secrets
import shutil
import subprocess
from time import monotonic

from .catalog import ROOT, utc
from .fixtures import SealedFixture, owned_lock, regular_files, under, verify_seal

SNAPSHOT_ID = re.compile(r"^[0-9a-f]{64}$")


class BackupError(RuntimeError):
    pass


def discover_restic() -> str | None:
    binary = shutil.which("restic")
    if binary:
        return str(Path(binary).absolute())
    portable = ROOT / ".recoverready-tools" / "restic_0.17.3_windows_amd64.exe"
    return str(portable) if portable.is_file() else None


class Restic:
    def __init__(self, state: Path, binary: str | None = None):
        self.state = state
        self.binary = binary or discover_restic()
        self.repository = under(state, state / "restic-repository")
        self.cache = under(state, state / "restic-cache")
        self.password = under(state, state / "restic-password")

    def _invoke(self, name: str, args: list[str], cwd: Path | None = None, timeout: int = 120) -> bytes:
        if name not in {"init", "backup", "snapshots", "check"}:
            raise BackupError("BACKUP_OPERATION_NOT_APPROVED")
        if not self.binary:
            raise BackupError("RESTIC_UNAVAILABLE")
        command = [
            self.binary, "--repo", str(self.repository), "--password-file", str(self.password),
            "--cache-dir", str(self.cache), name, *args,
        ]
        environment = {key: value for key, value in os.environ.items() if not key.upper().startswith("RESTIC_")}
        try:
            completed = subprocess.run(
                command, cwd=cwd, env=environment, capture_output=True, check=False, timeout=timeout,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise BackupError(f"RESTIC_{name.upper()}_UNAVAILABLE") from exc
        if completed.returncode != 0:
            raise BackupError(f"RESTIC_{name.upper()}_FAILED")
        return completed.stdout

    def ensure_initialized(self) -> None:
        self.cache.mkdir(exist_ok=True)
        if not self.password.exists():
            descriptor = os.open(self.password, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            with os.fdopen(descriptor, "w", encoding="ascii") as writer:
                writer.write(secrets.token_hex(32))
        if not under(self.repository, self.repository / "config").is_file():
            self._invoke("init", [])

    def snapshot(
        self, fixture: SealedFixture, tier: str, logical_time: str, *, scheduled_at: datetime | None = None,
    ) -> dict:
        if tier not in ("Gold", "Silver") or fixture.name not in ("linux", "database", "kubernetes"):
            raise BackupError("BACKUP_POLICY_NOT_APPROVED")
        under(self.state, fixture.payload)
        regular_files(fixture.payload)
        if not verify_seal(fixture):
            raise BackupError("FIXTURE_SEAL_MISMATCH")
        tags = {
            f"fixture={fixture.name}", f"version={fixture.version}", f"tier={tier}", f"oracle={fixture.digest}",
        }
        if scheduled_at is not None:
            tags.add(f"window={utc(scheduled_at)}")
        started = monotonic()
        with owned_lock(self.state, "restic"):
            self.ensure_initialized()
            snapshots = self._snapshots()
            reusable = [row for row in snapshots if tags == set(row.get("tags", []))]
            if reusable:
                snapshot = max(reusable, key=lambda row: (row.get("time", ""), row["id"]))
                reused = True
            else:
                args = ["--json"]
                for tag in sorted(tags):
                    args.extend(("--tag", tag))
                raw = self._invoke("backup", [*args, "payload"], fixture.root)
                try:
                    events = [json.loads(line) for line in raw.splitlines() if line.strip()]
                except ValueError as exc:
                    raise BackupError("RESTIC_BACKUP_INVALID_OUTPUT") from exc
                identifier = next((row.get("snapshot_id") for row in events if row.get("message_type") == "summary"), None)
                if not isinstance(identifier, str) or not re.fullmatch(r"[a-f0-9]{8,64}", identifier):
                    raise BackupError("RESTIC_BACKUP_NO_SNAPSHOT")
                snapshot = next((
                    row for row in self._snapshots()
                    if row["id"].startswith(identifier) and tags == set(row.get("tags", []))
                ), None)
                if snapshot is None:
                    raise BackupError("RESTIC_DISCOVERY_MISMATCH")
                reused = False
            self._invoke("check", ["--read-data"])
        return {
            "product": "restic", "snapshot_id": snapshot["id"], "reused": reused, "tier": tier,
            "fixture": fixture.name, "fixture_version": fixture.version, "manifest_sha256": fixture.digest,
            "logical_time": logical_time, "checked_at": utc(datetime.now(UTC)),
            "repository_check": "PASSED", "elapsed_s": round(monotonic() - started, 6),
        }

    def _snapshots(self) -> list[dict]:
        try:
            rows = json.loads(self._invoke("snapshots", ["--json"]) or b"[]") or []
            if not isinstance(rows, list) or any(
                not isinstance(row, dict) or not SNAPSHOT_ID.fullmatch(row.get("id", "")) for row in rows
            ):
                raise ValueError("invalid snapshot format")
        except (TypeError, ValueError) as exc:
            raise BackupError("RESTIC_DISCOVERY_INVALID_OUTPUT") from exc
        return rows
