import { seconds, workloadAnchor } from "../lib/format";
import { Badge, EvidenceTable } from "./Primitives";

export default function WorkloadBriefing({ workloads }) {
  return <section className="report-index">
    <h4>Workload briefing</h4>
    <EvidenceTable labels={["Workload", "Decision", "Recovery point", "Estimated data loss", "Estimated downtime"]}
      caption="Recovery decisions by workload" captionClass="sr-only">
      {workloads.map(workload => <tr key={workload.workload_id}>
        <td><a href={"#" + workloadAnchor(workload.workload_id)}>{workload.name}</a></td>
        <td><Badge status={workload.status} suffix={workload.status === "MET" && workload.chain_assumed ? "(assuming chain complete)" : ""} /></td>
        <td>{workload.point_id || "Unavailable"}</td>
        <td>{seconds(workload.loss_s)}</td><td>{seconds(workload.completion_s)}</td>
      </tr>)}
    </EvidenceTable>
  </section>;
}
