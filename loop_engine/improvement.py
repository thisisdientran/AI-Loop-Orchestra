from __future__ import annotations

import hashlib
import json
import re
import subprocess
import time
import uuid
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Protocol

from .models import (
    ContinuousRunState,
    ImprovementCycle,
    ImprovementDecision,
    ImprovementOpportunity,
    SelectionRationale,
    SignalObservation,
    SignalSource,
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _fingerprint(*parts: str) -> str:
    normalized = "\n".join(re.sub(r"\s+", " ", part.strip().lower()) for part in parts)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:24]


class SignalProvider(Protocol):
    id: str
    kind: str
    label: str

    def collect(self, repo: Path) -> list[dict[str, Any]]: ...


class RepositoryStateProvider:
    id = "repository"
    kind = "repository_state"
    label = "Repository state"

    def collect(self, repo: Path) -> list[dict[str, Any]]:
        result = subprocess.run(
            ["git", "status", "--porcelain=v1"], cwd=repo, text=True,
            capture_output=True, timeout=15, check=True,
        )
        entries = [line for line in result.stdout.splitlines() if line]
        return [{
            "kind": "repository_state",
            "summary": "Repository has local changes" if entries else "Repository working tree is clean",
            "severity": "info",
            "evidence": {"clean": not entries, "changed_file_count": len(entries)},
        }]


class PriorLoopOutcomesProvider:
    id = "prior_loop_runs"
    kind = "loop_outcomes"
    label = "Prior Loop outcomes"

    def __init__(self, limit: int = 20):
        self.limit = limit

    def collect(self, repo: Path) -> list[dict[str, Any]]:
        runs = repo / ".loop" / "runs"
        if not runs.exists():
            raise FileNotFoundError("no persisted Loop runs are available")
        reports = sorted(runs.glob("*/report.json"), key=lambda path: path.stat().st_mtime, reverse=True)
        if not reports:
            raise FileNotFoundError("no persisted Loop reports are available")
        observations: list[dict[str, Any]] = []
        for path in reports[: self.limit]:
            try:
                report = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                observations.append({
                    "kind": "malformed_prior_run", "summary": f"Could not read prior run {path.parent.name}",
                    "severity": "warning", "evidence": {"run_id": path.parent.name, "error": str(exc)},
                    "actionable": False,
                })
                continue
            run_id = str(report.get("run_id", path.parent.name))
            outcome = report.get("final_outcome") or {}
            status = str(outcome.get("status", report.get("status", "unknown")))
            observations.append({
                "kind": "prior_outcome", "summary": f"Prior Loop run {run_id} ended with {status}",
                "severity": "error" if status in {"failed", "blocked", "timed_out"} else "info",
                "evidence": {"run_id": run_id, "status": status, "summary": outcome.get("summary", "")},
                "actionable": status in {"failed", "blocked", "timed_out", "max_iterations"},
                "title": f"Resolve the {status} outcome from Loop run {run_id}",
                "acceptance_evidence": [f"The cause of run {run_id}'s {status} outcome no longer reproduces."],
            })
            for field, severity in (("blockers", "error"), ("discoveries", "warning")):
                for item in report.get(field, []) if isinstance(report.get(field, []), list) else []:
                    message = item.get("message") if isinstance(item, dict) else item
                    if isinstance(message, str) and message.strip():
                        observations.append({
                            "kind": field[:-1], "summary": message.strip(), "severity": severity,
                            "evidence": {"run_id": run_id, "task_id": item.get("task_id") if isinstance(item, dict) else None},
                            "actionable": True,
                            "acceptance_evidence": [f"Verify that this prior {field[:-1]} is resolved: {message.strip()}"],
                        })
        return observations


class ExplicitProductSignalsProvider:
    id = "explicit_product_signals"
    kind = "supplied"
    label = "Supplied product signals"

    def __init__(self, signals: Any):
        self.signals = signals

    def collect(self, repo: Path) -> list[dict[str, Any]]:
        if not isinstance(self.signals, list):
            raise ValueError("supplied product signals must be an array")
        valid: list[dict[str, Any]] = []
        for index, signal in enumerate(self.signals):
            if not isinstance(signal, dict):
                raise ValueError(f"supplied product signal {index} must be an object")
            summary = signal.get("summary")
            if not isinstance(summary, str) or not summary.strip():
                raise ValueError(f"supplied product signal {index} requires a non-empty summary")
            evidence = signal.get("evidence", {})
            if not isinstance(evidence, dict):
                raise ValueError(f"supplied product signal {index} evidence must be an object")
            valid.append({**signal, "summary": summary.strip(), "evidence": evidence})
        return valid


class ProductDirectionProvider(ExplicitProductSignalsProvider):
    id = "product_direction"
    kind = "product_direction"
    label = "Product direction"


class TestHealthProvider:
    id = "test_health"
    kind = "test_health"
    label = "Test health"

    def __init__(self, command: list[str]):
        if not command:
            raise ValueError("test health command cannot be empty")
        self.command = command

    def collect(self, repo: Path) -> list[dict[str, Any]]:
        result = subprocess.run(self.command, cwd=repo, text=True, capture_output=True, timeout=300)
        output = (result.stdout + "\n" + result.stderr).strip()[-4000:]
        passed = result.returncode == 0
        return [{
            "kind": "test_health", "summary": "Test suite passes" if passed else "Test suite fails",
            "severity": "info" if passed else "error", "evidence": {"passed": passed, "output": output},
            "actionable": not passed, "title": "Restore the failing test suite",
            "acceptance_evidence": ["The configured test suite completes successfully."],
            "assigned_specialist": "backend",
        }]


class CycleStore:
    """Persists V4 evidence separately from V3 run state."""

    def __init__(self, repo: Path):
        self.directory = repo.resolve() / ".loop" / "improvement-cycles"

    def save(self, cycle: ImprovementCycle) -> Path:
        self.directory.mkdir(parents=True, exist_ok=True)
        path = self.directory / f"{cycle.cycle_id}.json"
        temporary = self.directory / f".{cycle.cycle_id}.{uuid.uuid4().hex}.tmp"
        temporary.write_text(json.dumps(cycle.to_dict(), indent=2) + "\n", encoding="utf-8")
        temporary.replace(path)
        return path

    def history(self) -> list[dict[str, Any]]:
        if not self.directory.exists():
            return []
        history = []
        for path in sorted(self.directory.glob("*.json")):
            try:
                value = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if isinstance(value, dict):
                history.append(value)
        return history

    def load(self, cycle_id: str) -> ImprovementCycle:
        path = self.directory / f"{cycle_id}.json"
        value = json.loads(path.read_text(encoding="utf-8"))
        return ImprovementCycle(**value)


class ContinuousRunStore:
    """Durable run-level state; cycle evidence remains in ``CycleStore``."""

    def __init__(self, repo: Path):
        self.directory = repo.resolve() / ".loop" / "continuous-runs"

    def save(self, state: ContinuousRunState) -> Path:
        self.directory.mkdir(parents=True, exist_ok=True)
        path = self.directory / f"{state.run_id}.json"
        temporary = self.directory / f".{state.run_id}.{uuid.uuid4().hex}.tmp"
        temporary.write_text(json.dumps(state.to_dict(), indent=2) + "\n", encoding="utf-8")
        temporary.replace(path)
        return path

    def load(self, run_id: str) -> ContinuousRunState:
        value = json.loads((self.directory / f"{run_id}.json").read_text(encoding="utf-8"))
        return ContinuousRunState(**value)


class ProductSignalService:
    def __init__(
        self, repo: Path, providers: Iterable[SignalProvider] | None = None,
        selector: Callable[[list[dict[str, Any]]], Any] | None = None,
        store: CycleStore | None = None,
    ):
        self.repo = repo.resolve()
        self.providers = list(providers) if providers is not None else [
            RepositoryStateProvider(), PriorLoopOutcomesProvider()
        ]
        self.selector = selector
        self.store = store or CycleStore(self.repo)

    def run_cycle(self) -> ImprovementCycle:
        observed_at = _now()
        sources: list[SignalSource] = []
        observations: list[SignalObservation] = []
        for index, provider in enumerate(self.providers):
            provider_id = self._provider_text(provider, "id", f"provider-{index + 1}")
            provider_kind = self._provider_text(provider, "kind", "unknown")
            provider_label = self._provider_text(provider, "label", provider_id)
            try:
                raw_items = provider.collect(self.repo)
                if not isinstance(raw_items, list):
                    raise ValueError("provider result must be an array")
                normalized = []
                for item_index, item in enumerate(raw_items):
                    if self._is_provider_noise(item):
                        continue
                    normalized.append(self._normalize(provider_id, item, observed_at, item_index))
                observations.extend(normalized)
                sources.append(SignalSource(
                    provider_id, provider_kind, provider_label, True, observed_at,
                ))
            except Exception as exc:  # a source is evidence input, never a run-killing dependency
                sources.append(SignalSource(
                    provider_id, provider_kind, provider_label, False, observed_at,
                    f"{type(exc).__name__}: {exc}",
                ))
        opportunities = self._opportunities(observations)
        decision = self._select(opportunities, observations)
        cycle = ImprovementCycle(
            cycle_id=datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:8],
            observed_at=observed_at,
            sources=[source.to_dict() for source in sources],
            observations=[observation.to_dict() for observation in observations],
            opportunities=[opportunity.to_dict() for opportunity in opportunities],
            decision=decision.to_dict(),
        )
        self.store.save(cycle)
        return cycle

    @staticmethod
    def _provider_text(provider: Any, field: str, fallback: str) -> str:
        value = getattr(provider, field, fallback)
        return value.strip() if isinstance(value, str) and value.strip() else fallback

    @staticmethod
    def _is_provider_noise(raw: Any) -> bool:
        if not isinstance(raw, dict):
            return False
        summary = raw.get("summary", "")
        if not isinstance(summary, str):
            return False
        normalized = summary.lower()
        markers = (
            "out of credits", "insufficient credits", "authentication required",
            "invalid token", "mcp server unavailable", "transport channel closed",
            "workspace is out of credits",
        )
        return any(marker in normalized for marker in markers) or len(summary) > 2000

    def _normalize(self, source_id: str, raw: Any, observed_at: str, index: int) -> SignalObservation:
        if not isinstance(raw, dict):
            raise ValueError(f"observation {index} must be an object")
        summary = raw.get("summary")
        if not isinstance(summary, str) or not summary.strip():
            raise ValueError(f"observation {index} requires a non-empty summary")
        evidence = raw.get("evidence", {})
        if not isinstance(evidence, dict):
            raise ValueError(f"observation {index} evidence must be an object")
        kind = raw.get("kind", "product_signal")
        if not isinstance(kind, str) or not kind.strip():
            raise ValueError(f"observation {index} kind must be a non-empty string")
        fingerprint = str(raw.get("fingerprint") or _fingerprint(source_id, kind, summary))
        # Preserve provider annotations inside evidence so normalization and selection
        # stay generic and the original signal remains auditable.
        annotations = {
            key: raw[key] for key in (
                "actionable", "title", "description", "acceptance_evidence",
                "assigned_specialist", "priority", "confidence", "resolved",
            ) if key in raw
        }
        return SignalObservation(
            id=f"OBS-{source_id}-{index + 1:03d}", source_id=source_id, kind=kind.strip(),
            summary=summary.strip(), observed_at=observed_at,
            evidence={**evidence, "_annotations": annotations} if annotations else evidence,
            severity=str(raw.get("severity", "info")), fingerprint=fingerprint,
        )

    def _suppressed_fingerprints(self) -> set[str]:
        suppressed: set[str] = set()
        for cycle in self.store.history():
            decision = cycle.get("decision") or {}
            if decision.get("action") == "improve" and decision.get("opportunity_id"):
                selected = next((item for item in cycle.get("opportunities", []) if item.get("id") == decision["opportunity_id"]), None)
                if selected and selected.get("fingerprint"):
                    suppressed.add(selected["fingerprint"])
            for opportunity in cycle.get("opportunities", []):
                if opportunity.get("status") == "resolved" and opportunity.get("fingerprint"):
                    suppressed.add(opportunity["fingerprint"])
        return suppressed

    def _opportunities(self, observations: list[SignalObservation]) -> list[ImprovementOpportunity]:
        suppressed = self._suppressed_fingerprints()
        by_fingerprint: dict[str, ImprovementOpportunity] = {}
        severity_priority = {"critical": 100, "error": 80, "warning": 50, "info": 10}
        for observation in observations:
            annotations = observation.evidence.get("_annotations", {})
            if not isinstance(annotations, dict):
                continue
            if annotations.get("resolved", False):
                # Keep a durable resolution marker. Future cycles use its fingerprint
                # to suppress stale copies of the same opportunity.
                resolution = self._opportunity_from_observation(
                    observation, annotations, severity_priority, status="resolved",
                    acceptance_required=False,
                )
                if resolution is not None:
                    by_fingerprint[observation.fingerprint] = resolution
                suppressed.add(observation.fingerprint)
                continue
            if not annotations.get("actionable", False):
                continue
            if observation.fingerprint in suppressed:
                continue
            acceptance = annotations.get("acceptance_evidence", [])
            if not isinstance(acceptance, list) or not all(isinstance(item, str) and item.strip() for item in acceptance):
                continue
            if not acceptance:
                continue
            if observation.fingerprint in by_fingerprint:
                existing = by_fingerprint[observation.fingerprint]
                existing.source_observation_ids.append(observation.id)
                existing.confidence = min(1.0, existing.confidence + 0.1)
                continue
            opportunity = self._opportunity_from_observation(
                observation, annotations, severity_priority,
            )
            if opportunity is not None:
                by_fingerprint[observation.fingerprint] = opportunity
        return sorted(
            by_fingerprint.values(),
            key=lambda item: (item.status != "open", -item.priority, -item.confidence, item.id),
        )

    def _opportunity_from_observation(
        self, observation: SignalObservation, annotations: dict[str, Any],
        severity_priority: dict[str, int], status: str = "open",
        acceptance_required: bool = True,
    ) -> ImprovementOpportunity | None:
        acceptance = annotations.get("acceptance_evidence", [])
        if (
            not isinstance(acceptance, list)
            or not all(isinstance(item, str) and item.strip() for item in acceptance)
            or (acceptance_required and not acceptance)
        ):
            return None
        priority = annotations.get("priority", severity_priority.get(observation.severity, 10))
        confidence = annotations.get("confidence", 0.8)
        if isinstance(priority, bool) or not isinstance(priority, int):
            priority = severity_priority.get(observation.severity, 10)
        if isinstance(confidence, bool) or not isinstance(confidence, (int, float)):
            confidence = 0.5
        title = annotations.get("title") or observation.summary
        description = annotations.get("description") or (
            f"Improve the product based on observed {observation.kind}: {observation.summary}"
        )
        specialist = annotations.get("assigned_specialist", "developer")
        if (
            not isinstance(title, str) or not title.strip()
            or not isinstance(description, str) or not description.strip()
            or not isinstance(specialist, str) or not specialist.strip()
        ):
            return None
        return ImprovementOpportunity(
            id=f"OPP-{observation.fingerprint[:12]}", fingerprint=observation.fingerprint,
            title=title.strip(), description=description.strip(),
            source_observation_ids=[observation.id],
            acceptance_evidence=[item.strip() for item in acceptance], priority=priority,
            confidence=max(0.0, min(1.0, float(confidence))),
            created_at=observation.observed_at, assigned_specialist=specialist.strip(),
            status=status,
        )

    def _select(
        self, opportunities: list[ImprovementOpportunity], observations: list[SignalObservation]
    ) -> ImprovementDecision:
        decided_at = _now()
        candidates = [item for item in opportunities if item.status == "open"]
        if not candidates:
            return ImprovementDecision(
                "no_action", decided_at,
                SelectionRationale("No evidence-backed, unresolved improvement opportunity is available.", confidence=1.0),
                reason_code="insufficient_evidence",
            )
        selected = candidates[0]
        selection_method = "priority"
        if self.selector is not None:
            try:
                output = self.selector([item.to_dict() for item in candidates])
                if not isinstance(output, dict):
                    raise ValueError("selector output must be an object")
                opportunity_id = output.get("opportunity_id")
                if not isinstance(opportunity_id, str) or not opportunity_id:
                    raise ValueError("selector output requires a non-empty opportunity_id")
                selected = next((item for item in candidates if item.id == opportunity_id), None)
                if selected is None:
                    raise ValueError("selector chose an opportunity that is not eligible")
                selection_method = "selector"
            except Exception as exc:
                return ImprovementDecision(
                    "no_action", decided_at,
                    SelectionRationale(f"Selector output was invalid: {exc}", confidence=0.0),
                    reason_code="invalid_selector_output",
                )
        evidence_ids = list(selected.source_observation_ids)
        goal = {
            "title": selected.title,
            "description": selected.description,
            "acceptance_criteria": list(selected.acceptance_evidence),
            "assigned_specialist": selected.assigned_specialist,
            "source_opportunity_id": selected.id,
        }
        rationale = SelectionRationale(
            summary=(
                f"Selected the highest-priority supported opportunity: {selected.title}"
                if selection_method == "priority"
                else f"Selected a supported opportunity using the configured selector: {selected.title}"
            ),
            evidence_observation_ids=evidence_ids, confidence=selected.confidence,
            factors={
                "priority": selected.priority, "candidate_count": len(candidates),
                "selection_method": selection_method,
            },
        )
        return ImprovementDecision("improve", decided_at, rationale, selected.id, goal)


class V3MissionExecutor:
    """Adapter that guarantees improvements use the existing reviewed V3 workflow."""

    def __init__(
        self, repo: Path, planner_command: str, developer_command: str,
        reviewer_command: str, tester_command: str,
        specialist_commands: dict[str, str] | None = None,
        prepare_pull_request: bool = False,
        progress_callback: Callable[[dict[str, Any]], None] | None = None,
    ):
        self.repo = repo
        self.commands = (planner_command, developer_command, reviewer_command, tester_command)
        self.specialist_commands = specialist_commands
        self.prepare_pull_request = prepare_pull_request
        self.progress_callback = progress_callback

    def set_progress_callback(self, callback: Callable[[dict[str, Any]], None] | None) -> None:
        self.progress_callback = callback

    def __call__(
        self, goal: dict[str, Any], max_attempts: int, runtime_seconds: int,
    ) -> Any:
        from .engine import LoopEngine

        title = str(goal.get("title", "Improvement")).strip()
        description = str(goal.get("description", "")).strip()
        criteria = goal.get("acceptance_criteria", [])
        goal_text = "\n\n".join(filter(None, [title, description]))
        if isinstance(criteria, list) and criteria:
            goal_text += "\n\nAcceptance evidence:\n" + "\n".join(
                f"- {item}" for item in criteria if isinstance(item, str)
            )
        engine = LoopEngine(
            self.repo, *self.commands, max_iterations=max_attempts,
            max_runtime_seconds=max(1, runtime_seconds), goal=goal_text,
            specialist_commands=self.specialist_commands,
            deliver_changes=self.prepare_pull_request,
            event_callback=self.progress_callback,
        )
        return engine.run()


class ContinuousImprovementCoordinator:
    """Runs evidence-backed V3 missions within durable global safety budgets."""

    TERMINAL_MISSION_STATUSES = {"blocked", "failed", "timed_out"}
    APPROVAL_STATUSES = {"awaiting_approval"}

    def __init__(
        self, repo: Path, signal_service: ProductSignalService,
        mission_executor: Callable[[dict[str, Any], int, int], Any],
        max_cycles: int = 3, max_runtime_seconds: int = 1800,
        per_mission_attempts: int = 3, run_id: str | None = None,
        run_store: ContinuousRunStore | None = None,
        evaluator: Callable[[dict[str, Any], dict[str, Any]], str] | None = None,
        clock: Callable[[], float] = time.monotonic,
        event_callback: Callable[[dict[str, Any]], None] | None = None,
        preset: str = "custom", guidance: str = "",
        selected_local_sources: list[str] | None = None,
        prepare_pull_request: bool = False,
        per_cycle_runtime_seconds: int | None = None,
        pause_before_cycle: bool = False,
    ):
        if max_cycles <= 0 or max_runtime_seconds <= 0 or per_mission_attempts <= 0:
            raise ValueError("cycle, runtime, and per-mission limits must be greater than zero")
        self.repo = repo.resolve()
        self.signal_service = signal_service
        self.mission_executor = mission_executor
        self.max_cycles = max_cycles
        self.max_runtime_seconds = max_runtime_seconds
        self.per_mission_attempts = per_mission_attempts
        self.run_store = run_store or ContinuousRunStore(self.repo)
        self.evaluator = evaluator
        self.clock = clock
        self.event_callback = event_callback
        self._last_tick = clock()
        self._pause_requested = False
        self._cancel_requested = False
        self._stop_after_cycle = False
        if run_id and (self.run_store.directory / f"{run_id}.json").exists():
            self.state = self.run_store.load(run_id)
            self.max_cycles = self.state.max_cycles
            self.max_runtime_seconds = self.state.max_runtime_seconds
            self.per_mission_attempts = self.state.per_mission_attempts
            self.state.recovery_count += 1
            self.state.last_recovered_at = _now()
            if self.state.status == "paused":
                self.state.status = "running"
                self.state.terminal_reason = ""
            elif self.state.status != "running":
                raise ValueError("cannot resume a terminal continuous run")
        else:
            continuous_id = run_id or datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:8]
            self.state = ContinuousRunState(
                continuous_id, _now(), max_cycles, max_runtime_seconds,
                per_mission_attempts, updated_at=_now(), preset=preset, guidance=guidance,
                selected_local_sources=list(selected_local_sources or [
                    "repository", "test_health", "prior_loop_runs",
                ]),
                prepare_pull_request=prepare_pull_request,
                per_cycle_runtime_seconds=per_cycle_runtime_seconds or max_runtime_seconds,
                pause_before_cycle=pause_before_cycle,
            )
        self._save()

    def _emit(self, event_type: str, cycle: ImprovementCycle | None = None) -> None:
        if self.event_callback:
            self.event_callback({
                "type": event_type, "at": _now(), "run": self.state.to_dict(),
                "cycle": cycle.to_dict() if cycle else None,
                "remaining_budget": {
                    "cycles": max(0, self.max_cycles - self.state.completed_cycles),
                    "runtime_seconds": max(0, int(self.max_runtime_seconds - self.state.elapsed_runtime_seconds)),
                    "per_mission_attempts": self.per_mission_attempts,
                },
            })

    def _save(self) -> None:
        path = self.run_store.directory / f"{self.state.run_id}.json"
        if path.exists():
            # Controls arrive through a separate desktop command while this
            # coordinator may be busy inside V3. Merge them before every save
            # so an in-flight progress write cannot erase the user's command.
            persisted = self.run_store.load(self.state.run_id)
            known = {(item.get("action"), item.get("at")) for item in self.state.control_events}
            for item in persisted.control_events:
                if (item.get("action"), item.get("at")) not in known:
                    self.state.control_events.append(item)
            if any(item.get("action") == "change_limits" for item in persisted.control_events):
                self.state.max_cycles = persisted.max_cycles
                self.state.max_runtime_seconds = persisted.max_runtime_seconds
                self.state.per_mission_attempts = persisted.per_mission_attempts
                self.state.per_cycle_runtime_seconds = persisted.per_cycle_runtime_seconds
            if persisted.status in {"paused", "cancelled", "ended"}:
                self.state.status = persisted.status
                self.state.terminal_reason = persisted.terminal_reason
        self.state.updated_at = _now()
        self.run_store.save(self.state)

    def request_pause(self) -> None:
        self._pause_requested = True
        self._control("pause_requested")

    def request_cancel(self) -> None:
        self._cancel_requested = True
        self._control("cancel_requested")

    def request_stop_after_cycle(self) -> None:
        self._stop_after_cycle = True
        self._control("stop_after_cycle_requested")

    def _control(self, action: str) -> None:
        self.state.control_events.append({"action": action, "at": _now()})
        self._save()

    def _remaining_seconds(self) -> int:
        current = self.clock()
        self.state.elapsed_runtime_seconds += max(0.0, current - self._last_tick)
        self._last_tick = current
        self._save()
        return max(0, int(self.max_runtime_seconds - self.state.elapsed_runtime_seconds))

    def _stop(self, status: str, reason: str) -> ContinuousRunState:
        self.state.status = status
        self.state.terminal_reason = reason
        if status != "paused":
            self.state.active_cycle_id = None
        self._save()
        self._emit("continuous.completed")
        return self.state

    def _sync_controls(self) -> str | None:
        """Refresh controls written by another bridge process at safe boundaries."""
        persisted = self.run_store.load(self.state.run_id)
        self.state.control_events = persisted.control_events
        self.state.status = persisted.status
        self.state.terminal_reason = persisted.terminal_reason
        self.state.max_cycles = self.max_cycles = persisted.max_cycles
        self.state.max_runtime_seconds = self.max_runtime_seconds = persisted.max_runtime_seconds
        self.state.per_mission_attempts = self.per_mission_attempts = persisted.per_mission_attempts
        self.state.per_cycle_runtime_seconds = persisted.per_cycle_runtime_seconds or self.state.max_runtime_seconds
        actions = {item.get("action") for item in persisted.control_events}
        self._stop_after_cycle = "stop_after_cycle" in actions or "stop_after_cycle_requested" in actions
        if persisted.status == "paused":
            return "paused"
        if persisted.status in {"cancelled", "ended"}:
            return persisted.status
        return None

    def _apply_override(self, cycle: ImprovementCycle) -> None:
        overrides = [
            item for item in self.state.control_events
            if item.get("action") == "override_opportunity" and item.get("opportunity_id")
        ]
        if not overrides:
            return
        selected = next(
            (item for item in cycle.opportunities if item.get("id") == overrides[-1]["opportunity_id"] and item.get("status") == "open"),
            None,
        )
        if selected is None:
            return
        cycle.decision = {
            "action": "improve", "decided_at": _now(), "opportunity_id": selected["id"],
            "goal": {
                "title": selected["title"], "description": selected["description"],
                "acceptance_criteria": selected["acceptance_evidence"],
                "assigned_specialist": selected["assigned_specialist"],
                "source_opportunity_id": selected["id"],
            },
            "reason_code": "user_override",
            "rationale": {
                "summary": f"User selected {selected['title']} from the supported shortlist.",
                "evidence_observation_ids": selected["source_observation_ids"],
                "confidence": selected["confidence"],
                "factors": {"selection_method": "user_override", "priority": selected["priority"]},
            },
        }
        self.signal_service.store.save(cycle)

    @staticmethod
    def _mission_dict(result: Any) -> dict[str, Any]:
        if hasattr(result, "to_dict"):
            result = result.to_dict()
        if not isinstance(result, dict):
            raise ValueError("V3 mission executor must return structured run state")
        return result

    def _mission_progress(self, event: dict[str, Any], cycle: ImprovementCycle) -> None:
        """Persist and stream nested V3 progress while its provider call runs."""
        if not isinstance(cycle.execution, dict):
            cycle.execution = {"status": "started", "started_at": _now()}
        cycle.execution["mission_progress"] = event
        self.signal_service.store.save(cycle)
        self._save()
        self._emit("continuous.mission_event", cycle)

    def _evaluate(self, goal: dict[str, Any], mission: dict[str, Any]) -> dict[str, Any]:
        status = str(mission.get("status", "unknown"))
        tests = [
            event.get("test_result", {}) for event in mission.get("events", [])
            if isinstance(event, dict) and event.get("phase") == "testing"
        ]
        reviews = mission.get("review_results", [])
        review_accepted = bool(reviews and reviews[-1].get("decision") == "accepted")
        tests_passed = bool(tests) and bool(tests[-1].get("passed"))
        task_states = [task.get("status") for task in mission.get("tasks", []) if isinstance(task, dict)]
        criteria = goal.get("acceptance_criteria", [])
        acceptance = [
            {"criterion": item, "supported": status == "accepted" and tests_passed and review_accepted}
            for item in criteria if isinstance(item, str)
        ]
        if self.evaluator is not None:
            classification = self.evaluator(goal, mission)
        elif status == "regressed":
            classification = "regressed"
        elif status == "accepted" and tests_passed and review_accepted and all(value == "completed" for value in task_states):
            classification = "improved"
        else:
            classification = "inconclusive"
        if classification not in {"improved", "inconclusive", "regressed"}:
            raise ValueError("evaluator must classify the result as improved, inconclusive, or regressed")
        return {
            "classification": classification,
            "evaluated_at": _now(),
            "mission_status": status,
            "acceptance_evidence": acceptance,
            "tests": tests,
            "review": reviews[-1] if reviews else None,
            "all_tasks_completed": bool(task_states) and all(value == "completed" for value in task_states),
        }

    def run(self) -> ContinuousRunState:
        self._emit("continuous.started")
        while True:
            external_stop = self._sync_controls()
            if external_stop:
                return self._stop(external_stop, self.state.terminal_reason or f"{external_stop} requested")
            if self._cancel_requested:
                return self._stop("cancelled", "cancellation requested")
            if self._pause_requested:
                return self._stop("paused", "pause requested")
            if self.state.completed_cycles >= self.max_cycles:
                return self._stop("cycle_limit", f"maximum cycles reached ({self.max_cycles})")
            if self.state.pause_before_cycle and self.state.completed_cycles > 0 and not self.state.active_cycle_id:
                return self._stop("paused", "pause before next cycle requested")
            remaining = self._remaining_seconds()
            if remaining <= 0:
                return self._stop("runtime_limit", "maximum continuous runtime reached")

            cycle: ImprovementCycle
            if self.state.active_cycle_id:
                cycle = self.signal_service.store.load(self.state.active_cycle_id)
            else:
                cycle = self.signal_service.run_cycle()
                self.state.cycle_ids.append(cycle.cycle_id)
                self.state.active_cycle_id = cycle.cycle_id
                self._save()
                self._emit("continuous.cycle_observed", cycle)

            external_stop = self._sync_controls()
            if external_stop:
                return self._stop(external_stop, self.state.terminal_reason or f"{external_stop} requested")
            self._apply_override(cycle)

            decision = cycle.decision or {}
            if decision.get("action") != "improve":
                cycle.status = "completed"
                cycle.execution = {
                    "status": "skipped", "reason": "no_supported_opportunity",
                    "finished_at": _now(),
                }
                cycle.evaluation = {
                    "classification": "inconclusive", "evaluated_at": _now(),
                    "reason": "no improvement was executed",
                    "acceptance_evidence": [], "tests": [], "review": None,
                }
                cycle.next_step = {
                    "action": "stop", "reason": "no_supported_opportunity", "recorded_at": _now(),
                }
                self.signal_service.store.save(cycle)
                return self._stop("no_action", str(decision.get("reason_code") or "no supported opportunity"))

            goal = decision.get("goal")
            if not isinstance(goal, dict):
                cycle.status = "completed"
                cycle.execution = {"status": "skipped", "reason": "invalid_goal", "finished_at": _now()}
                cycle.evaluation = {
                    "classification": "inconclusive", "evaluated_at": _now(),
                    "reason": "selected improvement has no structured goal",
                }
                cycle.next_step = {"action": "stop", "reason": "blocking_failure", "recorded_at": _now()}
                self.signal_service.store.save(cycle)
                return self._stop("blocking_failure", "selected improvement has no structured goal")
            cycle.status = "executing"
            cycle.execution = cycle.execution or {
                "status": "started", "started_at": _now(),
                "workflow": "v3_planner_specialist_tester_ux_reviewer",
                "per_mission_attempts": self.per_mission_attempts,
            }
            self.signal_service.store.save(cycle)
            self._emit("continuous.cycle_work_started", cycle)
            if hasattr(self.mission_executor, "set_progress_callback"):
                self.mission_executor.set_progress_callback(lambda event: self._mission_progress(event, cycle))
            external_stop = self._sync_controls()
            if external_stop:
                return self._stop(external_stop, self.state.terminal_reason or f"{external_stop} requested")
            try:
                mission = self._mission_dict(
                    self.mission_executor(goal, self.per_mission_attempts, min(remaining, self.state.per_cycle_runtime_seconds or remaining))
                )
            except Exception as exc:
                cycle.execution.update({"status": "failed", "finished_at": _now(), "error": str(exc)})
                cycle.evaluation = {
                    "classification": "inconclusive", "evaluated_at": _now(),
                    "reason": "mission execution failed before acceptance evidence could be evaluated",
                    "acceptance_evidence": [], "tests": [], "review": None,
                }
                cycle.status = "completed"
                cycle.next_step = {"action": "stop", "reason": "blocking_failure", "recorded_at": _now()}
                self.signal_service.store.save(cycle)
                return self._stop("blocking_failure", f"V3 mission execution failed: {exc}")

            # A control may have been written while the nested V3 mission was
            # running. Refresh it before any save so terminal state cannot be
            # replaced by stale in-memory state or followed by another cycle.
            self._sync_controls()
            cycle.execution.update({
                "status": "completed", "finished_at": _now(),
                "mission_run_id": mission.get("run_id"), "mission_status": mission.get("status"),
                "mission": mission,
            })
            self.state.completed_cycles += 1
            try:
                cycle.evaluation = self._evaluate(goal, mission)
            except Exception as exc:
                cycle.evaluation = {
                    "classification": "inconclusive", "evaluated_at": _now(),
                    "error": str(exc), "mission_status": mission.get("status"),
                }
                cycle.status = "completed"
                cycle.next_step = {"action": "stop", "reason": "blocking_failure", "recorded_at": _now()}
                self.signal_service.store.save(cycle)
                return self._stop("blocking_failure", f"evaluation failed: {exc}")
            classification = cycle.evaluation["classification"]
            cycle.status = "completed"

            mission_status = str(mission.get("status", "unknown"))
            if classification == "regressed":
                next_action, reason = "stop", "regression"
            elif mission_status in self.APPROVAL_STATUSES:
                next_action, reason = "stop", "approval_boundary"
            elif mission_status in self.TERMINAL_MISSION_STATUSES:
                next_action, reason = "stop", "blocking_failure"
            elif self._stop_after_cycle:
                next_action, reason = "stop", "stop_after_cycle"
            elif self.state.completed_cycles >= self.max_cycles:
                next_action, reason = "stop", "cycle_limit"
            elif self._remaining_seconds() <= 0:
                next_action, reason = "stop", "runtime_limit"
            else:
                next_action, reason = "refresh_signals", "cycle_evaluated"
            cycle.next_step = {"action": next_action, "reason": reason, "recorded_at": _now()}
            self.signal_service.store.save(cycle)
            self._emit("continuous.cycle_evaluated", cycle)
            self.state.active_cycle_id = None
            self._save()

            if reason == "regression":
                return self._stop("regressed", "evaluation detected a regression")
            if reason == "approval_boundary":
                return self._stop("awaiting_approval", "V3 mission reached an approval boundary")
            if reason == "blocking_failure":
                return self._stop("blocking_failure", f"V3 mission stopped with {mission_status}")
            if reason == "stop_after_cycle":
                return self._stop("stopped", "stop after current cycle requested")
            if reason == "cycle_limit":
                return self._stop("cycle_limit", f"maximum cycles reached ({self.max_cycles})")
            if reason == "runtime_limit":
                return self._stop("runtime_limit", "maximum continuous runtime reached")
