from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from recoverready.app import create_app


def test_http_contract_pagination_and_restart(tmp_path):
    payload = {"scenario_id": "FX-DELETION"}
    url = "/api/v1/runs"
    with TestClient(create_app(tmp_path)) as client:
        assert client.get("/health").json()["store_ready"]
        assert client.get("/").status_code == 200
        assert url in client.get("/openapi.json").json()["paths"]
        assert client.get("/assets/not-found").status_code == 404
        console = client.get("/console")
        assert console.status_code == 200 and "Recovery console" in console.text
        assert 'src="/console/assets/app.js"' in console.text
        assert client.get("/console/assets/app.js").headers["content-type"].startswith("text/javascript")
        assert client.get("/console/assets/styles.css").headers["content-type"].startswith("text/css")
        assert client.get("/console/assets/index.html").status_code == 404
        first = client.post(url, json=payload, headers={"Idempotency-Key": "operator-1"})
        assert first.status_code == 201
        assert first.headers["X-Content-Type-Options"] == "nosniff"
        run_id = first.json()["id"]
        same = client.post(url, json=payload, headers={"Idempotency-Key": "operator-1"})
        assert same.status_code == 200 and same.json()["id"] == run_id
        conflict = client.post(url, json={"scenario_id": "FX-RANSOMWARE"}, headers={"Idempotency-Key": "operator-1"})
        assert conflict.status_code == 409
        page = client.get(f"{url}/{run_id}/workloads/FX-LINUX/decisions?offset=1&limit=1").json()
        assert page["total"] == 2 and len(page["items"]) == 1
        report = client.get(f"{url}/{run_id}/report")
        assert "attachment" in report.headers["content-disposition"] and run_id in report.text
    with TestClient(create_app(tmp_path)) as client:
        assert client.get(f"{url}/{run_id}").json() == first.json()


def test_chain_assumption_is_a_real_api_toggle(tmp_path):
    payload = {"scenario_id": "SCN002", "workload_ids": ["WL009"]}
    with TestClient(create_app(tmp_path)) as client:
        default_run = client.post("/api/v1/runs", json=payload).json()
        strict_run = client.post("/api/v1/runs", json={**payload, "chain_assumption": "strict"}).json()
        assert default_run["aggregate_status"] != "BLOCKED"
        assert strict_run["aggregate_status"] == "BLOCKED"
        assert "CHAIN_UNPROVEN" in strict_run["workloads"][0]["reasons"]
        assert "coverage" in default_run and "coverage" in strict_run


def test_reading_a_run_saved_before_coverage_existed_does_not_500(tmp_path):
    """Upgrade compatibility (issue #1, Thread 5): a run persisted by an older build has no
    `coverage` field in its stored JSON. GET /runs/{id} and its report must derive it, not 500."""
    import json

    payload = {"scenario_id": "FX-KUBE-LOSS", "overrides": {"workloads": {"FX-KUBE": {"availability": "unavailable"}}}}
    with TestClient(create_app(tmp_path)) as client:
        run = client.post("/api/v1/runs", json=payload).json()
        run_id = run["id"]
        assert run["coverage"] == {"scheduled": 1, "blocked": 1, "total": 2, "blocked_workload_ids": ["FX-KUBE"]}

        store = client.app.state.store
        with store.transaction() as connection:
            row = connection.execute("SELECT result_json FROM runs WHERE id=?", (run_id,)).fetchone()
            old_shape = json.loads(row["result_json"])
            del old_shape["coverage"]  # simulate a run saved before the coverage field existed
            connection.execute("UPDATE runs SET result_json=? WHERE id=?", (json.dumps(old_shape), run_id))

        fetched = client.get(f"/api/v1/runs/{run_id}")
        assert fetched.status_code == 200
        assert fetched.json()["coverage"] == run["coverage"]

        report = client.get(f"/api/v1/runs/{run_id}/report")
        assert report.status_code == 200
        assert "1 of 2 workloads scheduled" in report.text


def test_simultaneous_same_key_has_one_result(tmp_path):
    with TestClient(create_app(tmp_path)) as client:
        def submit(_):
            return client.post("/api/v1/runs", json={"scenario_id": "FX-DELETION"}, headers={"Idempotency-Key": "same"})
        with ThreadPoolExecutor(4) as pool:
            results = list(pool.map(submit, range(4)))
        assert sorted(result.status_code for result in results) == [200, 200, 200, 201]
        assert len({result.json()["id"] for result in results}) == 1


@pytest.mark.parametrize(("raw", "code"), [
    ("}", 400), ('{"scenario_id":"FX-DELETION","scenario_id":"FX-RANSOMWARE"}', 400),
    ('{"scenario_id":"FX-DELETION","unknown":true}', 422),
    ('{"scenario_id":"FX-DELETION","overrides":{"targets":{"FX-VAULT":{"slots":"1"}}}}', 422),
    ('{"scenario_id":"' + "u" * 65536 + '"}', 413),
], ids=["truncated", "duplicate-key", "unknown-field", "wrong-type", "oversized"])
def test_malformed_requests_fail_safely(tmp_path, raw, code):
    with TestClient(create_app(tmp_path)) as client:
        result = client.post("/api/v1/runs", content=raw, headers={"Content-Type": "application/json"})
        assert result.status_code == code
        assert {"code", "message", "field", "request_id"} <= result.json().keys()


def test_origin_guard_and_exercise_approval(tmp_path):
    with TestClient(create_app(tmp_path)) as client:
        assert client.post("/api/v1/runs", json={"scenario_id": "FX-DELETION"}, headers={
            "Origin": "https://elsewhere.invalid",
        }).status_code == 403
        plan = client.post("/api/v1/runs", json={"scenario_id": "FX-RANSOMWARE"}).json()
        body = {"run_id": plan["id"], "workload_id": "FX-CYBER"}
        assert client.post("/api/v1/exercises", json=body).status_code == 403
        denied = client.post("/api/v1/exercises", json={**body, "approved": True})
        assert denied.status_code == 409


def test_running_exercise_is_exclusive_and_restart_records_interruption(tmp_path):
    from recoverready.app import now
    from uuid import uuid4

    instance = create_app(tmp_path, "restic")
    with TestClient(instance) as client:
        run = client.post("/api/v1/runs", json={"scenario_id": "FX-DELETION"}).json()
        exercise_id = str(uuid4())
        instance.state.store.admit(exercise_id, run["id"], "FX-LINUX", now(), None, "")
        path = f"/api/v1/exercises/{exercise_id}/evidence"
        assert client.get(path).status_code == 409
        summaries = client.get(f"/api/v1/runs/{run['id']}/exercises").json()
        assert summaries[0]["id"] == exercise_id and summaries[0]["status"] == "RUNNING"
        body = {"run_id": run["id"], "workload_id": "FX-LINUX", "approved": True}
        busy = client.post("/api/v1/exercises", json=body)
        assert busy.status_code == 429 and busy.headers["retry-after"] == "1"
    with TestClient(create_app(tmp_path)) as client:
        assert client.get(path).json()["error"] == "EXERCISE_INTERRUPTED"
