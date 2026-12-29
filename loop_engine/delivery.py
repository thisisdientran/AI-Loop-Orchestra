from __future__ import annotations

import re
import subprocess
import time
from pathlib import Path
from typing import Any

from .safety import SafetyError, validate_paths


class DeliveryError(RuntimeError):
    pass


def _items(values: list[str], empty: str = "None reported.") -> str:
    cleaned = [value.strip() for value in values if isinstance(value, str) and value.strip()]
    return "\n".join(f"- {value}" for value in cleaned) if cleaned else f"- {empty}"


def build_pr_body(
    *,
    run_id: str,
    original_request: str,
    mission_summary: str,
    tasks: list[dict[str, Any]],
    validations: list[str],
    review: dict[str, Any],
    discoveries: list[dict[str, Any]],
    blockers: list[dict[str, Any]],
    changed_files: list[str],
) -> str:
    """Render a stable, human-readable handoff from structured run state."""
    completed = [
        f"[{task.get('id', 'task')}] {task.get('title', 'Untitled task')}"
        for task in tasks
        if task.get("status") == "completed"
    ]
    findings = review.get("findings") or review.get("summary") or "No findings reported."
    if not isinstance(findings, str):
        findings = str(findings)
    discovery_messages = [str(item.get("message", "")) for item in discoveries]
    blocker_messages = [str(item.get("message", "")) for item in blockers]
    comparison = [
        f"{task.get('title', 'Untitled task')}: "
        f"{', '.join(task.get('changed_files', [])) or 'validated without a task-specific file change'}"
        for task in tasks
        if task.get("status") == "completed"
    ]
    return "\n".join([
        "## Mission",
        "",
        mission_summary.strip() or original_request.strip() or "Accepted engineering mission",
        "",
        "### Original request",
        "",
        original_request.strip() or "No original request was recorded.",
        "",
        "## Completed plan",
        "",
        _items(completed, "No tasks completed."),
        "",
        "## Validation",
        "",
        _items(validations, "No validation results recorded."),
        "",
        "## Independent review",
        "",
        f"- Outcome: {review.get('decision', 'unknown')}",
        f"- Findings: {findings}",
        "",
        "## Discoveries",
        "",
        _items(discovery_messages),
        "",
        "## Blockers encountered",
        "",
        _items(blocker_messages),
        "",
        "## Changes relative to the original request",
        "",
        _items(comparison, "No completed task comparison recorded."),
        "",
        "### Changed files",
        "",
        _items(changed_files, "No changed files recorded."),
        "",
        "## Human approval gate",
        "",
        "This PR was prepared by Loop and is awaiting human approval. Loop did not merge or deploy it.",
        "",
        f"Run: `{run_id}`",
    ])


def _run(repo: Path, args: list[str], deadline: float) -> str:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise DeliveryError("maximum runtime reached before delivery")
    try:
        result = subprocess.run(
            args,
            cwd=repo,
            text=True,
            capture_output=True,
            timeout=max(1, remaining),
        )
    except subprocess.TimeoutExpired as exc:
        raise DeliveryError(f"command timed out: {' '.join(args)}") from exc
    output = (result.stdout + "\n" + result.stderr).strip()
    if result.returncode:
        raise DeliveryError(f"command failed ({result.returncode}): {' '.join(args)}\n{output[-1000:]}")
    return output


def _branch(repo: Path, deadline: float) -> str:
    branch = _run(repo, ["git", "branch", "--show-current"], deadline).strip()
    if not branch or branch in {"main", "master"}:
        raise DeliveryError("delivery requires a non-default Git branch")
    return branch


def _base_branch(repo: Path, deadline: float) -> str:
    try:
        symbolic = _run(repo, ["git", "symbolic-ref", "--short", "refs/remotes/origin/HEAD"], deadline)
        if symbolic.startswith("origin/"):
            return symbolic.removeprefix("origin/")
    except DeliveryError:
        pass
    return "main"


def _changed_paths(repo: Path, deadline: float) -> tuple[list[str], bool]:
    output = _run(repo, ["git", "status", "--porcelain=v1", "-z", "--untracked-files=all"], deadline)
    records = output.split("\0")
    paths: list[str] = []
    has_deletion = False
    index = 0
    while index < len(records):
        record = records[index]
        if not record:
            break
        status = record[:2]
        path = record[3:] if len(record) > 3 else ""
        if path:
            paths.append(path)
        if "D" in status:
            has_deletion = True
        index += 1
        if "R" in status or "C" in status:
            index += 1
    return paths, has_deletion


def deliver(
    repo: Path,
    run_id: str,
    title: str,
    body: str,
    deadline: float,
    base_branch: str | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    repo = repo.resolve()
    branch = _branch(repo, deadline)
    base = base_branch or _base_branch(repo, deadline)
    if branch == base:
        raise DeliveryError("delivery requires the current branch to differ from the PR base branch")
    _run(repo, ["git", "check-ref-format", f"refs/heads/{branch}"], deadline)
    _run(repo, ["git", "check-ref-format", f"refs/heads/{base}"], deadline)
    paths, has_deletion = _changed_paths(repo, deadline)
    if not paths:
        raise DeliveryError("accepted run has no changes to deliver")
    if has_deletion:
        raise SafetyError("delivery refuses to commit deleted files")
    validate_paths(paths, repo)
    _run(repo, ["git", "diff", "--check"], deadline)
    _run(repo, ["git", "diff", "--cached", "--check"], deadline)
    commit_title = re.sub(r"\s+", " ", title).strip() or "accepted loop changes"
    commit_message = f"loop: {commit_title}"[:72]
    pr_title = commit_title[:256]
    commands = [
        ["git", "add", "--all"],
        ["git", "commit", "-m", commit_message],
        ["git", "push", "--set-upstream", "origin", branch],
        ["gh", "pr", "create", "--base", base, "--head", branch, "--title", pr_title, "--body", body, "--no-maintainer-edit"],
    ]
    if dry_run:
        return {"status": "dry_run", "branch": branch, "base": base, "commands": commands}

    # Check credentials before staging or committing so an auth failure leaves
    # the working tree untouched.
    _run(repo, ["gh", "auth", "status"], deadline)
    for command in commands[:-1]:
        _run(repo, command, deadline)
    pr_output = _run(repo, commands[-1], deadline)
    urls = re.findall(r"https://[^\s]+", pr_output)
    if not urls:
        raise DeliveryError("GitHub PR was created but no URL was returned")
    return {"status": "awaiting_approval", "branch": branch, "base": base, "pr_url": urls[-1]}
