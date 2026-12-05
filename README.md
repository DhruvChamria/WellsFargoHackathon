# RecoverReady — Data Protection and Recovery Simulator

## Table of Contents
- [Problem](#problem)
- [Solution](#solution)
- [Architecture](#architecture)
- [How to run](#how-to-run)
- [Tech stack](#tech-stack)
- [Security](#security)
- [Team](#team)

## Problem
Assigned use case: UC02 RecoverReady ([`USE_CASE.md`](USE_CASE.md), problem statement and synthetic archive in [`docs/`](docs/)).

A successful backup job confirms only that a copy was created; it does not prove that a workload can be recovered safely, in dependency order, to a viable target, and validated within Recovery Point Objective (RPO) and Recovery Time Objective (RTO) limits. Live disaster-recovery drills are expensive and difficult to execute frequently across heterogeneous enterprise platforms (Linux/Windows servers, databases, VMs, and Kubernetes/OpenShift workloads).

RecoverReady closes the gap between backup-job compliance and evidence-backed recovery readiness for backup engineers, site reliability engineers, application owners, and resilience leads. Using strictly synthetic inventory, policy, job-history, recovery-point, dependency, and target-capacity data (from [`docs/Data and FAQs/data.zip`](docs/Data%20and%20FAQs/data.zip) or any schema-compatible `RR_DATASET` archive), the simulator answers:

> *If our critical system fails today, can we recover it safely, from where, in what order, how quickly, and what must change first?*

## Solution
RecoverReady separates recovery confidence into three explicit, non-conflated layers so that a modeled forecast is never mistaken for verified runtime recovery:

1. **Recovery-Point Trust Evaluation (`engine.py`):** Evaluates every candidate recovery point independently across job outcome, policy enablement, incident/compromise/corruption/deletion cutoffs, retention boundaries, integrity checks, malware scan status, backup-chain ancestry (`strict` vs `assumed_complete`), cyber immutability and isolation, key-service health, and source repository accessibility. Classifies every point (`TRUSTED`, `UNTRUSTED`, `EXPIRED`, `FAILED`, `CORRUPTED`, `UNVERIFIED`, `UNREACHABLE`) and quantifies the exact `extra_rpo_cost_s` incurred when skipping an unsafe newer point.
2. **Dependency-Aware, Contention-Aware Scheduling and Explainability (`schedule.py`, `insights.py`, `comparison.py`):** Builds the transitive dependency DAG, detects cycles via iterative Tarjan SCC without silently dropping edges, enforces cumulative repository and host free space (with configurable `staging_overhead`), and models 6-phase recovery durations (`dependency_wait`, `queue`, `retrieval`, `transfer`, `processing`, `validation`) under either `exclusive_lane` or slot-aware event-driven `fair_share` bandwidth sharing with Lillibridge deduplication fragmentation locality (`restore_locality_factor`). Outputs `READY`, `AT_RISK`, or `BLOCKED` verdicts with plain-language explanations, Bruneau cumulative resilience loss ($R_{\text{loss}}$), PERT 3-point RTO breach probability, dependency-graph CPM float, closed-form minimal counterfactual recourse (`min_bandwidth_mbps_for_rto`), `queued_behind` blame tracing, NIST SP 800-160 Vol. 2 counterfactual bottleneck attribution, and minimum viable recovery missions.
3. **Isolated Controlled Rehearsal Proof (`fixtures.py`, `backup.py`, `exercises.py`):** On three sealed synthetic workload categories (`FX-LINUX`, `FX-DB`, `FX-KUBE`), executes local `restic` snapshot and `check --read-data` verification, injects a synthetic fault into a disposable copy, materializes the sealed fixture in an isolated scratch directory (`FX-VAULT`), runs three independent validation layers (per-file SHA-256 + tree Merkle root, $O(1)$-RAM streaming Shannon entropy ransomware screen, and format-aware SQLite PRAGMA/foreign-key/canary checks), retains evidence in a tamper-evident WAL SQLite audit chain, and cleans up scratch state automatically.

**Core user flow:** Open Field Report (`http://127.0.0.1:8080/`), pick the catalog and failure scenario, adjust optional recovery assumptions (chain mode, host/repository capacity, bandwidth, fair-share vs exclusive lane), review the per-workload `READY` / `AT_RISK` / `BLOCKED` verdict and rejected recovery points, run strategy comparisons, fault drills, or portfolio readiness under **Readiness tools**, and approve a controlled isolated rehearsal to inspect and download retained validation evidence and HTML reports.

### Capabilities and Evaluation Mapping
| Capability | Where to Inspect or Run |
|---|---|
| 15 recovery scenarios (5 organizer `SCN001`–`SCN005`, 6 fixture `FX-*`, 4 overlay `RR-*`) | Field Report scenario selector or `POST /api/v1/runs` |
| 13 seeded in-memory failure drills (`pod-loss`, `vm-loss`, `log-chain`, `payment-replay`, `settlement-deadline`, etc.) | Field Report -> Readiness tools -> Fault drill or `GET /api/v1/drills`, `POST /api/v1/drills/{name}` |
| Strategy comparison (5 baselines), 6 what-would-help reruns, counterfactual bottleneck attribution, 4 minimum viable missions | Field Report -> Readiness tools -> Compare strategies or `POST /api/v1/compare` |
| Portfolio readiness with `by_tier` (`tier_1`/`tier_2`/`tier_3`) readiness percentage and 30-day rehearsal staleness | Field Report -> Readiness tools -> Portfolio readiness or `GET /api/v1/readiness` |
| Controlled rehearsals with 3-layer proof (30 Linux checks, 12 SQLite checks, 12 Kubernetes checks) | Approve and run on `FX-LINUX`, `FX-DB`, or `FX-KUBE`, or `POST /api/v1/exercises` |
| Management summary + engineering HTML report and ordered recovery runbook | `GET /api/v1/runs/{id}/report` and `GET /api/v1/runs/{id}/runbook` |
| Tamper-evident append-only SHA-256 audit chain (`result_json` + `decisions_json`) | Field Report -> Readiness tools -> Verify evidence chain or `GET /api/v1/audit/verify` |
| Mock enterprise integration endpoints (CMDB, backup platform, monitoring, tickets) | `GET /api/v1/mock/{cmdb,backup-platform,monitoring,tickets/{run_id}}` |
| Seeded synthetic payload generator (`tiny` 4 MiB, `small` 1 GB, `small_5gb` 5 GB, `medium` 20 GB, `large_50gb` 50 GB) | `python -m recoverready.cli fixtures --preset small_5gb --seed 10` |
| Seeded enterprise catalog generator (`demo` 6 .. `enterprise` 500 workloads + 8 `data/extensions/*.csv`) | `python -m recoverready.datagen generate --seed 7 --profile enterprise --out /tmp/rr-ds` |

For a complete rubric-by-rubric walkthrough (Outcomes 1–7, Core Requirements 8–15, and all 6 scoring weights), see [`artifacts/arch/EVALUATION-GUIDE.md`](artifacts/arch/EVALUATION-GUIDE.md).

## Architecture
See [`artifacts/arch/`](artifacts/arch/) for the system architecture diagram ([`architecture.svg`](artifacts/arch/architecture.svg)), topology diagram ([`topology.svg`](artifacts/arch/topology.svg)), and full specification ([`architecture.md`](artifacts/arch/architecture.md)).

![RecoverReady system architecture](artifacts/arch/architecture.svg)

A single multi-stage non-root Docker container (`Dockerfile`, UID `10001:10001`) runs `recoverready.serve`, publishing the consolidated Next.js 16.5 / React 19.3 **Field Report** web application on port `8080` (with `/console?run=<id>` redirecting cleanly to `/?run=<id>`). All same-origin `/api/v1/*` requests proxy over loopback (`127.0.0.1:8081`) to a deterministic 29-module Python FastAPI backend featuring a content-addressed single-flight `LRUCache` (`cache.py`), dependency- and contention-aware recovery planner/scheduler, WAL-mode pooled SQLite store (`store.py`, schema v3, 6 indexes, `json_valid` write triggers, append-only `result + decisions` SHA-256 audit chain), and allowlisted Debian-packaged `restic` for isolated synthetic rehearsal verification.

### Documentation Index
- [`artifacts/arch/architecture.md`](artifacts/arch/architecture.md) — Complete system architecture, module inventory, topology, and scaling design.
- [`artifacts/arch/EVALUATION-GUIDE.md`](artifacts/arch/EVALUATION-GUIDE.md) — Rubric-by-rubric evaluation guide mapping Outcomes 1–7, Core Requirements 8–15, and all 6 scoring weights to code, tests, and evidence.
- [`artifacts/arch/RESEARCH_COVERAGE.md`](artifacts/arch/RESEARCH_COVERAGE.md) — Research traceability matrix, standards references, and explicit exclusions.
- [`artifacts/arch/postgres_schema.sql`](artifacts/arch/postgres_schema.sql) — Enterprise multi-replica PostgreSQL 16+ parity DDL (design reference).
- [`docs/TECHNICAL-NOTE.md`](docs/TECHNICAL-NOTE.md) — RPO/RTO calculation formulas, uncertainty/risk models, rehearsal layers, guardrails, and integration path.
- [`docs/BUSINESS-VALUE.md`](docs/BUSINESS-VALUE.md) — One-page business value summary, target users, KPIs, and adoption roadmap.
- [`code/src/recoverready/static/INTEGRATION.md`](code/src/recoverready/static/INTEGRATION.md) — Complete `/api/v1` endpoint contract.
- [`code/src/recoverready/datagen/README.md`](code/src/recoverready/datagen/README.md) — Synthetic catalog generator usage and verification.
- [`artifacts/demo/DEMO.md`](artifacts/demo/DEMO.md) and [`artifacts/evidence/`](artifacts/evidence/) — Demo walkthrough, sample HTML report, and retained evidence artifacts.
- [`agent_log.md`](agent_log.md) — Chronological AI agent activity log supporting Slide 7 of the presentation deck.

## How to run
```bash
# Clone
git clone https://github.com/ewfx/codeiton26-uc02-t10.git
cd codeiton26-uc02-t10

# Build & run with Docker (recommended)
docker build -t recoverready-uc02-t10 .
docker run --env-file .env.example -p 127.0.0.1:8080:8080 recoverready-uc02-t10

# Or run with Docker Compose (persists SQLite state volume)
docker compose up --build

# Or run tests locally
cd code
pip install -r requirements.txt
PYTHONPATH=src python -m pytest -q
```

Open `http://127.0.0.1:8080/` for Field Report, `http://127.0.0.1:8080/health` for health/DB/cache diagnostics, and `http://127.0.0.1:8080/api/v1/catalog` for the catalog API.

### Reviewer Replay and Official Self-Check
- **Official offline self-check:** `bash .github/scripts/self-check.sh` builds the Docker image from scratch, executes the full `pytest` suite inside `--network=none`, starts the container on port `8080`, verifies HTTP health, and checks submission artifacts.
- **Reviewer replay flow:** Select **Identity replay baseline**, **Primary Data Center Failure** (`SCN002`), **Identity Services** alone (`WL009`), and **Forecast**. Switching only the catalog to the integrity-failure variant adds 18 minutes of estimated data loss (7 min -> 25 min) while leaving nominal completion at 50 minutes 20 seconds (`3,020 s`). See [`artifacts/demo/DEMO.md`](artifacts/demo/DEMO.md) for the host-space shortage, bandwidth, ransomware, and approved file/SQLite rehearsal walkthrough.
- **Local without Docker:** Run `PYTHONPATH=code/src python3 -m uvicorn recoverready.app:create_app --factory --host 127.0.0.1 --port 8080`. On Windows, double-click [`code/src/recoverready/static/Start Field Report.bat`](code/src/recoverready/static/Start%20Field%20Report.bat) to start both FastAPI and Next.js automatically; see [`code/src/recoverready/static/README.md`](code/src/recoverready/static/README.md) for manual Node.js startup and Playwright integration tests.

### Synthetic Dataset and Payload Generation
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

### Cleanup
- Remove generated `datagen` output directories (`rm -rf /tmp/rr-enterprise`).
- Controlled rehearsal scratch trees are deleted automatically after every exercise (`cleanup_fixtures` removes sealed fixture trees cleanly from `RR_STATE_DIR`).
- Remove Docker containers and persisted SQLite state volume with `docker compose down -v`.
- Neither `docs/Data and FAQs/data.zip` nor any repository source file is modified at runtime.

### Testing and Benchmarks
- **Offline automated test suite (`code/test/`):** **160 passed, 1 skipped** in `~20 s` inside Docker with `--network=none` and `RR_REQUIRE_RESTIC=1` across 13 test modules (plus 13 opt-in Playwright full-stack browser tests in `test_full_stack.py` when `RR_RUN_FULL_STACK=1`): `test_research.py` (64), `test_engine.py` (35), `test_datagen.py` (21), `test_api.py` (11), `test_hardening.py` (9, including 300 randomized schedule invariant fuzz plans across `exclusive_lane` and `fair_share`), `test_replay_catalogs.py` (4), `test_catalog.py` (3), `test_fixtures.py` (3), `test_protection.py` (3), `test_backup.py` (2), `test_exercises.py` (2), `test_schedule.py` (2), `test_reports.py` (1).
- **Measured 5 GB payload benchmark (`small_5gb`, 5,000,000,000 bytes x 2 versions = 10 GB):** Parallel 4-thread build and independent SHA-256 rehash in `27.68 s`; parallel 5 GB seal verification in `2.84 s` (~1.76 GB/s); $O(1)$-RAM streaming Shannon entropy screen in `4.62 ms`; automatic scratch cleanup verified.
- **Measured 500-workload enterprise catalog benchmark (`datagen` `enterprise`, 3,604 recovery points):** Generation and ZIP write in `0.09 s`; catalog load and extension validation in `0.07 s`; scoped scenario plan in `4.7 ms` (full 500-affected stress plan `~440 ms`); parallel 19-simulation comparison in `10.9 ms`.

## Tech stack
All dependencies are open-source and pinned in [`code/requirements.txt`](code/requirements.txt), [`code/constraints.txt`](code/constraints.txt), and [`code/src/recoverready/static/package.json`](code/src/recoverready/static/package.json). The solution runs completely offline with zero paid services or commercial licenses.

- **Frontend:** Next.js `16.5.0` (MIT), React `19.3.1` (MIT), React DOM `19.3.1` (MIT), Motion `15.0.1` (MIT) in `code/src/recoverready/static/` (consolidated Field Report UI and design system).
- **Backend:** Python `3.12` (PSF), FastAPI `0.165.1` (MIT), Starlette `1.10.0` (BSD-3-Clause), Pydantic `2.11.5` (MIT), Uvicorn `0.55.0` (BSD-3-Clause), Pytest `9.2.0` (MIT), `httpx2` `2.17.1` (BSD-3-Clause); transitive dependencies pinned in `code/constraints.txt` (`annotated-doc`, `annotated-types`, `anyio`, `click`, `colorama`, `h11`, `httpcore2`, `idna`, `iniconfig`, `opentelemetry-api`, `packaging`, `pluggy`, `pygments`, `pydantic-core`, `truststore`, `typing-extensions`, `typing-inspection`).
- **Database:** SQLite 3 (Public Domain, built into Python `sqlite3`, WAL mode, 6 indexes, `json_valid` write triggers, append-only SHA-256 audit chain) with enterprise PostgreSQL 16+ parity DDL in [`artifacts/arch/postgres_schema.sql`](artifacts/arch/postgres_schema.sql).
- **Other (LLM/GenAI APIs, infra, etc.):** Debian-packaged `restic` (BSD-2-Clause), Docker multi-stage build (`node:24-bookworm-slim` + `python:3.12-slim-bookworm`), Docker Compose, GitHub Actions submission self-check. No external LLM or paid API calls are made at runtime; all planning, risk scoring, counterfactual explanations, and rehearsals execute deterministically offline.

## Security
- **Secrets and configuration:** All supported environment variable names are documented in [`.env.example`](.env.example) with no real credentials. Local overrides belong in an untracked `.env` file (excluded by `.gitignore`) and are never committed. Zero secrets, API keys, tokens, or passwords exist anywhere in the repository.
- **PII and synthetic data:** RecoverReady operates strictly on synthetic data (`docs/Data and FAQs/data.zip`, generated `datagen` catalogs, and sealed synthetic fixtures). Zero real Wells Fargo systems, production credentials, customer data, employee data, or confidential information are stored, processed, or touched.
- **Safe-simulation boundaries:** `restic` invocations are strictly allowlisted (`init`, `backup`, `snapshots`, `check --read-data`) with an app-owned random password file (`0600`) and no restore subcommand exposed. The container runs as non-root UID `10001:10001`, rejects symlinks and reparse points, requires explicit per-exercise approval, enforces a single-active-exercise database uniqueness constraint, applies strict HTTP CSP/Origin/JSON/body-size guards, and HTML-escapes all report output.
- **Documented boundaries:** Loopback-only single-tenant application with no user authentication; enterprise catalog isolation/immutability attributes are modeled from catalog metadata rather than wired to live production control planes; the local SQLite audit chain is tamper-evident (not admin-proof) against a host administrator with direct filesystem access.

## Team
Team **T10** (UC02 RecoverReady). Team name and members are in [`submission.yaml`](submission.yaml):
- [ParidhiMis](https://github.com/ParidhiMis): System design, evaluation rubric alignment, and documentation
- [shreyaschhabra](https://github.com/shreyaschhabra): Simulator engine, research analytics, scaling/DBMS, and verification
- [DhruvChamria](https://github.com/DhruvChamria): Backend architecture, controlled rehearsals, Docker packaging, and integration
- [udayrajpatil-stack](https://github.com/udayrajpatil-stack): Consolidated Field Report UI, API proxy, and browser verification
- [ujwal2311](https://github.com/ujwal2311): Synthetic data scenarios, testing, and presentation delivery
