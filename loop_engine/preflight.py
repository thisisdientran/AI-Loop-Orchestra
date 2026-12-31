"""Cheap, non-token preflight checks used before a mission starts."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any, Callable


def run_preflight(repo: Path, find_codex: Callable[[], str]) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []
    repo_ok = repo.is_dir()
    checks.append({
        "id": "repository", "status": "ready" if repo_ok else "blocked",
        "title": "Repository", "message": "Repository is available." if repo_ok else "Choose an existing repository.",
        "action": "choose_repository" if not repo_ok else "none",
    })
    if not repo_ok:
        return {"ready": False, "checks": checks}
    try:
        codex = find_codex()
        result = subprocess.run([codex, "--version"], cwd=repo, text=True, capture_output=True, timeout=5)
        version = (result.stdout or result.stderr).strip().splitlines()[0] if result.returncode == 0 else ""
        ready = result.returncode == 0
        checks.append({
            "id": "codex", "status": "ready" if ready else "blocked", "title": "Codex",
            "message": version or "Codex was found but did not respond to its version check.",
            "action": "none" if ready else "repair_codex",
        })
        if ready:
            login = subprocess.run([codex, "login", "status"], cwd=repo, text=True, capture_output=True, timeout=5)
            logged_in = login.returncode == 0
            checks.append({
                "id": "codex_auth", "status": "ready" if logged_in else "blocked", "title": "Codex sign-in",
                "message": "Codex is signed in." if logged_in else "Codex needs sign-in before Loop can run agents.",
                "action": "none" if logged_in else "sign_in",
            })
    except (FileNotFoundError, OSError, subprocess.TimeoutExpired) as exc:
        checks.append({
            "id": "codex", "status": "blocked", "title": "Codex",
            "message": "Loop cannot find a working Codex installation. Install or sign in to Codex, then retry.",
            "detail": str(exc), "action": "repair_codex",
        })
    ready = all(item["status"] == "ready" for item in checks)
    return {
        "ready": ready,
        "checks": checks,
        "note": "Credits are verified when the first provider call starts; failures stop with a guided recovery action.",
    }


def codex_status(find_codex: Callable[[], str]) -> dict[str, Any]:
    """Check the official CLI connection without making a model request."""
    try:
        codex = find_codex()
        version = subprocess.run([codex, "--version"], text=True, capture_output=True, timeout=5)
        if version.returncode != 0:
            return {"connected": False, "category": "codex", "message": "Codex was found but did not respond."}
        login = subprocess.run([codex, "login", "status"], text=True, capture_output=True, timeout=5)
        if login.returncode != 0:
            return {"connected": False, "category": "authentication", "message": "Codex needs sign-in."}
        return {"connected": True, "version": (version.stdout or version.stderr).strip().splitlines()[0]}
    except (FileNotFoundError, OSError, subprocess.TimeoutExpired):
        return {"connected": False, "category": "codex", "message": "Codex CLI is not available."}
