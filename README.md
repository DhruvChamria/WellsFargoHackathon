# RecoverReady — Data Protection and Recovery Simulator (UC02, Team T10)

## Table of Contents

- [Problem and Objective](#problem-and-objective)
- [Solution Overview](#solution-overview)
- [Architecture](#architecture)
- [Capabilities and Evaluation Mapping](#capabilities-and-evaluation-mapping)
- [Quick Start and Commands](#quick-start-and-commands)
- [Testing, Benchmarks, and Verification](#testing-benchmarks-and-verification)
- [Tech Stack and Dependencies](#tech-stack-and-dependencies)
- [Security and Safe-Simulation Boundaries](#security-and-safe-simulation-boundaries)
- [Documentation Index](#documentation-index)
- [Team](#team)

---

## Problem and Objective

A successful backup job confirms only that a copy was created; it does not prove that a workload can be recovered safely, in dependency order, to a viable target, and validated within Recovery Point Objective (RPO) and Recovery Time Objective (RTO) limits. Live disaster-recovery drills are expensive and hard to execute frequently across heterogeneous enterprise platforms.

RecoverReady shifts resilience engineering from backup-job compliance to measurable, evidence-backed recovery readiness. Using strictly synthetic inventory, policy, job-history, recovery-point, dependency, and target-capacity data (from [docs/Data and FAQs/data.zip](docs/Data%20and%20FAQs/data.zip) or any schema-compatible `RR_DATASET` archive), the simulator answers:

> *If this system fails now, can we recover it safely, from where, in what order, how quickly, and what must change first?*

---

## Solution Overview

RecoverReady separates recovery confidence into three explicit, non-conflated layers:

1. **Recovery-Point Trust Evaluation (`engine.py`):** Evaluates every candidate recovery point independently across job outcome, policy enablement, incident/compromise/corruption/deletion cutoffs, retention boundaries, integrity checks, malware scan status, backup-chain ancestry (`strict` vs `assumed_complete`), cyber immutability and isolation, key-service health, and source repository accessibility. Classifies every point (`TRUSTED`, `UNTRUSTED`, `EXPIRED`, `FAILED`, `CORRUPTED`, `UNVERIFIED`, `UNREACHABLE`) and quantifies the exact `extra_rpo_cost_s` incurred when skipping an unsafe newer point.
2. **Dependency-Aware, Contention-Aware Scheduling and Explainability (`schedule.py`, `insights.py`, `comparison.py`):** Builds the transitive dependency DAG, detects cycles via iterative Tarjan SCC without silently dropping edges, enforces cumulative repository and host free space (with configurable `staging_overhead`), and models 6-phase recovery durations (`dependency_wait`, `queue`, `retrieval`, `transfer`, `processing`, `validation`) under either `exclusive_lane` or slot-aware event-driven `fair_share` bandwidth sharing with Lillibridge deduplication fragmentation locality (`restore_locality_factor`). Outputs Bruneau cumulative resilience loss ($R_{\text{loss}}$), PERT 3-point RTO breach probability, dependency-graph CPM float, closed-form minimal counterfactual recourse (`min_bandwidth_mbps_for_rto`), `queued_behind` blame tracing, NIST SP 800-160 Vol. 2 counterfactual bottleneck attribution, and minimum viable recovery missions.
3. **Isolated Controlled Rehearsal Proof (`fixtures.py`, `backup.py`, `exercises.py`):** On three sealed synthetic workload categories (`FX-LINUX`, `FX-DB`, `FX-KUBE`), executes local `restic` snapshot and `check --read-data` verification, injects a synthetic fault into a disposable copy, materializes the sealed fixture in an isolated scratch directory (`FX-VAULT`), runs three independent validation layers (per-file SHA-256 + tree Merkle root, $O(1)$-RAM streaming Shannon entropy ransomware screen, and format-aware SQLite PRAGMA/foreign-key/canary checks), retains evidence in a tamper-evident WAL SQLite audit chain, and cleans up scratch state automatically.

---

## Architecture

![RecoverReady system architecture](artifacts/arch/architecture.svg)

A single multi-stage non-root Docker container (`Dockerfile`, UID `10001:10001`) runs `recoverready.serve`, publishing Field Report on loopback port `8080`:

- **Field Report UI (`/`):** Next.js 16.5 / React 19.3 application proxying same-origin `/api/v1/*` requests to FastAPI on loopback `127.0.0.1:8081`.
- **Reviewer workflow:** Configure the incident and catalog, then open **Change recovery assumptions** or **Readiness tools** on the same page. Existing `/console?run=<id>` links redirect to `/?run=<id>`.
- **Deterministic Backend (29 Python modules, 6,198 lines):** FastAPI + content-addressed single-flight `LRUCache` (`cache.py`) + deterministic planner/scheduler/analytics + WAL-tuned pooled SQLite (`store.py`, schema v3, 6 indexes, `result + decisions` SHA-256 audit chain) + allowlisted Debian-packaged `restic`.

See [artifacts/arch/architecture.md](artifacts/arch/architecture.md) for the complete module breakdown and topology diagram ([artifacts/arch/topology.svg](artifacts/arch/topology.svg)).

---

## Capabilities and Evaluation Mapping

| Capability | Where to Inspect or Run |
|---|---|
| 15 recovery scenarios (5 organizer `SCN001`–`SCN005`, 6 fixture `FX-*`, 4 overlay `RR-*`) | UI scenario selector or `POST /api/v1/runs` |
| 13 seeded in-memory failure drills (`pod-loss`, `vm-loss`, `log-chain`, `payment-replay`, `settlement-deadline`, etc.) | Field Report → Readiness tools → Fault drill or `GET /api/v1/drills`, `POST /api/v1/drills/{name}` |
| Strategy comparison (5 baselines), 6 what-would-help reruns, counterfactual bottleneck attribution, 4 minimum viable missions | Field Report → Readiness tools → Compare strategies or `POST /api/v1/compare` |
| Portfolio readiness with `by_tier` (`tier_1`/`tier_2`/`tier_3`) readiness percentage and 30-day rehearsal staleness | Field Report → Readiness tools → Portfolio readiness or `GET /api/v1/readiness` |
| Controlled rehearsals with 3-layer proof (30 Linux checks, 12 SQLite checks, 12 Kubernetes checks) | Approve and run on `FX-LINUX`, `FX-DB`, or `FX-KUBE`, or `POST /api/v1/exercises` |
| Management summary + engineering HTML report and ordered recovery runbook | `GET /api/v1/runs/{id}/report` and `GET /api/v1/runs/{id}/runbook` |
| Tamper-evident append-only SHA-256 audit chain (`result_json` + `decisions_json`) | Field Report → Readiness tools → Verify evidence chain or `GET /api/v1/audit/verify` |
| Mock enterprise integration endpoints (CMDB, backup platform, monitoring, tickets) | `GET /api/v1/mock/{cmdb,backup-platform,monitoring,tickets/{run_id}}` |
| Seeded synthetic payload generator (`tiny` 4 MiB, `small` 1 GB, `small_5gb` 5 GB, `medium` 20 GB, `large_50gb` 50 GB) | `python -m recoverready.cli fixtures --preset small_5gb --seed 10` |
| Seeded enterprise catalog generator (`demo` 6 .. `enterprise` 500 workloads + 8 `data/extensions/*.csv`) | `python -m recoverready.datagen generate --seed 7 --profile enterprise --out /tmp/rr-ds` |

For a complete rubric-by-rubric walkthrough (Outcomes 1–7, Core Requirements 8–15, and all 6 scoring weights), see [artifacts/arch/EVALUATION-GUIDE.md](artifacts/arch/EVALUATION-GUIDE.md).

---

## Quick Start and Commands

### 1. Run with Docker Compose (recommended)

```bash
docker compose up --build
```

Open `http://127.0.0.1:8080/` for Field Report. Compose publishes one loopback port. The health check is at `/health` and the catalog is at `/api/v1/catalog`.

For the reviewer replay, select the **Identity replay baseline**, **Primary Data Center Failure** (`SCN002`), **Identity Services** alone (`WL009`), and **Forecast**. Changing just the catalog to the integrity-failure replay adds 18 minutes of estimated data loss and leaves the nominal completion at 50 minutes 20 seconds. The [live demo instructions](artifacts/demo/DEMO.md) cover the host-space shortage, lower bandwidth, ransomware decision, and the approved file and SQLite exercises.

### 2. Run the Official Offline Submission Self-Check

```bash
bash .github/scripts/self-check.sh
```

This builds the Docker image from scratch, executes the full pytest suite inside `--network=none`, starts the container on port `8080`, verifies HTTP health, and validates submission checklist items.

### 3. Run Locally Without Docker

```bash
python3 -m pip install -r code/requirements.txt
PYTHONPATH=code/src python3 -m uvicorn recoverready.app:create_app --factory --host 127.0.0.1 --port 8080
```

On Windows, double-click [code/src/recoverready/static/Start Field Report.bat](code/src/recoverready/static/Start%20Field%20Report.bat) to start both FastAPI and Next.js automatically. See [code/src/recoverready/static/README.md](code/src/recoverready/static/README.md) for manual Node.js startup and Playwright integration tests.

### 4. Generate and Use Custom Synthetic Datasets and Payloads

```bash
# Generate and verify a 500-workload enterprise catalog with all 8 extension tables
PYTHONPATH=code/src python3 -m recoverready.datagen generate --seed 7 --profile enterprise --out /tmp/rr-enterprise
PYTHONPATH=code/src python3 -m recoverready.datagen verify --out /tmp/rr-enterprise

# Run the API against the generated catalog instead of the organizer archive
RR_DATASET=/tmp/rr-enterprise/dataset.zip PYTHONPATH=code/src python3 -m uvicorn recoverready.app:create_app --factory --host 127.0.0.1 --port 8080

# Export the two seed-10 Identity replay catalogs and SHA-256 manifests
docker compose exec recoverready python -m recoverready.cli catalog-fixtures --seed 10

# Generate, verify, and clean up a 5 GB on-disk synthetic payload (2 versions = 10 GB)
PYTHONPATH=code/src python3 -m recoverready.cli fixtures --preset small_5gb --seed 10
```

### 5. Cleanup

Generated `datagen` directories live exclusively under the caller-specified `--out` path (`rm -rf /tmp/rr-enterprise`). Fixture scratch trees are removed automatically at the end of every rehearsal (`cleanup_fixtures` removes sealed fixture trees cleanly from `RR_STATE_DIR`). Neither `docs/Data and FAQs/data.zip` nor any source file is ever modified at runtime.

---

## Testing, Benchmarks, and Verification

- **Offline automated test suite (`code/test/`):** **160 passed, 1 skipped** inside Docker with `--network=none` and `RR_REQUIRE_RESTIC=1` across 13 test modules (plus 13 opt-in Playwright full-stack browser tests in `test_full_stack.py` when `RR_RUN_FULL_STACK=1`):
  - `test_research.py` (64), `test_engine.py` (35), `test_datagen.py` (21), `test_api.py` (11), `test_hardening.py` (9, including 300 randomized schedule invariant fuzz plans across `exclusive_lane` and `fair_share`), `test_replay_catalogs.py` (4), `test_catalog.py` (3), `test_fixtures.py` (3), `test_protection.py` (3), `test_backup.py` (2), `test_exercises.py` (2), `test_schedule.py` (2), `test_reports.py` (1).
- **Measured 5 GB payload benchmark (`small_5gb`, 5,000,000,000 bytes x 2 versions = 10 GB on disk):** Parallel 4-thread build and independent SHA-256 rehash completed in `27.68 s`; parallel 5 GB seal verification completed in `2.84 s` (~1.76 GB/s); $O(1)$-RAM streaming Shannon entropy screen completed in `4.62 ms`; scratch cleanup verified.
- **Measured 500-workload enterprise catalog benchmark (`datagen` `enterprise` profile, 3,604 recovery points):** Dataset generation and ZIP write in `0.09 s`; catalog load and extension validation in `0.07 s`; scoped scenario plan in `4.7 ms` (full 500-affected stress plan `~440 ms`); parallel 19-simulation comparison in `10.9 ms`.

---

## Tech Stack and Dependencies

- **Backend:** Python 3.12, FastAPI, Uvicorn, Pydantic v2 (`code/requirements.txt`, pinned via `code/constraints.txt`).
- **Frontend:** Next.js 16.5 App Router, React 19.3 (`code/src/recoverready/static/package.json`) and the Field Report design system.
- **Persistence and Backup:** SQLite 3 (WAL mode, 6 indexes, append-only SHA-256 audit chain) and Debian-packaged `restic`.
- **Configuration:** All runtime and simulation constants are documented in [.env.example](.env.example).

---

## Security and Safe-Simulation Boundaries

- Synthetic data only; zero production credentials, endpoints, or destructive actions.
- `restic` invocations are strictly allowlisted (`init`, `backup`, `snapshots`, `check --read-data`) with an app-owned random password file; no restore subcommand is exposed.
- Non-root container user (`10001:10001`), symlink/reparse-point path rejection, explicit rehearsal approval flag, single-active-exercise DB uniqueness constraint, strict HTTP CSP/origin/JSON/size guards, and HTML-escaped report rendering.
- Known boundaries (documented openly): loopback-only application with no user authentication; modeled isolation/immutability attributes on enterprise catalog workloads; tamper-evident (not admin-proof) local audit chain.

---

## Documentation Index

- [artifacts/arch/architecture.md](artifacts/arch/architecture.md) — Complete system architecture, module inventory, topology, and scaling design.
- [artifacts/arch/EVALUATION-GUIDE.md](artifacts/arch/EVALUATION-GUIDE.md) — Rubric-by-rubric evaluation guide mapping Outcomes 1–7, Core Requirements 8–15, and all 6 scoring weights to code, tests, and evidence.
- [artifacts/arch/RESEARCH_COVERAGE.md](artifacts/arch/RESEARCH_COVERAGE.md) — Research traceability matrix, standards references, and explicit exclusions.
- [artifacts/arch/postgres_schema.sql](artifacts/arch/postgres_schema.sql) — Enterprise multi-replica PostgreSQL 16+ parity DDL (design reference).
- [docs/TECHNICAL-NOTE.md](docs/TECHNICAL-NOTE.md) — RPO/RTO calculation formulas, uncertainty/risk models, rehearsal layers, guardrails, and integration path.
- [docs/BUSINESS-VALUE.md](docs/BUSINESS-VALUE.md) — One-page business value summary, target users, KPIs, and adoption roadmap.
- [code/src/recoverready/static/INTEGRATION.md](code/src/recoverready/static/INTEGRATION.md) — Complete `/api/v1` endpoint contract.
- [code/src/recoverready/datagen/README.md](code/src/recoverready/datagen/README.md) — Synthetic catalog generator usage and verification.
- [artifacts/demo/DEMO.md](artifacts/demo/DEMO.md) and [artifacts/evidence/](artifacts/evidence/) — Demo script, sample HTML report, and retained evidence artifacts.

---

## Team

Team T10, UC02 RecoverReady. See [submission.yaml](submission.yaml) for the official team roster and [USE_CASE.md](USE_CASE.md) for the use-case overview.
