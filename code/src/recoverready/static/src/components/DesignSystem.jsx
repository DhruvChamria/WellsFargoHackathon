"use client";

import { useEffect, useRef, useState } from "react";
import Shell from "./Shell";
import { ActionButton, Badge, DataRow, EvidenceTable, Feedback, LoadingState } from "./Primitives";
import { statusLabels } from "../lib/format";

const samples = [
  ["input", "Capacity (GB)", ""], ["select", "Incident", ""],
  ["input", "Capacity with error", "invalid"], ["select", "Unavailable incident", "disabled"],
  ["input", "Unavailable capacity", "disabled"], ["select", "Incident with error", "invalid"],
];

function Group({ title, children }) {
  return <section className="design-group"><h2>{title}</h2>{children}</section>;
}

function SampleField({ type, label, state }) {
  const id = "sample-" + type + "-" + (state || "default");
  const invalid = state === "invalid";
  const attributes = { id, disabled: state === "disabled",
    "aria-invalid": invalid ? true : undefined, "aria-describedby": invalid ? id + "-error" : undefined };
  return <div>
    <label htmlFor={id}>{label}</label>
    {type === "input" ? <input type="number" className="input" defaultValue={invalid ? "-1" : undefined} {...attributes} />
      : <select {...attributes}><option value="">Choose an incident</option><option value="storage">Storage outage</option></select>}
    {invalid && <p className="error" id={id + "-error"}>{type === "input" ? "Enter a non-negative capacity." : "Choose an incident."}</p>}
  </div>;
}

export default function DesignSystem() {
  const dialog = useRef(null);
  const timer = useRef(null);
  const [toast, setToast] = useState(null);
  useEffect(() => () => clearTimeout(timer.current), []);

  function showToast(message) {
    clearTimeout(timer.current);
    setToast({ message, visible: true });
    timer.current = setTimeout(() => setToast({ message, visible: false }), 5500);
  }

  return <Shell design toast={toast}>
    <div id="workbench" hidden />
    <div id="design-page">
      <header className="page-heading"><h1>Design system</h1><p>Tokens and interaction states used in Field Report.</p></header>
      <Group title="Color, type and spacing">
        <div className="swatches">
          {["canvas", "surface", "ink", "accent", "green-bg", "amber-bg", "red-bg"].map(token => <span
            key={token} className="swatch" style={{ background: "var(--" + token + ")",
              color: token === "ink" ? "var(--canvas)" : token === "accent" ? "var(--on-accent)" : undefined }}
          >{"--" + token}</span>)}
        </div>
        <p className="muted sample">Sans-serif interface with monospace data. Spacing 4, 8, 12, 16, 24, 32 and 48 px. Controls use a 2 px radius.</p>
      </Group>
      <Group title="Button, modal and toast">
        <div className="sample-controls">
          <ActionButton className="primary" onClick={() => showToast("Recovery plan saved.")}>Show toast</ActionButton>
          <ActionButton onClick={() => dialog.current.showModal()}>Open modal</ActionButton>
          <button className="primary" disabled>Disabled</button>
        </div>
        <dialog ref={dialog} aria-labelledby="sample-dialog-title">
          <h2 id="sample-dialog-title">Recovery objective</h2>
          <p>RTO is the maximum acceptable time before the service is usable.</p>
          <ActionButton onClick={() => dialog.current.close()}>Close</ActionButton>
        </dialog>
      </Group>
      <Group title="Input and select"><div className="sample-fields">
        {samples.map(([type, label, state]) => <SampleField key={label} type={type} label={label} state={state} />)}
      </div></Group>
      <Group title="Table"><EvidenceTable labels={["Workload", "Estimated downtime", "Outcome"]} caption="Sample recovery plan">
        <DataRow values={["Mobile Banking", "42 min", "Met"]} />
        <DataRow values={["API Platform", "Unavailable", "Blocked"]} />
      </EvidenceTable></Group>
      <Group title="Status labels"><div className="sample-controls">
        {Object.keys(statusLabels).map(status => <Badge key={status} status={status} />)}
      </div></Group>
      <Group title="Loading, empty and error">
        <LoadingState className="sample" label="Loading example." />
        <Feedback className="sample" kind="empty" title="No recovery plans" message="Choose a scenario to create the first plan."
          label="Open Field Report" action={() => { window.location.href = "/"; }} />
        <Feedback className="sample" kind="error-state" title="Plan unavailable" message="The simulator could not be reached."
          label="Try again" action={() => showToast("Retry requested in the design preview.")} />
      </Group>
    </div>
  </Shell>;
}
