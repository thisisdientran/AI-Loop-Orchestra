# AI-Loop-Orchestra

Loop is a small Tauri + React desktop interface for the Python self-development
engine. The app lets you select a repository, describe a goal, watch the loop, and
optionally open the accepted changes as a pull request.

## Desktop app development

1. Install the required tools:
   - Node.js and npm;
   - the Rust toolchain and other [Tauri prerequisites](https://v2.tauri.app/start/prerequisites/);
   - Python 3.11 or newer; and
   - the Codex CLI, available on `PATH`.
2. Authenticate the Codex CLI and verify the login:

   ```sh
   codex login
   codex login status
   ```

3. From the repository root, enter the desktop app directory and install its
   dependencies:

   ```sh
   cd app
   npm install
   ```

4. Still in the `app` directory, start the Tauri desktop app:

   ```sh
   npm run tauri dev
   ```

The desktop bridge invokes the authenticated Codex CLI for the loop's planning,
development, and review steps, so authenticated Codex access is required for the
default role commands.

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

Normal runs stay local: Loop edits only the selected repository and does not commit,
push, or open a pull request. Pull-request delivery is a separate, explicit opt-in.
When enabled, Loop can commit accepted changes, push the current non-default branch,
and open a pull request for human review. It then stops in `awaiting_approval`; Loop
does not merge or deploy changes.

To enable **Create a pull request when accepted**, make sure:

- the GitHub CLI (`gh`) is installed and authenticated;
- the repository has an `origin` remote; and
- the current branch is different from the pull request's base branch.

Leave **Create a pull request when accepted** disabled to keep the run local.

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
after the PR is created. Use `--delivery-dry-run` with `--deliver` to inspect the
planned delivery commands without changing Git or GitHub.

## Safety boundaries

- Planner, Developer, Tester, and Reviewer commands run from the selected repository.
  Changed paths must be repository-relative: absolute paths and paths containing
  `..` are blocked.
- Changes to protected secret paths are blocked, including `.env` files, `.aws/`,
  and paths whose names contain `secret`, `credential`, `token`, or `private.key`.
- Role commands may not push, merge, reset, clean, rebase, check out branches,
  deploy, release, or run supported infrastructure apply/delete operations. The only
  push is the explicit delivery step described above. Loop never merges, deploys,
  resets, cleans, or modifies protected secret paths.
- `--max-iterations` bounds development attempts and `--max-runtime` bounds the
  whole run, including delivery. Pull requests are left for human review, and
  `--delivery-dry-run` previews opt-in delivery without committing, pushing, or
  creating a pull request.

Role commands can be replaced with environment variables or CLI options:

```sh
LOOP_PLANNER_CMD='codex exec --ephemeral --sandbox workspace-write -' \
LOOP_DEVELOPER_CMD='codex exec --ephemeral --sandbox workspace-write -' \
LOOP_REVIEWER_CMD='codex exec --ephemeral --sandbox read-only -' \
LOOP_TEST_CMD='python3 -m unittest discover -s tests' \
python3 -m loop_engine
```

Each run persists state and a final report under `.loop/runs/<run-id>/`. These files
are ignored by Git.

Run the built-in checks with:

```sh
python3 -m unittest discover -s tests -v
```
