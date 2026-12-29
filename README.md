# AI-Loop-Orchestra

Minimal V0 self-development loop: Planner → Developer → Tester → Reviewer.

## Run

Python 3.11+ is required. The default Planner, Developer, and Reviewer commands use
the installed Codex CLI. They receive a JSON-oriented prompt on stdin and may edit
only this repository's working tree. The Tester runs the project's unittest checks.

```sh
python3 -m loop_engine --max-iterations 3 --max-runtime 1800
```

After a reviewer accepts, delivery is opt-in:

```sh
python3 -m loop_engine --deliver --max-iterations 3 --max-runtime 1800
```

Delivery checks the branch and GitHub authentication, commits the changes, pushes
the current non-default branch, and creates a PR. It stops with `awaiting_approval`
after the PR is created. It never merges or deploys. Use `--delivery-dry-run` to
inspect the delivery commands without changing Git or GitHub.

Role commands can be replaced with environment variables or CLI options:

```sh
LOOP_PLANNER_CMD='codex exec --ephemeral --sandbox workspace-write -' \
LOOP_DEVELOPER_CMD='codex exec --ephemeral --sandbox workspace-write -' \
LOOP_REVIEWER_CMD='codex exec --ephemeral --sandbox read-only -' \
LOOP_TEST_CMD='python3 -m unittest discover -s tests' \
python3 -m loop_engine
```

Each run persists state and a final report under `.loop/runs/<run-id>/`. These files
are ignored by Git. The engine never merges, pushes, deploys, resets, cleans, or
modifies protected secret paths. Human approval remains required for any external
or irreversible action.

Run the built-in checks with:

```sh
python3 -m unittest discover -s tests -v
```
