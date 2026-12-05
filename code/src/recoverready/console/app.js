"use strict";

const field = id => document.getElementById(id);
const api = "/api/v1";
const state = {catalog: null, run: null, scenario: null};
const statusLabels = {MET:"Met", AT_RISK:"At risk", FAILED:"Failed", BLOCKED:"Blocked", PASSED:"Passed", RUNNING:"Running"};
const phaseLabels = {dependency_wait:"Dependency wait", queue:"Queue", retrieval:"Retrieval", transfer:"Transfer", processing:"Recovery processing", validation:"Validation"};
const reasonLabels = {
  CHAIN_UNPROVEN:"Full backup ancestry is unverified",
  INTEGRITY_FAILED:"Integrity check failed",
  INTEGRITY_UNKNOWN:"Integrity is unverified",
  SCAN_SUSPICIOUS:"Scan flagged the copy",
  SCAN_UNKNOWN:"Clean scan evidence is missing",
  AFTER_COMPROMISE:"Point falls inside the compromise window",
  IMMUTABILITY_REQUIRED:"An approved immutable copy is required",
  COPY_ISOLATION_REQUIRED:"Confirmed isolated copy required",
  NO_AVAILABLE_SOURCE:"Source is unavailable",
  CAPACITY_SHORT:"Insufficient available capacity",
  HOST_CAPACITY_SHORT:"Destination host has insufficient free space",
  DEPENDENCY_CYCLE:"Dependency cycle",
  DEPENDENCY_BLOCKED:"Prerequisite blocked",
  TARGET_DISABLED:"Target is disabled",
  TYPE_MISMATCH:"Incompatible destination type",
  PLATFORM_MISMATCH:"Incompatible workload platform",
  SITE_OUTAGE:"Destination is affected by the incident",
  NO_SLOT:"No recovery slot",
  NO_BANDWIDTH:"No available bandwidth",
  RPO_EXCEEDED:"Data loss exceeds the objective",
  RTO_EXCEEDED:"Completion exceeds the objective",
  RTO_MARGIN:"Timing sensitivity crosses the objective",
  SOURCE_SITE_OUTAGE:"Backup copy is at a failed site or repository",
  SOURCE_DISABLED:"Backup repository is disabled",
  SOURCE_NETWORK_DOWN:"No network route to the backup repository",
  SOURCE_CREDENTIAL_UNAVAILABLE:"No credential for the backup repository",
  SOURCE_NO_BANDWIDTH:"No bandwidth from the backup repository",
  SOURCE_STORAGE_UNAVAILABLE:"Backup repository storage is unavailable",
  KEY_SERVICE_UNAVAILABLE:"Key service is down: the copy cannot be decrypted",
  AFTER_CORRUPTION:"Point was taken after corruption began",
  AFTER_DELETION:"Point was taken after the deletion",
  NETWORK_DOWN:"No network route to the destination",
  CREDENTIAL_UNAVAILABLE:"Destination credential is unavailable",
  DNS_UNAVAILABLE:"Destination DNS is unavailable",
  HOST_UNREACHABLE:"Destination host is unreachable",
  COMPUTE_UNAVAILABLE:"Cluster or compute is unavailable",
  STORAGE_UNAVAILABLE:"Destination storage is unavailable",
  IMAGE_REGISTRY_UNAVAILABLE:"Image registry is unavailable"
};

function element(tag, label = "", className = "") {
  const result = document.createElement(tag);
  if (label !== "") result.textContent = label;
  if (className) result.className = className;
  return result;
}

function textFor(reason) {
  return reasonLabels[reason] || reason.toLowerCase().replaceAll("_", " ");
}

function idempotencyKey() {
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), x => x.toString(16).padStart(2, "0")).join("");
}

async function request(url, payload) {
  const options = payload === undefined ? {} : {
    method:"POST",
    headers:{"Content-Type":"application/json", "Idempotency-Key":idempotencyKey()},
    body:JSON.stringify(payload)
  };
  const response = await fetch(url, options);
  const result = await response.json();
  if (!response.ok) throw new Error(result.message || "The request could not be completed.");
  return result;
}

async function showSavedExercise(panel, runId, workloadId) {
  try {
    const prior = await request(api + "/runs/" + runId + "/exercises");
    const match = prior.findLast(item => item.workload_id === workloadId && item.status !== "RUNNING");
    if (match && !panel.hasChildNodes()) {
      const evidence = await request(match.evidence_url);
      if (!panel.hasChildNodes()) renderEvidence(panel, match, evidence);
    }
  } catch {
    // A run remains usable when saved exercise lookup is unavailable.
  }
}

function workloadName(id) {
  return state.catalog.workloads.find(entry => entry.id === id)?.name || id;
}

function targetName(id) {
  return state.catalog.targets.find(entry => entry.id === id)?.name || id || "Unavailable";
}

function seconds(value) {
  if (value === null || value === undefined) return "Unavailable";
  if (value < 60) return value + " s";
  if (value < 3600) return Math.floor(value / 60) + " min" + (value % 60 ? " " + value % 60 + " s" : "");
  return (value / 3600).toLocaleString(undefined, {maximumFractionDigits:1}) + " h";
}

function badge(status, suffix) {
  return element("span", (statusLabels[status] || "Unavailable") + (suffix ? " " + suffix : ""), "pill " + (status || ""));
}

// A MET verdict that only holds because the backup chain is assumed (not proven) complete must
// never read as a plain, unconditional MET -- state the assumption in the headline itself.
function metLabel(status, chainAssumed) {
  const label = statusLabels[status] || "Unavailable";
  return status === "MET" && chainAssumed ? label + " (assuming chain complete)" : label;
}

function timeStamp(value) {
  return value ? value.replace("T", " ").replace(/Z|\+00:00$/, " UTC") : "Unavailable";
}

function fillSelect(control, options, first) {
  control.replaceChildren();
  if (first) control.append(new Option(first, ""));
  for (const [id, label] of options) control.append(new Option(label, id));
}

async function updatePointChoices() {
  const selected = field("goal-workload").value;
  const options = field("withdraw");
  const previous = options.value;
  const dataset = state.catalog.dataset.id;
  fillSelect(options, [], "Keep all candidate points");
  if (!selected) return;
  try {
    const page = await request(api + "/catalog/workloads/" + encodeURIComponent(selected) +
      "/points?limit=200&dataset_id=" + encodeURIComponent(dataset));
    if (field("goal-workload").value !== selected || state.catalog.dataset.id !== dataset) return;
    fillSelect(options, page.items.map(point => [point.id, point.id + " · " + timeStamp(point.created)]),
      "Keep all candidate points");
    if (page.items.some(point => point.id === previous)) options.value = previous;
  } catch (error) {
    announce(error.message);
  }
}

const componentChecks = [
  ["dns-off", "dns_available"], ["host-off", "host_reachable"], ["compute-off", "compute_available"],
  ["storage-off", "storage_available"], ["registry-off", "image_registry_available"]
];

function setScenario(id) {
  const active = state.catalog.scenarios.find(item => item.id === id);
  if (!active) return;
  state.scenario = active;
  field("scenario-description").textContent = active.description;
  field("incident-time").textContent = timeStamp(active.incident);
  const options = field("workload-options");
  options.replaceChildren();
  for (const key of active.affected) {
    const checkbox = element("input");
    checkbox.type = "checkbox";
    checkbox.name = "affected";
    checkbox.value = key;
    checkbox.checked = true;
    const label = element("label", "", "checkline");
    label.append(checkbox, document.createTextNode(workloadName(key)));
    options.append(label);
  }
  const fixture = active.id.startsWith("FX-");
  const openTargets = state.catalog.targets.filter(item => item.id.startsWith("FX-") === fixture);
  fillSelect(field("target"), openTargets.map(item => [item.id, item.name]));
  field("target").value = fixture ? "FX-VAULT" : openTargets[0]?.id || "";
  fillSelect(field("goal-workload"), state.catalog.workloads.filter(item => item.id.startsWith("FX-") === fixture)
    .map(item => [item.id, item.name]));
  field("goal-workload").value = active.affected[0];
  for (const key of ["capacity", "host-capacity", "bandwidth", "slots", "rpo", "rto", "priority", "availability",
    "corruption-time", "deletion-time", "compromise-time", "deadline"]) field(key).value = "";
  for (const key of ["network-off", "credentials-off", "key-off", "third-party-off", ...componentChecks.map(item => item[0])]) {
    field(key).checked = false;
  }
  updatePointChoices();
}

function announce(message) {
  field("announcement").textContent = message;
}

function getOverrides() {
  const keys = {};
  const targetChanges = {};
  const workloadChanges = {};
  for (const [id, key] of [
    ["capacity", "available_gb"], ["host-capacity", "host_available_gb"],
    ["bandwidth", "bandwidth_mbps"], ["slots", "slots"]
  ]) {
    if (field(id).value !== "") targetChanges[key] = field(id).valueAsNumber;
  }
  if (field("network-off").checked) targetChanges.network_available = false;
  if (field("credentials-off").checked) targetChanges.credential_available = false;
  for (const [id, key] of componentChecks) if (field(id).checked) targetChanges[key] = false;
  const incident = {};
  for (const [id, key] of [["corruption-time","corruption_time"], ["deletion-time","deletion_time"],
    ["compromise-time","compromise_time"]]) {
    if (field(id).value.trim()) incident[key] = field(id).value.trim();
  }
  if (Object.keys(incident).length) keys.incident = incident;
  const services = {};
  if (field("key-off").checked) services.key_service = false;
  if (field("third-party-off").checked) services.third_party = false;
  if (Object.keys(services).length) keys.services = services;
  if (field("deadline").value !== "") keys.deadlines = {[field("goal-workload").value]:field("deadline").valueAsNumber};
  for (const [id, key] of [["rpo","rpo_minutes"], ["rto","rto_minutes"], ["priority","priority"]]) {
    if (field(id).value !== "") workloadChanges[key] = field(id).valueAsNumber;
  }
  if (field("availability").value) workloadChanges.availability = field("availability").value;
  if (Object.keys(targetChanges).length) keys.targets = {[field("target").value]:targetChanges};
  if (Object.keys(workloadChanges).length) keys.workloads = {[field("goal-workload").value]:workloadChanges};
  if (field("withdraw").value) keys.points = {[field("withdraw").value]:false};
  return keys;
}

function getPolicy() {
  return {
    selection: field("selection").value, ordering: field("ordering").value, retention_boundary: field("retention-boundary").value,
    isolated_copy: field("isolated-meaning").value, replicated_copy: field("replicated-meaning").value,
    staging_overhead: (field("overhead").valueAsNumber || 0) / 100,
    bandwidth_sharing: field("bandwidth-sharing").value,
    restore_locality_factor: Number(field("restore-locality").value) || 1.0
  };
}

function table(labels, captionText) {
  const wrapper = element("div", "", "table-scroll");
  const node = element("table");
  const head = element("thead");
  const row = element("tr");
  const body = element("tbody");
  for (const label of labels) {
    const header = element("th", label);
    header.scope = "col";
    row.append(header);
  }
  head.append(row);
  node.append(element("caption", captionText), head, body);
  wrapper.append(node);
  return [wrapper, body];
}

function rowFor(body, values) {
  const row = element("tr");
  for (const value of values) row.append(element("td", String(value)));
  body.append(row);
}

function recoveryPoints(run, workload) {
  const detail = element("details");
  detail.append(element("summary", "Recovery point decisions (" + workload.decision_count + ")"));
  const [wrapper, rows] = table(["Recovery point", "Source", "Point decision", "Destination checks"], "Candidate evidence");
  const show = decisions => {
    for (const point of decisions) rowFor(rows, [
      point.point_id + " · " + timeStamp(point.created),
      targetName(point.source_id),
      (point.state ? point.state.replaceAll("_", " ") + " · " : "") +
        (point.reasons.map(textFor).join(". ") || "Approved by trust rules"),
      point.targets.map(item => targetName(item.target_id) + (item.reasons.length ?
        " — " + item.reasons.map(textFor).join(", ") : " — eligible")).join(". ") || "Unavailable"
    ]);
  };
  show(workload.decisions);
  detail.append(wrapper);
  if (!workload.decision_count) detail.append(element("p", "No candidate passed to evaluation.", "muted"));
  if (workload.failed_jobs.length) {
    const failed = element("details");
    failed.append(element("summary", "Recent incomplete backup jobs"));
    const [failTable, failRows] = table(["Job", "Status", "End time (UTC)", "Error code"], "Job history");
    for (const item of workload.failed_jobs) rowFor(failRows, [
      item.job_id, item.status, timeStamp(item.ended), item.error_code || "Unavailable"
    ]);
    failed.append(failTable);
    detail.append(failed);
  }
  let offset = workload.decisions.length;
  if (workload.decision_count > offset) {
    const more = element("button", "Show more points", "button secondary");
    more.type = "button";
    more.addEventListener("click", async () => {
      more.disabled = true;
      try {
        const page = await request(api + "/runs/" + run.id + "/workloads/" + workload.workload_id +
          "/decisions?offset=" + offset + "&limit=20");
        show(page.items);
        offset += page.items.length;
        more.hidden = offset >= page.total;
        announce("More candidate points loaded.");
      } catch (error) {
        announce(error.message);
      } finally {
        more.disabled = false;
      }
    });
    detail.append(more);
  }
  return detail;
}

function renderEvidence(panel, exercise, evidence) {
  panel.replaceChildren(element("h4", "Controlled synthetic rehearsal"), badge(evidence.status));
  if (evidence.error) panel.append(element("p", textFor(evidence.error), "error"));
  if (evidence.elapsed_s !== undefined) panel.append(element("p",
    "Local exercise runtime " + evidence.elapsed_s.toFixed(2) + " s", "muted"));
  const backup = evidence.backup;
  panel.append(element("p", "Restic repository check · " + (backup?.snapshot_id
    ? (backup.repository_check || "Recorded") + " · Snapshot " + backup.snapshot_id.slice(0, 12) : "Unavailable"), "muted"));
  panel.append(element("p", "Synthetic rehearsal validation · " +
    (evidence.materialization_source || "Materialization evidence unavailable"), "muted"));
  if (evidence.entropy_screen) {
    const es = evidence.entropy_screen;
    panel.append(element("p", "Shannon entropy screen (ShieldFS/UNVEIL) · max " + es.max_entropy_bits +
      " bits/byte (≤ " + es.threshold_bits + ", " + es.files_checked + " structured files checked)", "muted"));
  }
  const detail = element("details");
  detail.open = true;
  const checks = evidence.checks || [];
  detail.append(element("summary", checks.filter(item => item.passed).length + " of " + checks.length + " checks passed"));
  const [wrapper, rows] = table(["Check", "Expected", "Observed", "Result"], "Independent validation");
  for (const item of checks) rowFor(rows, [
    item.name, JSON.stringify(item.expected), JSON.stringify(item.actual), item.passed ? "Pass" : "Fail"
  ]);
  detail.append(wrapper);
  panel.append(detail);
  const link = element("a", "Download evidence JSON");
  link.href = exercise.evidence_url;
  link.download = "recoverready-" + exercise.id + ".json";
  panel.append(link);
}

function exerciseControls(run, workload) {
  const section = element("section", "", "exercise");
  section.append(element("h4", "Controlled recovery exercise"));
  const approval = element("input");
  approval.type = "checkbox";
  const label = element("label", "", "checkline");
  label.append(approval, document.createTextNode("Approve use of the isolated synthetic fixture"));
  const start = element("button", "Run exercise", "primary");
  start.type = "button";
  start.disabled = true;
  const output = element("div", "", "exercise-output");
  section.append(label, start, output);
  showSavedExercise(output, run.id, workload.workload_id);
  approval.addEventListener("change", () => { start.disabled = !approval.checked; });
  start.addEventListener("click", async () => {
    start.disabled = true;
    approval.disabled = true;
    output.replaceChildren(element("p", "Validating backup and recovered artifacts…"));
    try {
      let exercise = await request(api + "/exercises", {run_id:run.id, workload_id:workload.workload_id, approved:true});
      for (let tick = 0; exercise.status === "RUNNING" && tick < 180; tick += 1) {
        await new Promise(resolve => setTimeout(resolve, 1000));
        exercise = await request(api + "/exercises/" + exercise.id);
      }
      if (exercise.status === "RUNNING") {
        output.replaceChildren(element("p", "The exercise is still running."));
      } else {
        const evidence = await request(exercise.evidence_url);
        renderEvidence(output, exercise, evidence);
        announce("Exercise " + statusLabels[exercise.status].toLowerCase() + ".");
      }
    } catch (error) {
      output.replaceChildren(element("p", error.message, "error"));
      announce(error.message);
    } finally {
      approval.checked = false;
      approval.disabled = false;
    }
  });
  return section;
}

function appendStat(parent, title, value, detail) {
  const group = element("div");
  group.append(element("dt", title), element("dd", value), element("small", detail));
  parent.append(group);
}

function impactPanel(workload) {
  const impact = workload.impact;
  const panel = element("section", "", "finding");
  panel.append(element("h4", "Impact and next action"), element("p", impact.next_action),
    element("p", "Action owner · " + impact.owner_role, "muted"));
  const nominal = impact.rto_overrun_s === null ? "Time to usable unavailable"
    : "Nominal RTO overrun · " + seconds(impact.rto_overrun_s);
  panel.append(element("p", nominal +
    (impact.sensitivity_overrun_s ? " · Upper sensitivity overrun " + seconds(impact.sensitivity_overrun_s) : ""), "muted"));
  if (workload.bottleneck) panel.append(element("p", "Dominant delay · " + phaseLabels[workload.bottleneck], "muted"));
  for (const [ids, label] of [
    [impact.blocked_in_run, "Blocked dependents"], [impact.potential_downstream, "Potential downstream impact"]
  ]) {
    if (ids.length) panel.append(element("p", label + " · " + ids.map(workloadName).join(", "), "muted"));
  }
  if (impact.customer_journey) panel.append(element("p", "Customer action at risk · " + impact.customer_journey));
  const gb = value => (value / 1e9).toLocaleString(undefined, {maximumFractionDigits: 3});
  for (const host of workload.host_shortfalls || []) {
    panel.append(element("p", targetName(host.target_id) + " · " + gb(host.required_bytes) + " GB required · " +
      gb(host.available_bytes) + " GB free before reservations · " + gb(host.reserved_bytes) + " GB reserved · " +
      gb(host.shortfall_bytes) + " GB short", "muted"));
  }
  return panel;
}

function checksPanel(workload) {
  const info = workload.insights || {};
  if (!info.gates) return null;
  const detail = element("details");
  detail.append(element("summary", "Recovery checks and alternatives"));
  const line = (label, value) => detail.append(element("p", label + " · " + value, "muted"));
  line("Before restore", info.gates.before_restore === "PASSED" ? "point passed the trust checks" : "blocked");
  line("After restore", "not run. Validation needed: " + info.validation_profile.join(", "));
  const baseline = info.baseline_newest_first;
  if (baseline) {
    const costNote = baseline.extra_rpo_cost_s > 0
      ? " · +" + seconds(baseline.extra_rpo_cost_s) + " RPO cost to skip" : "";
    line("Newest backup " + baseline.point_id, (baseline.passes_trust_checks ? "passes the trust checks" :
      "fails: " + baseline.reasons.map(textFor).join(", ")) + costNote);
  }
  for (const item of info.guardrails || []) line("Guardrail " + item.name, item.result.toLowerCase().replaceAll("_", " "));
  line("Protection method", info.protectability.method + ". Also needs " + info.protectability.also_needs);
  if (info.volumes?.estimate_if_only_point_bytes_move_s) {
    line("If only the listed point size crossed the route", "completion " +
      seconds(info.volumes.estimate_if_only_point_bytes_move_s) + ". " + info.volumes.note);
  }
  for (const item of info.alternatives || []) {
    const rtoDelta = item.rto_delta_s != null ? " (" + (item.rto_delta_s >= 0 ? "+" : "-") + seconds(Math.abs(item.rto_delta_s)) + " RTO)" : "";
    const tag = item.same_watermark ? " · same watermark, alternate destination" : "";
    line("Alternative " + item.point_id + tag, "data loss " + seconds(item.loss_s) + ", completes " +
      seconds(item.completion_s) + rtoDelta + " at " + targetName(item.target_id));
  }
  for (const item of info.requires_verification || []) {
    line("Newer copy " + item.point_id + " needs verification", item.reasons.map(textFor).join(", "));
  }
  const drift = info.drift;
  if (drift.state === "UNKNOWN") line("Backup schedule", "unknown. " + drift.reason);
  else {
    line("Backup schedule", (drift.state === "DRIFT" ? drift.missed_intervals + " interval(s) missed" : "on schedule") +
      ", last success " + drift.hours_since_last_success + " h before the incident, policy every " +
      drift.interval_hours + " h" + (drift.schedule_can_meet_rpo ? "" : ", which cannot meet the RPO"));
  }
  if (info.point_in_time) {
    const pitState = info.point_in_time.exact_point_in_time === "AVAILABLE" ? "available" : "unavailable";
    line("Exact point-in-time recovery", pitState + ". " + info.point_in_time.reason +
      (info.point_in_time.warning ? " " + info.point_in_time.warning : ""));
  }
  if (info.dependent_delays?.length) {
    line("Delay propagated to dependents", info.dependent_delays.map(d =>
      d.name + (d.dependency_wait_s != null ? " (wait " + seconds(d.dependency_wait_s) + ", completes " + seconds(d.completion_s) + ")" : " (" + statusLabels[d.status] + ")")
    ).join("; "));
  }
  if (info.degraded_components?.length) {
    line("Degraded components on route (advisory)", info.degraded_components.map(c =>
      c.component_id + " " + c.type + " on " + targetName(c.target_id)
    ).join(", "));
  }
  if (info.transaction_watermark) {
    const tx = info.transaction_watermark;
    const dup = tx.duplicate_idempotency_keys ? ", " + tx.duplicate_idempotency_keys + " duplicate idempotency key(s)" : "";
    line("Transaction watermark", tx.posted + " posted, " + tx.failed + " failed" + dup +
      " (latest " + timeStamp(tx.latest_posted_at) + ")");
  }
  if (info.pert_risk) {
    const pr = info.pert_risk;
    line("PERT RTO breach risk", Math.round(pr.rto_breach_probability * 1000) / 10 + "% · expected " +
      seconds(Math.round(pr.expected_s)) + " (σ " + seconds(Math.round(pr.stddev_s)) + ") · RTO headroom " +
      (pr.rto_headroom_s >= 0 ? "+" : "-") + seconds(Math.abs(pr.rto_headroom_s)));
  }
  if (info.cpm_slack) {
    const sl = info.cpm_slack;
    line("CPM critical-path slack", (sl.on_critical_path ? "On critical path (0 s total float)"
      : "Total float " + seconds(sl.total_float_s)) + " · free float " + seconds(sl.free_float_s));
  }
  if (info.minimal_recourse) {
    line("Minimal counterfactual recourse", info.minimal_recourse.summary);
  }
  if (info.queued_behind?.length) {
    line("Queued behind", info.queued_behind.map(workloadName).join(", "));
  }
  line("Recovery point time", info.watermark_basis);
  line("Where facts come from", Object.entries(info.sources).map(([key, value]) =>
    key.replaceAll("_", " ") + ": " + value).join("; "));
  return detail;
}

function flags(workload) {
  const info = workload.insights || {};
  const notes = [];
  if (info.single_blocker) {
    notes.push("Only blocker: " + textFor(info.single_blocker.code) + ". If fixed, " +
      info.single_blocker.point_id + " to " + targetName(info.single_blocker.target_id) +
      (info.single_blocker.estimate_if_fixed_s === null ? "." :
        " is forecast at " + seconds(info.single_blocker.estimate_if_fixed_s) + " before queueing."));
  }
  if (info.residency_warning) notes.push("⚠ " + info.residency_warning);
  if (info.unlocated_replicas) notes.push(info.unlocated_replicas.points + " point(s): " + info.unlocated_replicas.note);
  if (info.size_anomaly) {
    notes.push("Backup size is " + info.size_anomaly.ratio_to_median + "× this workload's median. " + info.size_anomaly.note);
  }
  if (info.business_deadline) {
    const met = info.business_deadline.met;
    notes.push("Business deadline " + info.business_deadline.minutes + " min: " +
      (met === null ? "unknown while blocked" : met ? "met in the forecast" : "missed"));
  }
  if (info.business_readiness) notes.push(info.business_readiness);
  return notes.map(note => element("p", note, "muted"));
}

function analysisPanel(analysis) {
  const panel = element("section", "", "comparison");
  const m = analysis.measures;
  const base = analysis.baseline_newest_first;
  panel.append(element("h4", "Run summary"),
    element("p", m.scheduled + " of " + m.workloads + " scheduled · RPO met " + m.rpo_met + " · RTO met " + m.rto_met +
      " · both met " + m.both_met),
    element("p", "The newest backup fails a trust or access check for " + base.newest_point_fails_trust_checks +
      " of " + base.compared + " workloads with a point to compare."),
    element("p", "Sequential " + seconds(analysis.timing.sequential_s) + " · critical path " +
      seconds(analysis.timing.critical_path_s) + ". " + analysis.timing.note, "muted"),
    ...(analysis.resilience_curve ? [element("p",
      "Bruneau resilience integral · loss " + seconds(Math.round(analysis.resilience_curve.resilience_loss_s)) +
      " · index " + analysis.resilience_curve.resilience_index.toFixed(3) +
      " · availability " + Math.round(analysis.resilience_curve.final_availability * 100) + "%" +
      (analysis.resilience_curve.time_to_tier1_complete_s !== null
        ? " · Tier-1 complete " + seconds(analysis.resilience_curve.time_to_tier1_complete_s) : "") +
      " (tier weights 3/2/1 assumption)", "muted")] : []),
    element("p", "No production connection · no actual restore · input digest " +
      analysis.reproducibility.input_digest.slice(0, 16), "muted"));
  const modes = element("details");
  modes.append(element("summary", "Recovery failure-mode checklist"));
  for (const mode of analysis.failure_modes || []) {
    modes.append(element("p", mode.id + " " + mode.name + " · " + mode.coverage.toLowerCase().replaceAll("_", " ") +
      " · " + mode.finding, "muted"));
  }
  const gaps = analysis.policy_gaps?.workloads_whose_schedule_cannot_meet_rpo || [];
  if (gaps.length) panel.append(element("p", "Backup schedule cannot meet the RPO · " + gaps.map(workloadName).join(", "), "muted"));
  panel.append(modes);
  return panel;
}

function workloadCard(run, workload) {
  const card = element("article", "", "workload");
  const title = element("div", "", "workload-title");
  title.append(element("h3", workload.name),
    badge(workload.status, workload.status === "MET"
      ? "· plan ready, not validated" + (workload.chain_assumed ? " (assuming chain complete)" : "") : ""));
  const stats = element("dl", "", "stats");
  appendStat(stats, "Estimated data loss", seconds(workload.loss_s),
    "Goal " + seconds(workload.rpo_goal_s) + " · " + metLabel(workload.rpo_status, workload.chain_assumed));
  appendStat(stats, "Estimated completion", seconds(workload.completion_s),
    "Goal " + seconds(workload.rto_goal_s) + " · " + metLabel(workload.rto_status, workload.chain_assumed));
  appendStat(stats, "Selected recovery point", workload.point_id || "Unavailable",
    workload.point_time ? timeStamp(workload.point_time) : "No approved point and destination");
  card.append(title, stats);
  if (workload.target_id) {
    card.append(element("p", "Recovery destination: " + targetName(workload.target_id), "meta"));
  }
  if (workload.chain_assumed) {
    card.append(element("p", "⚠ Assumed: this point's backup-chain lineage is not evidenced " +
      "(chain_assumption=\"assumed_complete\"). Switch to strict mode to require proof.", "muted"));
  }
  if (workload.evidence_conditional) {
    card.append(element("p", "⚠ Conditional evidence: integrity or malware-scan status is unknown " +
      "for this point; it was not mandatory for this scenario, so it is capped at AT RISK.", "muted"));
  }
  if (workload.impact) {
    card.append(impactPanel(workload));
  } else if (workload.actions.length) {
    const finding = element("div", "", "finding");
    finding.append(element("strong", "What to do next"), element("p", workload.actions[0]));
    card.append(finding);
  }
  card.append(...flags(workload));
  if (workload.insights?.assumed_replica) card.append(element("p", "⚠ " + workload.insights.assumed_replica, "muted"));
  if (workload.insights?.explanation) card.append(element("p", workload.insights.explanation));
  const checks = checksPanel(workload);
  if (checks) card.append(checks);
  if (workload.phases) {
    const detail = element("details");
    const phases = element("dl", "", "phase-list");
    detail.append(element("summary", "Timing and capacity"));
    for (const [key, value] of Object.entries(workload.phases)) appendStat(phases, phaseLabels[key], seconds(value), "");
    detail.append(phases, element("p",
      "Bottleneck: " + phaseLabels[workload.bottleneck] + ". Upper estimate " + seconds(workload.upper_completion_s) +
      ". Active jobs at destination: " + workload.concurrent_jobs + ". Throughput " + workload.bandwidth_mbps + " Mbps.",
      "muted"));
    card.append(detail);
  }
  const points = recoveryPoints(run, workload);
  points.open = workload.status === "BLOCKED";
  card.append(points);
  if (workload.exercise_eligible) card.append(exerciseControls(run, workload));
  return card;
}

function sameIds(a, b) {
  return a.length === b.length && a.every(id => b.includes(id));
}

function runComparison(previous, run) {
  const panel = element("section", "", "comparison");
  panel.append(element("h4", "Compare with the previous run"));
  const coverage = value => value.scheduled + " of " + value.total + " scheduled" +
    (value.scheduled < value.total ? " · full recovery unavailable" : "");
  panel.append(element("p", "Previous · " + coverage(previous.coverage) + ". Current · " + coverage(run.coverage) + "."));
  if (previous.dataset?.id !== run.dataset?.id) {
    panel.append(element("p", "Dataset · " + (previous.dataset?.label || "Organizer archive") +
      " → " + (run.dataset?.label || "Organizer archive")));
  }
  const sameSchedule = sameIds(previous.schedule, run.schedule);
  if (sameSchedule && previous.schedule.length) {
    panel.append(element("p", "Estimated completion for the same scheduled workloads · " +
      seconds(previous.duration_bounds.nominal_s) + " → " + seconds(run.duration_bounds.nominal_s)));
  } else if (!sameSchedule) {
    panel.append(element("p", "Scheduled workload coverage changed. A full-run timing comparison is unavailable."));
  }
  const before = new Map(previous.workloads.map(item => [item.workload_id, item]));
  for (const current of run.workloads) {
    const old = before.get(current.workload_id);
    if (!old) continue;
    const changes = [];
    if (old.point_id !== current.point_id) changes.push("point " + (old.point_id || "Unavailable") + " → " +
      (current.point_id || "Unavailable"));
    if (old.target_id !== current.target_id) changes.push("destination " + targetName(old.target_id) + " → " +
      targetName(current.target_id));
    if (old.loss_s !== current.loss_s) changes.push("RPO loss " + seconds(old.loss_s) + " → " + seconds(current.loss_s));
    if (old.rpo_status !== current.rpo_status) changes.push("RPO " + metLabel(old.rpo_status, old.chain_assumed) +
      " → " + metLabel(current.rpo_status, current.chain_assumed));
    if (old.rto_status !== current.rto_status) changes.push("RTO " + metLabel(old.rto_status, old.chain_assumed) +
      " → " + metLabel(current.rto_status, current.chain_assumed));
    if (changes.length) panel.append(element("p", current.name + " · " + changes.join(" · ")));
  }
  return panel;
}

function renderRun(run, focus = true) {
  const previous = state.run;
  state.run = run;
  const root = field("plan-output");
  root.replaceChildren();
  const banner = element("div", "", "run-header");
  const message = element("div");
  message.append(element("h3", run.scenario_name), element("p", "Incident " + timeStamp(run.incident_time), "muted"));
  if (run.dataset) message.append(element("p", run.dataset.label + " · SHA-256 " + run.dataset.archive_sha256, "meta"));
  const anyChainAssumed = run.workloads.some(item => item.chain_assumed);
  banner.append(message, badge(
    run.aggregate_status, run.aggregate_status === "MET"
      ? "· plan ready, not validated" + (anyChainAssumed ? " (assuming chain complete)" : "") : "",
  ));
  root.append(banner);
  if (previous?.scenario_id === run.scenario_id && previous.id !== run.id &&
      sameIds(previous.effective_inputs.requested || [], run.effective_inputs.requested || [])) {
    root.append(runComparison(previous, run));
  }
  if (run.analysis) root.append(analysisPanel(run.analysis));
  const runbook = element("a", "Ordered runbook (JSON)", "meta");
  runbook.href = api + "/runs/" + run.id + "/runbook";
  runbook.target = "_blank";
  runbook.rel = "noopener";
  root.append(runbook);
  if (run.schedule.length > 1) {
    const wave = element("section", "", "waves");
    const sequence = element("ol");
    for (const id of run.schedule) {
      const item = run.workloads.find(entry => entry.workload_id === id);
      sequence.append(element("li", item.name + " · wave " + item.wave + " · completes " + seconds(item.completion_s)));
    }
    wave.append(element("h4", "Recovery order"), sequence);
    root.append(wave);
  }
  for (const item of run.workloads) root.append(workloadCard(run, item));
  const assumptions = element("details", "", "meta");
  assumptions.append(element("summary", "Model assumptions"));
  for (const warning of run.warnings) assumptions.append(element("p", warning));
  root.append(assumptions);
  const report = field("download-report");
  report.href = api + "/runs/" + run.id + "/report";
  report.hidden = false;
  window.history.replaceState({}, "", "/console?run=" + encodeURIComponent(run.id));
  if (focus) field("result-heading").focus();
  announce("Recovery plan complete. " + statusLabels[run.aggregate_status] + ".");
}

async function loadCatalog(datasetId) {
  const catalog = await request(api + "/catalog?dataset_id=" + encodeURIComponent(datasetId));
  state.catalog = catalog;
  fillSelect(field("dataset"), catalog.datasets.map(item => [item.id, item.label]));
  field("dataset").value = catalog.dataset.id;
  const counts = catalog.organizer_counts;
  field("catalog-summary").textContent = counts.workloads + " workloads, " +
    counts.jobs.toLocaleString() + " backup jobs, and " + counts.points.toLocaleString() + " recovery points.";
  field("catalog-provenance").textContent = (catalog.dataset.seed === null ? catalog.provenance
    : "Seed " + catalog.dataset.seed + " · Derived synthetic replay using the organizer schema.") +
    " SHA-256 " + catalog.dataset.archive_sha256;
  return catalog;
}

async function start() {
  try {
    let run = null;
    const saved = new URLSearchParams(location.search).get("run");
    if (saved) {
      try { run = await request(api + "/runs/" + encodeURIComponent(saved)); }
      catch (error) { announce(error.message); }
    }
    const catalog = await loadCatalog(run?.dataset?.id || "organizer");
    fillSelect(field("scenario"), catalog.scenarios.map(item => [item.id, item.name]));
    const id = run && catalog.scenarios.some(item => item.id === run.scenario_id) ?
      run.scenario_id : catalog.defaults.scenario_id;
    field("scenario").value = id;
    setScenario(id);
    if (run) {
      const requested = run.effective_inputs.requested || [];
      for (const item of document.querySelectorAll('input[name="affected"]')) {
        item.checked = requested.includes(item.value);
      }
      field("chain-assumption").value = run.effective_inputs.request?.chain_assumption || "strict";
    }
    field("dataset").disabled = false;
    field("run").disabled = false;
    if (run) renderRun(run, false);
  } catch (error) {
    const notice = field("form-error");
    notice.textContent = error.message;
    notice.hidden = false;
  }
}

field("dataset").addEventListener("change", async event => {
  const picker = event.target;
  const previous = state.catalog.dataset.id;
  const notice = field("form-error");
  picker.disabled = true;
  field("run").disabled = true;
  notice.hidden = true;
  try {
    const current = await loadCatalog(picker.value);
    state.scenario = current.scenarios.find(item => item.id === state.scenario.id);
    await updatePointChoices();
  } catch (error) {
    picker.value = previous;
    notice.textContent = error.message;
    notice.hidden = false;
  } finally {
    picker.disabled = false;
    field("run").disabled = false;
  }
});
field("scenario").addEventListener("change", event => setScenario(event.target.value));
field("goal-workload").addEventListener("change", updatePointChoices);
field("planner").addEventListener("submit", async event => {
  event.preventDefault();
  const notice = field("form-error");
  const button = field("run");
  const selected = Array.from(document.querySelectorAll('input[name="affected"]:checked'), input => input.value);
  notice.hidden = true;
  if (!selected.length) {
    notice.textContent = "Select at least one affected workload.";
    notice.hidden = false;
    document.querySelector('input[name="affected"]')?.focus();
    return;
  }
  button.disabled = true;
  field("dataset").disabled = true;
  field("plan-output").setAttribute("aria-busy", "true");
  try {
    const run = await request(api + "/runs", {
      scenario_id: state.scenario.id, workload_ids: selected, overrides: getOverrides(),
      chain_assumption: field("chain-assumption").value || "strict", dataset_id: state.catalog.dataset.id,
      policy: getPolicy(),
    });
    renderRun(run);
  } catch (error) {
    notice.textContent = error.message;
    notice.hidden = false;
  } finally {
    button.disabled = false;
    field("dataset").disabled = false;
    field("plan-output").setAttribute("aria-busy", "false");
  }
});
function toolPanel(title) {
  const root = field("tool-output");
  const panel = element("section", "", "comparison");
  const close = element("button", "Close", "secondary");
  close.type = "button";
  close.addEventListener("click", () => panel.remove());
  panel.append(element("h4", title), close);
  root.replaceChildren(panel);
  return panel;
}

async function useTool(button, work) {
  const notice = field("form-error");
  notice.hidden = true;
  button.disabled = true;
  try { await work(); }
  catch (error) { notice.textContent = error.message; notice.hidden = false; }
  finally { button.disabled = false; }
}

field("compare").addEventListener("click", event => useTool(event.target, async () => {
  const selected = Array.from(document.querySelectorAll('input[name="affected"]:checked'), input => input.value);
  const result = await request(api + "/compare", {
    scenario_id: state.scenario.id, workload_ids: selected.length ? selected : null, overrides: getOverrides(),
    chain_assumption: field("chain-assumption").value || "strict", dataset_id: state.catalog.dataset.id, policy: getPolicy()
  });
  const panel = toolPanel("Strategy comparison · " + state.scenario.name);
  const [strategies, body] = table(["Strategy", "Scheduled", "Unsafe points", "Dependency violations", "Safe RPO met",
    "Safe RTO met", "Last completion", "Safe resilience loss"], "Same inputs, different planning rules");
  for (const row of result.strategies) {
    rowFor(body, [row.description, row.scheduled, row.unsafe_points_used.length, row.dependency_violations,
      row.safe_rpo_met, row.safe_rto_met, seconds(row.last_completion_s),
      row.safe_resilience_loss_s == null ? "Unavailable" : seconds(Math.round(row.safe_resilience_loss_s))]);
  }
  const [help, helpBody] = table(["One change", "Workloads within RTO", "Difference", "Last completion"], "What would help");
  for (const row of result.what_would_help) {
    rowFor(helpBody, [row.change, row.rto_met, row.rto_met_delta, seconds(row.last_completion_s)]);
  }
  const attrNodes = [];
  if (result.counterfactual_attribution?.length) {
    const [attr, attrBody] = table(
      ["Structural factor", "Counterfactual makespan", "Makespan saved", "Resilience loss saved", "RTO delta"],
      "Counterfactual bottleneck attribution (NIST SP 800-160 Vol. 2 MOEs)"
    );
    for (const row of result.counterfactual_attribution) {
      const saved = row.makespan_saved_s == null ? "Unavailable"
        : (row.makespan_saved_s >= 0 ? "+" : "-") + seconds(Math.abs(row.makespan_saved_s));
      const lossSaved = row.resilience_loss_saved_s == null ? "Unavailable"
        : (row.resilience_loss_saved_s >= 0 ? "+" : "-") + seconds(Math.abs(Math.round(row.resilience_loss_saved_s)));
      rowFor(attrBody, [row.label, seconds(row.counterfactual_makespan_s), saved, lossSaved, row.rto_met_delta]);
    }
    attrNodes.push(attr);
  }
  const [mission, missionBody] = table(["Minimum viable mission", "Status", "Ready alone", "Ready in the full plan"],
    "Restore the narrowest useful outcome first");
  for (const row of result.missions) {
    rowFor(missionBody, [row.mission, row.status.toLowerCase().replaceAll("_", " "), seconds(row.ready_s),
      seconds(row.ready_in_full_plan_s ?? null)]);
  }
  panel.append(strategies, help, ...attrNodes, mission, element("p", result.note, "muted"));
}));

field("portfolio").addEventListener("click", event => useTool(event.target, async () => {
  const result = await request(api + "/readiness");
  const s = result.summary;
  const panel = toolPanel("Portfolio readiness as of " + timeStamp(result.as_of));
  panel.append(element("p", "Tier-1 with a trusted copy flagged immutable and isolated " + s.tier_1_with_flagged_isolated_immutable_copy_pct +
    "% · trusted point within RPO " + s.with_trusted_point_within_rpo_pct + "% · evidenced chain " +
    s.with_evidenced_chain_pct + "% · fixtures with a current rehearsal " + s.fixtures_with_current_rehearsal +
    " · behind schedule " + s.behind_schedule));
  if (result.by_tier && Object.keys(result.by_tier).length) {
    const [tierTable, tierBody] = table(
      ["Tier", "Workloads", "Within RPO", "Isolated & immutable", "Demonstrated", "Stale", "Not tested", "Readiness %"],
      "Readiness % by tier (with last-tested staleness)"
    );
    for (const [key, t] of Object.entries(result.by_tier)) {
      rowFor(tierBody, [key.replace("_", "-").toUpperCase(), t.workloads, t.within_rpo_pct + "%",
        t.isolated_immutable_pct + "%", t.demonstrated, t.stale, t.not_demonstrated, t.readiness_pct + "%"]);
    }
    panel.append(tierTable);
  }
  const [wrapper, body] = table(["Workload", "Tier", "Newest trusted point", "Age (min)", "RPO (min)", "Rehearsal", "Gaps"],
    result.note);
  for (const row of result.workloads) {
    rowFor(body, [row.name, row.criticality, row.newest_trusted_point || "none", row.newest_trusted_age_min ?? "—",
      row.rpo_min, row.confidence.toLowerCase().replaceAll("_", " "), row.gaps.join("; ") || "none"]);
  }
  panel.append(wrapper);
}));

field("audit").addEventListener("click", event => useTool(event.target, async () => {
  const result = await request(api + "/audit/verify");
  toolPanel("Evidence chain").append(element("p", result.entries + " entries · " +
    (result.intact ? "every stored record matches the chain" : "MISMATCH: " + JSON.stringify(result.problems))),
    element("p", "Tamper-evident only: someone with write access to the database could rebuild the chain.", "muted"));
}));

field("run-drill").addEventListener("click", event => useTool(event.target, async () => {
  const result = await request(api + "/drills/" + encodeURIComponent(field("drill").value),
    {variant: field("drill-variant").value});
  const panel = toolPanel(result.name + " · " + result.variant);
  panel.append(badge(result.status, ""), element("p", "Simulated in memory on seeded synthetic data. No restore.", "muted"));
  if (result.blocker) panel.append(element("p", "Blocker · " + result.blocker));
  for (const item of result.checks) {
    panel.append(element("p", (item.passed ? "Pass · " : "Fail · ") + item.name + (item.detail ? " · " + item.detail : "")));
  }
  panel.append(element("p", JSON.stringify(result.facts), "muted"));
}));

request(api + "/drills").then(result => fillSelect(field("drill"), result.items.map(item => [item.name, item.name])))
  .catch(error => announce(error.message));
start();
