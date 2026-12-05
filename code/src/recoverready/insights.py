"""Research-derived checks that explain a plan without changing which point or target is chosen."""

from datetime import timedelta
from hashlib import sha256
from math import ceil, erfc, sqrt
import json
from statistics import median

from .schedule import (
    PROCESSING_BYTES_PER_SECOND, RETRIEVAL_SECONDS, TRANSFER_EFFICIENCY, VALIDATION_SECONDS, transfer_seconds,
)

DATABASE_PLATFORMS = ("Oracle", "PostgreSQL", "SQL Server", "SQLite", "MySQL", "MongoDB")
# Configurable model assumption for Bruneau criticality-weighted resilience curves (not a paper constant).
TIER_WEIGHTS = {1: 3, 2: 2, 3: 1}
# Blockers an operator can fix without relaxing a trust or isolation rule.
FIXABLE = (
    "SOURCE_NETWORK_DOWN", "SOURCE_CREDENTIAL_UNAVAILABLE", "SOURCE_STORAGE_UNAVAILABLE", "KEY_SERVICE_UNAVAILABLE",
    "NETWORK_DOWN", "CREDENTIAL_UNAVAILABLE", "DNS_UNAVAILABLE", "HOST_UNREACHABLE", "COMPUTE_UNAVAILABLE",
    "STORAGE_UNAVAILABLE", "IMAGE_REGISTRY_UNAVAILABLE", "CAPACITY_SHORT", "HOST_CAPACITY_SHORT",
)
# A newer copy rejected only for these could qualify once someone verifies it.
VERIFIABLE = {
    "INTEGRITY_UNKNOWN", "SCAN_UNKNOWN", "CHAIN_UNPROVEN", "NO_AVAILABLE_SOURCE", "SOURCE_SITE_OUTAGE",
    "SOURCE_NETWORK_DOWN", "SOURCE_CREDENTIAL_UNAVAILABLE", "SOURCE_STORAGE_UNAVAILABLE",
}
VALIDATION_PROFILES = {
    "database": ["row counts", "referential constraints", "deterministic business query", "transaction reconciliation"],
    "Kubernetes": ["manifests applied", "volumes mounted and hashed", "readiness probe", "synthetic request"],
    "VMware": ["boot order", "drivers and network mapping", "service health check"],
    "files": ["file inventory", "SHA-256 against an independent manifest", "content parse"],
}


def validation_profile(platform: str, application: str) -> list[str]:
    if "identity" in application.lower():
        return ["allowed sign-in succeeds", "denied sign-in is refused", "role mappings", "dependent service call"]
    if platform in DATABASE_PLATFORMS:
        return VALIDATION_PROFILES["database"]
    return VALIDATION_PROFILES.get(platform, VALIDATION_PROFILES["files"])


def protectability(platform: str) -> dict:
    """Whether a file-level tool such as restic can protect the platform on its own."""
    if platform in ("Linux", "Windows"):
        return {"method": "File-level backup", "file_tool_enough": True, "also_needs": "open-file consistency"}
    if platform in DATABASE_PLATFORMS or platform in ("SAP HANA", "Elasticsearch", "Hadoop", "Exchange", "SAP"):
        return {"method": "Application-consistent dump or native adapter", "file_tool_enough": False,
                "also_needs": "database-native backup, log chain and application checks"}
    if platform == "Kubernetes":
        return {"method": "Manifests plus persistent-volume data", "file_tool_enough": False,
                "also_needs": "volume snapshots, images, secrets and routes"}
    if platform == "VMware":
        return {"method": "VM image with virtual hardware", "file_tool_enough": False,
                "also_needs": "hypervisor integration, drivers and network mapping"}
    return {"method": "Unknown", "file_tool_enough": False, "also_needs": "a platform adapter"}


def full_backup_age(catalog, workload_id: str, point) -> dict | None:
    """Days between the point and the policy's last named full-backup day. No lineage is inferred from it."""
    job = catalog.jobs[point.job_id]
    policy = catalog.policies[job.policy_id]
    days = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
    name = policy.full_backup_day.strip().lower()
    if name not in days or point.backup_type == "Full":
        return None
    age = (point.created.weekday() - days.index(name)) % 7
    return {"policy_full_backup_day": policy.full_backup_day, "days_since_that_day": age,
            "note": "The data names a full-backup day but supplies no full copy or lineage."}


def protection_drift(catalog, workload, incident) -> dict:
    """Missed backup intervals before the incident, measured against the enabled policy."""
    policies = [p for p in catalog.policies.values() if p.workload_id == workload.id and p.enabled]
    if not policies:
        return {"state": "UNKNOWN", "reason": "No enabled backup policy is recorded."}
    interval = min(p.interval_hours for p in policies)
    jobs = [j for j in catalog.jobs.values() if j.workload_id == workload.id and j.end <= incident]
    good = max((j.end for j in jobs if j.status == "SUCCESS"), default=None)
    result = {
        "interval_hours": interval, "schedule_can_meet_rpo": interval * 60 <= workload.rpo_minutes,
        "worst_case_loss_min_if_one_backup_per_interval": round(interval * 60),
    }
    if good is None or interval <= 0:
        return result | {"state": "UNKNOWN", "reason": "No successful backup job is recorded before the incident."}
    age = (incident - good) / timedelta(hours=1)
    missed = int(age // interval)
    return result | {
        "state": "DRIFT" if missed else "ON_SCHEDULE",
        "hours_since_last_success": round(age, 2),
        "missed_intervals": missed,
        "unsuccessful_jobs_since": sum(1 for j in jobs if j.end > good and j.status != "SUCCESS"),
    }


def forecast_seconds(source, target, release: int, size: int) -> int | None:
    bandwidth = min(source.bandwidth_mbps, target.bandwidth_mbps)
    if bandwidth <= 0:
        return None
    processing = ceil(size / PROCESSING_BYTES_PER_SECOND)
    return release + RETRIEVAL_SECONDS + transfer_seconds(size, bandwidth) + processing + VALIDATION_SECONDS


def single_blocker(records, targets, release: int, size: int) -> dict | None:
    """The newest point/target pair held back by exactly one fixable condition, if any."""
    for record in records:  # newest first
        point_reasons = [r for r in record.reasons if r != "NO_AVAILABLE_SOURCE"]
        for option in record.targets:
            blockers = point_reasons + option.reasons
            if len(blockers) == 1 and blockers[0] in FIXABLE:
                source, target = targets[record.source_id], targets[option.target_id]
                return {
                    "code": blockers[0], "point_id": record.point_id, "target_id": option.target_id,
                    "estimate_if_fixed_s": forecast_seconds(source, target, release, size),
                    "basis": "Forecast only; excludes queueing. Nothing is scheduled until the condition is fixed.",
                }
    return None


def workload_insights(catalog, scenario, request, workload, result, records, pairs, targets, release) -> dict:
    points = {p.id: p for p in catalog.points_by_workload.get(workload.id, ())}
    by_point = {r.point_id: r for r in records}
    chosen = points.get(result.point_id)
    stored = chosen.stored_bytes if chosen else None
    info = {
        "protectability": protectability(workload.platform),
        "watermark_basis": "Recovery point creation time, used as a proxy: no data watermark is supplied.",
        "drift": protection_drift(catalog, workload, scenario.incident),
        "validation_profile": validation_profile(workload.platform, workload.application),
        "gates": {
            "before_restore": "PASSED" if chosen else "BLOCKED",
            "after_restore": "NOT_RUN",
        },
    }

    newest = next((p for p in catalog.points_by_workload.get(workload.id, ()) if p.created <= scenario.incident), None)
    if newest is not None and newest.id in by_point:
        reasons = by_point[newest.id].reasons
        newest_loss_s = ceil((scenario.incident - newest.created).total_seconds())
        extra_rpo_cost_s = (
            max(0, result.loss_s - newest_loss_s)
            if chosen is not None and result.loss_s is not None and newest.id != result.point_id
            else (0 if newest.id == result.point_id else None)
        )
        info["baseline_newest_first"] = {
            "point_id": newest.id,
            "passes_trust_checks": not reasons,
            "reasons": reasons,
            "same_as_selected": newest.id == result.point_id,
            "newest_loss_s": newest_loss_s,
            "extra_rpo_cost_s": extra_rpo_cost_s,
            "note": (
                f"Skipped {newest.id} (+{extra_rpo_cost_s} s RPO cost) to avoid restoring an unsafe or infeasible copy."
                if extra_rpo_cost_s and extra_rpo_cost_s > 0 else None
            ),
        }

    alternatives, seen = [], {(result.point_id, result.target_id)}
    same_point_added = 0
    for pair in sorted(pairs, key=lambda item: item[:6]):
        *_, point, choice = pair
        pair_key = (point.id, choice.target_id)
        if pair_key in seen:
            continue
        if point.id == result.point_id:
            if same_point_added >= 1:
                continue
            same_point_added += 1
        seen.add(pair_key)
        alt_loss = ceil((scenario.incident - point.created).total_seconds())
        alternatives.append({
            "point_id": point.id, "target_id": choice.target_id,
            "same_watermark": point.id == result.point_id,
            "loss_s": alt_loss, "completion_s": choice.end,
            "rpo_delta_s": None if result.loss_s is None else alt_loss - result.loss_s,
            "rto_delta_s": None if result.completion_s is None else choice.end - result.completion_s,
        })
        if len(alternatives) == 3:
            break
    info["alternatives"] = alternatives

    info["requires_verification"] = [
        {"point_id": record.point_id, "reasons": record.reasons}
        for record in records
        if record.reasons and set(record.reasons) <= VERIFIABLE
        and points[record.point_id].created <= scenario.incident
        and (chosen is None or points[record.point_id].created > chosen.created)
    ][:3]

    replicas = sum(
        1 for record in records
        if "NO_AVAILABLE_SOURCE" in record.reasons and points[record.point_id].replicated
        and all(r == "NO_AVAILABLE_SOURCE" or r.startswith("SOURCE_") for r in record.reasons)
    )
    if replicas:
        info["unlocated_replicas"] = {
            "points": replicas,
            "note": "Rejected only because the source is unavailable. The data marks them replicated but does "
                    "not say where the replica is, so they are not used. Locating a replica could change this plan.",
        }

    if chosen is None:
        blocker = single_blocker(records, targets, release, workload.size_bytes)
        if blocker:
            info["single_blocker"] = blocker
    else:
        info["volumes"] = {
            "logical_bytes_assumed_transferred": workload.size_bytes, "listed_point_bytes": stored,
            "estimate_if_only_point_bytes_move_s": forecast_seconds(
                targets[result.source_id], targets[result.target_id], release, stored) if stored else None,
            "note": "The data does not say how many bytes cross the route. The verdict uses the full logical size.",
        }
        chain = full_backup_age(catalog, workload.id, chosen)
        if chain:
            info["chain"] = chain
        sizes = [p.stored_bytes for p in points.values() if p.stored_bytes]
        if sizes and chosen.stored_bytes:
            ratio = chosen.stored_bytes / median(sizes)
            if ratio > 2 or ratio < 0.5:
                info["size_anomaly"] = {
                    "ratio_to_median": round(ratio, 2),
                    "note": "Advisory only. This does not change point trust.",
                }
        target = targets[result.target_id]
        ext = getattr(catalog, "extensions", None) or {}
        allowed_regions = ext.get("residency", {}).get(workload.id)
        if not workload.fixture:
            if allowed_regions:
                if target.region not in allowed_regions:
                    info["residency_warning"] = (
                        f"RESIDENCY POLICY VIOLATION: {workload.region} workload recovered in {target.region}, "
                        f"outside declared allowed_regions ({', '.join(allowed_regions)})."
                    )
            elif target.region != workload.region:
                info["residency_warning"] = (
                    f"Data from {workload.region} would be recovered in {target.region}. "
                    "No residency rule is supplied; confirm this is permitted."
                )
        degraded = [
            c for c in ext.get("degraded_components", ())
            if c.get("target_id") in (result.source_id, result.target_id)
        ]
        if degraded:
            info["degraded_components"] = degraded

    ext = getattr(catalog, "extensions", None) or {}
    if scenario.kind == "DATABASE_CORRUPTION" and workload.platform in DATABASE_PLATFORMS:
        chain_ext = ext.get("chains", {}).get(chosen.id) if chosen else None
        if chain_ext and chain_ext.get("base_point_id") and chain_ext.get("log_from") and chain_ext.get("log_to"):
            info["point_in_time"] = {
                "exact_point_in_time": "AVAILABLE",
                "base_point_id": chain_ext["base_point_id"],
                "log_window": {"from": chain_ext["log_from"], "to": chain_ext["log_to"]},
                "reason": (
                    f"Base backup {chain_ext['base_point_id']} and transaction log window "
                    f"{chain_ext['log_from']} to {chain_ext['log_to']} supplied in data/extensions/chains.csv."
                ),
            }
        else:
            info["point_in_time"] = {
                "exact_point_in_time": "UNAVAILABLE",
                "reason": "No base backup and transaction-log chain is supplied.",
                "fallback": "Whole recovery point, with its data-loss window" if chosen else None,
            }
        if not (request.overrides.incident and request.overrides.incident.corruption_time) and not scenario.compromise and not ext.get("incidents", {}).get(scenario.id, {}).get("corruption_time"):
            info["point_in_time"]["warning"] = (
                "No corruption time was given, so a point taken at the incident time may already contain the damage."
            )

    if workload.id in ext.get("transactions", {}):
        info["transaction_watermark"] = ext["transactions"][workload.id]

    deadline = request.overrides.deadlines.get(workload.id)
    if deadline is None and workload.id in ext.get("deadlines", {}):
        from .catalog import instant as parse_instant
        try:
            dl_utc = parse_instant(ext["deadlines"][workload.id])
            dl_min = round((dl_utc - scenario.incident).total_seconds() / 60)
            if dl_min > 0:
                deadline = dl_min
        except ValueError:
            pass
    if deadline is not None:
        met = None if result.completion_s is None else result.completion_s <= deadline * 60
        info["business_deadline"] = {"minutes": deadline, "met": met}
    if request.overrides.services.get("third_party") is False:
        info["business_readiness"] = "DEGRADED: an external provider is unavailable even if internal recovery succeeds."

    override = request.overrides.workloads.get(workload.id)
    info["sources"] = {
        "rpo_goal": "override" if override and override.rpo_minutes else "dataset",
        "rto_goal": "override" if override and override.rto_minutes else "dataset",
        "data_size": "fixture" if workload.fixture else "dataset",
        "target_capacity_and_bandwidth": "override" if result.target_id in request.overrides.targets else "dataset",
        "platform_compatibility": "assumption",
        "time_constants": "assumption",
    }
    return info


def failure_mode_checklist(results, scenario) -> list[dict]:
    """Chiu (arXiv:2605.16167) names nine recovery failure modes for manufacturing. A single-author preprint,
    used here as a review checklist, with what this simulator does and does not assess for each."""
    items = list(results.values())
    cycles = [r.workload_id for r in items if "DEPENDENCY_CYCLE" in r.reasons]
    unsafe_newest = sum(
        not r.insights.get("baseline_newest_first", {}).get("passes_trust_checks", True) for r in items)
    identity = [r for r in items if r.workload_id == "WL009"]
    rows = [
        ("FM01", "Dependency blindness", "ASSESSED",
         f"Prerequisites are ordered; cycle members: {', '.join(cycles) or 'none'}."),
        ("FM02", "Backup over-trust", "ASSESSED",
         f"Newest point fails trust checks for {unsafe_newest} workload(s); ranking never uses recency alone."),
        ("FM03", "Identity trust collapse", "PARTLY_ASSESSED",
         ("Identity is scheduled before its consumers. " if identity else "Identity is not in this plan. ")
         + "Credential and account trust are not verified."),
        ("FM04", "No proof of recovery", "PARTLY_ASSESSED",
         "Evidence and validation profiles are listed; only the synthetic fixtures are actually validated."),
        ("FM05", "Unsafe reconnection", "NOT_ASSESSED", "Use the reintegration gates in the runbook."),
        ("FM06", "Segmentation assumption failure", "NOT_ASSESSED",
         "Isolation is a declared attribute; no network path is probed."),
        ("FM07", "Capability mismatch", "PARTLY_ASSESSED", "See minimum viable mission results in the comparison."),
        ("FM08", "Degraded mode unmanaged", "NOT_ASSESSED", "No manual-operation limits are modelled."),
        ("FM09", "Supplier dependency failure", "PARTLY_ASSESSED",
         "An external-provider outage marks business readiness as degraded."),
    ]
    return [{"id": i, "name": n, "coverage": c, "finding": f} for i, n, c, f in rows]


def pert_rto_risk(item) -> dict | None:
    """Analytical PERT 3-point RTO breach probability P(T > RTO) = 0.5 * erfc(Z / sqrt(2)).

    Uses configurable phase uncertainty bands (variable phases [0.85x, 1.35x]; operational phases [0.90x, 1.25x]),
    explicitly labelled as model assumptions. Deterministic and stdlib-only.
    """
    if item.completion_s is None or item.phases is None:
        return None
    phases = item.phases.model_dump()
    variable = ("dependency_wait", "queue", "transfer")
    mu, var = 0.0, 0.0
    for name, m in phases.items():
        if m <= 0:
            continue
        low, high = (0.85, 1.35) if name in variable else (0.90, 1.25)
        o_val, p_val = m * low, m * high
        mu += (o_val + 4.0 * m + p_val) / 6.0
        var += ((p_val - o_val) / 6.0) ** 2
    sigma = sqrt(var)
    if sigma > 0:
        z = (item.rto_goal_s - mu) / sigma
        p_breach = 0.5 * erfc(z / sqrt(2.0))
    else:
        z = None
        p_breach = 1.0 if mu > item.rto_goal_s else 0.0
    headroom = item.rto_goal_s - item.completion_s
    margin_pct = round(100.0 * headroom / item.rto_goal_s, 1) if item.rto_goal_s > 0 else None
    return {
        "expected_s": round(mu, 1),
        "stddev_s": round(sigma, 1),
        "z_score": round(z, 3) if z is not None else None,
        "rto_breach_probability": round(max(0.0, min(1.0, p_breach)), 4),
        "rto_headroom_s": headroom,
        "rpo_headroom_s": None if item.loss_s is None else item.rpo_goal_s - item.loss_s,
        "rto_margin_pct": margin_pct,
        "uncertainty_assumption": (
            "PERT 3-point bands: variable phases (dependency_wait, queue, transfer) [0.85x, 1.35x]; "
            "operational phases (retrieval, processing, validation) [0.90x, 1.25x] (model assumption)."
        ),
    }


def _min_bw_for_budget(transfer_bytes: int, budget_s: int, locality_factor: float) -> float | None:
    """Exact ceiling Mbps (0.1 Mbps step) verified directly against schedule.transfer_seconds()."""
    if budget_s <= 0:
        return None
    denom_scale = 1_000_000.0 * TRANSFER_EFFICIENCY * locality_factor
    raw = (8.0 * transfer_bytes) / (budget_s * denom_scale)
    bw = max(0.1, ceil(raw * 10.0) / 10.0)
    while transfer_seconds(transfer_bytes, bw, locality_factor) > budget_s:
        bw = round(bw + 0.1, 1)
    return bw


def minimal_recourse(item, locality_factor: float = 1.0) -> dict | None:
    """Closed-form counterfactual recourse (Wachter et al. 2017): exact ceiling effective bandwidth needed
    to meet nominal RTO (AT_RISK) and clean MET (upper sensitivity <= RTO), verified via transfer_seconds()."""
    if item.completion_s is None or item.phases is None or not item.transfer_bytes:
        return None
    non_transfer = item.completion_s - item.phases.transfer
    nominal_budget = item.rto_goal_s - non_transfer
    met_goal = (4 * item.rto_goal_s) // 5  # exact integer threshold so (5 * end + 3) // 4 <= rto_goal_s
    met_budget = met_goal - non_transfer

    min_bw_nominal = _min_bw_for_budget(item.transfer_bytes, nominal_budget, locality_factor)
    min_bw_met = _min_bw_for_budget(item.transfer_bytes, met_budget, locality_factor)
    current_bw = item.bandwidth_mbps or 0.0

    if min_bw_met is None:
        excess = non_transfer - met_goal
        if min_bw_nominal is not None:
            summary = (
                f"Increase effective route bandwidth to at least {min_bw_nominal} Mbps to meet nominal RTO "
                f"(AT_RISK); reaching clean MET (upper <= RTO) requires reducing non-transfer phases "
                f"({non_transfer} s) by at least {excess} s."
            )
        else:
            summary = (
                f"No bandwidth increase alone can meet RTO: non-transfer phases ({non_transfer} s) already "
                f"exceed the {item.rto_goal_s} s RTO by {non_transfer - item.rto_goal_s} s; "
                "reduce dependency wait or queueing first."
            )
        return {
            "target_status": "MET",
            "solvable_by_bandwidth_alone": False,
            "min_bandwidth_mbps_for_nominal_rto": min_bw_nominal,
            "min_bandwidth_mbps_for_rto": None,
            "bandwidth_delta_mbps": None,
            "excess_non_transfer_s": max(0, excess),
            "summary": summary,
        }

    delta_met = round(min_bw_met - current_bw, 1)
    if item.rto_status in ("FAILED", "AT_RISK"):
        extra_nom = (
            f" ({min_bw_nominal} Mbps meets nominal RTO as AT_RISK)"
            if min_bw_nominal is not None and item.rto_status == "FAILED" else ""
        )
        action = (
            f"Increase effective route bandwidth by at least +{max(0.1, delta_met):.1f} Mbps "
            f"(from {current_bw} to {min_bw_met} Mbps) to reach MET{extra_nom}."
        )
    else:
        action = (
            f"RTO met with {round(current_bw - min_bw_met, 1)} Mbps clean-MET bandwidth headroom "
            f"(minimum for MET: {min_bw_met} Mbps; nominal RTO: {min_bw_nominal} Mbps)."
        )
    return {
        "target_status": "MET",
        "solvable_by_bandwidth_alone": True,
        "min_bandwidth_mbps_for_nominal_rto": min_bw_nominal,
        "min_bandwidth_mbps_for_rto": min_bw_met,
        "bandwidth_delta_mbps": delta_met,
        "excess_non_transfer_s": 0,
        "summary": action,
    }


def queued_behind(workload_id: str, result, reservations) -> list[str]:
    """Scheduled workloads holding a shared source or target while this job waited in queue."""
    if not result.phases or not result.phases.queue or workload_id not in reservations:
        return []
    mine = reservations[workload_id]
    queue_start = mine.start - result.phases.queue
    return sorted(
        key for key, other in reservations.items()
        if key != workload_id
        and {other.source_id, other.target_id} & {mine.source_id, mine.target_id}
        and other.start < mine.start and other.end > queue_start
    )


def cpm_slack(results, graph, reservations) -> dict[str, dict]:
    """CPM backward-pass float/slack across scheduled workloads along DAG dependency edges only."""
    if not reservations:
        return {}
    makespan = max(res.end for res in reservations.values())
    children: dict[str, list[str]] = {key: [] for key in reservations}
    for key, deps in graph.items():
        if key not in reservations:
            continue
        for dep in deps:
            if dep in reservations:
                children[dep].append(key)
    order = sorted(reservations.keys(), key=lambda k: (-results[k].wave, -reservations[k].end, k))
    slack: dict[str, dict] = {}
    for key in order:
        res = reservations[key]
        kids = children[key]
        if not kids:
            free_float = max(0, makespan - res.end)
            total_float = free_float
        else:
            free_float = max(0, min(reservations[c].start - res.end for c in kids))
            total_float = max(0, min((reservations[c].start - res.end) + slack[c]["total_float_s"] for c in kids))
        slack[key] = {
            "free_float_s": free_float,
            "total_float_s": total_float,
            "on_critical_path": total_float == 0,
            "scope": "dependency_graph_only",
            "note": "Dependency-edge float only; excludes shared-slot resource chains.",
        }
    return slack


def resilience_curve(results, tiers: dict[str, int]) -> dict:
    """Bruneau et al. (2003) resilience trapezoid / cumulative resilience loss integral R_loss = integral(1 - Q(t)) dt.

    Uses criticality-weighted step availability Q(t) in [0, 1] over [0, T_max] with Tier-1=3, Tier-2=2, Tier-3=1
    (explicitly flagged as a configurable model assumption). Blocked workloads remain unrestored through T_max.
    """
    ordered = list(results.values())
    weights = {r.workload_id: TIER_WEIGHTS.get(tiers.get(r.workload_id, 3), 1) for r in ordered}
    total_weight = sum(weights.values())
    scheduled = sorted((r for r in ordered if r.completion_s is not None), key=lambda r: (r.completion_s, r.workload_id))
    blocked = [r for r in ordered if r.completion_s is None]
    horizon = max((r.completion_s for r in scheduled), default=0)

    curve = [{"time_s": 0, "availability": 0.0}]
    recovered_weight = 0
    time_to_50pct = None
    if total_weight > 0:
        grouped: dict[int, int] = {}
        for r in scheduled:
            grouped[r.completion_s] = grouped.get(r.completion_s, 0) + weights[r.workload_id]
        for timestamp in sorted(grouped):
            recovered_weight += grouped[timestamp]
            availability = round(recovered_weight / total_weight, 4)
            if timestamp == 0:
                curve[0]["availability"] = availability
            else:
                curve.append({"time_s": timestamp, "availability": availability})
            if time_to_50pct is None and recovered_weight / total_weight >= 0.5:
                time_to_50pct = timestamp

    final_availability = round(recovered_weight / total_weight, 4) if total_weight > 0 else 0.0
    if total_weight > 0 and horizon > 0:
        r_loss = (
            sum(weights[r.workload_id] * r.completion_s for r in scheduled)
            + sum(weights[r.workload_id] * horizon for r in blocked)
        ) / total_weight
        r_index = max(0.0, min(1.0, 1.0 - (r_loss / horizon)))
    else:
        r_loss = 0.0
        r_index = final_availability

    tier1 = [r for r in ordered if tiers.get(r.workload_id) == 1]
    tier1_complete = (
        max(r.completion_s for r in tier1)
        if tier1 and all(r.completion_s is not None for r in tier1)
        else None
    )
    return {
        "resilience_loss_s": round(r_loss, 1),
        "resilience_index": round(r_index, 4),
        "final_availability": final_availability,
        "horizon_s": horizon,
        "time_to_50pct_s": time_to_50pct,
        "time_to_tier1_complete_s": tier1_complete,
        "tier_weights_assumption": {"tier_1": TIER_WEIGHTS[1], "tier_2": TIER_WEIGHTS[2], "tier_3": TIER_WEIGHTS[3]},
        "curve": curve,
        "basis": (
            "Bruneau et al. (2003) cumulative resilience loss integral R_loss = integral_0^T (1 - Q(t)) dt "
            "using configurable tier weights (Tier-1=3, Tier-2=2, Tier-3=1; model assumption). "
            "Use absolute resilience_loss_s (lower is better) when comparing across plans; "
            "resilience_index is normalized to this run's own horizon_s."
        ),
    }


def run_analysis(results, graph, reservations, effective_inputs, model_version, scenario, tiers) -> dict:
    ordered = list(results.values())
    scheduled = [r for r in ordered if r.completion_s is not None]
    longest: dict[str, int] = {}

    def path(key):
        if key not in longest:
            item = results[key]
            own = 0 if key not in reservations else reservations[key].end - reservations[key].start
            longest[key] = own + max((path(dep) for dep in graph[key] if dep in reservations), default=0)
        return longest[key]

    baseline = [r.insights["baseline_newest_first"] for r in ordered if "baseline_newest_first" in r.insights]
    rejected: dict[str, int] = {}
    for item in ordered:
        for record in item.decisions:
            for reason in record.reasons:
                rejected[reason] = rejected.get(reason, 0) + 1
    digest = sha256(json.dumps(effective_inputs, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    waves: dict[int, list[str]] = {}
    for key in reservations:
        waves.setdefault(results[key].wave, []).append(key)
    cycle_members = sorted(r.workload_id for r in ordered if "DEPENDENCY_CYCLE" in r.reasons)
    timely = sum(r.status == "MET" for r in scheduled)
    slack = cpm_slack(results, graph, reservations)
    critical_nodes = sorted(key for key, info in slack.items() if info["on_critical_path"])
    return {
        "recovery_waves": [sorted(waves[number]) for number in sorted(waves)],
        "cycle_detected": bool(cycle_members), "cycle_members": cycle_members,
        "failure_modes": failure_mode_checklist(results, scenario),
        "policy_gaps": {
            "workloads_whose_schedule_cannot_meet_rpo": sorted(
                r.workload_id for r in ordered
                if r.insights.get("drift", {}).get("schedule_can_meet_rpo") is False),
        },
        "by_tier": {
            f"tier_{tier}": {
                "workloads": len(group), "objectives_met": sum(r.status == "MET" for r in group),
                "blocked": sum(r.status == "BLOCKED" for r in group),
            }
            for tier in sorted(set(tiers.values()))
            for group in [[r for r in ordered if tiers[r.workload_id] == tier]]
        },
        "measures": {
            "percent_objectives_met": round(100 * timely / len(ordered)) if ordered else 0,
            "workloads": len(ordered), "scheduled": len(scheduled),
            "rpo_met": sum(r.rpo_status == "MET" for r in scheduled),
            "rto_met": sum(r.rto_status == "MET" for r in scheduled),
            "both_met": sum(r.status == "MET" for r in scheduled),
        },
        "timing": {
            "sequential_s": sum(item.end - item.start for item in reservations.values()),
            "critical_path_s": max((path(key) for key in reservations), default=0),
            "critical_path_workloads": critical_nodes,
            "note": "Sequential adds every job; critical path ignores queueing for shared resources.",
        },
        "resilience_curve": resilience_curve(results, tiers),
        "baseline_newest_first": {
            "compared": len(baseline),
            "newest_point_fails_trust_checks": sum(not item["passes_trust_checks"] for item in baseline),
        },
        "guardrails": [
            {"check": "Production connection", "result": "NONE"},
            {"check": "Actual restore", "result": "NOT_PERFORMED"},
            {"check": "Trust and isolation rules", "result": "APPLIED"},
            {"check": "Points rejected, first 20 per workload", "result": rejected},
        ],
        "reproducibility": {
            "input_digest": digest, "model_version": model_version,
            "retrieval_s": RETRIEVAL_SECONDS, "validation_s": VALIDATION_SECONDS,
            "processing_bytes_per_s": PROCESSING_BYTES_PER_SECOND, "transfer_efficiency": TRANSFER_EFFICIENCY,
        },
    }
