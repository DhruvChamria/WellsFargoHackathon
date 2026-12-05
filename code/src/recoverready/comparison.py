"""Strategy comparison, minimum viable missions and what-would-help reruns. Planning only."""

from .catalog import Catalog
from .engine import assess_point, assess_target, build_plan, effective_targets, incident_cutoffs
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
    return {
        "scheduled": len(finished), "unsafe_points_used": sorted(unsafe), "dependency_violations": violations,
        "safe_rpo_met": rpo_met, "safe_rto_met": rto_met, "last_completion_s": max(finished.values(), default=None),
    }


def summarize(computed) -> dict:
    public = computed.public
    done = [w for w in public["workloads"] if w["completion_s"] is not None]
    return {
        "scheduled": len(done), "unsafe_points_used": [], "dependency_violations": 0,
        "safe_rpo_met": sum(w["rpo_status"] == "MET" for w in done),
        "safe_rto_met": sum(w["rto_status"] == "MET" for w in done),
        "last_completion_s": public["duration_bounds"]["nominal_s"],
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


def compare(catalog: Catalog, request: PlanRequest) -> dict:
    evidence = build_plan(catalog, request, "comparison")
    return {
        "scenario_id": request.scenario_id,
        "strategies": strategies(catalog, request, evidence),
        "what_would_help": what_would_help(catalog, request, evidence),
        "missions": missions(catalog, request, evidence),
        "note": "All figures are forecasts on synthetic data. Weaker strategies exist only to show the contrast.",
    }
