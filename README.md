# AI-Loop-Orchestra

Loop is a small Tauri + React desktop interface for the Python self-development
engine. The app lets you select a repository, describe a goal, watch the loop, and
open the resulting pull request.

## Desktop app development

Prerequisites: Node.js and npm, the Rust toolchain required by Tauri, Python 3.11+,
and the Codex CLI. Before starting the Loop desktop app, install the Codex CLI,
make sure it is available on `PATH`, and authenticate it with your Codex account.
The desktop bridge invokes Codex to perform the loop's planning, development, and
review steps, so the app requires authenticated Codex access for its default role
commands.

```sh
cd app
npm install
npm run tauri dev
```

The Tauri shell starts `loop_engine.bridge` with the selected repository as its
working directory. The bridge emits JSON-lines progress events while retaining the
engine's existing `.loop/runs/` state and reports. A packaged app will require the
Rust toolchain and a bundled Python runtime/sidecar.

Minimal V0 self-development loop: Planner → Developer → Tester → Reviewer.

## Using the desktop app

1. Select the repository you want Loop to work in.
2. Enter a clear goal describing the change you want made.
3. Configure the iteration and runtime limits to bound the loop's work.
4. Choose whether to create a pull request when the work is accepted, then start
   the loop and follow its progress in the app.

Pull-request delivery is optional. When enabled, Loop can commit the accepted
changes, push the current non-default branch, and open a pull request for human
review. The app stops after creating the pull request; it does not merge or deploy
changes.

To enable **Create a pull request when accepted**, make sure:

- the GitHub CLI (`gh`) is installed and authenticated;
- the repository has an `origin` remote; and
- the current branch is different from the pull request's base branch.

Disable **Create a pull request when accepted** to run the loop locally without
committing, pushing, or opening a pull request for delivery.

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
