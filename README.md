# RecoverReady · UC02 · Team T10

## Table of contents

- [Problem](#problem)
- [Solution](#solution)
- [Architecture](#architecture)
- [How to run](#how-to-run)
- [Tech stack](#tech-stack)
- [Security](#security)
- [Team](#team)

## Problem

A completed backup leaves four questions open. Which recovery point can we trust, where can we recover it, when could service be validated, and what would stop us? For a bank, promoting a suspect copy could carry more risk than missing a target. The [use case](USE_CASE.md) and [organizer materials](docs/) supply synthetic workload, incident and backup data for these decisions.

## Solution

RecoverReady checks copy trust and target feasibility before allocating bandwidth, destination slots and capacity. It schedules dependencies before consumers and retains the reason for each rejected point or destination. Results show modeled RPO loss and RTO, scheduled coverage, operating actions and downstream impacts. Business labels and owner roles are synthetic.

The Field Report opens with the accidental file deletion scenario. The archive supplies 1,499 incremental points without verified full ancestry. Field Report defaults to **Strict**, which requires a proven chain. Select **Forecast** in **Change recovery assumptions** to explore a conditional plan. The report displays modeled results separately from measured rehearsal evidence.

### One-field recovery replay

1. Select **Accidental file deletion** and plan recovery for **Document server**. The planner selects `FX-LINUX-P1`.
2. Under **Change recovery assumptions**, withdraw `FX-LINUX-P1` and plan again. The new run shows **Blocked** and explains why recovery cannot proceed.
3. Select **Keep all candidate points**, set the vault bandwidth to `1` Mbps and plan again. The comparison shows the impact on the recovery estimate.

The other paths cover ransomware, accidental deletion, database corruption, Kubernetes workload loss and an unavailable component. The approved file and SQLite exercises record genuine local restic checks and verify materialized synthetic data independently. See the [technical note](docs/TECHNICAL-NOTE.md), [decision evidence](artifacts/evidence/) and [demo](artifacts/demo/DEMO.md).

## What you can try

| Question | Where |
|---|---|
| What does a different planner strategy change? | `POST /api/v1/compare` |
| Which component is blocking, and what if it returns? | Scenario "Recovery component unavailable" |
| What if the key service or identity is down? | The two outage scenarios |
| Where are the dependency traps? | Scenario "Circular dependency (injected edge)" |
| How ready is the whole estate today? | `GET /api/v1/readiness` |
| Do the recovery checks catch a bad result? | `GET /api/v1/drills` and `POST /api/v1/drills/{name}` |
| Has a stored result been altered? | `GET /api/v1/audit/verify` |

All of these are forecasts or seeded simulations. [Research coverage](artifacts/arch/RESEARCH_COVERAGE.md) lists what is built, simulated and left out.

## Architecture

![RecoverReady decision and rehearsal architecture](artifacts/arch/architecture.svg)

The submission container runs Next.js and FastAPI on one published port. Next.js serves Field Report, forwards API requests and exposes the full recovery console at `/console`. The catalog adapter validates the organizer archive and same-schema generated variants. The Python planner evaluates trust, target and capacity constraints, then orders the work on a shared resource calendar. SQLite preserves each run and its evidence. The rehearsal runs inside an app-owned local workspace. See the [API contract](code/src/recoverready/static/INTEGRATION.md) and [simulator architecture](artifacts/arch/simulator-architecture.md).

## How to run

On Windows, double-click [Start Field Report.bat](code/src/recoverready/static/Start%20Field%20Report.bat). The launcher starts FastAPI and Next.js, then opens Field Report in your browser. See the [frontend README](code/src/recoverready/static/README.md) for Python dependencies, manual startup, and integration tests.

To run the simulator API in Docker:

```sh
docker compose up --build
```

Open `http://127.0.0.1:8080` for Field Report or `/console` for the full recovery console. The API stays at `/api/v1` and readiness is at `/health`. Compose serves both views on one loopback port. To run the organizer's local build, offline tests and startup checks from the repository root:

```sh
bash .github/scripts/self-check.sh
```

Export both replay catalogs and member SHA-256 manifests into owned container state:

```sh
docker compose exec recoverready python -m recoverready.cli catalog-fixtures --seed 10
```

The image installs dependencies at build time. Planning, tests, reports and rehearsals run offline. `.env.example` documents the runtime configuration.

## Tech stack

- Python 3.12, FastAPI and Uvicorn for the decision service.
- Next.js 16.5 App Router, React 19.3, and the original Field Report CSS.
- SQLite for run history, idempotency and rehearsal evidence.
- Debian-packaged restic for snapshots and repository data checks on synthetic fixtures.

## Security

The planner uses verified evidence and modeled isolation requirements for cyber recovery. The local rehearsal path requires explicit operator approval and limits filesystem operations to app-owned synthetic state. The image runs as a non-root user, and the loopback console assumes a trusted local operator. Enterprise adoption calls for authenticated access, approved read-only data imports and security review. The project uses synthetic data only and has no production connection.

## Team

Team T10 · UC02. See [the organizer roster](submission.yaml).
