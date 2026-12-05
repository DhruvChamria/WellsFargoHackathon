import { phaseLabels, seconds, statusLabels, textFor, timeStamp } from "../lib/format";

const words = value => value?.toLowerCase().replaceAll("_", " ");
const gb = bytes => (bytes / 1e9).toLocaleString(undefined, { maximumFractionDigits: 3 });
const offset = value => (value < 0 ? "−" : "+") + seconds(Math.abs(value));

export function WorkloadImpact({ workload, targetName, workloadName }) {
  const impact = workload.impact;
  const action = impact?.next_action || workload.actions[0];
  if (!action && !workload.host_shortfalls?.length) return null;
  return <section className="finding" aria-label="Impact and next action">
    <strong>Impact and next action</strong>
    {action && <p>{action}</p>}
    {impact && <>
      <p className="muted">Action owner · {impact.owner_role}</p>
      {impact.rto_overrun_s != null && <p className="muted">Nominal RTO overrun · {seconds(impact.rto_overrun_s)}
        {impact.sensitivity_overrun_s > 0 && " · Upper estimate overrun " + seconds(impact.sensitivity_overrun_s)}</p>}
      {workload.bottleneck && <p className="muted">Dominant delay · {phaseLabels[workload.bottleneck]}</p>}
      {impact.blocked_in_run?.length > 0 && <p>Blocked dependents · {impact.blocked_in_run.map(workloadName).join(", ")}</p>}
      {impact.potential_downstream?.length > 0 && <p>Potential downstream impact · {impact.potential_downstream.map(workloadName).join(", ")}</p>}
      {impact.customer_journey && <p>Customer action at risk · {impact.customer_journey}</p>}
    </>}
    {workload.host_shortfalls?.map(host => <p key={host.target_id}>
      {targetName(host.target_id)} · {gb(host.required_bytes)} GB required · {gb(host.available_bytes)} GB free before reservations
      · {gb(host.reserved_bytes)} GB reserved · <strong>{gb(host.shortfall_bytes)} GB short</strong>
    </p>)}
  </section>;
}

export function WorkloadInsights({ workload, targetName, workloadName }) {
  const info = workload.insights;
  if (!info) return null;
  const latest = info.baseline_newest_first;
  const fallback = info.single_blocker;
  const deadline = info.business_deadline;
  const risk = info.pert_risk;
  const slack = info.cpm_slack;
  const drift = info.drift;
  const watermark = info.transaction_watermark;
  const rows = [
    ["Before restore", info.gates?.before_restore === "PASSED" ? "Point passed the trust checks" : info.gates && "Blocked"],
    ["After restore", info.validation_profile?.length ? "Still to perform: " + info.validation_profile.join(", ") : null],
    ["Protection method", info.protectability && info.protectability.method + ". Also needs " + info.protectability.also_needs],
    ["If only the listed point bytes move", info.volumes?.estimate_if_only_point_bytes_move_s != null &&
      seconds(info.volumes.estimate_if_only_point_bytes_move_s) + ". " + info.volumes.note],
    ["Backup schedule", drift && (drift.state === "UNKNOWN" ? drift.reason : (drift.state === "DRIFT"
      ? drift.missed_intervals + " interval(s) missed" : "On schedule") + " · last success " + drift.hours_since_last_success +
      " h before the incident · policy every " + drift.interval_hours + " h" + (drift.schedule_can_meet_rpo ? "" : " · cannot meet RPO"))],
    ["Exact point-in-time recovery", info.point_in_time && words(info.point_in_time.exact_point_in_time) + ". " +
      info.point_in_time.reason + (info.point_in_time.warning ? " " + info.point_in_time.warning : "")],
    ["Delay propagated to dependents", info.dependent_delays?.length > 0 && info.dependent_delays.map(item =>
      item.name + (item.dependency_wait_s == null ? " · " + statusLabels[item.status]
        : " · waits " + seconds(item.dependency_wait_s) + ", completes " + seconds(item.completion_s))).join("; ")],
    ["Degraded components on the route", info.degraded_components?.length > 0 && info.degraded_components.map(item =>
      item.component_id + " " + item.type + " on " + targetName(item.target_id)).join(", ")],
    ["Transaction watermark", watermark && watermark.posted + " posted · " + watermark.failed + " failed · " +
      watermark.duplicate_idempotency_keys + " duplicate keys · latest " + timeStamp(watermark.latest_posted_at)],
    ["Modeled RTO breach risk", risk && Math.round(risk.rto_breach_probability * 1000) / 10 + "% · expected " +
      seconds(Math.round(risk.expected_s)) + " · RTO headroom " + offset(risk.rto_headroom_s)],
    ["Critical-path slack", slack && (slack.on_critical_path ? "On critical path" : "Total float " + seconds(slack.total_float_s)) +
      " · free float " + seconds(slack.free_float_s)],
    ["Smallest modeled change", info.minimal_recourse?.summary],
    ["Queued behind", info.queued_behind?.length > 0 && info.queued_behind.map(workloadName).join(", ")],
    ["Recovery point time", info.watermark_basis],
    ...Object.entries(info.sources || {}).map(([key, label]) => ["Source · " + words(key), label]),
    ...(info.guardrails || []).map(item => ["Guardrail · " + item.name, words(item.result)]),
  ];
  return <>
    {latest && <p className="backup-choice"><strong>Newest backup {latest.point_id}</strong> · {
      latest.passes_trust_checks ? "Passes trust checks" : latest.reasons.map(textFor).join(", ")}
      {latest.extra_rpo_cost_s > 0 && <> · <strong>Extra RPO cost of skipping this copy · {seconds(latest.extra_rpo_cost_s)}</strong></>}
    </p>}
    {fallback && <p>Only blocker · {textFor(fallback.code)}. If resolved, {fallback.point_id} to {targetName(fallback.target_id)}
      {fallback.estimate_if_fixed_s == null ? "." : " is forecast at " + seconds(fallback.estimate_if_fixed_s) + " before queueing."}</p>}
    {info.residency_warning && <p className="muted">{info.residency_warning}</p>}
    {info.unlocated_replicas && <p className="muted">{info.unlocated_replicas.points} point(s) · {info.unlocated_replicas.note}</p>}
    {info.size_anomaly && <p className="muted">Backup size is {info.size_anomaly.ratio_to_median}× this workload’s median. {info.size_anomaly.note}</p>}
    {deadline && <p>Business deadline {deadline.minutes} min · {deadline.met == null ? "Unavailable while blocked" :
      deadline.met ? "Met in forecast" : "Missed in forecast"}</p>}
    {info.business_readiness && <p>{info.business_readiness}</p>}
    {info.assumed_replica && <p className="muted">{info.assumed_replica}</p>}
    {info.explanation && <p>{info.explanation}</p>}
    <details>
      <summary>Recovery checks and alternatives</summary>
      <dl className="review-facts">{rows.filter(([, value]) => value).map(([label, value], index) => <div key={index}>
        <dt>{label}</dt><dd>{value}</dd>
      </div>)}</dl>
      {info.alternatives?.map(item => <p key={item.point_id + item.target_id}>Alternative {item.point_id} at {targetName(item.target_id)}
        {item.same_watermark && " · Same watermark"} · data loss {seconds(item.loss_s)} · completion {seconds(item.completion_s)}
        {item.rto_delta_s != null && " (" + offset(item.rto_delta_s) + " RTO)"}</p>)}
      {info.requires_verification?.map(item => <p key={item.point_id}>Newer copy {item.point_id} needs verification · {item.reasons.map(textFor).join(", ")}</p>)}
    </details>
  </>;
}

export function RunAnalysis({ analysis, workloadName }) {
  if (!analysis) return null;
  const { measures, baseline_newest_first: baseline, timing, resilience_curve: resilience } = analysis;
  const gaps = analysis.policy_gaps?.workloads_whose_schedule_cannot_meet_rpo || [];
  return <details className="comparison">
    <summary>Planning analysis</summary>
    {measures && <p>{measures.scheduled} of {measures.workloads} scheduled · RPO met {measures.rpo_met}
      · RTO met {measures.rto_met} · both met {measures.both_met}</p>}
    {baseline && <p>Newest copy failed a trust or access check for {baseline.newest_point_fails_trust_checks} of {baseline.compared} comparable workloads.</p>}
    {timing && <p>Sequential estimate {seconds(timing.sequential_s)} · critical path {seconds(timing.critical_path_s)}. {timing.note}
      {timing.critical_path_workloads?.length > 0 && " " + timing.critical_path_workloads.map(workloadName).join(" → ")}</p>}
    {resilience && <p>Modeled resilience loss {seconds(Math.round(resilience.resilience_loss_s))}
      · index {resilience.resilience_index.toFixed(3)} · availability {Math.round(resilience.final_availability * 100)}%
      {resilience.time_to_tier1_complete_s != null && " · Tier-1 complete " + seconds(resilience.time_to_tier1_complete_s)}
      {" "}(tier weights 3/2/1)</p>}
    {gaps.length > 0 && <p>Backup schedule cannot meet RPO · {gaps.map(workloadName).join(", ")}</p>}
    {analysis.failure_modes?.length > 0 && <details>
      <summary>Recovery failure-mode checklist</summary>
      <ul>{analysis.failure_modes.map(mode => <li key={mode.id}>{mode.id} {mode.name} · {words(mode.coverage)} · {mode.finding}</li>)}</ul>
    </details>}
    {analysis.reproducibility?.input_digest && <p className="muted catalog-hash">Input digest · {analysis.reproducibility.input_digest}</p>}
  </details>;
}
