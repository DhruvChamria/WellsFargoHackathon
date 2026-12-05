"use client";

import { useEffect, useRef, useState } from "react";
import { recoveryApi } from "../lib/api";
import { timeStamp } from "../lib/format";
import { ActionButton } from "./Primitives";

const destinations = [
  ["capacity", "Available GB", 0, 10000000, "any", "available_gb"],
  ["bandwidth", "Mbps", 0, 1000000, "any", "bandwidth_mbps"],
  ["slots", "Slots", 0, 32, undefined, "slots"],
];
const goals = [
  ["rpo", "RPO (min)", 1, 525600, undefined, "rpo_minutes"],
  ["rto", "RTO (min)", 1, 525600, undefined, "rto_minutes"],
  ["priority", "Priority", 1, 9, undefined, "priority"],
];

function scenarioDefaults(catalog, id) {
  const active = catalog?.scenarios.find(scenario => scenario.id === id);
  const fixture = id?.startsWith("FX-") || false;
  return {
    id: id || "", selected: active?.affected || [],
    target: fixture ? "FX-VAULT" : catalog?.targets.find(target => !target.id.startsWith("FX-"))?.id || "",
    goal: active?.affected[0] || "", withdraw: "", availability: "", networkOff: false, credentialsOff: false,
  };
}

function NumberField({ spec }) {
  const [id, label, min, max, step] = spec;
  const [error, setError] = useState("");
  return <div>
    <label htmlFor={id}>{label}</label>
    <input id={id} name={id} type="number" min={min} max={max} step={step} aria-describedby={id + "-error"}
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

function makeOverrides(form, values) {
  const overrides = {};
  const target = numericOverrides(form, destinations);
  const workload = numericOverrides(form, goals);
  if (values.networkOff) target.network_available = false;
  if (values.credentialsOff) target.credential_available = false;
  if (values.availability) workload.availability = values.availability;
  if (Object.keys(target).length) overrides.targets = { [values.target]: target };
  if (Object.keys(workload).length) overrides.workloads = { [values.goal]: workload };
  if (values.withdraw) overrides.points = { [values.withdraw]: false };
  return overrides;
}

export default function IncidentPlanner({ catalog, defaultId, ready, loading, feedback, pending, scenarioRef, submit }) {
  const [edited, setEdited] = useState(null);
  const [chain, setChain] = useState("assumed_complete");
  const [scopeError, setScopeError] = useState(false);
  const [pointState, setPointState] = useState({ kind: "idle", items: [] });
  const [pointRetry, setPointRetry] = useState(0);
  const firstWorkload = useRef(null);
  const form = edited || scenarioDefaults(catalog, defaultId);
  const datasetId = catalog?.dataset?.id;
  const active = catalog?.scenarios.find(scenario => scenario.id === form.id);
  const fixture = form.id.startsWith("FX-");
  const targets = catalog?.targets.filter(target => target.id.startsWith("FX-") === fixture) || [];
  const workloads = catalog?.workloads.filter(workload => workload.id.startsWith("FX-") === fixture) || [];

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

  function submitForm(event) {
    event.preventDefault();
    if (!form.selected.length) {
      setScopeError(true);
      firstWorkload.current?.focus();
      return;
    }
    setScopeError(false);
    submit({
      scenario_id: form.id, workload_ids: form.selected, overrides: makeOverrides(event.currentTarget, form),
      chain_assumption: chain || "assumed_complete",
    });
  }

  return <aside className="controls" aria-labelledby="inputs-title">
    <h2 id="inputs-title">Configure incident</h2>
    <div id="catalog-loading" role="status" hidden={!loading}>
      <span className="sr-only">Loading scenario catalog.</span>
      <div className="skeleton" aria-hidden="true"><span /><span /><span /></div>
    </div>
    <div id="catalog-state" hidden={!feedback}>{feedback}</div>
    <form id="planner" hidden={!ready} onSubmit={submitForm}>
      <div className="scenario-fields">
        <label htmlFor="scenario">Incident scenario</label>
        <select ref={scenarioRef} id="scenario" required value={form.id} onChange={event => {
          setScopeError(false);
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
          <select id="chain-assumption" value={chain} onChange={event => setChain(event.target.value)}>
            <option value="assumed_complete">Assume self-contained (default)</option>
            <option value="strict">Strict — require a proven full chain</option>
          </select>
          <p className="muted">The archive omits full-backup lineage. Strict mode requires a proven backup chain. Plans that assume a complete chain label that assumption in the result.</p>
        </fieldset>
        <fieldset key={"target-" + form.id}>
          <legend>Destination or source</legend>
          <label htmlFor="target">Target</label><select id="target" value={form.target} onChange={event => change({ target: event.target.value })}>
            {targets.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
          </select>
          <div className="field-grid">{destinations.map(spec => <NumberField key={spec[0]} spec={spec} />)}</div>
          <label className="checkline"><input id="network-off" type="checkbox" checked={form.networkOff}
            onChange={event => change({ networkOff: event.target.checked })} /> Route unavailable</label>
          <label className="checkline"><input id="credentials-off" type="checkbox" checked={form.credentialsOff}
            onChange={event => change({ credentialsOff: event.target.checked })} /> Credentials unavailable</label>
        </fieldset>
        <fieldset key={"workload-" + form.id}>
          <legend>Workload or dependency</legend>
          <label htmlFor="goal-workload">Workload</label><select id="goal-workload" value={form.goal}
            onChange={event => change({ goal: event.target.value, withdraw: "" })}>
            {workloads.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
          </select>
          <div className="field-grid">{goals.map(spec => <NumberField key={spec[0]} spec={spec} />)}</div>
          <label htmlFor="availability">Availability override</label>
          <select id="availability" value={form.availability} onChange={event => change({ availability: event.target.value })}>
            <option value="">Scenario default</option><option value="available">Available</option>
            <option value="affected">Affected</option><option value="unavailable">Unavailable</option>
          </select>
        </fieldset>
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
      <button className="primary" id="run" type="submit" disabled={!ready || pending}>{pending ? "Planning…" : "Plan recovery"}</button>
    </form>
  </aside>;
}
