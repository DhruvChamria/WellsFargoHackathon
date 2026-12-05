"""manifest.json (seed, generator version, per-file SHA-256, row counts) and verify()."""

import csv
import hashlib
import io
import json
import zipfile

from . import GENERATOR_VERSION


class VerifyError(ValueError):
    """The dataset does not match its manifest, or a cross-file ID is broken."""


def row_count(name: str, data: bytes) -> int:
    if name.endswith(".json"):
        return len(json.loads(data.decode("utf-8")))
    return sum(1 for _ in csv.reader(io.StringIO(data.decode("utf-8")))) - 1  # minus header


def build_manifest(dataset, zip_path) -> dict:
    files = {}
    with zipfile.ZipFile(zip_path) as archive:
        for name in sorted(archive.namelist()):
            data = archive.read(name)
            files[name] = {"sha256": hashlib.sha256(data).hexdigest(), "rows": row_count(name, data)}
    return {
        "seed": dataset.seed, "profile": dataset.profile, "generator_version": GENERATOR_VERSION,
        "dataset_zip": "dataset.zip", "files": files,
    }


def write_manifest(dataset, zip_path, manifest_path) -> dict:
    manifest = build_manifest(dataset, zip_path)
    manifest_path.write_text(json.dumps(manifest, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return manifest


def _load_csv(archive: zipfile.ZipFile, name: str) -> list[dict]:
    content = archive.read(name).decode("utf-8")
    return list(csv.DictReader(io.StringIO(content)))


def verify_dataset(out_dir) -> dict:
    """Recompute hashes/row counts and re-check cross-file IDs. Raises VerifyError with every
    problem found (not just the first) if anything is wrong. Returns the manifest on success."""
    manifest_path, zip_path = out_dir / "manifest.json", out_dir / "dataset.zip"
    if not manifest_path.is_file():
        raise VerifyError(f"no manifest.json in {out_dir}")
    if not zip_path.is_file():
        raise VerifyError(f"no dataset.zip in {out_dir}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    problems: list[str] = []

    with zipfile.ZipFile(zip_path) as archive:
        names = set(archive.namelist())
        for name, recorded in manifest["files"].items():
            if name not in names:
                problems.append(f"{name}: listed in manifest but missing from the zip")
                continue
            data = archive.read(name)
            actual_hash = hashlib.sha256(data).hexdigest()
            if actual_hash != recorded["sha256"]:
                problems.append(f"{name}: sha256 mismatch (manifest {recorded['sha256']}, actual {actual_hash})")
            actual_rows = row_count(name, data)
            if actual_rows != recorded["rows"]:
                problems.append(f"{name}: row count mismatch (manifest {recorded['rows']}, actual {actual_rows})")
        for name in names - set(manifest["files"]):
            problems.append(f"{name}: present in the zip but not listed in manifest")

        if not problems:
            problems.extend(_check_cross_file_ids(archive))

    if problems:
        raise VerifyError("dataset verification failed:\n" + "\n".join(f"- {item}" for item in problems))
    return manifest


def _check_cross_file_ids(archive: zipfile.ZipFile) -> list[str]:
    problems: list[str] = []
    workloads = {row["workload_id"] for row in _load_csv(archive, "data/workloads.csv")}
    policies = {row["policy_id"]: row for row in _load_csv(archive, "data/backup_policies.csv")}
    targets = {row["target_id"] for row in _load_csv(archive, "data/recovery_targets.csv")}
    jobs = {row["job_id"]: row for row in _load_csv(archive, "data/backup_history.csv")}
    points = _load_csv(archive, "data/recovery_points.csv")
    dependencies = _load_csv(archive, "data/dependencies.csv")
    scenarios = json.loads(archive.read("data/scenarios.json").decode("utf-8"))

    for policy_id, policy in policies.items():
        if policy["workload_id"] not in workloads:
            problems.append(f"backup_policies.csv: {policy_id} references unknown workload_id {policy['workload_id']}")
    for job_id, job in jobs.items():
        if job["workload_id"] not in workloads:
            problems.append(f"backup_history.csv: {job_id} references unknown workload_id {job['workload_id']}")
        if job["policy_id"] not in policies:
            problems.append(f"backup_history.csv: {job_id} references unknown policy_id {job['policy_id']}")
        if job["target_id"] not in targets:
            problems.append(f"backup_history.csv: {job_id} references unknown target_id {job['target_id']}")
    for point in points:
        job = jobs.get(point["job_id"])
        if job is None:
            problems.append(f"recovery_points.csv: {point['recovery_point_id']} references unknown job_id {point['job_id']}")
        elif job["workload_id"] != point["workload_id"]:
            problems.append(f"recovery_points.csv: {point['recovery_point_id']} workload_id disagrees with its job")
    for dep in dependencies:
        for key in ("workload_id", "depends_on_workload_id"):
            if dep[key] not in workloads:
                problems.append(f"dependencies.csv: {dep['dependency_id']} references unknown {key} {dep[key]}")
    for scenario in scenarios:
        for workload_id in scenario["affected_workloads"]:
            if workload_id not in workloads:
                problems.append(f"scenarios.json: {scenario['scenario_id']} references unknown workload {workload_id}")
        for target_id in scenario.get("unavailable_targets", ()):
            if target_id not in targets:
                problems.append(f"scenarios.json: {scenario['scenario_id']} references unknown target {target_id}")
    return problems
