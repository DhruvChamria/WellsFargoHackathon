"use client";

import { useEffect, useRef, useState } from "react";
import { idempotencyKey, recoveryApi } from "../lib/api";
import { statusLabels } from "../lib/format";
import IncidentPlanner from "./IncidentPlanner";
import RecoveryResults from "./RecoveryResults";
import Shell from "./Shell";
import { ActionButton, Feedback, LoadingState } from "./Primitives";

export default function FieldReport() {
  const [catalog, setCatalog] = useState(null);
  const [catalogState, setCatalogState] = useState("loading");
  const [catalogError, setCatalogError] = useState("");
  const [catalogRetry, setCatalogRetry] = useState(0);
  const [restoredRequest, setRestoredRequest] = useState(null);
  const [catalogSwitch, setCatalogSwitch] = useState({ kind: "idle" });
  const [initialScenario, setInitialScenario] = useState("");
  const [runData, setRunData] = useState(null);
  const [planState, setPlanState] = useState({ kind: "idle" });
  const [announcement, setAnnouncement] = useState("");
  const resultHeading = useRef(null);
  const banner = useRef(null);
  const scenarioField = useRef(null);
  const retryPlanButton = useRef(null);
  const inFlight = useRef(false);
  const motion = useRef(null);

  useEffect(() => {
    if (!window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      import("motion/mini").then(module => { motion.current = module; }).catch(() => {});
    }
  }, []);

  useEffect(() => {
    let current = true;
    setCatalogState("loading");
    async function load() {
      try {
        let loaded = await recoveryApi.catalog();
        if (!current) return;
        if (!loaded.scenarios.length) { setCatalogState("empty"); return; }
        setCatalog(loaded);
        let restored = null;
        const saved = new URLSearchParams(window.location.search).get("run");
        if (saved) {
          try {
            restored = await recoveryApi.run(saved);
            if (restored.dataset?.id && restored.dataset.id !== loaded.dataset?.id) {
              loaded = await recoveryApi.catalog(restored.dataset.id);
            }
          }
          catch (error) {
            restored = null;
            if (current) setPlanState({ kind: "saved-error", message: error.message });
          }
        }
        if (!current) return;
        setCatalog(loaded);
        const id = restored && loaded.scenarios.some(scenario => scenario.id === restored.scenario_id)
          ? restored.scenario_id : loaded.defaults.scenario_id;
        setInitialScenario(id);
        if (restored) {
          setRestoredRequest({
            ...restored.effective_inputs?.request,
            workload_ids: restored.effective_inputs?.requested,
          });
          setRunData({ run: restored, focus: false });
        }
        setCatalogState("ready");
      } catch (error) {
        if (current) { setCatalogError(error.message); setCatalogState("error"); }
      }
    }
    load();
    return () => { current = false; };
  }, [catalogRetry]);

  useEffect(() => {
    if (!runData) return;
    window.history.replaceState({}, "", "/?run=" + encodeURIComponent(runData.run.id));
    if (runData.focus) {
      resultHeading.current?.focus();
      if (banner.current && !window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
        motion.current?.animate(banner.current, { opacity: [0.7, 1] }, { duration: 0.24 });
      }
      setAnnouncement("Recovery plan complete. " + statusLabels[runData.run.aggregate_status] + ".");
    }
  }, [runData]);

  useEffect(() => {
    if (planState.kind === "error") retryPlanButton.current?.focus();
  }, [planState]);

  async function submit(payload, key = idempotencyKey()) {
    if (inFlight.current) return;
    inFlight.current = true;
    setPlanState({ kind: "loading" });
    try {
      const run = await recoveryApi.createRun(payload, key, catalog?.dataset?.id);
      setRunData(previous => ({ run, previous: previous?.run, focus: true }));
      setPlanState({ kind: "idle" });
    } catch (error) {
      setPlanState({ kind: "error", message: error.message, payload, key });
    } finally {
      inFlight.current = false;
    }
  }

  async function changeCatalog(id) {
    setCatalogSwitch({ kind: "loading" });
    try {
      const next = await recoveryApi.catalog(id);
      if (!next.scenarios.length) throw new Error("This catalog contains no scenarios.");
      setCatalog(next);
      setCatalogSwitch({ kind: "idle" });
      return next;
    } catch (error) {
      setCatalogSwitch({ kind: "error", message: error.message, id });
      return null;
    }
  }

  const retryCatalog = () => setCatalogRetry(value => value + 1);
  const catalogFeedback = catalogState === "empty" ? <Feedback kind="empty" title="No scenarios available"
    message="Load a scenario catalog in the simulator, then check again." label="Check for scenarios" action={retryCatalog} />
    : catalogState === "error" ? <Feedback kind="error-state" title="Catalog unavailable"
      message={catalogError} label="Retry catalog" action={retryCatalog} /> : null;
  const ready = catalogState === "ready";
  const pending = planState.kind === "loading";
  const hideResult = pending || planState.kind === "error";
  const run = runData?.run;
  const counts = catalog?.organizer_counts;
  return <Shell runId={run?.id}>
    <div id="workbench">
      <header className="page-heading"><h1>Recovery field report</h1><p>Review usable backups, recovery time, and blockers for an incident.</p></header>
      <div className="layout">
        <IncidentPlanner catalog={catalog} defaultId={initialScenario} ready={ready} loading={catalogState === "loading"}
          feedback={catalogFeedback} pending={pending} scenarioRef={scenarioField} submit={submit}
          restored={restoredRequest} changeCatalog={changeCatalog} catalogSwitch={catalogSwitch} />
        <section className="result" id="result" aria-labelledby="result-heading">
          <div className="result-title">
            <h2 id="result-heading" tabIndex={-1} ref={resultHeading}>Recovery decision</h2>
            <a id="download-report" className="button secondary" hidden={!run || hideResult}
              href={run ? recoveryApi.reportUrl(run.id) : undefined} download>Download report</a>
          </div>
          <p id="announcement" className="sr-only" role="status">{announcement}</p>
          <div id="run-state" hidden={planState.kind === "idle"}>
            {pending && <LoadingState label="Planning recovery." />}
            {planState.kind === "saved-error" && <Feedback kind="error-state" title="Saved run unavailable"
              message={planState.message} label="Reload saved run" action={() => window.location.reload()} />}
            {planState.kind === "error" && <Feedback kind="error-state" title="Plan unavailable" message={planState.message}
              label="Retry this plan" action={() => submit(planState.payload, planState.key)} actionRef={retryPlanButton} />}
          </div>
          <div id="plan-output" aria-busy={pending} hidden={hideResult}>
            {run ? <RecoveryResults key={run.id} run={run} previous={runData.previous} catalog={catalog} bannerRef={banner} announce={setAnnouncement} />
              : <div className="empty decision-empty">
                <h3>No recovery plan yet</h3>
                <p>Plan the selected incident to see which copies are usable and whether recovery meets your objectives.</p>
                <ActionButton id="choose-scenario" disabled={!ready} onClick={() => scenarioField.current?.focus()}>Go to scenario</ActionButton>
              </div>}
          </div>
          <dl className="catalog-strip" id="catalog-strip" hidden={!counts}>
            <div><dt>Workloads</dt><dd id="total-workloads">{counts?.workloads.toLocaleString()}</dd></div>
            <div><dt>Backup jobs</dt><dd id="total-jobs">{counts?.jobs.toLocaleString()}</dd></div>
            <div><dt>Recovery points</dt><dd id="total-points">{counts?.points.toLocaleString()}</dd></div>
          </dl>
          <details className="catalog" id="catalog-details" hidden={!ready}>
            <summary>Catalog source</summary><p id="catalog-provenance" className="muted">{catalog?.provenance}</p>
            <p className="muted catalog-hash">{catalog?.dataset?.label} ? SHA-256 {catalog?.dataset?.archive_sha256}</p>
          </details>
        </section>
      </div>
    </div>
    <div id="design-page" hidden />
  </Shell>;
}
