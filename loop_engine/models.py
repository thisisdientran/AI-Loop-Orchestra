from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class Mission:
    original_request: str
    created_at: str
    summary: str = ""


@dataclass
class Task:
    title: str
    description: str
    acceptance_criteria: list[str] = field(default_factory=list)
    id: str = ""
    priority: int = 0
    dependencies: list[str] = field(default_factory=list)
    status: str = "pending"
    assigned_specialist: str = "developer"
    ux_review_required: bool = False
    ux_requirements: list[str] = field(default_factory=list)
    attempts: int = 0
    discoveries: list[str] = field(default_factory=list)
    blockers: list[str] = field(default_factory=list)
    changed_files: list[str] = field(default_factory=list)
    review_result: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class SpecialistAgent:
    id: str
    role: str
    name: str
    status: str = "idle"
    current_task_id: str | None = None
    completed_task_ids: list[str] = field(default_factory=list)
    last_activity: str = ""


@dataclass
class RoleResult:
    role: str
    ok: bool
    output: str = ""
    error: str = ""
    duration_seconds: float = 0.0


@dataclass
class RunState:
    run_id: str
    started_at: str
    phase: str = "planning"
    status: str = "running"
    iteration: int = 0
    mission: dict[str, Any] = field(default_factory=dict)
    task: dict[str, Any] | None = None
    tasks: list[dict[str, Any]] = field(default_factory=list)
    current_task_index: int = 0
    active_work: dict[str, Any] | None = None
    agents: list[dict[str, Any]] = field(default_factory=list)
    discoveries: list[dict[str, Any]] = field(default_factory=list)
    blockers: list[dict[str, Any]] = field(default_factory=list)
    changes: list[dict[str, Any]] = field(default_factory=list)
    review_results: list[dict[str, Any]] = field(default_factory=list)
    ux_reviews: list[dict[str, Any]] = field(default_factory=list)
    final_outcome: dict[str, Any] | None = None
    context: dict[str, Any] = field(default_factory=dict)
    events: list[dict[str, Any]] = field(default_factory=list)
    terminal_reason: str = ""
    stop_guidance: dict[str, Any] = field(default_factory=dict)
    token_usage: list[dict[str, Any]] = field(default_factory=list)
    quality_benchmark: dict[str, Any] = field(default_factory=dict)
    context_mode: str = "balanced"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class SignalSource:
    """A configured product-signal source, whether or not it was available."""

    id: str
    kind: str
    label: str
    available: bool = True
    observed_at: str = ""
    diagnostic: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class SignalObservation:
    """A fact reported by a source. Observations never imply missing evidence."""

    id: str
    source_id: str
    kind: str
    summary: str
    observed_at: str
    evidence: dict[str, Any] = field(default_factory=dict)
    severity: str = "info"
    fingerprint: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ImprovementOpportunity:
    id: str
    fingerprint: str
    title: str
    description: str
    source_observation_ids: list[str]
    acceptance_evidence: list[str]
    priority: int
    confidence: float
    created_at: str
    assigned_specialist: str = "developer"
    status: str = "open"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class SelectionRationale:
    summary: str
    evidence_observation_ids: list[str] = field(default_factory=list)
    confidence: float = 0.0
    factors: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ImprovementDecision:
    action: str
    decided_at: str
    rationale: SelectionRationale
    opportunity_id: str | None = None
    goal: dict[str, Any] | None = None
    reason_code: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ImprovementCycle:
    cycle_id: str
    observed_at: str
    sources: list[dict[str, Any]] = field(default_factory=list)
    observations: list[dict[str, Any]] = field(default_factory=list)
    opportunities: list[dict[str, Any]] = field(default_factory=list)
    decision: dict[str, Any] | None = None
    execution: dict[str, Any] | None = None
    evaluation: dict[str, Any] | None = None
    next_step: dict[str, Any] | None = None
    status: str = "observed"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ContinuousRunState:
    run_id: str
    started_at: str
    max_cycles: int
    max_runtime_seconds: int
    per_mission_attempts: int
    status: str = "running"
    cycle_ids: list[str] = field(default_factory=list)
    active_cycle_id: str | None = None
    completed_cycles: int = 0
    terminal_reason: str = ""
    control_events: list[dict[str, Any]] = field(default_factory=list)
    elapsed_runtime_seconds: float = 0.0
    updated_at: str = ""
    preset: str = "custom"
    guidance: str = ""
    selected_local_sources: list[str] = field(default_factory=lambda: [
        "repository", "test_health", "prior_loop_runs",
    ])
    prepare_pull_request: bool = False
    recovery_count: int = 0
    last_recovered_at: str = ""
    per_cycle_runtime_seconds: int = 0
    pause_before_cycle: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
