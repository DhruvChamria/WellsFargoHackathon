"""Render an escaped owner brief and engineer appendices from a saved run."""

from html import escape
import json


def text(value) -> str:
    return escape("Unavailable" if value is None else str(value), quote=True)


def met_label(status, chain_assumed) -> str:
    # A MET verdict that only holds because the backup chain is assumed complete, not proven,
    # must never be printed as a plain, unconditional MET.
    return status + " (assuming chain complete)" if status == "MET" and chain_assumed else status


def impact_html(item: dict) -> str:
    impact = item.get("impact")
    if not impact:
        return ""
    details = [impact["next_action"], f"Action owner: {impact['owner_role']}"]
    nominal = impact["rto_overrun_s"]
    details.append("Time to usable is unavailable." if nominal is None else f"Nominal RTO overrun: {nominal} s.")
    if impact["sensitivity_overrun_s"]:
        details.append(f"Upper sensitivity RTO overrun: {impact['sensitivity_overrun_s']} s.")
    if item.get("bottleneck"):
        details.append("Dominant delay: " + item["bottleneck"].replace("_", " "))
    for key, label in (("blocked_in_run", "Blocked dependents"), ("potential_downstream", "Potential downstream impact")):
        if impact[key]:
            details.append(f"{label}: {', '.join(impact[key])}")
    if impact["customer_journey"]:
        details.append("Customer action at risk: " + impact["customer_journey"])
    for host in item.get("host_shortfalls", []):
        def gb(value):
            return f"{value / 10**9:.3f}"

        details.append(
            f"{host['target_id']} host: {gb(host['required_bytes'])} GB required, "
            f"{gb(host['available_bytes'])} GB free before reservations, "
            f"{gb(host['reserved_bytes'])} GB reserved, {gb(host['shortfall_bytes'])} GB short."
        )
    return f"<h3>{text(item['name'])} impact and next action</h3><ul>" + "".join(
        f"<li>{text(detail)}</li>" for detail in details
    ) + "</ul>"


def checks_html(run: dict) -> str:
    """Research checks saved with the run. Older saved runs have none."""
    analysis = run.get("analysis")
    if not analysis:
        return ""
    measures, base, repro = analysis["measures"], analysis["baseline_newest_first"], analysis["reproducibility"]
    summary = [
        f"RPO met {measures['rpo_met']}, RTO met {measures['rto_met']}, both met {measures['both_met']} "
        f"of {measures['workloads']} workloads.",
        f"The newest backup fails a trust or access check for "
        f"{base['newest_point_fails_trust_checks']} of {base['compared']} workloads with a point to compare.",
        f"Sequential {analysis['timing']['sequential_s']} s; critical path {analysis['timing']['critical_path_s']} s.",
        *(
            [
                f"Bruneau resilience integral: loss {rc['resilience_loss_s']} s, "
                f"index {rc['resilience_index']}, final availability {int(round(rc['final_availability'] * 100))}%"
                + (f", Tier-1 complete at {rc['time_to_tier1_complete_s']} s"
                   if rc.get("time_to_tier1_complete_s") is not None else "")
                + " (configurable tier weights 3/2/1)."
            ]
            if (rc := analysis.get("resilience_curve")) else []
        ),
        "No production connection and no actual restore. Validation after restore was not run.",
        f"Input digest {repro['input_digest']}; model {repro['model_version']}.",
    ]
    rows = []
    for item in run["workloads"]:
        info = item.get("insights") or {}
        notes = [info[key] for key in ("explanation", "residency_warning", "business_readiness", "assumed_replica")
                 if key in info]
        if info.get("guardrails"):
            notes.append("Guardrails: " + "; ".join(f"{g['name']} {g['result']}" for g in info["guardrails"]) + ".")
        drift = info.get("drift", {})
        if drift.get("state") == "DRIFT":
            notes.append(f"{drift['missed_intervals']} backup interval(s) missed before the incident.")
        if "single_blocker" in info:
            notes.append(f"Only blocker: {info['single_blocker']['code']}.")
        if "unlocated_replicas" in info:
            notes.append(info["unlocated_replicas"]["note"])
        if "point_in_time" in info:
            pit = info["point_in_time"]
            pit_state = "available" if pit.get("exact_point_in_time") == "AVAILABLE" else "unavailable"
            notes.append(f"Exact point-in-time recovery {pit_state}. " + pit["reason"])
        if info.get("dependent_delays"):
            dep_str = ", ".join(
                f"{d['name']} (wait {d['dependency_wait_s']} s)" if d["dependency_wait_s"] is not None
                else f"{d['name']} ({d['status']})"
                for d in info["dependent_delays"]
            )
            notes.append(f"Downstream dependent delays: {dep_str}.")
        if info.get("degraded_components"):
            deg_str = ", ".join(f"{c['component_id']} ({c['type']} on {c['target_id']})" for c in info["degraded_components"])
            notes.append(f"Advisory — degraded components on route: {deg_str}.")
        if info.get("transaction_watermark"):
            tx = info["transaction_watermark"]
            dup = tx.get("duplicate_idempotency_keys", 0)
            notes.append(
                f"Transaction watermark: {tx['posted']} posted, {tx['failed']} failed"
                + (f", {dup} duplicate idempotency key(s) caught" if dup else "")
                + f" (latest {tx['latest_posted_at']})."
            )
        if info.get("pert_risk"):
            pr = info["pert_risk"]
            notes.append(
                f"PERT RTO risk: breach probability {round(pr['rto_breach_probability'] * 100, 1)}% "
                f"(expected {pr['expected_s']} s, σ={pr['stddev_s']} s, headroom {pr['rto_headroom_s']} s)."
            )
        if info.get("cpm_slack"):
            sl = info["cpm_slack"]
            notes.append(
                f"CPM slack: total float {sl['total_float_s']} s, free float {sl['free_float_s']} s"
                + (" (critical path)." if sl["on_critical_path"] else ".")
            )
        if info.get("minimal_recourse"):
            notes.append("Minimal recourse: " + info["minimal_recourse"]["summary"])
        if info.get("queued_behind"):
            notes.append("Queued behind: " + ", ".join(info["queued_behind"]) + ".")
        base_pt = info.get("baseline_newest_first")
        if base_pt and base_pt.get("extra_rpo_cost_s"):
            notes.append(
                f"Safety-over-recency RPO cost: +{base_pt['extra_rpo_cost_s']} s by skipping newest point "
                f"{base_pt['point_id']} ({', '.join(base_pt.get('reasons') or ['infeasible'])})."
            )
        if "business_deadline" in info:
            met = info["business_deadline"]["met"]
            notes.append(f"Business deadline {info['business_deadline']['minutes']} min: "
                         + ("unknown" if met is None else "met" if met else "missed") + ".")
        if info.get("validation_profile"):
            notes.append("Validation still required: " + ", ".join(info["validation_profile"]) + ".")
        rows.append(f"<h3>{text(item['name'])}</h3><ul>" + "".join(f"<li>{text(note)}</li>" for note in notes) + "</ul>")
    return ("<h2>Recovery checks</h2><ul>" + "".join(f"<li>{text(line)}</li>" for line in summary) + "</ul>"
            + "".join(rows) + "<h2>Failure-mode checklist</h2><ul>" + "".join(
                f"<li>{text(m['id'])} {text(m['name'])}: {text(m['coverage'])}. {text(m['finding'])}</li>"
                for m in analysis.get("failure_modes", [])) + "</ul>")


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
        backup = (proof or {}).get("backup") or {}
        repository = (
            f"{backup.get('repository_check', 'Recorded')} · Snapshot {backup['snapshot_id'][:12]}"
            if backup.get("snapshot_id") else "Unavailable"
        )
        entropy = (proof or {}).get("entropy_screen")
        entropy_html = (
            f"<p>Shannon entropy screen (ShieldFS/UNVEIL): max {text(entropy['max_entropy_bits'])} bits/byte "
            f"(threshold &le; {text(entropy['threshold_bits'])}, {text(entropy['files_checked'])} structured files checked).</p>"
            if entropy else ""
        )
        provenance = (
            f"<p>Restic repository check: {text(repository)}.</p>"
            f"<p>Synthetic rehearsal validation: {text(proof.get('materialization_source'))}.</p>"
            f"{entropy_html}"
            if proof else ""
        )
        evidence.append(
            f"<h3>Exercise {text(item['id'])}</h3><p>{text(item['status'])}. "
            f"Measured fixture runtime {text(proof.get('elapsed_s') if proof else None)} s.</p>"
            + provenance + (f"<pre>{text(json.dumps(proof, indent=2))}</pre>" if proof else "")
        )
    dataset = run.get("dataset")
    dataset_html = (
        f"<p>Dataset {text(dataset['label'])} · Archive SHA-256 <code>{text(dataset['archive_sha256'])}</code></p>"
        if dataset else ""
    )
    return (
        "<!doctype html><html lang='en'><meta charset='utf-8'><title>RecoverReady evidence report</title>"
        "<style>body{font:16px/1.5 system-ui;max-width:78rem;margin:3rem auto;padding:0 1.5rem;color:#152c3c}"
        "h1,h2{line-height:1.15}table{border-collapse:collapse;width:100%}td,th{padding:.5rem;border-bottom:"
        "1px solid #bac9d4;text-align:left;vertical-align:top}details{margin:1rem 0}pre{overflow-wrap:anywhere;"
        "white-space:pre-wrap}caption{text-align:left;font-weight:700}</style>"
        f"<h1>{text(run['scenario_name'])}</h1><p>Run {text(run['id'])} · Incident {text(run['incident_time'])}</p>"
        f"{dataset_html}<h2>Management summary</h2><p>Overall status <strong>"
        f"{text(met_label(run['aggregate_status'], any(item.get('chain_assumed') for item in workloads)))}"
        "</strong>. "
        f"{run['coverage']['scheduled']} of {run['coverage']['total']} workloads scheduled"
        + (f" ({run['coverage']['blocked']} blocked: {text(', '.join(run['coverage']['blocked_workload_ids']))})."
           if run['coverage']['blocked'] else ".")
        + " Any estimated time below covers only the scheduled workloads, not the blocked ones. "
          "Workload owners should review the actions below.</p>"
        f"<ul>{action_items}</ul>{''.join(impact_html(item) for item in workloads)}"
        "<h2>Workload decisions</h2><table><caption>Estimated outcomes in seconds</caption>"
        "<thead><tr><th>Workload</th><th>Status</th><th>Point</th><th>Target</th><th>Data loss</th><th>RPO</th>"
        f"<th>Completion</th><th>RTO</th><th>Bottleneck</th></tr></thead><tbody>{''.join(rows)}</tbody></table>"
        f"{checks_html(run)}<h2>Exercise evidence</h2>{''.join(evidence) or '<p>No exercise was recorded for this run.</p>'}"
        f"<h2>Technical appendix</h2><p>Model {text(run['model_version'])} · Catalog {text(run['catalog_version'])}</p>"
        f"<p>Dependency schedule {text(', '.join(run['schedule']) or 'Unavailable')}</p><ul>{assumptions}</ul>"
        f"{''.join(sections)}<details><summary>Effective inputs</summary>"
        f"<pre>{text(json.dumps(run['effective_inputs'], indent=2))}</pre></details></html>"
    )
