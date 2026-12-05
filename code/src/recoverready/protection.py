"""Run due protection windows for approved local synthetic fixtures."""

from datetime import UTC, datetime

from .backup import BackupError, Restic
from .catalog import Catalog, utc
from .fixtures import FixtureError, SEED, build_fixtures, owned_lock, read_sealed
from .store import Store


def timestamp(seconds: int) -> str:
    return utc(datetime.fromtimestamp(seconds, UTC))


def protection_status(store: Store, at: datetime) -> dict:
    seconds = int(at.timestamp())
    history = store.scheduled_backups_through(seconds)
    return {
        "as_of": utc(at),
        "recent_snapshots": [
            {
                **record["proof"],
                "policy_id": record["policy_id"],
                "retain_until": timestamp(record["retain_until"]),
                "retention_status": "expired" if seconds >= record["retain_until"] else "active",
            }
            for record in history
        ],
    }


def run_due(catalog: Catalog, store: Store, restic: Restic, at: datetime) -> dict:
    """Run at most the newest due window per policy and persist successes."""
    windows = []
    epoch = int(at.timestamp())
    fixtures_ready = False
    with owned_lock(restic.state, "protection"):
        for policy in sorted(catalog.policies.values(), key=lambda item: item.id):
            workload = catalog.workloads[policy.workload_id]
            if not workload.fixture or not policy.enabled:
                continue
            interval = int(policy.interval_hours * 3600)
            if interval <= 0 or policy.retention_days <= 0:
                raise FixtureError("Invalid interval or retention for an active fixture policy.")
            window = epoch - epoch % interval
            expire = window + policy.retention_days * 86400
            details = {
                "policy_id": policy.id, "tier": policy.name, "fixture": workload.fixture,
                "window": timestamp(window), "retain_until": timestamp(expire),
            }
            previous = store.latest_scheduled_window(policy.id)
            if previous is not None and previous >= window:
                reason = "already-recorded" if previous == window else "clock-behind"
                windows.append({**details, "action": reason})
                continue

            point = next(
                (
                    item for item in catalog.points_by_workload.get(workload.id, ())
                    if item.fixture_version is not None and item.complete
                    and item.integrity == "VERIFIED" and item.scan == "CLEAN"
                    and catalog.jobs[item.job_id].status == "SUCCESS"
                    and catalog.jobs[item.job_id].policy_id == policy.id
                ),
                None,
            )
            if point is None:
                raise FixtureError("An active protection policy has no approved synthetic fixture.")
            if not fixtures_ready:
                build_fixtures(restic.state, "tiny")
                fixtures_ready = True
            fixture = read_sealed(restic.state, "tiny", SEED, workload.fixture, point.fixture_version)
            instant = datetime.fromtimestamp(window, UTC)
            try:
                proof = restic.snapshot(fixture, policy.name, utc(instant), scheduled_at=instant)
            except (BackupError, FixtureError) as exc:
                windows.append({**details, "action": "failed", "reason": str(exc)})
                continue
            store.record_scheduled_backup(policy.id, window, expire, proof)
            windows.append({**details, "action": "backed-up", "snapshot_id": proof["snapshot_id"]})
    return {**protection_status(store, at), "windows": windows}
