"use client";

import { useEffect, useRef, useState } from "react";
import { recoveryApi } from "../lib/api";
import { timeStamp } from "../lib/format";
import ReadinessTools from "./ReadinessTools";
import { ActionButton } from "./Primitives";

const destinations = [
  ["capacity", "Repository free GB", 0, 10000000, "any", "available_gb"],
  ["host-capacity", "Host free GB", 0, 10000000, "any", "host_available_gb"],
  ["bandwidth", "Mbps", 0, 1000000, "any", "bandwidth_mbps"],
  ["slots", "Slots", 0, 32, undefined, "slots"],
];
const goals = [
  ["rpo", "RPO (min)", 1, 525600, undefined, "rpo_minutes"],
  ["rto", "RTO (min)", 1, 525600, undefined, "rto_minutes"],
  ["priority", "Priority", 1, 9, undefined, "priority"],
];

const targetChecks = [
  ["network-off", "Route unavailable", "network_available"],
  ["credentials-off", "Credentials unavailable", "credential_available"],
  ["dns-off", "DNS unavailable", "dns_available"],
  ["host-off", "Host unreachable", "host_reachable"],
  ["compute-off", "Cluster or compute unavailable", "compute_available"],
  ["storage-off", "Storage unavailable", "storage_available"],
  ["registry-off", "Image registry unavailable", "image_registry_available"],
];
const serviceChecks = [
  ["key-off", "Encryption key service unavailable", "key_service"],
  ["third-party-off", "External provider unavailable", "third_party"],
];
const cutoffs = [
  ["corruption-time", "Corruption began", "corruption_time"],
  ["deletion-time", "Records deleted", "deletion_time"],
  ["compromise-time", "Compromise began", "compromise_time"],
];
const policies = [
  ["selection", "Point selection", "selection", [["security_first", "Security first"], ["time_first", "Time first, same safety gates"]]],
  ["ordering", "Queue order after safety checks", "ordering", [["criticality", "Business criticality"], ["earliest_deadline", "Earliest deadline or RTO"]]],
  ["retention-boundary", "A point exactly at its retention limit is", "retention_boundary", [["expired_at_limit", "Expired"], ["usable_at_limit", "Still usable"]]],
  ["isolated-meaning", "Meaning of the isolated copy flag", "isolated_copy", [["origin_vault_required", "Require a vault origin"], ["flag_means_vault_replica", "Assume a readable vault replica"]]],
  ["replicated-meaning", "Meaning of the replicated flag", "replicated_copy", [["origin_required", "Require a located replica"], ["flag_means_alternate_replica", "Assume an alternate repository"]]],
  ["bandwidth-sharing", "Concurrent link sharing", "bandwidth_sharing", [["exclusive_lane", "Exclusive transfer lane per endpoint"], ["fair_share", "Share bandwidth across concurrent slots"]]],
  ["restore-locality", "Restore locality factor", "restore_locality_factor", [["1", "1.00 · No penalty"], ["0.75", "0.75 · Mild fragmentation"], ["0.5", "0.50 · Twice the fragmentation penalty"]]],
];
const deadline = ["deadline", "Business deadline for this workload (min)", 1, 525600];
const overhead = ["overhead", "Extra working space (%)", 0, 200, "any"];

function scopeItems(catalog, collection, scenarioId) {
  return catalog?.[collection].filter(item => item.id.startsWith("FX-") === scenarioId.startsWith("FX-")) || [];
}

function scenarioDefaults(catalog, id, request) {
  const active = catalog?.scenarios.find(scenario => scenario.id === id);
  const affected = active?.affected || [];
  const overrides = request?.overrides || {};
  const targets = scopeItems(catalog, "targets", id);
  const workloads = scopeItems(catalog, "workloads", id);
  const target = targets.find(item => Object.hasOwn(overrides.targets || {}, item.id))?.id ||
    (id.startsWith("FX-") ? targets.find(item => item.id === "FX-VAULT")?.id : null) || targets[0]?.id || "";
  const goal = workloads.find(item => Object.hasOwn(overrides.workloads || {}, item.id) ||
    Object.hasOwn(overrides.deadlines || {}, item.id))?.id || affected[0] || "";
  const selected = request?.workload_ids?.filter(key => affected.includes(key));
  return { id, target, goal, selected: selected?.length ? selected : affected,
    withdraw: Object.keys(overrides.points || {})[0] || "", overrides };
}

function NumberField({ spec, initial }) {
  const [id, label, min, max, step] = spec;
  const [error, setError] = useState("");
  return <div>
    <label htmlFor={id}>{label}</label>
    <input id={id} name={id} type="number" defaultValue={initial ?? ""} min={min} max={max} step={step} aria-describedby={id + "-error"}
      aria-invalid={error ? true : undefined}
      onInvalid={event => setError(event.currentTarget.validationMessage)}
      onInput={event => { if (event.currentTarget.validity.valid) setError(""); }} />
    <p id={id + "-error"} className="error" hidden={!error}>{error}</p>
  </div>;
}

function numericOverrides(form, fields) {
  const changes = {};
  for (const [id, , , , , key] of fields) {
    const input = form.elements.namedItem(id);
    if (input.value !== "") changes[key] = input.valueAsNumber;
  }
  return changes;
}

function availabilityOverrides(form, fields, initial) {
  return Object.fromEntries(fields.flatMap(([id, , key]) => {
    if (form.elements.namedItem(id).checked) return [[key, false]];
    return initial?.[key] === true ? [[key, true]] : [];
  }));
}

function CheckGroup({ fields, initial }) {
  return fields.map(([id, label, key]) => <label className="checkline" key={id}>
    <input id={id} name={id} type="checkbox" defaultChecked={initial?.[key] === false} /> {label}
  </label>);
}

function makeOverrides(form, values) {
  const controls = form.elements;
  const saved = values.overrides;
  const target = { ...numericOverrides(form, destinations),
    ...availabilityOverrides(form, targetChecks, saved.targets?.[values.target]) };
  const workload = numericOverrides(form, goals);
  if (controls.namedItem("availability").value) workload.availability = controls.namedItem("availability").value;
  const services = availabilityOverrides(form, serviceChecks, saved.services);
  const incident = Object.fromEntries(cutoffs.map(([id, , key]) => [key, controls.namedItem(id).value.trim()])
    .filter(([, value]) => value));
  const deadlineInput = controls.namedItem("deadline");
  // Preserve supported API-only overrides on saved runs. Edited controls replace their own entry.
  const overrides = {};
  if (saved.dependencies && Object.keys(saved.dependencies).length) overrides.dependencies = saved.dependencies;
  const targets = { ...saved.targets };
  if (values.target) {
    if (targets[values.target]?.retrieval_seconds != null) target.retrieval_seconds = targets[values.target].retrieval_seconds;
    if (Object.keys(target).length) targets[values.target] = target;
    else delete targets[values.target];
  }
  if (Object.keys(targets).length) overrides.targets = targets;
  const workloads = { ...saved.workloads };
  const deadlines = { ...saved.deadlines };
  if (values.goal) {
    if (Object.keys(workload).length) workloads[values.goal] = workload;
    else delete workloads[values.goal];
    if (deadlineInput.value !== "") deadlines[values.goal] = deadlineInput.valueAsNumber;
    else delete deadlines[values.goal];
  }
  if (Object.keys(workloads).length) overrides.workloads = workloads;
  if (Object.keys(deadlines).length) overrides.deadlines = deadlines;
  if (Object.keys(incident).length) overrides.incident = incident;
  if (Object.keys(services).length) overrides.services = services;
  const points = { ...saved.points };
  delete points[Object.keys(points)[0]];
  if (values.withdraw) points[values.withdraw] = false;
  if (Object.keys(points).length) overrides.points = points;
  return overrides;
}

function makePolicy(form) {
  const policy = Object.fromEntries(policies.map(([id, , key]) => [key, form.elements.namedItem(id).value]));
  policy.restore_locality_factor = Number(policy.restore_locality_factor);
  const extra = form.elements.namedItem("overhead");
  if (extra.value !== "") policy.staging_overhead = extra.valueAsNumber / 100;
  return policy;
}

export default function IncidentPlanner({ catalog, defaultId, ready, loading, feedback, pending, scenarioRef, submit, restored, changeCatalog, catalogSwitch }) {
  const [edited, setEdited] = useState(null);
  const [chain, setChain] = useState(null);
  const [carriedPolicy, setCarriedPolicy] = useState(null);
  const [scopeError, setScopeError] = useState(false);
  const [pointState, setPointState] = useState({ kind: "idle", items: [] });
  const [pointRetry, setPointRetry] = useState(0);
  const firstWorkload = useRef(null);
  const planner = useRef(null);
  const form = edited || scenarioDefaults(catalog, defaultId || "", restored);
  const datasetId = catalog?.dataset?.id;
  const active = catalog?.scenarios.find(scenario => scenario.id === form.id);
  const targets = scopeItems(catalog, "targets", form.id);
  const workloads = scopeItems(catalog, "workloads", form.id);
  const assumption = chain || restored?.chain_assumption || "strict";
  const selectingCatalog = catalogSwitch.kind === "loading";
  const targetInitial = form.overrides.targets?.[form.target];
  const goalInitial = form.overrides.workloads?.[form.goal];
  const policyInitial = carriedPolicy || (!edited ? restored?.policy : undefined);

  useEffect(() => {
    if (!form.goal) return;
    let latest = true;
    setPointState({ kind: "loading", items: [] });
    recoveryApi.candidatePoints(form.goal, datasetId)
      .then(page => { if (latest) setPointState({ kind: page.items.length ? "ready" : "empty", items: page.items }); })
      .catch(error => { if (latest) setPointState({ kind: "error", message: error.message, items: [] }); });
    return () => { latest = false; };
  }, [form.goal, form.id, pointRetry, datasetId]);

  function change(patch) {
    setEdited({ ...form, ...patch });
  }

  function setWorkload(id, checked) {
    setScopeError(false);
    const selected = new Set(form.selected);
    if (checked) selected.add(id);
    else selected.delete(id);
    change({ selected: active.affected.filter(key => selected.has(key)) });
  }

  async function selectCatalog(id) {
    const policy = makePolicy(planner.current);
    const next = await changeCatalog(id);
    if (!next) return;
    const active = next.scenarios.find(item => item.id === form.id);
    const nextForm = scenarioDefaults(next, active?.id || next.defaults.scenario_id,
      active ? { workload_ids: form.selected } : undefined);
    setCarriedPolicy(active ? policy : null);
    setEdited(nextForm);
    setScopeError(false);
  }

  function planRequest(element) {
    if (!form.selected.length) {
      setScopeError(true);
      firstWorkload.current?.focus();
      return null;
    }
    setScopeError(false);
    return {
      scenario_id: form.id, workload_ids: form.selected, overrides: makeOverrides(element, form),
      chain_assumption: assumption, dataset_id: datasetId, policy: makePolicy(element),
    };
  }

  function submitForm(event) {
    event.preventDefault();
    const payload = planRequest(event.currentTarget);
    if (payload) submit(payload);
  }

  function compareRequest() {
    const element = planner.current;
    if (!element?.reportValidity()) return null;
    return planRequest(element);
  }

  return <aside className="controls" aria-labelledby="inputs-title">
    <h2 id="inputs-title">Configure incident</h2>
    <div id="catalog-loading" role="status" hidden={!loading}>
      <span className="sr-only">Loading scenario catalog.</span>
      <div className="skeleton" aria-hidden="true"><span /><span /><span /></div>
    </div>
    <div id="catalog-state" hidden={!feedback}>{feedback}</div>
    <form id="planner" ref={planner} hidden={!ready} onSubmit={submitForm} onInvalid={event => {
      for (let node = event.target.parentElement; node && node !== event.currentTarget; node = node.parentElement) {
        if (node.tagName === "DETAILS") node.open = true;
      }
    }}>
      <div className="dataset-field">
        <label htmlFor="dataset">Input catalog</label>
        <select id="dataset" value={datasetId || ""} disabled={pending || selectingCatalog}
          onChange={event => selectCatalog(event.target.value)}>
          {catalog?.datasets.map(item => <option key={item.id} value={item.id}>{item.label}</option>)}
        </select>
        {selectingCatalog && <p role="status">Loading input catalog…</p>}
        {catalogSwitch.kind === "error" && <div>
          <p className="error" role="alert">{catalogSwitch.message}</p>
          <ActionButton onClick={() => selectCatalog(catalogSwitch.id)}>Retry input catalog</ActionButton>
        </div>}
      </div>
      <div className="scenario-fields">
        <label htmlFor="scenario">Incident scenario</label>
        <select ref={scenarioRef} id="scenario" required disabled={selectingCatalog} value={form.id} onChange={event => {
          setScopeError(false);
          setCarriedPolicy(null);
          setEdited(scenarioDefaults(catalog, event.target.value));
        }}>
          {catalog?.scenarios.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
        </select>
        <p id="scenario-description" className="muted">{active?.description}</p>
        <dl className="incident"><dt>Incident time</dt><dd id="incident-time">{active ? timeStamp(active.incident) : "Loading"}</dd></dl>
      </div>
      <fieldset className="scope-fields">
        <legend>Affected workloads <span id="scope-count" className="scope-count">
          {active ? form.selected.length + " of " + active.affected.length + " selected" : ""}
        </span></legend>
        <div id="workload-options" className="workload-choices">
          {active?.affected.map((id, index) => <label className="checkline" key={id}>
            <input ref={index === 0 ? firstWorkload : undefined} type="checkbox" name="affected" value={id}
              checked={form.selected.includes(id)} aria-invalid={scopeError && index === 0 ? true : undefined}
              aria-describedby={scopeError && index === 0 ? "workload-error" : undefined}
              onChange={event => setWorkload(id, event.target.checked)} />
            <span>{catalog.workloads.find(workload => workload.id === id)?.name || id}</span>
            <span className="scope-id" aria-hidden="true">{id}</span>
          </label>)}
        </div>
        <p className="error" id="workload-error" role="alert" hidden={!scopeError}>{scopeError && "Select at least one affected workload."}</p>
      </fieldset>
      <details className="override">
        <summary>Change recovery assumptions</summary>
        <fieldset>
          <legend>Backup-chain evidence</legend>
          <label htmlFor="chain-assumption">Archive incremental chain</label>
          <select id="chain-assumption" value={assumption} onChange={event => setChain(event.target.value)}>
            <option value="strict">Strict — require a proven full chain (default)</option>
            <option value="assumed_complete">Forecast — assume the chain is complete</option>
          </select>
          <p className="muted">The archive omits full-backup lineage. Strict mode requires a proven backup chain. Plans that assume a complete chain label that assumption in the result.</p>
        </fieldset>
        <fieldset>
          <legend>Destination or source</legend>
          <label htmlFor="target">Target</label>
          <select id="target" value={form.target} onChange={event => {
            const overrides = { ...form.overrides, targets: {} };
            change({ target: event.target.value, overrides });
          }}>
            {targets.map(item => <option key={item.id} value={item.id}>{item.name} ({item.id})</option>)}
          </select>
          <div key={datasetId + form.id + form.target}>
            <div className="field-grid">{destinations.map(spec =>
              <NumberField key={spec[0]} spec={spec} initial={targetInitial?.[spec[5]]} />)}</div>
            <CheckGroup fields={targetChecks} initial={targetInitial} />
          </div>
        </fieldset>
        <fieldset>
          <legend>Workload or dependency</legend>
          <label htmlFor="goal-workload">Workload</label>
          <select id="goal-workload" value={form.goal} onChange={event => change({
            goal: event.target.value, withdraw: "", overrides: { ...form.overrides, workloads: {}, deadlines: {}, points: {} },
          })}>
            {workloads.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
          </select>
          <div key={datasetId + form.id + form.goal}>
            <div className="field-grid">{goals.map(spec =>
              <NumberField key={spec[0]} spec={spec} initial={goalInitial?.[spec[5]]} />)}</div>
            <label htmlFor="availability">Availability override</label>
            <select id="availability" name="availability" defaultValue={goalInitial?.availability || ""}>
              <option value="">Scenario default</option><option value="available">Available</option>
              <option value="affected">Affected</option><option value="unavailable">Unavailable</option>
            </select>
            <NumberField spec={deadline} initial={form.overrides.deadlines?.[form.goal]} />
          </div>
        </fieldset>
        <details key={datasetId + form.id} className="advanced-assumptions">
          <summary>Incident cutoffs, shared services and decision policy</summary>
          <fieldset>
            <legend>Incident cutoffs and shared services</legend>
            <p className="muted">Use a UTC timestamp such as 2026-11-25T11:56:00Z. Copies at or after a cutoff are rejected.</p>
            {cutoffs.map(([id, label, key]) => <div key={id}>
              <label htmlFor={id}>{label}</label>
              <input id={id} name={id} type="text" maxLength={40} defaultValue={form.overrides.incident?.[key] || ""} />
            </div>)}
            <CheckGroup fields={serviceChecks} initial={form.overrides.services} />
          </fieldset>
          <fieldset>
            <legend>Decision policy</legend>
            {policies.map(([id, label, key, choices]) => <div key={id}>
              <label htmlFor={id}>{label}</label>
              <select id={id} name={id} defaultValue={String(policyInitial?.[key] ?? choices[0][0])}>
                {key === "restore_locality_factor" && policyInitial?.[key] != null &&
                  !choices.some(([value]) => Number(value) === policyInitial[key]) &&
                  <option value={policyInitial[key]}>{policyInitial[key]}</option>}
                {choices.map(([value, title]) => <option key={value} value={value}>{title}</option>)}
              </select>
            </div>)}
            <NumberField spec={overhead} initial={policyInitial?.staging_overhead == null ? "" : policyInitial.staging_overhead * 100} />
          </fieldset>
        </details>
        <label htmlFor="withdraw">Withdraw recovery point</label>
        <select id="withdraw" disabled={pointState.kind !== "ready"} value={form.withdraw}
          onChange={event => change({ withdraw: event.target.value })}>
          <option value="">Keep all candidate points</option>
          {pointState.items.map(point => <option key={point.id} value={point.id}>{point.id + " · " + timeStamp(point.created)}</option>)}
        </select>
        <div id="point-options-state" hidden={["idle", "ready"].includes(pointState.kind)}>
          {pointState.kind === "loading" && <p className="muted" role="status">Loading candidate points…</p>}
          {pointState.kind === "empty" && <p className="muted">This workload has no candidate points.</p>}
          {pointState.kind === "error" && <div>
            <p className="error" role="alert">{pointState.message}</p>
            <ActionButton onClick={() => { change({ withdraw: "" }); setPointRetry(value => value + 1); }}>Retry candidate points</ActionButton>
          </div>}
        </div>
      </details>
      <button className="primary" id="run" type="submit" disabled={!ready || pending || selectingCatalog}>{pending ? "Planning…" : "Plan recovery"}</button>
    </form>
    {ready && <ReadinessTools compareRequest={compareRequest} disabled={pending || selectingCatalog} />}
  </aside>;
}
