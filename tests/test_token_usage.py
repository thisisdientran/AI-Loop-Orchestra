import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from loop_engine.engine import LoopEngine
from loop_engine.runner import CommandRunner
from loop_engine.token_usage import parse_reported_usage, quality_benchmark, route_for


class TokenUsageTests(unittest.TestCase):
    def test_parses_reported_json_and_text_usage(self):
        self.assertEqual(parse_reported_usage('{"usage":{"input_tokens":10,"output_tokens":4}}')["total_tokens"], 14)
        self.assertEqual(parse_reported_usage("tokens used: 123")["total_tokens"], 123)

    def test_routes_specialists_by_quality_need(self):
        self.assertEqual(route_for("tester")["tier"], "local")
        self.assertEqual(route_for("reviewer")["tier"], "quality")
        self.assertEqual(route_for("developer")["tier"], "economy")

    def test_engine_persists_usage_guidance_and_quality_report(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            planner = "python3 -c \"print('{\\\"title\\\":\\\"task\\\"}')\""
            developer = "python3 -c \"pass\""
            reviewer = "python3 -c \"print('{\\\"decision\\\":\\\"accept\\\",\\\"findings\\\":\\\"ok\\\"}')\""
            tester = "python3 -c \"pass\""
            engine = LoopEngine(repo, planner, developer, reviewer, tester, max_iterations=1, max_runtime_seconds=30)
            state = engine.run()

            self.assertEqual(state.status, "accepted")
            self.assertGreaterEqual(len(state.token_usage), 4)
            self.assertIn("actual_tokens", state.quality_benchmark)
            self.assertIn("next_action", state.stop_guidance)
            report = json.loads((engine.run_dir / "report.json").read_text())
            self.assertEqual(len(report["token_usage"]), len(state.token_usage))
            self.assertIn("Token usage", (engine.run_dir / "report.md").read_text())

    def test_quality_benchmark_prefers_successful_work(self):
        result = quality_benchmark(
            [{"total_tokens": 100, "input_tokens": 80, "output_tokens": 20, "reused_context_tokens": 25}],
            accepted=True, tests_passed=1, review_passed=True,
        )
        self.assertEqual(result["quality_score"], 1.0)
        self.assertGreater(result["estimated_tokens_saved"], 0)

    def test_runner_does_not_feed_successful_stderr_logs_into_role_output(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            runner = CommandRunner(repo, __import__("time").monotonic() + 10)
            ok, output, _ = runner.run(
                "planner",
                "python3 -c \"import sys; print('json answer'); print('MCP warning', file=sys.stderr)\"",
                "prompt",
            )
            self.assertTrue(ok)
            self.assertEqual(output, "json answer")

    def test_runner_enforces_per_agent_timeout(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            runner = CommandRunner(repo, __import__("time").monotonic() + 10, call_timeout_seconds=1)
            ok, output, duration = runner.run("planner", "python3 -c \"import time; time.sleep(3)\"")
            self.assertFalse(ok)
            self.assertEqual(runner.last_error_kind, "timeout")
            self.assertIn("timed out", output)
            self.assertLess(duration, 2.5)


if __name__ == "__main__":
    unittest.main()
