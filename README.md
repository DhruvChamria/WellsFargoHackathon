# RecoverReady — Backup & Recovery Simulator (UC02, Team T10)

## Table of Contents
- [Problem](#problem)
- [Solution](#solution)
- [Architecture](#architecture)
- [How to run](#how-to-run)
- [Tech stack](#tech-stack)
- [Security](#security)
- [Team](#team)

## Problem
Our use case is in [`USE_CASE.md`](USE_CASE.md); the full problem statement and synthetic data are
in [`docs/`](docs/). The question we answer: **"If a critical system fails today, can we recover
it safely, from where, and how quickly?"** A backup that merely "completed" proves nothing — the
gap we close is turning an organiser's raw backup inventory (20 workloads, 12 platforms, 1,499
recovery points, 4 recovery sites) into an explainable, non-hard-coded verdict: which point is
actually trustworthy, where it can land, how long that will really take under shared capacity, and
— for a bank — what it costs to choose security over speed.

## Solution
A pure-Python decision engine evaluates every candidate recovery point against trust rules
(integrity, malware scan, retention, ransomware/corruption cutoff, immutability, isolation), then
every candidate destination against feasibility rules (region, platform, network, credentials,
repository capacity, **host-side** capacity), then schedules the recovery through a shared
bandwidth/slot calendar that is dependency-aware and detects cycles. The result for every
workload is **MET / AT_RISK / FAILED / BLOCKED**, with a named reason, a remedy, and — for
blocked or missed targets — the business impact on dependent workloads. Two controlled recovery
rehearsals (one file workload, one database) produce real validation evidence (hashes, row
counts, foreign-key checks, a canary query) against a sealed synthetic fixture; a real `restic`
snapshot and repository integrity check run alongside them, fully offline, with no actual restore
and no connection to production. A thin HTML/JS dashboard and a FastAPI JSON API expose the same
decisions, so every number on screen traces back to a reason code and an evidence record, not a
magic constant.

## Architecture
![Architecture: UI -> API -> decision engine -> data adapter -> SQLite/audit log, in one Docker container](artifacts/arch/architecture.svg)

One Docker container serves the static HTML/JS dashboard and a FastAPI JSON API over it; every
request the API accepts goes straight into a pure-Python decision engine, never a database query
pretending to be a decision. The engine runs each candidate recovery point and destination through
seven named gates — recovery-point trust, target feasibility, the dependency graph (cycle
detection), repository *and* host-side capacity, the bandwidth/slot schedule, the resulting RPO/RTO
verdict, and validation — before anything is persisted. The organiser's read-only CSV/JSON archive
and our synthetic overlay are loaded through a single typed data adapter (`catalog.py`), so the
engine never sees a raw file. Every run, plus its decisions, exercises and the restic proof layer's
evidence, is written to SQLite as an append-only audit trail that the API reads back for `/report`
and `/decisions`. Nothing is hard-coded: a `chain_assumption` toggle (`assumed_complete` default /
`strict`, switchable from the dashboard) demonstrably changes every organiser scenario's result,
and every modelling assumption in force is listed in the run's `warnings` (shown in both the
dashboard and the HTML report under "Assumptions"/"Technical appendix") — including the time-model
constants that drive every timing estimate: 10 s retrieval, 10 s validation, 100 MB/s processing
(`schedule.py`), none of which are derived from the organiser data or any paper. See
[`artifacts/arch/architecture.md`](artifacts/arch/architecture.md) for the file-to-box mapping.

## How to run
```bash
# Clone
git clone <this-repo-url>
cd <this-repo>

# Build & run with Docker (also builds a bundled offline restic binary)
docker build -t recoverready .
docker run --env-file .env.example -p 8080:8080 recoverready
# or:
docker compose up --build

# Then open http://localhost:8080 , or curl http://localhost:8080/health

# Run tests locally (no Docker)
cd code
pip install -r requirements.txt -c constraints.txt
PYTHONPATH=src python -m pytest -q
```
The organiser's own `.github/scripts/self-check.sh` runs the same build/test/start sequence from a
fresh clone with no internet access.

## Tech stack
- **Frontend:** Static HTML/JS/CSS served by FastAPI (`code/src/recoverready/static/`) — no build
  step, no framework, works offline.
- **Backend:** Python 3.12, FastAPI + Uvicorn, a dependency-free deterministic decision engine
  (`engine.py`, `schedule.py`).
- **Database:** SQLite (`store.py`) for run history, decisions, exercises and idempotency keys.
- **Other:** `restic` 0.17.3 (bundled in the Docker image) for real snapshot + repository-check
  evidence; no LLM/GenAI calls in the decision path — AI, if used at all, is confined to
  explaining an already-computed, deterministic result, never to producing it.

## Security
Secrets/config come from environment variables only (see `.env.example`); no secrets are
committed, and `.env` is git-ignored. The organiser's synthetic data contains no real customer,
employee or production data, and nothing in this prototype connects to production or performs an
actual restore. Guardrails enforced in code, not just displayed: ransomware scenarios hard-reject
any point that isn't immutable, isolated and taken before the compromise window; a corruption
cutoff rejects any point created after it; security-first point selection always prefers verified,
clean evidence over a fresher but less-trustworthy copy. The app runs as a non-root user in
Docker, ships a `HEALTHCHECK`, and sets standard hardening response headers.

## Team
Team T10 — members are in [`submission.yaml`](submission.yaml).
