import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import loop_engine.delivery as delivery_module
from loop_engine.delivery import DeliveryError, build_pr_body, deliver
from loop_engine.safety import SafetyError


def init_repo(repo: Path) -> None:
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    (repo / "README.md").write_text("before\n", encoding="utf-8")
    subprocess.run(["git", "add", "README.md"], cwd=repo, check=True)
    subprocess.run(
        ["git", "-c", "user.name=Test User", "-c", "user.email=test@example.com", "commit", "-qm", "initial"],
        cwd=repo,
        check=True,
    )
    subprocess.run(["git", "switch", "-c", "feature/test-delivery", "-q"], cwd=repo, check=True)


class DeliveryTests(unittest.TestCase):
    def test_pr_body_contains_complete_reviewed_handoff(self):
        body = build_pr_body(
            run_id="run-1",
            original_request="Make delivery safe",
            mission_summary="Prepare a reviewed pull request",
            tasks=[{
                "id": "DELIVERY-1", "title": "Add gates", "status": "completed",
                "changed_files": ["loop_engine/delivery.py"],
            }],
            validations=["DELIVERY-1: passed — 4 tests"],
            review={"decision": "accepted", "findings": "No blocking findings."},
            discoveries=[{"message": "Authentication must precede staging."}],
            blockers=[{"message": "A prior test failed and was resolved."}],
            changed_files=["loop_engine/delivery.py", "tests/test_delivery.py"],
        )

        for heading in (
            "## Mission", "### Original request", "## Completed plan", "## Validation",
            "## Independent review", "## Discoveries", "## Blockers encountered",
            "## Changes relative to the original request", "### Changed files",
            "## Human approval gate",
        ):
            self.assertIn(heading, body)
        self.assertIn("Make delivery safe", body)
        self.assertIn("Outcome: accepted", body)
        self.assertIn("awaiting human approval", body)

    def test_dry_run_builds_safe_delivery_plan_without_mutation(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            init_repo(repo)
            (repo / "README.md").write_text("after\n", encoding="utf-8")

            result = deliver(repo, "run-1", "Small improvement", "review accepted", time.monotonic() + 30, dry_run=True)

            self.assertEqual(result["status"], "dry_run")
            self.assertEqual(result["branch"], "feature/test-delivery")
            self.assertTrue(any(command[:2] == ["git", "push"] for command in result["commands"]))
            self.assertTrue(any(command[:3] == ["gh", "pr", "create"] for command in result["commands"]))
            self.assertIn(" M README.md", subprocess.run(
                ["git", "status", "--porcelain"], cwd=repo, text=True, capture_output=True, check=True
            ).stdout)

    def test_delivery_refuses_default_branch(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            init_repo(repo)
            subprocess.run(["git", "switch", "-C", "main", "-q"], cwd=repo, check=True)
            (repo / "README.md").write_text("after\n", encoding="utf-8")

            with self.assertRaises(DeliveryError):
                deliver(repo, "run-1", "Small improvement", "review accepted", time.monotonic() + 30, dry_run=True)

    def test_delivery_refuses_explicit_base_matching_current_nonstandard_branch(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            init_repo(repo)
            subprocess.run(["git", "switch", "-C", "develop", "-q"], cwd=repo, check=True)
            (repo / "README.md").write_text("after\n", encoding="utf-8")

            with self.assertRaises(DeliveryError):
                deliver(
                    repo,
                    "run-1",
                    "Small improvement",
                    "review accepted",
                    time.monotonic() + 30,
                    base_branch="develop",
                    dry_run=True,
                )

    def test_delivery_refuses_missing_changes_without_mutation(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            init_repo(repo)
            before = subprocess.run(
                ["git", "status", "--porcelain=v1"], cwd=repo, text=True, capture_output=True, check=True
            ).stdout

            with self.assertRaisesRegex(DeliveryError, "no changes"):
                deliver(repo, "run-1", "No changes", "body", time.monotonic() + 30, dry_run=True)

            after = subprocess.run(
                ["git", "status", "--porcelain=v1"], cwd=repo, text=True, capture_output=True, check=True
            ).stdout
            self.assertEqual(after, before)

    def test_delivery_refuses_protected_path_without_mutation(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            init_repo(repo)
            (repo / ".env.local").write_text("not-a-real-secret\n", encoding="utf-8")

            with self.assertRaisesRegex(SafetyError, "protected secret path"):
                deliver(repo, "run-1", "Unsafe", "body", time.monotonic() + 30, dry_run=True)

            status = subprocess.run(
                ["git", "status", "--porcelain=v1"], cwd=repo, text=True, capture_output=True, check=True
            ).stdout
            self.assertIn("?? .env.local", status)
            self.assertNotIn("A  .env.local", status)

    def test_authentication_failure_occurs_before_mutating_commands(self):
        calls = []

        def fake_run(repo, args, deadline):
            calls.append(args)
            responses = {
                ("git", "branch", "--show-current"): "feature/safe",
                ("git", "symbolic-ref", "--short", "refs/remotes/origin/HEAD"): "origin/main",
                ("git", "check-ref-format", "refs/heads/feature/safe"): "",
                ("git", "check-ref-format", "refs/heads/main"): "",
                ("git", "status", "--porcelain=v1", "-z", "--untracked-files=all"): " M README.md\0",
                ("git", "diff", "--check"): "",
                ("git", "diff", "--cached", "--check"): "",
            }
            if args == ["gh", "auth", "status"]:
                raise DeliveryError("authentication failed")
            return responses[tuple(args)]

        with patch("loop_engine.delivery._run", side_effect=fake_run):
            with self.assertRaisesRegex(DeliveryError, "authentication failed"):
                deliver(Path("."), "run-1", "Safe", "body", time.monotonic() + 30)

        self.assertNotIn(["git", "add", "--all"], calls)
        self.assertFalse(any(call[:2] == ["git", "push"] for call in calls))
        self.assertFalse(any(call[:3] == ["gh", "pr", "create"] for call in calls))

    def test_preflight_failure_does_not_stage_or_contact_github(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            init_repo(repo)
            (repo / "README.md").write_text("trailing whitespace   \n", encoding="utf-8")

            with patch("loop_engine.delivery._run", wraps=delivery_module._run) as run:
                with self.assertRaisesRegex(DeliveryError, "git diff --check"):
                    deliver(repo, "run-1", "Bad diff", "body", time.monotonic() + 30)

            calls = [call.args[1] for call in run.call_args_list]
            self.assertNotIn(["git", "add", "--all"], calls)
            self.assertNotIn(["gh", "auth", "status"], calls)
            cached = subprocess.run(
                ["git", "diff", "--cached", "--name-only"], cwd=repo, text=True, capture_output=True, check=True
            ).stdout
            self.assertEqual(cached, "")


if __name__ == "__main__":
    unittest.main()
