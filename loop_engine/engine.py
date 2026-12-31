from __future__ import annotations

import json
import copy
import re
import subprocess
import time
import uuid
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from .models import Mission, RunState, SpecialistAgent, Task
from .runner import CommandRunner, run_check
from .safety import SafetyError, validate_paths
from .delivery import DeliveryError, build_pr_body, deliver
from .token_usage import quality_benchmark, route_for


SPECIALIST_FOCUS = {
    "backend": "Focus on APIs, data models, integrations, and server/runtime behavior.",
    "frontend": "Focus on user-facing flows, components, accessibility, and client behavior.",
    "ui": "Focus on visual hierarchy, interaction design, and polished user experience.",
    "ui-specialist": "Focus on visual hierarchy, interaction design, and polished user experience.",
    "research": "Inspect the product and repository, gather evidence, and identify the smallest sound implementation path.",
    "qa": "Focus on test coverage, reproducible checks, edge cases, and regression prevention.",
    "security": "Focus on safety boundaries, secrets, permissions, and secure failure behavior.",
    "docs": "Focus on accurate, concise user and developer documentation.",
    "ux-designer": "Inspect the existing product experience, define clear user and visual requirements, and review implemented UI for usability, hierarchy, accessibility, and consistency.",
}

def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def json_from_text(text: str, preferred_key: str | None = None) -> dict[str, Any]:
    decoder = json.JSONDecoder()
    candidates: list[dict[str, Any]] = []
    for match in re.finditer(r"\{", text):
        try:
            value, _ = decoder.raw_decode(text[match.start():])
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            candidates.append(value)
    ordered = candidates
    if preferred_key:
        preferred = [candidate for candidate in candidates if preferred_key in candidate]
        if preferred:
            ordered = preferred
    for candidate in reversed(ordered):
        try:
            return dict(candidate)
        except (TypeError, ValueError):
            pass
    raise ValueError("role did not return a JSON object")


def _string_list(value: Any, field_name: str) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(item, str) and item.strip() for item in value):
        raise ValueError(f"planner {field_name} must be a list of non-empty strings")
    return [item.strip() for item in value]


def task_from_plan(plan: dict[str, Any], index: int = 0) -> Task:
    title = plan.get("title")
    description = plan.get("description", "")
    criteria = _string_list(plan.get("acceptance_criteria", []), "acceptance_criteria")
    if not isinstance(title, str) or not title.strip():
        raise ValueError("planner response requires a non-empty string title")
    if not isinstance(description, str):
        raise ValueError("planner description must be a string")
    raw_id = plan.get("id", plan.get("task_id", ""))
    if raw_id is not None and not isinstance(raw_id, str):
        raise ValueError("planner task id must be a string")
    task_id = raw_id.strip() if raw_id else f"TASK-{index + 1:03d}"
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", task_id):
        raise ValueError("planner task id contains unsupported characters")
    priority = plan.get("priority", index + 1)
    if isinstance(priority, bool) or not isinstance(priority, int) or priority < 0:
        raise ValueError("planner task priority must be a non-negative integer")
    dependencies = _string_list(plan.get("dependencies", plan.get("depends_on", [])), "dependencies")
    specialist = plan.get("assigned_specialist", plan.get("specialist", "developer"))
    if not isinstance(specialist, str) or not specialist.strip():
        raise ValueError("planner assigned_specialist must be a non-empty string")
    # Keep legacy plans compatible; the Planner is explicitly instructed to set
    # this flag for UI-heavy work instead of inferring it from a role alone.
    ux_review_required = plan.get("ux_review_required", plan.get("visual_review", False))
    if not isinstance(ux_review_required, bool):
        raise ValueError("planner ux_review_required must be a boolean")
    ux_requirements = _string_list(plan.get("ux_requirements", []), "ux_requirements")
    # UX is an expensive specialist pass. Require an explicit UI review flag;
    # generic blocker tasks must not recursively activate the UX agent.
    if specialist.strip().lower() == "ux-designer" and not ux_review_required:
        specialist = "developer"
    return Task(
        title.strip(), description, criteria, id=task_id, priority=priority,
        dependencies=dependencies, assigned_specialist=specialist.strip(),
        ux_review_required=ux_review_required, ux_requirements=ux_requirements,
    )


def tasks_from_plan(plan: dict[str, Any]) -> list[Task]:
    raw_tasks = plan.get("tasks")
    if raw_tasks is None:
        raw_tasks = [plan]
    if not isinstance(raw_tasks, list) or not raw_tasks:
        raise ValueError("planner tasks must be a non-empty list")
    if len(raw_tasks) > 10:
        raise ValueError("planner returned too many tasks; maximum is 10")
    if not all(isinstance(item, dict) for item in raw_tasks):
        raise ValueError("planner tasks must contain objects")
    tasks = [task_from_plan(item, index) for index, item in enumerate(raw_tasks)]
    task_ids = [task.id for task in tasks]
    if len(set(task_ids)) != len(task_ids):
        raise ValueError("planner task ids must be unique")
    known_ids = set(task_ids)
    for task in tasks:
        unknown = [dependency for dependency in task.dependencies if dependency not in known_ids]
        if unknown:
            raise ValueError(f"planner task {task.id} has unknown dependencies: {', '.join(unknown)}")
        if task.id in task.dependencies:
            raise ValueError(f"planner task {task.id} cannot depend on itself")
    ordered: list[Task] = []
    remaining = list(tasks)
    completed: set[str] = set()
    while remaining:
        ready = [task for task in remaining if set(task.dependencies) <= completed]
        if not ready:
            raise ValueError("planner task dependencies contain a cycle")
        next_task = min(ready, key=lambda task: (task.priority, task_ids.index(task.id)))
        ordered.append(next_task)
        completed.add(next_task.id)
        remaining.remove(next_task)
    return ordered


class LoopEngine:
    def __init__(
        self,
        repo: Path,
        planner_command: str,
        developer_command: str,
        reviewer_command: str,
        tester_command: str,
        max_iterations: int = 3,
        max_runtime_seconds: int = 1800,
        run_id: str | None = None,
        deliver_changes: bool = False,
        delivery_dry_run: bool = False,
        base_branch: str | None = None,
        goal: str = "",
        event_callback: Callable[[dict[str, Any]], None] | None = None,
        specialist_commands: dict[str, str] | None = None,
    ):
        if max_iterations <= 0:
            raise ValueError("max_iterations must be greater than zero")
        if max_runtime_seconds <= 0:
            raise ValueError("max_runtime_seconds must be greater than zero")
        self.repo = repo.resolve()
        self.planner_command = planner_command
        self.developer_command = developer_command
        self.reviewer_command = reviewer_command
        self.tester_command = tester_command
        self.max_iterations = max_iterations
        self.max_runtime_seconds = max_runtime_seconds
        self.deliver_changes = deliver_changes
        self.delivery_dry_run = delivery_dry_run
        self.base_branch = base_branch
        self.goal = goal.strip()
        self.event_callback = event_callback
        self.specialist_commands = dict(specialist_commands or {})
        self.context_mode = "balanced"
        self.run_id = run_id or datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:8]
        self.run_dir = self.repo / ".loop" / "runs" / self.run_id
        self.state = RunState(self.run_id, now())
        self.state.mission = asdict(Mission(self.goal, self.state.started_at, self.goal))
        self.state.agents = [
            asdict(SpecialistAgent("planner", "planner", "Planner")),
            asdict(SpecialistAgent("developer", "developer", "Developer")),
            asdict(SpecialistAgent("tester", "tester", "Tester")),
            asdict(SpecialistAgent("reviewer", "reviewer", "Reviewer")),
        ]
        self.deadline = time.monotonic() + max_runtime_seconds
        self.runner = CommandRunner(self.repo, self.deadline)
        self.run_dir.mkdir(parents=True, exist_ok=False)
        self._save()

    def _save(self) -> None:
        self.run_dir.joinpath("state.json").write_text(
            json.dumps(self.state.to_dict(), indent=2) + "\n", encoding="utf-8"
        )

    def _event(self, phase: str, status: str, **data: Any) -> None:
        self.state.phase = phase
        event = {
            "id": f"EVT-{len(self.state.events) + 1:04d}",
            "at": now(),
            "type": f"{phase}.{status}",
            "phase": phase,
            "status": status,
            **data,
        }
        if self.state.active_work:
            event.setdefault("task_id", self.state.active_work.get("task_id"))
            event.setdefault("agent_id", self.state.active_work.get("agent_id"))
        event["progress"] = self._progress()
        # Keep the desktop bridge structured and self-contained. The UI can render
        # the current mission without scraping role output or waiting for completion.
        event["snapshot"] = copy.deepcopy({
            "mission": self.state.mission,
            "tasks": self.state.tasks,
            "active_work": self.state.active_work,
            "agents": self.state.agents,
            "discoveries": self.state.discoveries,
            "blockers": self.state.blockers,
            "changes": self.state.changes,
            "review_results": self.state.review_results,
            "ux_reviews": self.state.ux_reviews,
            "token_usage": self.state.token_usage,
            "quality_benchmark": self.state.quality_benchmark,
            "stop_guidance": self.state.stop_guidance,
        })
        self.state.events.append(event)
        self._save()
        if self.event_callback:
            self.event_callback(event)

    def _remember(self, **context: Any) -> None:
        self.state.context.update(context)
        self._save()

    def _run_role(self, role: str, command: str, prompt: str, *, ui_heavy: bool = False) -> tuple[bool, str, float]:
        route = route_for(role, ui_heavy=ui_heavy)
        ok, output, duration = self.runner.run(role, command, prompt, model_route=route)
        usage = dict(self.runner.last_usage)
        usage["context_mode"] = self.context_mode
        usage["sequence"] = len(self.state.token_usage) + 1
        self.state.token_usage.append(usage)
        self._save()
        return ok, output, duration

    def _provider_blocker(self) -> str:
        kind = getattr(self.runner, "last_error_kind", "")
        return kind if kind in {"timeout", "credits", "authentication"} else ""

    def _provider_failure(self, role: str, output: str) -> str:
        kind = self._provider_blocker()
        if kind == "timeout":
            return f"{role} timed out after the per-agent limit; no automatic retry was started."
        if kind == "credits":
            return f"{role} could not run because the Codex workspace is out of credits."
        if kind == "authentication":
            return f"{role} could not run because Codex authentication is unavailable."
        return output[-1000:]

    def _stop_guidance(self, status: str, reason: str) -> dict[str, Any]:
        lowered = reason.lower()
        category = "completed" if status in {"accepted", "awaiting_approval"} else "blocked"
        title = "Run stopped safely"
        if "credit" in lowered:
            category, title = "credits", "Codex credits unavailable"
        elif "auth" in lowered or "token" in lowered:
            category, title = "authentication", "Codex sign-in required"
        elif "timed out" in lowered or status == "timed_out":
            category, title = "timeout", "Agent call timed out"
        guidance = {
            "status": status,
            "category": category,
            "title": title,
            "why": reason,
            "preserved": "Run state, diagnostics, token log, and local changes remain in the run folder.",
            "recoverable": status in {"max_iterations", "timed_out", "failed", "blocked", "rejected"},
            "next_action": "Review the diagnostics and resume or start a smaller bounded run.",
        }
        if status == "accepted":
            guidance.update(recoverable=False, next_action="Review the changes and final report.")
        elif status == "awaiting_approval":
            guidance.update(recoverable=False, next_action="Review the PR; merge and deploy remain human actions.")
        elif status == "max_iterations":
            guidance["next_action"] = "Review the remaining task and resume with a small additional iteration limit."
        elif status == "timed_out":
            guidance["next_action"] = "Reduce the goal or increase the runtime limit slightly, then resume."
        elif "codex" in lowered or "credit" in lowered or "auth" in lowered:
            guidance["next_action"] = "Check Codex availability, authentication, and credits before retrying."
        elif status in {"blocked", "failed", "rejected"}:
            guidance["next_action"] = "Open the blocker details, fix the named issue, then retry the affected task."
        return guidance

    def _progress(self) -> dict[str, int]:
        completed = sum(task.get("status") == "completed" for task in self.state.tasks)
        return {"completed_tasks": completed, "total_tasks": len(self.state.tasks), "iteration": self.state.iteration}

    def _agent(self, agent_id: str) -> dict[str, Any]:
        for agent in self.state.agents:
            if agent["id"] == agent_id:
                return agent
        agent = asdict(SpecialistAgent(agent_id, "specialist", agent_id.replace("-", " ").title()))
        self.state.agents.append(agent)
        return agent

    def _set_agent(self, agent_id: str, status: str, task_id: str | None = None) -> None:
        agent = self._agent(agent_id)
        agent["status"] = status
        agent["current_task_id"] = task_id
        agent["last_activity"] = now()

    def _start_work(self, phase: str, agent_id: str, task: dict[str, Any] | None = None) -> None:
        task_id = task.get("id") if task else None
        self._set_agent(agent_id, "working", task_id)
        self.state.active_work = {"phase": phase, "agent_id": agent_id, "task_id": task_id, "started_at": now()}

    def _end_work(self, agent_id: str, status: str = "idle") -> None:
        self._set_agent(agent_id, status)
        self.state.active_work = None

    def _record_changes(self, task: dict[str, Any]) -> None:
        paths = self._changed_paths()
        task["changed_files"] = sorted(set(task.get("changed_files", [])) | set(paths))
        known = {change["path"] for change in self.state.changes}
        for path in paths:
            if path not in known:
                self.state.changes.append({"path": path, "task_id": task.get("id"), "detected_at": now()})

    def _record_agent_metadata(self, output: str, task: dict[str, Any], agent_id: str) -> None:
        try:
            response = json_from_text(output)
        except ValueError:
            return
        for field_name, target in (("discoveries", self.state.discoveries), ("blockers", self.state.blockers)):
            values = response.get(field_name, [])
            if not isinstance(values, list):
                continue
            for value in values:
                if isinstance(value, str) and value.strip():
                    item = {"message": value.strip(), "task_id": task.get("id"), "agent_id": agent_id, "at": now()}
                    target.append(item)
                    task.setdefault(field_name, []).append(value.strip())

    def _ready_tasks(self) -> list[dict[str, Any]]:
        completed = {task["id"] for task in self.state.tasks if task.get("status") == "completed"}
        ready = [
            task for task in self.state.tasks
            if task.get("status") == "pending" and set(task.get("dependencies", [])) <= completed
        ]
        positions = {task["id"]: index for index, task in enumerate(self.state.tasks)}
        return sorted(ready, key=lambda task: (task.get("priority", 0), positions[task["id"]]))

    def _select_ready_task(self) -> dict[str, Any] | None:
        ready = self._ready_tasks()
        if not ready:
            return None
        task = ready[0]
        self.state.current_task_index = self.state.tasks.index(task)
        return task

    def _reprioritize_task(self, task: dict[str, Any], reason: str, source: str) -> None:
        old_priority = task.get("priority", 0)
        pending_priorities = [
            candidate.get("priority", 0) for candidate in self.state.tasks
            if candidate.get("status") == "pending" and candidate is not task
        ]
        task["priority"] = min([old_priority, *pending_priorities], default=old_priority) - 1
        task["status"] = "pending"
        self._event(
            "coordination", "reprioritized", task_id=task["id"], source=source,
            reason=reason, old_priority=old_priority, new_priority=task["priority"],
            ready_task_ids=[candidate["id"] for candidate in self._ready_tasks()],
        )

    def _create_follow_up(
        self, title: str, description: str, source: str,
        specialist: str = "developer", acceptance_criteria: list[str] | None = None,
    ) -> dict[str, Any]:
        sequence = 1
        existing_ids = {task["id"] for task in self.state.tasks}
        while f"FOLLOWUP-{sequence:03d}" in existing_ids:
            sequence += 1
        priorities = [task.get("priority", 0) for task in self.state.tasks]
        task = Task(
            title=title,
            description=description,
            acceptance_criteria=acceptance_criteria or ["Resolve the reported finding without regressing completed work."],
            id=f"FOLLOWUP-{sequence:03d}",
            priority=min(priorities, default=0) - 1,
            dependencies=[task["id"] for task in self.state.tasks if task.get("status") == "completed"],
            assigned_specialist=specialist,
        ).to_dict()
        self.state.tasks.append(task)
        self._agent(specialist)
        self._event(
            "coordination", "follow_up_created", task=task, task_id=task["id"], source=source,
            ready_task_ids=[candidate["id"] for candidate in self._ready_tasks()],
        )
        return task

    def _prompt(self, role: str, context: dict[str, Any]) -> str:
        compact: dict[str, Any] = {}
        for key, value in context.items():
            if isinstance(value, str):
                compact[key] = value if len(value) <= 5000 else value[-5000:]
            elif isinstance(value, list):
                # Keep current task and recent evidence; old history is already
                # persisted in state and should not be resent on every retry.
                compact[key] = value[-8:] if len(value) > 8 else value
            else:
                compact[key] = value
        return (
            f"You are the {role} in a small repository self-development loop.\n"
            f"Repository: {self.repo}\n"
            "Work only on the current task. Do not merge, deploy, push, reset, clean, "
            "modify secrets, or make destructive changes.\n"
            "Return exactly one JSON object and no markdown.\n\n"
            + json.dumps(compact, indent=2)
        )

    def _command_for_specialist(self, specialist: str) -> str:
        return self.specialist_commands.get(
            specialist,
            self.specialist_commands.get("default", self.developer_command),
        )

    def _requires_ux_review(self, task: dict[str, Any]) -> bool:
        return bool(task.get("ux_review_required"))

    def _run_ux_role(self, phase: str, task: dict[str, Any], context: dict[str, Any]) -> tuple[bool, dict[str, Any] | str]:
        self._start_work(phase, "ux-designer", task)
        self._event(phase, "started", task_id=task["id"], task=task)
        ok, output, duration = self._run_role(
            "ux-designer",
            self._command_for_specialist("ux-designer"),
            self._prompt("UX/UI Designer", context),
            ui_heavy=True,
        )
        validate_paths(self._changed_paths(), self.repo)
        if not ok:
            error = self._provider_failure("UX Designer", output)
            blocker = {"message": error, "task_id": task["id"], "agent_id": "ux-designer", "at": now()}
            self.state.blockers.append(blocker)
            task["blockers"].append(error)
            self._event(phase, "failed", output=error, blocker=blocker, duration_seconds=duration)
            self._end_work("ux-designer", "failed")
            return False, error
        try:
            response = json_from_text(output)
        except ValueError as exc:
            error = str(exc)
            blocker = {"message": error, "task_id": task["id"], "agent_id": "ux-designer", "at": now()}
            self.state.blockers.append(blocker)
            task["blockers"].append(error)
            self._event(phase, "failed", output=output[-4000:], blocker=blocker, duration_seconds=duration)
            self._end_work("ux-designer", "failed")
            return False, error
        self._record_agent_metadata(output, task, "ux-designer")
        self._event(phase, "completed", output=output[-4000:], ux_result=response, duration_seconds=duration)
        self._end_work("ux-designer")
        return True, response

    def _git(self, *args: str) -> str:
        result = subprocess.run(["git", *args], cwd=self.repo, text=True, capture_output=True, check=True)
        # Preserve leading status columns; status parsing relies on them.
        return result.stdout.rstrip()

    def _changed_paths(self) -> list[str]:
        output = self._git("status", "--porcelain=v1", "-z", "--untracked-files=all")
        records = output.split("\0")
        paths: list[str] = []
        index = 0
        while index < len(records):
            record = records[index]
            if not record:
                break

            status = record[:2]
            path = record[3:] if len(record) > 3 else ""
            if path:
                paths.append(path)

            index += 1
            if "R" in status or "C" in status:
                # With -z, Git puts the destination in the status record and
                # the source in the following NUL-delimited field.
                index += 1
        return paths

    def _untracked_paths(self) -> list[str]:
        output = self._git("status", "--porcelain=v1", "-z", "--untracked-files=all")
        records = output.split("\0")
        paths: list[str] = []
        index = 0
        while index < len(records):
            record = records[index]
            if not record:
                break

            status = record[:2]
            if status == "??":
                paths.append(record[3:])
            index += 1
            if "R" in status or "C" in status:
                index += 1
        return paths

    def _diff_text(self) -> str:
        diff = self._git("diff", "--no-ext-diff")
        # git diff omits untracked files, which are likely to be the first files
        # created in this initially minimal repository.
        for path in self._untracked_paths():
            file_path = self.repo / path
            if not file_path.is_file():
                continue
            try:
                content = file_path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                content = "[binary or unreadable file]"
            diff += f"\n--- /dev/null\n+++ b/{path}\n{content}\n"
        return diff

    def _finish(self, status: str, reason: str) -> None:
        self.state.status = status
        self.state.terminal_reason = reason
        self.state.stop_guidance = self._stop_guidance(status, reason)
        self.state.active_work = None
        for agent in self.state.agents:
            if agent["status"] == "working":
                agent["status"] = "idle"
                agent["current_task_id"] = None
        changed_paths = self._changed_paths()
        completed_ids = [task["id"] for task in self.state.tasks if task.get("status") == "completed"]
        incomplete_ids = [task["id"] for task in self.state.tasks if task.get("status") != "completed"]
        accepted = status in {"accepted", "awaiting_approval", "dry_run"}
        criteria_comparison = [
            {"task_id": task["id"], "criterion": criterion, "met": accepted and task.get("status") == "completed"}
            for task in self.state.tasks
            for criterion in task.get("acceptance_criteria", [])
        ]
        self.state.final_outcome = {
            "status": status,
            "summary": reason,
            "original_request": self.state.mission.get("original_request", self.goal),
            "request_satisfied": accepted and not incomplete_ids,
            "completed_task_ids": completed_ids,
            "incomplete_task_ids": incomplete_ids,
            "acceptance_criteria": criteria_comparison,
            "changed_files": changed_paths,
            "review": self.state.review_results[-1] if self.state.review_results else None,
            "delivery": self.state.context.get("delivery"),
            "pr_url": (self.state.context.get("delivery") or {}).get("pr_url"),
            "finished_at": now(),
        }
        tests_passed = sum(
            1 for event in self.state.events
            if event.get("phase") == "testing" and event.get("status") == "passed"
        )
        self.state.quality_benchmark = quality_benchmark(
            self.state.token_usage,
            accepted=accepted,
            tests_passed=tests_passed,
            review_passed=bool(self.state.review_results and self.state.review_results[-1].get("decision") == "accepted"),
        )
        self._save()
        report = {
            "run_id": self.state.run_id,
            "status": status,
            "reason": reason,
            "started_at": self.state.started_at,
            "finished_at": now(),
            "mission": self.state.mission,
            "task": self.state.task,
            "tasks": self.state.tasks,
            "iterations": self.state.iteration,
            "events": self.state.events,
            "agents": self.state.agents,
            "discoveries": self.state.discoveries,
            "blockers": self.state.blockers,
            "changes": self.state.changes,
            "review_results": self.state.review_results,
            "ux_reviews": self.state.ux_reviews,
            "final_outcome": self.state.final_outcome,
            "changed_paths": changed_paths,
            "stop_guidance": self.state.stop_guidance,
            "token_usage": self.state.token_usage,
            "quality_benchmark": self.state.quality_benchmark,
            "context_mode": self.context_mode,
        }
        self.run_dir.joinpath("report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        lines = [f"# Loop run {self.run_id}", "", f"- Status: **{status}**", f"- Reason: {reason}", f"- Iterations: {self.state.iteration}", ""]
        if self.state.mission:
            lines += ["## Original mission", "", self.state.mission.get("original_request", ""), ""]
        if self.state.tasks:
            lines += ["## Backlog", ""]
            lines += [f"- [{task.get('status', 'pending')}] {task.get('id', '')}: {task.get('title', '')}" for task in self.state.tasks]
            lines.append("")
        lines += ["## Token usage\n", f"- Total: **{self.state.quality_benchmark.get('actual_tokens', 0)}**", f"- Estimated saved: **{self.state.quality_benchmark.get('estimated_tokens_saved', 0)}** ({self.state.quality_benchmark.get('estimated_savings_percent', 0)}%)", "", "## Next action\n", self.state.stop_guidance.get("next_action", "Review the report."), "", "## Changed paths\n", *[f"- `{path}`" for path in report["changed_paths"]], "", "## Event summary\n"]
        lines += [f"- {event['phase']}: {event['status']}" for event in self.state.events]
        self.run_dir.joinpath("report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    def _delivery_handoff(self) -> tuple[str, str]:
        completed_ids = {task["id"] for task in self.state.tasks if task.get("status") == "completed"}
        passed_ids = {
            event.get("task_id") for event in self.state.events
            if event.get("phase") == "testing" and event.get("status") == "passed"
        }
        if not self.state.tasks or completed_ids != {task["id"] for task in self.state.tasks}:
            raise DeliveryError("delivery requires every planned task to be completed")
        if not completed_ids <= passed_ids:
            raise DeliveryError("delivery requires a passing test result for every completed task")
        if not self.state.review_results or self.state.review_results[-1].get("decision") != "accepted":
            raise DeliveryError("delivery requires an accepted final independent review")

        validations = []
        for event in self.state.events:
            if event.get("phase") != "testing" or event.get("status") != "passed":
                continue
            summary = (event.get("test_result") or {}).get("summary") or event.get("output") or "passed"
            validations.append(f"{event.get('task_id') or 'task'}: passed — {str(summary).strip()}")
        changed_files = self._changed_paths()
        title_source = self.state.mission.get("summary") or self.goal or "Accepted engineering mission"
        clean_title = re.sub(r"\s+", " ", str(title_source)).strip()
        title = f"Loop: {clean_title}"
        body = build_pr_body(
            run_id=self.run_id,
            original_request=self.state.mission.get("original_request", self.goal),
            mission_summary=self.state.mission.get("summary", self.goal),
            tasks=self.state.tasks,
            validations=validations,
            review=self.state.review_results[-1],
            discoveries=self.state.discoveries,
            blockers=self.state.blockers,
            changed_files=changed_files,
        )
        return title, body

    def run(self) -> RunState:
        try:
            self._start_work("planning", "planner")
            self._event("planning", "started", mission=self.state.mission)
            ok, output, duration = self._run_role(
                "planner",
                self.planner_command,
                self._prompt("Planner", {
                    "instruction": (
                        "Inspect only the files needed to plan the goal and break it into 1-5 small, ordered, useful tasks. "
                        "Return a JSON object with a mission_summary and a tasks array. Each task needs a stable id, "
                        "integer priority, title, description, acceptance_criteria, dependencies (task IDs), and "
                        "assigned_specialist. For UI-heavy tasks, set ux_review_required to true and include initial "
                        "ux_requirements when known; this adds a UX Designer planning pass and visual UX gate before "
                        "the task can complete. Do not assign ux-designer to backend, diagnostics, or generic blocker tasks. "
                        "Use one task only when the goal is already small. Return concise JSON only, with no logs or repository dump, and no more than 1,500 words."
                    ),
                    "user_goal": self.goal,
                }),
            )
            validate_paths(self._changed_paths(), self.repo)
            if not ok:
                error = f"planner failed: {self._provider_failure('Planner', output)}"
                blocker = {"message": error, "task_id": None, "agent_id": "planner", "at": now()}
                self.state.blockers.append(blocker)
                self._event("planning", "failed", blocker=blocker, duration_seconds=duration)
                self._end_work("planner", "failed")
                return self._stop("blocked" if self._provider_blocker() else "failed", error)
            plan = json_from_text(output, preferred_key="tasks")
            tasks = tasks_from_plan(plan)
            mission_summary = plan.get("mission_summary", self.goal)
            if not isinstance(mission_summary, str):
                raise ValueError("planner mission_summary must be a string")
            self.state.mission["summary"] = mission_summary.strip() or self.goal
            self.state.tasks = [task.to_dict() for task in tasks]
            for specialist in {task.assigned_specialist for task in tasks}:
                self._agent(specialist)
            self.state.task = self.state.tasks[0]
            self.state.current_task_index = 0
            self._remember(last_test="No test has run yet.", last_review="No review has run yet.", last_developer_error="No developer failure has occurred.")
            self._event("planning", "completed", task=self.state.task, tasks=self.state.tasks, duration_seconds=duration)
            self._end_work("planner")

            while True:
                if time.monotonic() >= self.deadline:
                    return self._stop("timed_out", "maximum runtime reached")
                next_task = self._select_ready_task()
                incomplete = [task for task in self.state.tasks if task.get("status") != "completed"]
                if next_task is not None:
                    if self.state.iteration >= self.max_iterations:
                        return self._stop("max_iterations", f"maximum iterations reached ({self.max_iterations})")
                    self.state.task = next_task
                    self.state.iteration += 1
                    self.state.task["status"] = "in_progress"
                    self.state.task["attempts"] += 1
                    specialist = self.state.task.get("assigned_specialist", "developer")
                    self._start_work("development", specialist, self.state.task)
                    self._event(
                        "development", "started", iteration=self.state.iteration,
                        task_index=self.state.current_task_index, task=self.state.task,
                        ready_task_ids=[task["id"] for task in self._ready_tasks()],
                    )
                    context = {
                        "user_goal": self.goal,
                        "task": self.state.task,
                        "task_index": self.state.current_task_index,
                        "task_count": len(self.state.tasks),
                        "completed_tasks": self.state.tasks[:self.state.current_task_index],
                        "iteration": self.state.iteration,
                        "previous_test": self.state.context.get("last_test", "No test has run yet."),
                        "previous_review": self.state.context.get("last_review", "No review has run yet."),
                        "previous_developer_error": self.state.context.get("last_developer_error", "No developer failure has occurred."),
                        "ux_requirements": self.state.task.get("ux_requirements", []),
                    }
                    if self._requires_ux_review(self.state.task) and not self.state.task.get("ux_planning_completed"):
                        ux_ok, ux_result = self._run_ux_role("ux_planning", self.state.task, {
                            "user_goal": self.goal,
                            "task": self.state.task,
                            "instruction": (
                                "Inspect the existing product experience before implementation. Define concise UX requirements "
                                "for this UI-heavy task, including hierarchy, interaction behavior, accessibility, and visual consistency. "
                                "Return JSON with ux_requirements (array of strings), discoveries, and blockers. Do not modify files."
                            ),
                        })
                        if not ux_ok:
                            if self._provider_blocker():
                                return self._stop("blocked", str(ux_result))
                            self._reprioritize_task(self.state.task, str(ux_result), "ux_planning_failure")
                            continue
                        requirements = ux_result.get("ux_requirements", []) if isinstance(ux_result, dict) else []
                        if not isinstance(requirements, list) or not all(isinstance(item, str) and item.strip() for item in requirements):
                            error = "UX designer must return ux_requirements as a list of non-empty strings"
                            self.state.blockers.append({"message": error, "task_id": self.state.task["id"], "agent_id": "ux-designer", "at": now()})
                            self.state.task["blockers"].append(error)
                            self._reprioritize_task(self.state.task, error, "ux_planning_invalid")
                            continue
                        self.state.task["ux_requirements"] = list(dict.fromkeys([
                            *self.state.task.get("ux_requirements", []),
                            *(item.strip() for item in requirements),
                        ]))
                        self.state.task["ux_planning_completed"] = True
                        context["ux_requirements"] = self.state.task["ux_requirements"]
                        self._remember(last_ux_requirements=self.state.task["ux_requirements"])
                    role_name = specialist.replace("-", " ").title()
                    context["specialist_role"] = specialist
                    context["specialist_focus"] = SPECIALIST_FOCUS.get(
                        specialist,
                        "Use the task acceptance criteria to choose the appropriate engineering focus.",
                    )
                    context["role_instruction"] = (
                        f"Act as the {specialist} specialist. {context['specialist_focus']} "
                        "Implement only this task, report discoveries and blockers, "
                        "and preserve repository safety boundaries."
                    )
                    ok, output, duration = self._run_role(
                        specialist,
                        self._command_for_specialist(specialist),
                        self._prompt(role_name, context),
                        ui_heavy=self._requires_ux_review(self.state.task),
                    )
                    validate_paths(self._changed_paths(), self.repo)
                    if not ok:
                        error = self._provider_failure(role_name, output)
                        self._remember(last_developer_error=error)
                        blocker = {"message": error, "task_id": self.state.task["id"], "agent_id": specialist, "at": now()}
                        self.state.blockers.append(blocker)
                        self.state.task["blockers"].append(error)
                        self._event("development", "failed", output=error, blocker=blocker, duration_seconds=duration)
                        self._end_work(specialist, "failed")
                        if self._provider_blocker():
                            return self._stop("blocked", error)
                        self._reprioritize_task(self.state.task, error, "developer_failure")
                        continue
                    self._remember(last_developer_error="No developer failure on the latest attempt.")
                    self._record_agent_metadata(output, self.state.task, specialist)
                    self._record_changes(self.state.task)
                    self._event(
                        "development", "completed", output=output[-2000:],
                        changed_files=self.state.task["changed_files"], duration_seconds=duration,
                    )
                    self._end_work(specialist)

                    self._start_work("testing", "tester", self.state.task)
                    self._event("testing", "started", iteration=self.state.iteration, task_index=self.state.current_task_index, task_id=self.state.task["id"])
                    ok, output, duration = self._run_role("tester", self.tester_command, "")
                    validate_paths(self._changed_paths(), self.repo)
                    test_output = output[-4000:]
                    self._remember(last_test=test_output)
                    self._event(
                        "testing", "passed" if ok else "failed", output=test_output,
                        test_result={"passed": ok, "summary": test_output}, duration_seconds=duration,
                    )
                    self._end_work("tester", "idle" if ok else "failed")
                    if not ok:
                        blocker = {"message": test_output or "test command failed", "task_id": self.state.task["id"], "agent_id": "tester", "at": now()}
                        self.state.blockers.append(blocker)
                        self.state.task["blockers"].append(blocker["message"])
                        self._reprioritize_task(self.state.task, blocker["message"], "test_failure")
                        continue

                    if self._requires_ux_review(self.state.task):
                        ux_ok, ux_result = self._run_ux_role("ux_review", self.state.task, {
                            "user_goal": self.goal,
                            "task": self.state.task,
                            "ux_requirements": self.state.task.get("ux_requirements", []),
                            "diff": self._diff_text()[-16000:],
                            "tests": self.state.context.get("last_test", "No test has run yet."),
                            "instruction": (
                                "Visually review the implemented UI for this task. Inspect the changed UI source and any available "
                                "screenshots or rendered evidence, and assess hierarchy, interaction clarity, accessibility, and consistency. "
                                "Return JSON with decision (accept or reject), findings, discoveries, and blockers."
                            ),
                        })
                        if not ux_ok:
                            if self._provider_blocker():
                                return self._stop("blocked", str(ux_result))
                            self._reprioritize_task(self.state.task, str(ux_result), "ux_review_failure")
                            continue
                        decision = str(ux_result.get("decision", ux_result.get("verdict", ""))).lower() if isinstance(ux_result, dict) else ""
                        ux_accepted = decision in {"accept", "accepted", "approve", "approved"}
                        ux_review = {
                            "decision": "accepted" if ux_accepted else "rejected",
                            "findings": (ux_result.get("findings", ux_result.get("summary", "")) if isinstance(ux_result, dict) else str(ux_result)),
                            "reviewer": "ux-designer",
                            "visual": True,
                            "task_id": self.state.task["id"],
                            "at": now(),
                            "raw": ux_result,
                        }
                        self.state.ux_reviews.append(ux_review)
                        self.state.task["ux_review"] = ux_review
                        self._event("ux_review", "accepted" if ux_accepted else "rejected", task_id=self.state.task["id"], ux_review=ux_review)
                        if not ux_accepted:
                            finding = ux_review["findings"] or "The UX designer requested visual changes."
                            self.state.blockers.append({"message": str(finding), "task_id": self.state.task["id"], "agent_id": "ux-designer", "at": now()})
                            self.state.task["blockers"].append(str(finding))
                            self._reprioritize_task(self.state.task, str(finding), "ux_review_rejected")
                            continue

                    completed_index = self.state.current_task_index
                    self.state.task["status"] = "completed"
                    agent = self._agent(specialist)
                    if self.state.task["id"] not in agent["completed_task_ids"]:
                        agent["completed_task_ids"].append(self.state.task["id"])
                    self._event("task", "completed", task_index=completed_index, task=self.state.task, task_id=self.state.task["id"])
                    continue

                if incomplete:
                    blocked = [
                        {"task_id": task["id"], "dependencies": task.get("dependencies", [])}
                        for task in incomplete
                    ]
                    return self._stop("blocked", f"no ready tasks remain: {json.dumps(blocked)}")

                # All planned tasks are complete. Review the complete diff once.
                self._start_work("reviewing", "reviewer")
                self._event("reviewing", "started", tasks=self.state.tasks)
                diff = self._diff_text()
                context = {
                    "user_goal": self.goal,
                    "tasks": self.state.tasks,
                    "tests": self.state.context.get("last_test", "No test has run yet."),
                    "previous_review": self.state.context.get("last_review", "No review has run yet."),
                    "diff": diff[-16000:],
                }
                ok, output, duration = self._run_role("reviewer", self.reviewer_command, self._prompt("Reviewer", context))
                validate_paths(self._changed_paths(), self.repo)
                if not ok:
                    error = self._provider_failure("Reviewer", output)
                    self._remember(last_review=error)
                    blocker = {"message": error, "task_id": None, "agent_id": "reviewer", "at": now()}
                    self.state.blockers.append(blocker)
                    self._event("reviewing", "failed", output=error, blocker=blocker, duration_seconds=duration)
                    self._end_work("reviewer", "failed")
                    return self._stop("blocked" if self._provider_blocker() else "failed", f"reviewer failed: {error}")
                review = json_from_text(output)
                review_decision = review.get("decision", review.get("verdict", ""))
                if not isinstance(review_decision, str) or review_decision.lower() not in {
                    "accept", "accepted", "approve", "approved", "reject", "rejected", "request_changes"
                }:
                    raise ValueError("reviewer response requires a recognized string decision")
                accepted = str(review_decision).lower() in {"accept", "accepted", "approve", "approved"}
                self._remember(last_review=json.dumps(review))
                review_result = {
                    "decision": "accepted" if accepted else "rejected",
                    "findings": review.get("findings", review.get("summary", "")),
                    "reviewer": "reviewer", "at": now(), "raw": review,
                }
                self.state.review_results.append(review_result)
                for task in self.state.tasks:
                    task["review_result"] = review_result
                self._event("reviewing", "accepted" if accepted else "rejected", review=review, review_result=review_result, duration_seconds=duration)
                self._end_work("reviewer", "idle" if accepted else "failed")
                if not accepted:
                    finding = review_result["findings"]
                    if isinstance(finding, str) and finding:
                        self.state.blockers.append({"message": finding, "task_id": None, "agent_id": "reviewer", "at": now()})
                    else:
                        finding = "The independent reviewer requested changes."
                    self._create_follow_up(
                        "Address independent review findings",
                        str(finding),
                        "rejected_review",
                        acceptance_criteria=[str(finding)],
                    )
                    continue
                findings = review.get("findings", review.get("summary", "review completed"))
                if not isinstance(findings, str):
                    findings = review.get("summary", "review completed")
                if not isinstance(findings, str):
                    findings = "review completed"
                if self.deliver_changes:
                    delivery_title, delivery_body = self._delivery_handoff()
                    self._event("delivery", "started", dry_run=self.delivery_dry_run)
                    delivery = deliver(
                        self.repo,
                        self.run_id,
                        delivery_title,
                        delivery_body,
                        self.deadline,
                        base_branch=self.base_branch,
                        dry_run=self.delivery_dry_run,
                    )
                    delivery_event = dict(delivery)
                    delivery_event.pop("status", None)
                    self._event("delivery", delivery["status"], **delivery_event)
                    self._remember(delivery=delivery)
                    return self._stop(delivery["status"], delivery.get("pr_url", "delivery dry run complete"))
                return self._stop("accepted", findings)
        except (SafetyError, DeliveryError, ValueError, TimeoutError, subprocess.CalledProcessError) as exc:
            message = str(exc)
            active = self.state.active_work or {}
            blocker = {
                "message": message,
                "task_id": active.get("task_id"),
                "agent_id": active.get("agent_id"),
                "at": now(),
            }
            self.state.blockers.append(blocker)
            self._event(self.state.phase, "blocked", blocker=blocker)
            return self._stop("blocked", message)

    def _stop(self, status: str, reason: str) -> RunState:
        self._finish(status, reason)
        return self.state
