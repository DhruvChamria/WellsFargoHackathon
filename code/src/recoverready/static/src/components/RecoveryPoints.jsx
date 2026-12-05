"use client";

import { useEffect, useRef, useState } from "react";
import { recoveryApi } from "../lib/api";
import { textFor, timeStamp } from "../lib/format";
import { ActionButton, DataRow, EvidenceTable } from "./Primitives";

export default function RecoveryPoints({ runId, workload, targetName, announce }) {
  const [decisions, setDecisions] = useState(workload.decisions);
  const [state, setState] = useState({ pending: false, complete: false, error: "" });
  const summary = useRef(null);
  useEffect(() => { if (state.complete) summary.current?.focus(); }, [state.complete]);

  async function showMore() {
    setState({ pending: true, complete: false, error: "" });
    try {
      const page = await recoveryApi.decisions(runId, workload.workload_id, decisions.length);
      setDecisions([...decisions, ...page.items]);
      setState({ pending: false, complete: decisions.length + page.items.length >= page.total, error: "" });
      announce("More candidate points loaded.");
    } catch (error) {
      setState({ pending: false, complete: false, error: error.message });
    }
  }

  return <details open={workload.status === "BLOCKED"}>
    <summary ref={summary}>{"Recovery point decisions (" + workload.decision_count + ")"}</summary>
    <EvidenceTable labels={["Recovery point", "Source", "Point decision", "Destination checks"]} caption="Candidate evidence">
      {decisions.map(point => <DataRow key={point.point_id} values={[
        point.point_id + " · " + timeStamp(point.created),
        targetName(point.source_id),
        [point.state?.replaceAll("_", " "), point.reasons.map(code => textFor(code) + " (" + code + ")").join(". ") ||
          "Approved by trust rules"].filter(Boolean).join(" · "),
        point.targets.map(item => targetName(item.target_id) + (item.reasons.length
          ? " — " + item.reasons.map(code => textFor(code) + " (" + code + ")").join(", ") : " — eligible")).join(". ") || "Unavailable",
      ]} />)}
    </EvidenceTable>
    {!workload.decision_count && <p className="muted">No candidate passed to evaluation.</p>}
    {workload.failed_jobs.length > 0 && <details>
      <summary>Recent incomplete backup jobs</summary>
      <EvidenceTable labels={["Job", "Status", "End time (UTC)", "Error code"]} caption="Job history">
        {workload.failed_jobs.map(item => <DataRow key={item.job_id}
          values={[item.job_id, item.status, timeStamp(item.ended), item.error_code || "Unavailable"]} />)}
      </EvidenceTable>
    </details>}
    {workload.decision_count > workload.decisions.length && <>
      <ActionButton onClick={showMore} hidden={state.complete} disabled={state.pending}>
        {state.pending ? "Loading points…" : state.error ? "Retry loading points" : "Show more points"}
      </ActionButton>
      <p className="error" role="alert" hidden={!state.error}>{state.error}</p>
    </>}
  </details>;
}
