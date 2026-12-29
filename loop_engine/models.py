from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class Task:
    title: str
    description: str
    acceptance_criteria: list[str] = field(default_factory=list)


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
    task: dict[str, Any] | None = None
    tasks: list[dict[str, Any]] = field(default_factory=list)
    current_task_index: int = 0
    context: dict[str, Any] = field(default_factory=dict)
    events: list[dict[str, Any]] = field(default_factory=list)
    terminal_reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
