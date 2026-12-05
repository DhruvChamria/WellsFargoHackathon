# Research coverage

Every idea from the team research (branch `research/uc02-dump-5dec`: merged report, codex, gemini and standards reports, scenario specification, OpenShift/VM handoff, validation follow-up) and the mentor session, with what became of it.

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
| Recovery waves | Built | `analysis.recovery_waves` |
| Per-dependent delay propagation (`D4+`) | Built | `insights.dependent_delays` (exact wait & completion propagated to downstream dependents in run) |
| Same-schema synthetic dataset generator & `data/extensions/*` engine wiring | Built | `recoverready.datagen` (`RR_DATASET` loader + optional `hosts`, `components`, `chains`, `incidents`, `residency`, `deadlines`, `transactions` enforcement in `catalog.py`/`engine.py`/`insights.py`) |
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
| LLM wording, Hugging Face datasets or models | No dataset found covers recovery-point selection; a model must not affect decisions; explanations are built from computed fields |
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

## 8. Open items

- Independent check of each item against its source (issue 3 assigns this to a second person).
- Mentor answers on `isolated_copy`, incremental handling, the retention boundary and what counts as a controlled recovery.
