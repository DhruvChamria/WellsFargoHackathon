"""Read-only mock integrations and the ordered runbook. Every value comes from the synthetic catalog."""

from .catalog import Catalog, utc

REINTEGRATION_GATES = [
    "Offline integrity and malware checks on the recovered data",
    "Verify the network paths that exist now, not only those on the diagram",
    "Two-person approval for use of the isolated vault",
    "Application validation inside the isolated environment",
    "Credentials rotated and access reviewed",
    "Owner approval before any connection to other systems",
    "Monitored reconnection with a defined rollback",
]


def cmdb(catalog: Catalog) -> list[dict]:
    return [{
        "ci_id": key, "name": w.name, "application": w.application, "environment": w.environment,
        "platform": w.platform, "tier": w.priority, "region": w.region, "owner": w.owner,
        "depends_on": list(catalog.dependencies.get(key, ())),
    } for key, w in sorted(catalog.workloads.items()) if not key.startswith("FX-")]


def backup_platform(catalog: Catalog) -> list[dict]:
    rows = []
    for policy in sorted(catalog.policies.values(), key=lambda p: p.id):
        if policy.workload_id.startswith("FX-"):
            continue
        jobs = [j for j in catalog.jobs.values() if j.policy_id == policy.id]
        last = max((j.end for j in jobs if j.status == "SUCCESS"), default=None)
        rows.append({
            "policy_id": policy.id, "workload_id": policy.workload_id, "interval_hours": policy.interval_hours,
            "retention_days": policy.retention_days, "enabled": policy.enabled, "encryption": policy.encryption,
            "jobs": len(jobs), "failed_jobs": sum(j.status == "FAILED" for j in jobs),
            "warning_jobs": sum(j.status == "WARNING" for j in jobs),
            "last_success": None if last is None else utc(last),
        })
    return rows


def monitoring(catalog: Catalog) -> list[dict]:
    alerts = []
    for job in sorted(catalog.jobs.values(), key=lambda j: (-j.end.timestamp(), j.id)):
        if job.status == "FAILED":
            alerts.append({"alert_id": f"ALERT-{job.id}", "workload_id": job.workload_id, "at": utc(job.end),
                           "severity": "WARNING", "summary": f"Backup failed: {job.error_code or 'no code'}"})
        if len(alerts) == 50:
            break
    return alerts


def tickets(run: dict) -> list[dict]:
    """Proposed tickets for the findings of one run. Nothing is sent anywhere."""
    return [{
        "proposed_id": f"MOCK-{run['id'][:8]}-{item['workload_id']}", "workload_id": item["workload_id"],
        "priority": "P1" if item["status"] == "BLOCKED" else "P2", "reasons": item["reasons"],
        "owner_role": (item.get("impact") or {}).get("owner_role", "Application owner"),
        "next_action": (item.get("impact") or {}).get("next_action", ""),
    } for item in run["workloads"] if item["status"] != "MET"]


def runbook(run: dict) -> dict:
    by_id = {item["workload_id"]: item for item in run["workloads"]}
    steps = []
    for number, key in enumerate(run["schedule"], 1):
        item = by_id[key]
        checks = (item.get("insights") or {}).get("validation_profile", [])
        platform_checks = []
        if "Kubernetes" in (item.get("insights") or {}).get("protectability", {}).get("method", "") or \
                "readiness probe" in checks:
            platform_checks.append("Recovery credentials must not live only inside the cluster being recovered")
        steps.append({
            "step": number, "wave": item["wave"], "workload_id": key, "name": item["name"],
            "start_s": item["start_s"], "complete_s": item["completion_s"],
            "pre_checks": ["Confirm the recovery point and its scan evidence", "Confirm destination reachability, "
                           "capacity and credentials", "Confirm prerequisites passed validation", *platform_checks],
            "action": f"Recover {item['point_id']} from {item['source_id']} to {item['target_id']}",
            "validation": checks, "on_failure": "Hold dependent workloads and escalate to the action owner.",
        })
    return {
        "run_id": run["id"], "steps": steps, "reintegration_gates": REINTEGRATION_GATES,
        "blocked": [{"workload_id": i["workload_id"], "reasons": i["reasons"], "actions": i["actions"]}
                    for i in run["workloads"] if i["workload_id"] not in run["schedule"]],
        "cleanup": ["Remove temporary recovery copies", "Record observed times against the forecast"],
        "label": "Plan only. No step is executed by this simulator.",
    }
