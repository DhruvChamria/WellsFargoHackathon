"""Opt-in live integration tests for the production Next.js build and FastAPI."""

from contextlib import contextmanager
from pathlib import Path
import json
import os
import socket
import subprocess
import time
from threading import Thread
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request, urlopen
from uuid import uuid4

import pytest
import uvicorn

from recoverready.app import create_app


if os.environ.get("RR_RUN_FULL_STACK") != "1":
    pytest.skip("Build the UI and set RR_RUN_FULL_STACK=1 to run live integration tests.", allow_module_level=True)

playwright = pytest.importorskip("playwright.sync_api")
expect = playwright.expect
UI = Path(__file__).resolve().parents[1] / "src" / "recoverready" / "static"
PLAN = {"scenario_id": "FX-DELETION", "workload_ids": ["FX-LINUX"]}


def call(origin, path, payload=None, *, method=None, headers=None, raw=None):
    body = raw if raw is not None else json.dumps(payload).encode() if payload is not None else None
    request = Request(origin + path, data=body, method=method,
                      headers={**({"Content-Type": "application/json"} if body is not None else {}), **(headers or {})})
    try:
        response = urlopen(request, timeout=5)
    except HTTPError as error:
        response = error
    with response:
        content = response.read()
        return response.status, json.loads(content) if response.headers.get_content_type() == "application/json" else content, response.headers


def ready(origin, path, process=None):
    for _ in range(80):
        if process and process.poll() is not None:
            raise RuntimeError(f"Next.js exited with status {process.returncode}.")
        try:
            if call(origin, path)[0] == 200:
                return
        except OSError:
            pass
        time.sleep(.15)
    raise RuntimeError(f"{origin}{path} did not become ready.")


class Simulator:
    def __init__(self, workspace):
        self.workspace = workspace
        self.port = 0

    @property
    def origin(self):
        return f"http://127.0.0.1:{self.port}"

    def start(self):
        self.socket = socket.socket()
        self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.socket.bind(("127.0.0.1", self.port))
        self.socket.listen()
        self.port = self.socket.getsockname()[1]
        self.server = uvicorn.Server(uvicorn.Config(create_app(self.workspace), log_level="warning"))
        self.thread = Thread(target=self.server.run, kwargs={"sockets": [self.socket]}, daemon=True)
        self.thread.start()
        ready(self.origin, "/health")

    def stop(self):
        self.server.should_exit = True
        self.thread.join(timeout=10)
        self.socket.close()
        assert not self.thread.is_alive()


@pytest.fixture(scope="module")
def stack(tmp_path_factory):
    assert (UI / ".next" / "BUILD_ID").is_file(), "Run npm run build from the UI folder first."
    simulator = Simulator(tmp_path_factory.mktemp("rr-live"))
    simulator.start()
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    origin = f"http://127.0.0.1:{port}"
    process = subprocess.Popen(
        ["node", "node_modules/next/dist/bin/next", "start", "-H", "127.0.0.1", "-p", str(port)],
        cwd=UI, env={**os.environ, "NEXT_PUBLIC_API_BASE_URL": simulator.origin},
    )
    try:
        ready(origin, "/api/v1/catalog", process)
        yield simulator, origin
    finally:
        process.terminate()
        process.wait(timeout=10)
        simulator.stop()


@pytest.fixture(scope="module")
def browser():
    with playwright.sync_playwright() as tools:
        instance = tools.chromium.launch(executable_path=os.environ.get("RR_TEST_BROWSER") or None)
        yield instance
        instance.close()


@contextmanager
def checked_page(browser):
    page = browser.new_page(reduced_motion="reduce", accept_downloads=True)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    try:
        yield page
        assert not errors
    finally:
        page.close()


def plan(page):
    with page.expect_response(lambda response: response.url.endswith("/api/v1/runs") and response.request.method == "POST") as event:
        page.get_by_role("button", name="Plan recovery").click()
    assert event.value.status == 201
    expect(page.get_by_role("link", name="Download report")).to_be_visible()
    return event.value.json()


def launch_plan(origin, payload=PLAN):
    status, result, _ = call(origin, "/api/v1/runs", payload)
    assert status == 201, result
    return result


def test_01_health_catalog_and_initial_render(stack, browser):
    simulator, origin = stack
    status, health, _ = call(simulator.origin, "/health")
    assert status == 200 and health["store_ready"]
    status, about, _ = call(simulator.origin, "/")
    assert status == 200 and about["service"] == "RecoverReady API"
    assert call(simulator.origin, "/assets/app.js")[0] == 404
    with checked_page(browser) as page:
        with page.expect_response(lambda response: response.url.endswith("/api/v1/catalog")) as catalog:
            page.goto(origin)
        assert catalog.value.status == 200
        expected = catalog.value.json()
        expect(page.get_by_label("Incident scenario")).to_have_value(expected["defaults"]["scenario_id"])
        expect(page.get_by_text("1 of 1 selected")).to_be_visible()
        expect(page.locator("#total-workloads")).to_have_text(str(expected["organizer_counts"]["workloads"]))
        expect(page.locator("#chain-assumption")).to_have_value("strict")


def test_02_create_saved_plan_from_form(stack, browser):
    _, origin = stack
    with checked_page(browser) as page:
        page.goto(origin)
        page.get_by_label("Incident scenario").select_option("FX-DELETION")
        run = plan(page)
        assert run["aggregate_status"] == "MET"
        assert run["workloads"][0]["point_id"] == "FX-LINUX-P1"
        assert parse_qs(urlsplit(page.url).query)["run"] == [run["id"]]
        expect(page.get_by_role("heading", name="Recovery decision")).to_be_focused()
        expect(page.get_by_role("region", name="Recovery decisions by workload")).to_contain_text("FX-LINUX-P1")
        expect(page.get_by_text("No saved exercise evidence for this workload.")).to_be_visible()


def test_03_read_saved_run_and_download_report(stack, browser):
    _, origin = stack
    saved = launch_plan(origin, {"scenario_id": "FX-KUBE-LOSS"})
    status, read, _ = call(origin, "/api/v1/runs/" + saved["id"])
    assert status == 200 and read == saved
    assert read["schedule"].index("FX-LINUX") < read["schedule"].index("FX-KUBE")
    with checked_page(browser) as page:
        page.goto(origin + "/?run=" + saved["id"])
        expect(page.get_by_role("heading", name="Recovery order")).to_be_visible()
        expect(page.get_by_role("region", name="Recovery decisions by workload")).to_contain_text("Kubernetes inventory service")
        with page.expect_download() as event:
            page.get_by_role("link", name="Download report").click()
        assert event.value.suggested_filename == f"recoverready-{saved['id']}.html"
        content = Path(event.value.path()).read_text(encoding="utf-8")
        assert saved["id"] in content and "Kubernetes inventory service" in content


def test_04_replan_snapshot_with_overrides_and_replay_dataset(stack, browser):
    _, origin = stack
    baseline = launch_plan(origin, {**PLAN, "dataset_id": "replay_baseline"})
    with checked_page(browser) as page:
        with page.expect_response(lambda response: "catalog?dataset_id=replay_baseline" in response.url) as replay_catalog:
            page.goto(origin + "/?run=" + baseline["id"])
        assert replay_catalog.value.status == 200
        expect(page.get_by_role("link", name="Download report")).to_be_visible()
        with page.expect_response(lambda response: "points?limit=200&dataset_id=replay_baseline" in response.url) as point_options:
            page.get_by_text("Change recovery assumptions", exact=True).click()
            page.get_by_label("Workload", exact=True).select_option("FX-DB")
        assert point_options.value.status == 200
        page.get_by_label("Mbps", exact=True).fill("1")
        changed = plan(page)
        assert changed["id"] != baseline["id"]
        assert changed["dataset"]["id"] == "replay_baseline"
        assert changed["workloads"][0]["completion_s"] > baseline["workloads"][0]["completion_s"]
        expect(page.locator(".comparison")).to_contain_text("Previous run")
        page.reload()
        expect(page.get_by_role("link", name="Download report")).to_have_attribute("href", f"/api/v1/runs/{changed['id']}/report")
    assert call(origin, "/api/v1/runs/" + baseline["id"])[1] == baseline


def test_05_withdraw_point_without_deleting_catalog_data(stack, browser):
    _, origin = stack
    path = "/api/v1/catalog/workloads/FX-LINUX/points"
    before = call(origin, path)[1]
    with checked_page(browser) as page:
        page.goto(origin)
        page.get_by_text("Change recovery assumptions", exact=True).click()
        page.get_by_label("Withdraw recovery point").select_option("FX-LINUX-P1")
        run = plan(page)
        assert run["aggregate_status"] == "BLOCKED"
        assert run["workloads"][0]["point_id"] is None
        expect(page.locator(".run-header")).to_contain_text("Blocked")
    assert call(origin, path)[1] == before


def test_06_validation_error_and_backend_message(stack, browser):
    _, origin = stack
    with checked_page(browser) as page:
        page.goto(origin)
        workload = page.get_by_role("checkbox", name="Document server")
        workload.uncheck()
        submit = page.get_by_role("button", name="Plan recovery")
        submit.click()
        expect(page.get_by_text("Select at least one affected workload.")).to_be_visible()
        expect(workload).to_be_focused()
        workload.check()
        page.get_by_text("Change recovery assumptions", exact=True).click()
        slots = page.get_by_label("Slots", exact=True)
        slots.fill("33")
        submit.click()
        expect(slots).to_have_attribute("aria-invalid", "true")
        slots.fill("")
        page.route("**/api/v1/runs", lambda route: route.continue_(post_data="}"), times=1)
        with page.expect_response(lambda response: response.url.endswith("/api/v1/runs")) as invalid:
            submit.click()
        assert invalid.value.status == 400 and invalid.value.json()["code"] == "MALFORMED_JSON"
        expect(page.get_by_text("Send valid JSON with unique keys.")).to_be_visible()
        expect(page.get_by_role("button", name="Retry this plan")).to_be_focused()
    status, invalid, _ = call(origin, "/api/v1/runs", {**PLAN, "workload_ids": []})
    assert status == 422 and invalid["field"] == "body.workload_ids"
    status, oversized, _ = call(origin, "/api/v1/runs", raw=b" " * 65536)
    assert status == 413 and oversized["code"] == "PAYLOAD_TOO_LARGE"


def test_07_missing_saved_run_keeps_planner_usable(stack, browser):
    _, origin = stack
    missing = str(uuid4())
    status, failure, _ = call(origin, "/api/v1/runs/" + missing)
    assert status == 404 and failure["code"] == "RUN_NOT_FOUND"
    with checked_page(browser) as page:
        page.goto(origin + "/?run=" + missing)
        expect(page.get_by_text("This run is unavailable.")).to_be_visible()
        expect(page.get_by_role("button", name="Plan recovery")).to_be_enabled()
        plan(page)


def test_08_duplicate_submission_reuses_run_and_rejects_conflict(stack):
    _, origin = stack
    url = "/api/v1/runs"
    headers = {"Idempotency-Key": uuid4().hex}
    created, first, _ = call(origin, url, PLAN, headers=headers)
    repeated, duplicate, _ = call(origin, url, PLAN, headers=headers)
    conflict, rejected, _ = call(origin, url, {**PLAN, "overrides": {"points": {"FX-LINUX-P1": False}}}, headers=headers)
    assert (created, repeated, conflict) == (201, 200, 409)
    assert first["id"] == duplicate["id"] and rejected["code"] == "IDEMPOTENCY_CONFLICT"
    denied, result, _ = call(origin, "/api/v1/exercises", {
        "run_id": first["id"], "workload_id": "FX-LINUX", "approved": False,
    })
    assert denied == 403 and result["code"] == "APPROVAL_REQUIRED"


def test_09_paginate_backend_decisions_in_browser(stack, browser):
    _, origin = stack
    run = launch_plan(origin, {"scenario_id": "SCN002", "workload_ids": ["WL009"]})
    workload = run["workloads"][0]
    offset = len(workload["decisions"])
    assert workload["decision_count"] > offset
    with checked_page(browser) as page:
        page.goto(origin + "/?run=" + run["id"])
        article = page.locator("#result-WL009")
        summary = article.get_by_text("Recovery point decisions", exact=False)
        expect(summary).to_be_visible()
        if summary.locator("..").get_attribute("open") is None:
            summary.click()
        table = article.get_by_role("table", name="Candidate evidence")
        expect(table.locator("tbody tr")).to_have_count(offset)
        with page.expect_response(lambda response: "/decisions?offset=" in response.url) as received:
            article.get_by_role("button", name="Show more points").click()
        parameters = parse_qs(urlsplit(received.value.url).query)
        assert parameters == {"offset": [str(offset)], "limit": ["20"]}
        page_data = received.value.json()
        assert received.value.status == 200 and page_data["offset"] == offset
        expect(table.locator("tbody tr")).to_have_count(offset + len(page_data["items"]))


def test_10_same_origin_and_recovery_after_real_api_outage(stack, browser):
    simulator, origin = stack
    status, _, headers = call(origin, "/api/v1/runs", method="OPTIONS", headers={
        "Origin": origin, "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "content-type,idempotency-key",
    })
    assert status == 204 and "POST" in headers["Allow"]
    status, denied, _ = call(origin, "/api/v1/runs", PLAN, headers={"Origin": "https://other.invalid"})
    assert status == 403 and denied["code"] == "ORIGIN_FORBIDDEN"
    with checked_page(browser) as page:
        cors_errors = []
        page.on("console", lambda msg: cors_errors.append(msg.text) if "CORS policy" in msg.text else None)
        simulator.stop()
        try:
            with page.expect_response(lambda response: response.url.endswith("/api/v1/catalog")) as outage:
                page.goto(origin)
            assert outage.value.status == 502
            expect(page.get_by_text("Could not connect to the simulator. Check the connection and try again.")).to_be_visible()
            expect(page.get_by_role("button", name="Retry catalog")).to_be_visible()
        finally:
            simulator.start()
        page.get_by_role("button", name="Retry catalog").click()
        expect(page.get_by_role("button", name="Plan recovery")).to_be_enabled()
        plan(page)
        assert not cors_errors
