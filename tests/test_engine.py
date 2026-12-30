import json
import argparse
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from loop_engine.engine import LoopEngine, tasks_from_plan
from loop_engine.cli import positive_int
from loop_engine.delivery import DeliveryError
from loop_engine.models import RunState, Task


class LoopEngineTests(unittest.TestCase):
    def test_v3_model_serialization_preserves_structured_backlog(self):
        task = Task(
            "Build model", "Persist mission state", ["Round trips"], id="MODEL-1",
            priority=2, dependencies=["DISCOVERY-1"], assigned_specialist="backend",
            attempts=1, changed_files=["loop_engine/models.py"],
        )
        state = RunState("run-1", "2026-01-01T00:00:00+00:00")
        state.mission = {"original_request": "Build V3", "created_at": state.started_at, "summary": "V3"}
        state.tasks = [task.to_dict()]
        state.final_outcome = {"request_satisfied": True, "completed_task_ids": ["MODEL-1"]}

        serialized = json.loads(json.dumps(state.to_dict()))

        self.assertEqual(serialized["mission"]["original_request"], "Build V3")
        self.assertEqual(serialized["tasks"][0]["dependencies"], ["DISCOVERY-1"])
        self.assertEqual(serialized["tasks"][0]["assigned_specialist"], "backend")
        self.assertTrue(serialized["final_outcome"]["request_satisfied"])

    def test_rich_plan_is_dependency_safe_and_older_plan_gets_stable_id(self):
        rich = tasks_from_plan({"tasks": [
            {"id": "SECOND", "priority": 1, "title": "Second", "dependencies": ["FIRST"]},
            {"id": "FIRST", "priority": 5, "title": "First", "assigned_specialist": "researcher"},
        ]})
        legacy = tasks_from_plan({"title": "Legacy task"})

        self.assertEqual([task.id for task in rich], ["FIRST", "SECOND"])
        self.assertEqual(legacy[0].id, "TASK-001")
        self.assertEqual(legacy[0].assigned_specialist, "developer")

    def test_event_is_persisted_before_callback_with_structured_progress(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            snapshots = []
            engine = LoopEngine(repo, "x", "x", "x", "x")

            def callback(event):
                persisted = json.loads((engine.run_dir / "state.json").read_text())
                snapshots.append((event, persisted["events"][-1]))

            engine.event_callback = callback
            engine._event("planning", "started", mission=engine.state.mission)

            emitted, persisted = snapshots[0]
            self.assertEqual(emitted, persisted)
            self.assertEqual(emitted["type"], "planning.started")
            self.assertEqual(emitted["progress"]["total_tasks"], 0)
            self.assertEqual(emitted["snapshot"]["mission"]["original_request"], "")
            self.assertEqual(emitted["snapshot"]["tasks"], [])
            self.assertEqual(emitted["snapshot"]["agents"][0]["id"], "planner")
            self.assertIn("discoveries", emitted["snapshot"])
            self.assertIn("review_results", emitted["snapshot"])

    def test_malformed_reviewer_response_is_blocked_and_preserved(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            planner = "python3 -c \"print('{\\\"title\\\":\\\"task\\\"}')\""
            developer = "python3 -c \"pass\""
            reviewer = "python3 -c \"print('{\\\"summary\\\":\\\"missing decision\\\"}')\""
            tester = "python3 -c \"pass\""

            engine = LoopEngine(repo, planner, developer, reviewer, tester, max_iterations=1, max_runtime_seconds=30)
            state = engine.run()

            self.assertEqual(state.status, "blocked")
            self.assertIn("recognized string decision", state.terminal_reason)
            report = json.loads((engine.run_dir / "report.json").read_text())
            self.assertEqual(report["mission"]["original_request"], "")
            self.assertEqual(report["final_outcome"]["status"], "blocked")

    def test_changed_paths_preserve_modified_tracked_filename(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            filename = "tracked file.txt"
            (repo / filename).write_text("before", encoding="utf-8")
            subprocess.run(["git", "add", filename], cwd=repo, check=True)
            subprocess.run(
                [
                    "git", "-c", "user.name=Test User", "-c", "user.email=test@example.com",
                    "commit", "-qm", "initial",
                ],
                cwd=repo,
                check=True,
            )
            (repo / filename).write_text("after", encoding="utf-8")

            engine = LoopEngine(repo, "x", "x", "x", "x")

            self.assertIn(filename, engine._changed_paths())

    def test_changed_paths_preserve_untracked_filename(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            filename = 'draft "quoted" café file.txt'
            (repo / filename).write_text("content", encoding="utf-8")

            engine = LoopEngine(repo, "x", "x", "x", "x")

            self.assertIn(filename, engine._changed_paths())

    def test_changed_paths_use_rename_destination(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            source = "original name.txt"
            destination = "renamed café file.txt"
            (repo / source).write_text("content", encoding="utf-8")
            subprocess.run(["git", "add", source], cwd=repo, check=True)
            subprocess.run(
                [
                    "git",
                    "-c",
                    "user.name=Test User",
                    "-c",
                    "user.email=test@example.com",
                    "commit",
                    "-qm",
                    "initial",
                ],
                cwd=repo,
                check=True,
            )
            subprocess.run(["git", "mv", source, destination], cwd=repo, check=True)

            engine = LoopEngine(repo, "x", "x", "x", "x")
            changed_paths = engine._changed_paths()

            self.assertIn(destination, changed_paths)
            self.assertNotIn(source, changed_paths)

    def test_diff_includes_untracked_file_when_name_appears_in_tracked_diff(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            tracked = repo / "tracked.txt"
            tracked.write_text("before\n", encoding="utf-8")
            subprocess.run(["git", "add", tracked.name], cwd=repo, check=True)
            subprocess.run(
                [
                    "git", "-c", "user.name=Test User", "-c", "user.email=test@example.com",
                    "commit", "-qm", "initial",
                ],
                cwd=repo,
                check=True,
            )
            untracked_name = "new-file.txt"
            tracked.write_text(f"mention {untracked_name}\n", encoding="utf-8")
            (repo / untracked_name).write_text("untracked content", encoding="utf-8")

            diff = LoopEngine(repo, "x", "x", "x", "x")._diff_text()

            self.assertEqual(diff.count(f"+++ b/{untracked_name}"), 1)
            self.assertEqual(diff.count("untracked content"), 1)

    def test_diff_appends_each_untracked_text_file_once(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            files = {
                "first file.txt": "first content",
                "nested/second.txt": "second content",
            }
            for name, content in files.items():
                path = repo / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content, encoding="utf-8")

            diff = LoopEngine(repo, "x", "x", "x", "x")._diff_text()

            for name, content in files.items():
                self.assertEqual(diff.count(f"+++ b/{name}"), 1)
                self.assertEqual(diff.count(content), 1)

    def test_diff_uses_placeholder_for_untracked_binary_file(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            filename = "binary.dat"
            (repo / filename).write_bytes(b"\xff\xfe\x00")

            diff = LoopEngine(repo, "x", "x", "x", "x")._diff_text()

            self.assertEqual(diff.count(f"+++ b/{filename}"), 1)
            self.assertEqual(diff.count("[binary or unreadable file]"), 1)

    def test_limits_must_be_positive(self):
        with self.assertRaises(argparse.ArgumentTypeError):
            positive_int("0")
        with self.assertRaises(ValueError):
            LoopEngine(Path(tempfile.gettempdir()), "x", "x", "x", "x", max_iterations=0)

    def test_full_flow_retries_after_test_failure_then_accepts(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            (repo / "counter.txt").write_text("0")
            planner = "python3 -c \"print('{' + chr(34) + 'title' + chr(34) + ': ' + chr(34) + 'make progress' + chr(34) + ', ' + chr(34) + 'description' + chr(34) + ': ' + chr(34) + 'small task' + chr(34) + '}')\""
            developer = "python3 -c \"from pathlib import Path; p=Path('counter.txt'); p.write_text(str(int(p.read_text())+1))\""
            reviewer = "python3 -c \"print('{\\\"decision\\\":\\\"accept\\\",\\\"findings\\\":\\\"looks good\\\"}')\""
            tester = "python3 -c \"from pathlib import Path; raise SystemExit(0 if int(Path('counter.txt').read_text()) >= 2 else 1)\""
            engine = LoopEngine(repo, planner, developer, reviewer, tester, max_iterations=3, max_runtime_seconds=30)
            state = engine.run()
            self.assertEqual(state.status, "accepted", state.terminal_reason)
            self.assertEqual(state.iteration, 2)
            self.assertTrue((engine.run_dir / "report.md").exists())
            adaptations = [
                event for event in state.events
                if event["phase"] == "coordination" and event["status"] == "reprioritized"
            ]
            self.assertEqual(adaptations[0]["source"], "test_failure")
            self.assertEqual(state.tasks[0]["attempts"], 2)

    def test_max_iterations_persists_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            planner = "python3 -c \"print('{\\\"title\\\":\\\"task\\\"}')\""
            developer = "python3 -c \"pass\""
            reviewer = "python3 -c \"print('{\\\"decision\\\":\\\"accept\\\"}')\""
            tester = "python3 -c \"raise SystemExit(1)\""
            state = LoopEngine(repo, planner, developer, reviewer, tester, max_iterations=2, max_runtime_seconds=30).run()
            self.assertEqual(state.status, "max_iterations")
            self.assertEqual(state.iteration, 2)

    def test_failing_developer_that_touches_secret_path_is_blocked(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            planner = "python3 -c \"print('{\\\"title\\\":\\\"task\\\"}')\""
            developer = "python3 -c \"from pathlib import Path; Path('.env').write_text('secret'); raise SystemExit(1)\""
            reviewer = "python3 -c \"print('{\\\"decision\\\":\\\"accept\\\"}')\""
            tester = "python3 -c \"pass\""

            state = LoopEngine(
                repo, planner, developer, reviewer, tester, max_runtime_seconds=30
            ).run()

            self.assertEqual(state.status, "blocked")
            self.assertIn("protected secret path", state.terminal_reason)
            self.assertIn(".env", state.terminal_reason)

    def test_failing_developer_recovers_on_later_attempt_with_error_context(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            planner = "python3 -c \"print('{\\\"title\\\":\\\"task\\\"}')\""
            (repo / "developer.py").write_text(
                """from pathlib import Path
import sys

prompt = sys.stdin.read()
attempt_path = Path("attempt.txt")
attempt = int(attempt_path.read_text()) + 1 if attempt_path.exists() else 1
attempt_path.write_text(str(attempt))
if attempt == 1:
    print("first attempt exploded", file=sys.stderr)
    raise SystemExit(1)
if "first attempt exploded" not in prompt:
    print("missing recovery context", file=sys.stderr)
    raise SystemExit(2)
Path("recovered.txt").write_text("yes")
""",
                encoding="utf-8",
            )
            developer = "python3 developer.py"
            reviewer = "python3 -c \"print('{\\\"decision\\\":\\\"accept\\\"}')\""
            tester = "python3 -c \"pass\""

            state = LoopEngine(
                repo, planner, developer, reviewer, tester,
                max_iterations=3, max_runtime_seconds=30,
            ).run()

            self.assertEqual(state.status, "accepted")
            self.assertEqual(state.iteration, 2)
            self.assertEqual((repo / "recovered.txt").read_text(), "yes")
            failed_events = [
                event for event in state.events
                if event["phase"] == "development" and event["status"] == "failed"
            ]
            self.assertEqual(len(failed_events), 1)
            self.assertIn("first attempt exploded", failed_events[0]["output"])

    def test_repeated_safe_developer_failures_exhaust_iterations(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            planner = "python3 -c \"print('{\\\"title\\\":\\\"task\\\"}')\""
            developer = "python3 -c \"import sys; print('still broken', file=sys.stderr); raise SystemExit(1)\""
            reviewer = "python3 -c \"print('{\\\"decision\\\":\\\"accept\\\"}')\""
            tester = "python3 -c \"pass\""

            state = LoopEngine(
                repo, planner, developer, reviewer, tester,
                max_iterations=2, max_runtime_seconds=30,
            ).run()

            self.assertEqual(state.status, "max_iterations")
            self.assertEqual(state.iteration, 2)
            failed_events = [
                event for event in state.events
                if event["phase"] == "development" and event["status"] == "failed"
            ]
            self.assertEqual(len(failed_events), 2)
            self.assertTrue(all("still broken" in event["output"] for event in failed_events))

    def test_malformed_planner_output_is_blocked_and_reported(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            planner = "python3 -c \"print('{}')\""
            developer = "python3 -c \"pass\""
            reviewer = "python3 -c \"print('{\\\"decision\\\":\\\"accept\\\"}')\""
            tester = "python3 -c \"pass\""
            engine = LoopEngine(repo, planner, developer, reviewer, tester, max_runtime_seconds=30)
            state = engine.run()
            self.assertEqual(state.status, "blocked")
            self.assertIn("title", state.terminal_reason)
            self.assertTrue((engine.run_dir / "state.json").exists())
            self.assertTrue((engine.run_dir / "report.json").exists())
            self.assertTrue((engine.run_dir / "report.md").exists())

    def test_rejected_review_returns_to_developer(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            (repo / "counter.txt").write_text("0")
            planner = "python3 -c \"print('{\\\"title\\\":\\\"task\\\"}')\""
            developer = "python3 -c \"from pathlib import Path; p=Path('counter.txt'); p.write_text(str(int(p.read_text())+1))\""
            reviewer = "python3 -c \"from pathlib import Path; print('{\\\"decision\\\":\\\"accept\\\"}' if int(Path('counter.txt').read_text()) >= 2 else '{\\\"decision\\\":\\\"reject\\\",\\\"findings\\\":\\\"try again\\\"}')\""
            tester = "python3 -c \"pass\""
            engine = LoopEngine(repo, planner, developer, reviewer, tester, max_iterations=3, max_runtime_seconds=30)
            state = engine.run()
            self.assertEqual(state.status, "accepted")
            self.assertEqual(state.iteration, 2)
            self.assertTrue(any(event["status"] == "rejected" for event in state.events))
            self.assertEqual([task["status"] for task in state.tasks], ["completed", "completed"])
            self.assertEqual(state.tasks[0]["id"], "TASK-001")
            self.assertEqual(state.tasks[1]["id"], "FOLLOWUP-001")
            self.assertEqual(len(state.review_results), 2)
            self.assertEqual(
                sum(event["phase"] == "reviewing" and event["status"] == "started" for event in state.events),
                2,
            )
            self.assertTrue(any(
                event["phase"] == "coordination" and event["status"] == "follow_up_created"
                for event in state.events
            ))

    def test_coordinator_selects_highest_priority_ready_task_and_uses_specialist_prompt(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            (repo / "developer.py").write_text(
                """import json
import sys
from pathlib import Path

prompt = sys.stdin.read()
context = json.loads(prompt[prompt.index('{'):])
task = context['task']
if task['assigned_specialist'] == 'ui-specialist':
    assert 'You are the Ui Specialist' in prompt
    assert context['specialist_role'] == 'ui-specialist'
path = Path('order.txt')
previous = path.read_text() if path.exists() else ''
path.write_text(previous + task['id'] + '\\n')
""",
                encoding="utf-8",
            )
            (repo / "planner.py").write_text(
                """import json
print(json.dumps({'tasks': [
    {'id': 'A', 'priority': 5, 'title': 'foundation'},
    {'id': 'B', 'priority': 1, 'title': 'dependent', 'dependencies': ['A']},
    {'id': 'C', 'priority': 3, 'title': 'ui', 'assigned_specialist': 'ui-specialist'},
]}))
""",
                encoding="utf-8",
            )
            planner = "python3 planner.py"
            engine = LoopEngine(
                repo, planner, "python3 developer.py",
                "python3 -c \"print('{\\\"decision\\\":\\\"accept\\\"}')\"",
                "python3 -c \"pass\"", max_iterations=3, max_runtime_seconds=30,
            )

            state = engine.run()

            self.assertEqual(state.status, "accepted", state.terminal_reason)
            self.assertEqual((repo / "order.txt").read_text().splitlines(), ["C", "A", "B"])
            ui_agent = next(agent for agent in state.agents if agent["id"] == "ui-specialist")
            self.assertEqual(ui_agent["completed_task_ids"], ["C"])

    def test_specialists_route_to_distinct_commands(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            (repo / "backend.py").write_text("from pathlib import Path; Path('backend.txt').write_text('backend')\n", encoding="utf-8")
            (repo / "ui.py").write_text("from pathlib import Path; Path('ui.txt').write_text('ui')\n", encoding="utf-8")
            planner = (
                "python3 -c \"print('{\\\"tasks\\\":["
                "{\\\"id\\\":\\\"BACKEND\\\",\\\"title\\\":\\\"backend\\\",\\\"assigned_specialist\\\":\\\"backend\\\"},"
                "{\\\"id\\\":\\\"UI\\\",\\\"title\\\":\\\"ui\\\",\\\"assigned_specialist\\\":\\\"ui-specialist\\\"}]}')\""
            )
            reviewer = "python3 -c \"print('{\\\"decision\\\":\\\"accept\\\"}')\""
            tester = "python3 -c \"pass\""
            state = LoopEngine(
                repo, planner, "python3 -c \"pass\"", reviewer, tester,
                max_iterations=2, max_runtime_seconds=30,
                specialist_commands={"backend": "python3 backend.py", "ui-specialist": "python3 ui.py"},
            ).run()
            self.assertEqual(state.status, "accepted", state.terminal_reason)
            self.assertEqual((repo / "backend.txt").read_text(), "backend")
            self.assertEqual((repo / "ui.txt").read_text(), "ui")

    def test_ui_task_runs_ux_planning_and_visual_review_before_completion(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            (repo / "planner.py").write_text(
                "import json; print(json.dumps({'tasks': [{'id': 'UI', 'title': 'Improve UI', 'description': 'Make the screen clearer', 'assigned_specialist': 'ui-specialist', 'ux_review_required': True}]}))\n",
                encoding="utf-8",
            )
            (repo / "developer.py").write_text(
                "from pathlib import Path; Path('ui.txt').write_text('improved')\n",
                encoding="utf-8",
            )
            (repo / "ux.py").write_text(
                "import json, sys; print(json.dumps({'decision': 'accept', 'findings': 'Clear hierarchy and accessible interaction'} if 'Visually review' in sys.stdin.read() else {'ux_requirements': ['Keep the primary action obvious', 'Preserve keyboard focus visibility']}))\n",
                encoding="utf-8",
            )
            state = LoopEngine(
                repo, "python3 planner.py", "python3 developer.py",
                "python3 -c \"print('{\\\"decision\\\":\\\"accept\\\"}')\"",
                "python3 -c \"pass\"", max_iterations=1, max_runtime_seconds=30,
                specialist_commands={"ui-specialist": "python3 developer.py", "ux-designer": "python3 ux.py"},
                goal="Improve the UI",
            ).run()
            self.assertEqual(state.status, "accepted", state.terminal_reason)
            self.assertEqual(state.tasks[0]["ux_requirements"], ["Keep the primary action obvious", "Preserve keyboard focus visibility"])
            self.assertEqual(len(state.ux_reviews), 1)
            self.assertEqual(state.ux_reviews[0]["reviewer"], "ux-designer")
            self.assertIn("ux_planning.completed", [event["type"] for event in state.events])
            self.assertIn("ux_review.accepted", [event["type"] for event in state.events])

    def test_accepted_run_can_build_delivery_dry_run(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            subprocess.run(["git", "switch", "-c", "feature/loop-delivery", "-q"], cwd=repo, check=True)
            (repo / "counter.txt").write_text("0")
            planner = "python3 -c \"print('{\\\"title\\\":\\\"delivery task\\\"}')\""
            developer = "python3 -c \"from pathlib import Path; Path('counter.txt').write_text('1')\""
            reviewer = "python3 -c \"print('{\\\"decision\\\":\\\"accept\\\",\\\"findings\\\":\\\"safe\\\"}')\""
            tester = "python3 -c \"pass\""
            engine = LoopEngine(
                repo, planner, developer, reviewer, tester, max_iterations=1, max_runtime_seconds=30,
                deliver_changes=True, delivery_dry_run=True,
            )
            state = engine.run()
            self.assertEqual(state.status, "dry_run")
            self.assertTrue(any(event["phase"] == "delivery" for event in state.events))

    def test_successful_delivery_has_complete_handoff_and_awaits_human_approval(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            planner = (
                "python3 -c \"print('{\\\"mission_summary\\\":\\\"Safer delivery\\\","
                "\\\"title\\\":\\\"Prepare PR\\\",\\\"acceptance_criteria\\\":[\\\"Reviewed handoff\\\"]}')\""
            )
            developer = "python3 -c \"from pathlib import Path; Path('result.txt').write_text('done')\""
            reviewer = "python3 -c \"print('{\\\"decision\\\":\\\"accept\\\",\\\"findings\\\":\\\"No blockers\\\"}')\""
            tester = "python3 -c \"print('all checks passed')\""
            captured = {}

            def fake_deliver(repo, run_id, title, body, deadline, **options):
                captured.update(title=title, body=body, options=options)
                return {"status": "awaiting_approval", "pr_url": "https://github.example/pr/42"}

            with patch("loop_engine.engine.deliver", side_effect=fake_deliver):
                engine = LoopEngine(
                    repo, planner, developer, reviewer, tester,
                    max_iterations=1, max_runtime_seconds=30, goal="Ship a safe reviewed PR",
                    deliver_changes=True,
                )
                state = engine.run()

            self.assertEqual(state.status, "awaiting_approval", state.terminal_reason)
            self.assertEqual(state.final_outcome["pr_url"], "https://github.example/pr/42")
            self.assertEqual(captured["title"], "Loop: Safer delivery")
            for text in (
                "Ship a safe reviewed PR", "Prepare PR", "all checks passed",
                "Outcome: accepted", "result.txt", "awaiting human approval",
            ):
                self.assertIn(text, captured["body"])
            delivery = next(event for event in state.events if event["status"] == "awaiting_approval")
            self.assertEqual(delivery["pr_url"], "https://github.example/pr/42")

    def test_delivery_gate_rejects_missing_test_or_review_evidence(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            engine = LoopEngine(repo, "x", "x", "x", "x", goal="goal")
            engine.state.tasks = [{
                "id": "T1", "title": "task", "status": "completed", "changed_files": [],
            }]

            with self.assertRaisesRegex(DeliveryError, "passing test result"):
                engine._delivery_handoff()

            engine.state.events.append({"phase": "testing", "status": "passed", "task_id": "T1"})
            with self.assertRaisesRegex(DeliveryError, "accepted final independent review"):
                engine._delivery_handoff()

    def test_event_callback_receives_persisted_events_and_goal_reaches_planner(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            events = []
            planner = "python3 -c \"print('{\\\"title\\\":\\\"goal task\\\"}')\""
            developer = "python3 -c \"pass\""
            reviewer = "python3 -c \"print('{\\\"decision\\\":\\\"accept\\\"}')\""
            tester = "python3 -c \"pass\""
            engine = LoopEngine(
                repo, planner, developer, reviewer, tester, max_iterations=1, max_runtime_seconds=30,
                goal="make a harmless improvement", event_callback=events.append,
            )
            state = engine.run()
            self.assertEqual(state.status, "accepted")
            self.assertTrue(events)
            self.assertEqual(events[-1]["status"], "accepted")

    def test_reviewer_verdict_approved_is_accepted(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            planner = "python3 -c \"print('{\\\"title\\\":\\\"task\\\"}')\""
            developer = "python3 -c \"pass\""
            reviewer = "python3 -c \"print('{\\\"verdict\\\":\\\"approved\\\",\\\"summary\\\":\\\"good\\\"}')\""
            tester = "python3 -c \"pass\""
            state = LoopEngine(repo, planner, developer, reviewer, tester, max_iterations=1, max_runtime_seconds=30).run()
            self.assertEqual(state.status, "accepted")
            self.assertIsInstance(state.terminal_reason, str)

    def test_one_goal_can_complete_multiple_tasks_with_one_final_review(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            (repo / "developer.py").write_text(
                """import sys
from pathlib import Path
prompt = sys.stdin.read()
if '"task_index": 0' in prompt:
    Path('first.txt').write_text('done')
elif '"task_index": 1' in prompt:
    Path('second.txt').write_text('done')
else:
    raise SystemExit('unexpected task')
""",
                encoding="utf-8",
            )
            planner = "python3 -c \"print('{\\\"tasks\\\":[{\\\"title\\\":\\\"first\\\",\\\"description\\\":\\\"first task\\\"},{\\\"title\\\":\\\"second\\\",\\\"description\\\":\\\"second task\\\"}]}')\""
            developer = "python3 developer.py"
            reviewer = "python3 -c \"print('{\\\"decision\\\":\\\"accept\\\",\\\"findings\\\":\\\"complete\\\"}')\""
            tester = "python3 -c \"pass\""
            engine = LoopEngine(repo, planner, developer, reviewer, tester, max_iterations=2, max_runtime_seconds=30, goal="complete both")
            state = engine.run()
            self.assertEqual(state.status, "accepted")
            self.assertEqual(len(state.tasks), 2)
            self.assertEqual(state.iteration, 2)
            self.assertTrue((repo / "first.txt").exists())
            self.assertTrue((repo / "second.txt").exists())
            self.assertEqual(sum(event["phase"] == "reviewing" and event["status"] == "started" for event in state.events), 1)


if __name__ == "__main__":
    unittest.main()
