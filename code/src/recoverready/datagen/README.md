# Synthetic data generator

A seeded script that produces a new dataset shaped exactly like the organiser's
`docs/Data and FAQs/data.zip` — same seven file names and columns under `data/`
(`catalog.py` rejects anything else) — plus optional extension tables under `data/extensions/`
consumed by `catalog.load_catalog()` and `engine.build_plan()`. The same seed always produces
byte-identical output; a different seed produces a different dataset and a different plan for
the same scenario.

It never touches `docs/Data and FAQs/data.zip`. Nothing it writes is committed to the repo
(see the `.gitignore` entry below) — generate it locally or in CI as needed.

## Commands

```bash
# From code/, with PYTHONPATH=src (or inside the Docker image, where this is already set):

# Generate a dataset
python -m recoverready.datagen generate --seed 1 --out /tmp/rr-dataset --profile small
#   writes /tmp/rr-dataset/dataset.zip and /tmp/rr-dataset/manifest.json

# Verify it: recomputes every file's SHA-256 and row count against manifest.json, and
# re-checks every cross-file ID (workload/policy/job/target/dependency/scenario
# references). Exits 1 and prints every problem found if anything disagrees.
python -m recoverready.datagen verify --out /tmp/rr-dataset

# Point the app or tests at it instead of the organiser archive:
RR_DATASET=/tmp/rr-dataset/dataset.zip python -m recoverready.cli ...
# or, running the API:
RR_DATASET=/tmp/rr-dataset/dataset.zip python -m uvicorn recoverready.app:create_app --factory
# Unset (or omit) RR_DATASET and the organiser archive loads exactly as before.
```

## Profiles and disk needs

`--profile` controls the **scale of the generated metadata** (workload count), not a
literal amount of backup-payload bytes — the organiser's own `data.zip` has no payload
bytes either, only CSV/JSON rows describing each workload's `data_size_gb` as a number.
Generated output at every profile is tens to a few hundred KB (plain CSV/JSON, zip
‑compressed):

| Profile | Workloads | Typical `dataset.zip` size | Use |
|---|---|---|---|
| `demo` | 6 | a few KB | what the test suite uses — fast, offline |
| `small` | 20 | tens of KB | matches the organiser archive's own scale |
| `medium` | 50 | under 200 KB | a bigger dataset to stress dependency/capacity logic |
| `large` | 200 | ~250 KB | multi-hundred-workload scale testing |
| `enterprise` | 500 | ~400 KB | enterprise-estate scale benchmark (3,600+ recovery points) |

If you need the problem statement's literal **1-5 GB / 20-50 GB synthetic payload
artifacts** (actual file bytes for the two controlled-recovery rehearsals, not metadata),
that's a separate, already-existing generator: `python -m recoverready.cli fixtures
--preset <tiny|small|small_5gb|medium|large_50gb> --seed N` (see `recoverready.fixtures`). This module and that
one are independent; this one only produces the organiser-shaped CSV/JSON tables.

## Cleanup

Everything this writes lives under whatever `--out` directory you chose — delete it:

```bash
rm -rf /tmp/rr-dataset
```

Nothing is written outside `--out`, and `docs/Data and FAQs/data.zip` is never opened for
writing.

## Engine integration

All eight extension tables under `data/extensions/` (`hosts.csv`, `components.csv`, `chains.csv`, `incidents.csv`, `residency.csv`, `deadlines.csv`, `transactions.csv`, and `copies.csv`) are consumed optionally by `catalog.load_catalog()` and `engine.build_plan()` when present (leaving the organiser `data.zip` untouched when absent).
