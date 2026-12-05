"""Explainable recovery plans over the normalized catalog."""

from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from math import ceil

from .catalog import GB, Catalog, instant, number, utc
from .insights import cpm_slack, minimal_recourse, pert_rto_risk, queued_behind, run_analysis, workload_insights
from .models import (
    HostShortfall, PhaseTimes, PlanRequest, Point, PointDecision, Scenario, Target, TargetDecision,
    WorkloadImpact, WorkloadResult,
)
from .schedule import PROCESSING_BYTES_PER_SECOND, RETRIEVAL_SECONDS, VALIDATION_SECONDS, Calendar, Reservation, cycle_paths

MODEL_VERSION = "recovery-model-1"
SEVERITY = {"MET": 0, "AT_RISK": 1, "FAILED": 2, "BLOCKED": 3}
REMEDIES = {
    "POINT_WITHDRAWN": "Review the incident inputs and supply an approved point.",
    "POLICY_DISABLED": "Approve an active backup policy with the workload owner.",
    "JOB_NOT_SUCCESS": "Investigate the failed backup and produce a completed copy.",
    "FUTURE_POINT": "Use backup evidence captured by the incident cutoff.",
    "EXPIRED": "Verify retention or produce a new approved recovery copy.",
    "INTEGRITY_FAILED": "Verify an earlier intact copy.",
    "INTEGRITY_UNKNOWN": "Obtain a completed integrity check for an eligible copy.",
    "SCAN_SUSPICIOUS": "Send the copy for security review and test a known clean predecessor.",
    "SCAN_UNKNOWN": "Obtain a clean scan before approving the point.",
    "AFTER_COMPROMISE": "Use a verified copy taken before the compromise window.",
    "IMMUTABILITY_REQUIRED": "Verify an immutable copy or provision an approved immutable vault.",
    "COPY_ISOLATION_REQUIRED": "Locate a confirmed isolated copy.",
    "CHAIN_UNPROVEN": "Inventory a verified full ancestor and contiguous clean segments.",
    "NO_AVAILABLE_SOURCE": "Verify an accessible repository or explicit replica location.",
    "SOURCE_DISABLED": "Enable the backup repository that holds this copy.",
    "SOURCE_SITE_OUTAGE": "The copy is at a failed site or repository: locate a copy elsewhere.",
    "SOURCE_NETWORK_DOWN": "Restore the network route to the backup repository.",
    "SOURCE_CREDENTIAL_UNAVAILABLE": "Obtain the credential that reads the backup repository.",
    "SOURCE_NO_BANDWIDTH": "Restore usable bandwidth from the backup repository.",
    "SOURCE_STORAGE_UNAVAILABLE": "Bring the backup repository storage back, or use another copy.",
    "KEY_SERVICE_UNAVAILABLE": "Restore the key service: the encrypted copy is intact but cannot be decrypted.",
    "AFTER_CORRUPTION": "Use a point taken before the corruption began.",
    "AFTER_DELETION": "Use a point taken before the records were deleted.",
    "DNS_UNAVAILABLE": "Restore DNS for the recovery destination.",
    "HOST_UNREACHABLE": "Restore reachability of the destination host.",
    "COMPUTE_UNAVAILABLE": "Provide cluster or compute capacity at the destination.",
    "STORAGE_UNAVAILABLE": "Restore the destination storage service.",
    "IMAGE_REGISTRY_UNAVAILABLE": "Restore the container image registry used by the destination.",
    "NO_RECOVERY_POINT": "Create and verify a complete recovery point.",
    "TARGET_DISABLED": "Enable an approved destination.",
    "SITE_OUTAGE": "Choose a destination outside the unavailable region or repository.",
    "TYPE_MISMATCH": "Provision the recovery location type required by the incident.",
    "PLATFORM_MISMATCH": "Provision a staging target for the workload platform.",
    "ISOLATION_REQUIRED": "Use an isolated staging destination.",
    "NETWORK_DOWN": "Verify a reachable route to an approved destination.",
    "CREDENTIAL_UNAVAILABLE": "Resolve the recovery credential dependency with its owner.",
    "CAPACITY_SHORT": "Free or provision space on a compatible target, then rerun.",
    "HOST_CAPACITY_SHORT": "Free or provision space on the destination host, then rerun.",
    "NO_SLOT": "Provision a recovery slot or revise concurrency limits.",
    "NO_BANDWIDTH": "Restore a usable network path or add throughput.",
    "VALIDATOR_MISSING": "Add a workload validation check and its expected outcome.",
    "DEPENDENCY_CYCLE": "Resolve the circular dependency with the application owner.",
    "DEPENDENCY_BLOCKED": "Restore or unblock the prerequisite before scheduling its consumer.",
    "WORKLOAD_UNAVAILABLE": "Resolve the workload availability constraint with its owner.",
    "RPO_EXCEEDED": "Improve backup frequency or select a newer approved copy.",
    "RTO_EXCEEDED": "Add throughput or address the bottleneck in the schedule.",
    "RTO_MARGIN": "Increase recovery headroom and validate the timing in a drill.",
}
class PlanInputError(ValueError):
    """An otherwise valid request referenced unknown or unavailable choices."""


@dataclass
class ComputedPlan:
    public: dict
    decisions: dict[str, list[dict]]


def actions_for(reasons: list[str]) -> list[str]:
    return list(dict.fromkeys(REMEDIES[reason] for reason in reasons if reason in REMEDIES))


def source_problems(source: Target, scenario: Scenario) -> list[str]:
    checks = (
        ("SOURCE_SITE_OUTAGE", source.id in scenario.unavailable_targets or source.region in scenario.unavailable_regions),
        ("SOURCE_DISABLED", not source.enabled),
        ("SOURCE_NETWORK_DOWN", not source.network_available),
        ("SOURCE_CREDENTIAL_UNAVAILABLE", not source.credential_available),
        ("SOURCE_STORAGE_UNAVAILABLE", not source.storage_available),
        ("SOURCE_NO_BANDWIDTH", source.bandwidth_mbps <= 0),
    )
    return [code for code, present in checks if present]


def incident_cutoffs(scenario: Scenario, request: PlanRequest, extensions: dict | None = None) -> dict[str, datetime]:
    cutoffs = {"AFTER_COMPROMISE": scenario.compromise} if scenario.compromise else {}
    ext_inc = (extensions or {}).get("incidents", {}).get(scenario.id) or {}
    for code, field in (("AFTER_CORRUPTION", "corruption_time"), ("AFTER_DELETION", "deletion_time")):
        raw = ext_inc.get(field)
        if raw:
            try:
                value = instant(raw)
                if value <= scenario.incident and not (code == "AFTER_CORRUPTION" and value == scenario.compromise):
                    cutoffs[code] = min(value, cutoffs.get(code, value))
            except ValueError:
                pass
    given = request.overrides.incident
    for code, field in (("AFTER_COMPROMISE", "compromise_time"), ("AFTER_CORRUPTION", "corruption_time"),
                        ("AFTER_DELETION", "deletion_time")):
        text = getattr(given, field) if given else None
        if text is None:
            continue
        try:
            value = instant(text)
        except ValueError as exc:
            raise PlanInputError(f"{field} must be a UTC time such as 2026-11-25T11:56:00Z") from exc
        if value > scenario.incident:
            raise PlanInputError(f"{field} cannot be later than the incident time")
        # A user may only make a cutoff stricter than the one the scenario already carries.
        cutoffs[code] = min(value, cutoffs.get(code, value))
    return cutoffs


def assess_point(
    catalog: Catalog, point: Point, source: Target, incident: Scenario, withdrawn: bool,
    chain_assumption: str = "assumed_complete", cutoffs: dict[str, datetime] | None = None,
    key_service: bool = True, boundary: str = "expired_at_limit",
) -> list[str]:
    job = catalog.jobs[point.job_id]
    policy = catalog.policies[job.policy_id]
    cyber = incident.kind == "RANSOMWARE"
    if cutoffs is None:
        cutoffs = {"AFTER_COMPROMISE": incident.compromise} if incident.compromise else {}
    problems = source_problems(source, incident)
    checks = (
        ("POINT_WITHDRAWN", withdrawn),
        ("POLICY_DISABLED", not policy.enabled),
        ("JOB_NOT_SUCCESS", job.status != "SUCCESS"),
        ("FUTURE_POINT", point.created > incident.incident or job.end > incident.incident),
        ("EXPIRED", expired((incident.incident - point.created).total_seconds(), policy.retention_days * 86400, boundary)),
        ("INTEGRITY_FAILED", point.integrity == "FAILED"),
        ("INTEGRITY_UNKNOWN", (cyber or incident.require_verified) and point.integrity not in ("VERIFIED", "FAILED")),
        ("SCAN_SUSPICIOUS", point.scan == "SUSPICIOUS"),
        ("SCAN_UNKNOWN", (cyber or incident.require_clean) and point.scan not in ("CLEAN", "SUSPICIOUS")),
        *((code, point.created >= moment) for code, moment in cutoffs.items()),
        ("IMMUTABILITY_REQUIRED", (cyber or incident.require_immutable) and not (point.immutable and source.immutable)),
        ("COPY_ISOLATION_REQUIRED", cyber and not (point.isolated_copy and source.isolated)),
        ("CHAIN_UNPROVEN", not point.complete and chain_assumption == "strict"),
        ("KEY_SERVICE_UNAVAILABLE", policy.encryption and not key_service),
        *((code, True) for code in problems),
        ("NO_AVAILABLE_SOURCE", bool(problems)),
    )
    return [code for code, present in checks if present]


def expired(age: float, limit: float, boundary: str) -> bool:
    return age > limit if boundary == "usable_at_limit" else age >= limit


def point_state(point: Point, reasons: list[str]) -> str:
    """One headline state per candidate point; the reasons list keeps the full explanation."""
    found = set(reasons)
    for state, codes in (
        ("FAILED", {"JOB_NOT_SUCCESS"}), ("CORRUPTED", {"INTEGRITY_FAILED"}), ("EXPIRED", {"EXPIRED"}),
        ("UNTRUSTED", {"POINT_WITHDRAWN", "POLICY_DISABLED", "FUTURE_POINT", "INTEGRITY_UNKNOWN", "SCAN_SUSPICIOUS",
                       "SCAN_UNKNOWN", "AFTER_COMPROMISE", "AFTER_CORRUPTION", "AFTER_DELETION",
                       "IMMUTABILITY_REQUIRED", "COPY_ISOLATION_REQUIRED", "CHAIN_UNPROVEN"}),
        ("UNREACHABLE", {"NO_AVAILABLE_SOURCE", "KEY_SERVICE_UNAVAILABLE"}),
    ):
        if found & codes:
            return state
    return "TRUSTED_UNVERIFIED" if soft_trust(point) else "TRUSTED"


def soft_trust(point: Point) -> bool:
    """A point that is eligible only because unknown integrity/scan evidence was not mandatory here."""
    return point.integrity not in ("VERIFIED", "FAILED") or point.scan not in ("CLEAN", "SUSPICIOUS")


def assess_target(target: Target, incident: Scenario, platform: str, size: int, reserved: int, validator: bool) -> list[str]:
    cyber = incident.kind == "RANSOMWARE"
    checks = (
        ("TARGET_DISABLED", not target.enabled or not target.destinations),
        ("SITE_OUTAGE", target.id in incident.unavailable_targets or target.region in incident.unavailable_regions),
        ("TYPE_MISMATCH", incident.target_kind is not None and target.kind != incident.target_kind),
        ("PLATFORM_MISMATCH", "*" not in target.platforms and platform not in target.platforms),
        ("ISOLATION_REQUIRED", (cyber or incident.target_kind == "Fixture Vault") and not target.isolated),
        ("NETWORK_DOWN", not target.network_available),
        ("CREDENTIAL_UNAVAILABLE", not target.credential_available),
        ("DNS_UNAVAILABLE", not target.dns_available),
        ("HOST_UNREACHABLE", not target.host_reachable),
        ("COMPUTE_UNAVAILABLE", not target.compute_available),
        ("STORAGE_UNAVAILABLE", not target.storage_available),
        ("IMAGE_REGISTRY_UNAVAILABLE", platform == "Kubernetes" and not target.image_registry_available),
        ("CAPACITY_SHORT", size + reserved > target.available_bytes),
        ("HOST_CAPACITY_SHORT", target.host_available_bytes is not None and size + reserved > target.host_available_bytes),
        ("NO_SLOT", target.slots <= 0),
        ("NO_BANDWIDTH", target.bandwidth_mbps <= 0),
        ("VALIDATOR_MISSING", not validator),
        ("IMMUTABILITY_REQUIRED", cyber and not target.immutable),
    )
    return [code for code, present in checks if present]


def capacity_shortfall_note(target: Target, size: int, reserved: int) -> str | None:
    if size + reserved > target.available_bytes:
        return (
            f"{target.id}: repository needs {(size + reserved) / GB:.3f} GB, "
            f"{target.available_bytes / GB:.3f} GB free"
        )
    if target.host_available_bytes is not None and size + reserved > target.host_available_bytes:
        return (
            f"{target.id}: host needs {(size + reserved) / GB:.3f} GB, "
            f"{target.host_available_bytes / GB:.3f} GB free"
        )
    return None


def effective_targets(catalog: Catalog, scenario: Scenario, request: PlanRequest) -> dict[str, Target]:
    result = {}
    for key, target in catalog.targets.items():
        default = scenario.default_target_gb.get(key)
        if default is not None:
            target = replace(target, available_bytes=number(default, GB))
        override = request.overrides.targets.get(key)
        if override is not None:
            changes = override.model_dump(exclude_none=True)
            if "available_gb" in changes:
                try:
                    changes["available_bytes"] = number(changes.pop("available_gb"), GB)
                except ValueError as exc:
                    raise PlanInputError("target capacity must resolve to an integer byte count") from exc
            if "host_available_gb" in changes:
                try:
                    changes["host_available_bytes"] = number(changes.pop("host_available_gb"), GB)
                except ValueError as exc:
                    raise PlanInputError("host capacity must resolve to an integer byte count") from exc
            target = replace(target, **changes)
        down = scenario.components_down.get(key, ())
        if down:
            fields = {"dns": "dns_available", "host": "host_reachable", "compute": "compute_available",
                      "storage": "storage_available", "image_registry": "image_registry_available"}
            # An explicit override wins, so an operator can model the component coming back.
            given = override.model_dump(exclude_none=True) if override is not None else {}
            target = replace(target, **{fields[name]: False for name in down if fields[name] not in given})
        result[key] = target
    return result


def severity(statuses):
    return max(statuses, key=SEVERITY.__getitem__, default="MET")


def reverse_dependencies(graph):
    dependents = defaultdict(set)
    for workload, prerequisites in graph.items():
        for prerequisite in prerequisites:
            dependents[prerequisite].add(workload)
    return dependents


def downstream(start, dependents, allowed=None):
    visited = {start}
    pending = list(dependents.get(start, ()))
    while pending:
        key = pending.pop()
        if key not in visited and (allowed is None or key in allowed):
            visited.add(key)
            pending.extend(dependents.get(key, ()))
    return visited - {start}


def add_workload_impacts(catalog, scenario, graph, results):
    estate_dependents = reverse_dependencies(catalog.dependencies)
    run_dependents = reverse_dependencies(graph)
    dependency_blocked = {key for key, item in results.items() if "DEPENDENCY_BLOCKED" in item.reasons}
    for key, item in results.items():
        if item.status == "MET":
            continue
        potential = downstream(key, estate_dependents) - results.keys()
        blocked = downstream(key, run_dependents, dependency_blocked) if item.status == "BLOCKED" else set()
        platform = catalog.workloads[key].platform
        owner = "Identity operations" if key == "WL009" else {
            "Oracle": "Database operations", "PostgreSQL": "Database operations",
            "SQL Server": "Database operations", "SQLite": "Database operations",
            "Kubernetes": "Platform operations", "VMware": "Platform operations",
        }.get(platform, "Application owner")
        next_action = item.actions[0] if item.actions else "Review the recovery plan with the workload owner."
        if item.host_shortfalls:
            next_action = REMEDIES["HOST_CAPACITY_SHORT"]
        elif scenario.kind == "RANSOMWARE" and item.status == "BLOCKED":
            security_reason = next((reason for reason in (
                "AFTER_COMPROMISE", "AFTER_CORRUPTION", "AFTER_DELETION", "SCAN_SUSPICIOUS", "COPY_ISOLATION_REQUIRED", "IMMUTABILITY_REQUIRED",
                "INTEGRITY_FAILED", "INTEGRITY_UNKNOWN", "SCAN_UNKNOWN", "CHAIN_UNPROVEN",
            ) if reason in item.reasons), None)
            if security_reason:
                next_action = REMEDIES[security_reason]
                owner = "Cyber recovery lead"
        item.impact = WorkloadImpact(
            owner_role=owner,
            rto_overrun_s=max(0, item.completion_s - item.rto_goal_s) if item.completion_s is not None else None,
            sensitivity_overrun_s=(
                max(0, item.upper_completion_s - item.rto_goal_s) if item.upper_completion_s is not None else None
            ),
            blocked_in_run=sorted(blocked),
            potential_downstream=sorted(potential),
            customer_journey=(
                "Mobile Banking sign-in and balance lookup (synthetic)"
                if key == "WL020" or "WL020" in blocked or "WL020" in potential else None
            ),
            next_action=next_action,
        )


def explain(item: WorkloadResult) -> str:
    """Plain-language summary built only from computed fields. No model writes or alters it."""
    if item.point_id is None:
        first = item.reasons[0].replace("_", " ").lower() if item.reasons else "no recovery point"
        return f"{item.name} cannot be recovered yet: {first}. {item.actions[0] if item.actions else ''}".strip()
    text = (f"{item.name} would recover from {item.point_id} to {item.target_id}, losing about "
            f"{ceil(item.loss_s / 60)} min of data against an objective of {item.rpo_goal_s // 60} min, "
            f"and be validated after about {ceil(item.completion_s / 60)} min against {item.rto_goal_s // 60} min.")
    if item.status in ("FAILED", "AT_RISK") and item.bottleneck:
        text += f" The largest delay is {item.bottleneck.replace('_', ' ')}."
    return text


def guardrails(item: WorkloadResult, targets: dict[str, Target], scenario: Scenario) -> list[dict]:
    """The five guardrails named in the problem statement, with what was actually enforced."""
    target = targets.get(item.target_id) if item.target_id else None
    cyber = scenario.kind == "RANSOMWARE"

    def entry(name, required, holds, detail):
        result = "NOT_EVALUATED" if target is None else (
            "NOT_REQUIRED" if not required else "PASSED" if holds else "FAILED")
        return {"name": name, "result": result, "detail": detail}

    return [
        entry("Immutability", cyber or scenario.require_immutable, bool(target and target.immutable),
              "Modelled attribute of the chosen copy and destination."),
        entry("Isolation", cyber, bool(target and target.isolated), "Modelled attribute; not demonstrated infrastructure."),
        entry("Least privilege", True, True, "The planner is read-only; rehearsals use allowlisted restic operations."),
        entry("Approved recovery point", True, True, "Withdrawn points are rejected before ranking."),
        entry("Separation from production", True, True, "No production connector exists in this simulator."),
    ]


def build_plan(catalog: Catalog, request: PlanRequest, run_id: str, now: datetime | None = None) -> ComputedPlan:
    if request.scenario_id not in catalog.scenarios:
        raise PlanInputError("unknown scenario ID")
    scenario = catalog.scenarios[request.scenario_id]
    requested = set(request.workload_ids or scenario.affected)
    if requested - set(scenario.affected):
        raise PlanInputError("selected workload must be affected by this scenario")
    for overrides, known in (
        (request.overrides.workloads, catalog.workloads),
        (request.overrides.targets, catalog.targets),
        (request.overrides.points, catalog.points),
    ):
        if overrides.keys() - known.keys():
            raise PlanInputError("override has an unknown resource ID")

    for key, added in request.overrides.dependencies.items():
        if key not in catalog.workloads or set(added) - catalog.workloads.keys():
            raise PlanInputError("override has an unknown resource ID")
    if request.overrides.deadlines.keys() - catalog.workloads.keys():
        raise PlanInputError("override has an unknown resource ID")
    cutoffs = incident_cutoffs(scenario, request, catalog.extensions)
    policy = request.policy
    ext_down = set(catalog.extensions.get("services_down", ()))
    key_service = request.overrides.services.get(
        "key_service", "key_service" not in scenario.services_down and "key_service" not in ext_down,
    )
    dependencies = dict(catalog.dependencies)
    for extra in (scenario.extra_dependencies, request.overrides.dependencies):
        for key, added in extra.items():
            dependencies[key] = tuple(dict.fromkeys((*dependencies.get(key, ()), *added)))

    targets = effective_targets(catalog, scenario, request)
    calendar = Calendar(policy.bandwidth_sharing, policy.restore_locality_factor)
    affected = set(scenario.affected)
    unavailable = {
        key for key, item in catalog.workloads.items() if item.region in scenario.unavailable_regions
    } - affected
    priorities = {key: workload.priority for key, workload in catalog.workloads.items()}
    for key, override in request.overrides.workloads.items():
        if override.priority is not None:
            priorities[key] = override.priority
        if override.availability == "affected":
            affected.add(key)
        elif override.availability == "unavailable":
            unavailable.add(key)

    graph = {}
    pending = list(requested)
    while pending:
        key = pending.pop()
        if key in graph:
            continue
        graph[key] = tuple(sorted(
            dep for dep in dependencies.get(key, ()) if dep in affected or dep in unavailable
        ))
        pending.extend(graph[key])

    cycles = cycle_paths(graph)
    results: dict[str, WorkloadResult] = {}
    decisions: dict[str, list[dict]] = {}
    reservations: dict[str, Reservation] = {}
    scheduled: list[str] = []

    def base_for(key, wave):
        workload = catalog.workloads[key]
        override = request.overrides.workloads.get(key)
        rpo = (override.rpo_minutes if override else None) or workload.rpo_minutes
        rto = (override.rto_minutes if override else None) or workload.rto_minutes
        diagnostics = [
            {"job_id": job.id, "status": job.status, "ended": utc(job.end), "error_code": job.error_code}
            for job in catalog.failed_by_workload.get(key, ())
            if job.end <= scenario.incident
        ][:20]
        return WorkloadResult(
            workload_id=key, name=workload.name, status="BLOCKED", rpo_goal_s=rpo * 60, rto_goal_s=rto * 60,
            wave=wave, failed_jobs=diagnostics, fixture=workload.fixture,
        )

    def save(result, reasons, notes=None):
        result.reasons = list(dict.fromkeys(reasons))
        result.actions = actions_for(result.reasons)
        if notes:
            result.actions.extend(notes)
        results[result.workload_id] = result

    for key, path in sorted(cycles.items()):
        injected = {(a, b) for extra in (scenario.extra_dependencies, request.overrides.dependencies)
                    for a, added in extra.items() for b in added}
        edges = list(zip(path, path[1:]))
        suspect = next((edge for edge in edges if edge in injected), edges[-1])
        save(base_for(key, 0), ["DEPENDENCY_CYCLE"], [
            f"Ask the application owner to review the edge {suspect[0]} depends on {suspect[1]}. "
            "No edge is removed automatically.",
            "Cycle path: " + " / ".join(path),
        ])

    for key in sorted(unavailable & graph.keys() - cycles.keys()):
        save(base_for(key, 0), ["WORKLOAD_UNAVAILABLE"])

    while len(results) < len(graph):
        frontier = [key for key, deps in graph.items() if key not in results and all(dep in results for dep in deps)]
        if not frontier:
            raise RuntimeError("recovery graph did not advance")

        def ready_order(key):
            release = max((results[dep].completion_s or 0 for dep in graph[key]), default=0)
            override = request.overrides.workloads.get(key)
            rto = (override.rto_minutes if override else None) or catalog.workloads[key].rto_minutes
            deadline = request.overrides.deadlines.get(key, rto)
            if policy.ordering == "earliest_deadline":
                return release, deadline, priorities[key], key
            return release, priorities[key], 0, key

        key = min(frontier, key=ready_order)
        release = ready_order(key)[0]
        wave = 1 + max((results[dep].wave for dep in graph[key]), default=0)
        result = base_for(key, wave)
        failed_deps = [dep for dep in graph[key] if results[dep].status == "BLOCKED"]
        if failed_deps:
            save(result, ["DEPENDENCY_BLOCKED"], ["Blocked prerequisite: " + ", ".join(failed_deps)])
            continue

        workload = catalog.workloads[key]
        pairs = []
        records = []
        blockers = []
        target_blockers = []
        target_options = [t for t in targets.values() if t.destinations and (
            (scenario.target_kind == "Fixture Vault") == (t.kind == "Fixture Vault")
        )]
        capacity_notes = []
        host_shortfalls = {}
        needed = ceil(workload.size_bytes * (1 + policy.staging_overhead))
        assumed_replicas = set()
        assumed_replicated_sources: dict[str, str] = {}
        vault = next((t for t in targets.values() if t.kind == "Isolated Vault"), None)
        available_alt_sources = sorted(
            (t for t in targets.values() if t.kind != "Fixture Source" and t.kind != "Fixture Vault"
             and not source_problems(t, scenario)),
            key=lambda t: (-t.bandwidth_mbps, t.id),
        )
        for point in catalog.points_by_workload.get(key, ()):
            source = targets[catalog.jobs[point.job_id].source_id]
            if (policy.isolated_copy == "flag_means_vault_replica" and point.isolated_copy and vault is not None
                    and not source.isolated and not workload.fixture
                    # Only read from the assumed replica when the original copy cannot serve this incident.
                    and (scenario.kind == "RANSOMWARE" or source_problems(source, scenario))):
                source = vault
                assumed_replicas.add(point.id)
            elif (policy.replicated_copy == "flag_means_alternate_replica" and point.replicated
                    and not workload.fixture and scenario.kind != "RANSOMWARE"
                    and source_problems(source, scenario)):
                alt = next((cand for cand in available_alt_sources if cand.id != source.id), None)
                if alt is not None:
                    source = alt
                    assumed_replicated_sources[point.id] = alt.id
            point_reasons = assess_point(
                catalog, point, source, scenario, point.id in request.overrides.points, request.chain_assumption,
                cutoffs, key_service, policy.retention_boundary,
            )
            point_targets = []
            for target in target_options:
                reserved = calendar.used.get(target.id, 0)
                target_reasons = assess_target(
                    target, scenario, workload.platform, needed, reserved,
                    workload.validator,
                )
                point_targets.append(TargetDecision(target_id=target.id, reasons=target_reasons))
                if target_reasons and not point_reasons:
                    target_blockers.append(target_reasons)
                    if "CAPACITY_SHORT" in target_reasons or "HOST_CAPACITY_SHORT" in target_reasons:
                        note = capacity_shortfall_note(target, needed, reserved)
                        if note:
                            capacity_notes.append(note)
                    if set(target_reasons) <= {"CAPACITY_SHORT", "HOST_CAPACITY_SHORT"} and (
                        "HOST_CAPACITY_SHORT" in target_reasons and target.host_available_bytes is not None
                    ):
                        host_shortfalls[target.id] = HostShortfall(
                            target_id=target.id, required_bytes=needed,
                            available_bytes=target.host_available_bytes, reserved_bytes=reserved,
                            shortfall_bytes=needed + reserved - target.host_available_bytes,
                        )
                if not point_reasons and not target_reasons:
                    choice = calendar.propose(
                        source, target, release, workload.size_bytes, workload.size_bytes, needed,
                    )
                    trust_rank = 1 if soft_trust(point) else 0
                    order = (
                        (0, choice.end, -point.created.timestamp()) if policy.selection == "time_first"
                        else (trust_rank, -point.created.timestamp(), choice.end)
                    )
                    pairs.append((*order, point.id, source.id, target.id, point, choice))
            records.append(PointDecision(
                point_id=point.id, created=utc(point.created), source_id=source.id,
                stored_bytes=point.stored_bytes, reasons=point_reasons, targets=point_targets,
                state=point_state(point, point_reasons),
            ))
        decisions[key] = [item.model_dump() for item in records]
        result.decisions, result.decision_count = records[:20], len(records)
        if not pairs:
            # Report the nearest miss first: the candidate with the fewest conditions left to fix.
            nearest = target_blockers or [record.reasons for record in records]
            blockers = list(dict.fromkeys(reason for found in sorted(nearest, key=len) for reason in found))
            result.insights = workload_insights(
                catalog, scenario, request, workload, result, records, pairs, targets, release,
            )
            result.host_shortfalls = [host_shortfalls[key] for key in sorted(host_shortfalls)]
            save(result, blockers or ["NO_RECOVERY_POINT"], list(dict.fromkeys(capacity_notes))[:5])
            continue

        *_, point, choice = min(pairs, key=lambda pair: pair[:6])
        calendar.reserve(choice)
        reservations[key] = choice
        scheduled.append(key)
        loss = ceil((scenario.incident - point.created).total_seconds())
        upper = (5 * choice.end + 3) // 4
        rpo_status = "MET" if loss <= result.rpo_goal_s else "FAILED"
        rto_status = "FAILED" if choice.end > result.rto_goal_s else ("AT_RISK" if upper > result.rto_goal_s else "MET")
        reasons = []
        if rpo_status == "FAILED":
            reasons.append("RPO_EXCEEDED")
        if rto_status != "MET":
            reasons.append("RTO_EXCEEDED" if rto_status == "FAILED" else "RTO_MARGIN")
        conditional_evidence = soft_trust(point)
        if conditional_evidence:
            if point.integrity not in ("VERIFIED", "FAILED"):
                reasons.append("INTEGRITY_UNKNOWN")
            if point.scan not in ("CLEAN", "SUSPICIOUS"):
                reasons.append("SCAN_UNKNOWN")
        # Unknown integrity/scan evidence may be permitted here, but it must never read as a clean
        # READY: the best a point with unproven trust can show is AT_RISK.
        status = severity((rpo_status, rto_status))
        if conditional_evidence and status == "MET":
            status = "AT_RISK"
        phases = PhaseTimes(
            dependency_wait=release, queue=choice.start - release, retrieval=choice.retrieval,
            transfer=choice.transfer, processing=choice.processing, validation=choice.validation,
        )
        result = result.model_copy(update={
            "status": status, "rpo_status": rpo_status, "rto_status": rto_status,
            "loss_s": loss, "completion_s": choice.end, "upper_completion_s": upper, "point_id": point.id,
            "point_time": utc(point.created), "source_id": choice.source_id, "target_id": choice.target_id,
            "start_s": choice.start, "phases": phases, "recovered_bytes": workload.size_bytes,
            "transfer_bytes": workload.size_bytes, "bandwidth_mbps": choice.bandwidth_mbps,
            "target_reserved_bytes": calendar.used[choice.target_id],
            "bottleneck": max(phases.model_dump(), key=phases.model_dump().get),  # deterministic on ties
            "fixture_version": point.fixture_version,
            "exercise_eligible": bool(workload.fixture and point.fixture_version and targets[choice.target_id].isolated),
            "chain_assumed": not point.complete and request.chain_assumption == "assumed_complete",
            "evidence_conditional": conditional_evidence,
        })
        result.insights = workload_insights(
            catalog, scenario, request, workload, result, records, pairs, targets, release,
        )
        if point.id in assumed_replicas:
            result.insights["assumed_replica"] = (
                "ASSUMPTION: the isolated_copy flag is read as a readable replica in the isolated vault."
            )
        elif point.id in assumed_replicated_sources:
            result.insights["assumed_replica"] = (
                f"ASSUMPTION: replicated=true is read as a readable replica at {assumed_replicated_sources[point.id]} "
                "(no replica location is recorded in the archive)."
            )
        save(result, reasons)

    if policy.bandwidth_sharing == "fair_share" and reservations:
        index_of = {key: idx for idx, key in enumerate(scheduled)}
        deps_by_index = {
            index_of[key]: [index_of[dep] for dep in graph[key] if dep in index_of]
            for key in scheduled
        }
        updated = calendar.recompute_fair_share(targets, deps_by_index)
        for key, new_choice in zip(scheduled, updated):
            reservations[key] = new_choice
            item = results[key]
            release = max((reservations[dep].end for dep in graph[key] if dep in reservations), default=0)
            upper = (5 * new_choice.end + 3) // 4
            rto_status = (
                "FAILED" if new_choice.end > item.rto_goal_s
                else ("AT_RISK" if upper > item.rto_goal_s else "MET")
            )
            new_reasons = [r for r in item.reasons if r not in ("RTO_EXCEEDED", "RTO_MARGIN")]
            if rto_status != "MET":
                new_reasons.append("RTO_EXCEEDED" if rto_status == "FAILED" else "RTO_MARGIN")
            new_status = severity((item.rpo_status, rto_status))
            if item.evidence_conditional and new_status == "MET":
                new_status = "AT_RISK"
            new_phases = PhaseTimes(
                dependency_wait=release, queue=new_choice.start - release, retrieval=new_choice.retrieval,
                transfer=new_choice.transfer, processing=new_choice.processing, validation=new_choice.validation,
            )
            item = item.model_copy(update={
                "status": new_status, "rto_status": rto_status, "completion_s": new_choice.end,
                "upper_completion_s": upper, "start_s": new_choice.start, "phases": new_phases,
                "bandwidth_mbps": new_choice.bandwidth_mbps,
                "bottleneck": max(new_phases.model_dump(), key=new_phases.model_dump().get),
            })
            save(item, new_reasons)

    for key, choice in reservations.items():
        results[key].concurrent_jobs = calendar.concurrency(choice)
    add_workload_impacts(catalog, scenario, graph, results)
    run_dependents = reverse_dependencies(graph)
    slack_map = cpm_slack(results, graph, reservations)
    for key, item in results.items():
        if key in slack_map:
            item.insights["cpm_slack"] = slack_map[key]
        risk = pert_rto_risk(item)
        if risk is not None:
            item.insights["pert_risk"] = risk
        recourse = minimal_recourse(item, policy.restore_locality_factor)
        if recourse is not None:
            item.insights["minimal_recourse"] = recourse
        behind = queued_behind(key, item, reservations)
        if behind:
            item.insights["queued_behind"] = behind
        if key in run_dependents:
            delays = []
            for dep_id in sorted(run_dependents[key]):
                dep_item = results[dep_id]
                delays.append({
                    "workload_id": dep_id,
                    "name": dep_item.name,
                    "status": dep_item.status,
                    "dependency_wait_s": dep_item.phases.dependency_wait if dep_item.phases else None,
                    "completion_s": dep_item.completion_s,
                    "rto_overrun_s": (
                        max(0, dep_item.completion_s - dep_item.rto_goal_s)
                        if dep_item.completion_s is not None else None
                    ),
                })
            if delays:
                item.insights["dependent_delays"] = delays
        item.insights["explanation"] = explain(item)
        item.insights["guardrails"] = guardrails(item, targets, scenario)
    ordered = [results[key] for key in scheduled] + [results[key] for key in sorted(results.keys() - reservations.keys())]
    actions = list(dict.fromkeys(action for result in ordered for action in result.actions))
    assumptions = [
        "Catalog estimates use modeled staging compatibility and runbook checks.",
        f'Archive incremental ancestry is unverified. chain_assumption="{request.chain_assumption}": '
        + ("points are treated as self-contained unless rejected on other grounds (flagged chain_assumed)."
           if request.chain_assumption == "assumed_complete" else
           "points lacking a proven full-chain ancestor are rejected (CHAIN_UNPROVEN)."),
        "Fixture snapshots are explicitly complete regardless of chain_assumption.",
        ("Security-first selection: among eligible points, verified/clean evidence is preferred over recency; "
         "a point kept only because unknown evidence was not mandatory here is flagged evidence_conditional."
         if policy.selection == "security_first" else
         "Time-first selection: the earliest finish wins among points that already pass every safety gate."),
        f"Retention boundary: {policy.retention_boundary}. Isolated-copy meaning: {policy.isolated_copy}. "
        f"Replicated-copy meaning: {policy.replicated_copy}. Working-space overhead: {policy.staging_overhead:.0%}.",
        *(
            ["Dataset extensions loaded from data/extensions/ (hosts, components, chains, incidents, residency, deadlines, transactions)."]
            if catalog.extensions.get("present") else []
        ),
        ("One exclusive transfer lane per endpoint. RTO upper sensitivity is 125% of nominal."
         if policy.bandwidth_sharing == "exclusive_lane" else
         "Fair-share bandwidth across concurrent transfers on shared endpoints (event-driven redistribution). "
         "RTO upper sensitivity is 125% of nominal."),
        *(
            [f"Restore locality factor: {policy.restore_locality_factor:.2f} (models deduplication/chunk "
             "fragmentation slowdown on transfer rate; default 1.0 is unpenalized)."]
            if policy.restore_locality_factor < 1.0 else []
        ),
        f"Time model constants (not derived from any paper or the organiser data): retrieval "
        f"{RETRIEVAL_SECONDS} s, validation {VALIDATION_SECONDS} s, processing "
        f"{PROCESSING_BYTES_PER_SECOND // 1_000_000} MB/s.",
    ]
    effective_inputs = {
        "request": request.model_dump(mode="json"), "requested": sorted(requested),
        "affected": sorted(affected), "unavailable": sorted(unavailable),
        "targets": {
            key: {"available_bytes": target.available_bytes, "host_available_bytes": target.host_available_bytes,
                  "bandwidth_mbps": target.bandwidth_mbps,
                  "slots": target.slots, "network_available": target.network_available,
                  "credential_available": target.credential_available}
            for key, target in targets.items()
        },
        "unavailable_targets": list(scenario.unavailable_targets), "unavailable_regions": list(scenario.unavailable_regions),
        "required_target_type": scenario.target_kind, "compromise_time": utc(scenario.compromise) if scenario.compromise else None,
        "cutoffs": {code: utc(moment) for code, moment in cutoffs.items()}, "key_service_available": key_service,
        "dependencies": {key: list(value) for key, value in graph.items()},
    }
    public = {
        "id": run_id, "catalog_version": catalog.version, "model_version": MODEL_VERSION,
        "scenario_id": scenario.id, "scenario_name": scenario.name, "incident_time": utc(scenario.incident),
        "created_at": utc(now or datetime.now(UTC)), "effective_inputs": effective_inputs,
        "aggregate_status": severity(item.status for item in ordered), "warnings": assumptions,
        "workloads": [item.model_dump() for item in ordered], "schedule": scheduled,
        "duration_bounds": {
            "nominal_s": max((item.completion_s for item in ordered if item.completion_s is not None), default=None),
            "upper_s": max((item.upper_completion_s for item in ordered if item.upper_completion_s is not None), default=None),
        },
        "coverage": {
            "scheduled": len(reservations), "blocked": len(ordered) - len(reservations), "total": len(ordered),
            "blocked_workload_ids": sorted(key for key in results if key not in reservations),
        },
        "actions": actions,
        "analysis": run_analysis(
            results, graph, reservations, effective_inputs, MODEL_VERSION, scenario,
            {key: priorities[key] for key in results},
        ),
    }
    return ComputedPlan(public, decisions)
