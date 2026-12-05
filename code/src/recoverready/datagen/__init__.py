"""Seeded synthetic-dataset generator shaped like the organiser's data.zip.

Produces a dataset directory with:
  dataset.zip    - data/{workloads,backup_policies,backup_history,recovery_points,
                   recovery_targets,dependencies}.csv, data/scenarios.json (exact
                   organiser names/columns), plus data/extensions/*.csv (optionally
                   consumed by catalog.load_catalog()).
  manifest.json  - seed, generator version, per-file SHA-256 and row count.

See research/UC02_RESEARCH_MERGED.md and issue #2 for the shapes this mirrors.
"""

GENERATOR_VERSION = "1"
