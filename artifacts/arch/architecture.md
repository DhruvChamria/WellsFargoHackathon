# RecoverReady (UC02, Team T10) — System Architecture

RecoverReady is an offline, deterministic Data Protection and Recovery Simulator. It answers the core operational-resilience question: *if a critical workload or site fails right now, can we recover it safely, from which copy and destination, in what order, and how quickly?*

The prototype operates exclusively on synthetic data, establishes no production connections, and performs no production restores. Every modeling assumption is printed alongside every run so operators and reviewers can inspect the exact evidence behind each verdict.

---

## 1. Architectural Principle: Three Independent Proofs

A successful backup job demonstrates only that a copy was written. RecoverReady separates recovery readiness into three explicit proofs that are never conflated:

| Proof | Question Answered | Enforcing Modules |
|---|---|---|
| Point Trust | Is a specific recovery point safe, intact, in retention, and clean for this incident? | `engine.py` (`assess_point`), `catalog.py` |
| Route and Schedule Feasibility | Is there a reachable, compatible, isolated destination with sufficient repository space, host space, slots, bandwidth, and valid dependency order? | `engine.py` (`assess_target`), `schedule.py` (`Calendar`, `cycle_paths`) |
| Recovery Validation | Does a recovered synthetic artifact pass cryptographic, entropy, and format-aware semantic checks? | `exercises.py`, `backup.py`, `fixtures.py` |

Every planning, ranking, scheduling, and risk calculation is deterministic Python with zero non-deterministic model calls in the decision path.

---

## 2. Container Topology and Runtime Architecture

The submission builds as a single multi-stage Docker image (`Dockerfile`, non-root UID `10001:10001`) that requires network access only at image build time. All tests, simulations, reports, and rehearsals execute offline (`--network=none`).

![RecoverReady system architecture](architecture.svg)

At runtime, `recoverready.serve` (`code/src/recoverready/serve.py`) supervises two loopback-coordinated processes on a single published port (`8080`):

1. **FastAPI Decision Service (`127.0.0.1:8081`, `app.py`):** Exposes the versioned `/api/v1/*` JSON API, HTML evidence reports, mock enterprise integration endpoints, `/health` diagnostics, and the OpenAPI schema.
2. **Next.js 16.5 / React 19.3 Field Report (`0.0.0.0:8080`, standalone Node 24 server built from `code/src/recoverready/static/`):** Serves Field Report at `/` with the catalog selector, recovery policies and readiness tools. It forwards `/api/v1/*`, `/health`, and `/openapi.json` to `127.0.0.1:8081` and redirects legacy saved-run links.

---

## 3. Modular Code Structure (`code/src/recoverready/`)

The Python backend comprises 29 modules (6,174 lines) organized by single responsibility, paired with the consolidated Next.js 16.5 / React 19.3 Field Report interface (23 source/config files, including 11 React components under `code/src/recoverready/static/src/components/`):

| Module / Directory | Responsibility |
|---|---|
| `serve.py` | Single-container process supervisor running Uvicorn (`127.0.0.1:8081`) and standalone Next.js (`0.0.0.0:8080`) with clean `SIGTERM`/`SIGINT` teardown. |
| `app.py` | FastAPI application, `GuardRequests` security middleware (CSP, origin check, JSON-only, duplicate-key rejection, 64 KiB body cap), idempotency-key handling, `RR_DATASET` catalog wiring, and `/api/v1/*` routes. |
| `cache.py` | Thread-safe bounded content-addressed `LRUCache` keyed by `(catalog.version, request_sha256)` with defensive deep copies and single-flight per-key lock coalescing (`get_or_compute`). |
| `models.py` | Strict Pydantic v2 request/response contracts and frozen dataclasses for `Catalog`, `Workload`, `Policy`, `Job`, `Point`, `Target`, `Scenario`, and `PlanPolicy` (8 configurable policy knobs). |
| `catalog.py` + `data/overlay-v1.json` | Read-only ZIP loader (`docs/Data and FAQs/data.zip` or `RR_DATASET` override), schema validation, SHA-256 catalog versioning, optional `data/extensions/*.csv` ingestion (`apply_extensions`), and synthetic fixture/scenario overlay. |
| `replay_catalogs.py` | Deterministic seed-10 replay catalog generator deriving two organizer-schema archives differing only in `RP00733` integrity status, plus SHA-256 manifests. |
| `datagen/` (8 modules) | Seeded enterprise catalog generator (`demo` 6, `small` 20, `medium` 50, `large` 200, `enterprise` 500 workloads) emitting all 6 core CSVs, `scenarios.json`, all 8 `data/extensions/*.csv`, and a verified SHA-256 `manifest.json`. |
| `engine.py` | Point trust gate, target/component gate, security-first or time-first ranking, cumulative capacity and host-space reservation, business impact modeling, 5-guardrail matrix, and plain-language explanation builder. |
| `schedule.py` | Indexed resource `Calendar` (`_by_target`, `_by_lane`), `exclusive_lane` and slot-aware event-driven `fair_share` bandwidth sharing, Lillibridge restore locality factor, 6-phase timing model, and iterative Tarjan SCC `cycle_paths()`. |
| `insights.py` | Plan explainability and quantitative risk analytics: `resilience_curve` (Bruneau $R_{\text{loss}}$ integral), `pert_rto_risk` (PERT 3-point breach probability), `cpm_slack` (dependency-graph float), `minimal_recourse` (exact ceiling Mbps for nominal RTO and clean `MET`), `queued_behind`, `extra_rpo_cost_s`, `dependent_delays`, `single_blocker`, `protection_drift`, `residency_warning`, `business_deadline`, and the 9-item failure-mode checklist. |
| `comparison.py` | Parallel `ThreadPoolExecutor` comparison engine running 5 strategy baselines, 6 resource/policy sensitivity reruns (`what_would_help`), NIST SP 800-160 Vol. 2 `counterfactual_attribution`, and 4 minimum viable recovery missions. |
| `readiness.py` | Portfolio readiness evaluator computing `by_tier` (`tier_1`, `tier_2`, `tier_3`) readiness percentages, RPO/isolation/chain coverage, and 30-day rehearsal staleness (`DEMONSTRATED`, `STALE`, `NOT_DEMONSTRATED`). |
| `drills.py` | 13 deterministic in-memory failure drills (`backup-anomaly`, `certificate`, `identity`, `index-split`, `ledger-gap`, `log-chain`, `payment-replay`, `pod-loss`, `record-deletion`, `reference-data`, `settlement-deadline`, `third-party`, `vm-loss`) with baseline pass and injected failure variants. |
| `fixtures.py` | Parallel 4-thread seeded synthetic payload generator (`tiny` 4 MiB, `small` 1 GB, `small_5gb` 5 GB, `medium` 20 GB, `large_50gb` 50 GB) with mixed file sizes, random/repeating/duplicate/CSV content, v1-to-v2 change activity, SQLite DB, Kubernetes YAML, pre-backup SHA-256 oracles, and symlink/path-traversal rejection. |
| `backup.py` | Allowlisted local `restic` adapter restricted to `init`, `backup`, `snapshots`, and `check --read-data` using an app-owned random password file. |
| `exercises.py` | Guarded controlled rehearsal runner on `FX-VAULT` with fault injection, isolated scratch materialization, automatic cleanup, and 3-layer validation (per-file SHA-256 + tree Merkle root, $O(1)$-RAM streaming Shannon entropy screen, and SQLite PRAGMA/FK/canary queries). |
| `protection.py` + `cli.py` | Gold (15 min / 7 day) and Silver (hourly / 30 day) scheduled backup window verification and CLI commands (`fixtures`, `catalog-fixtures`, `backup-run`, `backup-verify`). |
| `store.py` | WAL-tuned, thread-local pooled SQLite store (schema v3, 32 MiB page cache, 128 MiB mmap, 6 secondary/partial indexes, `json_valid` triggers, single-query `LEFT JOIN` append-only SHA-256 audit chain covering `result_json` and `decisions_json`). |
| `reports.py` | HTML-escaped management summary and engineering evidence report generator (`GET /api/v1/runs/{id}/report`). |
| `integrations.py` | Ordered recovery runbook generator (`GET /api/v1/runs/{id}/runbook`) and read-only synthetic mock endpoints for CMDB, backup platform, monitoring, and ticketing. |
| `static/` | Next.js 16.5 / React 19.3 consolidated Field Report (`FieldReport.jsx`, `IncidentPlanner.jsx`, `RecoveryResults.jsx`, `RecoveryAnalysis.jsx`, `RecoveryPoints.jsx`, `ReadinessTools.jsx`, `ExerciseEvidence.jsx`, `WorkloadBriefing.jsx`, `Shell.jsx`, `Primitives.jsx`, `DesignSystem.jsx`) and same-origin `/api/v1/*` proxy. |

---

## 4. Modeled Topology and Catalog Scope

![Sites, recovery targets, and constraints](topology.svg)

- **Organizer archive (`docs/Data and FAQs/data.zip`):** 20 workloads across 12 platforms (Linux, Windows, Oracle, PostgreSQL, SQL Server, SAP HANA, Hadoop, Exchange, SAP, VMware, Kubernetes, Elasticsearch), 20 backup policies, 1,683 jobs, 1,499 recovery points, 12 dependency edges (with Identity Services `WL009` as the primary hub), 4 recovery targets (`TGT001` Disk India, `TGT002` Object Storage India, `TGT003` DR Storage US, `TGT004` Isolated Immutable Cyber Vault India), and 5 incidents (`SCN001`–`SCN005`).
- **Synthetic overlay (`data/overlay-v1.json`):** Adds 4 rehearsal fixture workloads (`FX-LINUX`, `FX-DB`, `FX-KUBE`, `FX-WEB`), isolated fixture targets (`FX-BACKUP`, `FX-VAULT`), 6 fixture scenarios (`FX-DELETION`, `FX-DB-CORRUPTION`, `FX-KUBE-LOSS`, `FX-CAPACITY`, `FX-RANSOMWARE`, `FX-COMPONENT-DOWN`), and 4 organizer-workload stress scenarios (`RR-IDENTITY`, `RR-KEY-OUTAGE`, `RR-CYCLE`, `RR-CONCURRENT`), for **15 total scenarios** plus **13 in-memory drills**.

---

## 5. End-to-End Decision Pipeline

1. **Input validation and normalization:** Validates scenario ID, workload scope, overrides (workloads, targets, points, incident cutoffs, services, dependencies, deadlines), `chain_assumption` (`strict` or `assumed_complete`), and `PlanPolicy` (`selection`, `ordering`, `retention_boundary`, `isolated_copy`, `replicated_copy`, `staging_overhead`, `bandwidth_sharing`, `restore_locality_factor`).
2. **Dependency resolution and cycle detection:** Expands affected/unavailable prerequisites into graph $G = (V, E)$. Runs iterative Tarjan SCC (`cycle_paths`) to report cycle members with explicit witness paths (`DEPENDENCY_CYCLE`) and blocks downstream dependents (`DEPENDENCY_BLOCKED`) without silently dropping edges.
3. **Recovery-point trust gate (`assess_point`):** Classifies every point (`TRUSTED`, `UNTRUSTED`, `EXPIRED`, `FAILED`, `CORRUPTED`, `UNVERIFIED`, `UNREACHABLE`) by evaluating job status, policy status, incident/compromise/corruption/deletion cutoffs, retention boundary, integrity status, malware scan status, chain ancestry (`CHAIN_UNPROVEN` in strict mode), cyber immutability/isolation, key-service availability, and source reachability.
4. **Destination and component gate (`assess_target`):** Checks destination enablement, site outage, target type, platform compatibility, isolation/immutability, network, credentials, DNS, host reachability, compute, storage, image registry, validator, slots, bandwidth, and cumulative repository + host free space (including `staging_overhead`). When blocked, ranks nearest-miss candidates so the true root cause appears first.
5. **Safe ranking and scheduling:** Ranks safe `(point, target)` pairs via `security_first` (verified/clean ahead of unknown evidence) or `time_first` (earliest validated finish within safe pairs). Schedules workloads in topological wave order on the indexed `Calendar` (`exclusive_lane` or slot-aware `fair_share` processor-sharing redistribution).
6. **6-phase timing, verdict, and explainability:**
   - Completion time = `dependency_wait + queue + retrieval + transfer + processing + validation`.
   - Status = `MET`, `AT_RISK` (conditional unknown evidence or $1.25\times$ upper sensitivity exceeds RTO), `FAILED` (RPO or RTO missed), or `BLOCKED`.
   - Attaches `resilience_curve`, `pert_risk`, `cpm_slack`, `minimal_recourse`, `queued_behind`, `extra_rpo_cost_s`, `dependent_delays`, `single_blocker`, `alternatives`, `guardrails`, and `failure_modes`.
7. **Persistence and audit:** Stores run JSON, point decisions, and idempotency keys atomically in WAL-tuned SQLite (`BEGIN IMMEDIATE`) and appends a SHA-256 hash-chain record covering both `result_json` and `decisions_json`.

---

## 6. Persistence, Caching, and Enterprise Scaling

- **Offline SQLite store (`store.py`):** Chosen intentionally so the entire stack runs inside a single offline Docker container (`self-check.sh` runs with `--network=none`). Uses thread-local connection pooling, `PRAGMA journal_mode=WAL`, `synchronous=NORMAL`, 32 MiB page cache, 128 MiB memory-mapped I/O, 6 secondary and partial unique indexes (enforcing at most one `RUNNING` exercise at the database layer), `BEFORE INSERT`/`UPDATE` `json_valid` triggers, and single-query `LEFT JOIN` audit verification.
- **Enterprise PostgreSQL parity reference ([postgres_schema.sql](postgres_schema.sql)):** Design reference DDL (verified against PostgreSQL 18.3) providing `JSONB`, `GIN` indexes, `BIGSERIAL`, `TIMESTAMPTZ`, partial unique index, and `PL/pgSQL` append-only audit triggers for future multi-replica deployments. Not executed by the offline container.
- **Content-addressed single-flight caching (`cache.py`):** Caches pure deterministic plan templates and comparison outputs keyed by `(catalog.version, request_sha256)` with bounded LRU eviction and per-key lock coalescing. No TTL is required because correctness is guaranteed by the content digest. In a future production deployment with live CMDB and backup-platform REST adapters, external read caches should pair short-TTL cache-aside (30–300 s) with webhook invalidation so stale trust metadata is never served past its TTL.

---

## 7. Security Controls and Explicit Boundaries

**Enforced in code:**
- Read-only ingestion of organizer data; zero production connectors; zero destructive actions.
- `restic` binary strictly allowlisted to `init`, `backup`, `snapshots`, and `check --read-data` (no restore subcommand).
- Rehearsals require explicit API `approved: true`, isolated `FX-VAULT` target, unchanged catalog version, app-owned `.recoverready-owned` state marker, symlink/reparse-point rejection, single active execution lock, and mandatory scratch cleanup.
- HTTP guard middleware rejects cross-origin writes, non-JSON writes, duplicate JSON keys, non-finite JSON constants, unknown schema fields, and payloads $\ge 64\text{ KiB}$; responses enforce strict CSP, `nosniff`, `no-referrer`, and `no-store`.
- Container runs as non-root UID `10001:10001`.

**Explicit boundaries (stated honestly):**
- No user authentication or RBAC; designed for trusted loopback/sandbox use.
- Isolation and immutability on the 20 enterprise catalog workloads are modeled attributes from the synthetic archive, not probed infrastructure.
- Rehearsals materialize bytes from sealed synthetic fixtures alongside a separate local `restic` snapshot and repository check; they validate the recovery pipeline and checks rather than claiming production restoreability.
- The SQLite audit chain is tamper-evident, not tamper-proof against an administrator with direct write access to the database file.

See [RESEARCH_COVERAGE.md](RESEARCH_COVERAGE.md), [EVALUATION-GUIDE.md](EVALUATION-GUIDE.md), [TECHNICAL-NOTE.md](../../docs/TECHNICAL-NOTE.md), and [INTEGRATION.md](../../code/src/recoverready/static/INTEGRATION.md) for detailed formulas, API contracts, and evidence mappings.
