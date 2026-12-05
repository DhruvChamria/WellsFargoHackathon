from dataclasses import replace
from datetime import timedelta

import pytest

from recoverready.engine import PlanInputError, assess_point, build_plan
from recoverready.models import PlanRequest


def plan(catalog, scenario, **kwargs):
    return build_plan(catalog, PlanRequest(scenario_id=scenario, **kwargs), "test-id")


@pytest.mark.parametrize(("scenario", "status", "point", "reason"), [
    ("FX-DELETION", "MET", "FX-LINUX-P1", None),
    ("FX-DB-CORRUPTION", "MET", "FX-DB-P1", None),
    ("FX-KUBE-LOSS", "MET", "FX-KUBE-P2", None),
    ("FX-CAPACITY", "BLOCKED", None, "CAPACITY_SHORT"),
    ("FX-RANSOMWARE", "BLOCKED", None, "AFTER_COMPROMISE"),
])
def test_core_scenarios(catalog, scenario, status, point, reason):
    computed = plan(catalog, scenario).public
    assert computed["aggregate_status"] == status
    result = computed["workloads"][-1]
    assert result["point_id"] == point
    if reason:
        assert reason in result["reasons"]
        assert result["completion_s"] is None
    if scenario == "FX-KUBE-LOSS":
        assert computed["schedule"] == ["FX-LINUX", "FX-KUBE"]
        assert result["phases"]["dependency_wait"] == computed["workloads"][0]["completion_s"]


def test_controls_change_decisions(catalog):
    original = plan(catalog, "FX-DELETION").public["workloads"][0]
    slow = plan(catalog, "FX-DELETION", overrides={"targets": {"FX-VAULT": {"bandwidth_mbps": 1}}}).public["workloads"][0]
    tighter = plan(catalog, "FX-DELETION", overrides={"workloads": {"FX-LINUX": {"rpo_minutes": 1}}})
    assert slow["point_id"] == original["point_id"]
    assert slow["phases"]["transfer"] > original["phases"]["transfer"]
    assert tighter.public["workloads"][0]["rpo_status"] == "FAILED"
    assert tighter.public["workloads"][0]["exercise_eligible"]
    assert plan(catalog, "FX-DELETION", overrides={"points": {"FX-LINUX-P1": False}}).public["aggregate_status"] == "BLOCKED"
    assert plan(catalog, "FX-CAPACITY", overrides={"targets": {"FX-VAULT": {"available_gb": 1}}}).public["aggregate_status"] == "MET"
    for change, reason in [
        ({"slots": 0}, "NO_SLOT"), ({"bandwidth_mbps": 0}, "NO_BANDWIDTH"),
        ({"network_available": False}, "NETWORK_DOWN"), ({"credential_available": False}, "CREDENTIAL_UNAVAILABLE"),
    ]:
        constrained = plan(catalog, "FX-DELETION", overrides={"targets": {"FX-VAULT": change}}).public["workloads"][0]
        assert constrained["status"] == "BLOCKED" and reason in constrained["reasons"]


def test_cycles_and_unavailable_dependencies(catalog):
    cycle = replace(catalog, dependencies={**catalog.dependencies, "FX-LINUX": ("FX-KUBE",)})
    states = plan(cycle, "FX-KUBE-LOSS").public["workloads"]
    assert all(item["reasons"] == ["DEPENDENCY_CYCLE"] for item in states)
    assert any("FX-KUBE / FX-LINUX / FX-KUBE" in item["actions"][-1] for item in states)
    item = plan(catalog, "FX-KUBE-LOSS", workload_ids=["FX-KUBE"], overrides={
        "workloads": {"FX-LINUX": {"availability": "unavailable"}},
    }).public
    assert item["aggregate_status"] == "BLOCKED"
    assert any("DEPENDENCY_BLOCKED" in result["reasons"] for result in item["workloads"])


@pytest.mark.parametrize("scenario", ["SCN001", "SCN002", "SCN003", "SCN004", "SCN005"])
def test_archive_scenarios_have_visible_chain_gap(catalog, scenario):
    result = plan(catalog, scenario)
    points = [row for records in result.decisions.values() for row in records]
    assert result.public["aggregate_status"] == "BLOCKED"
    assert points and all("CHAIN_UNPROVEN" in item["reasons"] for item in points)
    if scenario == "SCN001":
        assert any("AFTER_COMPROMISE" in row["reasons"] for row in points)
    if scenario in ("SCN002", "SCN004"):
        assert any("SITE_OUTAGE" in target["reasons"] for row in points for target in row["targets"])
    if scenario == "SCN003":
        assert any(target["target_id"] == "TGT001" and "SITE_OUTAGE" in target["reasons"]
                   for row in points for target in row["targets"])


def test_incident_retention_and_compromise_boundaries(catalog):
    scenario = catalog.scenarios["FX-DELETION"]
    point = catalog.points["FX-LINUX-P1"]
    source = catalog.targets["FX-BACKUP"]
    actual = replace(point, created=scenario.incident)
    assert assess_point(catalog, actual, source, scenario, False) == []
    assert "FUTURE_POINT" in assess_point(catalog, replace(actual, created=scenario.incident + timedelta(seconds=1)), source, scenario, False)
    expiry = replace(scenario, incident=point.created + timedelta(days=30))
    assert "EXPIRED" in assess_point(catalog, point, source, expiry, False)
    cyber = replace(scenario, kind="RANSOMWARE", compromise=point.created)
    assert "AFTER_COMPROMISE" in assess_point(catalog, point, source, cyber, False)
    assert "SCAN_UNKNOWN" in assess_point(catalog, replace(point, scan="NOT_SCANNED"), source, scenario, False)


def test_parent_ids_and_unknown_controls_rejected(catalog):
    with pytest.raises(PlanInputError):
        plan(catalog, "FX-DELETION", workload_ids=["FX-DB"])
    with pytest.raises(PlanInputError):
        plan(catalog, "FX-DELETION", overrides={"targets": {"unknown": {"slots": 2}}})
