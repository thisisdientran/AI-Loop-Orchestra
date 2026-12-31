"""JSON-lines process bridge used by the Tauri desktop app."""

from __future__ import annotations

import json
import shlex
import shutil
import sys
from pathlib import Path

from .engine import LoopEngine
from .continuous_contract import (
    apply_control, continuous_snapshot, discover_signal_sources, list_continuous_runs,
    preset_catalog, resolve_limits, resolve_signal_sources,
)
from .improvement import (
    ContinuousImprovementCoordinator,
    ExplicitProductSignalsProvider,
    PriorLoopOutcomesProvider,
    ProductDirectionProvider,
    ProductSignalService,
    RepositoryStateProvider,
    TestHealthProvider,
    V3MissionExecutor,
)
from .preflight import codex_status, run_preflight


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


def _request_object(raw: str) -> dict[str, object]:
    try:
        request = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"request must be valid JSON: {exc.msg} at line {exc.lineno} column {exc.colno}") from exc
    if not isinstance(request, dict):
        raise ValueError("request must be a JSON object")
    return request


def _repo(request: dict[str, object]) -> Path:
    value = request.get("repo")
    if not isinstance(value, str) or not value.strip():
        raise ValueError("repo must be a non-empty path")
    repo = Path(value).expanduser().resolve()
    if not repo.is_dir():
        raise ValueError("repo must identify an existing directory")
    return repo


def _continuous_start(request: dict[str, object], repo: Path) -> int:
    limits = resolve_limits(request)
    run_id = request.get("run_id")
    if run_id is not None and (not isinstance(run_id, str) or not run_id.strip()):
        raise ValueError("run_id must be a non-empty string when recovering a run")
    persisted = None
    if isinstance(run_id, str):
        from .improvement import ContinuousRunStore
        try:
            persisted = ContinuousRunStore(repo).load(run_id)
        except FileNotFoundError as exc:
            raise ValueError(f"continuous run '{run_id}' was not found") from exc
    selected_sources = resolve_signal_sources(
        request,
        list(persisted.selected_local_sources) if persisted is not None else None,
    )
    prepare_pull_request = request.get(
        "prepare_pull_request",
        persisted.prepare_pull_request if persisted is not None else False,
    )
    if not isinstance(prepare_pull_request, bool):
        raise ValueError("prepare_pull_request must be a boolean")
    if persisted is not None:
        if "selected_local_sources" in request and selected_sources != persisted.selected_local_sources:
            raise ValueError("selected_local_sources cannot be changed while recovering a continuous run")
        if "prepare_pull_request" in request and prepare_pull_request != persisted.prepare_pull_request:
            raise ValueError("prepare_pull_request cannot be changed while recovering a continuous run")
    codex = find_codex(request.get("codex_path") if isinstance(request.get("codex_path"), str) else None)
    provider_catalog = {
        "repository": RepositoryStateProvider(),
        "prior_loop_runs": PriorLoopOutcomesProvider(),
        "test_health": TestHealthProvider([
            sys.executable, "-m", "unittest", "discover", "-s", "tests",
        ]),
    }
    direction = request.get("product_direction", "")
    if direction is not None and (not isinstance(direction, str) or len(direction) > 2000):
        raise ValueError("product_direction must be a string of at most 2000 characters")
    if isinstance(direction, str) and direction.strip():
        provider_catalog["product_direction"] = ProductDirectionProvider([{
            "summary": direction.strip(), "kind": "product_direction", "actionable": True,
            "title": f"Advance product direction: {direction.strip()}",
            "acceptance_evidence": ["The selected improvement measurably advances the supplied product direction."],
        }])
    providers = [provider_catalog[source_id] for source_id in selected_sources]
    if isinstance(direction, str) and direction.strip():
        providers.append(provider_catalog["product_direction"])
    signal_service = ProductSignalService(repo, providers=providers)
    executor = V3MissionExecutor(
        repo, command(codex, "workspace-write"), command(codex, "workspace-write"),
        command(codex, "read-only"), f"{shlex.quote(sys.executable)} -m unittest discover -s tests",
        specialist_commands={role: command(codex, "workspace-write") for role in (
            "backend", "frontend", "ui", "ui-specialist", "ux-designer", "research", "qa", "docs", "security"
        )},
        prepare_pull_request=prepare_pull_request,
    )

    def on_event(event: dict[str, object]) -> None:
        emit("continuous_event", event=event)

    coordinator = ContinuousImprovementCoordinator(
        repo, signal_service, executor,
        max_cycles=limits["max_cycles"], max_runtime_seconds=limits["max_runtime_seconds"],
        per_mission_attempts=limits["per_mission_attempts"], run_id=run_id,
        event_callback=on_event, preset=limits["preset"], guidance=limits["guidance"],
        selected_local_sources=selected_sources,
        prepare_pull_request=prepare_pull_request,
        per_cycle_runtime_seconds=limits["per_cycle_runtime_seconds"],
        pause_before_cycle=bool(request.get("pause_before_cycle", False)),
    )
    state = coordinator.run()
    emit("continuous_complete", snapshot=continuous_snapshot(repo, state.run_id))
    return 0 if state.status not in {"blocking_failure", "regressed"} else 1


def handle_request(request: dict[str, object]) -> int:
    action = request.get("action", "start")
    if action == "presets":
        emit("presets", presets=preset_catalog())
        return 0
    if action == "codex_status":
        explicit = request.get("codex_path")
        finder = lambda: find_codex(explicit if isinstance(explicit, str) else None)
        emit("codex_status", status=codex_status(finder))
        return 0
    if action == "planner_chat":
        from .planner_chat import run_chat
        try:
            result = run_chat(request)
            emit("planner_response" if result.get("ok") else "planner_error", request_id=request.get("request_id", ""), **result)
        except Exception as exc:
            emit("planner_error", request_id=request.get("request_id", ""), category="request", title="Planner request could not start", message=str(exc), next_action="Check the workspace and try again.")
        return 0
    repo = _repo(request)
    if action == "preflight":
        explicit = request.get("codex_path")
        finder = lambda: find_codex(explicit if isinstance(explicit, str) else None)
        emit("preflight", preflight=run_preflight(repo, finder))
        return 0
    if action == "signal_sources":
        emit("signal_sources", sources=discover_signal_sources(repo))
        return 0
    if action == "list_runs":
        emit("continuous_runs", runs=list_continuous_runs(repo))
        return 0
    if action == "snapshot":
        run_id = request.get("run_id")
        if not isinstance(run_id, str) or not run_id:
            raise ValueError("snapshot requires a non-empty run_id")
        emit("continuous_snapshot", snapshot=continuous_snapshot(repo, run_id))
        return 0
    if action == "control":
        run_id = request.get("run_id")
        control = request.get("control")
        payload = request.get("payload", {})
        if not isinstance(run_id, str) or not run_id:
            raise ValueError("control requires a non-empty run_id")
        if not isinstance(control, str) or not control:
            raise ValueError("control requires a non-empty control name")
        if not isinstance(payload, dict):
            raise ValueError("control payload must be an object")
        emit("continuous_snapshot", snapshot=apply_control(repo, run_id, control, payload))
        return 0
    if action != "start":
        raise ValueError("action must be start, control, snapshot, or presets")
    mode = request.get("mode", "one_time")
    if mode == "continuous":
        return _continuous_start(request, repo)
    if mode != "one_time":
        raise ValueError("mode must be one_time or continuous")

    goal = request.get("goal", "")
    if not isinstance(goal, str) or not goal.strip():
        raise ValueError("goal must be a non-empty string for a one-time mission")
    codex = find_codex(request.get("codex_path") if isinstance(request.get("codex_path"), str) else None)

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
        goal=goal.strip(),
        event_callback=on_event,
        specialist_commands={
            role: command(codex, "workspace-write")
            for role in ("backend", "frontend", "ui", "ui-specialist", "ux-designer", "research", "qa", "docs", "security")
        },
    )
    state = engine.run()
    emit("complete", state=state.to_dict())
    return 0 if state.status in {"accepted", "awaiting_approval", "dry_run"} else 1


def main() -> int:
    try:
        return handle_request(_request_object(sys.stdin.read()))
    except Exception as exc:  # bridge errors must remain visible to the UI
        emit("error", message=str(exc))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
