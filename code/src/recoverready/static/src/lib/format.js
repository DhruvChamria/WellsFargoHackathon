export const statusLabels = {
  MET: "Met", AT_RISK: "At risk", FAILED: "Failed", BLOCKED: "Blocked", PASSED: "Passed", RUNNING: "Running",
};
export const phaseLabels = {
  dependency_wait: "Dependency wait", queue: "Queue", retrieval: "Retrieval",
  transfer: "Transfer", processing: "Recovery processing", validation: "Validation",
};
const reasonLabels = {
  CHAIN_UNPROVEN: "Full backup ancestry is unverified",
  INTEGRITY_FAILED: "Integrity check failed",
  INTEGRITY_UNKNOWN: "Integrity is unverified",
  SCAN_SUSPICIOUS: "Scan flagged the copy",
  SCAN_UNKNOWN: "Clean scan evidence is missing",
  AFTER_COMPROMISE: "Point falls inside the compromise window",
  IMMUTABILITY_REQUIRED: "An approved immutable copy is required",
  COPY_ISOLATION_REQUIRED: "Confirmed isolated copy required",
  NO_AVAILABLE_SOURCE: "Source is unavailable",
  CAPACITY_SHORT: "Insufficient available capacity",
  DEPENDENCY_CYCLE: "Dependency cycle",
  DEPENDENCY_BLOCKED: "Prerequisite blocked",
  TARGET_DISABLED: "Target is disabled",
  TYPE_MISMATCH: "Incompatible destination type",
  PLATFORM_MISMATCH: "Incompatible workload platform",
  SITE_OUTAGE: "Destination is affected by the incident",
  NO_SLOT: "No recovery slot",
  NO_BANDWIDTH: "No available bandwidth",
  RPO_EXCEEDED: "Data loss exceeds the objective",
  RTO_EXCEEDED: "Completion exceeds the objective",
  RTO_MARGIN: "Timing sensitivity crosses the objective",
};

export function textFor(reason) {
  return reasonLabels[reason] || reason.toLowerCase().replaceAll("_", " ");
}

export function seconds(value) {
  if (value === null || value === undefined) return "Unavailable";
  if (value < 60) return value + " s";
  if (value < 3600) return Math.floor(value / 60) + " min" + (value % 60 ? " " + value % 60 + " s" : "");
  return (value / 3600).toLocaleString(undefined, { maximumFractionDigits: 1 }) + " h";
}

export function metLabel(status, chainAssumed) {
  const label = statusLabels[status] || "Unavailable";
  return status === "MET" && chainAssumed ? label + " (assuming chain complete)" : label;
}

export function timeStamp(value) {
  return value ? value.replace("T", " ").replace(/Z|\+00:00$/, " UTC") : "Unavailable";
}

export const workloadAnchor = id => "result-" + id;
