import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from loop_engine.continuous_contract import apply_control, continuous_snapshot
from loop_engine.engine import task_from_plan
from loop_engine.improvement import ContinuousRunStore, V3MissionExecutor
from loop_engine.models import ContinuousRunState
from loop_engine.improvement import ProductSignalService
from loop_engine.preflight import run_preflight


class ReliabilityTests(unittest.TestCase):
    def test_preflight_reports_codex_without_spending_tokens(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            result = run_preflight(repo, lambda: "/definitely/missing/codex")
            self.assertFalse(result["ready"])
            self.assertEqual(result["checks"][1]["action"], "repair_codex")

    def test_provider_logs_are_not_improvement_opportunities(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)

            class NoisyProvider:
                id = "noisy"
                kind = "test"
                label = "Noisy provider"

                def collect(self, _repo):
                    return [{
                        "summary": "ERROR: Your workspace is out of credits. ERROR: MCP server unavailable",
                        "kind": "provider_error", "actionable": True,
                        "title": "Restore credits", "acceptance_evidence": ["retry"],
                    }]

            cycle = ProductSignalService(repo, providers=[NoisyProvider()]).run_cycle()
            self.assertEqual(cycle.observations, [])
            self.assertIsNone(cycle.decision["opportunity_id"])

    def test_ux_designer_is_not_activated_without_explicit_ui_gate(self):
        task = task_from_plan({"title": "Inspect blocker", "assigned_specialist": "ux-designer"})
        self.assertEqual(task.assigned_specialist, "developer")

    def test_stale_run_can_be_recovered_and_resumed_safely(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            old = (datetime.now(timezone.utc) - timedelta(seconds=180)).isoformat()
            state = ContinuousRunState("stale", old, 5, 7200, 3, updated_at=old, status="running")
            ContinuousRunStore(repo).save(state)
            snapshot = continuous_snapshot(repo, "stale")
            self.assertTrue(snapshot["stalled"])
            recovered = apply_control(repo, "stale", "recover_stalled")
            self.assertEqual(recovered["run"]["status"], "paused")
            self.assertTrue(recovered["recoverable"])

    def test_executor_streams_nested_progress_callback(self):
        with tempfile.TemporaryDirectory() as directory, patch("loop_engine.engine.LoopEngine") as engine:
            engine.return_value.run.return_value.to_dict.return_value = {"status": "accepted"}
            seen = []
            executor = V3MissionExecutor(Path(directory), "planner", "developer", "reviewer", "tester")
            executor.set_progress_callback(seen.append)
            executor({"title": "Small task"}, 1, 30)
            engine.assert_called_once()
            self.assertIsNotNone(engine.call_args.kwargs["event_callback"])
            engine.call_args.kwargs["event_callback"]({"type": "development.started"})
            self.assertEqual(seen, [{"type": "development.started"}])


if __name__ == "__main__":
    unittest.main()
