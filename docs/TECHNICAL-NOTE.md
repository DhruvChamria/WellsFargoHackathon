# Recovery model and evidence

RecoverReady uses the incident time in the selected scenario as its clock. The organizer archive contains 20 workloads and policies, 1,683 jobs, 1,499 recovery points, 12 dependency edges, four recovery targets, and five incidents. Organizer jobs and recovery points are incremental. The supplied records lack full/log ancestry, so whole-workload materialization requires additional chain evidence. The planner shows this gap using `CHAIN_UNPROVEN`. The separately labeled fixture snapshots are complete versions.

## Added analysis

Point choice follows the gates below. The plan also reports, without changing that choice: alternatives and newer copies that need verification; the single fixable blocker with its forecast; missed backup intervals; residency; sequential and critical-path durations; recovery waves; a nine-item failure-mode checklist; and the five guardrails. Policy settings (selection, queue order, retention boundary, `isolated_copy` meaning, working-space overhead) do change the choice and are printed with each run. See [research coverage](../artifacts/arch/RESEARCH_COVERAGE.md).

## Eligibility and schedule

The planner evaluates the backup job, active policy, cutoff, retention, integrity, clean scan, copy provenance, and source accessibility. Cyber scenarios require a pre-compromise point, an immutable isolated copy, and an immutable isolated target. Destination eligibility also considers route and credential availability, compatible platforms, capacity, validator, and available concurrency. A synthetic overlay supplies modeled platform compatibility and runbook validation assumptions. A replica flag alone supplies no destination-specific location.

The plan ranks verified, clean evidence ahead of eligible points with unknown evidence. Within the same evidence class it selects the newest timestamp with a feasible destination, then breaks ties by earliest validated completion and stable identifiers. It detects dependency cycles, orders affected prerequisites before consumers, and reserves destination capacity for the run. Higher-priority workloads win equal-release ties. A transfer uses one exclusive lane at each endpoint, at the lesser bandwidth. Parallel transfers need disjoint endpoints. Resources use decimal GB and Mbps.

Each job reserves a destination slot from retrieval through validation. Retrieval and validation each take 10 modeled seconds. Processing runs at 100 MB/s. Transfer is the ceiling of bytes × 8 divided by effective Mbps × 1,000,000. Dependency wait ends when its last prerequisite validates. Queue time begins there and ends when the job reserves a slot and transfer interval. For two independent 1 GB jobs on one 100 Mbps transfer lane, the first validates at 110 s. With two destination slots, the second starts at 80 s and finishes at 190 s. An affected 0.5 GB workload that depends on both completes at 255 s.

Estimated loss is the interval between incident and selected point. Nominal completion ends at validation. The upper timing estimate is 125% of nominal, a sensitivity assumption. RPO fails above its goal. RTO is at risk when nominal fits and the upper estimate exceeds its goal. A plan with an unmet timing objective can still be technically eligible for an exercise. An unavailable safe plan has blocked status and an explicit corrective action.

## Controlled replay and impact

The two seed-10 replay datasets retain the six CSV headers and incident JSON schema. Both derive from the organizer archive and replace the Identity Services history with two seeded example jobs. The two variants differ in the `integrity_status` of `RP00733` only. The app validates both through the ordinary catalog loader. The exporter writes the archives and SHA-256 manifests to app-owned state. The report and JSON retain the selected archive hash.

The forecast for `SCN002` with `WL009` alone moves from 7 minutes of estimated point age to 25 minutes when the latest copy fails integrity. Both plans estimate 3,020 seconds to validation. At 100 GB of free host space, the 150 GB workload has a 50 GB deficit. The impact panel names the synthetic action owner and flags possible Mobile Banking sign-in and balance lookup disruption. It reports observed-in-plan dependency blocks separately from potential consumers outside the plan scope.

We repeated the eligible-point comparison across the five organizer incidents on this candidate. The 29 results include repeated workloads and a prerequisite. Strict mode schedules 0 of 29. Forecasting with only the newest point at or before each incident schedules 10 of 29, including six that miss an objective. Searching all eligible points under the same assumption schedules 24 of 29, including 23 that miss an objective. The comparison holds the trust gates, resource model and incidents constant. These counts describe planning coverage under an assumption. See [NIST CSF 2.0](https://csrc.nist.gov/pubs/cswp/29/the-nist-cybersecurity-framework-csf-20/final) for recovery integrity and verification outcomes.

## Rehearsals and evidence

The file exercise deletes a marker in a disposable copy. It materializes the approved sealed fixture in a separate scratch tree and checks the file set, byte counts, and SHA-256 against the pre-backup oracle. The database exercise corrupts a disposable SQLite copy and verifies the failure, then validates the sealed fixture's materialized database with integrity, foreign keys, row counts, and a known customer and total query. The Kubernetes fixture contains a deployment, persistent-volume claim, and versioned payload.

The restic adapter creates and discovers tagged snapshots and checks repository data. Rehearsal output bytes come from the sealed synthetic fixture mirror. Each evidence record carries the snapshot ID, oracle digest, expected and observed checks, and actual fixture runtime. Scheduler estimates and rehearsal measurements report different quantities. The ransomware scenario varies metadata only. The local application exposes neither host paths nor infrastructure restore operations.

## Operating controls

The image runs as a non-root user. The app uses a dedicated state marker, rejects linked paths, reserves one concurrent exercise, and validates approval at the API. Request bodies and override counts are bounded. Cross-origin submissions are rejected. A random password is generated in app-owned state for the local restic repository. The exported evidence omits credentials, private paths, and raw subprocess logs. Restart marks interrupted exercises as failed and retains prior evidence. The console is intended to be run on a local loopback host binding.

Future enterprise evaluation begins with read-only exports for workload inventory, backup chains, capacity and ownership. Validate compatibility assumptions with owners and compare predictions with approved drills before broadening use.
