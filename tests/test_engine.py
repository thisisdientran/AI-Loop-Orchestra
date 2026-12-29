import json
import argparse
import subprocess
import tempfile
import unittest
from pathlib import Path

from loop_engine.engine import LoopEngine
from loop_engine.cli import positive_int


class LoopEngineTests(unittest.TestCase):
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
            self.assertEqual(state.status, "accepted")
            self.assertEqual(state.iteration, 2)
            self.assertTrue((engine.run_dir / "report.md").exists())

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
