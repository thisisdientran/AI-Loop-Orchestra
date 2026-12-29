import io
import json
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from loop_engine import bridge
from loop_engine.engine import LoopEngine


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


if __name__ == "__main__":
    unittest.main()
