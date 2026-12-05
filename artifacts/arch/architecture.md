# RecoverReady (UC02) — architecture

## Pipeline

```
 Organiser archive (data.zip, read-only)         Our synthetic overlay (overlay-v1.json)
 workloads / policies / jobs / recovery points /  FX-* rehearsal fixtures, dependencies,
 recovery targets / dependencies / scenarios      platform matrix, scenario constraints
                 \                                        /
                  \                                      /
                   v                                    v
                 +------------------------------------------+
                 |      catalog.py  (normalised, typed)      |
                 +------------------------------------------+
                                   |
                                   v
                 +------------------------------------------+
                 |   engine.py — pure-Python decision model  |
                 |  - assess_point:  trust gate (integrity,  |
                 |    scan, retention, compromise/corruption |
                 |    cutoff, immutability, isolation,       |
                 |    chain_assumption toggle)                |
                 |  - assess_target: route feasibility        |
                 |    (region, platform, network, creds,      |
                 |    repository + host capacity)             |
                 |  - schedule.py:  shared bandwidth/slot      |
                 |    calendar, dependency-wave scheduler,     |
                 |    cycle detection                          |
                 |  - security-first point selection: trust    |
                 |    before recency                           |
                 +------------------------------------------+
                                   |
                                   v
                 +------------------------------------------+
                 |  store.py — SQLite: runs, decisions,       |
                 |  exercises, idempotency keys, scheduled     |
                 |  fixture backups                            |
                 +------------------------------------------+
                                   |
                                   v
                 +------------------------------------------+
                 |  backup.py / exercises.py — proof layer    |
                 |  real restic snapshot + repository check    |
                 |  (no restore); rehearsal materialises and    |
                 |  validates from the sealed synthetic fixture |
                 |  (hash, row count, FK, canary query)          |
                 +------------------------------------------+
                                   |
                                   v
                 +------------------------------------------+
                 |  app.py — FastAPI, versioned JSON API      |
                 |  (/api/v1/runs, /decisions, /report,        |
                 |  /exercises) + static HTML/JS dashboard     |
                 +------------------------------------------+
```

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
