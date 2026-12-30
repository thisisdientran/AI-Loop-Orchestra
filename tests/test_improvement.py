import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from loop_engine.improvement import (
    ContinuousImprovementCoordinator,
    ExplicitProductSignalsProvider,
    PriorLoopOutcomesProvider,
    ProductSignalService,
    RepositoryStateProvider,
    TestHealthProvider as HealthProvider,
    V3MissionExecutor,
)


class StaticProvider:
    def __init__(self, provider_id, items, kind="supplied", label="Static signals"):
        self.id = provider_id
        self.kind = kind
        self.label = label
        self.items = items

    def collect(self, repo):
        return self.items


class FailingProvider:
    id = "failing"
    kind = "external"
    label = "Failing source"

    def collect(self, repo):
        raise RuntimeError("source is offline")


class SequenceProvider:
    id = "sequence"
    kind = "supplied"
    label = "Changing signals"

    def __init__(self, batches):
        self.batches = list(batches)
        self.calls = 0

    def collect(self, repo):
        batch = self.batches[min(self.calls, len(self.batches) - 1)]
        self.calls += 1
        return batch


def actionable(summary, fingerprint, priority=10, **extra):
    return {
        "kind": "product_signal",
        "summary": summary,
        "fingerprint": fingerprint,
        "actionable": True,
        "priority": priority,
        "confidence": 0.7,
        "acceptance_evidence": [f"Verify {summary.lower()} is addressed."],
        "evidence": {"detail": summary},
        **extra,
    }


class ProductSignalServiceTests(unittest.TestCase):
    def test_normalizes_ranks_and_deduplicates_supported_evidence(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            providers = [
                StaticProvider("one", [
                    actionable("Lower priority issue", "lower", priority=20),
                    actionable("Important issue", "important", priority=90, assigned_specialist="backend"),
                ]),
                StaticProvider("two", [
                    actionable("Independent confirmation", "important", priority=60),
                ]),
            ]

            cycle = ProductSignalService(repo, providers=providers).run_cycle()

            self.assertEqual(len(cycle.sources), 2)
            self.assertEqual(len(cycle.observations), 3)
            self.assertEqual([item["fingerprint"] for item in cycle.opportunities], ["important", "lower"])
            selected = cycle.opportunities[0]
            self.assertEqual(len(selected["source_observation_ids"]), 2)
            self.assertAlmostEqual(selected["confidence"], 0.8)
            self.assertEqual(cycle.decision["action"], "improve")
            self.assertEqual(cycle.decision["opportunity_id"], selected["id"])
            self.assertEqual(cycle.decision["goal"]["assigned_specialist"], "backend")
            self.assertEqual(
                cycle.decision["goal"]["acceptance_criteria"],
                ["Verify important issue is addressed."],
            )
            self.assertEqual(cycle.decision["rationale"]["factors"]["candidate_count"], 2)

    def test_selected_and_resolved_opportunities_are_suppressed_but_new_evidence_remains(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            provider = StaticProvider("changing", [actionable("Old issue", "old", priority=90)])
            service = ProductSignalService(repo, providers=[provider])

            first = service.run_cycle()
            self.assertEqual(first.decision["goal"]["title"], "Old issue")

            provider.items = [
                actionable("Old issue", "old", priority=90),
                actionable("New issue", "new", priority=50),
            ]
            second = service.run_cycle()
            self.assertEqual([item["fingerprint"] for item in second.opportunities], ["new"])
            self.assertEqual(second.decision["goal"]["title"], "New issue")

            provider.items = [{
                "kind": "product_signal", "summary": "Resolved third issue",
                "fingerprint": "resolved", "resolved": True,
            }]
            resolved_cycle = service.run_cycle()
            self.assertEqual(resolved_cycle.opportunities[0]["status"], "resolved")
            self.assertEqual(resolved_cycle.decision["reason_code"], "insufficient_evidence")

            provider.items = [actionable("Resolved third issue", "resolved", priority=100)]
            suppressed_cycle = service.run_cycle()
            self.assertEqual(suppressed_cycle.opportunities, [])
            self.assertEqual(suppressed_cycle.decision["action"], "no_action")

    def test_unavailable_and_malformed_sources_are_diagnostic_not_fatal(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            malformed = StaticProvider("malformed", [{"evidence": {}}])

            cycle = ProductSignalService(
                repo, providers=[FailingProvider(), malformed, object()],
            ).run_cycle()

            self.assertEqual(cycle.decision["reason_code"], "insufficient_evidence")
            self.assertEqual(len(cycle.sources), 3)
            self.assertTrue(all(not source["available"] for source in cycle.sources))
            self.assertIn("RuntimeError: source is offline", cycle.sources[0]["diagnostic"])
            self.assertIn("requires a non-empty summary", cycle.sources[1]["diagnostic"])
            self.assertEqual(cycle.sources[2]["id"], "provider-3")
            self.assertIn("AttributeError", cycle.sources[2]["diagnostic"])

    def test_no_signal_cycle_is_persisted_with_stable_no_action_reason(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)

            cycle = ProductSignalService(
                repo, providers=[StaticProvider("empty", [])],
            ).run_cycle()

            self.assertEqual(cycle.observations, [])
            self.assertEqual(cycle.opportunities, [])
            self.assertEqual(cycle.decision["action"], "no_action")
            self.assertEqual(cycle.decision["reason_code"], "insufficient_evidence")
            persisted_path = repo / ".loop" / "improvement-cycles" / f"{cycle.cycle_id}.json"
            persisted = json.loads(persisted_path.read_text(encoding="utf-8"))
            self.assertEqual(persisted, cycle.to_dict())
            self.assertTrue(persisted["sources"][0]["observed_at"])
            self.assertTrue(persisted["decision"]["decided_at"])
            self.assertIn("confidence", persisted["decision"]["rationale"])

    def test_invalid_selector_output_is_an_auditable_no_action_decision(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            service = ProductSignalService(
                repo,
                providers=[StaticProvider("signals", [actionable("Issue", "issue")])],
                selector=lambda opportunities: {"opportunity_id": "not-eligible"},
            )

            cycle = service.run_cycle()

            self.assertEqual(cycle.decision["action"], "no_action")
            self.assertEqual(cycle.decision["reason_code"], "invalid_selector_output")
            self.assertIn("not eligible", cycle.decision["rationale"]["summary"])
            self.assertEqual(cycle.decision["rationale"]["confidence"], 0.0)

    def test_local_providers_report_only_observed_repository_test_and_prior_run_evidence(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            import subprocess
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            (repo / "changed.txt").write_text("local", encoding="utf-8")
            report_dir = repo / ".loop" / "runs" / "run-1"
            report_dir.mkdir(parents=True)
            report_dir.joinpath("report.json").write_text(json.dumps({
                "run_id": "run-1",
                "status": "blocked",
                "blockers": [{"message": "A real blocker", "task_id": "TASK-1"}],
                "discoveries": ["A real discovery"],
                "final_outcome": {"status": "blocked", "summary": "Stopped"},
            }), encoding="utf-8")
            explicit = ExplicitProductSignalsProvider([
                actionable("User supplied issue", "supplied"),
            ])

            cycle = ProductSignalService(repo, providers=[
                RepositoryStateProvider(),
                HealthProvider([sys.executable, "-c", "raise SystemExit(0)"]),
                PriorLoopOutcomesProvider(),
                explicit,
            ]).run_cycle()

            summaries = [item["summary"] for item in cycle.observations]
            self.assertIn("Repository has local changes", summaries)
            self.assertIn("Test suite passes", summaries)
            self.assertIn("A real blocker", summaries)
            self.assertIn("A real discovery", summaries)
            self.assertIn("User supplied issue", summaries)
            self.assertTrue(all(source["available"] for source in cycle.sources))


def mission(status="accepted", review="accepted", test_passed=True):
    return {
        "run_id": f"mission-{status}",
        "status": status,
        "tasks": [{"status": "completed" if status == "accepted" else "pending"}],
        "events": [{"phase": "testing", "test_result": {"passed": test_passed, "summary": "check"}}],
        "review_results": [{"decision": review, "findings": "reviewed"}],
    }


class ContinuousImprovementCoordinatorTests(unittest.TestCase):
    def test_v3_executor_forwards_explicit_pr_preparation_opt_in(self):
        with tempfile.TemporaryDirectory() as directory, patch("loop_engine.engine.LoopEngine") as engine:
            engine.return_value.run.return_value = mission("awaiting_approval")
            executor = V3MissionExecutor(
                Path(directory), "planner", "developer", "reviewer", "tester",
                prepare_pull_request=True,
            )
            executor({"title": "Prepare reviewed work"}, 2, 30)
            self.assertTrue(engine.call_args.kwargs["deliver_changes"])

    def test_successful_multi_cycle_run_persists_complete_phase_records(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            provider = SequenceProvider([
                [actionable("First", "first")], [actionable("Second", "second")],
            ])
            service = ProductSignalService(repo, providers=[provider])
            calls = []

            def execute(goal, attempts, runtime):
                calls.append((goal["title"], attempts, runtime))
                return mission()

            state = ContinuousImprovementCoordinator(
                repo, service, execute, max_cycles=2, max_runtime_seconds=60,
                per_mission_attempts=4,
            ).run()

            self.assertEqual(state.status, "cycle_limit")
            self.assertEqual(state.completed_cycles, 2)
            self.assertEqual([item[0] for item in calls], ["First", "Second"])
            self.assertTrue(all(item[1] == 4 for item in calls))
            for cycle_id in state.cycle_ids:
                cycle = service.store.load(cycle_id)
                self.assertEqual(cycle.status, "completed")
                self.assertEqual(cycle.execution["workflow"], "v3_planner_specialist_tester_ux_reviewer")
                self.assertEqual(cycle.evaluation["classification"], "improved")
                self.assertTrue(cycle.evaluation["acceptance_evidence"][0]["supported"])
                self.assertIsNotNone(cycle.next_step)

    def test_inconclusive_work_refreshes_signals_then_stops_without_action(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            provider = SequenceProvider([[actionable("Rejected", "rejected")], []])
            service = ProductSignalService(repo, providers=[provider])
            coordinator = ContinuousImprovementCoordinator(
                repo, service, lambda goal, attempts, runtime: mission("max_iterations", "rejected", False),
                max_cycles=3, max_runtime_seconds=60,
            )

            state = coordinator.run()

            self.assertEqual(state.status, "no_action")
            self.assertEqual(state.completed_cycles, 1)
            self.assertEqual(provider.calls, 2)
            first = service.store.load(state.cycle_ids[0])
            self.assertEqual(first.evaluation["classification"], "inconclusive")
            self.assertEqual(first.next_step["action"], "refresh_signals")
            no_action = service.store.load(state.cycle_ids[1])
            self.assertEqual(no_action.execution["status"], "skipped")
            self.assertEqual(no_action.evaluation["classification"], "inconclusive")
            self.assertEqual(no_action.next_step["reason"], "no_supported_opportunity")

    def test_regression_and_blocking_failure_stop_deterministically(self):
        for expected, result, evaluator in (
            ("regressed", mission(), lambda goal, run: "regressed"),
            ("blocking_failure", mission("blocked", "rejected", False), None),
        ):
            with self.subTest(expected=expected), tempfile.TemporaryDirectory() as directory:
                repo = Path(directory)
                service = ProductSignalService(
                    repo, providers=[StaticProvider("one", [actionable("Issue", "issue")])],
                )
                state = ContinuousImprovementCoordinator(
                    repo, service, lambda goal, attempts, runtime, value=result: value,
                    max_cycles=3, max_runtime_seconds=60, evaluator=evaluator,
                ).run()
                self.assertEqual(state.status, expected)
                self.assertEqual(state.completed_cycles, 1)

    def test_cycle_runtime_and_control_limits_are_distinct_and_safe(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            service = ProductSignalService(
                repo, providers=[StaticProvider("one", [actionable("Issue", "issue")])],
            )
            ticks = iter([0.0, 2.0])
            state = ContinuousImprovementCoordinator(
                repo, service, lambda goal, attempts, runtime: mission(),
                max_cycles=2, max_runtime_seconds=1, clock=lambda: next(ticks),
            ).run()
            self.assertEqual(state.status, "runtime_limit")
            self.assertEqual(state.completed_cycles, 0)

        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            service = ProductSignalService(repo, providers=[])
            coordinator = ContinuousImprovementCoordinator(repo, service, lambda *args: mission())
            coordinator.request_pause()
            state = coordinator.run()
            self.assertEqual(state.status, "paused")
            self.assertEqual(state.control_events[-1]["action"], "pause_requested")

        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            coordinator = ContinuousImprovementCoordinator(
                repo, ProductSignalService(repo, providers=[]), lambda *args: mission(),
            )
            coordinator.request_cancel()
            self.assertEqual(coordinator.run().status, "cancelled")

    def test_approval_boundary_and_evaluation_failure_are_safe_stops(self):
        cases = (
            (mission("awaiting_approval", "rejected", False), None, "awaiting_approval"),
            (mission(), lambda goal, run: "unsupported", "blocking_failure"),
        )
        for result, evaluator, expected in cases:
            with self.subTest(expected=expected), tempfile.TemporaryDirectory() as directory:
                repo = Path(directory)
                service = ProductSignalService(
                    repo, providers=[StaticProvider("one", [actionable("Issue", "issue")])],
                )
                state = ContinuousImprovementCoordinator(
                    repo, service, lambda *args, value=result: value,
                    evaluator=evaluator, max_runtime_seconds=60,
                ).run()
                self.assertEqual(state.status, expected)
                self.assertEqual(state.completed_cycles, 1)

    def test_recovery_resumes_a_persisted_decision_without_reobserving(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            provider = SequenceProvider([[actionable("Recover", "recover")], []])
            service = ProductSignalService(repo, providers=[provider])
            first = ContinuousImprovementCoordinator(
                repo, service, lambda *args: mission(), max_cycles=2, max_runtime_seconds=60,
            )
            cycle = service.run_cycle()
            first.state.cycle_ids.append(cycle.cycle_id)
            first.state.active_cycle_id = cycle.cycle_id
            first._save()

            recovered = ContinuousImprovementCoordinator(
                repo, service, lambda *args: mission(), max_cycles=99,
                max_runtime_seconds=99, run_id=first.state.run_id,
            ).run()

            self.assertEqual(recovered.status, "no_action")
            self.assertEqual(recovered.completed_cycles, 1)
            self.assertEqual(provider.calls, 2)
            self.assertEqual(recovered.cycle_ids[0], cycle.cycle_id)


if __name__ == "__main__":
    unittest.main()
