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

The console opens in **Strict** mode. The archive supplies 1,499 incremental points without verified full ancestry. **Forecast** mode lets an engineer explore a conditional plan under an explicit chain assumption. A modeled verdict, a local restic snapshot and a synthetic rehearsal validator are shown as separate evidence.

### One-field recovery replay

1. Select **Identity replay · baseline**, scenario `SCN002`, and workload `WL009` only. Enable **Forecast** under Change recovery assumptions. The baseline picks `RP00733`, 7 minutes before the incident.
2. Change the dataset to **Identity replay · latest point failed integrity** and plan again. Exactly one input field has changed. The planner rejects `RP00733` and moves to `RP00735`, 25 minutes before the incident. The estimated validation time remains 3,020 seconds. The run and report retain the archive SHA-256.
3. On the same run scope, set `TGT003` host free space to 100 GB to see the 50 GB shortfall and potential Mobile Banking impact. At 150 GB, reduce bandwidth from 800 to 100 Mbps to see the completion estimate move from 3,020 to 13,520 seconds.

The other paths cover ransomware, accidental deletion, database corruption, Kubernetes workload loss and an unavailable component. The approved file and SQLite exercises record genuine local restic checks and verify materialized synthetic data independently. See the [technical note](docs/TECHNICAL-NOTE.md), [decision evidence](artifacts/evidence/) and [demo](artifacts/demo/DEMO.md).

## What you can try

| Question | Where |
|---|---|
| What does a careless planner get wrong? | Readiness tools, Compare strategies |
| Which component is blocking, and what if it returns? | Scenario "Recovery component unavailable" |
| What if the key service or identity is down? | The two outage scenarios |
| Where are the dependency traps? | Scenario "Circular dependency (injected edge)" |
| How ready is the whole estate today? | Readiness tools, Portfolio readiness |
| Do the recovery checks catch a bad result? | Readiness tools, Failure exercise |
| Has a stored result been altered? | Readiness tools, Verify evidence chain |

All of these are forecasts or seeded simulations. [Research coverage](artifacts/arch/RESEARCH_COVERAGE.md) lists what is built, simulated and left out.

## Architecture

![RecoverReady decision and rehearsal architecture](artifacts/arch/architecture.svg)

One container serves the console and API. The catalog adapter validates the organizer archive and same-schema generated variants. The Python planner evaluates trust, target and capacity constraints, then orders the work on a shared resource calendar. SQLite preserves each run and its evidence. The rehearsal runs inside an app-owned local workspace. See [architecture and topology](ARCHITECTURE.md).

## How to run

```sh
docker compose up --build
```

Open `http://127.0.0.1:8080`. Readiness is at `http://127.0.0.1:8080/health`. Compose publishes on loopback. To run the organizer's local build, offline tests and startup checks from the repository root:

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
- HTML, CSS and JavaScript served locally with no frontend build step.
- SQLite for run history, idempotency and rehearsal evidence.
- Debian-packaged restic for snapshots and repository data checks on synthetic fixtures.

## Security

The planner uses verified evidence and modeled isolation requirements for cyber recovery. The local rehearsal path requires explicit operator approval and limits filesystem operations to app-owned synthetic state. The image runs as a non-root user, and the loopback console assumes a trusted local operator. Enterprise adoption calls for authenticated access, approved read-only data imports and security review. The project uses synthetic data only and has no production connection.

## Team

Team T10 · UC02. See [the organizer roster](submission.yaml).
