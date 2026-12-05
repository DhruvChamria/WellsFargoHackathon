"use client";

import { useEffect, useRef, useState } from "react";
import { recoveryApi } from "../lib/api";
import { seconds, timeStamp } from "../lib/format";
import { ActionButton, Badge, DataRow, EvidenceTable, Feedback, LoadingState } from "./Primitives";

function ToolTable({ caption, labels, items, row }) {
  if (!items?.length) return <p className="muted">No results for {caption.toLowerCase()}.</p>;
  return <EvidenceTable labels={labels} caption={caption}>
    {items.map((item, index) => <DataRow key={index} values={row(item)} />)}
  </EvidenceTable>;
}

function roundedSeconds(value) {
  return seconds(value == null ? null : Math.round(value));
}

function signedSeconds(value) {
  return value == null ? "Unavailable" : (value < 0 ? "−" : "+") + roundedSeconds(Math.abs(value));
}

function StrategyComparison({ result }) {
  return <>
    <ToolTable caption="Same inputs, different planning rules"
      labels={["Strategy", "Scheduled", "Unsafe points", "Dependency violations", "Safe RPO met", "Safe RTO met", "Last completion", "Safe resilience loss"]}
      items={result.strategies} row={item => [item.description, item.scheduled, item.unsafe_points_used.length,
        item.dependency_violations, item.safe_rpo_met, item.safe_rto_met, seconds(item.last_completion_s),
        roundedSeconds(item.safe_resilience_loss_s)]} />
    <ToolTable caption="What would help" labels={["One change", "Workloads within RTO", "Difference", "Last completion"]}
      items={result.what_would_help} row={item => [item.change, item.rto_met, item.rto_met_delta, seconds(item.last_completion_s)]} />
    {result.counterfactual_attribution?.length > 0 && <ToolTable caption="Bottleneck analysis"
      labels={["Structural factor", "Estimated completion", "Time saved", "Resilience loss saved", "RTO delta"]}
      items={result.counterfactual_attribution} row={item => [item.label, seconds(item.counterfactual_makespan_s),
        signedSeconds(item.makespan_saved_s), signedSeconds(item.resilience_loss_saved_s), item.rto_met_delta]} />}
    <ToolTable caption="Minimum viable missions" labels={["Mission", "Status", "Ready alone", "Ready in full plan"]}
      items={result.missions} row={item => [item.mission, item.status.toLowerCase().replaceAll("_", " "),
        seconds(item.ready_s), seconds(item.ready_in_full_plan_s)]} />
    <p className="muted">{result.note}</p>
  </>;
}

function Portfolio({ result }) {
  const summary = result.summary;
  const tiers = Object.entries(result.by_tier || {});
  return <>
    <p>Trusted point within RPO {summary.with_trusted_point_within_rpo_pct}% · evidenced chain {summary.with_evidenced_chain_pct}%
      · Tier-1 with an immutable and isolated copy flag {summary.tier_1_with_flagged_isolated_immutable_copy_pct}%
      · fixtures with a current rehearsal {summary.fixtures_with_current_rehearsal} · behind schedule {summary.behind_schedule}</p>
    {tiers.length > 0 && <ToolTable caption="Readiness by tier"
      labels={["Tier", "Workloads", "Within RPO", "Isolated and immutable", "Demonstrated", "Stale", "Not tested", "Readiness"]}
      items={tiers} row={([key, item]) => [key.replace("_", " ").toUpperCase(), item.workloads, item.within_rpo_pct + "%",
        item.isolated_immutable_pct + "%", item.demonstrated, item.stale, item.not_demonstrated, item.readiness_pct + "%"]} />}
    <ToolTable caption="Readiness by workload" labels={["Workload", "Tier", "Newest trusted point", "Age (min)", "RPO (min)", "Rehearsal", "Gaps"]}
      items={result.workloads} row={item => [item.name, item.criticality, item.newest_trusted_point || "None",
        item.newest_trusted_age_min ?? "Unavailable", item.rpo_min, item.confidence.toLowerCase().replaceAll("_", " "),
        item.gaps.join(", ") || "None"]} />
    <p className="muted">{result.note}</p>
  </>;
}

function FaultDrill({ result }) {
  return <>
    <Badge status={result.status} />
    <p className="muted">Simulated in memory on seeded synthetic data.</p>
    {result.blocker && <p>Blocker · {result.blocker}</p>}
    <ul>{result.checks.map(item => <li key={item.name}>{item.passed ? "Pass" : "Fail"} · {item.name}
      {item.detail && " · " + item.detail}</li>)}</ul>
    <details><summary>Observed facts</summary>
      <pre>{JSON.stringify(result.facts, null, 2)}</pre>
    </details>
  </>;
}

const actions = {
  compare: {
    title: result => "Strategy comparison · " + (result.scenario_name || result.scenario_id),
    run: recoveryApi.compare, Content: StrategyComparison,
  },
  readiness: {
    title: result => "Portfolio readiness · " + timeStamp(result.as_of),
    run: recoveryApi.readiness, Content: Portfolio,
  },
  verify: {
    title: () => "Evidence chain",
    run: recoveryApi.verifyAudit,
    Content: ({ result }) => <>
      <p>{result.entries} entries · {result.intact ? "Every stored record matches the chain." : "Evidence mismatch."}</p>
      {result.problems?.length > 0 && <ul>{result.problems.map((item, index) => <li key={index}>{JSON.stringify(item)}</li>)}</ul>}
      <p className="muted">The chain can reveal changes to saved records. A database administrator could rebuild it.</p>
    </>,
  },
  drill: {
    title: result => "Fault drill · " + result.name + " · " + result.variant,
    run: ({ name, variant }) => recoveryApi.drill(name, variant), Content: FaultDrill,
  },
};

export default function ReadinessTools({ compareRequest, disabled }) {
  const [drills, setDrills] = useState({ kind: "idle" });
  const [opened, setOpened] = useState(false);
  const [retryDrills, setRetryDrills] = useState(0);
  const [name, setName] = useState("");
  const [variant, setVariant] = useState("failure");
  const [state, setState] = useState({ kind: "idle" });
  const trigger = useRef(null);
  const resultHeading = useRef(null);
  const inFlight = useRef(false);

  useEffect(() => {
    if (!opened) return;
    let active = true;
    setDrills({ kind: "loading" });
    recoveryApi.drills().then(result => {
      if (active) setDrills({ kind: result.items.length ? "ready" : "empty", items: result.items });
    }).catch(error => {
      if (active) setDrills({ kind: "error", message: error.message });
    });
    return () => { active = false; };
  }, [opened, retryDrills]);

  useEffect(() => {
    if (state.kind === "success") resultHeading.current?.focus();
  }, [state]);

  async function run(key, payload, button = trigger.current) {
    if (inFlight.current) return;
    inFlight.current = true;
    trigger.current = button;
    setState({ kind: "loading" });
    try {
      const result = await actions[key].run(payload);
      setState({ kind: "success", key, result });
    } catch (error) {
      setState({ kind: "error", key, payload, message: error.message });
    } finally {
      inFlight.current = false;
    }
  }

  function close() {
    trigger.current?.focus();
    setState({ kind: "idle" });
  }

  const pending = disabled || state.kind === "loading";
  const Content = actions[state.key]?.Content;
  return <details className="catalog readiness-tools" onToggle={event => { if (event.currentTarget.open) setOpened(true); }}>
    <summary>Readiness tools</summary>
    <div className="tool-actions">
      <ActionButton id="compare" disabled={pending} onClick={event => {
        const payload = compareRequest();
        if (payload) run("compare", payload, event.currentTarget);
      }}>Compare strategies</ActionButton>
      <ActionButton id="portfolio" disabled={pending}
        onClick={event => run("readiness", undefined, event.currentTarget)}>Portfolio readiness</ActionButton>
      <ActionButton id="audit" disabled={pending}
        onClick={event => run("verify", undefined, event.currentTarget)}>Verify evidence chain</ActionButton>
    </div>
    {drills.kind === "loading" && <p role="status">Loading fault drills…</p>}
    {drills.kind === "error" && <Feedback kind="error-state" title="Fault drills unavailable" message={drills.message}
      label="Retry loading drills" action={() => setRetryDrills(value => value + 1)} />}
    {drills.kind === "empty" && <p className="muted">No fault drills are available.</p>}
    {drills.kind === "ready" && <div className="drill-controls">
      <div><label htmlFor="drill">Fault drill</label>
        <select id="drill" value={name || drills.items[0].name} onChange={event => setName(event.target.value)}>
          {drills.items.map(item => <option key={item.name} value={item.name}>{item.name.replaceAll("-", " ")}</option>)}
        </select></div>
      <div><label htmlFor="drill-variant">Variant</label>
        <select id="drill-variant" value={variant} onChange={event => setVariant(event.target.value)}>
          <option value="failure">With the fault</option><option value="baseline">Healthy baseline</option>
        </select></div>
      <ActionButton id="run-drill" disabled={pending} onClick={event =>
        run("drill", { name: name || drills.items[0].name, variant }, event.currentTarget)}>Run fault drill</ActionButton>
    </div>}
    {state.kind === "loading" && <LoadingState label="Running readiness tool." />}
    {state.kind === "error" && <Feedback kind="error-state" title="Readiness tool unavailable" message={state.message}
      label="Retry tool" action={() => run(state.key, state.payload)} />}
    {state.kind === "success" && <section className="tool-result" aria-labelledby="tool-result-heading">
      <h3 id="tool-result-heading" ref={resultHeading} tabIndex={-1}>{actions[state.key].title(state.result)}</h3>
      <Content result={state.result} />
      <ActionButton onClick={close}>Close tool results</ActionButton>
    </section>}
  </details>;
}
