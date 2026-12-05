"""Build an in-memory synthetic dataset shaped like the organiser's data.zip."""

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from random import Random

from . import GENERATOR_VERSION
from .shapes import (
    APPLICATIONS, DEPENDENCY_TYPES, INTEGRITY_WEIGHTS, JOB_FAILURE_REASONS, JOB_STATUS_WEIGHTS,
    OWNERS, PLATFORMS, POINTS_PER_WORKLOAD, POLICY_TIERS, PROFILES, REGIONS, SCAN_WEIGHTS,
    SIZE_MAX_GB, SIZE_MIN_GB, SIZE_MODE_GB, TARGETS, TIERS, cycle, weighted_choice,
)

INCIDENT_TIME = datetime(2026, 11, 25, 18, 3, 40, tzinfo=UTC)


def iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


@dataclass
class Dataset:
    seed: int
    profile: str
    generator_version: str = GENERATOR_VERSION
    workloads: list[dict] = field(default_factory=list)
    policies: list[dict] = field(default_factory=list)
    jobs: list[dict] = field(default_factory=list)
    points: list[dict] = field(default_factory=list)
    dependencies: list[dict] = field(default_factory=list)
    targets: list[dict] = field(default_factory=list)
    scenarios: list[dict] = field(default_factory=list)
    extensions: dict[str, list[dict]] = field(default_factory=dict)


def build_targets() -> list[dict]:
    return [
        {
            "target_id": tid, "target_name": name, "target_type": kind, "region": region,
            "capacity_tb": str(capacity), "used_tb": "0", "available_tb": str(capacity),
            "bandwidth_mbps": str(bandwidth), "concurrent_recoveries": str(concurrent),
            "isolated": str(isolated), "immutable": str(immutable), "enabled": "True",
        }
        for tid, name, kind, region, capacity, bandwidth, concurrent, isolated, immutable in TARGETS
    ]


def build_workloads(rng: Random, count: int) -> list[dict]:
    platforms = cycle(PLATFORMS, count, rng)
    regions = cycle(REGIONS, count, rng)
    tiers = cycle(TIERS, count, rng)
    applications = cycle(APPLICATIONS, count, rng)
    owners = cycle(OWNERS, count, rng)
    rpo_by_tier = {"Tier-1": (15, 30), "Tier-2": (60, 120), "Tier-3": (720, 1440)}
    rto_by_tier = {"Tier-1": (60, 120, 240), "Tier-2": (240, 480), "Tier-3": (720, 2880)}
    workloads = []
    for index in range(1, count + 1):
        tier = tiers[index - 1]
        size_gb = round(rng.triangular(SIZE_MIN_GB, SIZE_MAX_GB, SIZE_MODE_GB) / 10) * 10
        workloads.append({
            "workload_id": f"WL{index:03d}",
            "workload_name": f"{applications[index - 1]} Service {index}",
            "application": applications[index - 1],
            "environment": "Non-Production" if rng.random() < 0.1 else "Production",
            "platform": platforms[index - 1],
            "criticality": tier,
            "data_size_gb": str(size_gb),
            "rpo_minutes": str(rng.choice(rpo_by_tier[tier])),
            "rto_minutes": str(rng.choice(rto_by_tier[tier])),
            "business_owner": owners[index - 1],
            "region": regions[index - 1],
        })
    return workloads


def build_policies(rng: Random, workloads: list[dict]) -> list[dict]:
    weights = [(name, weight) for name, _, _, weight in POLICY_TIERS]
    by_name = {name: (interval, retention) for name, interval, retention, _ in POLICY_TIERS}
    policies = []
    for index, workload in enumerate(workloads, start=1):
        tier_name = weighted_choice(rng, weights)
        interval_hours, retention_days = by_name[tier_name]
        disabled = index == len(workloads) and len(workloads) >= 10  # exercise POLICY_DISABLED once, deterministically
        policies.append({
            "policy_id": f"POL{index:03d}", "workload_id": workload["workload_id"], "policy_name": tier_name,
            "backup_frequency": {"Gold-Daily": "Daily", "Silver-Weekly": "Weekly", "Bronze-Monthly": "Monthly"}[tier_name],
            "interval_hours": str(interval_hours), "retention_days": str(retention_days),
            "backup_type": "Incremental", "full_backup_day": "Sunday",
            "encryption_enabled": "True", "immutability_enabled": "True" if tier_name == "Gold-Daily" else "False",
            "verification_enabled": "True", "enabled": "False" if disabled else "True",
        })
    return policies


def build_jobs_and_points(rng: Random, workloads: list[dict], policies: list[dict], targets: list[dict]):
    policy_by_workload = {item["workload_id"]: item for item in policies}
    target_weights = [("TGT001", 35), ("TGT002", 35), ("TGT003", 20), ("TGT004", 10)]
    jobs, points = [], []
    job_seq = point_seq = 0
    for workload in workloads:
        policy = policy_by_workload[workload["workload_id"]]
        interval_hours = int(policy["interval_hours"])
        retention_days = int(policy["retention_days"])
        max_age_steps = max(POINTS_PER_WORKLOAD * 3, int(retention_days * 24 / interval_hours * 1.5) + 1)
        ages = sorted(rng.sample(range(max_age_steps), min(POINTS_PER_WORKLOAD, max_age_steps)))
        # A7 drift: give about 30% of workloads one unusual backup size (Z-score > 3 against
        # that workload's own job sizes), e.g. a ransomware-style encryption spike.
        outlier_step = rng.choice(ages) if ages and rng.random() < 0.3 else None
        for step in ages:
            job_seq += 1
            point_time = INCIDENT_TIME - timedelta(hours=interval_hours * step)
            status = weighted_choice(rng, JOB_STATUS_WEIGHTS)
            job_id = f"{workload['workload_id']}-JOB{job_seq:04d}"
            target_id = weighted_choice(rng, target_weights)
            fraction = rng.uniform(0.01, 0.08)
            if step == outlier_step:
                fraction *= rng.uniform(8, 12)
            size_gb = round(int(workload["data_size_gb"]) * fraction, 2)
            error_code = weighted_choice(rng, JOB_FAILURE_REASONS) if status == "FAILED" else ""
            jobs.append({
                "job_id": job_id, "workload_id": workload["workload_id"], "policy_id": policy["policy_id"],
                "start_time": iso(point_time - timedelta(minutes=5)), "end_time": iso(point_time),
                "status": status, "backup_type": policy["backup_type"], "backup_size_gb": str(size_gb),
                "duration_minutes": "5", "target_id": target_id, "error_code": error_code,
            })
            if status != "SUCCESS":
                continue  # a missed/failed window: no recovery point, matching the real archive's drift
            point_seq += 1
            isolated = rng.random() < 0.53  # ~789/1499 in the real archive
            jobs_target_is_vault = target_id == "TGT004"
            points.append({
                "recovery_point_id": f"{workload['workload_id']}-RP{point_seq:04d}", "workload_id": workload["workload_id"],
                "job_id": job_id, "created_time": iso(point_time), "backup_type": policy["backup_type"],
                "backup_size_gb": str(size_gb), "integrity_status": weighted_choice(rng, INTEGRITY_WEIGHTS),
                "malware_scan_status": weighted_choice(rng, SCAN_WEIGHTS),
                "immutable": str(policy["immutability_enabled"] == "True" and rng.random() < 0.7),
                "replicated": str(rng.random() < 0.6),
                "isolated_copy": str(isolated or jobs_target_is_vault),
            })
    return jobs, points


def build_dependencies(rng: Random, workloads: list[dict]) -> list[dict]:
    if len(workloads) < 3:
        return []
    ids = [item["workload_id"] for item in workloads]
    hub = ids[0]  # mirrors WL009's role: one identity-like prerequisite for several workloads
    dependents = rng.sample(ids[1:], max(1, len(ids) // 3))
    edges, seen, seq = [], set(), 0
    for dependent in dependents:
        seq += 1
        edges.append({
            "dependency_id": f"DEP{seq:03d}", "workload_id": dependent, "depends_on_workload_id": hub,
            "dependency_type": "Identity",
        })
        seen.add((dependent, hub))
    remaining = [item for item in ids if item not in (hub,)]
    for index in range(1, min(3, len(remaining))):
        dependent, prerequisite = remaining[index], remaining[index - 1]
        if dependent == prerequisite or (dependent, prerequisite) in seen:
            continue
        seq += 1
        edges.append({
            "dependency_id": f"DEP{seq:03d}", "workload_id": dependent, "depends_on_workload_id": prerequisite,
            "dependency_type": rng.choice(DEPENDENCY_TYPES),
        })
        seen.add((dependent, prerequisite))
    if len(ids) >= 6:
        # A5: an explicit injected cycle (two nodes depending on each other), isolated from the
        # hub graph above so it blocks only its own pair and whatever depends on them.
        a, b = ids[4], ids[5]
        if (a, b) not in seen and (b, a) not in seen:
            seq += 1
            edges.append({"dependency_id": f"DEP{seq:03d}", "workload_id": a, "depends_on_workload_id": b,
                           "dependency_type": "Application"})
            seq += 1
            edges.append({"dependency_id": f"DEP{seq:03d}", "workload_id": b, "depends_on_workload_id": a,
                           "dependency_type": "Application"})
    return edges


def by_platform(workloads: list[dict], *platforms: str) -> list[str]:
    return [item["workload_id"] for item in workloads if item["platform"] in platforms]


def build_scenarios(rng: Random, workloads: list[dict], dependencies: list[dict]) -> list[dict]:
    ids = [item["workload_id"] for item in workloads]
    compromise = INCIDENT_TIME - timedelta(hours=12)
    scenarios = []

    cyber_targets = ids[:min(4, len(ids))]
    scenarios.append({
        "scenario_id": "SCN-RANSOMWARE", "scenario_name": "Ransomware Attack", "scenario_type": "RANSOMWARE",
        "description": "Simulated ransomware incident affecting production workloads.",
        "incident_time": iso(INCIDENT_TIME), "compromise_start_time": iso(compromise),
        "affected_workloads": cyber_targets, "required_target_type": "Isolated Vault",
        "require_immutable": True, "require_verified_integrity": True, "require_clean_malware_scan": True,
    })

    linux_ids = by_platform(workloads, "Linux")
    if linux_ids:
        scenarios.append({
            "scenario_id": "SCN-DELETION", "scenario_name": "Accidental File Deletion",
            "scenario_type": "ACCIDENTAL_DELETION",
            "description": "A Linux/file workload had data accidentally deleted.",
            "incident_time": iso(INCIDENT_TIME), "affected_workloads": linux_ids[:1],
        })

    db_ids = by_platform(workloads, "Oracle", "PostgreSQL", "SQL Server")
    if db_ids:
        scenarios.append({
            "scenario_id": "SCN-CORRUPTION", "scenario_name": "Database Corruption",
            "scenario_type": "DATABASE_CORRUPTION",
            "description": "Simulated database corruption with a known corruption cutoff.",
            "incident_time": iso(INCIDENT_TIME), "compromise_start_time": iso(INCIDENT_TIME - timedelta(hours=2)),
            "affected_workloads": db_ids[:1], "require_verified_integrity": True,
        })

    vm_k8s_ids = by_platform(workloads, "Kubernetes", "VMware")
    if vm_k8s_ids:
        scenarios.append({
            "scenario_id": "SCN-WORKLOAD-LOSS", "scenario_name": "VM/Kubernetes Workload Loss",
            "scenario_type": "WORKLOAD_LOSS",
            "description": "A Kubernetes or VMware workload and its backing volume were lost.",
            "incident_time": iso(INCIDENT_TIME), "affected_workloads": vm_k8s_ids[:2],
        })

    if len(ids) >= 6:
        scenarios.append({
            "scenario_id": "SCN-CYCLE", "scenario_name": "Circular Dependency",
            "scenario_type": "CIRCULAR_DEPENDENCY",
            "description": "Two workloads depend on each other; recovery must detect and report the cycle.",
            "incident_time": iso(INCIDENT_TIME), "affected_workloads": [ids[4], ids[5]],
        })

    if len(ids) >= 3:
        scenarios.append({
            "scenario_id": "SCN-COMPONENT-DOWN", "scenario_name": "Component Unavailable",
            "scenario_type": "COMPONENT_UNAVAILABLE",
            "description": "A named infrastructure component (see extensions/components.csv) is down; "
                            "modelled here as its target being unavailable.",
            "incident_time": iso(INCIDENT_TIME), "affected_workloads": ids[:2],
            "unavailable_targets": ["TGT002"],
        })
        scenarios.append({
            "scenario_id": "SCN-HOST-CAPACITY", "scenario_name": "Host Capacity Shortage",
            "scenario_type": "CAPACITY_SHORTAGE",
            "description": "Destination host/repository capacity is short of what recovery needs "
                            "(see extensions/hosts.csv for the per-host figure once the engine reads it).",
            "incident_time": iso(INCIDENT_TIME), "affected_workloads": ids[:1],
            "required_target_type": "Isolated Vault", "default_target_gb": {"TGT004": 1},
        })
    return scenarios


def build_dataset(seed: int, profile: str) -> Dataset:
    if profile not in PROFILES:
        raise ValueError(f"unknown profile {profile!r}; choose one of {sorted(PROFILES)}")
    rng = Random(seed)
    count = PROFILES[profile]
    targets = build_targets()
    workloads = build_workloads(rng, count)
    policies = build_policies(rng, workloads)
    jobs, points = build_jobs_and_points(rng, workloads, policies, targets)
    dependencies = build_dependencies(rng, workloads)
    scenarios = build_scenarios(rng, workloads, dependencies)
    dataset = Dataset(seed=seed, profile=profile, workloads=workloads, policies=policies, jobs=jobs,
                       points=points, dependencies=dependencies, targets=targets, scenarios=scenarios)
    from .extensions import build_extensions
    dataset.extensions = build_extensions(rng, dataset)
    return dataset
