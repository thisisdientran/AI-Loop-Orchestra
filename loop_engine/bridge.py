"""JSON-lines process bridge used by the Tauri desktop app."""

from __future__ import annotations

import json
import shlex
import shutil
import sys
from pathlib import Path

from .engine import LoopEngine


def find_codex(explicit: str | None = None) -> str:
    candidates = [explicit, shutil.which("codex"), "/opt/homebrew/bin/codex", "/usr/local/bin/codex"]
    for candidate in candidates:
        if candidate and Path(candidate).exists():
            return str(Path(candidate).resolve())
    raise FileNotFoundError("Codex CLI was not found. Install Codex or choose its executable path.")


def command(codex: str, sandbox: str) -> str:
    return f"{shlex.quote(codex)} exec --ephemeral --sandbox {sandbox} -"


def emit(kind: str, **payload: object) -> None:
    print(json.dumps({"type": kind, **payload}, ensure_ascii=False), flush=True)


def main() -> int:
    try:
        request = json.loads(sys.stdin.read())
        repo = Path(request["repo"]).expanduser().resolve()
        codex = find_codex(request.get("codex_path"))

        def on_event(event: dict[str, object]) -> None:
            emit("event", event=event)

        engine = LoopEngine(
            repo=repo,
            planner_command=command(codex, "workspace-write"),
            developer_command=command(codex, "workspace-write"),
            reviewer_command=command(codex, "read-only"),
            tester_command=f"{shlex.quote(sys.executable)} -m unittest discover -s tests",
            max_iterations=int(request.get("max_iterations", 3)),
            max_runtime_seconds=int(request.get("max_runtime_seconds", 1800)),
            deliver_changes=bool(request.get("deliver", False)),
            delivery_dry_run=bool(request.get("delivery_dry_run", False)),
            base_branch=request.get("base_branch"),
            goal=str(request.get("goal", "")),
            event_callback=on_event,
            specialist_commands={
                role: command(codex, "workspace-write")
                for role in ("backend", "frontend", "ui", "ui-specialist", "ux-designer", "research", "qa", "docs", "security")
            },
        )
        state = engine.run()
        emit("complete", state=state.to_dict())
        return 0 if state.status in {"accepted", "awaiting_approval", "dry_run"} else 1
    except Exception as exc:  # bridge errors must remain visible to the UI
        emit("error", message=str(exc))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
