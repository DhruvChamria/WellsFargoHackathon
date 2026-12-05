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
- **Simulated, and labelled as such:** there is no backup product integration and no actual
  restore into any environment (the problem statement explicitly forbids touching production or
  performing a real restore). The two controlled-recovery rehearsals validate data rebuilt from a
  sealed synthetic fixture, not bytes read back from the restic snapshot. Every run's `warnings`
  list states the modelling assumptions in force (chain_assumption mode, security-first ordering,
  single-lane transfer, RTO sensitivity) so nothing is a hidden constant.

## Key design decisions

- **`chain_assumption` toggle** (`assumed_complete` default / `strict`): the organiser archive has
  no full-backup lineage evidence for any point, so a hard-coded chain check would block every
  recovery on every scenario. Default mode treats archive points as self-contained and flags the
  assumption (`chain_assumed`); `strict` mode reproduces the fully-blocked result, proving the
  toggle — not a hidden constant — controls the outcome.
- **Security-first selection**: among points that pass every mandatory check, a verified/clean
  point is always preferred over a newer one kept only because unknown evidence was not mandatory
  here (`evidence_conditional`). Trust is never traded away for a smaller RPO.
- **Host capacity is modelled separately from repository capacity** (`host_available_gb`), because
  the organiser's `recovery_targets.csv` only ever models repository free space.
