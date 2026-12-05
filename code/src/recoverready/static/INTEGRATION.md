# Field Report API contract

Field Report calls same-origin `/api/v1` URLs through `src/lib/api.js`. The Next.js route handler forwards them to `NEXT_PUBLIC_API_BASE_URL` in `.env.local`. The browser needs no cross-origin preflight. FastAPI's origin guard still protects writes, and downloads retain their upstream headers.

There is no token or session requirement. The client sends `Content-Type: application/json` for writes and an `Idempotency-Key` for run and exercise creation. A retried plan reuses its original key. Controlled exercises require `approved: true` and the existing fixture eligibility checks.

## Simulator endpoints

Paths in this table are relative to `/api/v1`. GET requests have no JSON body. Standard API errors include `code`, `message`, `field`, and `request_id`. Schema failures return 422. The POST guard can also return 400 for malformed JSON, 403 for an untrusted origin, 413 for an oversized request, or 415 for a non-JSON body. Storage or startup failures can return 503.

| Method and path | Input | Response and route-specific statuses | Consumer |
|---|---|---|---|
| GET `/catalog` | Optional `dataset_id` | 200 catalog with workloads, policies, targets, scenarios, dependencies, defaults, organizer counts, provenance, dataset and available datasets | Field Report initial load and replay restoration |
| GET `/catalog/workloads/{workload_id}/points` | Workload ID, optional `dataset_id`, `offset`, `limit` | 200 paged points with integrity, scan and job status, or 404 for an unknown workload | Incident Planner candidate-point selector |
| POST `/runs` | `scenario_id`, optional `dataset_id`, `workload_ids`, `overrides`, `chain_assumption`, `policy` | 201 new run, 200 matching idempotent replay, 409 key conflict, 422 invalid plan | Field Report plan form |
| GET `/runs/{run_id}` | Run ID | 200 saved run with workload results, coverage, warnings, schedule, effective inputs and analysis, or 404 | Field Report saved-run URL |
| GET `/runs/{run_id}/workloads/{workload_id}/decisions` | Run and workload IDs, `offset`, `limit` | 200 `{items, total, offset, limit}` with point and target decisions, or 404 | Recovery Points pagination |
| GET `/runs/{run_id}/report` | Run ID | 200 HTML attachment with evidence, or 404 | Download report |
| GET `/runs/{run_id}/exercises` | Run ID | 200 exercise summaries, including an empty list, or 404 | Exercise Evidence history |
| POST `/exercises` | `{run_id, workload_id, approved}` | 202 accepted or running, 200 completed idempotent replay, 403 approval or isolation required, 404 unknown run/workload, 409 ineligible plan or key conflict, 429 busy, 503 restic unavailable | Run exercise |
| GET `/exercises/{exercise_id}` | Exercise ID | 200 status, timestamps and evidence URL, or 404 | Exercise Evidence polling |
| GET `/exercises/{exercise_id}/evidence` | Exercise ID | 200 evidence JSON with checks and runtime, 404 unknown exercise, 409 in progress | Exercise Evidence and JSON download |
| POST `/compare` | Same payload as `POST /runs` | 200 scenario, strategies, proposed changes, missions and note, or 422 invalid plan | Available via API. Field Report compares two saved runs locally. |
| GET `/readiness` | None | 200 timestamp, summary, workload evidence and note | Available via API |
| GET `/drills` | None | 200 drill catalog and simulation evidence label | Available via API |
| POST `/drills/{name}` | Drill name and `{variant: "baseline" \| "failure"}` | 200 name, variant, seed, evidence, status, blocker, checks and facts, or 404 unknown drill | Available via API |
| GET `/audit/verify` | None | 200 audit integrity result | Available via API |
| GET `/runs/{run_id}/runbook` | Run ID | 200 runbook steps, gates, blocked workloads and cleanup, or 404 | Available via API |
| GET `/mock/cmdb` | None | 200 `{mock, items}` with workload metadata | Synthetic integration endpoint. Field Report uses the live catalog instead. |
| GET `/mock/backup-platform` | None | 200 `{mock, items}` with backup metadata | Synthetic integration endpoint |
| GET `/mock/monitoring` | None | 200 `{mock, items}` with monitoring signals | Synthetic integration endpoint |
| GET `/mock/tickets/{run_id}` | Run ID | 200 `{mock, items}` with ticket previews, or 404 | Synthetic integration endpoint |

## Service routes and setup

| Method and path | Response | Consumer |
|---|---|---|
| GET `/` | FastAPI service info JSON, or legacy HTML if installed | Backend service entry. The user-facing homepage is Next.js `/`. |
| GET `/health` | 200 readiness, catalog version and restic availability, or 503 | Windows launcher and integration checks |
| GET `/openapi.json` | 200 OpenAPI schema | API contract inspection |
| GET `/favicon.ico` | 204 | No legacy icon payload |
| GET `/assets/{name}` | 200 existing legacy CSS/JS, or 404 | Legacy compatibility. Next.js serves its own assets. |

SQLite initializes automatically in `RR_STATE_DIR` or the repository's local state directory. The bundled synthetic catalog supplies the data. A verified local `restic` executable is required for measured recovery exercises. Planning, downloads, and in-memory simulations work without it.

Saved runs and audit records are append-only. A replan creates a new snapshot. Withdrawing a point applies to the selected run. The integration suite tests those behaviors in place of update and delete.
