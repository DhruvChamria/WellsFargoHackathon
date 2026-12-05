# Research coverage

Tracks ideas from the team research and mentor session, including recovery standards, incident scenarios, the OpenShift and VM handoff, and validation.

Status words:

- **Built**: runs in the planner, API or dashboard, with a test.
- **Simulated**: runs as a seeded in-memory exercise or a mock. It shows the logic and the check, not a real system.
- **Partly**: some of the idea is built; the rest is named.
- **Not built**: deliberately left out, with the reason.

## 1. Recovery-point trust

| Idea | Status | Where |
|---|---|---|
| Point, copy route and destination judged separately | Built | `engine.assess_point`, `assess_target` |
| States trusted, untrusted, expired, failed, corrupted (plus unverified, unreachable) | Built | `state` on each point decision |
| Newest is not safest: compromise cutoff | Built | `AFTER_COMPROMISE` |
| Corruption and deletion time as inputs | Built | `overrides.incident` |
| Retention boundary as a choice | Built | `policy.retention_boundary` |
| Meaning of `isolated_copy` as a choice | Built | `policy.isolated_copy`; the replica reading is labelled an assumption |
| `replicated=true` does not locate a copy | Built | `unlocated_replicas` insight + opt-in `policy.replicated_copy=flag_means_alternate_replica` (explicitly labelled assumption) |
| Incremental chain unproven | Built | strict mode, `chain` insight |
| Exact point-in-time recovery needs base and log chain | Built, Simulated | `point_in_time` insight; `log-chain` exercise |
| Unknown evidence never reads as ready | Built | `AT_RISK` cap |
| Recovery-point time is only a proxy for the data watermark | Built | `watermark_basis` |
| Backup-size anomaly and entropy, advisory only | Built, Simulated | `size_anomaly`; `backup-anomaly` exercise |
| Encryption key or secrets outage | Built | `KEY_SERVICE_UNAVAILABLE`, scenario `RR-KEY-OUTAGE` |
| Newer copy that "requires verification" | Built | `requires_verification` |

## 2. Destinations, components and capacity

| Idea | Status | Where |
|---|---|---|
| Real blocking cause first; source network, credential, site separated | Built | nearest-miss ordering, `SOURCE_*` codes |
| DNS, host, compute, storage, image registry unavailable | Built | target overrides, scenario `FX-COMPONENT-DOWN` |
| Repository and host capacity, reserved cumulatively | Built | existing, plus `policy.staging_overhead` |
| Logical size against listed point size on the wire | Built | `volumes` insight |
| Data-residency warning | Built | `residency_warning` |
| Platform protectability (file tool against native adapter) | Built | `protectability` |
| "If only this were fixed" estimate | Built | `single_blocker` |
| Five guardrails named in the statement | Built | `guardrails`. Immutability and isolation are declared attributes |

## 3. Time, scheduling and objectives

| Idea | Status | Where |
|---|---|---|
| Time as named components with the largest one reported | Built | `phases`, `bottleneck` |
| Time constants configurable and labelled assumptions | Built | `RR_*` variables, `.env.example` |
| Protocol and cross-region efficiency | Built | default 1.0; no paper value is claimed |
| Retrieval time per source | Built | `overrides.targets.<id>.retrieval_seconds` |
| Shared links and slots | Built | `policy.bandwidth_sharing`: `exclusive_lane` (default) or event-driven `fair_share` processor-sharing redistribution with DAG precedence (`schedule.Calendar.recompute_fair_share`) |
| Deduplication / chunk fragmentation restore penalty (Lillibridge FAST '13) | Built | `policy.restore_locality_factor` (default 1.0, sensitivity row in `POST /api/v1/compare`, labelled assumption in `warnings`) |
| Sequential against critical-path duration | Built | `analysis.timing` |
| Bruneau Resilience Trapezoid / Cumulative Resilience Loss Integral ($R_{\text{loss}} = \int [1 - Q(t)]\,dt$) | Built | `analysis.resilience_curve` (`resilience_loss_s`, `resilience_index`, `time_to_50pct_s`, `time_to_tier1_complete_s`, `curve[]`), `compare.strategies[].safe_resilience_loss_s` (configurable Tier-1/2/3 weights 3/2/1 labelled as model assumption) |
| Counterfactual bottleneck attribution (NIST SP 800-160 Vol. 2 MOEs) | Built | `compare.counterfactual_attribution` (exact makespan & resilience-loss seconds saved across 10x bandwidth, 32-slot fair-share concurrency, zero-dependency critical path, plus Lillibridge 2x fragmentation risk) |
| Analytical PERT 3-point RTO breach probability ($P(T > \text{RTO})$) | Built | `insights.pert_risk` ($\mu, \sigma, Z$, `rto_breach_probability`, `rto_headroom_s`, `rto_margin_pct`; uncertainty bands explicitly labelled as model assumptions) |
| CPM critical-path backward-pass slack/float | Built | `insights.cpm_slack` (`free_float_s`, `total_float_s`, `on_critical_path`) + `analysis.timing.critical_path_workloads` |
| Closed-form minimal counterfactual recourse (Wachter et al. 2017) | Built | `insights.minimal_recourse` (`min_bandwidth_mbps_for_rto`, `bandwidth_delta_mbps`, `solvable_by_bandwidth_alone`, exact tipping-point explanation) |
| WAL-tuned thread-local SQLite + secondary/partial indexes + PostgreSQL enterprise parity DDL | Built | `store.py` (WAL, 32 MiB cache, 128 MiB mmap, `idx_one_running_exercise`, `json_valid`, single-query `LEFT JOIN` `verify_audit`) + `artifacts/arch/postgres_schema.sql` (design reference) |
| Thread-safe content-addressed LRU caching & parallel execution | Built | `cache.py` (`LRUCache` wired to `/api/v1/runs` & `/api/v1/compare`, metrics in `/health`), parallel `ThreadPoolExecutor` in `comparison.py` and `fixtures.py` (`small_5gb`, `large_50gb`), $O(1)$-RAM streaming entropy in `exercises.py`, `large` (200) / `enterprise` (500) `datagen` profiles |
| Recovery waves | Built | `analysis.recovery_waves` |
| Per-dependent delay propagation (`D4+`) | Built | `insights.dependent_delays` (exact wait & completion propagated to downstream dependents in run) |
| Same-schema synthetic dataset generator & `data/extensions/*` engine wiring | Built | `recoverready.datagen` (`RR_DATASET` wired end-to-end in `catalog.py` AND `app.py` FastAPI server + optional `hosts`, `components`, `chains`, `incidents`, `residency`, `deadlines`, `transactions` enforcement in `catalog.py`/`engine.py`/`insights.py`) |
| Cycle detection with witness, blocked dependents, edge to review | Built | scenario `RR-CYCLE`; no edge is removed |
| Criticality or earliest-deadline ordering after safety | Built | `policy.ordering` |
| Settlement deadline separate from RTO | Built | `overrides.deadlines`; `settlement-deadline` exercise |
| Policy interval against RPO, missed backups (drift) | Built | `drift`, `policy_gaps` |
| Sensitivity and "what would help" with measured effect | Built | `POST /api/v1/compare` (bandwidth, slots, fair-share, fragmentation locality) + same-watermark/older `alternatives[]` with RPO/RTO deltas |
| Optimiser (CP-SAT, RCPSP) | Not built | a deterministic list schedule is explainable and enough for 20 workloads |

## 4. Strategy, mission and dependency research

| Idea | Status | Where |
|---|---|---|
| Newest-first, criticality-first, dependency-aware, evidence-aware baselines | Built | `POST /api/v1/compare` |
| Security first against time first | Built | `policy.selection`; safety gates apply to both |
| Minimum viable recovery mission | Built | `compare.missions` |
| Nine recovery failure modes as a checklist | Built | `analysis.failure_modes`; three are marked not assessed |
| Identity first | Built | dependency order; scenario `RR-IDENTITY` |
| Third-party outage: internal recovery against business readiness | Built, Simulated | `services.third_party`; `third-party` exercise |

## 5. Validation, evidence and operations

| Idea | Status | Where |
|---|---|---|
| Two gates: before restore and after | Built | `gates`; after-restore stays `NOT_RUN` |
| Validation profile per workload type | Built | `validation_profile` |
| Selective record recovery keeping later transactions | Simulated | `record-deletion` |
| Payment replay with idempotency keys | Simulated | `payment-replay` |
| Sign-in allowed and refused | Simulated | `identity` |
| Pod loss: process state against service state | Simulated | `pod-loss` |
| VM loss: boot is not usability | Simulated | `vm-loss` |
| Ledger gap, index split, stale reference data, certificate expiry | Simulated | exercises of those names |
| Manifest root over the recovered tree, seed, cleanup result | Built | rehearsal evidence |
| Three-layer rehearsal validation: SHA-256 + Merkle root, ShieldFS/UNVEIL Shannon entropy screen, semantic SQLite/marker check | Built | `exercises.shannon_entropy`, `exercises.entropy_screen`, `exercises.validate_payload` (`<= 6.5` bits/byte on structured payloads; incompressible `.bin` fixtures explicitly skipped) |
| Tamper-evident evidence chain | Built | `GET /api/v1/audit/verify`. Not tamper-proof against a database writer |
| Finished rehearsal needs time and evidence (SQL) | Built | triggers |
| Ordered runbook, reintegration gates, Kubernetes credential warning | Built | `GET /api/v1/runs/{id}/runbook` |
| Recovery measures, tier summary, portfolio readiness | Built | `analysis`, `GET /api/v1/readiness` |
| Confidence ages after the last rehearsal | Built | `STALE` after 30 days (an assumption) |
| Mock CMDB, backup platform, monitoring, ticketing | Simulated | `GET /api/v1/mock/...` |
| Large-scale concurrent recovery | Built | scenario `RR-CONCURRENT` |

## 6. Not built, and why

| Idea | Reason |
|---|---|
| Real `restic restore` | The statement says the prototype must not perform actual restores; the mentor asked for a simulator. The team should confirm this reading |
| PostgreSQL or SAP HANA restore drills, pgBackRest, Velero, CloudNativePG, Kanister adapters | Need those servers or a cluster; out of reach offline in one container. Their ideas appear as validation profiles and compatibility warnings |
| Real cluster or VM provisioning, network-path probing | No infrastructure to probe; stated as not assessed |
| Generated wording and external datasets | Explanations come from computed planner fields. The simulator uses the organizer archive and local synthetic datasets. |
| networkx, OR-Tools | The graph has at most a few dozen nodes; the standard library is enough |
| Append-only backup server (rest-server), WORM storage, air gap | Infrastructure properties that a laptop cannot demonstrate |
| Authentication and roles | Known limitation; the console binds to loopback |
| Synthetic extension files (copies, incidents, hosts, chains, residency, transactions) | **Built & integrated** (`recoverready.datagen` + `catalog.apply_extensions` + `engine.py`/`insights.py`) |
| DORA, Sheltered Harbor or compliance claims | Compliance is not claimed. Sheltered Harbor was never read at source |

## 7. Standards the design borrows from

Only items the team read in the primary text.

| Source | What we took |
|---|---|
| NIST SP 800-184 | Identity first; dependency order; recovery measures |
| NIST SP 800-34 | RPO and RTO definitions |
| NIST SP 800-53 CP-9, CP-10 | Transfer rate belongs in recovery time; sampled testing |
| NIST CSF 2.0 RC.RP-03, RC.RP-05 | Two integrity gates |
| CISA #StopRansomware | Backup access and credentials are attack targets |
| DORA Article 12 (mirror text) | Segregated restore systems, reconciliation; cross-reference only |
| Chiu 2026, arXiv:2605.16167 (single-author preprint, manufacturing) | Failure-mode checklist, mission-first recovery, baselines |
| Bruneau et al. (2003), *Earthquake Spectra* 19(4) | Cumulative resilience loss integral $R_{\text{loss}} = \int_0^{T_{\max}} [1 - Q(t)]\,dt$ and normalized resilience index |
| NIST SP 800-160 Vol. 2 Rev. 1 | Cyber resiliency MOEs and counterfactual bottleneck attribution |
| Lillibridge et al. (USENIX FAST '13) | Deduplication container fragmentation restore-locality sensitivity (`policy.restore_locality_factor`) |
| Continella et al. (ACSAC '16, *ShieldFS*) & Kharraz et al. (USENIX Security '16, *UNVEIL*) | Byte-level Shannon entropy ransomware screening on recovered structured payloads ($O(1)$-RAM streaming) |
| Malcolm et al. (1959, *Operations Research*) & CPM | PERT 3-point RTO breach probability ($P(T > \text{RTO})$) and backward-pass critical-path slack/float |
| Wachter et al. (2017, *Harvard JOLT*) | Closed-form minimal counterfactual recourse (`min_bandwidth_mbps_for_rto` & non-transfer infeasibility diagnosis) |

## 8. Scope notes and future evaluation

- Before enterprise adoption, validate compatibility, retention, and chain assumptions with application owners using read-only exports from live backup platforms and CMDBs.
- Compare modeled recovery timings against approved non-production drills before widening scope.
