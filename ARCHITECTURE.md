# RecoverReady (UC02, Team T10): architecture

RecoverReady is a Data Protection and Recovery **Simulator**. It answers: *if this system fails now, can it be recovered safely, from where, and how quickly?* It runs on synthetic data, connects to no production system and performs no actual restore.

This document describes the submission candidate. Each run retains the source dataset, model assumptions and any local rehearsal evidence.

## 1. Idea: three separate proofs

A successful backup job proves that a copy was written. Recovery readiness needs more, and the simulator keeps each part visible.

| Proof | Question | Provided by |
|---|---|---|
| Point trust | Is this copy safe to use for *this* incident? | Trust gate, with a reason for every rejected copy |
| Route feasibility | Is there an allowed destination with room, reachable, in a workable order? | Target gate, dependency graph, scheduler |
| Validation | Does recovered data pass its checks? | Controlled rehearsals on synthetic fixtures |

Every decision is made by deterministic Python. No AI model is called anywhere in the decision path.

## 2. System architecture

One container: Python 3.12, FastAPI, a static HTML/CSS/JavaScript dashboard with no build step, SQLite, and restic from the Debian package repository. No external network is needed at run time.

![Software architecture: dashboard and API, decision engine, data adapter, store and rehearsal layer in one container](artifacts/arch/architecture.svg)

| Module (`code/src/recoverready/`) | Responsibility |
|---|---|
| `catalog.py`, `data/overlay-v1.json` | Reads the organiser archive without editing it; adds synthetic assumptions (target platforms, fixture workloads, extra scenarios); versions the catalog by hash |
| `replay_catalogs.py` | Derives two deterministic archives with the organizer schema and per-member SHA-256 manifests |
| `engine.py` | Trust gate, target gate, point selection, coverage, host shortfall and business impact |
| `schedule.py` | Slot, capacity and transfer-lane calendar; time breakdown; cycle detection |
| `models.py` | Strict request and response contracts |
| `app.py` | API, request guard, idempotency, saved-run compatibility |
| `store.py` | SQLite store for runs, per-point decisions and rehearsal evidence |
| `fixtures.py`, `exercises.py`, `backup.py`, `protection.py`, `cli.py` | Seeded generator, rehearsals, restic wrapper, Gold and Silver protection windows |
| `reports.py` | Management summary and engineering appendix |
| `insights.py` | Explains a plan: drift, alternatives, residency, single blocker, failure-mode checklist, recovery measures |
| `comparison.py` | Weaker-strategy baselines, minimum viable missions, what-would-help reruns |
| `readiness.py` | Portfolio readiness between incidents and rehearsal age |
| `drills.py` | Seeded in-memory exercises for failures the organiser data cannot express |
| `integrations.py` | Read-only mock CMDB, backup platform, monitoring and tickets; ordered runbook |

Every research idea, with its status and the reason for anything left out, is listed in [research coverage](artifacts/arch/RESEARCH_COVERAGE.md).

## 3. Modelled topology

![Sites, recovery targets and constraints](artifacts/arch/topology.svg)

The organiser data has 20 workloads on 12 platforms, 1,683 backup jobs, 1,499 recovery points, 12 dependencies, 4 targets and 5 scenarios. The synthetic overlay adds four small fixture workloads, an isolated model target `FX-VAULT`, and ten scenarios: deletion, database corruption, Kubernetes loss, capacity shortage, ransomware and an unavailable component on fixtures; identity outage, key-service outage, an injected dependency cycle and large-scale concurrent recovery on the organiser workloads.

## 4. Decision pipeline

1. **Request:** allowlisted dataset, scenario, optional workload subset, what-if overrides and chain setting.
2. **Dependencies:** prerequisites that are affected or unavailable are included. A cycle member is reported with its path; dependents are blocked.
3. **Trust gate, per recovery point.** Rejects: withdrawn; policy disabled; job not successful; dated after the incident; older than retention; failed integrity; suspicious scan; taken at or after a known compromise or corruption time; missing required immutability or isolation; unproven backup chain (strict mode); source unavailable. Unknown integrity or scan results are rejected when the scenario requires that evidence.
4. **Target gate:** enabled, site, type, platform, isolation, network, credentials, DNS, host, compute, storage, image registry, repository space, host space, slots, bandwidth, validator, immutability. Space is counted cumulatively across the plan. When nothing qualifies, the candidate with the fewest conditions left to fix is reported first.
5. **Selection, security first:** a verified and clean copy ranks ahead of a newer copy with unknown evidence; then the newest; then the earliest finish.
6. **Time:** dependency wait + queue + retrieval + transfer + processing + validation. Transfer uses the full logical size at the lower of source and target bandwidth. Each endpoint carries one transfer at a time.
7. **Verdict:** `MET`, `AT_RISK`, `FAILED` (an objective is missed) or `BLOCKED`. Unknown evidence caps a result at `AT_RISK`. A result within the objective but over it at 125% of the estimate is `AT_RISK`.
8. **Coverage:** scheduled, blocked and total workloads are reported. Durations describe scheduled work only.

### Modelling assumptions

| Assumption | Value |
|---|---|
| Retrieval, validation | 10 s each |
| Restore processing rate | 100 MB/s |
| Upper sensitivity | 125% of the estimate |
| Transfer lanes | One per endpoint |

These are chosen for the simulation. They are not measurements and do not come from the organiser data or a paper. Every run lists them.

**Backup chain.** All 1,499 organizer points are labelled incremental and no full-backup lineage is supplied. The console opens in `strict` mode and rejects them. The API preserves its existing `assumed_complete` default for compatible callers. Forecast verdicts label the assumption in the console and report.

**Audit replay.** The two generated catalogs share the same workloads, jobs, targets and incident configuration. One integrity cell changes between them. Run records keep their dataset label, version and archive digest. Reports render the persisted decisions. The browser compares duration only when the scheduled workload IDs match. It shows incomplete coverage when a workload is blocked.

## 5. API

| Method and path | Purpose |
|---|---|
| `GET /health` | Readiness, store and restic availability |
| `GET /api/v1/catalog`, `GET /api/v1/catalog/workloads/{id}/points` | Inventory |
| `POST /api/v1/runs`, `GET /api/v1/runs/{id}` | Create and read a recovery plan |
| `POST /api/v1/compare` | Strategies, missions and what-would-help for the same inputs |
| `GET /api/v1/readiness` | Portfolio readiness |
| `GET /api/v1/drills`, `POST /api/v1/drills/{name}` | Seeded failure exercises |
| `GET /api/v1/runs/{id}/runbook` | Ordered steps and reintegration gates |
| `GET /api/v1/audit/verify` | Check the evidence chain |
| `GET /api/v1/mock/...` | Mock CMDB, backup platform, monitoring, tickets |
| `GET /api/v1/runs/{id}/workloads/{workload_id}/decisions` | Every candidate point and destination with reasons (paginated) |
| `GET /api/v1/runs/{id}/report` | HTML evidence report |
| `POST /api/v1/exercises`, `GET /api/v1/exercises/{id}`, `.../evidence` | Run and read a rehearsal |

What-if overrides: workload RPO, RTO, priority and availability; target capacity, bandwidth, slots, retrieval time, network, credentials and components; corruption, deletion and compromise times; key and third-party services; added dependency edges; business deadlines; withdrawal of a recovery point. Policy choices: selection, queue order, retention boundary, meaning of `isolated_copy`, working-space overhead.

## 6. Security and safe simulation

Enforced in code:

- Organiser data is read only. There is no production connector.
- restic is limited to `init`, `backup`, `snapshots` and `check`. There is no restore operation.
- A rehearsal needs explicit approval, the isolated model target and an unchanged catalog.
- Requests: unknown fields and non-finite numbers rejected; cross-origin posts refused; JSON only; 64 KiB body limit; duplicate keys rejected.
- Responses carry a content security policy and related headers; report content is HTML-escaped; the dashboard inserts no raw HTML.
- The container runs as a non-root user with a health check.
- Compose exposes the service on loopback. The organizer dataset with its fixture overlay is the only dataset eligible for local rehearsals.

Limits of these controls: the API has **no authentication**; the approval flag records intent and is not access control; isolation and immutability are modelled attributes, not demonstrated infrastructure.

## 7. Real and simulated

| Real | Simulated |
|---|---|
| Reading the organiser data; planning, ranking and scheduling | Integration with a backup product's estate; recovery of the 20 organiser workloads; all full-size timings |
| A restic snapshot and `check --read-data` on local synthetic files | The recovery itself |

**Rehearsals do not restore from the backup.** The recovered files are rebuilt from the sealed synthetic fixture and then validated, alongside the separate restic snapshot and repository check. A passing rehearsal shows the validators work on that fixture; it does not show that a backup can be restored. The measured rehearsal time is separate from the estimated recovery time.

## 8. Observed behaviour

| Case | Result |
|---|---|
| Identity Services (`WL009`), data-centre failure, alone | Point `RP00733`, 3,020 s, `AT_RISK`, chain assumed |
| Same, bandwidth reduced from 800 to 100 Mbps | 3,020 s becomes 13,520 s, `AT_RISK` becomes `FAILED` |
| Core Banking (`WL001`), database corruption, then withdraw the incident-time copy | Data loss moves from 0 s to 86,400 s |
| Organiser scenarios, default settings | 29 workload results: 1 `MET`, 23 `FAILED`, 5 `BLOCKED` |
| Rehearsals: file server, database, Kubernetes service | All pass (29, 11 and 11 checks) |

Most organiser results miss their objectives because affected workloads queue on shared links. For example, `WL009` takes 3,020 s alone and 8,020 s within the full data-centre scenario.

**Why search older copies.** In an in-memory comparison on the five organiser scenarios, considering only each workload's newest copy scheduled 10 of 29 results; searching all eligible copies scheduled 24. This is a planner experiment, not a feature of the dashboard, and it assumes complete chains.

**Suggested demonstration.** Start in `strict` mode to show that chain evidence is missing, switch to `assumed_complete` and point out the assumption label, then change one input and show the result and its reasons change.

## 9. Known limitations

| Area | Limitation |
|---|---|
| Restore | Nothing is restored from a backup; after-restore validation of organiser workloads is never run |
| Components | DNS, host, compute, storage and registry states are inputs, not probes |
| Links | One transfer at a time per endpoint; no fair sharing of bandwidth |
| Copies | The data does not locate replicas; the vault-replica reading is an explicit assumption |
| Exercises | The extra failure exercises run on in-memory synthetic data |
| Data | The generator does not yet emit the extension files (copies, hosts, chains, transactions) |
| Evidence | The audit chain detects changes but a database writer could rebuild it |
| Access | No authentication; use on loopback only |
| Compatibility | Retrying an old request with its original idempotency key can return 409 after the request format changes |

Large generator profiles (`small`, 1 GB per version; `medium`, 20 GB per version, two versions) are command-line options with substantial disk needs. Tests and demonstrations use `tiny`.

## 10. Path to production

Read-only adapters for the CMDB, backup platforms and monitoring; real restore tests in isolated environments with byte-level and application checks; authentication and roles; named component and application-journey checks; rates calibrated from measured drills; richer scheduling if greedy ordering proves inadequate.

## 11. Run and verify

```bash
docker compose up --build            # then open http://localhost:8080
docker build -t recoverready .
docker run --rm --network=none recoverready python -m pytest -q
```

The build needs network access for the base image and packages. Tests run without network.
