"""Offline FastAPI console and versioned JSON API."""

from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
import json
import logging
import re
import sqlite3
from uuid import uuid4

from fastapi import BackgroundTasks, FastAPI, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from .backup import Restic
from .cache import LRUCache
from .catalog import ARCHIVE, default_archive, load_catalog, utc
from .comparison import compare
from .drills import DRILLS, catalogue, run_drill
from .engine import ComputedPlan, PlanInputError, build_plan
from .exercises import rehearse
from .fixtures import prepare_state, under
from . import integrations
from .models import DatasetId, DatasetInfo, DrillRequest, ExerciseRequest, ExerciseResponse, PlanRequest, RunResponse
from .readiness import portfolio
from .replay_catalogs import digest, generate_replay_packs
from .reports import report_html
from .store import ExerciseBusy, KeyConflict, Store, digest_payload

LOG = logging.getLogger(__name__)
STATIC = Path(__file__).parent / "static"
CONSOLE = STATIC.with_name("console")
API = "/api/v1"
MAX_BODY = 65536
IDEMPOTENCY_KEY = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def now() -> str:
    return utc(datetime.now(UTC))


def error(status, code, message, field=None):
    raise HTTPException(status, {"code": code, "message": message, "field": field})


def json_error(request, status, code, message, field=None, headers=None):
    request_id = getattr(request.state, "request_id", uuid4().hex)
    return JSONResponse(
        status_code=status, content={"code": code, "message": message, "field": field, "request_id": request_id},
        headers=headers,
    )


def no_duplicates(pairs):
    fields = {}
    for key, value in pairs:
        if key in fields:
            raise ValueError("duplicate JSON key")
        fields[key] = value
    return fields


def reject_constant(value):
    raise ValueError(f"invalid JSON constant {value}")


class GuardRequests:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request = Request(scope, receive)
        request.state.request_id = uuid4().hex

        async def secured_send(message):
            if message["type"] == "http.response.start":
                message["headers"] = list(message.get("headers", [])) + [
                    (b"x-content-type-options", b"nosniff"),
                    (b"referrer-policy", b"no-referrer"),
                    (b"cache-control", b"no-store"),
                    (b"content-security-policy",
                     b"default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; "
                     b"object-src 'none'; base-uri 'none'; form-action 'self'"),
                    (b"x-request-id", request.state.request_id.encode("ascii")),
                ]
            await send(message)

        if request.method != "POST":
            await self.app(scope, receive, secured_send)
            return
        origin = request.headers.get("origin")
        cross_site = request.headers.get("sec-fetch-site") == "cross-site"
        if cross_site or (origin is not None and origin != f"{scope['scheme']}://{request.headers.get('host')}"):
            await json_error(request, 403, "ORIGIN_FORBIDDEN", "Open RecoverReady directly to submit a run.")(
                scope, receive, secured_send,
            )
            return
        if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
            await json_error(request, 415, "JSON_REQUIRED", "Send an application/json request.")(
                scope, receive, secured_send,
            )
            return
        payload = bytearray()
        async for chunk in request.stream():
            if len(payload) + len(chunk) >= MAX_BODY:
                await json_error(request, 413, "PAYLOAD_TOO_LARGE", "Keep the request under 64 KiB.")(
                    scope, receive, secured_send,
                )
                return
            payload.extend(chunk)
        try:
            json.loads(payload, object_pairs_hook=no_duplicates, parse_constant=reject_constant)
        except (ValueError, UnicodeError, RecursionError):
            await json_error(request, 400, "MALFORMED_JSON", "Send valid JSON with unique keys.")(
                scope, receive, secured_send,
            )
            return

        body_sent = False

        async def replay():
            nonlocal body_sent
            if body_sent:
                return await receive()
            body_sent = True
            return {"type": "http.request", "body": bytes(payload), "more_body": False}

        await self.app(scope, replay, secured_send)


def create_app(state_dir: Path | None = None, restic_binary: str | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.ready = False
        try:
            state = prepare_state(state_dir)
            archive_path = default_archive()
            archive = archive_path.read_bytes()
            catalog = load_catalog(archive)
            base_archive = ARCHIVE.read_bytes() if archive_path != ARCHIVE else archive
            packs = generate_replay_packs(base_archive)
            catalogs = {"organizer": catalog, **{pack.info.id: load_catalog(pack.archive) for pack in packs}}
            primary_label = (
                "Organizer archive" if archive_path == ARCHIVE
                else f"Custom RR_DATASET ({archive_path.name})"
            )
            datasets = {
                "organizer": DatasetInfo(id="organizer", label=primary_label, archive_sha256=digest(archive)),
                **{pack.info.id: pack.info for pack in packs},
            }
            store = Store(under(state, state / "recoverready.sqlite3"))
            store.initialize(catalog.version, now())
            store.register_catalogs(item.version for item in catalogs.values())
            app.state.workspace = state
            app.state.catalog = catalog
            app.state.catalogs = catalogs
            app.state.datasets = datasets
            app.state.store = store
            app.state.restic = Restic(state, restic_binary)
            app.state.plan_cache = LRUCache(maxsize=256)
            app.state.compare_cache = LRUCache(maxsize=128)
            app.state.ready = True
        except (OSError, KeyError, ValueError, sqlite3.Error):
            LOG.error("RecoverReady startup failed while opening the local catalog or state.")
        try:
            yield
        finally:
            store_obj = getattr(app.state, "store", None)
            if store_obj is not None:
                store_obj.close()

    app = FastAPI(
        title="RecoverReady API", version="1.0.0", lifespan=lifespan,
        docs_url=None, redoc_url=None, swagger_ui_oauth2_redirect_url=None,
    )
    app.add_middleware(GuardRequests)

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request, exc):
        detail = exc.detail if isinstance(exc.detail, dict) else {}
        return json_error(
            request, exc.status_code, detail.get("code", "HTTP_ERROR"),
            detail.get("message", "The requested operation is unavailable."), detail.get("field"), exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        issue = exc.errors()[0]
        field = ".".join(str(part) for part in issue.get("loc", ()))
        return json_error(request, 422, "INVALID_REQUEST", "Check the type, range, and fields in the request.", field)

    @app.exception_handler(KeyConflict)
    async def key_conflict(request, exc):
        return json_error(request, 409, "IDEMPOTENCY_CONFLICT", str(exc))

    @app.exception_handler(ExerciseBusy)
    async def busy(request, exc):
        return json_error(request, 429, "EXERCISE_BUSY", str(exc), headers={"Retry-After": "1"})

    @app.exception_handler(sqlite3.Error)
    async def storage_unavailable(request, exc):
        return json_error(request, 503, "STORAGE_UNAVAILABLE", "The local result store is unavailable.")

    def ready():
        if not getattr(app.state, "ready", False):
            error(503, "STARTUP_UNAVAILABLE", "The local catalog or evidence store could not be opened.")
        return app.state

    def idempotency(request):
        key = request.headers.get("idempotency-key")
        if key is not None and not IDEMPOTENCY_KEY.fullmatch(key):
            error(422, "INVALID_IDEMPOTENCY_KEY", "Use 1 to 64 ASCII letters, digits, hyphens, or underscores.")
        return key

    def read_run(run_id):
        item = ready().store.run(run_id)
        if item is None:
            error(404, "RUN_NOT_FOUND", "This run is unavailable.")
        run, decisions = item
        if "coverage" not in run:
            # Upgrade compatibility: a run saved before the `coverage` field existed. Derive it
            # from the fields that have always been there, instead of rejecting the old record.
            scheduled_ids = set(run.get("schedule", ()))
            workloads = run.get("workloads", ())
            run["coverage"] = {
                "scheduled": len(scheduled_ids), "blocked": len(workloads) - len(scheduled_ids),
                "total": len(workloads),
                "blocked_workload_ids": sorted(
                    entry["workload_id"] for entry in workloads if entry["workload_id"] not in scheduled_ids
                ),
            }
        return run, decisions

    def read_exercise(exercise_id):
        item = ready().store.exercise(exercise_id)
        if item is None:
            error(404, "EXERCISE_NOT_FOUND", "This exercise is unavailable.")
        return item

    def exercise_summary(item):
        return {**item, "evidence_url": f"{API}/exercises/{item['id']}/evidence"}

    @app.get("/", include_in_schema=False)
    def home():
        page = STATIC / "index.html"
        if not page.is_file():
            return JSONResponse({"service": "RecoverReady API", "health": "/health", "api_schema": "/openapi.json"})
        return HTMLResponse(page.read_text(encoding="utf-8"))

    @app.get("/console", response_class=HTMLResponse, include_in_schema=False)
    def recovery_console():
        return (CONSOLE / "index.html").read_text(encoding="utf-8")

    @app.get("/console/assets/{name}", include_in_schema=False)
    def console_asset(name: str):
        media = {"app.js": "text/javascript", "styles.css": "text/css"}.get(name)
        if media is None:
            error(404, "ASSET_NOT_FOUND", "This asset is unavailable.")
        return Response((CONSOLE / name).read_bytes(), media_type=media)

    @app.get("/favicon.ico", include_in_schema=False)
    def favicon():
        return Response(status_code=204)

    @app.get("/assets/{name}", include_in_schema=False)
    def asset(name: str):
        media = {"app.js": "text/javascript", "styles.css": "text/css"}.get(name)
        path = STATIC / name
        if not media or not path.is_file():
            error(404, "ASSET_NOT_FOUND", "This asset is unavailable.")
        return Response(path.read_bytes(), media_type=media)

    @app.get("/health")
    def health():
        state = ready()
        return {
            "status": "ok", "catalog_version": state.catalog.version, "store_ready": True,
            "restic_available": bool(state.restic.binary),
            "db": state.store.stats(),
            "cache": {
                "plan": state.plan_cache.stats(),
                "compare": state.compare_cache.stats(),
            },
        }

    @app.get(f"{API}/catalog")
    def catalog(dataset_id: DatasetId = "organizer"):
        state = ready()
        return {**state.catalogs[dataset_id].public(), "dataset": state.datasets[dataset_id].model_dump(),
                "datasets": [item.model_dump() for item in state.datasets.values()]}

    @app.get(f"{API}/catalog/workloads/{{workload_id}}/points")
    def workload_points(workload_id: str, dataset_id: DatasetId = "organizer",
                        offset: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=200)):
        source = ready().catalogs[dataset_id]
        if workload_id not in source.workloads:
            error(404, "WORKLOAD_NOT_FOUND", "This workload is unavailable.")
        items = source.points_by_workload.get(workload_id, ())
        return {
            "items": [{
                "id": point.id, "created": utc(point.created), "backup_type": point.backup_type,
                "integrity": point.integrity, "scan": point.scan, "stored_bytes": point.stored_bytes,
                "job_status": source.jobs[point.job_id].status, "source_id": source.jobs[point.job_id].source_id,
                "complete": point.complete,
            } for point in items[offset:offset + limit]],
            "total": len(items), "offset": offset, "limit": limit,
        }

    @app.post(f"{API}/runs", response_model=RunResponse, status_code=201)
    def create_run(payload: PlanRequest, request: Request, response: Response):
        state = ready()
        key = idempotency(request)
        document = payload.model_dump(mode="json")
        if payload.dataset_id == "organizer":
            document.pop("dataset_id")
        digest = digest_payload(document)
        found = state.store.existing_key("run", key, digest)
        if found:
            response.status_code = 200
            return read_run(found)[0]
        target_catalog = state.catalogs[payload.dataset_id]
        cache_key = (target_catalog.version, digest)
        cached = state.plan_cache.get(cache_key)
        run_uuid = str(uuid4())
        if cached is not None:
            public_copy, decisions_copy = cached
            public_copy["id"] = run_uuid
            public_copy["created_at"] = now()
            computed = ComputedPlan(public_copy, decisions_copy)
        else:
            try:
                computed = build_plan(target_catalog, payload, run_uuid)
            except PlanInputError as exc:
                error(422, "INVALID_PLAN_INPUT", str(exc))
            computed.public["dataset"] = state.datasets[payload.dataset_id].model_dump()
            if payload.dataset_id != "organizer":
                for item in computed.public["workloads"]:
                    item["exercise_eligible"] = False
            state.plan_cache.put(cache_key, (computed.public, computed.decisions))
        run_id, created = state.store.add_run(computed, document, key, digest)
        if not created:
            response.status_code = 200
            return read_run(run_id)[0]
        return computed.public

    @app.get(f"{API}/runs/{{run_id}}", response_model=RunResponse)
    def get_run(run_id: str):
        return read_run(run_id)[0]

    @app.get(f"{API}/runs/{{run_id}}/workloads/{{workload_id}}/decisions")
    def run_decisions(run_id: str, workload_id: str, offset: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=200)):
        run, decisions = read_run(run_id)
        if all(item["workload_id"] != workload_id for item in run["workloads"]):
            error(404, "WORKLOAD_NOT_FOUND", "This workload is unavailable in this run.")
        items = decisions.get(workload_id, [])
        return {"items": items[offset:offset + limit], "total": len(items), "offset": offset, "limit": limit}

    @app.get(f"{API}/runs/{{run_id}}/report", response_class=HTMLResponse)
    def run_report(run_id: str):
        run, decisions = read_run(run_id)
        content = report_html(run, decisions, ready().store.exercises_for(run_id))
        return HTMLResponse(content, headers={
            "Content-Disposition": f'attachment; filename="recoverready-{run["id"]}.html"',
        })

    @app.get(f"{API}/runs/{{run_id}}/exercises", response_model=list[ExerciseResponse])
    def run_exercises(run_id: str):
        read_run(run_id)
        return [exercise_summary({**item, "run_id": run_id}) for item in ready().store.exercises_for(run_id)]

    @app.post(f"{API}/compare")
    def compare_strategies(payload: PlanRequest):
        state = ready()
        target_catalog = state.catalogs[payload.dataset_id]
        cache_key = (target_catalog.version, digest_payload(payload.model_dump(mode="json")))
        cached = state.compare_cache.get(cache_key)
        if cached is not None:
            return cached
        try:
            result = compare(target_catalog, payload)
        except PlanInputError as exc:
            error(422, "INVALID_PLAN_INPUT", str(exc))
        state.compare_cache.put(cache_key, result)
        return result

    @app.get(f"{API}/readiness")
    def readiness():
        state = ready()
        return portfolio(state.catalog, state.store.passed_rehearsals())

    @app.get(f"{API}/drills")
    def drills():
        return {"items": catalogue(), "evidence": "SIMULATED_IN_MEMORY"}

    @app.post(f"{API}/drills/{{name}}")
    def drill(name: str, payload: DrillRequest):
        if name not in DRILLS:
            error(404, "DRILL_NOT_FOUND", "This exercise is unavailable.")
        return run_drill(name, payload.variant)

    @app.get(f"{API}/audit/verify")
    def audit():
        return ready().store.verify_audit()

    @app.get(f"{API}/runs/{{run_id}}/runbook")
    def runbook(run_id: str):
        return integrations.runbook(read_run(run_id)[0])

    @app.get(f"{API}/mock/cmdb")
    def mock_cmdb():
        return {"mock": True, "items": integrations.cmdb(ready().catalog)}

    @app.get(f"{API}/mock/backup-platform")
    def mock_backup_platform():
        return {"mock": True, "items": integrations.backup_platform(ready().catalog)}

    @app.get(f"{API}/mock/monitoring")
    def mock_monitoring():
        return {"mock": True, "items": integrations.monitoring(ready().catalog)}

    @app.get(f"{API}/mock/tickets/{{run_id}}")
    def mock_tickets(run_id: str):
        return {"mock": True, "items": integrations.tickets(read_run(run_id)[0])}

    @app.post(f"{API}/exercises", response_model=ExerciseResponse, status_code=202)
    def new_exercise(payload: ExerciseRequest, request: Request, response: Response, tasks: BackgroundTasks):
        if not payload.approved:
            error(403, "APPROVAL_REQUIRED", "Approve the isolated synthetic exercise before running it.")
        state = ready()
        key = idempotency(request)
        digest = digest_payload(payload.model_dump(mode="json"))
        prior = state.store.existing_key("exercise", key, digest)
        if prior:
            item = read_exercise(prior)
            response.status_code = 202 if item["status"] == "RUNNING" else 200
            return exercise_summary(item)
        run = read_run(payload.run_id)[0]
        if (run.get("dataset") or {}).get("id", "organizer") != "organizer":
            error(409, "PLAN_NOT_ELIGIBLE", "Rehearsals are restricted to the organizer catalog fixtures.")
        selection = next((item for item in run["workloads"] if item["workload_id"] == payload.workload_id), None)
        if selection is None:
            error(404, "WORKLOAD_NOT_FOUND", "This workload is unavailable in this run.")
        if not selection["exercise_eligible"]:
            error(409, "PLAN_NOT_ELIGIBLE", "This plan has no approved synthetic exercise.")
        if selection["target_id"] != "FX-VAULT":
            error(403, "ISOLATION_REQUIRED", "Use the isolated synthetic target.")
        if run["catalog_version"] != state.catalog.version:
            error(409, "CATALOG_CHANGED", "Replan with the current catalog before rehearsing.")
        if not state.restic.binary:
            error(503, "RESTIC_UNAVAILABLE", "Local restic must be available to verify the backup.")
        identifier, created = state.store.admit(str(uuid4()), run["id"], payload.workload_id, now(), key, digest)
        item = read_exercise(identifier)
        if created:
            tasks.add_task(rehearse, state.workspace, state.restic, state.store, item, run, selection)
        elif item["status"] != "RUNNING":
            response.status_code = 200
        return exercise_summary(item)

    @app.get(f"{API}/exercises/{{exercise_id}}", response_model=ExerciseResponse)
    def get_exercise(exercise_id: str):
        return exercise_summary(read_exercise(exercise_id))

    @app.get(f"{API}/exercises/{{exercise_id}}/evidence")
    def exercise_evidence(exercise_id: str):
        item = read_exercise(exercise_id)
        if item["evidence_json"] is None:
            error(409, "EXERCISE_IN_PROGRESS", "Evidence is available when the exercise ends.")
        return json.loads(item["evidence_json"])

    return app
