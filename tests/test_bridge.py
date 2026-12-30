import io
import json
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from loop_engine import bridge
from loop_engine.continuous_contract import (
    apply_control, continuous_snapshot, resolve_limits, resolve_signal_sources,
)
from loop_engine.engine import LoopEngine
from loop_engine.improvement import ProductSignalService
from loop_engine.models import ContinuousRunState, ImprovementCycle


class SequenceSignals:
    id = "journey"
    kind = "supplied"
    label = "Journey signals"

    def __init__(self):
        self.calls = 0

    def collect(self, repo):
        self.calls += 1
        name = "first" if self.calls == 1 else "second"
        return [{
            "kind": "feedback", "summary": f"Improve {name}", "fingerprint": name,
            "actionable": True, "priority": 50,
            "acceptance_evidence": [f"Verify {name}"], "evidence": {"source": "test"},
        }]


def accepted_mission():
    return {
        "run_id": "nested-v3", "status": "accepted",
        "tasks": [{"status": "completed"}],
        "events": [{"phase": "testing", "test_result": {"passed": True, "summary": "ok"}}],
        "review_results": [{"decision": "accepted", "findings": "ok"}],
    }


class BridgeJourneyTests(unittest.TestCase):
    def test_bridge_streams_complete_v3_journey_to_awaiting_approval(self):
        """Exercise the JSON-lines bridge without touching GitHub or a remote."""
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            (repo / "planner.py").write_text(
                """import json
print(json.dumps({"mission_summary": "Ship the bridge journey", "tasks": [
    {"id": "CORE", "priority": 1, "title": "Build the core", "description": "Create core output", "acceptance_criteria": ["Core exists"], "dependencies": [], "assigned_specialist": "backend"},
    {"id": "UI", "priority": 2, "title": "Build Mission Control", "description": "Create UI output", "acceptance_criteria": ["UI exists"], "dependencies": ["CORE"], "assigned_specialist": "ui-specialist"}
]}))
""",
                encoding="utf-8",
            )
            (repo / "developer.py").write_text(
                """import json
import sys
from pathlib import Path
prompt = sys.stdin.read()
context = json.loads(prompt[prompt.index('{'):])
task = context["task"]
Path(task["id"].lower() + ".txt").write_text("done", encoding="utf-8")
print(json.dumps({"discoveries": ["Completed " + task["id"]], "blockers": []}))
""",
                encoding="utf-8",
            )

            def engine_factory(**kwargs):
                return LoopEngine(
                    repo=kwargs["repo"],
                    planner_command="python3 planner.py",
                    developer_command="python3 developer.py",
                    reviewer_command=(
                        "python3 -c \"print('{\\\"decision\\\":\\\"accept\\\","
                        "\\\"findings\\\":\\\"Complete and safe\\\"}')\""
                    ),
                    tester_command="python3 -c \"print('deterministic checks passed')\"",
                    max_iterations=kwargs["max_iterations"],
                    max_runtime_seconds=kwargs["max_runtime_seconds"],
                    deliver_changes=kwargs["deliver_changes"],
                    goal=kwargs["goal"],
                    event_callback=kwargs["event_callback"],
                )

            request = {
                "repo": str(repo),
                "goal": "Deliver a reviewed V3 mission",
                "max_iterations": 4,
                "max_runtime_seconds": 30,
                "deliver": True,
            }
            output = io.StringIO()
            delivery = {
                "status": "awaiting_approval",
                "branch": "feature/v3",
                "base": "main",
                "pr_url": "https://github.example/pull/73",
            }

            with (
                patch("sys.stdin", io.StringIO(json.dumps(request))),
                patch("loop_engine.bridge.find_codex", return_value="/mock/codex"),
                patch("loop_engine.bridge.LoopEngine", side_effect=engine_factory),
                patch("loop_engine.engine.deliver", return_value=delivery) as mocked_delivery,
                redirect_stdout(output),
            ):
                exit_code = bridge.main()

            messages = [json.loads(line) for line in output.getvalue().splitlines()]
            events = [message["event"] for message in messages if message["type"] == "event"]
            complete = messages[-1]

            self.assertEqual(exit_code, 0)
            self.assertEqual(complete["type"], "complete")
            self.assertEqual(complete["state"]["status"], "awaiting_approval")
            self.assertEqual(complete["state"]["final_outcome"]["pr_url"], delivery["pr_url"])
            self.assertEqual(
                [task["status"] for task in complete["state"]["tasks"]],
                ["completed", "completed"],
            )
            event_types = [event["type"] for event in events]
            for expected in (
                "planning.started",
                "planning.completed",
                "development.started",
                "testing.passed",
                "task.completed",
                "reviewing.accepted",
                "delivery.started",
                "delivery.awaiting_approval",
            ):
                self.assertIn(expected, event_types)
            self.assertTrue(all("snapshot" in event and "progress" in event for event in events))
            self.assertEqual(len(complete["state"]["discoveries"]), 2)
            mocked_delivery.assert_called_once()

    def test_continuous_bridge_streams_deterministic_multi_cycle_structured_journey(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            service = ProductSignalService(repo, providers=[SequenceSignals()])
            output = io.StringIO()
            request = {"repo": str(repo), "mode": "continuous", "preset": "quick"}

            with (
                patch("loop_engine.bridge.find_codex", return_value="/mock/codex"),
                patch("loop_engine.bridge.ProductSignalService", return_value=service),
                patch("loop_engine.bridge.V3MissionExecutor", return_value=lambda *args: accepted_mission()),
                redirect_stdout(output),
            ):
                exit_code = bridge.handle_request(request)

            messages = [json.loads(line) for line in output.getvalue().splitlines()]
            self.assertEqual(exit_code, 0)
            self.assertEqual(messages[-1]["type"], "continuous_complete")
            snapshot = messages[-1]["snapshot"]
            self.assertEqual(snapshot["run"]["status"], "cycle_limit")
            self.assertEqual(snapshot["cycle_progress"], {
                "completed": 2, "limit": 2, "active_cycle_id": None,
            })
            self.assertEqual(len(snapshot["history"]), 2)
            self.assertEqual(snapshot["history"][0]["execution"]["mission"]["status"], "accepted")
            self.assertTrue(snapshot["history"][0]["evaluation"]["acceptance_evidence"][0]["supported"])
            event_types = [item["event"]["type"] for item in messages if item["type"] == "continuous_event"]
            self.assertIn("continuous.cycle_observed", event_types)
            self.assertIn("continuous.cycle_evaluated", event_types)

    def test_presets_custom_validation_controls_terminal_guard_and_recovery(self):
        quick = resolve_limits({"preset": "quick"})
        self.assertEqual((quick["max_cycles"], quick["max_runtime_seconds"], quick["per_mission_attempts"]), (2, 1800, 2))
        with self.assertRaisesRegex(ValueError, "choose preset 'custom'"):
            resolve_limits({"preset": "quick", "max_cycles": 7})
        with self.assertRaisesRegex(ValueError, "between 600"):
            resolve_limits({
                "preset": "custom", "max_cycles": 2,
                "max_runtime_seconds": 10, "per_mission_attempts": 2,
            })

        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            cycle = ImprovementCycle(
                "cycle-1", "now", opportunities=[{
                    "id": "OPP-2", "status": "open", "title": "Second", "description": "Do it",
                    "acceptance_evidence": ["Verified"], "assigned_specialist": "backend",
                    "source_observation_ids": ["OBS-2"], "confidence": 0.9, "priority": 80,
                }],
            )
            service = ProductSignalService(repo, providers=[])
            service.store.save(cycle)
            state = ContinuousRunState(
                "recover-me", "now", 5, 7200, 3, cycle_ids=[cycle.cycle_id],
                active_cycle_id=cycle.cycle_id, completed_cycles=1,
            )
            from loop_engine.improvement import ContinuousRunStore
            ContinuousRunStore(repo).save(state)

            overridden = apply_control(repo, state.run_id, "override_opportunity", {"opportunity_id": "OPP-2"})
            self.assertEqual(overridden["history"][0]["cycle_id"], "cycle-1")
            self.assertEqual(overridden["run"]["control_events"][-1]["action"], "override_opportunity")
            changed = apply_control(repo, state.run_id, "change_limits", {
                "max_cycles": 8, "max_runtime_seconds": 9000, "per_mission_attempts": 4,
            })
            self.assertEqual(changed["remaining_budget"]["cycles"], 7)
            paused = apply_control(repo, state.run_id, "pause")
            self.assertTrue(paused["recoverable"])
            self.assertEqual(paused["phase"], "paused")
            resumed = apply_control(repo, state.run_id, "resume")
            self.assertEqual(resumed["run"]["status"], "running")
            ended = apply_control(repo, state.run_id, "end_now")
            self.assertFalse(ended["recoverable"])
            self.assertEqual(continuous_snapshot(repo, state.run_id)["history"][0]["cycle_id"], "cycle-1")
            with self.assertRaisesRegex(ValueError, "terminal"):
                apply_control(repo, state.run_id, "resume")

    def test_continuous_contract_validates_and_persists_selected_sources_and_pr_opt_in(self):
        self.assertEqual(resolve_signal_sources({"selected_local_sources": ["test_health"]}), ["test_health"])
        with self.assertRaisesRegex(ValueError, "at least one"):
            resolve_signal_sources({"selected_local_sources": []})
        with self.assertRaisesRegex(ValueError, "unsupported local signal source"):
            resolve_signal_sources({"selected_local_sources": ["remote_analytics"]})

        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            captured = {}

            class CapturingService(ProductSignalService):
                def __init__(self, path, providers):
                    captured["provider_ids"] = [provider.id for provider in providers]
                    super().__init__(path, providers=[])

            request = {
                "repo": str(repo), "mode": "continuous", "preset": "quick",
                "selected_local_sources": ["prior_loop_runs"],
                "prepare_pull_request": True,
            }
            with (
                patch("loop_engine.bridge.find_codex", return_value="/mock/codex"),
                patch("loop_engine.bridge.ProductSignalService", CapturingService),
                redirect_stdout(io.StringIO()),
            ):
                bridge.handle_request(request)

            from loop_engine.improvement import ContinuousRunStore
            runs = list(ContinuousRunStore(repo).directory.glob("*.json"))
            state = ContinuousRunStore(repo).load(runs[0].stem)
            self.assertEqual(captured["provider_ids"], ["prior_loop_runs"])
            self.assertEqual(state.selected_local_sources, ["prior_loop_runs"])
            self.assertTrue(state.prepare_pull_request)
            snapshot = continuous_snapshot(repo, state.run_id)
            self.assertEqual(snapshot["run"]["selected_local_sources"], ["prior_loop_runs"])
            self.assertTrue(snapshot["run"]["prepare_pull_request"])

    def test_continuous_contract_exposes_preflight_and_separates_product_direction(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            output = io.StringIO()
            with redirect_stdout(output):
                exit_code = bridge.handle_request({"action": "signal_sources", "repo": str(repo)})
            message = json.loads(output.getvalue())
            self.assertEqual(exit_code, 0)
            self.assertEqual(message["type"], "signal_sources")
            self.assertEqual([source["id"] for source in message["sources"]], ["repository", "test_health", "prior_loop_runs"])

            captured = {}

            class CapturingService(ProductSignalService):
                def __init__(self, path, providers):
                    captured["provider_ids"] = [provider.id for provider in providers]
                    super().__init__(path, providers=[])

            request = {
                "repo": str(repo), "mode": "continuous", "preset": "quick",
                "selected_local_sources": ["repository"],
                "product_direction": "Make setup easier for new teams.",
                "pause_before_cycle": True, "prepare_pull_request": True,
                "per_cycle_runtime_seconds": 900,
            }
            with (
                patch("loop_engine.bridge.find_codex", return_value="/mock/codex"),
                patch("loop_engine.bridge.ProductSignalService", CapturingService),
                redirect_stdout(io.StringIO()),
            ):
                bridge.handle_request(request)
            from loop_engine.improvement import ContinuousRunStore
            runs = list(ContinuousRunStore(repo).directory.glob("*.json"))
            state = ContinuousRunStore(repo).load(runs[0].stem)
            self.assertEqual(captured["provider_ids"], ["repository", "product_direction"])
            self.assertTrue(state.pause_before_cycle)
            self.assertEqual(state.per_cycle_runtime_seconds, 900)
            self.assertTrue(state.prepare_pull_request)

    def test_malformed_bridge_request_returns_actionable_error(self):
        output = io.StringIO()
        with patch("sys.stdin", io.StringIO("{bad")), redirect_stdout(output):
            exit_code = bridge.main()
        message = json.loads(output.getvalue())
        self.assertEqual(exit_code, 1)
        self.assertEqual(message["type"], "error")
        self.assertIn("valid JSON", message["message"])


if __name__ == "__main__":
    unittest.main()
