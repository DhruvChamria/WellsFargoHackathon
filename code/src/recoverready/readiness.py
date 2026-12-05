"""Portfolio recovery readiness between incidents, from catalog evidence and retained rehearsals."""

from datetime import UTC, datetime, timedelta

from .catalog import Catalog, instant, utc
from .engine import assess_point, point_state
from .insights import protection_drift, protectability
from .models import Scenario


REHEARSAL_VALID_DAYS = 30


def confidence(rehearsed: str | None, now: datetime) -> str:
    """A passed rehearsal ages: after the validity window it no longer demonstrates anything current."""
    if rehearsed is None:
        return "NOT_DEMONSTRATED"
    return "DEMONSTRATED" if now - instant(rehearsed) <= timedelta(days=REHEARSAL_VALID_DAYS) else "STALE"


def portfolio(catalog: Catalog, rehearsals: dict[str, str], now: datetime | None = None) -> dict:
    """`rehearsals` maps a fixture workload ID to the finish time of its last passed rehearsal."""
    as_of = max(item.incident for item in catalog.scenarios.values() if not item.id.startswith("FX-"))
    neutral = Scenario("READINESS", "Readiness review", "", "REVIEW", as_of, ())
    rows = []
    for key, workload in sorted(catalog.workloads.items()):
        if workload.fixture is None and key.startswith("FX-"):
            continue
        states: dict[str, int] = {}
        trusted, isolated, chain = None, False, False
        for point in catalog.points_by_workload.get(key, ()):
            source = catalog.targets[catalog.jobs[point.job_id].source_id]
            reasons = assess_point(catalog, point, source, neutral, False)
            state = point_state(point, reasons)
            states[state] = states.get(state, 0) + 1
            chain = chain or point.complete
            if state == "TRUSTED":
                trusted = trusted or point
                isolated = isolated or (point.isolated_copy and point.immutable)
        age = None if trusted is None else (as_of - trusted.created) / timedelta(minutes=1)
        rehearsed = rehearsals.get(key)
        gaps = [text for text, present in (
            ("No trusted recovery point", trusted is None),
            ("Newest trusted point is older than the RPO", age is not None and age > workload.rpo_minutes),
            ("No trusted copy flagged immutable and isolated", not isolated),
            ("Backup chain is not evidenced", not chain),
            ("No passed rehearsal is recorded", rehearsed is None),
        ) if present]
        rows.append({
            "workload_id": key, "name": workload.name, "criticality": workload.priority, "platform": workload.platform,
            "point_states": states, "newest_trusted_point": None if trusted is None else trusted.id,
            "newest_trusted_age_min": None if age is None else round(age), "rpo_min": workload.rpo_minutes,
            "has_isolated_immutable_copy": isolated, "chain_evidenced": chain, "last_passed_rehearsal": rehearsed,
            "drift": protection_drift(catalog, workload, as_of), "protectability": protectability(workload.platform),
            "confidence": confidence(rehearsed, now or datetime.now(UTC)), "gaps": gaps,
            "fixture": key.startswith("FX-"),
        })

    def share(test, subset):
        return round(100 * sum(map(test, subset)) / len(subset)) if subset else 0

    rows.sort(key=lambda row: (row["fixture"], row["workload_id"]))
    estate = [row for row in rows if not row["fixture"]]
    critical = [row for row in estate if row["criticality"] == 1]
    by_tier = {}
    for tier in sorted({row["criticality"] for row in estate}):
        group = [row for row in estate if row["criticality"] == tier]
        by_tier[f"tier_{tier}"] = {
            "workloads": len(group),
            "within_rpo_pct": share(
                lambda r: r["newest_trusted_age_min"] is not None and r["newest_trusted_age_min"] <= r["rpo_min"],
                group,
            ),
            "isolated_immutable_pct": share(lambda r: r["has_isolated_immutable_copy"], group),
            "chain_evidenced_pct": share(lambda r: r["chain_evidenced"], group),
            "demonstrated": sum(r["confidence"] == "DEMONSTRATED" for r in group),
            "stale": sum(r["confidence"] == "STALE" for r in group),
            "not_demonstrated": sum(r["confidence"] == "NOT_DEMONSTRATED" for r in group),
            "rehearsed_pct": share(lambda r: r["confidence"] == "DEMONSTRATED", group),
            "readiness_pct": share(
                lambda r: (
                    r["newest_trusted_age_min"] is not None
                    and r["newest_trusted_age_min"] <= r["rpo_min"]
                    and r["confidence"] == "DEMONSTRATED"
                ),
                group,
            ),
        }
    return {
        "as_of": utc(as_of),
        "summary": {
            "workloads": len(estate), "tier_1": len(critical),
            "tier_1_with_flagged_isolated_immutable_copy_pct": share(lambda r: r["has_isolated_immutable_copy"], critical),
            "with_trusted_point_within_rpo_pct": share(
                lambda r: r["newest_trusted_age_min"] is not None and r["newest_trusted_age_min"] <= r["rpo_min"], estate),
            "with_evidenced_chain_pct": share(lambda r: r["chain_evidenced"], estate),
            "fixtures_with_current_rehearsal": sum(r["confidence"] == "DEMONSTRATED" for r in rows if r["fixture"]),
            "behind_schedule": sum(r["drift"].get("state") == "DRIFT" for r in estate),
        },
        "by_tier": by_tier,
        "workloads": rows,
        "note": "Catalog evidence only. These indicators do not establish recoverability or compliance.",
    }
