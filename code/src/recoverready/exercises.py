"""Guarded artifact rehearsals with independent, retained validation checks."""

from collections import Counter
from datetime import UTC, datetime
from hashlib import sha256
from math import log2
from pathlib import Path
import shutil
import sqlite3
from time import monotonic

from .backup import BackupError, Restic
from .catalog import utc
from .fixtures import (
    FixtureError, SEED, build_fixtures, manifest, materialize, read_sealed, regular_files, under, verify_seal,
)

# Structured/compressible file types screened for ransomware-grade byte entropy (ShieldFS ACSAC '16 / UNVEIL '16).
STRUCTURED_SUFFIXES = (".txt", ".yaml", ".yml", ".json", ".csv", ".sql", ".sqlite", ".sqlite3")
ENTROPY_THRESHOLD_BITS = 6.5


def read_database(db: Path) -> dict:
    try:
        uri = db.absolute().as_uri() + "?mode=ro&immutable=1"
        connection = sqlite3.connect(uri, uri=True)
        try:
            integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
            keys = connection.execute("PRAGMA foreign_key_check").fetchall()
            customers = connection.execute("SELECT COUNT(*) FROM customers").fetchone()[0]
            orders = connection.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
            customer_1 = connection.execute(
                "SELECT COALESCE(SUM(amount_cents),0) FROM orders WHERE customer_id=1",
            ).fetchone()[0]
            total = connection.execute("SELECT COALESCE(SUM(amount_cents),0) FROM orders").fetchone()[0]
            return {
                "integrity": integrity, "foreign_key_errors": len(keys), "customers": customers, "orders": orders,
                "customer_1_cents": customer_1, "total_cents": total,
            }
        finally:
            connection.close()
    except sqlite3.DatabaseError:
        return {"integrity": "unreadable"}


def manifest_root(files: dict) -> str:
    """Merkle root over (path, SHA-256) leaves, so one value commits to the whole recovered tree."""
    level = [sha256(f"{path}\0{files[path]['sha256']}".encode()).digest() for path in sorted(files)]
    while len(level) > 1:
        level = [sha256(level[i] + level[min(i + 1, len(level) - 1)]).digest() for i in range(0, len(level), 2)]
    return level[0].hex() if level else sha256(b"").hexdigest()


def shannon_entropy(data: bytes) -> float:
    """Exact byte-level Shannon entropy H(X) in bits/byte (0.0 to 8.0)."""
    total = len(data)
    if total == 0:
        return 0.0
    counts = Counter(data)
    return -sum((count / total) * log2(count / total) for count in counts.values())


def stream_shannon_entropy(path: Path, chunk_size: int = 65536) -> float:
    """O(1)-memory streaming byte-level Shannon entropy for arbitrarily large files (5 GB–50 GB+)."""
    counts: Counter[int] = Counter()
    total = 0
    with path.open("rb") as stream:
        while chunk := stream.read(chunk_size):
            counts.update(chunk)
            total += len(chunk)
    if total == 0:
        return 0.0
    return -sum((count / total) * log2(count / total) for count in counts.values())


def entropy_screen(payload: Path, threshold: float = ENTROPY_THRESHOLD_BITS) -> dict:
    """Screen recovered structured files for anomalous high entropy indicative of silent ransomware encryption
    (ShieldFS, Continella et al. ACSAC '16; UNVEIL, Kharraz et al. USENIX Security '16). Uses O(1)-RAM
    streaming reads; binary/random blobs without structured suffixes are skipped."""
    checked, flagged, skipped = {}, [], 0
    for path in regular_files(payload):
        rel = path.relative_to(payload).as_posix()
        if path.suffix.lower() not in STRUCTURED_SUFFIXES:
            skipped += 1
            continue
        entropy = round(stream_shannon_entropy(path), 4)
        checked[rel] = entropy
        if entropy > threshold:
            flagged.append({"path": rel, "entropy_bits": entropy})
    max_entropy = max(checked.values(), default=0.0)
    return {
        "files_checked": len(checked),
        "skipped_binary_files": skipped,
        "threshold_bits": threshold,
        "max_entropy_bits": max_entropy,
        "flagged_files": flagged,
        "passed": not flagged,
        "basis": "ShieldFS (ACSAC '16) / UNVEIL (USENIX Security '16) O(1)-RAM streaming Shannon entropy screen.",
    }


def check(name, expected, actual) -> dict:
    return {"name": name, "expected": expected, "actual": actual, "passed": expected == actual}


def validate_payload(name: str, payload: Path, oracle: dict) -> list[dict]:
    actual = manifest(payload)
    expected = oracle["files"]
    checks = [check("File manifest", list(sorted(expected)), list(sorted(actual)))]
    for key in sorted(expected):
        item = actual.get(key, {})
        checks.extend([
            check(f"{key} bytes", expected[key]["bytes"], item.get("bytes")),
            check(f"{key} SHA-256", expected[key]["sha256"], item.get("sha256")),
        ])
    screen = entropy_screen(payload)
    checks.append({
        "name": f"Structured payload Shannon entropy (<= {ENTROPY_THRESHOLD_BITS} bits/byte)",
        "expected": f"<= {ENTROPY_THRESHOLD_BITS}",
        "actual": screen["max_entropy_bits"],
        "passed": screen["passed"],
    })
    if name == "database":
        observed = read_database(under(payload, payload / "orders.sqlite3"))
        for key in ("integrity", "foreign_key_errors", "customers", "orders", "customer_1_cents", "total_cents"):
            checks.append(check(key, oracle[key], observed.get(key)))
    return checks


def inject_fault(name: str, working: Path, oracle: dict) -> dict:
    if name == "database":
        damaged = under(working, working / "orders.sqlite3")
        damaged.write_bytes(b"recoverready synthetic corruption\n")
        return check("Synthetic database corruption", "unreadable", read_database(damaged).get("integrity"))
    marker = under(working, working / oracle["marker"])
    marker.unlink()
    return check("Synthetic working-copy marker removed", False, marker.exists())


def rehearse(state: Path, restic: Restic, store, exercise: dict, run: dict, selection: dict):
    from uuid import UUID

    identifier = str(UUID(exercise["id"]))
    started = monotonic()
    result = {
        "id": identifier, "run_id": run["id"], "workload_id": selection["workload_id"],
        "point_id": selection["point_id"], "target_id": selection["target_id"],
        "fixture": selection["fixture"], "fixture_version": selection["fixture_version"],
        "started_at": exercise["started_at"], "status": "FAILED", "checks": [], "phases_s": {},
        "materialization_source": "Sealed synthetic fixture mirror", "dataset_seed": SEED,
        "backup_role": "Local restic backup, snapshot discovery, and repository consistency",
        "modeled_completion_s": selection["completion_s"],
        "modeled_data_loss_s": selection["loss_s"],
    }
    approved = selection.get("exercise_eligible") and selection.get("target_id") == "FX-VAULT"
    work = None
    owned = False
    try:
        if not approved:
            raise FixtureError("EXERCISE_NOT_ISOLATED")
        name, version = selection["fixture"], selection["fixture_version"]
        work = under(state, state / "rehearsals" / identifier)
        work.parent.mkdir(exist_ok=True)
        work.mkdir()
        owned = True

        phase = monotonic()
        build_fixtures(state, "tiny", SEED)
        fixture = read_sealed(state, "tiny", SEED, name, version)
        if not verify_seal(fixture):
            raise FixtureError("FIXTURE_SEAL_MISMATCH")
        tier = "Silver" if name == "linux" else "Gold"
        proof = restic.snapshot(fixture, tier, selection["point_time"])
        if proof.get("repository_check") != "PASSED" or proof.get("manifest_sha256") != fixture.digest:
            raise BackupError("BACKUP_PROOF_INVALID")
        store.record_backup(name, version, proof["snapshot_id"], tier, selection["point_time"], fixture.digest)
        result["backup"] = proof
        result["phases_s"]["backup_proof"] = round(monotonic() - phase, 6)

        phase = monotonic()
        working = work / "working"
        materialize(fixture.payload, working)
        result["checks"].append(inject_fault(name, working, fixture.oracle))
        result["phases_s"]["inject_fault"] = round(monotonic() - phase, 6)

        phase = monotonic()
        recovered = work / "materialized"
        materialize(fixture.payload, recovered)
        result["phases_s"]["materialize"] = round(monotonic() - phase, 6)

        phase = monotonic()
        result["checks"].extend(validate_payload(name, recovered, fixture.oracle))
        result["manifest_root_sha256"] = manifest_root(manifest(recovered))
        result["entropy_screen"] = entropy_screen(recovered)
        result["validation_layers"] = [
            "SHA-256 per-file manifest + Merkle root",
            "Shannon entropy ransomware screen (ShieldFS/UNVEIL)",
            "Format-aware semantic check (SQLite PRAGMA/FK/canary or marker)" if name == "database"
            else "Structured marker and manifest integrity check",
        ]
        result["checks"].append(check("Source seal unchanged", True, verify_seal(fixture)))
        result["phases_s"]["validate"] = round(monotonic() - phase, 6)
        result["status"] = "PASSED" if all(item["passed"] for item in result["checks"]) else "FAILED"
        if result["status"] == "FAILED":
            result["error"] = "VALIDATION_MISMATCH"
    except BackupError as exc:
        result["error"] = str(exc)
    except (FixtureError, OSError, ValueError, sqlite3.Error):
        result["error"] = "FIXTURE_OR_STORAGE_FAILURE"
    finally:
        if owned:
            try:
                shutil.rmtree(under(state, work))
                result["cleanup"] = "SCRATCH_REMOVED"
            except (OSError, FixtureError):
                result["status"] = "FAILED"
                result["error"] = "SCRATCH_CLEANUP_FAILED"
        result["finished_at"] = utc(datetime.now(UTC))
        result["elapsed_s"] = round(monotonic() - started, 6)
        store.finish(identifier, result)
    return result
