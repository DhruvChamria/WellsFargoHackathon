"""Read the organizer archive without extracting or modifying it."""

import csv
import hashlib
import io
import json
import os
import re
import zipfile
from collections import defaultdict
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from .models import Job, Point, Policy, Scenario, Target, Workload

ROOT = Path(__file__).resolve().parents[3]
ARCHIVE = ROOT / "docs" / "Data and FAQs" / "data.zip"
OVERLAY = Path(__file__).parent / "data" / "overlay-v1.json"
GB = 10**9
TB = 10**12
IDENTIFIER = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
SCHEMAS = {
    "workloads": """workload_id workload_name application environment platform criticality
        data_size_gb rpo_minutes rto_minutes business_owner region""",
    "backup_policies": """policy_id workload_id policy_name backup_frequency interval_hours
        retention_days backup_type full_backup_day encryption_enabled immutability_enabled verification_enabled enabled""",
    "backup_history": """job_id workload_id policy_id start_time end_time status backup_type
        backup_size_gb duration_minutes target_id error_code""",
    "recovery_points": """recovery_point_id workload_id job_id created_time backup_type backup_size_gb
        integrity_status malware_scan_status immutable replicated isolated_copy""",
    "dependencies": "dependency_id workload_id depends_on_workload_id dependency_type",
    "recovery_targets": """target_id target_name target_type region capacity_tb used_tb available_tb
        bandwidth_mbps concurrent_recoveries isolated immutable enabled""",
}


class CatalogError(ValueError):
    """The supplied catalog cannot be interpreted without losing evidence."""


@dataclass(frozen=True)
class Catalog:
    version: str
    workloads: dict[str, Workload]
    policies: dict[str, Policy]
    jobs: dict[str, Job]
    points: dict[str, Point]
    targets: dict[str, Target]
    scenarios: dict[str, Scenario]
    dependencies: dict[str, tuple[str, ...]]
    points_by_workload: dict[str, tuple[Point, ...]]
    failed_by_workload: dict[str, tuple[Job, ...]]
    organizer_counts: dict[str, int]
    provenance: str
    extensions: dict = field(default_factory=dict)

    def public(self) -> dict:
        return {
            "version": self.version,
            "workloads": [asdict(item) for item in self.workloads.values()],
            "policies": [asdict(item) for item in self.policies.values()],
            "targets": [asdict(item) for item in self.targets.values()],
            "scenarios": [asdict(item) for item in self.scenarios.values()],
            "dependencies": self.dependencies,
            "defaults": {"scenario_id": "FX-DELETION", "size_unit": "decimal GB", "time_unit": "seconds"},
            "organizer_counts": self.organizer_counts,
            "provenance": self.provenance,
        }


def utc(value: datetime) -> str:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def instant(value: str) -> datetime:
    result = datetime.fromisoformat(value)
    if result.tzinfo is None:
        raise ValueError("timestamp requires a timezone")
    return result.astimezone(UTC)


def number(value: str | int | float, scale: int = 1) -> int | float:
    try:
        parsed = Decimal(str(value))
    except InvalidOperation as exc:
        raise ValueError("expected a nonnegative decimal number") from exc
    if not parsed.is_finite() or parsed < 0:
        raise ValueError("expected a nonnegative decimal number")
    scaled = parsed * scale
    if scaled == scaled.to_integral_value():
        return int(scaled)
    if scale != 1:
        raise ValueError("byte value must be integral")
    result = float(scaled)
    if result == float("inf"):
        raise ValueError("numeric value out of range")
    return result


def integer(value: str, minimum: int = 0) -> int:
    result = number(value)
    if not isinstance(result, int) or result < minimum:
        raise ValueError(f"expected an integer of at least {minimum}")
    return result


def flag(value: str) -> bool:
    if value.lower() not in ("true", "false"):
        raise ValueError("boolean must be true or false")
    return value.lower() == "true"


def enum(value: str, *allowed: str, default: str | None = None) -> str:
    if not value and default is not None:
        return default
    if value not in allowed:
        raise ValueError(f"invalid state {value!r}")
    return value


def csv_rows(archive: zipfile.ZipFile, name: str):
    member = f"data/{name}.csv"
    content = archive.read(member).decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(content))
    if not reader.fieldnames or sorted(reader.fieldnames) != sorted(SCHEMAS[name].split()):
        raise CatalogError(f"{member}:1: unexpected header")
    optional = {"error_code", "integrity_status", "malware_scan_status"}
    for raw in reader:
        try:
            if None in raw or any(value is None for value in raw.values()):
                raise ValueError("incorrect column count")
            row = {key: value.strip() for key, value in raw.items()}
            for key, value in row.items():
                if not value and key not in optional:
                    raise ValueError(f"{key}: required value is empty")
                if (key.endswith("_id") and not IDENTIFIER.fullmatch(value)):
                    raise ValueError(f"{key}: invalid identifier")
            yield row, f"{member}:{reader.line_num}"
        except ValueError as exc:
            raise CatalogError(f"{member}:{reader.line_num}: {exc}") from exc


def indexed(archive, name, parse):
    result = {}
    for row, position in csv_rows(archive, name):
        try:
            item = parse(row)
            if item.id in result:
                raise ValueError(f"duplicate identifier {item.id}")
            result[item.id] = item
        except (KeyError, ValueError) as exc:
            raise CatalogError(f"{position}: {exc}") from exc
    return result


def parse_workload(row):
    return Workload(
        row["workload_id"], row["workload_name"], row["application"], row["environment"],
        row["platform"], int(enum(row["criticality"], "Tier-1", "Tier-2", "Tier-3")[-1]),
        number(row["data_size_gb"], GB), integer(row["rpo_minutes"], 1), integer(row["rto_minutes"], 1),
        row["business_owner"], row["region"],
    )


def parse_policy(row):
    return Policy(
        row["policy_id"], row["workload_id"], row["policy_name"], row["backup_frequency"],
        number(row["interval_hours"]), integer(row["retention_days"], 1),
        row["backup_type"], row["full_backup_day"], flag(row["encryption_enabled"]),
        flag(row["immutability_enabled"]), flag(row["verification_enabled"]), flag(row["enabled"]),
    )


def parse_job(row, workloads, policies, targets):
    workload, policy, target = row["workload_id"], row["policy_id"], row["target_id"]
    start, end = instant(row["start_time"]), instant(row["end_time"])
    if workload not in workloads or policy not in policies or target not in targets:
        raise ValueError("invalid workload_id, policy_id or target_id reference")
    if policies[policy].workload_id != workload or end < start:
        raise ValueError("job policy workload or timestamps disagree")
    return Job(
        row["job_id"], workload, policy, target, start, end,
        enum(row["status"], "SUCCESS", "WARNING", "FAILED"), row["backup_type"],
        number(row["backup_size_gb"], GB), number(row["duration_minutes"]), row["error_code"] or None,
    )


def parse_point(row, jobs):
    job = jobs.get(row["job_id"])
    created = instant(row["created_time"])
    if job is None or job.workload_id != row["workload_id"] or created < job.end:
        raise ValueError("point job_id, workload_id or created_time disagrees")
    return Point(
        row["recovery_point_id"], job.workload_id, job.id, created, row["backup_type"],
        number(row["backup_size_gb"], GB),
        enum(row["integrity_status"], "VERIFIED", "FAILED", "NOT_VERIFIED", "UNKNOWN", default="UNKNOWN"),
        enum(row["malware_scan_status"], "CLEAN", "SUSPICIOUS", "NOT_SCANNED", "UNKNOWN", default="UNKNOWN"),
        flag(row["immutable"]), flag(row["replicated"]), flag(row["isolated_copy"]),
    )


def parse_target(row, platforms):
    total, used, available = (number(row[field], TB) for field in ("capacity_tb", "used_tb", "available_tb"))
    if used + available > total:
        raise ValueError("used and available bytes exceed capacity")
    key = row["target_id"]
    return Target(
        key, row["target_name"], row["target_type"], row["region"], total, used, available,
        number(row["bandwidth_mbps"]), integer(row["concurrent_recoveries"]),
        flag(row["isolated"]), flag(row["immutable"]), flag(row["enabled"]), tuple(platforms[key]),
    )


def parse_scenario(row, workloads, targets, fixture=False):
    incident = instant(row.get("incident_time", "2026-11-25T12:00:00Z") if fixture else row["incident_time"])
    compromise = instant(row["compromise_start_time"]) if row.get("compromise_start_time") else None
    if compromise is not None and compromise >= incident:
        raise ValueError("compromise_start_time must precede incident_time")

    def members(key, valid_ids=None):
        values = row.get(key, [])
        if not isinstance(values, list) or any(not isinstance(value, str) or not value for value in values):
            raise ValueError(f"{key} must contain nonempty strings")
        if len(values) != len(set(values)) or (valid_ids is not None and set(values) - valid_ids.keys()):
            raise ValueError(f"{key} has duplicate or unknown entries")
        return tuple(values)

    flags = [row.get(key, False) for key in (
        "require_immutable", "require_verified_integrity", "require_clean_malware_scan",
    )]
    for key in ("scenario_id", "scenario_name", "description", "scenario_type"):
        if not isinstance(row[key], str) or not row[key].strip():
            raise ValueError(f"{key} must be nonempty")
    affected = members("affected_workloads", workloads)
    if any(type(value) is not bool for value in flags) or not affected:
        raise ValueError("invalid scenario flags or empty affected workload list")
    kind = "Fixture Vault" if fixture else row.get("required_target_type")
    if kind is not None and not isinstance(kind, str):
        raise ValueError("required_target_type must be text or null")
    default_capacity = row.get("default_target_gb", {})
    if set(default_capacity) - targets.keys() or any(number(value) != value for value in default_capacity.values()):
        raise ValueError("invalid target capacity override")
    return Scenario(
        row["scenario_id"], row["scenario_name"], row["description"], row["scenario_type"], incident,
        affected, compromise, kind, members("unavailable_regions"), members("unavailable_targets", targets),
        *flags, default_capacity, row.get("components_down", {}), tuple(row.get("services_down", ())),
        row.get("extra_dependencies", {}),
    )


def extend_fixtures(overlay, workloads, policies, jobs, points, targets, dependencies):
    fixture_platforms = ("Linux", "SQLite", "Kubernetes")
    targets["FX-BACKUP"] = Target(
        "FX-BACKUP", "Sealed fixture repository", "Fixture Source", "Sandbox", GB, 0, GB,
        100, 2, True, True, True, fixture_platforms, False,
    )
    targets["FX-VAULT"] = Target(
        "FX-VAULT", "Isolated rehearsal vault", "Fixture Vault", "Sandbox", GB, 0, GB,
        100, 2, True, True, True, fixture_platforms,
    )
    for row in overlay["fixtures"]:
        key = row["id"]
        workload = Workload(
            key, row["name"], "RecoverReady fixtures", "Synthetic rehearsal", row["platform"],
            row["priority"], row["bytes"], row["rpo"], row["rto"], "Rehearsal operator", "Sandbox", row["fixture"],
        )
        workloads[key] = workload
        gold = row["tier"] == "Gold"
        policy = Policy(
            f"{key}-POL", key, row["tier"], "Every 15 minutes" if gold else "Hourly", 0.25 if gold else 1,
            7 if gold else 30, "Full", "Daily", True, gold, True, True,
        )
        policies[policy.id] = policy
        for raw in row["points"]:
            index = raw["version"]
            timestamp = instant(raw["time"])
            job = Job(
                f"{key}-JOB-{index}", key, policy.id, "FX-BACKUP", timestamp, timestamp, "SUCCESS",
                "Full", workload.size_bytes, 0, None,
            )
            jobs[job.id] = job
            point = Point(
                f"{key}-P{index}", key, job.id, timestamp, "Full", workload.size_bytes,
                raw.get("integrity", "VERIFIED"), raw.get("scan", "CLEAN"), raw.get("immutable", gold),
                False, True, True, index if workload.fixture else None,
            )
            points[point.id] = point
    for key, values in overlay["dependencies"].items():
        dependencies[key] = tuple(values)


def default_archive() -> Path:
    """RR_DATASET overrides the archive path (e.g. a generated dataset.zip); unset -> organiser data."""
    override = os.environ.get("RR_DATASET")
    return Path(override) if override else ARCHIVE


def optional_extension_rows(archive: zipfile.ZipFile, name: str) -> list[dict[str, str]]:
    path = f"data/extensions/{name}.csv"
    if path not in archive.namelist():
        return []
    text = io.StringIO(archive.read(path).decode("utf-8-sig"))
    return list(csv.DictReader(text))


def apply_extensions(
    archive: zipfile.ZipFile, workloads: dict[str, Workload], targets: dict[str, Target],
    points: dict[str, Point], scenarios: dict[str, Scenario],
) -> dict:
    """Optionally consume data/extensions/*.csv produced by recoverready.datagen.
    No-op when data/extensions/ is absent (organiser archive remains completely unchanged).
    """
    ext: dict = {
        "present": False, "chains": {}, "incidents": {}, "residency": {},
        "deadlines": {}, "transactions": {}, "degraded_components": [], "services_down": [],
    }
    component_field = {
        "network": "network_available", "dns": "dns_available", "host": "host_reachable",
        "cluster": "compute_available", "storage": "storage_available", "credential": "credential_available",
    }
    for row in optional_extension_rows(archive, "hosts"):
        ext["present"] = True
        tid = row.get("target_id", "")
        if tid in targets:
            changes = {}
            if row.get("host_available_gb"):
                changes["host_available_bytes"] = number(row["host_available_gb"], GB)
            if row.get("platforms"):
                changes["platforms"] = tuple(p.strip() for p in row["platforms"].split(";") if p.strip())
            if changes:
                targets[tid] = replace(targets[tid], **changes)

    for row in optional_extension_rows(archive, "components"):
        ext["present"] = True
        tid, ctype, status = row.get("target_id", ""), row.get("type", "").strip().lower(), row.get("status", "").strip().upper()
        if status == "DOWN":
            if ctype == "kms" and "key_service" not in ext["services_down"]:
                ext["services_down"].append("key_service")
            elif tid in targets and ctype in component_field:
                targets[tid] = replace(targets[tid], **{component_field[ctype]: False})
        elif status == "DEGRADED":
            ext["degraded_components"].append({
                "component_id": row.get("component_id", ""), "target_id": tid,
                "workload_id": row.get("workload_id", ""), "type": ctype, "status": status,
            })

    for row in optional_extension_rows(archive, "chains"):
        ext["present"] = True
        pid = row.get("recovery_point_id", "")
        if pid in points and row.get("base_point_id"):
            points[pid] = replace(points[pid], complete=True)
            ext["chains"][pid] = {
                "parent_point_id": row.get("parent_point_id", ""),
                "base_point_id": row.get("base_point_id", ""),
                "log_from": row.get("log_from", ""),
                "log_to": row.get("log_to", ""),
            }

    for row in optional_extension_rows(archive, "incidents"):
        ext["present"] = True
        sid = row.get("scenario_id", "")
        if sid in scenarios:
            ext["incidents"][sid] = {
                "corruption_time": row.get("corruption_time") or None,
                "deletion_time": row.get("deletion_time") or None,
            }

    for row in optional_extension_rows(archive, "residency"):
        ext["present"] = True
        wid = row.get("workload_id", "")
        if wid in workloads and row.get("allowed_regions"):
            ext["residency"][wid] = [r.strip() for r in row["allowed_regions"].split(";") if r.strip()]

    for row in optional_extension_rows(archive, "deadlines"):
        ext["present"] = True
        wid = row.get("workload_id", "")
        if wid in workloads and row.get("deadline_utc"):
            ext["deadlines"][wid] = row["deadline_utc"]

    txns_by_wl: dict[str, list[dict]] = defaultdict(list)
    for row in optional_extension_rows(archive, "transactions"):
        ext["present"] = True
        wid = row.get("workload_id", "")
        if wid in workloads:
            txns_by_wl[wid].append(row)
    for wid, rows in txns_by_wl.items():
        posted = [r for r in rows if r.get("status") == "POSTED"]
        failed = [r for r in rows if r.get("status") != "POSTED"]
        idem_keys = [r.get("idempotency_key", "").strip() for r in rows if r.get("idempotency_key", "").strip()]
        dup_keys = len(idem_keys) - len(set(idem_keys))
        ext["transactions"][wid] = {
            "total": len(rows), "posted": len(posted), "failed": len(failed),
            "duplicate_idempotency_keys": dup_keys,
            "latest_posted_at": max((r.get("posted_at", "") for r in posted), default=None),
        }
    return ext


def load_catalog(archive_path: Path | bytes | None = None, overlay_path: Path = OVERLAY) -> Catalog:
    if archive_path is None:
        archive_path = default_archive()
    archive_bytes = archive_path if isinstance(archive_path, bytes) else archive_path.read_bytes()
    overlay_bytes = overlay_path.read_bytes()
    overlay = json.loads(overlay_bytes)
    with zipfile.ZipFile(io.BytesIO(archive_bytes)) as archive:
        workloads = indexed(archive, "workloads", parse_workload)
        targets = indexed(archive, "recovery_targets", lambda row: parse_target(row, overlay["platforms"]))
        policies = indexed(archive, "backup_policies", parse_policy)
        for policy in policies.values():
            if policy.workload_id not in workloads:
                raise CatalogError(f"data/backup_policies.csv: {policy.id}: unknown workload ID")
        jobs = indexed(archive, "backup_history", lambda row: parse_job(row, workloads, policies, targets))
        points = indexed(archive, "recovery_points", lambda row: parse_point(row, jobs))
        dependencies = defaultdict(tuple)
        dependency_ids = set()
        for row, position in csv_rows(archive, "dependencies"):
            key, dep, edge = row["workload_id"], row["depends_on_workload_id"], row["dependency_id"]
            if key not in workloads or dep not in workloads or edge in dependency_ids or dep in dependencies[key]:
                raise CatalogError(f"{position}: invalid, duplicate or unbound dependency")
            dependency_ids.add(edge)
            dependencies[key] += (dep,)
        scenarios = {}
        imported = json.loads(archive.read("data/scenarios.json"))
        if not isinstance(imported, list):
            raise CatalogError("data/scenarios.json: expected a list of scenarios")
        for index, row in enumerate(imported, 1):
            try:
                item = parse_scenario(row, workloads, targets)
                if item.id in scenarios:
                    raise ValueError("duplicate scenario ID")
                scenarios[item.id] = item
            except (ValueError, TypeError, KeyError) as exc:
                raise CatalogError(f"data/scenarios.json: item {index}: {exc}") from exc
        extensions = apply_extensions(archive, workloads, targets, points, scenarios)
    counts = {
        "workloads": len(workloads), "policies": len(policies), "jobs": len(jobs), "points": len(points),
       "dependencies": len(dependency_ids), "targets": len(targets), "scenarios": len(scenarios),
    }
    extend_fixtures(overlay, workloads, policies, jobs, points, targets, dependencies)
    for row in overlay["scenarios"]:
        if row.get("organizer_workloads"):
            # These scenarios name organizer IDs. A generated dataset without them simply does not offer them.
            extra = row.get("extra_dependencies", {})
            named = set(row["affected_workloads"]).union(extra, *extra.values())
            if named - workloads.keys():
                continue
        item = parse_scenario(row, workloads, targets, fixture=not row.get("organizer_workloads", False))
        scenarios[item.id] = item
    points_by_workload, failed_by_workload = defaultdict(list), defaultdict(list)
    for item in sorted(points.values(), key=lambda point: (-point.created.timestamp(), point.id)):
        points_by_workload[item.workload_id].append(item)
    for item in sorted(jobs.values(), key=lambda job: (-job.end.timestamp(), job.id)):
        if item.status != "SUCCESS":
            failed_by_workload[item.workload_id].append(item)
    version = hashlib.sha256(archive_bytes + overlay_bytes + b"catalog-schema-1").hexdigest()
    return Catalog(
        version, workloads, policies, jobs, points, targets, scenarios, dict(dependencies),
        {key: tuple(value) for key, value in points_by_workload.items()},
        {key: tuple(value) for key, value in failed_by_workload.items()},
        counts, overlay["provenance"], extensions,
    )
