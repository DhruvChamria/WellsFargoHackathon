# Technical Note — Recovery Model, Quantitative Risk, and Evidence Architecture

## 1. Clock, Inputs, and Catalog Provenance

RecoverReady uses the selected scenario's `incident_time` as its deterministic evaluation clock. By default it loads `docs/Data and FAQs/data.zip` read-only (20 workloads across 12 platforms, 20 backup policies, 1,683 backup jobs, 1,499 recovery points, 12 dependency edges, 4 recovery targets, and 5 organizer incidents) and overlays `code/src/recoverready/data/overlay-v1.json` (4 fixture workloads, `FX-BACKUP`/`FX-VAULT`, 6 fixture scenarios, and 4 organizer-workload stress scenarios, yielding 15 scenarios in total).

Setting `RR_DATASET=/path/to/dataset.zip` swaps in any schema-compatible archive (such as output from `python -m recoverready.datagen`) across both the CLI and the live FastAPI server (`catalog.default_archive()`), while keeping the two canonical seed-10 Identity replay catalogs anchored to the organizer archive. When `data/extensions/*.csv` files are present inside an archive, `catalog.apply_extensions()` consumes `hosts.csv`, `components.csv`, `chains.csv`, `incidents.csv`, `residency.csv`, `deadlines.csv`, and `transactions.csv` (including duplicate `idempotency_key` counts) without modifying the organizer archive when absent.

All 1,499 organizer recovery points are incremental and lack full-backup ancestry. In `strict` mode (the interactive UI default), points lacking proven full-chain lineage are rejected with `CHAIN_UNPROVEN`. In `assumed_complete` (`Forecast`) mode, points are evaluated conditionally and every `MET` verdict is explicitly qualified as `assuming chain complete`. Sealed fixture snapshots (`FX-*`) are explicitly complete in both modes.

---

## 2. Recovery-Point Trust and Destination Eligibility

Every candidate recovery point is evaluated separately across point trust (`assess_point`), source reachability, and destination feasibility (`assess_target`) so the real blocking condition is surfaced first rather than masked by a generic failure:

- **Point states:** Each point is classified as `TRUSTED`, `UNTRUSTED`, `EXPIRED`, `FAILED`, `CORRUPTED`, `UNVERIFIED`, or `UNREACHABLE`.
- **Trust checks:** Policy enabled, backup job succeeded (`JOB_NOT_SUCCESS`), created at or before incident time (`FUTURE_POINT`), before compromise/corruption/deletion cutoffs (`AFTER_COMPROMISE`, `AFTER_CORRUPTION`, `AFTER_DELETION`), within retention (`EXPIRED`, governed by `policy.retention_boundary`), verified integrity (`INTEGRITY_FAILED` / `INTEGRITY_UNKNOWN`), clean malware scan (`SCAN_SUSPICIOUS` / `SCAN_UNKNOWN`), full-chain proof (`CHAIN_UNPROVEN`), cyber immutability (`IMMUTABILITY_REQUIRED`), copy isolation (`COPY_ISOLATION_REQUIRED`, governed by `policy.isolated_copy`), key-service availability (`KEY_SERVICE_UNAVAILABLE`), and source availability (`SOURCE_SITE_OUTAGE`, `SOURCE_DISABLED`, `SOURCE_NETWORK_DOWN`, `SOURCE_CREDENTIAL_UNAVAILABLE`, `SOURCE_STORAGE_UNAVAILABLE`, `SOURCE_NO_BANDWIDTH`).
- **Destination checks:** Target enabled, not in an affected site (`SITE_OUTAGE`), compatible target type and platform, required isolation/immutability, network, credentials, DNS, host reachability, compute, storage, image registry, validator, available slots, positive bandwidth, cumulative repository capacity (`CAPACITY_SHORT`), and cumulative host free space including `policy.staging_overhead` (`HOST_CAPACITY_SHORT`).
- **Ranking policies (`policy.selection`):** `security_first` (default) always ranks verified/clean evidence ahead of eligible points with unknown evidence, then prefers newest timestamp, then earliest validated completion; `time_first` chooses earliest validated finish strictly among points that already pass all mandatory safety gates. Points accepted only because unknown integrity/scan evidence was not mandatory are flagged `evidence_conditional` and capped at `AT_RISK`.
- **Safety-over-recency RPO cost (`extra_rpo_cost_s`):** Whenever an older safe point is selected instead of a compromised, corrupted, or infeasible newest point, `insights.baseline_newest_first` records `newest_loss_s`, exact `extra_rpo_cost_s`, and a plain-English explanation.

---

## 3. Dependency Ordering, Contention Calendar, and RPO/RTO Equations

### Dependency Graph and Cycle Detection
Affected and unavailable prerequisites are expanded transitively into graph $G = (V, E)$. `schedule.cycle_paths()` runs iterative Tarjan Strongly Connected Components (SCC) followed by iterative witness extraction (tested on 3,000-node acyclic chains with zero recursion risk). Cycle members are marked `DEPENDENCY_CYCLE` with an explicit witness path and edge-review recommendation; downstream consumers are marked `DEPENDENCY_BLOCKED`. No dependency edge is removed automatically.

Acyclic workloads are scheduled in topological waves (`policy.ordering`: tier criticality or `earliest_deadline`), enforcing release time $r_i = \max_{d \in \text{deps}(i)} c_d$ so every prerequisite finishes validation before its dependents begin.

### 6-Phase Timing Model
Every scheduled workload reserves a destination slot from retrieval through validation and accumulates repository and host capacity for the run. Completion time is the exact sum of six components:

$$T_{\text{complete}} = t_{\text{dep\_wait}} + t_{\text{queue}} + t_{\text{retrieval}} + t_{\text{transfer}} + t_{\text{processing}} + t_{\text{validation}}$$

where transfer duration uses decimal GB ($10^9$ bytes) and Mbps ($10^6$ bits/s):

$$t_{\text{transfer}} = \left\lceil \frac{8 \cdot \text{bytes}}{\text{effective\_Mbps} \cdot 10^6 \cdot \eta \cdot \alpha_{\text{locality}}} \right\rceil$$

- **Bandwidth sharing (`policy.bandwidth_sharing`):**
  - `exclusive_lane` (default): one transfer per source/target endpoint at a time.
  - `fair_share`: slot-aware, dependency-preserving, event-driven processor-sharing redistribution (`Calendar.recompute_fair_share()`). Active transfers sharing an endpoint divide its bandwidth equally and accelerate immediately when co-running transfers complete. Completions are processed before same-timestamp admissions, target slot limits are strictly enforced at every instant, and event steps advance by exact relative `dt` with relative byte tolerance to prevent IEEE-754 precision stalls on multi-terabyte transfers.
- **Deduplication fragmentation sensitivity (`policy.restore_locality_factor`):** Models chunk fragmentation slowdown ($\alpha_{\text{locality}} \in [0.1, 1.0]$, after Lillibridge et al., USENIX FAST '13; default `1.0` unpenalized).
- **Configured timing assumptions (printed on every run, overridable via `RR_*` env vars):** `retrieval = 10 s`, `validation = 10 s`, `processing = 100 MB/s`, `transfer_efficiency = 1.0`, `cross_region_efficiency = 1.0`, upper sensitivity = `125%` of nominal (`upper = (5 * end + 3) // 4`). These are explicit simulation assumptions, not empirical measurements.

### RPO, RTO, and Verdict Rules
- **Estimated data loss:** $\lceil (\text{incident\_time} - \text{point\_time}) \rceil$ seconds. `RPO_EXCEEDED` when loss exceeds `rpo_goal_s`.
- **RTO status:** `FAILED` when `completion_s > rto_goal_s`; `AT_RISK` (`RTO_MARGIN`) when `completion_s <= rto_goal_s < upper_completion_s`; `MET` when `upper_completion_s <= rto_goal_s`.

---

## 4. Explainability, Quantitative Risk, and Strategy Comparison

Without altering safe point selection, each plan computes and persists:

1. **Bruneau Cumulative Resilience Loss (`analysis.resilience_curve`):** Following Bruneau et al. (2003), defines piecewise-constant criticality-weighted availability $Q(t) \in [0, 1]$ using configurable tier weights (Tier-1 = 3, Tier-2 = 2, Tier-3 = 1; labelled as a model assumption) and computes exact $R_{\text{loss}} = \int_0^{T_{\max}} [1 - Q(t)]\,dt$, `time_to_50pct_s`, `time_to_tier1_complete_s`, `final_availability`, and horizon-normalized `resilience_index`. Cross-strategy comparisons report absolute `safe_resilience_loss_s` (lower is better, counting only safe recoveries).
2. **Analytical PERT 3-Point RTO Risk (`insights.pert_risk`):** Using stdlib `math.erfc` and configurable phase uncertainty bands (variable phases `[0.85x, 1.35x]`, operational phases `[0.90x, 1.25x]`; labelled as a model assumption), computes expected duration $\mu$, standard deviation $\sigma$, $Z = (\text{RTO} - \mu)/\sigma$, exact breach probability $P(T > \text{RTO}) = \frac{1}{2}\operatorname{erfc}(Z/\sqrt{2})$, and `rto_headroom_s`.
3. **Dependency-Graph CPM Slack and Queue Tracing (`insights.cpm_slack`, `insights.queued_behind`, `insights.dependent_delays`):** Backward-pass `free_float_s`, `total_float_s`, and `on_critical_path` (explicitly scoped to `dependency_graph_only`), plus exact `queued_behind` workload IDs and downstream `dependent_delays`.
4. **Closed-Form Minimal Counterfactual Recourse (`insights.minimal_recourse`):** After Wachter et al. (2017), solves in closed form (verified directly against `schedule.transfer_seconds()`) for exact ceiling `min_bandwidth_mbps_for_nominal_rto` (meets nominal RTO) and `min_bandwidth_mbps_for_rto` (reaches clean `MET` at `(4 * rto_goal_s) // 5`), or proves mathematically when non-transfer phases alone exceed the budget (`solvable_by_bandwidth_alone = False`).
5. **Parallel Comparison and Counterfactual Bottleneck Attribution (`POST /api/v1/compare`):** Executes in parallel via `ThreadPoolExecutor`: 5 strategy baselines (`newest_backup_first`, `criticality_first`, `dependency_first`, `evidence_aware`, `time_first`), 6 single-change reruns (`what_would_help`), NIST SP 800-160 Vol. 2 counterfactual bottleneck attribution (`network_bandwidth` 10x, `concurrency_and_queueing` 32 slots + fair-share, `dependency_serialization` zero-edge graph, plus `dedup_fragmentation_risk` at locality 0.5), and 4 minimum viable recovery missions.
6. **Failure Modes, Guardrails, and Portfolio Readiness:** 9-item recovery failure-mode checklist (`FM01`–`FM09`, adapted from Chiu 2026), 5-guardrail compliance matrix, and `GET /api/v1/readiness` reporting `by_tier` (`tier_1`/`tier_2`/`tier_3`) readiness percentages with 30-day rehearsal staleness.

---

## 5. Controlled Rehearsals and Three-Layer Validation

Isolated rehearsals (`exercises.py`) execute only on sealed synthetic fixtures (`FX-LINUX`, `FX-DB`, `FX-KUBE`) targeting `FX-VAULT` after explicit API approval (`approved: true`). Each rehearsal creates and verifies a real local `restic` snapshot (`init`, `backup`, `snapshots`, `check --read-data`), injects a verifiable fault into a disposable working copy, materializes the sealed fixture in an isolated scratch tree, removes scratch state in a `finally` block, and runs three independent validation layers:

1. **Cryptographic integrity:** Per-file byte counts, SHA-256 digests against the pre-backup oracle, and a single tree-wide SHA-256 **Merkle root** (`manifest_root_sha256`).
2. **Ransomware entropy screen (ShieldFS ACSAC '16 / UNVEIL USENIX Security '16):** $O(1)$-memory 64 KiB chunked streaming byte-level Shannon entropy (`stream_shannon_entropy`) across structured files (`.txt`, `.yaml`, `.yml`, `.json`, `.csv`, `.sql`, `.sqlite`, `.sqlite3`, threshold $\le 6.5$ bits/byte), explicitly skipping intentionally random `.bin` fixtures.
3. **Format-aware semantic validation:** For `FX-DB` (`orders.sqlite3`), verifies `PRAGMA integrity_check == ok`, `PRAGMA foreign_key_check == 0`, exact `customers` and `orders` row counts, and deterministic business-total canary queries (`customer_1_cents`, `total_cents`). Current verified check counts: **30** (`FX-LINUX`), **12** (`FX-DB`), and **12** (`FX-KUBE`).

Rehearsals validate backup checks and recovery verification logic on synthetic artifacts; they do not restore production workloads, and measured rehearsal runtime is always reported separately from modeled incident RTO.

---

## 6. Storage, Caching, Concurrency, and Verification

- **WAL-tuned SQLite (`store.py`, schema v3):** Thread-local connection pool (`check_same_thread=False` with clean shutdown via `Store.close()`), `PRAGMA journal_mode=WAL`, `synchronous=NORMAL`, 32 MiB page cache, 128 MiB mmap I/O, `BEGIN IMMEDIATE` write transactions, 6 secondary and partial unique indexes (including database-enforced single `RUNNING` exercise), `BEFORE INSERT`/`UPDATE` `json_valid` triggers (retroactively enforced on upgraded v2 DBs), and single-query `LEFT JOIN` audit verification covering both `result_json` and `decisions_json` (with backward compatibility for legacy v1/v2 `result_json`-only audit entries). An enterprise multi-replica PostgreSQL 16+ parity DDL is maintained as a design reference at `artifacts/arch/postgres_schema.sql`.
- **Single-flight LRU cache (`cache.py`):** Bounded thread-safe `LRUCache` (`256` plans, `128` comparisons) keyed by `(catalog.version, request_sha256)` with defensive deep copies and per-key lock coalescing. Cache and DB metrics are exposed on `GET /health`.
- **Verification and scale benchmarks:**
  - **160 passed, 1 skipped** in offline Docker (`--network=none`, `RR_REQUIRE_RESTIC=1`), including 300 randomized schedule invariant fuzz plans (`test_hardening.py`) verifying zero slot over-admission, exact phase summation, and DAG ordering across `exclusive_lane` and `fair_share`.
  - **5 GB on-disk fixture (`small_5gb`, 10 GB across v1+v2):** built and rehashed in `27.68 s`; verified in `2.84 s`; streaming entropy screen in `4.62 ms`; cleaned up cleanly.
  - **500-workload enterprise catalog (`datagen` `enterprise`, 3,604 points):** generated in `0.09 s`, loaded in `0.07 s`, scoped plan in `4.7 ms`, parallel compare in `10.9 ms`.

---

## 7. Security Controls, Known Limitations, and Enterprise Integration Path

- **Operating controls:** Non-root container (`10001:10001`), read-only organizer data, app-owned state marker (`.recoverready-owned`), symlink/reparse-point rejection, allowlisted `restic` commands, HTTP origin/JSON/duplicate-key/64 KiB guards, CSP headers, and HTML-escaped reports.
- **Known limitations:** No user authentication or RBAC (loopback-only Field Report); enterprise catalog isolation/immutability/component health are modeled attributes rather than live infrastructure probes; local SQLite audit chain is tamper-evident rather than tamper-proof against a privileged DB writer.
- **Future enterprise integration:** Replace read-only mocks with authenticated read-only adapters for CMDB, backup platforms (Rubrik, Cohesity, NetBackup, AWS Backup), and monitoring using short-TTL cache-aside (30–300 s) with webhook invalidation; deploy multi-replica API pods against PostgreSQL (`artifacts/arch/postgres_schema.sql`); calibrate timing constants against approved non-production DR drills; and anchor audit-chain heads in external immutable log storage.
