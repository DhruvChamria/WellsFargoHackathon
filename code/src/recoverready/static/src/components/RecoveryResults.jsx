import { metLabel, phaseLabels, seconds, statusLabels, timeStamp, workloadAnchor } from "../lib/format";
import { recoveryApi } from "../lib/api";
import { RunAnalysis, WorkloadImpact, WorkloadInsights } from "./RecoveryAnalysis";
import { Badge, Stat } from "./Primitives";
import ExerciseEvidence from "./ExerciseEvidence";
import RecoveryPoints from "./RecoveryPoints";
import WorkloadBriefing from "./WorkloadBriefing";

function WorkloadResult({ run, workload, targetName, workloadName, announce }) {
  return <article className="workload" id={workloadAnchor(workload.workload_id)} tabIndex={-1}>
    <div className="workload-title">
      <h4>{workload.name}</h4>
      <Badge status={workload.status} suffix={workload.status === "MET" && workload.chain_assumed ? "(assuming chain complete)" : ""} />
    </div>
    <dl className="stats">
      <Stat title="Estimated data loss" value={seconds(workload.loss_s)}
        detail={"Goal " + seconds(workload.rpo_goal_s) + " · " + metLabel(workload.rpo_status, workload.chain_assumed)} />
      <Stat title="Estimated completion" value={seconds(workload.completion_s)}
        detail={"Goal " + seconds(workload.rto_goal_s) + " · " + metLabel(workload.rto_status, workload.chain_assumed)} />
      <Stat title="Selected recovery point" value={workload.point_id || "Unavailable"}
        detail={workload.point_time ? timeStamp(workload.point_time) : "No approved point and destination"} />
    </dl>
    {workload.target_id && <p className="meta">{"Recovery destination: " + targetName(workload.target_id)}</p>}
    {workload.chain_assumed && <p className="muted">{'⚠ Assumed: this point\'s backup-chain lineage is not evidenced (chain_assumption="assumed_complete"). Switch to strict mode to require proof.'}</p>}
    {workload.evidence_conditional && <p className="muted">⚠ Conditional evidence: integrity or malware-scan status is unknown for this point; it was not mandatory for this scenario, so it is capped at AT RISK.</p>}
    <WorkloadImpact workload={workload} targetName={targetName} workloadName={workloadName} />
    <WorkloadInsights workload={workload} targetName={targetName} workloadName={workloadName} />
    {workload.phases && <details>
      <summary>Timing and capacity</summary>
      <dl className="phase-list">
        {Object.entries(workload.phases).map(([key, value]) => <Stat key={key} title={phaseLabels[key] || key} value={seconds(value)} />)}
      </dl>
      <p className="muted">{"Bottleneck: " + phaseLabels[workload.bottleneck] + ". Upper estimate " + seconds(workload.upper_completion_s) +
        ". Active jobs at destination: " + workload.concurrent_jobs + ". Throughput " + workload.bandwidth_mbps + " Mbps."}</p>
    </details>}
    <RecoveryPoints runId={run.id} workload={workload} targetName={targetName} announce={announce} />
    {workload.exercise_eligible && <ExerciseEvidence runId={run.id} workloadId={workload.workload_id} announce={announce} />}
  </article>;
}

function coverageLabel(coverage) {
  return coverage.blocked > 0 ? coverage.scheduled + " of " + coverage.total + " scheduled · full recovery unavailable"
    : "all " + coverage.total + " scheduled";
}

function sameIds(first = [], second = []) {
  return first.length === second.length && first.every(id => second.includes(id));
}

function RunComparison({ previous, run, targetName }) {
  const sameRequested = sameIds(previous.effective_inputs?.requested, run.effective_inputs?.requested);
  const sameSchedule = sameIds(previous.schedule, run.schedule);
  const crossCatalog = (previous.dataset?.id || "organizer") !== (run.dataset?.id || "organizer");
  return <section className="comparison" aria-label="Compare with previous run">
    <h4>{crossCatalog ? "Cross-catalog replay" : "Compare with previous run"}</h4>
    {crossCatalog && <p>{previous.dataset?.label || "Organizer archive"} → {run.dataset?.label || "Organizer archive"}</p>}
    <p>Previous run {statusLabels[previous.aggregate_status]} · {coverageLabel(previous.coverage)}.
      Current run {statusLabels[run.aggregate_status]} · {coverageLabel(run.coverage)}.</p>
    {!sameRequested && <p>The requested workload scope changed. Full-run timing is only comparable for the same scope.</p>}
    {sameRequested && sameSchedule && run.schedule.length > 0 && <p>
      Nominal completion for the same scheduled workloads · {seconds(previous.duration_bounds.nominal_s)}
      {" → "}{seconds(run.duration_bounds.nominal_s)}
      {previous.duration_bounds.nominal_s === run.duration_bounds.nominal_s && " · Unchanged"}
    </p>}
    {sameRequested && !sameSchedule && <p>Scheduled workload coverage changed. Full-run timing comparison is unavailable.</p>}
    {sameRequested && run.workloads.map(item => {
      const before = previous.workloads.find(entry => entry.workload_id === item.workload_id);
      if (!before) return null;
      const changes = [
        before.point_id !== item.point_id && "Point " + (before.point_id || "Unavailable") + " → " + (item.point_id || "Unavailable"),
        before.loss_s !== item.loss_s && "RPO loss " + seconds(before.loss_s) + " → " + seconds(item.loss_s),
        before.rpo_status !== item.rpo_status && "RPO objective " + metLabel(before.rpo_status, before.chain_assumed) + " → " + metLabel(item.rpo_status, item.chain_assumed),
        before.rto_status !== item.rto_status && "RTO objective " + metLabel(before.rto_status, before.chain_assumed) + " → " + metLabel(item.rto_status, item.chain_assumed),
        before.target_id !== item.target_id && "Destination " + targetName(before.target_id) + " → " + targetName(item.target_id),
      ].filter(Boolean);
      return changes.length > 0 && <p key={item.workload_id}>{item.name} · {changes.join(" · ")}</p>;
    })}
  </section>;
}

export default function RecoveryResults({ run, previous, catalog, bannerRef, announce }) {
  const anyChainAssumed = run.workloads.some(item => item.chain_assumed);
  const targetName = id => catalog.targets.find(entry => entry.id === id)?.name || id || "Unavailable";
  const workloadName = id => run.workloads.find(entry => entry.workload_id === id)?.name ||
    catalog.workloads.find(entry => entry.id === id)?.name || id;
  return <>
    <div className="run-header" ref={bannerRef}>
      <div><h3>{run.scenario_name}</h3><p className="muted">{"Incident " + timeStamp(run.incident_time)}</p>
        {run.dataset && <p className="meta catalog-hash">{run.dataset.label} · SHA-256 {run.dataset.archive_sha256}</p>}
      </div>
      <Badge status={run.aggregate_status} suffix={run.aggregate_status === "MET" && anyChainAssumed ? "(assuming chain complete)" : ""} />
      <dl className="run-metrics">
        <Stat title="Workloads scheduled" value={run.coverage.scheduled + " / " + run.coverage.total} />
        <Stat title="Workloads blocked" value={String(run.coverage.blocked)} />
        <Stat title="Estimate for scheduled work" value={seconds(run.duration_bounds.nominal_s)}
          detail={run.coverage.scheduled > 0 ? "Upper estimate " + seconds(run.duration_bounds.upper_s) : undefined} />
      </dl>
    </div>
    <WorkloadBriefing workloads={run.workloads} />
    {run.coverage.blocked > 0 && <p className="comparison">{coverageLabel(run.coverage)}.</p>}
    {previous?.scenario_id === run.scenario_id && previous.id !== run.id &&
      <RunComparison previous={previous} run={run} targetName={targetName} />}
    <RunAnalysis analysis={run.analysis} workloadName={workloadName} />
    <p className="meta"><a href={recoveryApi.runbookUrl(run.id)} download={"recoverready-" + run.id + "-runbook.json"}>
      Download ordered runbook (JSON)
    </a></p>
    {run.schedule.length > 0 && <section className="waves">
      <h4>Recovery order</h4>
      <ol>{run.schedule.map(id => {
        const item = run.workloads.find(entry => entry.workload_id === id);
        return <li key={id}>{item.name + " · wave " + item.wave + " · completes " + seconds(item.completion_s)}</li>;
      })}</ol>
    </section>}
    {run.workloads.map(workload => <WorkloadResult key={workload.workload_id} run={run} workload={workload} targetName={targetName} workloadName={workloadName} announce={announce} />)}
    <details className="meta"><summary>Model assumptions</summary>
      {run.warnings.map((warning, index) => <p key={index}>{warning}</p>)}
    </details>
  </>;
}
