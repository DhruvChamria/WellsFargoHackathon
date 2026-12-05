# Research Coverage and Traceability Matrix

This matrix records every research concept evaluated during RecoverReady's design and engineering, its implementation status, exact code location, and explicit exclusions.

Status definitions:
- **Built:** Implemented in the deterministic engine, API, persistence layer, or UI with automated test coverage.
- **Simulated:** Implemented as a deterministic seeded in-memory failure drill or synthetic mock integration endpoint.
- **Not built:** Intentionally excluded, with the technical or scope rationale stated explicitly.

---

## 1. Recovery-Point Trust and Data Integrity

| Concept | Status | Implementation Location |
|---|---|---|
| Separate evaluation of point trust, source route, and destination feasibility | Built | `engine.py` (`assess_point`, `assess_target`) |
| Explicit recovery-point states (`TRUSTED`, `UNTRUSTED`, `EXPIRED`, `FAILED`, `CORRUPTED`, `UNVERIFIED`, `UNREACHABLE`) | Built | `engine.py` (`point_state`), rendered inline in `RecoveryPoints.jsx` |
| Compromise, corruption, and deletion cutoffs (newest is not safest) | Built | `AFTER_COMPROMISE`, `AFTER_CORRUPTION`, `AFTER_DELETION`, `overrides.incident` |
| Explicit safety-over-recency RPO penalty (`extra_rpo_cost_s`) | Built | `insights.py` (`baseline_newest_first`), `reports.py`, `RecoveryAnalysis.jsx` |
| Configurable retention boundary (`expired_at_limit` vs `usable_at_limit`) | Built | `policy.retention_boundary` in `models.py` and `engine.py` |
| Explicit handling of `isolated_copy` and `replicated` ambiguity | Built | `policy.isolated_copy`, `policy.replicated_copy`, `unlocated_replicas` (assumptions explicitly labelled) |
| Incremental backup chain unproven (`strict` vs `assumed_complete`) | Built | `CHAIN_UNPROVEN`, `chain_assumed` headline qualifier, `insights.chain` |
| Database point-in-time recovery requires base backup plus transaction log chain | Built, Simulated | `insights.point_in_time` (wired to `data/extensions/chains.csv`), `log-chain` drill |
| Unknown integrity or scan evidence never reads as `MET` / ready | Built | `evidence_conditional` cap at `AT_RISK` |
| Recovery-point timestamp labelled as a proxy for true data watermark | Built | `insights.watermark_basis` |
| Backup-size anomaly advisory and streaming Shannon entropy ransomware screen | Built, Simulated | `insights.size_anomaly`, `exercises.stream_shannon_entropy`, `backup-anomaly` drill |
| KMS / encryption key-service outage blocks decryption of intact copies | Built | `KEY_SERVICE_UNAVAILABLE`, `RR-KEY-OUTAGE`, `data/extensions/components.csv` (`type=kms`) |
| Newer copies held back only by verifiable conditions | Built | `insights.requires_verification` |

---

## 2. Destinations, Infrastructure Components, and Capacity

| Concept | Status | Implementation Location |
|---|---|---|
| Root-cause-first blocking with separated source network, credential, and site codes | Built | Nearest-miss ordering and `SOURCE_*` reason codes in `engine.py` |
| Granular component outages (DNS, host, compute, storage, image registry, credentials, KMS) | Built | Target/service overrides, `FX-COMPONENT-DOWN`, `data/extensions/components.csv` |
| Cumulative repository and host capacity reservation with working-space overhead | Built | `schedule.Calendar.used`, `HOST_CAPACITY_SHORT`, `policy.staging_overhead` |
| Logical transfer size vs listed point size comparison | Built | `insights.volumes` |
| Cross-region data-residency warnings and `allowed_regions` enforcement | Built | `insights.residency_warning`, `data/extensions/residency.csv` |
| Platform protectability advisory (file-level tool vs native DB/cluster adapter) | Built | `insights.protectability` |
| Single fixable blocker forecast ("if only this condition were fixed") | Built | `insights.single_blocker` |
| Five security guardrails from the problem statement | Built | `insights.guardrails` (immutability and isolation explicitly marked as modeled attributes) |

---

## 3. Scheduling, Contention, Risk, and Explainability

| Concept | Status | Implementation Location |
|---|---|---|
| 6-phase recovery timing model with dominant bottleneck identification | Built | `schedule.py` (`dependency_wait`, `queue`, `retrieval`, `transfer`, `processing`, `validation`) |
| Configurable timing assumptions documented on every run | Built | `RR_*` env vars in `schedule.py`, `.env.example`, `run.warnings` |
| Exclusive-lane vs slot-aware event-driven fair-share bandwidth redistribution | Built | `policy.bandwidth_sharing`, `Calendar.recompute_fair_share()` (300-case fuzz verified in `test_hardening.py`) |
| Deduplication container fragmentation restore slowdown (Lillibridge FAST '13) | Built | `policy.restore_locality_factor`, sensitivity row and risk attribution in `comparison.py` |
| Iterative Tarjan SCC cycle detection with witness path and dependent blocking | Built | `schedule.cycle_paths()` (tested on 3,000-node acyclic chain and `RR-CYCLE`) |
| Bruneau cumulative resilience loss integral ($R_{\text{loss}} = \int_0^{T_{\max}} [1 - Q(t)]\,dt$) | Built | `insights.resilience_curve` (`resilience_loss_s`, `resilience_index`, `time_to_50pct_s`, `time_to_tier1_complete_s`, `curve[]`), `comparison.py` |
| NIST SP 800-160 Vol. 2 counterfactual bottleneck attribution | Built | `comparison.counterfactual_attribution` (10x bandwidth, 32-slot fair-share, zero-dependency critical path, 2x dedup fragmentation risk) |
| Analytical PERT 3-point RTO breach probability ($P(T > \text{RTO})$) | Built | `insights.pert_risk` (stdlib `math.erfc`, configurable uncertainty bands explicitly labelled as model assumptions) |
| Dependency-graph CPM backward-pass slack/float | Built | `insights.cpm_slack` (`free_float_s`, `total_float_s`, `on_critical_path`, scoped to `dependency_graph_only`) |
| Closed-form minimal counterfactual recourse (Wachter et al. 2017) | Built | `insights.minimal_recourse` (exact ceiling Mbps for nominal RTO and clean `MET`, verified via `transfer_seconds()`) |
| Queue-blame tracing (`queued_behind`) and downstream delay propagation (`dependent_delays`) | Built | `insights.queued_behind`, `engine.py` (`dependent_delays`), `reports.py`, `RecoveryAnalysis.jsx` |
| Criticality vs earliest-deadline ordering after safety gates | Built | `policy.ordering` (`criticality` / `earliest_deadline`) |
| Business settlement deadline separate from technical RTO | Built | `overrides.deadlines`, `data/extensions/deadlines.csv`, `settlement-deadline` drill |
| Protection drift (missed backup intervals against policy cadence) | Built | `insights.protection_drift`, `analysis.policy_gaps` |
| Duplicate transaction idempotency detection on replay | Built, Simulated | `catalog.py` (`duplicate_idempotency_keys` from `transactions.csv`), `payment-replay` drill |
| Exact MILP / CP-SAT optimizer | Not built | Deterministic topological list scheduling is fast, transparent, and fully explainable at 20–500 workloads |

---

## 4. Strategy Comparison, Missions, and Enterprise Operations

| Concept | Status | Implementation Location |
|---|---|---|
| Strategy benchmarking (5 baselines: newest-first, criticality-first, dependency-first, evidence-aware, time-first) | Built | `comparison.strategies` (`POST /api/v1/compare`, executed in parallel via `ThreadPoolExecutor`) |
| Minimum viable recovery missions (narrowest high-value customer outcome first) | Built | `comparison.missions` |
| Nine cyber-recovery failure modes checklist (`FM01`–`FM09`) | Built | `insights.failure_mode_checklist` (three infrastructure-only modes explicitly marked `NOT_ASSESSED`) |
| Identity-first recovery sequencing | Built | Dependency waves and scenario `RR-IDENTITY` |
| External third-party provider outage separating technical recovery from business readiness | Built, Simulated | `overrides.services.third_party`, `third-party` drill |
| Portfolio readiness rolled up by tier (`by_tier`) with 30-day rehearsal staleness | Built | `readiness.py` (`GET /api/v1/readiness`), rendered in `ReadinessTools.jsx` |
| Ordered recovery runbook with reintegration gates | Built | `integrations.runbook` (`GET /api/v1/runs/{id}/runbook`) |
| Mock CMDB, backup platform, monitoring, and ticketing APIs | Simulated | `integrations.py` (`GET /api/v1/mock/*`) |
| Large-scale concurrent recovery and 500-workload enterprise catalog generation | Built | `RR-CONCURRENT`, `recoverready.datagen` (`demo`..`enterprise` + `RR_DATASET`) |

---

## 5. Validation, Persistence, Caching, and Rehearsals

| Concept | Status | Implementation Location |
|---|---|---|
| Dual integrity gates: pre-restore point check and post-restore semantic validation | Built | `insights.gates` (after-restore remains `NOT_RUN` for modeled catalog workloads) |
| Three-layer controlled rehearsal proof (Merkle SHA-256, streaming Shannon entropy, SQLite PRAGMA/FK/canary) | Built | `exercises.py`, `fixtures.py` (`tiny` 4 MiB .. `small_5gb` 5 GB .. `large_50gb` 50 GB), `backup.py` (`restic`) |
| 13 targeted in-memory failure drills (pod loss, VM loss, log chain, ledger gap, payment replay, etc.) | Simulated | `drills.py` (`GET /api/v1/drills`, `POST /api/v1/drills/{name}`) |
| WAL-tuned thread-local SQLite with 6 indexes, `json_valid` triggers, and append-only SHA-256 audit (`result + decisions`) | Built | `store.py`, `GET /api/v1/audit/verify` (tamper-evident, not admin-proof) |
| Enterprise multi-replica PostgreSQL 16+ parity schema | Design reference | `artifacts/arch/postgres_schema.sql` (verified on PostgreSQL 18.3; SQLite runs in the offline container) |
| Content-addressed single-flight LRU caching (`plan_cache` / `compare_cache`) | Built | `cache.py`, `app.py`, diagnostics on `GET /health` |

---

## 6. Deliberate Exclusions

| Item | Reason Excluded |
|---|---|
| Actual `restic restore` against production or catalog workloads | The problem statement prohibits production connections and actual restores; rehearsals validate sealed synthetic fixtures alongside separate local `restic` snapshot/repository checks. |
| Live PostgreSQL / SAP HANA / OpenShift cluster adapters | Requires external servers unavailable inside a single offline container; represented via platform protectability advisories, validation profiles, and in-memory drills. |
| LLM-generated recovery decisions | Decisions must remain deterministic, reproducible, and auditable from computed evidence without black-box variance. |
| Live network/segmentation probing and WORM hardware enforcement | Infrastructure capabilities outside a standalone sandbox container; marked explicitly as `NOT_ASSESSED` or modeled attributes. |
| User authentication and RBAC | Known prototype boundary; designed for trusted loopback/sandbox use. |
| Claims of regulatory certification (DORA, FFIEC, Sheltered Harbor) | Aligned with industry practice only; compliance is never claimed. |

---

## 7. Primary Standards and Literature References

| Source | Applied Concept |
|---|---|
| NIST SP 800-184 | Identity-first recovery, dependency waves, recovery readiness measures |
| NIST SP 800-34 | Formal RPO and RTO definitions and recovery decision logging |
| NIST SP 800-53 (`CP-9`, `CP-10`) | Transfer rate in recovery time modeling and periodic recovery testing |
| NIST CSF 2.0 (`RC.RP-03`, `RC.RP-05`) | Dual integrity gates before and after recovery |
| NIST SP 800-160 Vol. 2 Rev. 1 | Cyber resiliency engineering MOEs and counterfactual bottleneck attribution |
| CISA `#StopRansomware` Guide | Backup access, credentials, and repositories as primary attack targets |
| FFIEC / 2020 US Interagency Sound Practices | Regular backup testing for completeness and operational resilience (alignment reference only) |
| Bruneau et al. (2003), *Earthquake Spectra* 19(4) | Cumulative resilience loss integral $R_{\text{loss}} = \int_0^{T_{\max}} [1 - Q(t)]\,dt$ |
| Lillibridge et al. (USENIX FAST '13) | Deduplication chunk fragmentation restore-locality sensitivity (`restore_locality_factor`) |
| Continella et al. (ACSAC '16, *ShieldFS*) & Kharraz et al. (USENIX Security '16, *UNVEIL*) | Byte-level Shannon entropy ransomware screening on structured payloads |
| Malcolm et al. (1959, *Operations Research*) & CPM | PERT 3-point RTO breach probability and backward-pass critical-path float |
| Wachter et al. (2017, *Harvard JOLT*) | Closed-form minimal counterfactual recourse (`min_bandwidth_mbps_for_rto`) |
| Chiu (2026, arXiv:2605.16167) | Nine recovery failure modes checklist, minimum viable mission recovery, baseline comparison |
| Sophos State of Ransomware (2024) | Industry threat context cited in `docs/BUSINESS-VALUE.md` (94% backup targeting, 57% success, \$3M vs \$375K recovery cost) |
