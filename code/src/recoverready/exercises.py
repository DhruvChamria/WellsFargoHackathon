"""Guarded artifact rehearsals with independent, retained validation checks."""

from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
import shutil
import sqlite3
from time import monotonic

from .backup import BackupError, Restic
from .catalog import utc
from .fixtures import (
    FixtureError, SEED, build_fixtures, manifest, materialize, read_sealed, under, verify_seal,
)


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
