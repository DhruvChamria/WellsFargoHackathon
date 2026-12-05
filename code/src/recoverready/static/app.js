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
  RTO_MARGIN:"Timing sensitivity crosses the objective"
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
  fillSelect(options, [], "Keep all candidate points");
  if (!selected) return;
  try {
    const page = await request(api + "/catalog/workloads/" + encodeURIComponent(selected) + "/points?limit=200");
    if (field("goal-workload").value !== selected) return;
    fillSelect(options, page.items.map(point => [point.id, point.id + " · " + timeStamp(point.created)]),
      "Keep all candidate points");
  } catch (error) {
    announce(error.message);
  }
}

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
  for (const key of ["capacity", "bandwidth", "slots", "rpo", "rto", "priority", "availability"]) field(key).value = "";
  field("network-off").checked = false;
  field("credentials-off").checked = false;
  updatePointChoices();
}

function announce(message) {
  field("announcement").textContent = message;
}

function getOverrides() {
  const keys = {};
  const targetChanges = {};
  const workloadChanges = {};
  for (const [id, key] of [["capacity", "available_gb"], ["bandwidth", "bandwidth_mbps"], ["slots", "slots"]]) {
    if (field(id).value !== "") targetChanges[key] = field(id).valueAsNumber;
  }
  if (field("network-off").checked) targetChanges.network_available = false;
  if (field("credentials-off").checked) targetChanges.credential_available = false;
  for (const [id, key] of [["rpo","rpo_minutes"], ["rto","rto_minutes"], ["priority","priority"]]) {
    if (field(id).value !== "") workloadChanges[key] = field(id).valueAsNumber;
  }
  if (field("availability").value) workloadChanges.availability = field("availability").value;
  if (Object.keys(targetChanges).length) keys.targets = {[field("target").value]:targetChanges};
  if (Object.keys(workloadChanges).length) keys.workloads = {[field("goal-workload").value]:workloadChanges};
  if (field("withdraw").value) keys.points = {[field("withdraw").value]:false};
  return keys;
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
      point.reasons.map(textFor).join(". ") || "Approved by trust rules",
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
  panel.replaceChildren(element("h4", "Measured exercise evidence"), badge(evidence.status));
  if (evidence.error) panel.append(element("p", textFor(evidence.error), "error"));
  if (evidence.elapsed_s !== undefined) panel.append(element("p",
    "Local exercise runtime " + evidence.elapsed_s.toFixed(2) + " s", "muted"));
  if (evidence.backup) {
    panel.append(element("p", "restic repository checked · Snapshot " + evidence.backup.snapshot_id.slice(0, 12),
      "muted"));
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

function workloadCard(run, workload) {
  const card = element("article", "", "workload");
  const title = element("div", "", "workload-title");
  title.append(element("h3", workload.name),
    badge(workload.status, workload.status === "MET" && workload.chain_assumed ? "(assuming chain complete)" : ""));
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
  if (workload.actions.length) {
    const finding = element("div", "", "finding");
    finding.append(element("strong", "What to do next"), element("p", workload.actions[0]));
    card.append(finding);
  }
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

function renderRun(run, focus = true) {
  const previous = state.run;
  state.run = run;
  const root = field("plan-output");
  root.replaceChildren();
  const banner = element("div", "", "run-header");
  const message = element("div");
  message.append(element("h3", run.scenario_name), element("p", "Incident " + timeStamp(run.incident_time), "muted"));
  const anyChainAssumed = run.workloads.some(item => item.chain_assumed);
  banner.append(message, badge(
    run.aggregate_status, run.aggregate_status === "MET" && anyChainAssumed ? "(assuming chain complete)" : "",
  ));
  root.append(banner);
  if (previous?.scenario_id === run.scenario_id && previous.id !== run.id) {
    const coverageLabel = (coverage) => coverage.blocked > 0
      ? coverage.scheduled + " of " + coverage.total + " scheduled · full recovery unavailable"
      : "all " + coverage.total + " scheduled";
    root.append(element("p", "Previous run " + statusLabels[previous.aggregate_status] + " · " +
      coverageLabel(previous.coverage) + " · estimated " + seconds(previous.duration_bounds.nominal_s) +
      " for scheduled work. This run " + statusLabels[run.aggregate_status] + " · " + coverageLabel(run.coverage) +
      " · estimated " + seconds(run.duration_bounds.nominal_s) + " for scheduled work.", "comparison"));
  }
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
  window.history.replaceState({}, "", "/?run=" + encodeURIComponent(run.id));
  if (focus) field("result-heading").focus();
  announce("Recovery plan complete. " + statusLabels[run.aggregate_status] + ".");
}

async function start() {
  try {
    const catalog = await request(api + "/catalog");
    state.catalog = catalog;
    fillSelect(field("scenario"), catalog.scenarios.map(item => [item.id, item.name]));
    const counts = catalog.organizer_counts;
    field("catalog-summary").textContent = counts.workloads + " organizer workloads, " +
      counts.jobs.toLocaleString() + " backup jobs, and " + counts.points.toLocaleString() + " recovery points.";
    field("catalog-provenance").textContent = catalog.provenance;
    let run = null;
    const saved = new URLSearchParams(location.search).get("run");
    if (saved) {
      try { run = await request(api + "/runs/" + encodeURIComponent(saved)); }
      catch (error) { announce(error.message); }
    }
    const id = run && catalog.scenarios.some(item => item.id === run.scenario_id) ?
      run.scenario_id : catalog.defaults.scenario_id;
    field("scenario").value = id;
    setScenario(id);
    field("run").disabled = false;
    if (run) renderRun(run, false);
  } catch (error) {
    const notice = field("form-error");
    notice.textContent = error.message;
    notice.hidden = false;
  }
}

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
  field("plan-output").setAttribute("aria-busy", "true");
  try {
    const run = await request(api + "/runs", {
      scenario_id: state.scenario.id, workload_ids: selected, overrides: getOverrides(),
      chain_assumption: field("chain-assumption").value || "assumed_complete",
    });
    renderRun(run);
  } catch (error) {
    notice.textContent = error.message;
    notice.hidden = false;
  } finally {
    button.disabled = false;
    field("plan-output").setAttribute("aria-busy", "false");
  }
});
start();
