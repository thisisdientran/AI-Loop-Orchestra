from __future__ import annotations

import json
import re
import subprocess
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from .models import RunState, Task
from .runner import CommandRunner, run_check
from .safety import SafetyError, validate_paths
from .delivery import DeliveryError, deliver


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


def task_from_plan(plan: dict[str, Any]) -> Task:
    title = plan.get("title")
    description = plan.get("description", "")
    criteria = plan.get("acceptance_criteria", [])
    if not isinstance(title, str) or not title.strip():
        raise ValueError("planner response requires a non-empty string title")
    if not isinstance(description, str):
        raise ValueError("planner description must be a string")
    if not isinstance(criteria, list) or not all(isinstance(item, str) for item in criteria):
        raise ValueError("planner acceptance_criteria must be a list of strings")
    return Task(title.strip(), description, criteria)


def tasks_from_plan(plan: dict[str, Any]) -> list[Task]:
    raw_tasks = plan.get("tasks")
    if raw_tasks is None:
        return [task_from_plan(plan)]
    if not isinstance(raw_tasks, list) or not raw_tasks:
        raise ValueError("planner tasks must be a non-empty list")
    if len(raw_tasks) > 10:
        raise ValueError("planner returned too many tasks; maximum is 10")
    if not all(isinstance(item, dict) for item in raw_tasks):
        raise ValueError("planner tasks must contain objects")
    return [task_from_plan(item) for item in raw_tasks]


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
        self.run_id = run_id or datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:8]
        self.run_dir = self.repo / ".loop" / "runs" / self.run_id
        self.state = RunState(self.run_id, now())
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
        event = {"at": now(), "phase": phase, "status": status, **data}
        self.state.events.append(event)
        self._save()
        if self.event_callback:
            self.event_callback(event)

    def _remember(self, **context: Any) -> None:
        self.state.context.update(context)
        self._save()

    def _prompt(self, role: str, context: dict[str, Any]) -> str:
        return (
            f"You are the {role} in a small repository self-development loop.\n"
            f"Repository: {self.repo}\n"
            "Work only on the current task. Do not merge, deploy, push, reset, clean, "
            "modify secrets, or make destructive changes.\n"
            "Return exactly one JSON object and no markdown.\n\n"
            + json.dumps(context, indent=2)
        )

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
        self._save()
        report = {
            "run_id": self.state.run_id,
            "status": status,
            "reason": reason,
            "started_at": self.state.started_at,
            "finished_at": now(),
            "task": self.state.task,
            "iterations": self.state.iteration,
            "events": self.state.events,
            "changed_paths": self._changed_paths(),
        }
        self.run_dir.joinpath("report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        lines = [f"# Loop run {self.run_id}", "", f"- Status: **{status}**", f"- Reason: {reason}", f"- Iterations: {self.state.iteration}", ""]
        if self.state.task:
            lines += [f"## Task\n\n{self.state.task.get('title', '')}\n", self.state.task.get("description", ""), ""]
        lines += ["## Changed paths\n", *[f"- `{path}`" for path in report["changed_paths"]], "", "## Event summary\n"]
        lines += [f"- {event['phase']}: {event['status']}" for event in self.state.events]
        self.run_dir.joinpath("report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    def run(self) -> RunState:
        try:
            self._event("planning", "started")
            ok, output, duration = self.runner.run(
                "planner",
                self.planner_command,
                self._prompt("Planner", {
                    "instruction": (
                        "Inspect the repository and break the goal into 1-5 small, ordered, useful tasks. "
                        "Return a JSON object with a tasks array; each task needs title, description, "
                        "and acceptance_criteria. Use one task only when the goal is already small."
                    ),
                    "user_goal": self.goal,
                }),
            )
            if not ok:
                return self._stop("failed", f"planner failed: {output[-1000:]}")
            plan = json_from_text(output, preferred_key="tasks")
            tasks = tasks_from_plan(plan)
            self.state.tasks = [task.__dict__ for task in tasks]
            self.state.task = self.state.tasks[0]
            self.state.current_task_index = 0
            self._remember(last_test="No test has run yet.", last_review="No review has run yet.", last_developer_error="No developer failure has occurred.")
            self._event("planning", "completed", task=self.state.task, tasks=self.state.tasks, duration_seconds=duration)

            while True:
                if time.monotonic() >= self.deadline:
                    return self._stop("timed_out", "maximum runtime reached")
                if self.state.current_task_index < len(self.state.tasks):
                    if self.state.iteration >= self.max_iterations:
                        return self._stop("max_iterations", f"maximum iterations reached ({self.max_iterations})")
                    self.state.task = self.state.tasks[self.state.current_task_index]
                    self.state.iteration += 1
                    self._event("development", "started", iteration=self.state.iteration, task_index=self.state.current_task_index)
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
                    }
                    ok, output, duration = self.runner.run("developer", self.developer_command, self._prompt("Developer", context))
                    validate_paths(self._changed_paths(), self.repo)
                    if not ok:
                        error = output[-4000:]
                        self._remember(last_developer_error=error)
                        self._event("development", "failed", output=error, duration_seconds=duration)
                        continue
                    self._remember(last_developer_error="No developer failure on the latest attempt.")
                    self._event("development", "completed", output=output[-2000:], duration_seconds=duration)

                    self._event("testing", "started", iteration=self.state.iteration, task_index=self.state.current_task_index)
                    ok, output, duration = run_check(self.repo, self.tester_command, self.deadline)
                    test_output = output[-4000:]
                    self._remember(last_test=test_output)
                    self._event("testing", "passed" if ok else "failed", output=test_output, duration_seconds=duration)
                    if not ok:
                        continue

                    completed_index = self.state.current_task_index
                    self.state.current_task_index += 1
                    self._event("task", "completed", task_index=completed_index, task=self.state.task)
                    continue

                # All planned tasks are complete. Review the complete diff once.
                self._event("reviewing", "started", tasks=self.state.tasks)
                diff = self._diff_text()
                context = {
                    "user_goal": self.goal,
                    "tasks": self.state.tasks,
                    "tests": self.state.context.get("last_test", "No test has run yet."),
                    "previous_review": self.state.context.get("last_review", "No review has run yet."),
                    "diff": diff[-16000:],
                }
                ok, output, duration = self.runner.run("reviewer", self.reviewer_command, self._prompt("Reviewer", context))
                if not ok:
                    error = output[-4000:]
                    self._remember(last_review=error)
                    self._event("reviewing", "failed", output=error, duration_seconds=duration)
                    self.state.current_task_index = max(0, len(self.state.tasks) - 1)
                    continue
                review = json_from_text(output)
                review_decision = review.get("decision", review.get("verdict", ""))
                accepted = str(review_decision).lower() in {"accept", "accepted", "approve", "approved"}
                self._remember(last_review=json.dumps(review))
                self._event("reviewing", "accepted" if accepted else "rejected", review=review, duration_seconds=duration)
                if not accepted:
                    self.state.current_task_index = max(0, len(self.state.tasks) - 1)
                    continue
                findings = review.get("findings", review.get("summary", "review completed"))
                if not isinstance(findings, str):
                    findings = review.get("summary", "review completed")
                if not isinstance(findings, str):
                    findings = "review completed"
                if self.deliver_changes:
                    self._event("delivery", "started", dry_run=self.delivery_dry_run)
                    delivery = deliver(
                        self.repo,
                        self.run_id,
                        self.goal or (self.state.task["title"] if self.state.task else "accepted loop changes"),
                        "Accepted by the Loop V2 engine.\n\n"
                        f"Run: {self.run_id}\n\nReviewer findings:\n{findings}",
                        self.deadline,
                        base_branch=self.base_branch,
                        dry_run=self.delivery_dry_run,
                    )
                    delivery_event = dict(delivery)
                    delivery_event.pop("status", None)
                    self._event("delivery", delivery["status"], **delivery_event)
                    return self._stop(delivery["status"], delivery.get("pr_url", "delivery dry run complete"))
                return self._stop("accepted", findings)
        except (SafetyError, DeliveryError, ValueError, TimeoutError, subprocess.CalledProcessError) as exc:
            return self._stop("blocked", str(exc))

    def _stop(self, status: str, reason: str) -> RunState:
        self._finish(status, reason)
        return self.state
