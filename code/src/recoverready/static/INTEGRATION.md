# RecoverReady API Contract and Service Integration

Field Report (Next.js 16.5 on port `8080`) calls same-origin `/api/v1/*` URLs through `src/lib/api.js`. Its App Router handler (`src/app/api/v1/[...segments]/route.js`) forwards requests to FastAPI (`NEXT_PUBLIC_API_BASE_URL`, defaulting to `http://127.0.0.1:8081` inside the Docker container via `serve.py`). The reviewer starts at `/`. Next.js redirects legacy `/console?run=<id>` links to `/?run=<id>`.

No authentication token or session cookie is required for local sandbox use. Every `POST` request must include `Content-Type: application/json`; write endpoints accept an optional `Idempotency-Key` header (`^[A-Za-z0-9_-]{1,64}$`). Controlled rehearsal execution requires explicit `approved: true`, an eligible fixture workload, target `FX-VAULT`, and a matching catalog version.

---

## 1. Error Envelope and Request Guards

All API errors return JSON with `{code, message, field, request_id}` and standard security headers (`Content-Security-Policy`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, `Cache-Control: no-store`, `X-Request-Id`):

- `400 MALFORMED_JSON` — invalid JSON syntax, duplicate object keys, or non-finite constants (`NaN`, `Infinity`).
- `403 ORIGIN_FORBIDDEN` / `APPROVAL_REQUIRED` / `ISOLATION_REQUIRED` — cross-site write, unapproved exercise, or non-isolated target.
- `404 *_NOT_FOUND` — unknown run, workload, exercise, drill, or asset.
- `409 IDEMPOTENCY_CONFLICT` / `PLAN_NOT_ELIGIBLE` / `CATALOG_CHANGED` / `EXERCISE_IN_PROGRESS`.
- `413 PAYLOAD_TOO_LARGE` — request body $\ge 64\text{ KiB}$.
- `415 JSON_REQUIRED` — `POST` without `application/json`.
- `422 INVALID_REQUEST` / `INVALID_PLAN_INPUT` / `INVALID_IDEMPOTENCY_KEY`.
- `429 EXERCISE_BUSY` — single active rehearsal already running (`Retry-After: 1`).
- `503 STARTUP_UNAVAILABLE` / `STORAGE_UNAVAILABLE` / `RESTIC_UNAVAILABLE`.

---

## 2. Versioned `/api/v1` Endpoints

| Method and Path | Input | Response and Status Codes | Primary Consumer |
|---|---|---|---|
| `GET /api/v1/catalog` | Optional `dataset_id` (`organizer`, `replay_baseline`, `replay_integrity_failed`) | `200` catalog metadata, workloads, policies, targets, scenarios, dependencies, defaults, organizer counts, provenance, active dataset SHA-256, and available datasets | Field Report startup, catalog selection and saved-run restoration |
| `GET /api/v1/catalog/workloads/{workload_id}/points` | `workload_id`, optional `dataset_id`, `offset` ($\ge 0$), `limit` (`1..200`) | `200` paginated recovery points with integrity, scan, job status, source, and chain completeness; `404` unknown workload | Candidate-point selector |
| `POST /api/v1/runs` | `PlanRequest` (`scenario_id`, optional `dataset_id`, `workload_ids`, `overrides`, `chain_assumption`, `policy`) | `201` new run (backed by content-addressed single-flight `plan_cache` and persisted to WAL SQLite + SHA-256 audit); `200` idempotent replay; `409` key conflict; `422` invalid input | Field Report incident planner |
| `GET /api/v1/runs/{run_id}` | `run_id` | `200` saved run with workload outcomes, 6-phase timings, insights (`pert_risk`, `cpm_slack`, `minimal_recourse`, `queued_behind`, `dependent_delays`, `baseline_newest_first.extra_rpo_cost_s`, `guardrails`), `analysis` (`resilience_curve`, `failure_modes`, `by_tier`, `timing`), `coverage`, and `warnings`; `404` | Saved-run URL reload |
| `GET /api/v1/runs/{run_id}/workloads/{workload_id}/decisions` | `run_id`, `workload_id`, `offset`, `limit` (`1..200`) | `200` `{items, total, offset, limit}` with per-point `state`, trust reasons, and per-target eligibility reasons; `404` | Recovery point decision table pagination |
| `GET /api/v1/runs/{run_id}/report` | `run_id` | `200` escaped HTML attachment (`recoverready-{run_id}.html`) with management summary, checks, resilience/PERT/CPM/recourse notes, rehearsal evidence, and technical appendix; `404` | Download report |
| `GET /api/v1/runs/{run_id}/runbook` | `run_id` | `200` ordered recovery steps, reintegration gates, blocked workloads, and cleanup guidance; `404` | Download ordered runbook |
| `GET /api/v1/runs/{run_id}/exercises` | `run_id` | `200` list of exercise summaries with `evidence_url`; `404` | Exercise history |
| `POST /api/v1/exercises` | `{run_id, workload_id, approved}` | `202` accepted/running; `200` completed idempotent replay; `403` approval/isolation; `404`; `409`; `429` busy; `503` restic unavailable | Controlled synthetic rehearsal |
| `GET /api/v1/exercises/{exercise_id}` | `exercise_id` | `200` exercise status, timestamps, and `evidence_url`; `404` | Exercise status polling |
| `GET /api/v1/exercises/{exercise_id}/evidence` | `exercise_id` | `200` retained JSON receipt (`backup` restic proof, `checks`, `manifest_root_sha256`, `entropy_screen`, `validation_layers`, `phases_s`, `cleanup`); `404`; `409` while running | Evidence inspection and JSON export |
| `POST /api/v1/compare` | Same `PlanRequest` body as `POST /api/v1/runs` | `200` parallel-computed (and LRU-cached) `strategies` (5 baselines with `safe_resilience_loss_s`), `what_would_help` (6 reruns), `counterfactual_attribution` (4 structural factors), `missions` (4 minimum viable missions); `422` | Readiness tools → Compare strategies |
| `GET /api/v1/readiness` | None | `200` portfolio readiness `as_of`, overall `summary`, `by_tier` (`tier_1`/`tier_2`/`tier_3` readiness % and staleness counts), and per-workload `workloads[]` | Readiness tools → Portfolio readiness |
| `GET /api/v1/drills` | None | `200` catalog of 13 seeded in-memory failure drills (`evidence: "SIMULATED_IN_MEMORY"`) | Readiness tools → Fault drills |
| `POST /api/v1/drills/{name}` | `name` and `{variant: "baseline" \| "failure"}` | `200` deterministic drill status, blocker, checks, and facts; `404` unknown drill | Readiness tools → Fault drills |
| `GET /api/v1/audit/verify` | None | `200` single-query `LEFT JOIN` SHA-256 chain verification (`entries`, `intact`, `problems`, `head`) covering `result_json`, `decisions_json`, and `evidence_json` | Readiness tools → Verify evidence chain |
| `GET /api/v1/mock/cmdb` | None | `200` `{mock: true, items}` synthetic CMDB inventory projection | Mock enterprise integration |
| `GET /api/v1/mock/backup-platform` | None | `200` `{mock: true, items}` synthetic backup platform summary | Mock enterprise integration |
| `GET /api/v1/mock/monitoring` | None | `200` `{mock: true, items}` synthetic monitoring signals | Mock enterprise integration |
| `GET /api/v1/mock/tickets/{run_id}` | `run_id` | `200` `{mock: true, items}` synthetic incident/remediation tickets for the run; `404` | Mock enterprise integration |

---

## 3. Service and Diagnostic Routes

| Method and Path | Response | Purpose |
|---|---|---|
| `GET /health` | `200` `{status, catalog_version, store_ready, restic_available, db: {engine, journal_mode, schema_version, secondary_indexes, runs, exercises}, cache: {plan, compare}}` or `503` | Container `HEALTHCHECK`, launcher readiness, DB and LRU cache metrics |
| `GET /console?run=<id>` | `308` redirect to `/?run=<id>` | Saved-link compatibility on Next.js |
| `GET /console/assets/{name}` and `GET /assets/{name}` | `404` | Retired browser assets |
| `GET /design` | `404` in production | Developer-only component gallery |
| `GET /` (on FastAPI `8081`) | `200` service metadata JSON (Next.js serves user homepage at `8080/`) | Internal backend entry |
| `GET /openapi.json` | `200` OpenAPI 3.1 schema | Machine-readable API specification |

Setup and strategy requests share the same input form. Field Report explicitly uses Strict by default. Direct API callers retain the historical default for an omitted chain mode. Opening a saved run restores its input catalog and provenance.
