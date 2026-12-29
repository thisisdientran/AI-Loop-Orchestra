import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from loop_engine.delivery import DeliveryError, deliver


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


if __name__ == "__main__":
    unittest.main()
