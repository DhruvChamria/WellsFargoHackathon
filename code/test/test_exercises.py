import os
from fastapi.testclient import TestClient
import pytest

from recoverready.app import create_app
from recoverready.backup import discover_restic


def test_both_real_rehearsals_keep_auditable_evidence(tmp_path):
    binary = discover_restic()
    if not binary:
        if os.environ.get("RR_REQUIRE_RESTIC") == "1":
            pytest.fail("The image must include working restic.")
        pytest.skip("Local restic is unavailable.")
    with TestClient(create_app(tmp_path, binary)) as client:
        for scenario, workload in (("FX-DELETION", "FX-LINUX"), ("FX-DB-CORRUPTION", "FX-DB")):
            response = client.post("/api/v1/runs", json={"scenario_id": scenario})
            run = response.json()
            request = {"run_id":run["id"], "workload_id":workload, "approved":True}
            exercise = client.post("/api/v1/exercises", json=request, headers={"Idempotency-Key": workload})
            assert exercise.status_code == 202
            output = client.get(exercise.json()["evidence_url"]).json()
            assert output["status"] == "PASSED"
            assert output["backup"]["repository_check"] == "PASSED" and len(output["backup"]["snapshot_id"]) == 64
            assert all(check["passed"] for check in output["checks"])
            assert output["materialization_source"] == "Sealed synthetic fixture mirror"
            assert client.post("/api/v1/exercises", json=request, headers={"Idempotency-Key": workload}).status_code == 200
            assert output["id"] in client.get(f"/api/v1/runs/{run['id']}/report").text
        assert not any((tmp_path / "rehearsals").iterdir())


def test_terminal_validation_failure_is_retained(tmp_path, monkeypatch):
    def fake_snapshot(self, fixture, tier, logical_time):
        return {"snapshot_id": "a" * 64, "manifest_sha256": fixture.digest, "repository_check": "PASSED"}
    def faulty_validator(*args):
        return [{"name": "business check", "expected": 2, "actual": 3, "passed": False}]
    monkeypatch.setattr("recoverready.backup.Restic.snapshot", fake_snapshot)
    monkeypatch.setattr("recoverready.exercises.validate_payload", faulty_validator)
    with TestClient(create_app(tmp_path, "python")) as client:
        plan = client.post("/api/v1/runs", json={"scenario_id":"FX-DB-CORRUPTION"}).json()
        response = client.post("/api/v1/exercises", json={
            "run_id": plan["id"], "workload_id": "FX-DB", "approved": True,
        })
        link = response.json()["evidence_url"]
    with TestClient(create_app(tmp_path)) as client:
        failure = client.get(link).json()
        assert failure["status"] == "FAILED" and failure["error"] == "VALIDATION_MISMATCH"
        assert failure["checks"][1]["name"] == "business check"
