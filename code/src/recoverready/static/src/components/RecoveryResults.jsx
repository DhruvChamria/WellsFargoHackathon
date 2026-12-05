import { metLabel, phaseLabels, seconds, statusLabels, timeStamp, workloadAnchor } from "../lib/format";
import { Badge, Stat } from "./Primitives";
import ExerciseEvidence from "./ExerciseEvidence";
import RecoveryPoints from "./RecoveryPoints";
import WorkloadBriefing from "./WorkloadBriefing";

function WorkloadResult({ run, workload, targetName, announce }) {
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
    {workload.actions.length > 0 && <div className="finding"><strong>Next action</strong><p>{workload.actions[0]}</p></div>}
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

export default function RecoveryResults({ run, previous, catalog, bannerRef, announce }) {
  const anyChainAssumed = run.workloads.some(item => item.chain_assumed);
  const targetName = id => catalog.targets.find(entry => entry.id === id)?.name || id || "Unavailable";
  return <>
    <div className="run-header" ref={bannerRef}>
      <div><h3>{run.scenario_name}</h3><p className="muted">{"Incident " + timeStamp(run.incident_time)}</p></div>
      <Badge status={run.aggregate_status} suffix={run.aggregate_status === "MET" && anyChainAssumed ? "(assuming chain complete)" : ""} />
      <dl className="run-metrics">
        <Stat title="Workloads scheduled" value={run.coverage.scheduled + " / " + run.coverage.total} />
        <Stat title="Workloads blocked" value={String(run.coverage.blocked)} />
        <Stat title="Estimate for scheduled work" value={run.coverage.scheduled ? seconds(run.duration_bounds.nominal_s) : "Unavailable"} />
      </dl>
    </div>
    <WorkloadBriefing workloads={run.workloads} />
    {previous?.scenario_id === run.scenario_id && previous.id !== run.id && <p className="comparison">{
      "Previous run " + statusLabels[previous.aggregate_status] + " · " + coverageLabel(previous.coverage) +
      " · estimated " + seconds(previous.duration_bounds.nominal_s) + " for scheduled work. This run " +
      statusLabels[run.aggregate_status] + " · " + coverageLabel(run.coverage) + " · estimated " +
      seconds(run.duration_bounds.nominal_s) + " for scheduled work."
    }</p>}
    {run.schedule.length > 1 && <section className="waves">
      <h4>Recovery order</h4>
      <ol>{run.schedule.map(id => {
        const item = run.workloads.find(entry => entry.workload_id === id);
        return <li key={id}>{item.name + " · wave " + item.wave + " · completes " + seconds(item.completion_s)}</li>;
      })}</ol>
    </section>}
    {run.workloads.map(workload => <WorkloadResult key={workload.workload_id} run={run} workload={workload} targetName={targetName} announce={announce} />)}
    <details className="meta"><summary>Model assumptions</summary>
      {run.warnings.map((warning, index) => <p key={index}>{warning}</p>)}
    </details>
  </>;
}
