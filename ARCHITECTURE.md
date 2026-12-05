# RecoverReady (UC02, Team T10) — architecture

Grounded in the pinned implementation at `build/recoverready-uc02` commit
[`0466d2c`](https://github.com/DhruvChamria/recoverready-uc02-t10/commit/0466d2c99f42e6cc762b4f569e97d20a382fcf66)
(same tree merged into `final/recoverready` at
[`256267f`](https://github.com/ewfx/codeiton26-uc02-t10/pull/1)). Every claim below is
**VERIFIED** against that commit unless marked otherwise; see
[`artifacts/arch/architecture.svg`](artifacts/arch/architecture.svg) for the diagram this
document describes.

## 1. What is actually implemented

One Docker container runs a FastAPI app (`app.py`) that serves both the static HTML/JS
dashboard and a versioned JSON API (`/api/v1/*`). Every request goes into a pure-Python,
deterministic decision engine (`engine.py`, `schedule.py`) — never a database query standing in
for a decision. The engine evaluates each candidate (recovery point, destination) pair through
seven named gates, each producing a reason code and a remedy:

1. **Recovery-point trust** (`assess_point`): policy/job status, retention, a compromise/
   corruption cutoff (`AFTER_COMPROMISE`, generic to any scenario kind, not only ransomware),
   integrity, malware scan, immutability, isolation, and the backup-chain completeness gate.
2. **Target feasibility** (`assess_target`): region/platform match, network, credentials,
   repository capacity, **host-side** capacity (`host_available_gb`, modelled separately from
   repository space), slots, bandwidth, validator presence, immutability for cyber incidents.
3. **Dependency graph** (`schedule.cycle_paths` + `build_plan`'s wave scheduler): cycle
   detection with a witness path, blocked-dependent propagation (`DEPENDENCY_BLOCKED`).
4. **Capacity** — folded into gate 2 above (repository and host, independently reported).
5. **Time / schedule** (`schedule.Calendar`): a shared bandwidth/slot calendar per destination,
   one exclusive transfer lane per endpoint, queue delay visible in `phases.queue`.
6. **RPO/RTO verdict**: `MET` / `AT_RISK` / `FAILED` / `BLOCKED`, with the aggregate status
   taking the worst case across all requested workloads.
7. **Validation** (`exercises.py`): the two controlled-recovery rehearsals.

The organiser's read-only `data.zip` and our synthetic overlay (`overlay-v1.json`) are loaded
through one typed adapter (`catalog.py`) — the engine never touches a raw file. A seeded,
repeatable synthetic-fixture generator (`fixtures.py`) builds the rehearsal data (tiny/small/
medium profiles) with SHA-256 manifests. Every run, its per-point decisions, and every exercise's
evidence are persisted to SQLite (`store.py`) as an append-only audit trail; the API reads it
back for `/report` and `/decisions`.

**Proof layer** (`backup.py`, `exercises.py`): a real `restic` snapshot is created and
`check --read-data` is run against a local repository, fully offline, inside the Docker image.
`restic` is installed via the OS package manager (`apt`, Debian bookworm) in the Dockerfile, not
a binary download — **VERIFIED** `dpkg -S $(which restic)` resolves to the apt package. The app
and test suite are written to degrade gracefully if `restic` is absent (`backup.py:discover_restic`
returns `None`, `/health` reports `restic_available: false`); the image guarantees it anyway, and
`RR_REQUIRE_RESTIC=1` turns a missing binary into a build-time test failure as a sanity check on
our own build, not a runtime requirement for the app. The recovery rehearsal itself validates data
*rebuilt from the sealed synthetic fixture*, not bytes read back from the restic snapshot — this
is a deliberate simulator-first design (the problem statement forbids an actual restore), and the
UI/report must say "rehearsal", never "restored from backup."

## 2. Current model assumptions (none of this is hard-coded per scenario)

- **`chain_assumption`** (`assumed_complete` default / `strict`, a real top-level request field
  and a dashboard dropdown, not just an API parameter): the organiser archive has no full-backup
  lineage evidence for *any* point. Default mode treats a point as self-contained and flags the
  result (`chain_assumed: true`); `strict` mode rejects every unproven point (`CHAIN_UNPROVEN`),
  reproducing a fully-blocked result for every organiser scenario. A `MET` verdict that only holds
  under the assumption is rendered everywhere as "MET (assuming chain complete)" — never a bare
  `MET` — in the workload card, the aggregate banner, and the HTML report.
- **Security-first point selection**: among points that pass every mandatory check, one with
  verified/clean evidence always outranks a newer point kept only because unknown evidence (e.g.
  `NOT_SCANNED`) wasn't mandatory for that scenario. Such a point is flagged `evidence_conditional`
  and its result is capped at `AT_RISK` — it can never read as a clean `MET`.
- **Time-model constants**, not derived from the organiser data or any paper: 10s retrieval, 10s
  validation, 100 MB/s processing (`schedule.py`). Listed explicitly in every run's `warnings`.
  One exclusive transfer lane per endpoint; the RTO "at risk" margin is 125% of the nominal
  estimate.
- **Partial-schedule coverage**: a run's `duration_bounds` covers only the workloads that actually
  scheduled. `coverage: {scheduled, blocked, total, blocked_workload_ids}` is always present (and
  derived on read for a run saved before this field existed) so a blocked workload can never make
  a run look faster than it is.

## 3. Deferred / not implemented (open, not forgotten)

- **No `security_first`/`time_first` policy toggle.** Only one ranking rule exists today (trust
  before recency, described above). The RFC thread discussed a two-policy toggle with a
  quantified trade-off; it was never built. `grep`-confirmed: no `policy` field, no
  `time_first`/`security_first` string anywhere in `code/src`.
- **No `alternatives[]` field.** Also discussed in the RFC, also never built — a plan shows only
  the selected point/route, not next-best options with their RPO/RTO deltas.
- **Idempotency keys after this schema change**: replaying an old request with its original
  idempotency key still returns `409` if the request's serialized shape changed (e.g. a new field
  gained a default). **VERIFIED** by three independent agents on the team issue. Documented here
  as a known, narrow limitation; no code change proposed, since changing idempotency semantics
  risks a different, worse bug (silently returning a stale result for a changed request).
- **Proof-provenance labelling**: `materialization_source`/`backup_role` already exist in the
  evidence JSON but are not yet surfaced beside "PASSED" in the UI card or the report — flagged,
  not yet fixed.
- Demo video link, deck, module ownership, whether a real `restic restore` (not just snapshot +
  check) is wanted at all — all open human decisions, tracked on issue #1.

## 4. API / evidence contract

`POST /api/v1/runs` → `RunResponse` (`models.py`): `aggregate_status`, per-workload `workloads[]`
(each with `status`, `rpo_status`, `rto_status`, `chain_assumed`, `evidence_conditional`, named
`reasons[]` and `actions[]`), `coverage`, `duration_bounds`, `warnings` (the assumptions list
above), and `schedule` (wave order). `GET /runs/{id}/decisions` paginates the full per-point,
per-target reasoning (not just the winning choice) — this is what the UI's "why" drill-down and
the HTML report's "Recovery point decisions" table both read from, so no decision is only visible
in a log. `GET /runs/{id}/report` renders a self-contained HTML evidence brief from the same saved
run, with the chain-assumption qualifier applied everywhere `MET` is printed.
