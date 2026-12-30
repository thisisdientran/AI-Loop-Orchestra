"""Stable desktop contract for continuous-improvement runs."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .improvement import ContinuousRunStore, CycleStore


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass(frozen=True)
class ContinuousPreset:
    id: str
    label: str
    max_cycles: int
    max_runtime_seconds: int
    per_mission_attempts: int
    guidance: str

    def to_dict(self) -> dict[str, Any]:
        return self.__dict__.copy()


PRESETS = {
    "quick": ContinuousPreset(
        "quick", "Quick", 2, 30 * 60, 2,
        "Try this first for a new repository, demo, or quick health pass.",
    ),
    "balanced": ContinuousPreset(
        "balanced", "Balanced", 5, 2 * 60 * 60, 3,
        "Recommended for most product work; balances coverage and review size.",
    ),
    "thorough": ContinuousPreset(
        "thorough", "Thorough", 10, 6 * 60 * 60, 5,
        "Use with healthy validation and time to review a larger change set.",
    ),
}

LOCAL_SIGNAL_SOURCE_IDS = (
    "repository", "test_health", "prior_loop_runs",
)

TERMINAL_STATUSES = {
    "cancelled", "ended", "stopped", "cycle_limit", "runtime_limit",
    "no_action", "regressed", "blocking_failure", "awaiting_approval",
}
STALE_RUN_SECONDS = 120


def preset_catalog() -> list[dict[str, Any]]:
    return [PRESETS[name].to_dict() for name in ("quick", "balanced", "thorough")]


def discover_signal_sources(repo: Path) -> list[dict[str, Any]]:
    """Return the local source catalog without running a continuous cycle."""
    reports = repo / ".loop" / "runs"
    return [
        {"id": "repository", "kind": "repository_state", "label": "Repository state", "available": True, "diagnostic": "Ready to inspect local Git state."},
        {"id": "test_health", "kind": "test_health", "label": "Test health", "available": True, "diagnostic": "Ready to run the repository test command."},
        {"id": "prior_loop_runs", "kind": "loop_outcomes", "label": "Prior Loop outcomes", "available": reports.exists() and any(reports.glob("*/report.json")), "diagnostic": "Available." if reports.exists() and any(reports.glob("*/report.json")) else "No prior Loop report is available yet."},
    ]


def list_continuous_runs(repo: Path) -> list[dict[str, Any]]:
    store = ContinuousRunStore(repo)
    if not store.directory.exists():
        return []
    runs = []
    for path in sorted(store.directory.glob("*.json"), key=lambda item: item.stat().st_mtime, reverse=True):
        try:
            state = store.load(path.stem)
        except (OSError, ValueError, TypeError):
            continue
        runs.append({"run_id": state.run_id, "status": state.status, "updated_at": state.updated_at, "completed_cycles": state.completed_cycles, "max_cycles": state.max_cycles, "terminal_reason": state.terminal_reason})
    return runs


def resolve_signal_sources(request: dict[str, Any], default: list[str] | None = None) -> list[str]:
    raw = request.get("selected_local_sources", default)
    if raw is None:
        raw = list(LOCAL_SIGNAL_SOURCE_IDS[:3])
    if not isinstance(raw, list):
        raise ValueError("selected_local_sources must be an array of local signal source IDs")
    if not raw:
        raise ValueError(
            "selected_local_sources must include at least one source; choose from: "
            + ", ".join(LOCAL_SIGNAL_SOURCE_IDS)
        )
    if not all(isinstance(item, str) and item.strip() for item in raw):
        raise ValueError("selected_local_sources must contain only non-empty source IDs")
    selected = list(dict.fromkeys(item.strip() for item in raw))
    invalid = [item for item in selected if item not in LOCAL_SIGNAL_SOURCE_IDS]
    if invalid:
        raise ValueError(
            "unsupported local signal source ID(s): " + ", ".join(invalid)
            + "; choose from: " + ", ".join(LOCAL_SIGNAL_SOURCE_IDS)
        )
    return selected


def resolve_limits(request: dict[str, Any]) -> dict[str, Any]:
    preset_id = request.get("preset", "balanced")
    if not isinstance(preset_id, str):
        raise ValueError("preset must be quick, balanced, thorough, or custom")
    preset_id = preset_id.lower().strip()
    if preset_id == "custom":
        missing = [name for name in ("max_cycles", "max_runtime_seconds", "per_mission_attempts") if name not in request]
        if missing:
            raise ValueError(f"custom limits require {', '.join(missing)}")
        values = {
            "max_cycles": request["max_cycles"],
            "max_runtime_seconds": request["max_runtime_seconds"],
            "per_mission_attempts": request["per_mission_attempts"],
        }
        guidance = "Custom boundaries; review the cycle, time, and per-mission attempt limits before starting."
    elif preset_id in PRESETS:
        preset = PRESETS[preset_id]
        values = {
            "max_cycles": preset.max_cycles,
            "max_runtime_seconds": preset.max_runtime_seconds,
            "per_mission_attempts": preset.per_mission_attempts,
        }
        guidance = preset.guidance
        supplied = [name for name in values if name in request and request[name] != values[name]]
        if supplied:
            raise ValueError(
                f"{preset.label} has fixed limits; choose preset 'custom' to change {', '.join(supplied)}"
            )
    else:
        raise ValueError("preset must be quick, balanced, thorough, or custom")
    for name, value in values.items():
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(f"{name} must be an integer")
    if not 1 <= values["max_cycles"] <= 50:
        raise ValueError("max_cycles must be between 1 and 50")
    if not 600 <= values["max_runtime_seconds"] <= 86400:
        raise ValueError("max_runtime_seconds must be between 600 (10 minutes) and 86400 (24 hours)")
    if not 1 <= values["per_mission_attempts"] <= 20:
        raise ValueError("per_mission_attempts must be between 1 and 20")
    if "per_cycle_runtime_seconds" in request:
        value = request["per_cycle_runtime_seconds"]
        if isinstance(value, bool) or not isinstance(value, int) or not 300 <= value <= values["max_runtime_seconds"]:
            raise ValueError("per_cycle_runtime_seconds must be between 300 and the total runtime")
        values["per_cycle_runtime_seconds"] = value
    else:
        values["per_cycle_runtime_seconds"] = min(values["max_runtime_seconds"], 3600)
    return {"preset": preset_id, "guidance": guidance, **values}


def continuous_snapshot(repo: Path, run_id: str) -> dict[str, Any]:
    state = ContinuousRunStore(repo).load(run_id)
    cycle_store = CycleStore(repo)
    cycles = []
    for cycle_id in state.cycle_ids:
        try:
            cycles.append(cycle_store.load(cycle_id).to_dict())
        except (OSError, ValueError, TypeError):
            cycles.append({"cycle_id": cycle_id, "status": "unavailable", "diagnostic": "Persisted cycle data could not be recovered."})
    current = next((item for item in reversed(cycles) if item.get("cycle_id") == state.active_cycle_id), None)
    latest = current or (cycles[-1] if cycles else None)
    execution = (latest or {}).get("execution") or {}
    nested_mission = execution.get("mission")
    progress_event = execution.get("mission_progress") or {}
    progress_snapshot = progress_event.get("snapshot") if isinstance(progress_event, dict) else None
    if not nested_mission and isinstance(progress_snapshot, dict):
        nested_mission = {
            **progress_snapshot,
            "phase": progress_event.get("phase", "working"),
            "status": "running",
            "run_id": progress_snapshot.get("mission", {}).get("run_id") if isinstance(progress_snapshot.get("mission"), dict) else None,
        }
    token_usage: list[dict[str, Any]] = []
    quality_reports: list[dict[str, Any]] = []
    for cycle in cycles:
        mission = (cycle.get("execution") or {}).get("mission") or {}
        token_usage.extend(mission.get("token_usage", []))
        if mission.get("quality_benchmark"):
            quality_reports.append(mission["quality_benchmark"])
    actual = sum(int(item.get("total_tokens", 0)) for item in token_usage)
    baseline = sum(int(item.get("baseline_tokens_estimate", 0)) for item in quality_reports)
    saved = sum(int(item.get("estimated_tokens_saved", 0)) for item in quality_reports)
    remaining_seconds = max(0, int(state.max_runtime_seconds - state.elapsed_runtime_seconds))
    try:
        stale_seconds = max(0, int((datetime.now(timezone.utc) - datetime.fromisoformat(state.updated_at)).total_seconds()))
    except (TypeError, ValueError):
        stale_seconds = 0
    stalled = state.status == "running" and stale_seconds >= STALE_RUN_SECONDS
    phase = "ready"
    if latest:
        if latest.get("evaluation") is not None:
            phase = "evaluated"
        elif latest.get("execution") is not None:
            phase = "working"
        elif latest.get("decision") is not None:
            phase = "deciding"
        else:
            phase = "observing"
    if state.status == "paused":
        phase = "paused"
    elif state.status in TERMINAL_STATUSES:
        phase = "completed"
    return {
        "schema_version": 1,
        "mode": "continuous",
        "run": state.to_dict(),
        "phase": phase,
        "signal_coverage": (latest or {}).get("sources", []),
        "observations": (latest or {}).get("observations", []),
        "ranked_opportunities": (latest or {}).get("opportunities", []),
        "selection": (latest or {}).get("decision"),
        "cycle_progress": {
            "completed": state.completed_cycles,
            "limit": state.max_cycles,
            "active_cycle_id": state.active_cycle_id,
        },
        "nested_v3_work": ({**execution, "mission": nested_mission} if execution or nested_mission else None),
        "evaluation": (latest or {}).get("evaluation"),
        "history": cycles,
        "remaining_budget": {
            "cycles": max(0, state.max_cycles - state.completed_cycles),
            "runtime_seconds": remaining_seconds,
            "per_mission_attempts": state.per_mission_attempts,
        },
        "terminal_reason": state.terminal_reason,
        "next_proposal": (latest or {}).get("next_step"),
        "recoverable": state.status in {"running", "paused"},
        "stalled": stalled,
        "stale_seconds": stale_seconds,
        "token_usage": token_usage,
        "quality_benchmark": {
            "actual_tokens": actual,
            "baseline_tokens_estimate": max(actual, baseline),
            "estimated_tokens_saved": saved,
            "estimated_savings_percent": round(saved * 100 / baseline, 1) if baseline else 0,
            "comparison_method": "Nested Loop runs aggregated from recorded usage",
        },
        "stop_guidance": {
            "status": state.status,
            "why": state.terminal_reason,
            "preserved": "Cycle evidence, diagnostics, token logs, and local changes remain persisted.",
            "recoverable": state.status in {"running", "paused", "cycle_limit", "runtime_limit", "blocking_failure"},
            "next_action": "Recover the stalled run, then resume after checking Codex credits/authentication." if stalled else ("Review diagnostics and resume or start a smaller bounded run." if state.status != "completed" else "Review the completed cycle evidence."),
        },
    }


def apply_control(repo: Path, run_id: str, action: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    payload = payload or {}
    store = ContinuousRunStore(repo)
    try:
        state = store.load(run_id)
    except FileNotFoundError as exc:
        raise ValueError(f"continuous run '{run_id}' was not found") from exc
    if action not in {"pause", "resume", "recover_stalled", "stop_after_cycle", "end_now", "override_opportunity", "change_limits"}:
        raise ValueError("action must be pause, resume, recover_stalled, stop_after_cycle, end_now, override_opportunity, or change_limits")
    if state.status in TERMINAL_STATUSES:
        raise ValueError(f"continuous run is terminal ({state.status}); no further controls can be applied")
    if action == "resume" and state.status != "paused":
        raise ValueError("resume is only available for a paused continuous run")
    if action != "resume" and state.status == "paused" and action not in {"end_now", "change_limits"}:
        raise ValueError(f"{action} is unavailable while the run is paused")

    details: dict[str, Any] = {}
    if action == "pause":
        state.status = "paused"
        state.terminal_reason = "pause requested"
    elif action == "resume":
        state.status = "running"
        state.terminal_reason = ""
    elif action == "recover_stalled":
        try:
            stale_seconds = int((datetime.now(timezone.utc) - datetime.fromisoformat(state.updated_at)).total_seconds())
        except (TypeError, ValueError):
            stale_seconds = 0
        if state.status != "running" or stale_seconds < STALE_RUN_SECONDS:
            raise ValueError("run is not stale enough to recover safely")
        state.status = "paused"
        state.terminal_reason = "run recovered after no progress was recorded for two minutes"
    elif action == "end_now":
        state.status = "ended"
        state.terminal_reason = "ended by user"
        state.active_cycle_id = None
    elif action == "change_limits":
        candidate = {
            "preset": "custom",
            "max_cycles": payload.get("max_cycles", state.max_cycles),
            "max_runtime_seconds": payload.get("max_runtime_seconds", state.max_runtime_seconds),
            "per_mission_attempts": payload.get("per_mission_attempts", state.per_mission_attempts),
            "per_cycle_runtime_seconds": payload.get("per_cycle_runtime_seconds", state.per_cycle_runtime_seconds or state.max_runtime_seconds),
        }
        limits = resolve_limits(candidate)
        if limits["max_cycles"] < state.completed_cycles:
            raise ValueError("max_cycles cannot be less than the number of completed cycles")
        if limits["max_runtime_seconds"] <= state.elapsed_runtime_seconds:
            raise ValueError("max_runtime_seconds must exceed the runtime already used")
        state.max_cycles = limits["max_cycles"]
        state.max_runtime_seconds = limits["max_runtime_seconds"]
        state.per_mission_attempts = limits["per_mission_attempts"]
        state.per_cycle_runtime_seconds = limits["per_cycle_runtime_seconds"]
        details = {key: limits[key] for key in ("max_cycles", "max_runtime_seconds", "per_mission_attempts", "per_cycle_runtime_seconds")}
    elif action == "override_opportunity":
        opportunity_id = payload.get("opportunity_id")
        if not isinstance(opportunity_id, str) or not opportunity_id.strip():
            raise ValueError("override_opportunity requires a non-empty opportunity_id")
        if not state.active_cycle_id:
            raise ValueError("opportunity override is only available while a cycle has an active shortlist")
        cycle = CycleStore(repo).load(state.active_cycle_id)
        eligible = [item.get("id") for item in cycle.opportunities if item.get("status") == "open"]
        if opportunity_id not in eligible:
            raise ValueError(f"opportunity_id is not eligible; choose one of: {', '.join(str(item) for item in eligible)}")
        details = {"opportunity_id": opportunity_id}
    state.control_events.append({"action": action, "at": _now(), "actor": "user", **details})
    state.updated_at = _now()
    store.save(state)
    return continuous_snapshot(repo, run_id)
