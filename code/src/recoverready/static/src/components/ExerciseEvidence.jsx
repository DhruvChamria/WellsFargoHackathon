"use client";

import { useEffect, useRef, useState } from "react";
import { recoveryApi } from "../lib/api";
import { statusLabels, textFor } from "../lib/format";
import { Badge, DataRow, EvidenceTable, Feedback, LoadingState } from "./Primitives";

function MeasuredEvidence({ exercise, evidence }) {
  const checks = evidence.checks || [];
  return <>
    <h5>Measured exercise evidence</h5><Badge status={evidence.status} />
    {evidence.error && <p className="error">{textFor(evidence.error)}</p>}
    {evidence.elapsed_s !== undefined && <p className="muted">{"Local exercise runtime " + evidence.elapsed_s.toFixed(2) + " s"}</p>}
    {evidence.backup && <p className="muted">{"restic repository checked · Snapshot " + evidence.backup.snapshot_id.slice(0, 12)}</p>}
    {evidence.entropy_screen && <p className="muted">
      Structured file entropy screen · maximum {evidence.entropy_screen.max_entropy_bits} bits/byte
      · threshold {evidence.entropy_screen.threshold_bits} bits/byte · {evidence.entropy_screen.files_checked} files checked
    </p>}
    <details open>
      <summary>{checks.filter(item => item.passed).length + " of " + checks.length + " checks passed"}</summary>
      <EvidenceTable labels={["Check", "Expected", "Observed", "Result"]} caption="Independent validation">
        {checks.map((item, index) => <DataRow key={index} values={[
          item.name, JSON.stringify(item.expected), JSON.stringify(item.actual), item.passed ? "Pass" : "Fail",
        ]} />)}
      </EvidenceTable>
    </details>
    <a href={recoveryApi.evidenceUrl(exercise)} download={"recoverready-" + exercise.id + ".json"}>Download evidence JSON</a>
  </>;
}

export default function ExerciseEvidence({ runId, workloadId, announce }) {
  const [approved, setApproved] = useState(false);
  const [running, setRunning] = useState(false);
  const [state, setState] = useState({ kind: "saved-loading" });
  const [retry, setRetry] = useState(0);
  const approval = useRef(null);
  const version = useRef(0);
  const mounted = useRef(false);

  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);

  useEffect(() => {
    const current = ++version.current;
    let active = true;
    setState({ kind: "saved-loading" });
    async function loadSaved() {
      try {
        const prior = await recoveryApi.exercises(runId);
        const exercise = prior.findLast(item => item.workload_id === workloadId && item.status !== "RUNNING");
        if (!active || current !== version.current) return;
        const evidence = exercise ? await recoveryApi.evidence(exercise) : null;
        if (active && current === version.current) {
          setState(exercise ? { kind: "evidence", exercise, evidence } : { kind: "empty" });
        }
      } catch (error) {
        if (active && current === version.current) setState({ kind: "saved-error", message: error.message });
      }
    }
    loadSaved();
    return () => { active = false; };
  }, [runId, workloadId, retry]);

  async function start() {
    version.current += 1;
    setRunning(true);
    setState({ kind: "validating" });
    try {
      let exercise = await recoveryApi.createExercise(runId, workloadId);
      for (let tick = 0; mounted.current && exercise.status === "RUNNING" && tick < 180; tick += 1) {
        await new Promise(resolve => setTimeout(resolve, 1000));
        if (!mounted.current) return;
        exercise = await recoveryApi.exercise(exercise.id);
      }
      if (!mounted.current) return;
      if (exercise.status === "RUNNING") setState({ kind: "still-running" });
      else {
        const evidence = await recoveryApi.evidence(exercise);
        if (!mounted.current) return;
        setState({ kind: "evidence", exercise, evidence });
        announce("Exercise " + statusLabels[exercise.status].toLowerCase() + ".");
      }
    } catch (error) {
      if (mounted.current) setState({ kind: "error", message: error.message });
    } finally {
      if (mounted.current) { setApproved(false); setRunning(false); }
    }
  }

  return <section className="exercise">
    <h5>Controlled recovery exercise</h5>
    <label className="checkline"><input ref={approval} type="checkbox" checked={approved} disabled={running}
      onChange={event => setApproved(event.target.checked)} />Approve use of the isolated synthetic fixture</label>
    <button className="primary" type="button" disabled={!approved || running} onClick={start}>Run exercise</button>
    <div className="exercise-output">
      {state.kind === "saved-loading" && <LoadingState label="Checking for saved exercise evidence." />}
      {state.kind === "validating" && <LoadingState label="Validating backup and recovered artifacts." />}
      {state.kind === "empty" && <p className="muted">No saved exercise evidence for this workload.</p>}
      {state.kind === "still-running" && <p>The exercise is still running.</p>}
      {state.kind === "saved-error" && <Feedback kind="error-state" title="Saved evidence unavailable"
        message={state.message} label="Retry evidence" action={() => setRetry(value => value + 1)} />}
      {state.kind === "error" && <Feedback kind="error-state" title="Exercise unavailable"
        message={state.message} label="Return to exercise approval" action={() => approval.current?.focus()} />}
      {state.kind === "evidence" && <MeasuredEvidence exercise={state.exercise} evidence={state.evidence} />}
    </div>
  </section>;
}
