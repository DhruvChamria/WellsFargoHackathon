# RecoverReady — Evaluation Guide and Problem Statement Traceability

This document maps every Expected Outcome, Core Requirement, and Scoring Criterion from [UC02_RecoverReady_Problem_Statement.pdf](../../docs/Use%20case/UC02_RecoverReady_Problem_Statement.pdf) directly to verified source modules, automated tests, measured benchmarks, and reproducible commands in this repository.

---

## 1. Scoring Criteria Alignment (100% Weight)

### 1.1 Recovery-Model Accuracy and Explainability (25%)
- **Trust separation and nearest-miss root cause (`engine.py`):** Evaluates recovery point trust, source repository reachability, and destination component health separately. Every candidate point carries an explicit state (`TRUSTED`, `UNTRUSTED`, `EXPIRED`, `FAILED`, `CORRUPTED`, `UNVERIFIED`, `UNREACHABLE`) and exact reason codes.
- **Explicit honesty on incremental ancestry and unknown evidence (`engine.py`, `insights.py`):** All 1,499 organizer recovery points are incremental without full-chain lineage. Strict mode rejects them with `CHAIN_UNPROVEN`; Forecast mode (`assumed_complete`) qualifies every `MET` badge as `assuming chain complete`. Unknown integrity/scan evidence is capped at `AT_RISK` (`evidence_conditional`), never promoted to `MET`.
- **6-phase timing and contention calendar (`schedule.py`):** Computes `dependency_wait + queue + retrieval + transfer + processing + validation` under both `exclusive_lane` and slot-aware event-driven `fair_share` processor sharing, plus Lillibridge FAST '13 deduplication fragmentation locality (`policy.restore_locality_factor`).
- **Quantitative risk, resilience, and recourse (`insights.py`, `comparison.py`):**
  - Bruneau cumulative resilience loss integral ($R_{\text{loss}} = \int_0^{T_{\max}} [1 - Q(t)]\,dt$) and tier-weighted curve.
  - Analytical PERT 3-point RTO breach probability ($P(T > \text{RTO})$ via stdlib `math.erfc`, uncertainty bands explicitly labelled as model assumptions).
  - Dependency-graph CPM backward-pass slack (`free_float_s`, `total_float_s`, `on_critical_path`) and queue-blame tracing (`queued_behind`, `dependent_delays`).
  - Closed-form minimal counterfactual recourse (`min_bandwidth_mbps_for_nominal_rto` and `min_bandwidth_mbps_for_rto` for clean `MET`, verified directly via `schedule.transfer_seconds()`).
  - NIST SP 800-160 Vol. 2 counterfactual bottleneck attribution ranking exact makespan and resilience-loss seconds saved across 10x bandwidth, 32-slot fair-share concurrency, zero-dependency critical path, and 2x dedup fragmentation risk.
  - Safety-over-recency RPO penalty (`baseline_newest_first.extra_rpo_cost_s`).
- **Verification:** `test_engine.py` (35 tests), `test_research.py` (64 tests), `test_schedule.py` (2 tests), and `test_hardening.py` (9 tests, including 300 randomized schedule invariant fuzz plans).

### 1.2 Scenario Coverage and Handling of Failure Conditions (20%)
- **15 full planner scenarios:**
  - 5 organizer incidents: `SCN001` (Ransomware), `SCN002` (Datacenter Failure), `SCN003` (Storage Failure), `SCN004` (Network Outage), `SCN005` (Database Corruption).
  - 6 fixture scenarios: `FX-DELETION`, `FX-DB-CORRUPTION`, `FX-KUBE-LOSS`, `FX-CAPACITY`, `FX-RANSOMWARE`, `FX-COMPONENT-DOWN`.
  - 4 research overlay scenarios: `RR-IDENTITY` (Identity-first hub), `RR-KEY-OUTAGE` (KMS outage), `RR-CYCLE` (Circular dependency witness), `RR-CONCURRENT` (20-workload concurrent queueing).
- **13 seeded in-memory failure drills (`drills.py`):** `backup-anomaly`, `certificate`, `identity`, `index-split`, `ledger-gap`, `log-chain`, `payment-replay`, `pod-loss`, `record-deletion`, `reference-data`, `settlement-deadline`, `third-party`, `vm-loss` (each tested in both `baseline` pass and `failure` caught variants).
- **Dynamic what-if sensitivity (zero hard-coded results):** Live overrides for workload RPO/RTO/priority/availability, target capacity/host space/bandwidth/slots/components, incident cutoffs, key/third-party services, dependencies, deadlines, point withdrawal, and 8 policy knobs.
- **Hidden banking failure modes:** KMS/credential outages, data-residency violations (`residency.csv`), EOD settlement deadlines (`deadlines.csv`), and duplicate replay `idempotency_key` counts (`transactions.csv` + `payment-replay` drill).

### 1.3 Technical Execution, Modularity, and API-First Design (20%)
- **Modular package:** 29 focused Python modules (6,174 lines) under `code/src/recoverready/` with strict Pydantic v2 models (`models.py`) and zero circular coupling.
- **API-first contract (`app.py`, `INTEGRATION.md`):** 20 versioned `/api/v1/*` routes + `/health` and `/openapi.json` (with Next.js `308` redirect on legacy `/console` links), idempotency keys, pagination, HTML/JSON report exports, and 4 mock enterprise endpoints.
- **DBMS and caching engineering (`store.py`, `cache.py`):** WAL-tuned thread-local pooled SQLite (schema v3, 32 MiB page cache, 128 MiB mmap, 6 secondary/partial indexes, `json_valid` triggers, single-query `LEFT JOIN` audit verification) paired with a thread-safe bounded content-addressed `LRUCache` with single-flight miss coalescing and parallel `ThreadPoolExecutor` comparisons.
- **Single-container reproducible build:** Multi-stage `Dockerfile` builds Next.js 16.5 Field Report + FastAPI + Debian `restic`, passing `bash .github/scripts/self-check.sh` (**160 passed, 1 skipped** under `--network=none`, HTTP `8080` healthy).

### 1.4 Security, Privacy, and Safe-Simulation Guardrails (15%)
- **Five explicit guardrails (`engine.guardrails`):** Immutability, isolation, least privilege, approved recovery point, and separation from production evaluated per workload.
- **Hard runtime controls:** Zero production connectors; read-only organizer archive; allowlisted local `restic` subcommands only (`init`, `backup`, `snapshots`, `check --read-data`); explicit `approved: true` + `FX-VAULT` isolation + single active execution lock (`idx_one_running_exercise`) + automatic scratch cleanup; symlink/reparse-point rejection; non-root container (`10001:10001`); HTTP CSP, origin, JSON-only, unique-key, and 64 KiB guards; HTML-escaped reports.
- **Tamper-evident audit chain (`store.py`):** Append-only SQLite triggers (`audit_no_update`, `audit_no_delete`) + SHA-256 hash chain over `result_json + decisions_json` and `evidence_json`, verified via `GET /api/v1/audit/verify`.
- **Three-layer rehearsal validation (`exercises.py`):** Per-file SHA-256 + tree Merkle root, $O(1)$-RAM streaming Shannon entropy ransomware screen, and SQLite PRAGMA/foreign-key/canary checks.

### 1.5 User Experience and Clarity for Engineers and Application Owners (10%)
- **Single consolidated reviewer-facing interface on port `8080` (`Field Report` at `/`):**
  - Combines the workload-owner overview (`IncidentPlanner.jsx`, `RecoveryResults.jsx`, `WorkloadBriefing.jsx`, downloadable reports) with collapsible engineering controls (**Change recovery assumptions** and **Readiness tools** via `RecoveryAnalysis.jsx`, `RecoveryPoints.jsx`, `ReadinessTools.jsx`, and `ExerciseEvidence.jsx`) covering strategy comparison, bottleneck attribution, tier readiness with staleness, fault drills, evidence-chain verification, and inline `point.state` decision tables.
- **Actionable reporting (`reports.py`):** Escaped HTML management summary naming the synthetic action owner, customer journey at risk, exact blocker or RTO headroom, next action, and collapsible engineering appendix.

### 1.6 Business Value, Scalability, and Feasibility for Enterprise Adoption (10%)
- **Quantified business framing (`docs/BUSINESS-VALUE.md`):** Grounded in verified *Sophos State of Ransomware 2024* figures (94% backup targeting, 57% success, \$3M vs \$375K recovery cost), FFIEC / 2020 US Interagency Sound Practices / NIST CSF 2.0 alignment (without compliance claims), 3-phase read-only enterprise pilot plan, and measurable KPIs.
- **Portfolio tier readiness (`readiness.py`):** `by_tier` (`tier_1`/`tier_2`/`tier_3`) readiness percentages with 30-day rehearsal staleness tracking.
- **Verified scale:** Real 5 GB x 2 on-disk fixture benchmark (`27.68 s` parallel build/rehash, `2.84 s` verify), 500-workload / 3,604-point enterprise catalog benchmark (`0.09 s` generate, `4.7 ms` scoped plan, `10.9 ms` parallel compare), `RR_DATASET` runtime switching, and enterprise PostgreSQL 16+ parity DDL (`artifacts/arch/postgres_schema.sql`).

---

## 2. Expected Outcomes (1–7) and Core Requirements (8–15) Traceability

| Item | Requirement | Verification Proof in Repository |
|---|---|---|
| Outcome 1 | End-to-end backup and recovery simulator | `Dockerfile`, `serve.py`, `app.py`, `engine.py`, `bash .github/scripts/self-check.sh` |
| Outcome 2 / Req 8 | 1 backup product, >= 2 protection tiers, >= 3 workload categories | Local `restic` (`backup.py`), `Gold`/`Silver` tiers (`protection.py`), Linux + SQLite + Kubernetes (`fixtures.py`, `test_protection.py`, `artifacts/evidence/protection-tiers.json`) |
| Outcome 3 / Req 9 | Seeded synthetic data (1–5 GB, 20–50 GB, mixed content, integrity markers) | `fixtures.py` (`tiny`, `small` 1 GB, `small_5gb` 5 GB, `medium` 20 GB, `large_50gb` 50 GB) + `datagen/` (`demo`..`enterprise`, `test_datagen.py`, `test_fixtures.py`, `artifacts/evidence/fixture-scale.json`) |
| Outcome 4 / Req 10 | >= 5 failure scenarios, dynamic non-hardcoded outputs | 15 scenarios + 13 drills + live overrides (`test_engine.py`, `test_research.py`) |
| Outcome 5 / Req 12 | RPO, 6-phase RTO, sequence, capacity, transfer volume, concurrency, bottlenecks | `schedule.py`, `engine.py`, `insights.py`, `comparison.py`, `test_schedule.py`, `test_hardening.py` |
| Req 11 | Display points as trusted, untrusted, expired, failed, or corrupted | `engine.point_state`, `RecoveryPoints.jsx`, `test_point_states_cover_the_required_labels` |
| Req 13 | Dependency-aware sequencing and circular dependency detection | `schedule.cycle_paths` (iterative Tarjan SCC), `RR-CYCLE`, `RR-IDENTITY`, `test_r04_cycle_shows_path_and_blocks_dependents`, `test_iterative_cycle_paths_handles_1500_node_chain` |
| Outcome 6 / Req 14 | >= 2 controlled recoveries with retained evidence and MET/AT_RISK/FAILED/BLOCKED verdicts | `exercises.py` (30 Linux, 12 SQLite, 12 Kubernetes checks), `test_exercises.py`, `artifacts/evidence/{file,database,ransomware,identity-replay}.json` |
| Req 15 | Five guardrails (immutability, isolation, least privilege, approved points, production separation) | `engine.guardrails`, `app.GuardRequests`, `backup.py`, `fixtures.under`, `test_api.py` |
| Outcome 7 | Technical result and management summary with assumptions, evidence, risks, actions | `reports.py`, `docs/TECHNICAL-NOTE.md`, `docs/BUSINESS-VALUE.md`, `artifacts/evidence/sample-report.html` |

---

## 3. Experimental Findings and Engineering Improvements Made During Build

1. **Older-copy search vs newest-only selection:** Across the 5 organizer incidents (29 workload outcomes under forecast chain assumptions), newest-point-only selection scheduled 10 of 29 workloads while risking compromised copies; trust-gated full-history search scheduled 24 of 29 safe routes (`artifacts/evidence/point-coverage-benchmark.json`).
2. **Slot-aware fair-share correction:** Initial fair-share redistribution could over-admit a 3rd job onto a 2-slot target when co-running transfers stretched past pre-fair-share estimates, and float64 ULP loss at terabyte scale (`1e12` bytes) could stall fixed-epsilon time steps. Replacing the loop with strict completion-before-admission slot tracking and relative `dt` + relative byte tolerance eliminated both defects—verified by 300 randomized fuzz plans (`test_hardening.py`).
3. **Exact recourse verification:** Naive rounding of `min_bandwidth_mbps` could round down by 0.1 Mbps and miss the integer `ceil()` transfer ceiling or target nominal RTO (`AT_RISK`) instead of clean `MET` (`(4 * rto_goal_s) // 5`). Verifying ceiling steps directly against `schedule.transfer_seconds()` guarantees that rerunning at the recommended Mbps reaches `MET`.
4. **Streaming entropy and parallel payload hashing:** Replacing whole-file reads in `entropy_screen()` with 64 KiB streaming reads keeps memory $O(1)$ on 5 GB–50 GB payloads, while 4-thread parallel group writing/hashing in `fixtures.py` preserves byte-identical SHA-256 digests (`27.68 s` for 10 GB build+rehash, `2.84 s` for 5 GB seal verification).
5. **Audit integrity and concurrency hardening:** Single-query `LEFT JOIN` audit verification covers both `result_json` and `decisions_json` (while remaining backward compatible with legacy v1/v2 `result_json`-only entries), `BEFORE INSERT`/`UPDATE` `json_valid` triggers enforce JSON integrity even on upgraded v2 databases, and single-flight cache coalescing collapses simultaneous duplicate misses to one planner execution.
