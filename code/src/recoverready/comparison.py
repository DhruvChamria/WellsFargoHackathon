"""Strategy comparison, minimum viable missions and what-would-help reruns. Planning only."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import os

from .catalog import Catalog
from .engine import assess_point, assess_target, build_plan, effective_targets, incident_cutoffs
from .insights import TIER_WEIGHTS
from .models import PlanRequest
from .schedule import Calendar, cycle_paths

# A mission is the narrow customer outcome to restore first (Minimum Viable Recovery, after Chiu 2026).
MISSIONS = {
    "Customer sign-in and balance lookup": "WL020",
    "Payment processing": "WL003",
    "Core ledger": "WL001",
    "Staff and service sign-in": "WL009",
}


def plan(catalog, request, **changes):
    return build_plan(catalog, request.model_copy(update=changes), "comparison")


def _safe_resilience_metrics(completions: dict[str, int | None], tiers: dict[str, int]) -> tuple[float | None, float | None]:
    """Compute Bruneau R_loss and resilience index counting only safe (trusted) recoveries."""
    if not completions:
        return None, None
    weights = {k: TIER_WEIGHTS.get(tiers.get(k, 3), 1) for k in completions}
    total_w = sum(weights.values())
    done = {k: v for k, v in completions.items() if v is not None}
    if not done or total_w == 0:
        return None, 0.0
    horizon = max(done.values())
    if horizon == 0:
        return 0.0, round(sum(weights[k] for k in done) / total_w, 4)
    r_loss = (
        sum(weights[k] * v for k, v in done.items())
        + sum(weights[k] * horizon for k, v in completions.items() if v is None)
    ) / total_w
    r_index = max(0.0, min(1.0, 1.0 - (r_loss / horizon)))
    return round(r_loss, 1), round(r_index, 4)


def naive(catalog: Catalog, request: PlanRequest, evidence, newest: bool, ordered_by_dependency: bool) -> dict:
    """A deliberately weaker planner over the same resources, for contrast. Never used for a real decision."""
    scenario = catalog.scenarios[request.scenario_id]
    targets = effective_targets(catalog, scenario, request)
    graph = {key: tuple(value) for key, value in evidence.public["effective_inputs"]["dependencies"].items()}
    calendar, finished, unsafe, violations, rpo_met, rto_met = Calendar(), {}, [], 0, 0, 0
    cutoffs = incident_cutoffs(scenario, request)
    key_service = request.overrides.services.get("key_service", "key_service" not in scenario.services_down)
    cyclic = set(cycle_paths(graph))
    priority = {key: catalog.workloads[key].priority for key in graph}
    pending = set(graph) - cyclic - set(evidence.public["effective_inputs"]["unavailable"])
    while pending:
        ready = [k for k in pending if all(d in finished or d not in pending for d in graph[k])] \
            if ordered_by_dependency else list(pending)
        key = min(ready or pending, key=lambda k: (priority[k], k))
        pending.remove(key)
        if ordered_by_dependency and any(dep not in finished for dep in graph[key]):
            continue
        workload = catalog.workloads[key]
        # Even a careless planner cannot read a copy that is unreachable, so those are never candidates.
        point, source, reasons = None, None, []
        for candidate in catalog.points_by_workload.get(key, ()):
            origin = targets[catalog.jobs[candidate.job_id].source_id]
            found = assess_point(
                catalog, candidate, origin, scenario, candidate.id in request.overrides.points,
                request.chain_assumption, cutoffs, key_service, request.policy.retention_boundary,
            )
            unreadable = {"NO_AVAILABLE_SOURCE", "KEY_SERVICE_UNAVAILABLE", "FUTURE_POINT", "JOB_NOT_SUCCESS"}
            if not unreadable & set(found) and (newest or not found):
                point, source, reasons = candidate, origin, found
                break
        if point is None:
            continue
        release = max((finished.get(d, 0) for d in graph[key]), default=0) if ordered_by_dependency else 0
        choices = []
        for target in targets.values():
            if not target.destinations or (target.kind == "Fixture Vault") != (scenario.target_kind == "Fixture Vault"):
                continue
            refused = assess_target(target, scenario, workload.platform, workload.size_bytes,
                                    calendar.used.get(target.id, 0), workload.validator)
            if not refused:
                if min(source.bandwidth_mbps, target.bandwidth_mbps) > 0:
                    choices.append(calendar.propose(source, target, release, workload.size_bytes, workload.size_bytes))
        if not choices:
            continue
        choice = min(choices, key=lambda c: (c.end, c.target_id))
        calendar.reserve(choice)
        finished[key] = choice.end
        if reasons:
            unsafe.append(key)
        base = next(w for w in evidence.public["workloads"] if w["workload_id"] == key)
        rpo_met += (scenario.incident - point.created).total_seconds() <= base["rpo_goal_s"] and not reasons
        rto_met += choice.end <= base["rto_goal_s"] and not reasons
    for key, end in finished.items():
        violations += any(finished.get(dep, float("inf")) > end for dep in graph[key] if dep in graph)
    unsafe_set = set(unsafe)
    tiers = {key: catalog.workloads[key].priority for key in graph}
    safe_completions = {key: (finished[key] if key in finished and key not in unsafe_set else None) for key in graph}
    r_loss, r_index = _safe_resilience_metrics(safe_completions, tiers)
    return {
        "scheduled": len(finished), "unsafe_points_used": sorted(unsafe), "dependency_violations": violations,
        "safe_rpo_met": rpo_met, "safe_rto_met": rto_met, "last_completion_s": max(finished.values(), default=None),
        "safe_resilience_loss_s": r_loss, "safe_resilience_index": r_index,
    }


def summarize(computed) -> dict:
    public = computed.public
    done = [w for w in public["workloads"] if w["completion_s"] is not None]
    rc = (public.get("analysis") or {}).get("resilience_curve") or {}
    return {
        "scheduled": len(done), "unsafe_points_used": [], "dependency_violations": 0,
        "safe_rpo_met": sum(w["rpo_status"] == "MET" for w in done),
        "safe_rto_met": sum(w["rto_status"] == "MET" for w in done),
        "last_completion_s": public["duration_bounds"]["nominal_s"],
        "safe_resilience_loss_s": rc.get("resilience_loss_s") if done else None,
        "safe_resilience_index": rc.get("resilience_index", 0.0),
    }


def strategies(catalog, request, evidence) -> list[dict]:
    time_first = plan(catalog, request, policy=request.policy.model_copy(update={"selection": "time_first"}))
    rows = [
        ("newest_backup_first", "Newest point, priority order, no trust checks or dependencies",
         naive(catalog, request, evidence, newest=True, ordered_by_dependency=False)),
        ("criticality_first", "Trusted points in priority order, ignoring dependencies",
         naive(catalog, request, evidence, newest=False, ordered_by_dependency=False)),
        ("dependency_first", "Dependency order with newest points, no trust checks",
         naive(catalog, request, evidence, newest=True, ordered_by_dependency=True)),
        ("evidence_aware", "Trust gates, dependencies and shared resources (this simulator)",
         summarize(plan(catalog, request, policy=request.policy.model_copy(update={"selection": "security_first"})))),
        ("time_first", "Same safety gates; earliest finish preferred over verified-first and recency",
         summarize(time_first)),
    ]
    return [{"strategy": name, "description": text, **values} for name, text, values in rows]


def what_would_help(catalog, request, evidence) -> list[dict]:
    """Rerun with one resource change at a time and report the measured effect on this plan."""
    scenario = catalog.scenarios[request.scenario_id]
    targets = effective_targets(catalog, scenario, request)
    before = summarize(evidence)

    def changed(update):
        overrides = request.overrides.model_dump(exclude_none=True)
        for key, target in targets.items():
            entry = overrides.setdefault("targets", {}).setdefault(key, {})
            entry.update(update(target))
        return PlanRequest.model_validate({**request.model_dump(exclude_none=True), "overrides": overrides})

    options = (
        ("Halve every link's bandwidth (sensitivity)", lambda t: {"bandwidth_mbps": t.bandwidth_mbps / 2}),
        ("Double every link's bandwidth", lambda t: {"bandwidth_mbps": min(t.bandwidth_mbps * 2, 10**6)}),
        ("Quadruple every link's bandwidth", lambda t: {"bandwidth_mbps": min(t.bandwidth_mbps * 4, 10**6)}),
        ("Add two recovery slots at every target", lambda t: {"slots": min(t.slots + 2, 32)}),
    )
    rows = []
    for label, update in options:
        after = summarize(plan(catalog, changed(update)))
        rows.append({
            "change": label, "rto_met": after["safe_rto_met"], "rto_met_delta": after["safe_rto_met"] - before["safe_rto_met"],
            "last_completion_s": after["last_completion_s"],
        })
    policy_options = (
        ("Use fair-share bandwidth across concurrent slots", {"bandwidth_sharing": "fair_share"}),
        ("Model 2x dedup fragmentation penalty (Lillibridge FAST '13, locality 0.5)", {"restore_locality_factor": 0.5}),
    )
    for label, policy_update in policy_options:
        after = summarize(plan(catalog, request, policy=request.policy.model_copy(update=policy_update)))
        rows.append({
            "change": label, "rto_met": after["safe_rto_met"], "rto_met_delta": after["safe_rto_met"] - before["safe_rto_met"],
            "last_completion_s": after["last_completion_s"],
        })
    return rows


def missions(catalog, request, evidence) -> list[dict]:
    scenario = catalog.scenarios[request.scenario_id]
    workloads = {w["workload_id"]: w for w in evidence.public["workloads"]}
    rows = []
    for name, root in MISSIONS.items():
        members, pending = [], [root]
        while pending:
            key = pending.pop()
            if key not in members and key in catalog.workloads:
                members.append(key)
                pending.extend(catalog.dependencies.get(key, ()))
        affected = sorted(set(members) & set(scenario.affected))
        if not affected:
            rows.append({"mission": name, "members": sorted(members), "status": "NOT_AFFECTED", "ready_s": 0})
            continue
        narrow = plan(catalog, request, workload_ids=affected).public
        blocked = narrow["coverage"]["blocked_workload_ids"]
        full = [workloads[key]["completion_s"] for key in affected if key in workloads]
        rows.append({
            "mission": name, "members": sorted(members), "recover": affected,
            "status": "BLOCKED" if blocked else "VIABLE", "blocked": blocked,
            "ready_s": None if blocked else narrow["duration_bounds"]["nominal_s"],
            "ready_in_full_plan_s": None if not full or None in full else max(full),
        })
    return rows


def counterfactual_attribution(catalog: Catalog, request: PlanRequest, evidence) -> list[dict]:
    """Counterfactual bottleneck attribution (NIST SP 800-160 Vol. 2 MOEs): exact makespan and resilience-loss deltas
    when relaxing each structural constraint independently, plus dedup-fragmentation risk (Lillibridge FAST '13)."""
    base = summarize(evidence)
    base_s = base["last_completion_s"]
    if base_s is None:
        return []
    base_loss = base["safe_resilience_loss_s"]
    scenario = catalog.scenarios[request.scenario_id]
    targets = effective_targets(catalog, scenario, request)

    def with_target_overrides(update, policy_update=None):
        overrides = request.overrides.model_dump(exclude_none=True)
        for key, target in targets.items():
            entry = overrides.setdefault("targets", {}).setdefault(key, {})
            entry.update(update(target))
        req = PlanRequest.model_validate({**request.model_dump(exclude_none=True), "overrides": overrides})
        if policy_update:
            req = req.model_copy(update={"policy": req.policy.model_copy(update=policy_update)})
        return req

    def row(factor: str, label: str, direction: str, after: dict, basis: str) -> dict:
        after_s = after["last_completion_s"]
        after_loss = after["safe_resilience_loss_s"]
        saved_s = None if after_s is None else base_s - after_s
        loss_saved_s = None if (base_loss is None or after_loss is None) else round(base_loss - after_loss, 1)
        return {
            "factor": factor,
            "label": label,
            "direction": direction,
            "baseline_makespan_s": base_s,
            "counterfactual_makespan_s": after_s,
            "makespan_saved_s": saved_s,
            "resilience_loss_saved_s": loss_saved_s,
            "rto_met_delta": after["safe_rto_met"] - base["safe_rto_met"],
            "basis": basis,
        }

    bw_after = summarize(plan(catalog, with_target_overrides(lambda t: {"bandwidth_mbps": min(t.bandwidth_mbps * 10, 10**6)})))
    conc_after = summarize(plan(
        catalog,
        with_target_overrides(lambda t: {"slots": 32}, policy_update={"bandwidth_sharing": "fair_share"}),
    ))
    no_dep_scenarios = dict(catalog.scenarios)
    if scenario.extra_dependencies:
        no_dep_scenarios[scenario.id] = replace(scenario, extra_dependencies={})
    no_dep_catalog = replace(catalog, dependencies={}, scenarios=no_dep_scenarios)
    dep_after = summarize(plan(no_dep_catalog, request))
    frag_after = summarize(plan(
        catalog, request, policy=request.policy.model_copy(update={"restore_locality_factor": 0.5}),
    ))

    relief = [
        row(
            "network_bandwidth", "Network bandwidth ceiling (10x link capacity)", "bottleneck_relief",
            bw_after, "Counterfactual 10x bandwidth on all targets; isolates transfer-link bottleneck.",
        ),
        row(
            "concurrency_and_queueing", "Slot and lane contention (32 slots + fair-share)", "bottleneck_relief",
            conc_after, "Counterfactual 32 concurrent slots with fair-share bandwidth; isolates destination queueing.",
        ),
        row(
            "dependency_serialization", "Prerequisite dependency waits (zero dependency edges)", "bottleneck_relief",
            dep_after, "Counterfactual graph with all prerequisite edges relaxed; isolates dependency critical path.",
        ),
    ]
    relief.sort(key=lambda item: (-(item["makespan_saved_s"] or 0), item["factor"]))
    risk = row(
        "dedup_fragmentation_risk", "Dedup container fragmentation risk (locality 0.5, Lillibridge FAST '13)",
        "degradation_risk", frag_after,
        "Negative makespan_saved_s quantifies extra delay if backup storage exhibits 2x chunk fragmentation.",
    )
    return relief + [risk]


def compare(catalog: Catalog, request: PlanRequest) -> dict:
    evidence = build_plan(catalog, request, "comparison")
    workers = min(4, max(2, os.cpu_count() or 2))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        f_strategies = pool.submit(strategies, catalog, request, evidence)
        f_help = pool.submit(what_would_help, catalog, request, evidence)
        f_attr = pool.submit(counterfactual_attribution, catalog, request, evidence)
        f_missions = pool.submit(missions, catalog, request, evidence)
        return {
            "scenario_id": request.scenario_id,
            "strategies": f_strategies.result(),
            "what_would_help": f_help.result(),
            "counterfactual_attribution": f_attr.result(),
            "missions": f_missions.result(),
            "note": "All figures are forecasts on synthetic data. Weaker strategies exist only to show the contrast.",
        }
