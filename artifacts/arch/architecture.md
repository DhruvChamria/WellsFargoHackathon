# RecoverReady (UC02) — architecture

## Diagram

See [`architecture.svg`](architecture.svg) (open directly, or view on GitHub) for the full
diagram: UI → API → decision engine (the check gates: recovery point trust, target feasibility,
dependency graph/cycles, repository + host capacity, schedule, RPO/RTO verdict, validation) → data
adapter (organiser CSVs + our synthetic overlay) → SQLite + audit log and the restic proof layer —
all inside one Docker container. File-for-file, the boxes map to: `app.py` (UI+API),
`engine.py`/`schedule.py` (decision engine and its gates), `catalog.py` (data adapter),
`store.py` (SQLite/audit log), `backup.py`/`exercises.py` (proof layer).

## What is real vs. simulated

- **Real:** the organiser's CSV/JSON data is parsed and validated as-is (never edited); the
  dependency-wave scheduler and shared bandwidth/slot calendar run real computation over it;
  restic really creates a snapshot and runs `check --read-data` against a local repository inside
  the Docker image, fully offline.
- **Simulated:** workloads, target capability and recovery times are modeled. The two controlled
  rehearsals materialize files from a sealed synthetic fixture. The local restic repository supplies
  separate snapshot and repository-check evidence. Every run's `warnings`
  list states the modelling assumptions in force (chain_assumption mode, security-first ordering,
  single-lane transfer, RTO sensitivity) so nothing is a hidden constant.

## Key design decisions

- **Chain evidence.** The console opens in Strict mode. The explicit Forecast setting treats archive
  points as self-contained and displays the assumption. Existing API clients retain the prior default.
- **Security-first selection**: among points that pass every mandatory check, a verified/clean
  point is always preferred over a newer one kept only because unknown evidence was not mandatory
  here (`evidence_conditional`). Trust is never traded away for a smaller RPO.
- **Host capacity is modelled separately from repository capacity** (`host_available_gb`), because
  the organiser's `recovery_targets.csv` only ever models repository free space.
- **Repeatable catalog pair.** The allowlisted seed-10 catalogs share the organizer schema. Changing
  one point's integrity flag demonstrates the deterministic fallback and its change in data loss.
