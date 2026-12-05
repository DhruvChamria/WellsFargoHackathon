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


def test_rr_dataset_env_works_end_to_end_through_fastapi_app(tmp_path, monkeypatch):
    import hashlib

    from fastapi.testclient import TestClient

    from recoverready.app import create_app
    from recoverready.datagen.generate import build_dataset
    from recoverready.datagen.write import write_zip

    gen_zip = tmp_path / "custom-small.zip"
    write_zip(build_dataset(7, "small"), gen_zip)
    expected_sha = hashlib.sha256(gen_zip.read_bytes()).hexdigest()
    monkeypatch.setenv("RR_DATASET", str(gen_zip))

    with TestClient(create_app(tmp_path / "state")) as client:
        health = client.get("/health")
        assert health.status_code == 200 and health.json()["status"] == "ok"

        cat = client.get("/api/v1/catalog").json()
        assert cat["dataset"]["archive_sha256"] == expected_sha
        assert cat["dataset"]["label"] == "Custom RR_DATASET (custom-small.zip)"
        assert cat["organizer_counts"]["workloads"] == 20

        scn_id = next(s["id"] for s in cat["scenarios"] if not s["id"].startswith(("FX-", "RR-")))
        created = client.post("/api/v1/runs", json={"scenario_id": scn_id})
        assert created.status_code == 201
        run_pub = created.json()
        assert any("data/extensions/" in w for w in run_pub["warnings"])
        assert run_pub["analysis"]["resilience_curve"]["horizon_s"] >= 0

        report = client.get(f"/api/v1/runs/{run_pub['id']}/report")
        assert report.status_code == 200 and "Bruneau resilience integral" in report.text

        comp = client.post("/api/v1/compare", json={"scenario_id": scn_id})
        assert comp.status_code == 200 and comp.json()["strategies"]
        assert client.get("/api/v1/readiness").status_code == 200


def test_bruneau_resilience_curve_exact_integral_and_blocked_penalty(catalog):
    from types import SimpleNamespace

    from recoverready.insights import resilience_curve

    # Exact hand-checked arithmetic: Tier-1 (w=3) finishes at 100 s, Tier-3 (w=1) blocked; T_max = 100 s.
    # R_loss = (3*100 + 1*100) / 4 = 100.0 s, final_availability = 3/4 = 0.75, index = 0.0.
    mock_blocked = {
        "W1": SimpleNamespace(workload_id="W1", completion_s=100),
        "W2": SimpleNamespace(workload_id="W2", completion_s=None),
    }
    rc_blocked = resilience_curve(mock_blocked, {"W1": 1, "W2": 3})
    assert rc_blocked["resilience_loss_s"] == 100.0
    assert rc_blocked["final_availability"] == 0.75
    assert rc_blocked["time_to_50pct_s"] == 100
    assert rc_blocked["time_to_tier1_complete_s"] == 100

    # Tier-1 (w=3) finishes at 100 s, Tier-3 (w=1) finishes at 500 s; T_max = 500 s.
    # R_loss = (3*100 + 1*500) / 4 = 200.0 s; index = 1 - 200/500 = 0.6.
    mock_fast_t1 = {
        "W1": SimpleNamespace(workload_id="W1", completion_s=100),
        "W2": SimpleNamespace(workload_id="W2", completion_s=500),
    }
    rc_fast = resilience_curve(mock_fast_t1, {"W1": 1, "W2": 3})
    assert rc_fast["resilience_loss_s"] == 200.0
    assert rc_fast["resilience_index"] == 0.6
    assert rc_fast["final_availability"] == 1.0
    assert rc_fast["time_to_50pct_s"] == 100
    assert rc_fast["time_to_tier1_complete_s"] == 100

    # Live plan check on RR-CONCURRENT.
    concurrent = run(catalog, "RR-CONCURRENT")
    rc = concurrent["analysis"]["resilience_curve"]
    assert 0.0 <= rc["resilience_index"] <= 1.0
    assert rc["resilience_loss_s"] > 0
    times = [pt["time_s"] for pt in rc["curve"]]
    avails = [pt["availability"] for pt in rc["curve"]]
    assert times == sorted(times) and avails == sorted(avails)


def test_counterfactual_bottleneck_attribution_ranks_relief_and_reports_frag_risk(catalog):
    from recoverready.comparison import compare

    result = compare(catalog, PlanRequest(scenario_id="RR-CONCURRENT"))
    attr = result["counterfactual_attribution"]
    factors = [row["factor"] for row in attr]
    assert set(factors) == {
        "network_bandwidth", "concurrency_and_queueing", "dependency_serialization", "dedup_fragmentation_risk",
    }
    relief = [row for row in attr if row["direction"] == "bottleneck_relief"]
    assert [row["makespan_saved_s"] for row in relief] == sorted(
        (row["makespan_saved_s"] for row in relief), reverse=True,
    )
    assert any(row["makespan_saved_s"] > 0 for row in relief)
    frag = next(row for row in attr if row["factor"] == "dedup_fragmentation_risk")
    assert frag["makespan_saved_s"] < 0
    assert all("safe_resilience_loss_s" in s for s in result["strategies"])


def test_shannon_entropy_screen_passes_clean_fixtures_and_flags_encrypted_payload(tmp_path):
    import random

    from recoverready.exercises import ENTROPY_THRESHOLD_BITS, entropy_screen, shannon_entropy, validate_payload
    from recoverready.fixtures import SEED, build_fixtures, prepare_state, read_sealed

    assert shannon_entropy(b"") == 0.0
    assert shannon_entropy(b"A" * 1024) == 0.0
    rng = random.Random(12345)
    assert shannon_entropy(rng.randbytes(4096)) > 7.8

    # All three sealed fixtures pass Shannon entropy screening cleanly (incompressible .bin files skipped).
    state = prepare_state(tmp_path / "state")
    build_fixtures(state, "tiny", SEED)
    for name in ("linux", "database", "kubernetes"):
        fixture = read_sealed(state, "tiny", SEED, name, 1)
        screen = entropy_screen(fixture.payload)
        assert screen["passed"] and screen["max_entropy_bits"] <= ENTROPY_THRESHOLD_BITS
        checks = validate_payload(name, fixture.payload, fixture.oracle)
        assert any("Shannon entropy" in c["name"] and c["passed"] for c in checks)

    # Simulated ransomware-encrypted structured file is flagged and fails screening.
    infected = tmp_path / "infected"
    infected.mkdir()
    (infected / "records.csv").write_bytes(rng.randbytes(4096))
    (infected / "blob.bin").write_bytes(rng.randbytes(4096))
    flagged = entropy_screen(infected)
    assert not flagged["passed"]
    assert flagged["skipped_binary_files"] == 1
    assert len(flagged["flagged_files"]) == 1 and flagged["flagged_files"][0]["path"] == "records.csv"


def test_pert_rto_risk_cpm_slack_and_minimal_recourse(catalog):
    from recoverready.reports import report_html

    computed = build_plan(catalog, PlanRequest(scenario_id="RR-CONCURRENT"), "explain-plus")
    pub = computed.public
    assert pub["analysis"]["timing"]["critical_path_workloads"]

    scheduled = [w for w in pub["workloads"] if w["completion_s"] is not None]
    assert scheduled
    # At least one workload sits on the critical path with total_float_s == 0.
    assert any(w["insights"]["cpm_slack"]["on_critical_path"] and w["insights"]["cpm_slack"]["total_float_s"] == 0 for w in scheduled)
    for w in scheduled:
        pr = w["insights"]["pert_risk"]
        assert 0.0 <= pr["rto_breach_probability"] <= 1.0
        assert pr["stddev_s"] >= 0.0
        if w["rto_status"] == "FAILED":
            assert pr["rto_breach_probability"] > 0.5
        rec = w["insights"]["minimal_recourse"]
        assert "summary" in rec
        if rec["solvable_by_bandwidth_alone"]:
            assert rec["min_bandwidth_mbps_for_rto"] > 0

    # Verify non-transfer infeasibility recourse when RTO is shorter than non-transfer phases.
    tight = item(run(catalog, "SCN002", ["WL001", "WL009"], overrides={"workloads": {"WL001": {"rto_minutes": 1}}}), "WL001")
    rec_tight = tight["insights"]["minimal_recourse"]
    assert not rec_tight["solvable_by_bandwidth_alone"]
    assert rec_tight["excess_non_transfer_s"] > 0
    assert "No bandwidth increase alone" in rec_tight["summary"]

    html = report_html(pub, computed.decisions, [])
    assert "PERT RTO risk:" in html and "CPM slack:" in html and "Minimal recourse:" in html


def test_lru_cache_and_concurrent_api_db_safety(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    from fastapi.testclient import TestClient

    from recoverready.app import create_app

    with TestClient(create_app(tmp_path / "state")) as client:
        # First call misses cache; second identical call hits cache.
        r1 = client.post("/api/v1/compare", json={"scenario_id": "SCN002", "workload_ids": ["WL009"]})
        r2 = client.post("/api/v1/compare", json={"scenario_id": "SCN002", "workload_ids": ["WL009"]})
        assert r1.status_code == 200 and r2.status_code == 200 and r1.json() == r2.json()

        health = client.get("/health").json()
        assert health["db"]["journal_mode"].lower() == "wal"
        assert health["db"]["secondary_indexes"] >= 6
        assert health["cache"]["compare"]["hits"] >= 1

        # 12 concurrent POST /runs requests hitting WAL SQLite + LRU plan cache simultaneously.
        def submit(idx):
            resp = client.post(
                "/api/v1/runs",
                json={"scenario_id": "SCN002", "workload_ids": ["WL009"]},
                headers={"Idempotency-Key": f"concurrent-key-{idx}"},
            )
            return resp.status_code, resp.json()["id"]

        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(submit, range(12)))
        assert all(code == 201 for code, _ in results)
        assert len({rid for _, rid in results}) == 12
        # Audit chain intact after 12 concurrent writes (verified via single-query LEFT JOIN).
        audit = client.get("/api/v1/audit/verify").json()
        assert audit["intact"] and audit["entries"] == 12
        # Plan cache served hits for identical concurrent payloads.
        assert client.get("/health").json()["cache"]["plan"]["hits"] >= 10


def test_store_partial_unique_index_and_json_valid_check(catalog, tmp_path):
    from recoverready.store import ExerciseBusy

    store = Store(tmp_path / "db.sqlite3")
    store.initialize(catalog.version)
    plan = build_plan(catalog, PlanRequest(scenario_id="SCN002", workload_ids=["WL009"]), "r1")
    store.add_run(plan, {}, None, "d1")
    store.admit("ex1", "r1", "WL009", "2026-12-06T00:00:00Z", None, "e1")
    with pytest.raises(ExerciseBusy):
        store.admit("ex2", "r1", "WL009", "2026-12-06T00:00:01Z", None, "e2")
    with sqlite3.connect(tmp_path / "db.sqlite3") as conn:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO runs VALUES ('bad', ?, 'not-json', '{}', '{}', '2026-12-06T00:00:00Z')", (catalog.version,))
    store.close()


def test_5gb_preset_streaming_entropy_and_200_workload_enterprise_scale(tmp_path):
    import random
    from time import monotonic

    from recoverready.catalog import load_catalog
    from recoverready.datagen.generate import build_dataset
    from recoverready.datagen.shapes import PROFILES
    from recoverready.datagen.write import write_zip
    from recoverready.exercises import shannon_entropy, stream_shannon_entropy
    from recoverready.fixtures import PRESETS

    assert PRESETS["small_5gb"] == 5 * 10**9
    assert PRESETS["large_50gb"] == 50 * 10**9
    assert PROFILES["large"] == 200 and PROFILES["enterprise"] == 500

    # Verify streaming entropy matches in-memory Shannon entropy exactly across multi-chunk payload.
    blob = tmp_path / "multi-chunk.csv"
    rng = random.Random(99)
    data = (b"SYNTHETIC,LEDGER,POSTED,100\n" * 4000) + rng.randbytes(1024)
    blob.write_bytes(data)
    assert abs(stream_shannon_entropy(blob, chunk_size=4096) - shannon_entropy(data)) < 1e-12

    # Enterprise scale benchmark: generate 200 workloads (1,600+ recovery points), load, and plan cleanly.
    t0 = monotonic()
    ds = build_dataset(101, "large")
    zip_path = tmp_path / "large-200.zip"
    write_zip(ds, zip_path)
    big_cat = load_catalog(zip_path)
    assert big_cat.organizer_counts["workloads"] == 200
    assert big_cat.organizer_counts["points"] >= 1000
    scn = next(s for s in big_cat.scenarios if not s.startswith(("FX-", "RR-")))
    planned = build_plan(big_cat, PlanRequest(scenario_id=scn), "scale-200").public
    elapsed = monotonic() - t0
    assert planned["coverage"]["total"] >= 1
    assert elapsed < 10.0  # fast end-to-end even at 200 workloads


def test_extra_rpo_cost_s_quantifies_skipping_unsafe_newest_point(catalog):
    from recoverready.reports import report_html

    # In SCN001 (ransomware), the newest points fall inside the compromise window or fail cyber trust checks,
    # so the engine picks an older clean point and reports exact extra_rpo_cost_s > 0.
    computed = build_plan(catalog, PlanRequest(scenario_id="SCN001"), "rpo-cost")
    skipped = [
        w for w in computed.public["workloads"]
        if w["point_id"] and (w["insights"].get("baseline_newest_first") or {}).get("extra_rpo_cost_s", 0) > 0
    ]
    assert skipped
    for w in skipped:
        base = w["insights"]["baseline_newest_first"]
        assert not base["same_as_selected"]
        assert base["extra_rpo_cost_s"] == w["loss_s"] - base["newest_loss_s"]
        assert base["note"] and "RPO cost" in base["note"]
    html = report_html(computed.public, computed.decisions, [])
    assert "Safety-over-recency RPO cost:" in html


def test_codex_repro_1_fair_share_respects_two_slot_limit_for_three_jobs():
    from recoverready.models import Target
    from recoverready.schedule import Calendar, peak_concurrency

    src = Target("SRC-A", "Src A", "Disk", "India", 10**15, 0, 10**15, 10_000.0, 4, False, True, True)
    tgt = Target("TGT-2", "Tgt 2", "DR Storage", "India", 10**15, 0, 10**15, 800.0, 2, False, True, True)
    targets = {"SRC-A": src, "TGT-2": tgt}

    cal = Calendar(bandwidth_sharing="fair_share")
    for _ in range(3):
        cal.reserve(cal.propose(src, tgt, 0, 100 * 10**9, 100 * 10**9))
    updated = cal.recompute_fair_share(targets)
    intervals = [(r.start, r.end) for r in updated]
    assert intervals == [(0, 3020), (0, 3020), (3020, 5040)]
    assert peak_concurrency(intervals) == 2


def test_codex_repro_2_minimal_recourse_exact_rerun_reaches_met_and_nominal(catalog):
    slow = item(
        run(catalog, "SCN002", ["WL009"], overrides={"targets": {"TGT003": {"bandwidth_mbps": 100}}}),
        "WL009",
    )
    assert slow["rto_status"] == "FAILED"
    rec = slow["insights"]["minimal_recourse"]
    assert rec["solvable_by_bandwidth_alone"] is True
    bw_nom = rec["min_bandwidth_mbps_for_nominal_rto"]
    bw_met = rec["min_bandwidth_mbps_for_rto"]
    assert bw_nom is not None and bw_met is not None and bw_met > bw_nom

    at_nominal = item(
        run(catalog, "SCN002", ["WL009"], overrides={"targets": {"TGT003": {"bandwidth_mbps": bw_nom}}}),
        "WL009",
    )
    assert at_nominal["completion_s"] <= at_nominal["rto_goal_s"]
    assert at_nominal["rto_status"] in ("AT_RISK", "MET")

    at_met = item(
        run(catalog, "SCN002", ["WL009"], overrides={"targets": {"TGT003": {"bandwidth_mbps": bw_met}}}),
        "WL009",
    )
    assert at_met["rto_status"] == "MET"


def test_codex_repro_3_v2_upgrade_json_triggers_decision_audit_and_cross_thread_close(catalog, tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    # Build a legacy v2 table WITHOUT CHECK(json_valid(...)) constraints, then migrate via Store.initialize().
    db_path = tmp_path / "legacy-v2.sqlite3"
    with sqlite3.connect(db_path) as conn:
        conn.executescript("""
            CREATE TABLE catalogs(version TEXT PRIMARY KEY, digest TEXT NOT NULL);
            CREATE TABLE runs(id TEXT PRIMARY KEY, catalog_version TEXT NOT NULL, request_json TEXT NOT NULL,
                              result_json TEXT NOT NULL, decisions_json TEXT NOT NULL, created_at TEXT NOT NULL);
            CREATE TABLE exercises(id TEXT PRIMARY KEY, run_id TEXT NOT NULL, workload_id TEXT NOT NULL,
                                   status TEXT NOT NULL, started_at TEXT NOT NULL, finished_at TEXT, evidence_json TEXT);
            CREATE TABLE request_keys(kind TEXT NOT NULL, key TEXT NOT NULL, digest TEXT NOT NULL,
                                      resource_id TEXT NOT NULL, PRIMARY KEY(kind,key));
            CREATE TABLE backup_records(fixture TEXT NOT NULL, version INTEGER NOT NULL, snapshot_id TEXT NOT NULL,
                                        policy TEXT NOT NULL, logical_time TEXT NOT NULL, manifest_digest TEXT NOT NULL,
                                        PRIMARY KEY(fixture,version,snapshot_id));
            CREATE TABLE scheduled_backups(policy_id TEXT NOT NULL, window INTEGER NOT NULL,
                                           retain_until INTEGER NOT NULL, proof_json TEXT NOT NULL,
                                           PRIMARY KEY(policy_id,window));
            CREATE TABLE audit(seq INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, ref TEXT NOT NULL,
                               digest TEXT NOT NULL, previous TEXT NOT NULL, hash TEXT NOT NULL);
            PRAGMA user_version=2;
        """)

    store = Store(db_path)
    store.initialize(catalog.version)
    plan = build_plan(catalog, PlanRequest(scenario_id="SCN002", workload_ids=["WL009"]), "mig-run")
    store.add_run(plan, {}, None, "d-mig")
    assert store.verify_audit()["intact"]

    # Upgraded v2 DB now rejects invalid JSON via BEFORE INSERT trigger.
    with sqlite3.connect(db_path) as conn:
        with pytest.raises(sqlite3.IntegrityError, match="valid JSON"):
            conn.execute(
                "INSERT INTO runs VALUES ('bad', ?, 'not-json', '{}', '{}', '2026-12-06T00:00:00Z')",
                (catalog.version,),
            )

    # Tampering ONLY with decisions_json (leaving result_json untouched) is now caught by verify_audit().
    with sqlite3.connect(db_path) as conn:
        conn.execute("UPDATE runs SET decisions_json='{}' WHERE id='mig-run'")
    assert not store.verify_audit()["intact"]

    # Connections opened on worker threads are actually closed by Store.close() on the main thread.
    def grab_worker_conn(_):
        conn = store.connect()
        conn.execute("SELECT 1").fetchone()
        return conn

    with ThreadPoolExecutor(max_workers=3) as pool:
        worker_conns = list(pool.map(grab_worker_conn, range(3)))
    store.close()
    for conn in worker_conns:
        with pytest.raises(sqlite3.ProgrammingError):
            conn.execute("SELECT 1")


def test_codex_repro_4_iterative_cycle_paths_handles_1500_node_chain():
    from recoverready.schedule import cycle_paths

    chain = {f"N{i:04d}": (f"N{i+1:04d}",) for i in range(1500)}
    chain["N1500"] = ()
    assert cycle_paths(chain) == {}

    # Add a 3-node cycle at the tail of the 1,500-node graph.
    chain["N1500"] = ("N1498",)
    found = cycle_paths(chain)
    assert set(found) == {"N1498", "N1499", "N1500"}
    assert found["N1498"] == ("N1498", "N1499", "N1500", "N1498")


def test_codex_repro_5_single_flight_coalesces_simultaneous_misses():
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from time import sleep

    from recoverready.cache import LRUCache

    cache = LRUCache(maxsize=16)
    calls = 0
    barrier = Barrier(8)

    def slow_factory():
        nonlocal calls
        calls += 1
        sleep(0.05)
        return {"value": 42}

    def worker(_):
        barrier.wait()
        return cache.get_or_compute(("v1", "same-key"), slow_factory)

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(worker, range(8)))
    assert calls == 1
    assert all(r == {"value": 42} for r in results)
    assert cache.stats()["coalesced"] == 7


def test_codex_repro_6_cpm_scope_and_resilience_basis_labels(catalog):
    pub = run(catalog, "RR-CONCURRENT")
    assert "resilience_loss_s" in pub["analysis"]["resilience_curve"]["basis"]
    scheduled = [w for w in pub["workloads"] if w["completion_s"] is not None]
    assert all(w["insights"]["cpm_slack"]["scope"] == "dependency_graph_only" for w in scheduled)


def test_readiness_by_tier_rollup_and_duplicate_idempotency_keys(catalog, tmp_path):
    import zipfile

    from recoverready.catalog import load_catalog
    from recoverready.datagen.generate import build_dataset
    from recoverready.datagen.write import write_zip
    from recoverready.readiness import portfolio

    # Portfolio readiness includes explicit by_tier rollup with staleness counts.
    res = portfolio(catalog, {"WL001": "2026-12-05T00:00:00Z", "WL002": "2026-09-01T00:00:00Z"})
    assert set(res["by_tier"]) == {"tier_1", "tier_2", "tier_3"}
    t1 = res["by_tier"]["tier_1"]
    assert t1["workloads"] > 0 and t1["demonstrated"] >= 1 and t1["stale"] >= 1
    assert 0 <= t1["readiness_pct"] <= 100

    # transactions.csv duplicate idempotency_key count is surfaced in catalog extensions and insights.
    base_zip = tmp_path / "base.zip"
    dup_zip = tmp_path / "dup.zip"
    write_zip(build_dataset(7, "demo"), base_zip)
    with zipfile.ZipFile(base_zip, "r") as zin, zipfile.ZipFile(dup_zip, "w") as zout:
        for name in zin.namelist():
            data = zin.read(name)
            if name == "data/extensions/transactions.csv":
                lines = data.decode("utf-8").splitlines()
                # Append a duplicate idempotency_key row on the first workload's transaction.
                lines.append(lines[1])
                data = ("\n".join(lines) + "\n").encode("utf-8")
            zout.writestr(name, data)
    cat = load_catalog(dup_zip)
    assert any(tx["duplicate_idempotency_keys"] >= 1 for tx in cat.extensions["transactions"].values())
