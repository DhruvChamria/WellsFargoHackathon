from dataclasses import replace
from datetime import timedelta

import pytest

from recoverready.engine import PlanInputError, assess_point, build_plan, soft_trust
from recoverready.models import PlanRequest


def plan(catalog, scenario, **kwargs):
    return build_plan(catalog, PlanRequest(scenario_id=scenario, **kwargs), "test-id")


@pytest.mark.parametrize(("scenario", "status", "point", "reason"), [
    ("FX-DELETION", "MET", "FX-LINUX-P1", None),
    ("FX-DB-CORRUPTION", "MET", "FX-DB-P1", None),
    ("FX-KUBE-LOSS", "MET", "FX-KUBE-P2", None),
    ("FX-CAPACITY", "BLOCKED", None, "CAPACITY_SHORT"),
    ("FX-RANSOMWARE", "MET", "FX-CYBER-P0", None),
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
def test_archive_scenarios_strict_chain_reproduces_full_block(catalog, scenario):
    """chain_assumption="strict" must still reproduce the original all-blocked behaviour: the
    organiser archive carries no proven backup-chain evidence, so every point is CHAIN_UNPROVEN."""
    result = plan(catalog, scenario, chain_assumption="strict")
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


@pytest.mark.parametrize("scenario", ["SCN001", "SCN002", "SCN003", "SCN004", "SCN005"])
def test_archive_scenarios_default_chain_assumption_depends_on_real_data(catalog, scenario):
    """Default mode (assumed_complete) must not hard-block every workload on CHAIN_UNPROVEN alone:
    outcomes should now depend on the actual retention, trust, capacity and schedule data."""
    result = plan(catalog, scenario).public
    assert result["warnings"]
    points = [row for records in plan(catalog, scenario).decisions.values() for row in records]
    assert not any("CHAIN_UNPROVEN" in item["reasons"] for item in points)
    assert any(item["status"] != "BLOCKED" for item in result["workloads"]), (
        f"{scenario}: expected at least one non-BLOCKED result once the chain gate no longer "
        "hard-rejects every real recovery point"
    )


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
    # FX-DELETION does not require a clean scan: an unknown scan is a soft (permitted-but-flagged)
    # evidence gap here, not a hard rejection -- security-first ranks it below a clean point instead.
    unscanned = replace(point, scan="NOT_SCANNED")
    assert "SCAN_UNKNOWN" not in assess_point(catalog, unscanned, source, scenario, False)
    assert soft_trust(unscanned)
    # A scenario that explicitly requires a clean scan (or any ransomware incident) still hard-rejects it.
    require_clean = replace(scenario, require_clean=True)
    assert "SCAN_UNKNOWN" in assess_point(catalog, unscanned, source, require_clean, False)
    assert "SCAN_UNKNOWN" in assess_point(catalog, unscanned, source, cyber, False)


def test_parent_ids_and_unknown_controls_rejected(catalog):
    with pytest.raises(PlanInputError):
        plan(catalog, "FX-DELETION", workload_ids=["FX-DB"])
    with pytest.raises(PlanInputError):
        plan(catalog, "FX-DELETION", overrides={"targets": {"unknown": {"slots": 2}}})


# --- One regression test per mandatory scenario (FAQ Q7/Q20, mentor's mandatory list) ---------

def test_mandatory_scenario_normal_failure_is_ready(catalog):
    """FAQ Q20 scenario 1: server fails, a good backup is found, recovery completes, RPO/RTO met."""
    result = plan(catalog, "FX-DELETION").public
    assert result["aggregate_status"] == "MET"
    workload = result["workloads"][0]
    assert workload["status"] == "MET"
    assert workload["rpo_status"] == "MET" and workload["rto_status"] == "MET"
    assert workload["point_id"] is not None


def test_mandatory_scenario_ransomware_selects_older_clean_point(catalog):
    """FAQ Q20 scenario 2: the latest backup is untrusted, so an older clean, isolated, immutable
    point taken before the compromise window is selected instead; the recovery may be AT_RISK."""
    slow_vault = {"targets": {"FX-VAULT": {"bandwidth_mbps": 0.043}}}
    result = plan(catalog, "FX-RANSOMWARE", overrides=slow_vault).public
    workload = result["workloads"][0]
    assert workload["point_id"] == "FX-CYBER-P0"  # the oldest, clean, immutable, pre-compromise point
    assert workload["status"] in ("MET", "AT_RISK")
    assert workload["rpo_status"] == "MET"
    assert workload["rto_status"] in ("MET", "AT_RISK")
    rejected = {row["point_id"]: row["reasons"] for row in plan(catalog, "FX-RANSOMWARE").decisions["FX-CYBER"]}
    assert "IMMUTABILITY_REQUIRED" in rejected["FX-CYBER-P1"]  # newer, but not immutable
    assert "SCAN_SUSPICIOUS" in rejected["FX-CYBER-P2"] and "AFTER_COMPROMISE" in rejected["FX-CYBER-P2"]


def test_mandatory_scenario_accidental_deletion_reports_rpo_rto(catalog):
    scenario = catalog.scenarios["FX-DELETION"]
    assert scenario.kind == "ACCIDENTAL_DELETION"
    workload = plan(catalog, "FX-DELETION").public["workloads"][0]
    assert workload["rpo_status"] is not None and workload["rto_status"] is not None
    assert workload["point_id"] is not None and workload["loss_s"] is not None


def test_mandatory_scenario_database_corruption_rejects_point_after_cutoff(catalog):
    """A backup created after the declared corruption cutoff is rejected; the last good point
    taken before it is selected instead."""
    computed = plan(catalog, "FX-DB-CORRUPTION")
    workload = computed.public["workloads"][0]
    assert workload["point_id"] == "FX-DB-P1"  # 11:54, before the 11:56 corruption cutoff
    decisions = {row["point_id"]: row["reasons"] for row in computed.decisions["FX-DB"]}
    assert "AFTER_COMPROMISE" in decisions["FX-DB-P2"]  # 11:58, after the cutoff (also INTEGRITY_FAILED)


def test_mandatory_scenario_component_unavailable_blocks_and_names_it(catalog):
    """A workload-loss (VM/Kubernetes-style) scenario where the destination vault is unavailable:
    the blocked workload names the specific failed check, and the dependent is reported as blocked
    by that named prerequisite, not with a generic failure."""
    down_vault = {"targets": {"FX-VAULT": {"network_available": False}}}
    computed = plan(catalog, "FX-KUBE-LOSS", overrides=down_vault)
    by_id = {item["workload_id"]: item for item in computed.public["workloads"]}
    assert by_id["FX-LINUX"]["status"] == "BLOCKED"
    assert by_id["FX-LINUX"]["reasons"] == ["NETWORK_DOWN"]
    target_reasons = {t["target_id"]: t["reasons"] for row in computed.decisions["FX-LINUX"] for t in row["targets"]}
    assert "NETWORK_DOWN" in target_reasons["FX-VAULT"]  # the unavailable component is named
    assert by_id["FX-KUBE"]["status"] == "BLOCKED"
    assert by_id["FX-KUBE"]["reasons"] == ["DEPENDENCY_BLOCKED"]
    assert any("FX-LINUX" in action for action in by_id["FX-KUBE"]["actions"])


def test_host_capacity_check_accounts_for_already_reserved_bytes(catalog):
    """A second workload sharing the same destination host must not be allowed to silently
    oversubscribe it: HOST_CAPACITY_SHORT must account for bytes a prior workload in the same run
    already reserved, not just its own size (gemini, issue #1 BUILD REVIEW 7)."""
    tight_host = {"targets": {"FX-VAULT": {"host_available_gb": 0.004196}}}  # fits FX-LINUX alone, not both
    computed = plan(catalog, "FX-KUBE-LOSS", overrides=tight_host)
    by_id = {item["workload_id"]: item for item in computed.public["workloads"]}
    assert by_id["FX-LINUX"]["status"] == "MET"
    assert by_id["FX-KUBE"]["status"] == "BLOCKED"
    assert "HOST_CAPACITY_SHORT" in by_id["FX-KUBE"]["reasons"]
    assert any("host needs" in action and "FX-VAULT" in action for action in by_id["FX-KUBE"]["actions"])


def test_mandatory_scenario_host_capacity_shortage_blocked_with_shortfall(catalog):
    """Host-side capacity shortage (distinct from repository capacity): e.g. a workload needing
    ~4.2 MB of destination-host scratch space against ~2 MB free (same ratio as a 200 GB/100 GB
    shortfall) is blocked, and the shortfall is reported in plain numbers."""
    tight_host = {"targets": {"FX-VAULT": {"host_available_gb": 0.002}}}
    workload = plan(catalog, "FX-DELETION", overrides=tight_host).public["workloads"][0]
    assert workload["status"] == "BLOCKED"
    assert "HOST_CAPACITY_SHORT" in workload["reasons"]
    assert any("host needs" in action and "FX-VAULT" in action for action in workload["actions"])


def test_mandatory_scenario_target_checks_name_the_failed_check(catalog):
    """Host unreachable, missing credentials: each failure names the specific check and target."""
    for change, reason in [
        ({"network_available": False}, "NETWORK_DOWN"),
        ({"credential_available": False}, "CREDENTIAL_UNAVAILABLE"),
    ]:
        computed = plan(catalog, "FX-DELETION", overrides={"targets": {"FX-VAULT": change}})
        workload = computed.public["workloads"][0]
        assert workload["status"] == "BLOCKED" and reason in workload["reasons"]
        target_reasons = {t["target_id"]: t["reasons"] for row in computed.decisions["FX-LINUX"] for t in row["targets"]}
        assert reason in target_reasons["FX-VAULT"]


def test_mandatory_scenario_rto_missed_names_bandwidth_and_hits_dependents(catalog):
    """A slow bandwidth link misses RTO on the prerequisite; the estimate is realistic, the
    bottleneck is named, and the delay visibly carries through to the dependent workload."""
    slow_vault = {"targets": {"FX-VAULT": {"bandwidth_mbps": 0.05}}}
    computed = plan(catalog, "FX-KUBE-LOSS", overrides=slow_vault)
    by_id = {item["workload_id"]: item for item in computed.public["workloads"]}
    linux = by_id["FX-LINUX"]
    assert linux["status"] == "FAILED"
    assert "RTO_EXCEEDED" in linux["reasons"]
    assert linux["bottleneck"] == "transfer"  # names bandwidth/transfer as the cause
    kube = by_id["FX-KUBE"]
    assert kube["phases"]["dependency_wait"] == linux["completion_s"]  # the delay carries through
    assert kube["rto_status"] != "MET"  # impact on the dependent application


def test_partial_schedule_coverage_is_reported_not_hidden_in_duration(catalog):
    """A dropped workload must never make the plan look faster: duration_bounds alone is
    ambiguous once coverage shrinks, so every run must carry an explicit coverage count."""
    full = plan(catalog, "FX-KUBE-LOSS").public
    assert full["coverage"] == {"scheduled": 2, "blocked": 0, "total": 2, "blocked_workload_ids": []}

    partial = plan(catalog, "FX-KUBE-LOSS", overrides={
        "workloads": {"FX-KUBE": {"availability": "unavailable"}},
    }).public
    assert partial["coverage"] == {
        "scheduled": 1, "blocked": 1, "total": 2, "blocked_workload_ids": ["FX-KUBE"],
    }
    # The narrower run must not claim a shorter duration without disclosing reduced coverage.
    assert partial["duration_bounds"]["nominal_s"] < full["duration_bounds"]["nominal_s"]
    assert partial["coverage"]["blocked"] > full["coverage"]["blocked"]


def test_report_states_coverage_for_a_partial_schedule(catalog):
    """The HTML evidence report must say how many workloads were actually scheduled, not a bare
    'N scheduled or affected workloads' count that hides a blocked workload."""
    from recoverready.reports import report_html

    computed = plan(catalog, "FX-KUBE-LOSS", overrides={
        "workloads": {"FX-KUBE": {"availability": "unavailable"}},
    })
    html = report_html(computed.public, computed.decisions, [])
    assert "1 of 2 workloads scheduled" in html
    assert "FX-KUBE" in html
    assert "estimated time below covers only the scheduled workloads" in html


def test_time_model_constants_are_listed_as_assumptions(catalog):
    """RTO/RPO estimates depend on three constants not derived from the organiser data or any
    paper (retrieval, validation, processing rate); they must be stated, not hidden."""
    warnings = plan(catalog, "FX-DELETION").public["warnings"]
    assert any("retrieval" in w and "validation" in w and "processing" in w for w in warnings)


def test_met_headline_states_the_chain_assumption_everywhere(catalog):
    """A MET verdict that only holds because the backup chain is assumed complete (real archive
    data, no proven lineage) must never be printed as a plain, unconditional MET -- in the API
    field it stays the pure enum for consumers, but every rendered headline must say so."""
    from recoverready.reports import report_html

    workload = plan(catalog, "SCN002", workload_ids=["WL005"]).public["workloads"][0]
    assert workload["status"] == "MET" and workload["chain_assumed"] is True

    computed = plan(catalog, "SCN002", workload_ids=["WL005"])
    html = report_html(computed.public, computed.decisions, [])
    assert "MET (assuming chain complete)" in html
    assert html.count("MET</strong>") == 0  # the headline is never a bare MET


def test_scn005_point_withdrawal_shows_the_cost_of_a_safer_choice(catalog):
    """Real archive demo mechanic (codex-dhruv, issue #1): withdrawing the incident-instant point
    on WL001/SCN005 forces the next verified/clean point, and RPO loss jumps by exactly the age
    difference -- the visible cost of choosing a safer copy, with no new overlay fields needed."""
    baseline = plan(catalog, "SCN005", workload_ids=["WL001"]).public["workloads"][0]
    assert baseline["point_id"] == "RP00001"
    assert baseline["loss_s"] == 0

    withdrawn = plan(catalog, "SCN005", workload_ids=["WL001"], overrides={
        "points": {"RP00001": False},
    }).public["workloads"][0]
    assert withdrawn["point_id"] == "RP00002"
    assert withdrawn["loss_s"] == 86400
    assert "POINT_WITHDRAWN" in [
        reason for row in plan(catalog, "SCN005", workload_ids=["WL001"], overrides={
            "points": {"RP00001": False},
        }).decisions["WL001"] if row["point_id"] == "RP00001" for reason in row["reasons"]
    ]


def test_unknown_evidence_never_reads_as_fully_ready(catalog):
    """A point kept only because its integrity or scan status is unknown (and not mandatory here)
    must never show as a clean MET: it is capped at AT_RISK, with the reason visible."""
    point = catalog.points["FX-LINUX-P1"]
    patched = replace(point, scan="NOT_SCANNED")
    patched_catalog = replace(
        catalog, points={**catalog.points, "FX-LINUX-P1": patched},
        points_by_workload={
            **catalog.points_by_workload,
            "FX-LINUX": tuple(patched if item.id == patched.id else item for item in catalog.points_by_workload["FX-LINUX"]),
        },
    )
    workload = plan(patched_catalog, "FX-DELETION").public["workloads"][0]
    assert workload["point_id"] == "FX-LINUX-P1"
    assert workload["evidence_conditional"] is True
    assert workload["status"] == "AT_RISK"
    assert "SCAN_UNKNOWN" in workload["reasons"]


def test_mandatory_scenario_same_host_changed_data_changes_result(catalog):
    """Proof against hard-coding: same scenario, same host/target, same selected backup point --
    only the RPO requirement changes, and that alone must flip the verdict."""
    base = plan(catalog, "FX-DELETION").public["workloads"][0]
    tight_rpo = plan(catalog, "FX-DELETION", overrides={"workloads": {"FX-LINUX": {"rpo_minutes": 1}}})
    changed = tight_rpo.public["workloads"][0]
    assert base["target_id"] == changed["target_id"]
    assert base["point_id"] == changed["point_id"]
    assert base["rpo_status"] == "MET" and changed["rpo_status"] == "FAILED"
    assert base["status"] != changed["status"]
