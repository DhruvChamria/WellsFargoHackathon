from datetime import timedelta
from hashlib import sha256

from recoverready.backup import BackupError
from recoverready.catalog import instant, utc
from recoverready.fixtures import prepare_state
from recoverready.protection import protection_status, run_due
from recoverready.store import Store


class TestRepository:
    __test__ = False

    def __init__(self, state):
        self.state = state
        self.calls = []
        self.fail_first = set()

    def snapshot(self, fixture, tier, logical_time, *, scheduled_at=None):
        assert logical_time == utc(scheduled_at)
        if fixture.name in self.fail_first:
            self.fail_first.remove(fixture.name)
            raise BackupError("RESTIC_BACKUP_FAILED")
        self.calls.append((fixture.name, fixture.version, logical_time))
        identifier = sha256(repr(self.calls[-1]).encode()).hexdigest()
        return {
            "fixture": fixture.name, "fixture_version": fixture.version, "snapshot_id": identifier,
            "tier": tier, "logical_time": logical_time, "manifest_sha256": fixture.digest,
        }


def policy_state(catalog, tmp_path):
    state = prepare_state(tmp_path)
    store = Store(state / "recoverready.sqlite3")
    store.initialize(catalog.version)
    return store, TestRepository(state)


def test_gold_and_silver_use_different_windows_and_reject_duplicate_ticks(catalog, tmp_path):
    store, product = policy_state(catalog, tmp_path)
    at = instant("2026-12-05T11:14:59Z")
    first = run_due(catalog, store, product, at)
    assert set(product.calls) == {
        ("database", 1, "2026-12-05T11:00:00Z"),
        ("kubernetes", 2, "2026-12-05T11:00:00Z"),
        ("linux", 1, "2026-12-05T11:00:00Z"),
    }
    assert all(window["action"] == "backed-up" for window in first["windows"])

    next_at = at + timedelta(seconds=1)
    second = run_due(catalog, store, product, next_at)
    assert {row["fixture"]: row["action"] for row in second["windows"]} == {
        "database": "backed-up", "kubernetes": "backed-up", "linux": "already-recorded",
    }
    # A reopened store must not run any window a second time.
    reopened = Store(store.path)
    reopened.initialize(catalog.version)
    repeated = run_due(catalog, reopened, product, next_at)
    assert len(product.calls) == 5
    assert all(window["action"] == "already-recorded" for window in repeated["windows"])
    assert len(repeated["recent_snapshots"]) == 5


def test_retention_expires_at_exact_due_boundary_without_removing_evidence(catalog, tmp_path):
    store, product = policy_state(catalog, tmp_path)
    start = instant("2026-12-05T11:00:00Z")
    first = run_due(catalog, store, product, start)
    before = protection_status(store, start + timedelta(days=7, seconds=-1))
    boundary = protection_status(store, start + timedelta(days=7))
    later = protection_status(store, start + timedelta(days=30))
    assert all(row["retention_status"] == "active" for row in before["recent_snapshots"])
    assert {row["tier"]: row["retention_status"] for row in boundary["recent_snapshots"]} == {
        "Gold": "expired", "Silver": "active",
    }
    assert all(row["retention_status"] == "expired" for row in later["recent_snapshots"])
    assert {row["snapshot_id"] for row in later["recent_snapshots"]} == {
        row["snapshot_id"] for row in first["recent_snapshots"]
    }


def test_failed_policy_retries_without_repeating_successful_windows(catalog, tmp_path):
    store, product = policy_state(catalog, tmp_path)
    at = instant("2026-12-05T11:03:00Z")
    product.fail_first.add("database")
    first = run_due(catalog, store, product, at)
    assert {row["fixture"]: row["action"] for row in first["windows"]} == {
        "database": "failed", "kubernetes": "backed-up", "linux": "backed-up",
    }
    assert len(first["recent_snapshots"]) == 2
    repeated = run_due(catalog, store, product, at)
    assert len(repeated["recent_snapshots"]) == 3
    assert len(product.calls) == 3
