"""Behaviour added from the team's research items. Each test names the item it covers."""

import sqlite3

import pytest

from recoverready.engine import PlanInputError, build_plan
from recoverready.models import PlanRequest
from recoverready.store import Store

ALL_TARGETS = ("TGT001", "TGT002", "TGT003", "TGT004")


def run(catalog, scenario, workloads=None, **kwargs):
    return build_plan(catalog, PlanRequest(scenario_id=scenario, workload_ids=workloads, **kwargs), "run").public


def item(result, key):
    return next(w for w in result["workloads"] if w["workload_id"] == key)


@pytest.mark.parametrize("field,code", [
    ("network_available", "SOURCE_NETWORK_DOWN"), ("credential_available", "SOURCE_CREDENTIAL_UNAVAILABLE"),
])
def test_r01_real_cause_is_named_first_and_network_differs_from_credential(catalog, field, code):
    overrides = {"targets": {key: {field: False} for key in ALL_TARGETS}}
    blocked = item(run(catalog, "SCN002", ["WL009"], overrides=overrides), "WL009")
    assert blocked["status"] == "BLOCKED"
    assert blocked["reasons"][0] == code


@pytest.mark.parametrize("field,code", [
    ("dns_available", "DNS_UNAVAILABLE"), ("host_reachable", "HOST_UNREACHABLE"),
    ("compute_available", "COMPUTE_UNAVAILABLE"), ("storage_available", "STORAGE_UNAVAILABLE"),
])
def test_r02_unavailable_component_is_named(catalog, field, code):
    overrides = {"targets": {"FX-VAULT": {field: False}}}
    blocked = item(run(catalog, "FX-DELETION", overrides=overrides), "FX-LINUX")
    assert blocked["status"] == "BLOCKED" and blocked["reasons"][0] == code
    assert blocked["insights"]["single_blocker"]["code"] == code
    assert blocked["insights"]["single_blocker"]["estimate_if_fixed_s"] > 0


def test_r02_component_scenario_blocks_and_can_be_restored(catalog):
    assert item(run(catalog, "FX-COMPONENT-DOWN"), "FX-LINUX")["reasons"][0] == "DNS_UNAVAILABLE"
    restored = run(catalog, "FX-COMPONENT-DOWN", overrides={"targets": {"FX-VAULT": {"dns_available": True}}})
    assert item(restored, "FX-LINUX")["status"] == "MET"


def test_r03_corruption_time_rejects_later_points(catalog):
    before = item(run(catalog, "SCN005", ["WL001"]), "WL001")
    after = item(run(catalog, "SCN005", ["WL001"], overrides={
        "incident": {"corruption_time": before["point_time"]},
    }), "WL001")
    assert after["point_id"] != before["point_id"] and after["loss_s"] > before["loss_s"]
    assert any("AFTER_CORRUPTION" in d["reasons"] for d in after["decisions"])
    assert "warning" in before["insights"]["point_in_time"]
    assert "warning" not in after["insights"]["point_in_time"]


@pytest.mark.parametrize("value", ["yesterday", "2030-01-01T00:00:00Z", "2026-11-25T11:00:00"])
def test_r03_bad_cutoff_is_refused(catalog, value):
    with pytest.raises(PlanInputError):
        run(catalog, "SCN005", ["WL001"], overrides={"incident": {"deletion_time": value}})


def test_r04_cycle_shows_path_and_blocks_dependents(catalog):
    result = run(catalog, "RR-CYCLE")
    for key in ("WL001", "WL009"):
        assert item(result, key)["reasons"] == ["DEPENDENCY_CYCLE"]
        assert any("Cycle path" in action for action in item(result, key)["actions"])
    assert item(result, "WL020")["reasons"] == ["DEPENDENCY_BLOCKED"]
    assert item(result, "WL012")["reasons"] != ["DEPENDENCY_CYCLE"]


def test_r32_key_outage_blocks_intact_copies_until_restored(catalog):
    blocked = item(run(catalog, "RR-KEY-OUTAGE", ["WL009"]), "WL009")
    assert blocked["reasons"][0] == "KEY_SERVICE_UNAVAILABLE"
    assert blocked["insights"]["single_blocker"]["code"] == "KEY_SERVICE_UNAVAILABLE"
    restored = run(catalog, "RR-KEY-OUTAGE", ["WL009"], overrides={"services": {"key_service": True}})
    assert item(restored, "WL009")["point_id"]


def test_r31_identity_scenario_orders_identity_first(catalog):
    result = run(catalog, "RR-IDENTITY")
    assert result["schedule"][0] == "WL009"


def test_insights_do_not_claim_validation(catalog):
    selected = item(run(catalog, "SCN002", ["WL009"]), "WL009")
    info = selected["insights"]
    assert info["gates"] == {"before_restore": "PASSED", "after_restore": "NOT_RUN"}
    assert "proxy" in info["watermark_basis"]                       # R18
    assert "residency_warning" in info                              # R06
    assert info["baseline_newest_first"]["point_id"]                # R14
    assert info["alternatives"]                                     # R13
    assert info["drift"]["state"] in ("DRIFT", "ON_SCHEDULE")       # R25
    assert info["validation_profile"]                               # R29
    assert info["sources"]["time_constants"] == "assumption"        # R17


def test_r14_ransomware_newest_point_fails_trust(catalog):
    result = run(catalog, "SCN001")
    assert result["analysis"]["baseline_newest_first"]["newest_point_fails_trust_checks"] > 0


def test_r19_r38_r39_run_analysis(catalog):
    first, second = run(catalog, "SCN002"), run(catalog, "SCN002")
    analysis = first["analysis"]
    assert analysis["timing"]["sequential_s"] >= analysis["timing"]["critical_path_s"] > 0
    assert analysis["measures"]["workloads"] == len(first["workloads"])
    assert analysis["reproducibility"]["input_digest"] == second["analysis"]["reproducibility"]["input_digest"]


def test_r34_r33_deadline_and_third_party_are_separate_from_rto(catalog):
    selected = item(run(catalog, "SCN002", ["WL009"], overrides={
        "deadlines": {"WL009": 1}, "services": {"third_party": False},
    }), "WL009")
    assert selected["insights"]["business_deadline"] == {"minutes": 1, "met": False}
    assert selected["insights"]["business_readiness"].startswith("DEGRADED")


def test_r23_exact_point_in_time_is_not_claimed(catalog):
    selected = item(run(catalog, "SCN005", ["WL001"]), "WL001")
    assert selected["insights"]["point_in_time"]["exact_point_in_time"] == "UNAVAILABLE"


def test_r26_finished_exercise_needs_time_and_evidence(catalog, tmp_path):
    store = Store(tmp_path / "state.sqlite3")
    store.initialize(catalog.version)
    with sqlite3.connect(tmp_path / "state.sqlite3") as connection:
        with pytest.raises(sqlite3.IntegrityError, match="finish time and evidence"):
            connection.execute("INSERT INTO exercises VALUES ('e','r','w','PASSED','2026-01-01',NULL,NULL)")


def test_report_includes_recovery_checks(catalog):
    from recoverready.reports import report_html

    plan = build_plan(catalog, PlanRequest(scenario_id="SCN002"), "run")
    html = report_html(plan.public, plan.decisions, [])
    assert "Recovery checks" in html and "newest backup fails" in html and "Validation still required" in html


def test_point_states_cover_the_required_labels(catalog):
    plan = build_plan(catalog, PlanRequest(scenario_id="SCN001"), "run")
    states = {d["state"] for records in plan.decisions.values() for d in records}
    # Every organizer point comes from a successful job, so FAILED is checked directly.
    assert {"CORRUPTED", "EXPIRED", "UNTRUSTED", "TRUSTED"} <= states
    from recoverready.engine import point_state
    assert point_state(catalog.points["RP00001"], ["JOB_NOT_SUCCESS"]) == "FAILED"


def test_policy_retention_boundary_changes_the_expiry_rule(catalog):
    from recoverready.engine import expired

    assert expired(100, 100, "expired_at_limit") and not expired(100, 100, "usable_at_limit")


def test_policy_isolated_copy_reading_is_labelled_and_changes_the_point(catalog):
    strict = item(run(catalog, "SCN001", ["WL001"]), "WL001")
    flagged = item(run(catalog, "SCN001", ["WL001"], policy={"isolated_copy": "flag_means_vault_replica"}), "WL001")
    assert flagged["loss_s"] < strict["loss_s"]
    assert flagged["insights"]["assumed_replica"].startswith("ASSUMPTION")


def test_policy_time_first_keeps_the_safety_gates(catalog):
    plan = build_plan(catalog, PlanRequest(scenario_id="SCN002", policy={"selection": "time_first"}), "run")
    for workload in plan.public["workloads"]:
        if workload["point_id"]:
            chosen = next(d for d in plan.decisions[workload["workload_id"]] if d["point_id"] == workload["point_id"])
            assert not chosen["reasons"]


def test_policy_staging_overhead_reserves_more_space(catalog):
    overrides = {"targets": {"FX-VAULT": {"host_available_gb": 0.005}}}
    assert item(run(catalog, "FX-DELETION", overrides=overrides), "FX-LINUX")["point_id"]
    tight = run(catalog, "FX-DELETION", overrides=overrides, policy={"staging_overhead": 0.5})
    assert item(tight, "FX-LINUX")["reasons"][0] == "HOST_CAPACITY_SHORT"


def test_guardrails_waves_explanations_and_failure_modes(catalog):
    result = run(catalog, "SCN002")
    selected = item(result, "WL009")
    assert [g["name"] for g in selected["insights"]["guardrails"]] == [
        "Immutability", "Isolation", "Least privilege", "Approved recovery point", "Separation from production"]
    assert "WL009" in selected["insights"]["explanation"] or "Identity" in selected["insights"]["explanation"]
    assert result["analysis"]["recovery_waves"][0]
    assert len(result["analysis"]["failure_modes"]) == 9
    assert run(catalog, "RR-CYCLE")["analysis"]["cycle_detected"]


def test_strategy_comparison_shows_what_naive_planning_gets_wrong(catalog):
    from recoverready.comparison import compare

    result = compare(catalog, PlanRequest(scenario_id="SCN001"))
    rows = {row["strategy"]: row for row in result["strategies"]}
    assert rows["newest_backup_first"]["unsafe_points_used"]
    assert not rows["evidence_aware"]["unsafe_points_used"]
    assert rows["evidence_aware"]["dependency_violations"] == 0
    assert len(result["what_would_help"]) == 6 and len(result["missions"]) == 4


def test_portfolio_readiness(catalog):
    from recoverready.readiness import portfolio

    result = portfolio(catalog, {"FX-LINUX": "2026-12-05T00:00:00Z"})
    assert result["summary"]["workloads"] >= 20
    linux = next(row for row in result["workloads"] if row["workload_id"] == "FX-LINUX")
    assert linux["confidence"] == "DEMONSTRATED"
    assert all(row["confidence"] == "NOT_DEMONSTRATED" for row in result["workloads"] if row["workload_id"] != "FX-LINUX")


def test_every_drill_passes_its_baseline_and_catches_its_failure():
    from recoverready.drills import DRILLS, run_drill

    for name in DRILLS:
        assert run_drill(name, "baseline")["status"] == "PASSED", name
        assert run_drill(name, "failure")["status"] in ("FAILED", "BLOCKED"), name
        assert run_drill(name, "baseline") == run_drill(name, "baseline"), name


def test_audit_chain_detects_a_changed_record(catalog, tmp_path):
    store = Store(tmp_path / "state.sqlite3")
    store.initialize(catalog.version)
    plan = build_plan(catalog, PlanRequest(scenario_id="SCN002"), "run-1")
    store.add_run(plan, {}, None, "d")
    assert store.verify_audit()["intact"]
    with sqlite3.connect(tmp_path / "state.sqlite3") as connection:
        connection.execute("UPDATE runs SET result_json='{}' WHERE id='run-1'")
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute("DELETE FROM audit")
    assert not store.verify_audit()["intact"]


def test_new_api_routes(tmp_path):
    from fastapi.testclient import TestClient

    from recoverready.app import create_app

    with TestClient(create_app(tmp_path / "state")) as client:
        run_id = client.post("/api/v1/runs", json={"scenario_id": "SCN002"}).json()["id"]
        assert client.get(f"/api/v1/runs/{run_id}/runbook").json()["steps"]
        assert client.get(f"/api/v1/mock/tickets/{run_id}").json()["items"]
        for path in ("readiness", "drills", "audit/verify", "mock/cmdb", "mock/backup-platform", "mock/monitoring"):
            assert client.get(f"/api/v1/{path}").status_code == 200, path
        assert client.get("/api/v1/audit/verify").json()["intact"]
        assert client.post("/api/v1/drills/pod-loss", json={"variant": "failure"}).json()["status"] == "BLOCKED"
        assert client.post("/api/v1/drills/nope", json={}).status_code == 404
        assert client.post("/api/v1/compare", json={"scenario_id": "SCN001"}).json()["strategies"]


def test_large_scale_concurrent_recovery_shows_queueing(catalog):
    result = run(catalog, "RR-CONCURRENT")
    assert result["coverage"]["total"] == 20
    assert any(w["phases"] and w["phases"]["queue"] > 0 for w in result["workloads"])
    assert set(result["analysis"]["by_tier"]) == {"tier_1", "tier_2", "tier_3"}


def test_deadline_ordering_is_deterministic_and_keeps_dependencies(catalog):
    first = run(catalog, "RR-CONCURRENT", policy={"ordering": "earliest_deadline"})
    assert first["schedule"] == run(catalog, "RR-CONCURRENT", policy={"ordering": "earliest_deadline"})["schedule"]
    order = first["schedule"]
    for key, prerequisites in first["effective_inputs"]["dependencies"].items():
        for prerequisite in prerequisites:
            if key in order:
                assert order.index(prerequisite) < order.index(key)


def test_halving_bandwidth_doubles_only_the_transfer_term(catalog):
    base = item(run(catalog, "SCN002", ["WL009"]), "WL009")["phases"]
    half = item(run(catalog, "SCN002", ["WL009"], overrides={"targets": {"TGT003": {"bandwidth_mbps": 400}}}), "WL009")
    assert half["phases"]["transfer"] == 2 * base["transfer"]
    assert half["phases"]["validation"] == base["validation"]


def test_an_old_rehearsal_becomes_stale():
    from datetime import UTC, datetime

    from recoverready.readiness import confidence

    now = datetime(2026, 12, 6, tzinfo=UTC)
    assert confidence(None, now) == "NOT_DEMONSTRATED"
    assert confidence("2026-12-05T00:00:00Z", now) == "DEMONSTRATED"
    assert confidence("2026-09-01T00:00:00Z", now) == "STALE"


def test_naive_strategy_never_reads_an_unreachable_copy(catalog):
    from recoverready.comparison import compare

    down = {"targets": {key: {"network_available": False} for key in ALL_TARGETS}}
    result = compare(catalog, PlanRequest(scenario_id="SCN002", overrides=down))
    assert all(row["scheduled"] == 0 for row in result["strategies"])


def test_assumed_replica_is_not_used_when_the_original_copy_works(catalog):
    base = item(run(catalog, "SCN002", ["WL009"]), "WL009")
    flagged = item(run(catalog, "SCN002", ["WL009"], policy={"isolated_copy": "flag_means_vault_replica"}), "WL009")
    assert flagged["source_id"] == base["source_id"] and "assumed_replica" not in flagged["insights"]


def test_comparison_never_recovers_an_unavailable_prerequisite(catalog):
    from recoverready.comparison import compare

    rows = {r["strategy"]: r for r in compare(catalog, PlanRequest(scenario_id="SCN004"))["strategies"]}
    assert rows["dependency_first"]["dependency_violations"] == 0
    assert rows["dependency_first"]["scheduled"] == rows["evidence_aware"]["scheduled"]


def test_scenarios_naming_absent_workloads_are_skipped_not_fatal(tmp_path):
    import io
    import json
    import zipfile

    from recoverready.catalog import ARCHIVE, load_catalog

    smaller = tmp_path / "smaller.zip"
    with zipfile.ZipFile(ARCHIVE) as source, zipfile.ZipFile(smaller, "w") as target:
        for name in source.namelist():
            data = source.read(name)
            if name.endswith(".csv"):
                lines = io.StringIO(data.decode("utf-8-sig")).read().splitlines()
                data = "\n".join(line for line in lines if "WL020" not in line).encode()
            elif name.endswith("scenarios.json"):
                scenarios = json.loads(data)
                for scenario in scenarios:
                    scenario["affected_workloads"] = [w for w in scenario["affected_workloads"] if w != "WL020"]
                data = json.dumps(scenarios).encode()
            target.writestr(name, data)
    loaded = load_catalog(smaller)
    assert "RR-IDENTITY" not in loaded.scenarios and "RR-KEY-OUTAGE" in loaded.scenarios


def test_fair_share_bandwidth_redistributes_when_first_transfer_finishes():
    from recoverready.models import Target
    from recoverready.schedule import Calendar

    src_a = Target("SRC-A", "Src A", "Disk", "India", 10**15, 0, 10**15, 1000.0, 4, False, True, True)
    src_b = Target("SRC-B", "Src B", "Disk", "India", 10**15, 0, 10**15, 1000.0, 4, False, True, True)
    tgt = Target("TGT-X", "Tgt X", "DR Storage", "India", 10**15, 0, 10**15, 800.0, 2, False, True, True)
    targets = {"SRC-A": src_a, "SRC-B": src_b, "TGT-X": tgt}

    cal = Calendar(bandwidth_sharing="fair_share")
    r1 = cal.propose(src_a, tgt, 0, 100 * 10**9, 100 * 10**9)
    cal.reserve(r1)
    r2 = cal.propose(src_b, tgt, 0, 200 * 10**9, 200 * 10**9)
    cal.reserve(r2)
    # Both start at t=0 concurrently under fair_share (unlike exclusive_lane).
    assert r1.start == 0 and r2.start == 0

    updated = cal.recompute_fair_share(targets)
    # 100 GB @ 400 Mbps = 2000 s; then remaining 100 GB of job 2 accelerates to 800 Mbps = +1000 s -> 3000 s total.
    assert updated[0].transfer == 2000
    assert updated[1].transfer == 3000
    assert updated[0].bandwidth_mbps == 400.0
    assert updated[1].bandwidth_mbps > 500.0


def test_fair_share_preserves_dependency_order_in_scn002(catalog):
    result = run(catalog, "SCN002", ["WL001", "WL009"], policy={"bandwidth_sharing": "fair_share"})
    wl009 = item(result, "WL009")
    wl001 = item(result, "WL001")
    assert wl001["start_s"] >= wl009["completion_s"]
    assert any("Fair-share bandwidth" in w for w in result["warnings"])


def test_restore_locality_factor_scales_transfer_and_appears_in_compare(catalog):
    from recoverready.comparison import compare

    base = item(run(catalog, "SCN002", ["WL009"]), "WL009")
    frag = run(catalog, "SCN002", ["WL009"], policy={"restore_locality_factor": 0.5})
    frag_wl = item(frag, "WL009")
    assert frag_wl["phases"]["transfer"] == 2 * base["phases"]["transfer"]
    assert any("Restore locality factor: 0.50" in w for w in frag["warnings"])

    comp = compare(catalog, PlanRequest(scenario_id="SCN002", workload_ids=["WL009"]))
    changes = [row["change"] for row in comp["what_would_help"]]
    assert any("fair-share" in c.lower() for c in changes)
    assert any("fragmentation" in c.lower() for c in changes)


def test_alternatives_include_same_watermark_alternate_destination_and_deltas(catalog):
    # SCN003 leaves multiple eligible targets (TGT002, TGT003, TGT004) for the same recovery point.
    wl = item(run(catalog, "SCN003", ["WL001"]), "WL001")
    alts = wl["insights"]["alternatives"]
    assert alts
    assert any(a["same_watermark"] and a["rpo_delta_s"] == 0 and a["rto_delta_s"] is not None for a in alts)


def test_api_accepts_and_validates_bandwidth_sharing_and_locality(tmp_path):
    from fastapi.testclient import TestClient

    from recoverready.app import create_app

    with TestClient(create_app(tmp_path)) as client:
        ok = client.post("/api/v1/runs", json={
            "scenario_id": "SCN002",
            "workload_ids": ["WL009"],
            "policy": {"bandwidth_sharing": "fair_share", "restore_locality_factor": 0.5},
        })
        assert ok.status_code == 201
        assert ok.json()["workloads"][0]["phases"]["transfer"] == 3000

        bad_mode = client.post("/api/v1/runs", json={
            "scenario_id": "SCN002",
            "workload_ids": ["WL009"],
            "policy": {"bandwidth_sharing": "magic"},
        })
        assert bad_mode.status_code == 422

        bad_loc = client.post("/api/v1/runs", json={
            "scenario_id": "SCN002",
            "workload_ids": ["WL009"],
            "policy": {"restore_locality_factor": 0.05},
        })
        assert bad_loc.status_code == 422


def test_datagen_extensions_are_consumed_by_catalog_and_engine(tmp_path):
    from recoverready.catalog import load_catalog
    from recoverready.datagen.generate import build_dataset
    from recoverready.datagen.write import write_zip

    out = tmp_path / "gen"
    out.mkdir(parents=True, exist_ok=True)
    dataset = build_dataset(42, "small")
    write_zip(dataset, out / "dataset.zip")
    cat = load_catalog(out / "dataset.zip")
    assert cat.extensions["present"] is True
    # hosts.csv intentionally caps TGT004 host space at 1 GB.
    assert cat.targets["TGT004"].host_available_bytes == 10**9
    # components.csv marks COMP001 on TGT002 network DOWN.
    assert cat.targets["TGT002"].network_available is False
    # chains.csv marks points with base_point_id as complete=True.
    assert any(p.complete for pid, p in cat.points.items() if pid in cat.extensions["chains"])
    assert cat.extensions["residency"] and cat.extensions["deadlines"] and cat.extensions["transactions"]
    # Running a plan over the generated dataset surfaces the extensions assumption and transaction watermarks.
    scn_id = next(s for s in cat.scenarios if not s.startswith(("FX-", "RR-")))
    plan_pub = build_plan(cat, PlanRequest(scenario_id=scn_id), "gen-run").public
    assert any("data/extensions/" in w for w in plan_pub["warnings"])


def test_replicated_copy_policy_allows_assumed_alternate_replica(catalog):
    strict = item(run(catalog, "SCN003", ["WL001"]), "WL001")
    assumed = item(run(catalog, "SCN003", ["WL001"], policy={"replicated_copy": "flag_means_alternate_replica"}), "WL001")
    assert strict["point_id"] is not None
    assert assumed["point_id"] is not None
    # Under replicated_copy=flag_means_alternate_replica, TGT001 points with replicated=True become selectable via an alternate source.
    assert assumed["loss_s"] <= strict["loss_s"]


def test_dependent_delays_propagate_in_insights_and_report(catalog):
    from recoverready.reports import report_html

    computed = build_plan(catalog, PlanRequest(scenario_id="SCN002", workload_ids=["WL001", "WL009"]), "dep-delay")
    wl009 = item(computed.public, "WL009")
    delays = wl009["insights"].get("dependent_delays", [])
    assert any(d["workload_id"] == "WL001" and d["dependency_wait_s"] >= wl009["completion_s"] for d in delays)
    html = report_html(computed.public, computed.decisions, [])
    assert "Downstream dependent delays:" in html
