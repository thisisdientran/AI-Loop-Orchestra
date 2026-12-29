from __future__ import annotations

import argparse
import os
from pathlib import Path

from .engine import LoopEngine


DEFAULT_CODEX = "codex exec --ephemeral --sandbox workspace-write -"


def positive_int(value: str) -> int:
    parsed = int(value)
    if parsed <= 0:
        raise argparse.ArgumentTypeError("must be greater than zero")
    return parsed


def main() -> int:
    parser = argparse.ArgumentParser(description="Run a safe Planner -> Developer -> Tester -> Reviewer loop.")
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument("--planner-cmd", default=os.getenv("LOOP_PLANNER_CMD", DEFAULT_CODEX))
    parser.add_argument("--developer-cmd", default=os.getenv("LOOP_DEVELOPER_CMD", DEFAULT_CODEX))
    parser.add_argument("--reviewer-cmd", default=os.getenv("LOOP_REVIEWER_CMD", DEFAULT_CODEX))
    parser.add_argument("--test-cmd", default=os.getenv("LOOP_TEST_CMD", "python3 -m unittest discover -s tests"))
    parser.add_argument("--max-iterations", type=positive_int, default=3)
    parser.add_argument("--max-runtime", type=positive_int, default=1800, help="maximum runtime in seconds")
    parser.add_argument("--deliver", action="store_true", help="commit, push, and create a PR after acceptance")
    parser.add_argument("--delivery-dry-run", action="store_true", help="show delivery commands without changing GitHub or Git state")
    parser.add_argument("--base-branch", help="PR base branch; defaults to origin's default branch or main")
    parser.add_argument("--goal", default="", help="goal passed to the Planner")
    args = parser.parse_args()
    state = LoopEngine(
        args.repo, args.planner_cmd, args.developer_cmd, args.reviewer_cmd, args.test_cmd,
        args.max_iterations, args.max_runtime, deliver_changes=args.deliver,
        delivery_dry_run=args.delivery_dry_run, base_branch=args.base_branch, goal=args.goal,
    ).run()
    print(f"{state.status}: {state.terminal_reason}")
    print(f"report: {args.repo.resolve() / '.loop' / 'runs' / state.run_id / 'report.md'}")
    return 0 if state.status in {"accepted", "awaiting_approval", "dry_run"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
