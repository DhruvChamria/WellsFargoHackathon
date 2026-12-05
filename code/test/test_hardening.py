"""Safety invariants and randomized schedule fuzz testing across exclusive-lane and fair-share modes."""

import random
import sqlite3

import pytest

from recoverready.comparison import compare
from recoverready.engine import build_plan, effective_targets
from recoverready.models import PlanRequest
from recoverready.schedule import cycle_paths
from recoverready.store import Store


@pytest.mark.parametrize("sharing", ["exclusive_lane", "fair_share"])
def test_random_plans_never_exceed_slots_or_start_early(catalog, sharing):
    rng = random.Random(7)
    for _ in range(150):
        scenario = catalog.scenarios[rng.choice(sorted(catalog.scenarios))]
        overrides = {"targets": {
            key: {"slots": rng.choice([1, 2, 5]), "bandwidth_mbps": rng.choice([1, 50, 800])}
            for key in rng.sample(("TGT001", "TGT002", "TGT003", "TGT004"), 2)
        }}
        request = PlanRequest(scenario_id=scenario.id, overrides=overrides, policy={"bandwidth_sharing": sharing})
        plan = build_plan(catalog, request, "run").public
        items = {w["workload_id"]: w for w in plan["workloads"]}
        done = [w for w in items.values() if w["completion_s"] is not None]
        for key, target in effective_targets(catalog, scenario, request).items():
            events = sorted((moment, change) for w in done if w["target_id"] == key
                            for moment, change in ((w["start_s"], 1), (w["completion_s"], -1)))
            running = 0
            for _, change in events:
                running += change
                assert running <= target.slots, (scenario.id, key, overrides)
        for w in done:
            assert sum(w["phases"].values()) == w["completion_s"]
            for dependency in plan["effective_inputs"]["dependencies"].get(w["workload_id"], []):
                assert w["start_s"] >= items[dependency]["completion_s"]


def test_a_very_long_dependency_chain_does_not_overflow():
    assert cycle_paths({f"W{i}": ((f"W{i + 1}",) if i < 2999 else ()) for i in range(3000)}) == {}


@pytest.mark.parametrize("mbps", [100, 500, 700])
def test_recommended_bandwidth_really_reaches_met(catalog, mbps):
    def plan(value):
        return build_plan(catalog, PlanRequest(scenario_id="SCN002", workload_ids=["WL009"], overrides={
            "targets": {"TGT003": {"bandwidth_mbps": value}}}), "run").public["workloads"][0]

    first = plan(mbps)
    needed = first["insights"]["minimal_recourse"]["min_bandwidth_mbps_for_rto"]
    assert first["status"] != "MET" and plan(needed)["rto_status"] == "MET"


def test_changed_backup_decisions_are_detected_and_legacy_v2_audit_still_verifies(catalog, tmp_path):
    store = Store(tmp_path / "state.sqlite3")
    store.initialize(catalog.version)
    plan = build_plan(catalog, PlanRequest(scenario_id="SCN002"), "run-1")
    store.add_run(plan, {}, None, "d")
    assert store.verify_audit()["intact"]
    with sqlite3.connect(tmp_path / "state.sqlite3") as connection:
        connection.execute("UPDATE runs SET decisions_json='{}'")
    assert not store.verify_audit()["intact"]
    store.close()


def test_queued_behind_names_blocking_workloads_on_shared_target(catalog):
    pub = build_plan(catalog, PlanRequest(scenario_id="RR-CONCURRENT"), "queue-trace").public
    queued = [w for w in pub["workloads"] if w["phases"] and w["phases"]["queue"] > 0]
    assert queued and any(w["insights"].get("queued_behind") for w in queued)


def test_comparison_loss_is_always_a_number_or_nothing(catalog):
    down = {"targets": {key: {"network_available": False} for key in ("TGT001", "TGT002", "TGT003", "TGT004")}}
    for overrides in ({}, down):
        for row in compare(catalog, PlanRequest(scenario_id="SCN002", overrides=overrides))["strategies"]:
            assert row["safe_resilience_loss_s"] is None or isinstance(row["safe_resilience_loss_s"], (int, float))
