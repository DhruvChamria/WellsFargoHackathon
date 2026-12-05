// Next.js proxies these same-origin paths to NEXT_PUBLIC_API_BASE_URL.
const api = "/api/v1";
const runPath = id => api + "/runs/" + encodeURIComponent(id);
const exercisePath = id => api + "/exercises/" + encodeURIComponent(id);

function evidenceUrl(exercise) {
  const url = exercise.evidence_url;
  if (!url?.startsWith(api + "/exercises/")) throw new Error("The request could not be completed.");
  return url;
}

export function idempotencyKey() {
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), byte => byte.toString(16).padStart(2, "0")).join("");
}

async function request(url, payload, key) {
  const options = payload === undefined ? {} : {
    method: "POST",
    headers: { "Content-Type": "application/json", "Idempotency-Key": key || idempotencyKey() },
    body: JSON.stringify(payload),
  };
  let response;
  try { response = await fetch(url, options); }
  catch { throw new Error("Could not connect to the simulator. Check the connection and try again."); }
  const result = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(result.message || "The request could not be completed.");
  return result;
}

function datasetQuery(datasetId) {
  return datasetId && datasetId !== "organizer" ? "dataset_id=" + encodeURIComponent(datasetId) : "";
}

export const recoveryApi = {
  catalog(datasetId) {
    const query = datasetQuery(datasetId);
    return request(api + "/catalog" + (query ? "?" + query : ""));
  },
  candidatePoints(workloadId, datasetId) {
    const dataset = datasetQuery(datasetId);
    return request(api + "/catalog/workloads/" + encodeURIComponent(workloadId) + "/points?limit=200" +
      (dataset ? "&" + dataset : ""));
  },
  createRun(payload, key, datasetId) {
    return request(api + "/runs", datasetQuery(datasetId) ? { ...payload, dataset_id: datasetId } : payload, key);
  },
  run: id => request(runPath(id)),
  decisions: (id, workloadId, offset) => request(runPath(id) + "/workloads/" + encodeURIComponent(workloadId) +
    "/decisions?offset=" + offset + "&limit=20"),
  compare: payload => request(api + "/compare", payload),
  readiness: () => request(api + "/readiness"),
  drills: () => request(api + "/drills"),
  drill: (name, variant) => request(api + "/drills/" + encodeURIComponent(name), { variant }),
  verifyAudit: () => request(api + "/audit/verify"),
  runbookUrl: id => runPath(id) + "/runbook",
  reportUrl: id => runPath(id) + "/report",
  exercises: id => request(runPath(id) + "/exercises"),
  createExercise: (runId, workloadId) => request(api + "/exercises",
    { run_id: runId, workload_id: workloadId, approved: true }),
  exercise: id => request(exercisePath(id)),
  evidence: exercise => request(evidenceUrl(exercise)),
  evidenceUrl,
};
