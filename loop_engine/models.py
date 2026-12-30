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

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
