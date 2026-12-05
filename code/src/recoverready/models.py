"""Typed catalog records and public API boundaries."""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

Status = Literal["MET", "AT_RISK", "FAILED", "BLOCKED"]
Availability = Literal["available", "affected", "unavailable"]
DatasetId = Literal["organizer", "replay_baseline", "replay_integrity_failed"]
Identifier = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")]
PositiveMinutes = Annotated[int, Field(ge=1, le=525600)]


@dataclass(frozen=True, slots=True)
class Workload:
    id: str
    name: str
    application: str
    environment: str
    platform: str
    priority: int
    size_bytes: int
    rpo_minutes: int
    rto_minutes: int
    owner: str
    region: str
    fixture: str | None = None
    validator: bool = True


@dataclass(frozen=True, slots=True)
class Policy:
    id: str
    workload_id: str
    name: str
    frequency: str
    interval_hours: float
    retention_days: int
    backup_type: str
    full_backup_day: str
    encryption: bool
    immutability: bool
    verification: bool
    enabled: bool


@dataclass(frozen=True, slots=True)
class Job:
    id: str
    workload_id: str
    policy_id: str
    source_id: str
    start: datetime
    end: datetime
    status: str
    backup_type: str
    stored_bytes: int
    duration_minutes: float
    error_code: str | None


@dataclass(frozen=True, slots=True)
class Point:
    id: str
    workload_id: str
    job_id: str
    created: datetime
    backup_type: str
    stored_bytes: int
    integrity: str
    scan: str
    immutable: bool
    replicated: bool
    isolated_copy: bool
    complete: bool = False
    fixture_version: int | None = None


@dataclass(frozen=True, slots=True)
class Target:
    id: str
    name: str
    kind: str
    region: str
    capacity_bytes: int
    used_bytes: int
    available_bytes: int
    bandwidth_mbps: float
    slots: int
    isolated: bool
    immutable: bool
    enabled: bool
    platforms: tuple[str, ...] = ()
    destinations: bool = True
    network_available: bool = True
    credential_available: bool = True
    host_available_bytes: int | None = None
    dns_available: bool = True
    host_reachable: bool = True
    compute_available: bool = True
    storage_available: bool = True
    image_registry_available: bool = True
    retrieval_seconds: int | None = None


@dataclass(frozen=True, slots=True)
class Scenario:
    id: str
    name: str
    description: str
    kind: str
    incident: datetime
    affected: tuple[str, ...]
    compromise: datetime | None = None
    target_kind: str | None = None
    unavailable_regions: tuple[str, ...] = ()
    unavailable_targets: tuple[str, ...] = ()
    require_immutable: bool = False
    require_verified: bool = False
    require_clean: bool = False
    default_target_gb: dict[str, float] = field(default_factory=dict)
    components_down: dict[str, list[str]] = field(default_factory=dict)
    services_down: tuple[str, ...] = ()
    extra_dependencies: dict[str, list[str]] = field(default_factory=dict)


class StrictPayload(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class WorkloadOverride(StrictPayload):
    rpo_minutes: PositiveMinutes | None = None
    rto_minutes: PositiveMinutes | None = None
    priority: int | None = Field(default=None, ge=1, le=9)
    availability: Availability | None = None


class TargetOverride(StrictPayload):
    available_gb: float | None = Field(default=None, ge=0, le=10**7)
    host_available_gb: float | None = Field(default=None, ge=0, le=10**7)
    bandwidth_mbps: float | None = Field(default=None, ge=0, le=10**6)
    slots: int | None = Field(default=None, ge=0, le=32)
    network_available: bool | None = None
    credential_available: bool | None = None
    dns_available: bool | None = None
    host_reachable: bool | None = None
    compute_available: bool | None = None
    storage_available: bool | None = None
    image_registry_available: bool | None = None
    retrieval_seconds: int | None = Field(default=None, ge=0, le=86400)


class PlanPolicy(StrictPayload):
    """Choices the team could not settle from the data. Defaults are the conservative reading."""
    selection: Literal["security_first", "time_first"] = "security_first"
    retention_boundary: Literal["expired_at_limit", "usable_at_limit"] = "expired_at_limit"
    isolated_copy: Literal["origin_vault_required", "flag_means_vault_replica"] = "origin_vault_required"
    replicated_copy: Literal["origin_required", "flag_means_alternate_replica"] = "origin_required"
    staging_overhead: float = Field(default=0.0, ge=0, le=2)
    ordering: Literal["criticality", "earliest_deadline"] = "criticality"
    bandwidth_sharing: Literal["exclusive_lane", "fair_share"] = "exclusive_lane"
    restore_locality_factor: float = Field(default=1.0, ge=0.1, le=1.0)


class IncidentOverride(StrictPayload):
    """UTC instants such as 2026-11-25T11:56:00Z. Points taken at or after them are rejected."""
    compromise_time: str | None = Field(default=None, max_length=40)
    corruption_time: str | None = Field(default=None, max_length=40)
    deletion_time: str | None = Field(default=None, max_length=40)


class Overrides(StrictPayload):
    workloads: dict[Identifier, WorkloadOverride] = Field(default_factory=dict, max_length=32)
    targets: dict[Identifier, TargetOverride] = Field(default_factory=dict, max_length=32)
    points: dict[Identifier, Literal[False]] = Field(default_factory=dict, max_length=100)
    incident: IncidentOverride | None = None
    services: dict[Literal["key_service", "third_party"], bool] = Field(default_factory=dict)
    dependencies: dict[Identifier, list[Identifier]] = Field(default_factory=dict, max_length=32)
    deadlines: dict[Identifier, PositiveMinutes] = Field(default_factory=dict, max_length=32)


class PlanRequest(StrictPayload):
    scenario_id: Identifier
    dataset_id: DatasetId = "organizer"
    workload_ids: list[Identifier] | None = Field(default=None, min_length=1, max_length=32)
    overrides: Overrides = Field(default_factory=Overrides)
    chain_assumption: Literal["assumed_complete", "strict"] = "assumed_complete"
    policy: PlanPolicy = Field(default_factory=PlanPolicy)

    @field_validator("workload_ids")
    @classmethod
    def unique_ids(cls, value: list[str] | None) -> list[str] | None:
        if value and len(value) != len(set(value)):
            raise ValueError("workload IDs must be unique")
        return value


class DrillRequest(StrictPayload):
    variant: Literal["baseline", "failure"] = "baseline"


class ExerciseRequest(StrictPayload):
    run_id: Identifier
    workload_id: Identifier
    approved: bool = False


class PhaseTimes(BaseModel):
    dependency_wait: int
    queue: int
    retrieval: int
    transfer: int
    processing: int
    validation: int


class TargetDecision(BaseModel):
    target_id: str
    reasons: list[str]


class PointDecision(BaseModel):
    point_id: str
    created: str
    source_id: str
    stored_bytes: int
    reasons: list[str]
    targets: list[TargetDecision]
    state: str = ""


class DatasetInfo(BaseModel):
    id: DatasetId
    label: str
    archive_sha256: str
    seed: int | None = None


class HostShortfall(BaseModel):
    target_id: str
    required_bytes: int
    available_bytes: int
    reserved_bytes: int
    shortfall_bytes: int


class WorkloadImpact(BaseModel):
    owner_role: str
    rto_overrun_s: int | None
    sensitivity_overrun_s: int | None
    blocked_in_run: list[str]
    potential_downstream: list[str]
    customer_journey: str | None
    next_action: str


class WorkloadResult(BaseModel):
    workload_id: str
    name: str
    status: Status
    rpo_goal_s: int
    rto_goal_s: int
    rpo_status: Status | None = None
    rto_status: Status | None = None
    loss_s: int | None = None
    completion_s: int | None = None
    upper_completion_s: int | None = None
    point_id: str | None = None
    point_time: str | None = None
    source_id: str | None = None
    target_id: str | None = None
    start_s: int | None = None
    phases: PhaseTimes | None = None
    recovered_bytes: int = 0
    transfer_bytes: int = 0
    bandwidth_mbps: float | None = None
    wave: int = 0
    concurrent_jobs: int = 0
    target_reserved_bytes: int = 0
    bottleneck: str | None = None
    fixture: str | None = None
    fixture_version: int | None = None
    exercise_eligible: bool = False
    chain_assumed: bool = False
    evidence_conditional: bool = False
    reasons: list[str] = Field(default_factory=list)
    actions: list[str] = Field(default_factory=list)
    decisions: list[PointDecision] = Field(default_factory=list)
    decision_count: int = 0
    failed_jobs: list[dict] = Field(default_factory=list)
    impact: WorkloadImpact | None = None
    host_shortfalls: list[HostShortfall] = Field(default_factory=list)
    insights: dict = Field(default_factory=dict)


class RunResponse(BaseModel):
    id: str
    catalog_version: str
    model_version: str
    scenario_id: str
    scenario_name: str
    incident_time: str
    created_at: str
    effective_inputs: dict
    aggregate_status: Status
    warnings: list[str]
    workloads: list[WorkloadResult]
    schedule: list[str]
    duration_bounds: dict[str, int | None]
    coverage: dict
    actions: list[str]
    dataset: DatasetInfo | None = None
    analysis: dict | None = None


class ExerciseResponse(BaseModel):
    id: str
    status: Literal["RUNNING", "PASSED", "FAILED"]
    run_id: str
    workload_id: str
    started_at: str
    finished_at: str | None = None
    evidence_url: str
