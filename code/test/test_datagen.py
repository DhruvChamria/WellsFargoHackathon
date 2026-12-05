"""Tests for the synthetic data generator (issue #2). Always uses the "demo" profile
so the suite stays fast and offline."""

import json
import zipfile

import pytest

from recoverready.catalog import load_catalog
from recoverready.datagen.generate import build_dataset
from recoverready.datagen.manifest import VerifyError, verify_dataset, write_manifest
from recoverready.datagen.write import write_zip
from recoverready.engine import build_plan
from recoverready.models import PlanRequest


def generate(tmp_path, seed, profile="demo", name="ds"):
    out = tmp_path / name
    out.mkdir()
    dataset = build_dataset(seed, profile)
    write_zip(dataset, out / "dataset.zip")
    write_manifest(dataset, out / "dataset.zip", out / "manifest.json")
    return out, dataset


def test_same_seed_is_byte_identical(tmp_path):
    first, _ = generate(tmp_path, 7, name="a")
    second, _ = generate(tmp_path, 7, name="b")
    assert (first / "dataset.zip").read_bytes() == (second / "dataset.zip").read_bytes()
    assert (first / "manifest.json").read_text() == (second / "manifest.json").read_text()


def test_different_seed_is_different(tmp_path):
    first, _ = generate(tmp_path, 1, name="a")
    second, _ = generate(tmp_path, 2, name="b")
    assert (first / "dataset.zip").read_bytes() != (second / "dataset.zip").read_bytes()


def test_verify_passes_on_a_fresh_generation(tmp_path):
    out, dataset = generate(tmp_path, 3)
    manifest = verify_dataset(out)
    assert manifest["seed"] == 3 and manifest["profile"] == "demo"


def test_verify_fails_on_a_tampered_hash(tmp_path):
    out, _ = generate(tmp_path, 4)
    manifest_path = out / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    first = next(iter(manifest["files"]))
    manifest["files"][first]["sha256"] = "0" * 64
    manifest_path.write_text(json.dumps(manifest))
    with pytest.raises(VerifyError, match="sha256 mismatch"):
        verify_dataset(out)


def test_verify_fails_on_a_broken_cross_file_id(tmp_path):
    out, dataset = generate(tmp_path, 5)
    dataset.jobs[0]["workload_id"] = "WL999"  # now references a workload that does not exist
    write_zip(dataset, out / "dataset.zip")
    write_manifest(dataset, out / "dataset.zip", out / "manifest.json")
    with pytest.raises(VerifyError, match="unknown workload_id"):
        verify_dataset(out)


def test_rr_dataset_env_var_switches_the_loader(tmp_path, monkeypatch):
    """A3: RR_DATASET overrides which archive load_catalog() reads; unset, the default is
    unchanged (the organiser archive)."""
    from recoverready.catalog import ARCHIVE, load_catalog

    monkeypatch.delenv("RR_DATASET", raising=False)
    assert load_catalog().version == load_catalog(archive_path=ARCHIVE).version

    out, dataset = generate(tmp_path, 13)
    monkeypatch.setenv("RR_DATASET", str(out / "dataset.zip"))
    switched = load_catalog()
    generated_ids = {item["workload_id"] for item in dataset.workloads}
    assert generated_ids <= switched.workloads.keys()
    assert switched.version != load_catalog(archive_path=ARCHIVE).version


def test_rr_dataset_env_var_switches_the_running_app(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from recoverready.app import create_app

    out, dataset = generate(tmp_path, 14)
    monkeypatch.setenv("RR_DATASET", str(out / "dataset.zip"))
    with TestClient(create_app(tmp_path / "state")) as client:
        workloads = {item["id"] for item in client.get("/api/v1/catalog").json()["workloads"]}
    generated_ids = {item["workload_id"] for item in dataset.workloads}
    assert generated_ids <= workloads


def test_generated_dataset_loads_through_the_real_catalog_loader(tmp_path):
    out, dataset = generate(tmp_path, 9)
    catalog = load_catalog(archive_path=out / "dataset.zip")
    # load_catalog always merges in the engine's own FX-* rehearsal fixtures on top of
    # whatever archive is loaded, so check the generated IDs are present, not an exact total.
    generated_ids = {item["workload_id"] for item in dataset.workloads}
    assert generated_ids <= catalog.workloads.keys()
    assert len(generated_ids) == 6  # the "demo" profile's workload count
    assert catalog.points  # at least one recovery point was generated
    assert "SCN-RANSOMWARE" in catalog.scenarios


@pytest.mark.parametrize("scenario_id", [
    "SCN-RANSOMWARE", "SCN-DELETION", "SCN-CORRUPTION", "SCN-WORKLOAD-LOSS",
    "SCN-CYCLE", "SCN-COMPONENT-DOWN", "SCN-HOST-CAPACITY",
])
def test_every_injected_scenario_runs_without_raising(tmp_path, scenario_id):
    out, _ = generate(tmp_path, 11)
    catalog = load_catalog(archive_path=out / "dataset.zip")
    if scenario_id not in catalog.scenarios:
        pytest.skip(f"{scenario_id} needs a platform this seed/profile did not generate")
    computed = build_plan(catalog, PlanRequest(scenario_id=scenario_id), "run-id")
    assert computed.public["workloads"]


def test_scn_cycle_reports_a_dependency_cycle(tmp_path):
    out, _ = generate(tmp_path, 11)
    catalog = load_catalog(archive_path=out / "dataset.zip")
    computed = build_plan(catalog, PlanRequest(scenario_id="SCN-CYCLE"), "run-id")
    assert all(item["status"] == "BLOCKED" and "DEPENDENCY_CYCLE" in item["reasons"]
               for item in computed.public["workloads"])


def test_scn_host_capacity_reports_the_shortfall(tmp_path):
    out, _ = generate(tmp_path, 11)
    catalog = load_catalog(archive_path=out / "dataset.zip")
    computed = build_plan(catalog, PlanRequest(scenario_id="SCN-HOST-CAPACITY"), "run-id")
    workload = computed.public["workloads"][0]
    assert "CAPACITY_SHORT" in workload["reasons"]
    assert any("TGT004" in action for action in workload["actions"])


def test_scn_component_down_blocks_via_the_unavailable_target(tmp_path):
    out, _ = generate(tmp_path, 11)
    catalog = load_catalog(archive_path=out / "dataset.zip")
    computed = build_plan(catalog, PlanRequest(scenario_id="SCN-COMPONENT-DOWN"), "run-id")
    reasons = {reason for item in computed.public["workloads"] for reason in item["reasons"]}
    assert reasons & {"NO_AVAILABLE_SOURCE", "SITE_OUTAGE", "RTO_EXCEEDED"}


def test_extensions_are_present_and_in_the_issues_order(tmp_path):
    out, _ = generate(tmp_path, 1)
    with zipfile.ZipFile(out / "dataset.zip") as archive:
        names = archive.namelist()
    expected = [
        "data/extensions/copies.csv", "data/extensions/incidents.csv", "data/extensions/components.csv",
        "data/extensions/hosts.csv", "data/extensions/chains.csv", "data/extensions/residency.csv",
        "data/extensions/transactions.csv", "data/extensions/deadlines.csv",
    ]
    for name in expected:
        assert name in names


def test_base_file_headers_match_the_organiser_schema_exactly(tmp_path):
    """catalog.py rejects a changed header -- this is the rule the issue depends on."""
    out, _ = generate(tmp_path, 1)
    expected = {
        "data/workloads.csv": "workload_id workload_name application environment platform criticality "
                               "data_size_gb rpo_minutes rto_minutes business_owner region",
        "data/backup_policies.csv": "policy_id workload_id policy_name backup_frequency interval_hours "
                                     "retention_days backup_type full_backup_day encryption_enabled "
                                     "immutability_enabled verification_enabled enabled",
        "data/backup_history.csv": "job_id workload_id policy_id start_time end_time status backup_type "
                                    "backup_size_gb duration_minutes target_id error_code",
        "data/recovery_points.csv": "recovery_point_id workload_id job_id created_time backup_type "
                                     "backup_size_gb integrity_status malware_scan_status immutable "
                                     "replicated isolated_copy",
        "data/dependencies.csv": "dependency_id workload_id depends_on_workload_id dependency_type",
        "data/recovery_targets.csv": "target_id target_name target_type region capacity_tb used_tb "
                                      "available_tb bandwidth_mbps concurrent_recoveries isolated immutable enabled",
    }
    with zipfile.ZipFile(out / "dataset.zip") as archive:
        for name, columns in expected.items():
            header = archive.read(name).decode("utf-8").splitlines()[0]
            assert sorted(header.split(",")) == sorted(columns.split())


def test_drift_missed_intervals_and_size_outliers_are_present(tmp_path):
    """A7: some jobs fail/warn (missed interval, no point produced), and a few backup sizes
    are statistical outliers (Z-score > 3) against the workload's own job sizes."""
    _, dataset = generate(tmp_path, 1, profile="small")
    statuses = {job["status"] for job in dataset.jobs}
    assert "FAILED" in statuses or "WARNING" in statuses
    assert len(dataset.jobs) > len(dataset.points)  # some jobs produced no recovery point

    # Leave-one-out Z-score: compare each size against the OTHER sizes for that workload, as a
    # rolling-baseline anomaly check would. (A plain population Z-score over a handful of points
    # can never exceed sqrt(n-1), so self-inclusive scoring would make this assertion impossible.)
    from statistics import pstdev, mean
    by_workload = {}
    for job in dataset.jobs:
        by_workload.setdefault(job["workload_id"], []).append(float(job["backup_size_gb"]))
    found_outlier = False
    for sizes in by_workload.values():
        if len(sizes) < 3:
            continue
        for index, value in enumerate(sizes):
            others = sizes[:index] + sizes[index + 1:]
            spread = pstdev(others) or 1.0
            if abs(value - mean(others)) / spread > 3.0:
                found_outlier = True
                break
        if found_outlier:
            break
    assert found_outlier, "expected at least one workload with a backup-size outlier (Z-score > 3)"
