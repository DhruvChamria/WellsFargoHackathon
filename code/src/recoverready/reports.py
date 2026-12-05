"""Render an escaped owner brief and engineer appendices from a saved run."""

from html import escape
import json


def text(value) -> str:
    return escape("Unavailable" if value is None else str(value), quote=True)


def met_label(status, chain_assumed) -> str:
    # A MET verdict that only holds because the backup chain is assumed complete, not proven,
    # must never be printed as a plain, unconditional MET.
    return status + " (assuming chain complete)" if status == "MET" and chain_assumed else status


def report_html(run: dict, decisions: dict, exercises: list[dict]) -> str:
    workloads = run["workloads"]
    rows = []
    sections = []
    for item in workloads:
        key = item["workload_id"]
        chain_assumed = item.get("chain_assumed", False)
        rows.append(
            "<tr>" + "".join(f"<td>{text(value)}</td>" for value in (
                item["name"], met_label(item["status"], chain_assumed), item["point_id"], item["target_id"],
                item["loss_s"], met_label(item["rpo_status"], chain_assumed), item["completion_s"],
                met_label(item["rto_status"], chain_assumed), item["bottleneck"],
            )) + "</tr>"
        )
        lines = []
        for candidate in decisions.get(key, []):
            targets = "; ".join(
                f"{row['target_id']} ({', '.join(row['reasons']) or 'eligible'})"
                for row in candidate["targets"]
            )
            lines.append(
                "<tr>" + "".join(f"<td>{text(value)}</td>" for value in (
                    candidate["point_id"], candidate["created"], candidate["source_id"],
                    ", ".join(candidate["reasons"]) or "eligible point", targets,
                )) + "</tr>"
            )
        phases = "".join(f"<li>{text(name.replace('_',' '))} {text(value)} s</li>" for name, value in (
            item["phases"] or {}
        ).items())
        sections.append(
            f"<details><summary>{text(item['name'])} engineering detail</summary>"
            f"<p>{text(', '.join(item['reasons']) or 'Plan eligible')}</p>"
            f"<p>Point {text(item['point_time'])}. Start {text(item['start_s'])} s. "
            f"Upper sensitivity {text(item['upper_completion_s'])} s. Transfer {text(item['transfer_bytes'])} bytes. "
            f"Bandwidth {text(item['bandwidth_mbps'])} Mbps. Overlapping jobs {text(item['concurrent_jobs'])}. "
            f"Reserved storage {text(item['target_reserved_bytes'])} bytes.</p><ul>{phases}</ul>"
            "<table><caption>Recovery point decisions</caption><thead><tr><th>Point</th><th>Time (UTC)</th>"
            "<th>Source</th><th>Trust</th><th>Destination decisions</th></tr></thead>"
            f"<tbody>{''.join(lines)}</tbody></table></details>"
        )

    action_items = "".join(f"<li>{text(action)}</li>" for action in run["actions"])
    if not action_items:
        action_items = "<li>Validate the selected plan in an approved synthetic exercise.</li>"
    assumptions = "".join(f"<li>{text(warning)}</li>" for warning in run["warnings"])
    evidence = []
    for item in exercises:
        proof = json.loads(item["evidence_json"]) if item.get("evidence_json") else None
        evidence.append(
            f"<h3>Exercise {text(item['id'])}</h3><p>{text(item['status'])}. "
            f"Measured fixture runtime {text(proof.get('elapsed_s') if proof else None)} s.</p>"
            + (f"<pre>{text(json.dumps(proof, indent=2))}</pre>" if proof else "")
        )
    return (
        "<!doctype html><html lang='en'><meta charset='utf-8'><title>RecoverReady evidence report</title>"
        "<style>body{font:16px/1.5 system-ui;max-width:78rem;margin:3rem auto;padding:0 1.5rem;color:#152c3c}"
        "h1,h2{line-height:1.15}table{border-collapse:collapse;width:100%}td,th{padding:.5rem;border-bottom:"
        "1px solid #bac9d4;text-align:left;vertical-align:top}details{margin:1rem 0}pre{overflow-wrap:anywhere;"
        "white-space:pre-wrap}caption{text-align:left;font-weight:700}</style>"
        f"<h1>{text(run['scenario_name'])}</h1><p>Run {text(run['id'])} · Incident {text(run['incident_time'])}</p>"
        f"<h2>Management summary</h2><p>Overall status <strong>"
        f"{text(met_label(run['aggregate_status'], any(item.get('chain_assumed') for item in workloads)))}"
        "</strong>. "
        f"{run['coverage']['scheduled']} of {run['coverage']['total']} workloads scheduled"
        + (f" ({run['coverage']['blocked']} blocked: {text(', '.join(run['coverage']['blocked_workload_ids']))})."
           if run['coverage']['blocked'] else ".")
        + " Any estimated time below covers only the scheduled workloads, not the blocked ones. "
          "Workload owners should review the actions below.</p>"
        f"<ul>{action_items}</ul><h2>Workload decisions</h2><table><caption>Estimated outcomes in seconds</caption>"
        "<thead><tr><th>Workload</th><th>Status</th><th>Point</th><th>Target</th><th>Data loss</th><th>RPO</th>"
        f"<th>Completion</th><th>RTO</th><th>Bottleneck</th></tr></thead><tbody>{''.join(rows)}</tbody></table>"
        f"<h2>Exercise evidence</h2>{''.join(evidence) or '<p>No exercise was recorded for this run.</p>'}"
        f"<h2>Technical appendix</h2><p>Model {text(run['model_version'])} · Catalog {text(run['catalog_version'])}</p>"
        f"<p>Dependency schedule {text(', '.join(run['schedule']) or 'Unavailable')}</p><ul>{assumptions}</ul>"
        f"{''.join(sections)}<details><summary>Effective inputs</summary>"
        f"<pre>{text(json.dumps(run['effective_inputs'], indent=2))}</pre></details></html>"
    )
