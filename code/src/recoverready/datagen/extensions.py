"""Extension tables (data/extensions/) — new fields the current loader ignores.

Order matches the issue's contract: copies, incidents, components, hosts, chains,
residency, transactions, deadlines.
"""

from datetime import timedelta
from random import Random

from .generate import INCIDENT_TIME, iso


def build_copies(dataset) -> list[dict]:
    job_by_id = {job["job_id"]: job for job in dataset.jobs}
    rows = []
    for point in dataset.points:
        job = job_by_id[point["job_id"]]
        rows.append({
            "copy_id": f"{point['recovery_point_id']}-COPY1", "recovery_point_id": point["recovery_point_id"],
            "target_id": job["target_id"], "ready_time": point["created_time"],
            "immutable": point["immutable"], "isolated": point["isolated_copy"],
        })
    return rows


def build_incidents(dataset) -> list[dict]:
    rows = []
    for scenario in dataset.scenarios:
        corruption = scenario.get("compromise_start_time", "")
        deletion = scenario["incident_time"] if scenario["scenario_type"] == "ACCIDENTAL_DELETION" else ""
        if corruption or deletion:
            rows.append({"scenario_id": scenario["scenario_id"], "corruption_time": corruption, "deletion_time": deletion})
    return rows


def build_components(rng: Random, dataset) -> list[dict]:
    types = ("host", "dns", "cluster", "network", "storage", "credential", "kms")
    rows = [{
        "component_id": "COMP001", "target_id": "TGT002", "workload_id": "",
        "type": "network", "status": "DOWN",
    }]
    for index, target in enumerate(dataset.targets, start=2):
        rows.append({
            "component_id": f"COMP{index:03d}", "target_id": target["target_id"], "workload_id": "",
            "type": rng.choice(types), "status": "DEGRADED" if rng.random() < 0.15 else "UP",
        })
    return rows


def build_hosts(dataset) -> list[dict]:
    overrides = {"TGT004": 1}  # intentionally short, pairs with SCN-HOST-CAPACITY
    platforms = {
        "TGT001": "*", "TGT002": "Linux;Windows", "TGT003": "*",
        "TGT004": "Linux;Windows;Oracle;PostgreSQL;SQL Server;Kubernetes;VMware",
    }
    return [{
        "target_id": target["target_id"],
        "host_available_gb": str(overrides.get(target["target_id"], int(target["capacity_tb"]) * 1000)),
        "platforms": platforms.get(target["target_id"], "*"),
    } for target in dataset.targets]


def build_chains(rng: Random, dataset) -> list[dict]:
    by_workload: dict[str, list[dict]] = {}
    for point in dataset.points:
        by_workload.setdefault(point["workload_id"], []).append(point)
    rows = []
    for points in by_workload.values():
        ordered = sorted(points, key=lambda item: item["created_time"])
        base = ordered[0]["recovery_point_id"]
        for index, point in enumerate(ordered):
            has_chain = index > 0 and rng.random() < 0.2
            rows.append({
                "recovery_point_id": point["recovery_point_id"],
                "parent_point_id": ordered[index - 1]["recovery_point_id"] if has_chain else "",
                "base_point_id": base if has_chain else "", "log_from": ordered[index - 1]["created_time"] if has_chain else "",
                "log_to": point["created_time"] if has_chain else "",
            })
    return rows


def build_residency(dataset) -> list[dict]:
    return [{
        "workload_id": workload["workload_id"],
        "allowed_regions": workload["region"] if workload["region"] == "US" else f"{workload['region']};US",
    } for workload in dataset.workloads]


def build_transactions(rng: Random, dataset) -> list[dict]:
    db_platforms = {"Oracle", "PostgreSQL", "SQL Server"}
    rows = []
    for workload in dataset.workloads:
        if workload["platform"] not in db_platforms:
            continue
        for index in range(1, 4):
            posted = INCIDENT_TIME - timedelta(minutes=rng.randint(1, 240))
            rows.append({
                "workload_id": workload["workload_id"], "txn_id": f"{workload['workload_id']}-TXN{index:03d}",
                "idempotency_key": f"{workload['workload_id']}-IDEMP{index:03d}",
                "amount_cents": str(rng.randint(100, 500_000)),
                "status": "POSTED" if rng.random() < 0.9 else "FAILED", "posted_at": iso(posted),
            })
    return rows


def build_deadlines(dataset) -> list[dict]:
    return [{
        "workload_id": workload["workload_id"], "deadline_utc": iso(INCIDENT_TIME + timedelta(minutes=int(workload["rto_minutes"]) * 2)),
    } for workload in dataset.workloads if workload["criticality"] == "Tier-1"]


def build_extensions(rng: Random, dataset) -> dict[str, list[dict]]:
    return {
        "copies": build_copies(dataset),
        "incidents": build_incidents(dataset),
        "components": build_components(rng, dataset),
        "hosts": build_hosts(dataset),
        "chains": build_chains(rng, dataset),
        "residency": build_residency(dataset),
        "transactions": build_transactions(rng, dataset),
        "deadlines": build_deadlines(dataset),
    }
