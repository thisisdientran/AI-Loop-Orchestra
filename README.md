# AI-Loop-Orchestra

Loop is a small Tauri + React desktop interface for the Python self-development
engine. The current **2.0 release** starts with a focused Home experience: select a
repository, talk with a read-only Planner through the official Codex CLI, and keep
the conversation available between launches.

## Loop 2.0

Stage 2.0 is intentionally a conversation-first foundation. It includes:

- a clean Home screen and first-launch welcome;
- persistent Planner conversations and workspace selection;
- compact conversation context and basic per-response token tracking;
- real Codex login/status handling, cancellation, and friendly provider errors; and
- a strict read-only Planner boundary.

Workflows, worker agents, execution, pull-request delivery, merge, deployment, and
secret management are not part of 2.0 yet. Those sections remain disabled in the
desktop UI until a later approved stage.

The 2.0 desktop flow is:

1. Open Loop and complete the welcome screen.
2. Choose an optional repository workspace.
3. Enter a question or goal for Planner.
4. Continue the conversation; responses and basic token usage are saved locally.

Planner can clarify goals, scope, risks, alternatives, and success criteria. It
does not edit files, run commands, dispatch agents, or claim that work was done.

## Continuous improvement (V4)

Mission Control offers two explicit paths. **One-time mission** preserves the V3
flow described below. **Continuous improvement** runs a bounded cycle that
observes available product evidence, ranks supported opportunities, selects one
improvement with a recorded rationale, executes it through the existing V3 agent
team, evaluates the result, refreshes evidence, and repeats only when safe.

The desktop setup recommends three budgets so users do not need to guess:

- **Quick** — 2 cycles, 30 minutes total, and 2 implementation attempts per V3
  mission. It is a good first pass and produces the smallest review.
- **Balanced** — 5 cycles, 2 hours, and 3 attempts per mission. This is the
  default recommendation for most product work and a medium review.
- **Thorough** — 10 cycles, 6 hours, and 5 attempts per mission. Use it only with
  healthy validation and enough time to review a larger change set.
- **Custom** — 1–50 cycles, 10 minutes–24 hours, and 1–20 attempts per mission.
  The UI restates the stop rule in plain language before starting.

These are maximums, not a promise that Loop will use the whole budget. It stops
earlier when no credible supported improvement remains, a regression or blocker
needs a person, a human approval boundary is reached, or the user pauses, requests
stop after the current cycle, or ends the run. Global cycle/time budgets remain
separate from the per-mission V3 attempt limit.

### Signals, decisions, and recovery

Every continuous cycle checks three local sources: repository state, the configured
test suite, and prior `.loop` reports (including outcomes, discoveries, and
blockers). Optional product direction is sent as an explicit supplied signal with
its provenance. Source availability, freshness, and diagnostics appear after
observation. Prior-run evidence may be unavailable in a new repository without
blocking other sources.

The current desktop contract has no preflight source-discovery or source-ID
selection request. The three engine-managed local sources are therefore visibly
included and fixed in setup. External analytics are shown as unavailable and are
never enabled or implied active. Adding an external connector requires a separate,
explicit contract change.

Opportunity selection stores supporting observation IDs, confidence, acceptance
evidence, and rationale. Work still uses the V3 planner, assigned specialist,
deterministic tester, UX review when required, and independent reviewer.
Evaluation reports **Improved**, **Inconclusive**, or **Regressed**. Loop does not
claim improvement before evaluation completes, and regression stops the run
instead of reverting work or continuing automatically.

Mission Control keeps the current outcome, reason, remaining budget, and next
action prominent. Raw observations, V3 tasks, tests, reviews, changed files, agent
activity, and diagnostics remain in labeled disclosures. Pause, resume,
stop-after-cycle, and end-now are persisted controls; ending explains that partial
local work is preserved.

## How V3 works

One broad product goal becomes a bounded, reviewable engineering mission:

1. **Inspect and plan.** The Planner inspects the selected repository and returns a
   prioritized backlog with stable task IDs, dependencies, acceptance criteria,
   and a specialist assignment for each task. The original request is retained
   unchanged for the final comparison.
2. **Coordinate and delegate.** The Coordinator selects the highest-priority task
   whose dependencies are complete and routes it to the specialist assigned by the
   Planner.
3. **Implement and test.** That specialist implements only the assigned task, then
   the separate Tester runs the configured test command. Mission Control streams
   structured plan, activity, agent, discovery, blocker, changed-file, test, and
   progress updates throughout.
4. **Adapt.** Developer or test failures reprioritize the affected task with the
   failure attached as context. A rejected final review creates a visible follow-up
   task while preserving completed work and review history. Runtime and iteration
   limits always remain in force.
5. **Review and hand off.** Once every task is implemented and passes testing, the
   independent Reviewer assesses the whole diff. Accepted local runs stop at
   `accepted`. If PR delivery was explicitly enabled, Loop creates the reviewed
   handoff and stops at `awaiting_approval`. A human must review and approve it;
   Loop never merges or deploys.

### Agent roles

- **Planner** — repository discovery, mission summary, prioritized dependency-aware
  backlog, acceptance criteria, and assignment of one specialist role per task.
- **Coordinator** — deterministic ready-task selection and routing to the assigned
  specialist, plus attempt accounting, reprioritization, follow-up creation, and
  enforcement of configured limits.
- **Specialists** — role-specific implementation agents such as `developer`,
  `backend`, or `ui-specialist`. Each changes only its assigned task; it does not
  take over the separate testing or independent review responsibilities. Its
  lifecycle and current task remain visible.
- **Tester** — runs the configured deterministic project check after every
  implementation attempt and records pass/fail evidence.
- **Reviewer** — read-only independent review of the complete change set after all
  planned tasks pass validation.

Mission Control is the shared view of that workflow. During a run it shows the
original mission, ordered backlog and dependencies, current work, agent status,
live activity, discoveries, blockers, changed files, tests, and review evidence.
At completion it compares the final result with the original request and clearly
separates accepted, partial/blocked, limit-exhausted, and awaiting-approval states.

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

3. From the repository root, install the local Python package so
   `loop_engine.bridge` remains importable when Loop runs from a selected
   repository:

   ```sh
   python3 -m pip install -e .
   ```

4. From the repository root, enter the desktop app directory and install its
   dependencies:

   ```sh
   cd app
   npm install
   ```

5. Still in the `app` directory, start the Tauri desktop app:

   ```sh
   npm run tauri dev
   ```

The 2.0 desktop bridge invokes the authenticated Codex CLI for the read-only
Planner conversation. Authenticated Codex access is required to receive Planner
responses.

The Tauri shell starts `loop_engine.bridge` with the selected repository as its
working directory. The bridge emits JSON-lines progress events while retaining the
engine's existing `.loop/runs/` state and reports. A packaged app will require the
Rust toolchain and a bundled Python runtime/sidecar.

## Using the desktop app

For the current 2.0 Home experience:

1. Choose an optional repository workspace.
2. Enter a question or goal for Planner.
3. Continue the conversation and use **Cancel** if a response needs to stop.

The older V3/V4/V5 execution and delivery flows remain documented below for
existing engine users, but are not exposed by the 2.0 Home UI.

Normal runs stay local: Loop does not commit, push, merge, deploy, reset, clean, or
open a pull request. Pull-request delivery is a separate, explicit opt-in. When
enabled, delivery may commit accepted changes, push only the current non-default
branch, and create a pull request. The pull request remains awaiting human review:
Loop stops in `awaiting_approval` and never merges or deploys it.

Continuous desktop runs are local-only. They never modify secrets, enable external
signals, expand beyond the selected repository, reset or clean partial work, or
implicitly opt into delivery. PR preparation remains explicit and stops at human
approval wherever a handoff is supported.

To enable **Create a pull request when accepted**, make sure:

- the GitHub CLI (`gh`) is installed and authenticated;
- the repository has an `origin` remote; and
- the current branch is different from the pull request's base branch.

Leave **Create a pull request when accepted** disabled to keep the run local.

## Persisted run artifacts

Every mission has a stable run directory at `.loop/runs/<run-id>/` in the selected
repository. It contains:

- `state.json` — the latest machine-readable mission state, including the original
  request, backlog, active work, specialists, events, discoveries, blockers,
  changes, reviews, delivery data, and final request comparison;
- `report.json` — the complete final structured record used for automation and
  auditing; and
- `report.md` — a concise human-readable mission, backlog, changed-path, and event
  summary.

Events are persisted to `state.json` before they are sent over the JSON-lines
bridge. Each event includes structured progress plus a Mission Control snapshot,
so the UI never needs to parse agent prose and a disconnected client can recover
from the persisted run. `.loop/` should remain ignored by Git.

Continuous mode additionally persists:

- `.loop/continuous-runs/<run-id>.json` — run limits, status, completed and active
  cycle IDs, elapsed time, terminal reason, and control events used for recovery;
- `.loop/improvement-cycles/<cycle-id>.json` — source coverage, normalized
  observations, ranked opportunities, the selection rationale, nested V3 work,
  evaluation evidence, and the continuation decision.

Recoverable snapshots preserve completed history and the active safe boundary. A
source failure retains a diagnostic without erasing successful evidence. Blocked,
no-action, limit-reached, cancelled, regression, and approval states name why Loop
stopped, what remains on disk, and the next safe action.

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
the current non-default branch, and creates a PR only after every completed task has
a passing test result and the final independent review is accepted. The PR handoff
includes the original mission, completed plan, validation, review findings,
discoveries, blockers, and changed files. It stops with `awaiting_approval` after
the PR is created. Use `--delivery-dry-run` with `--deliver` to inspect the planned
delivery commands without changing Git or GitHub.

## Safety boundaries

- Planner, Developer, Tester, and Reviewer commands run from the selected repository.
  After each Developer step, and again before delivery, changed paths reported by
  Git must be repository-relative; absolute paths and `..` path components are
  blocked.
- The same validation blocks protected paths, including `.env` files, `.aws/`, and
  path names containing `secret`, `credential`, `token`, or `private.key`.
- Role commands may not push, merge, reset, clean, rebase, check out branches,
  deploy, release, or run supported infrastructure apply/delete operations. The only
  commit and push operations are the explicit delivery steps described above. Loop
  never merges, deploys, resets, or cleans the repository.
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

Configuration is intentionally small:

- `--goal` supplies the original mission (the desktop app sends its goal directly);
- `--max-iterations` bounds total implementation attempts across the backlog;
- `--max-runtime` bounds planning, implementation, tests, review, and delivery;
- `--planner-cmd`, `--developer-cmd`, `--reviewer-cmd`, and `--test-cmd` override
  role commands; the equivalent `LOOP_*_CMD` variables are shown above;
- `--deliver` explicitly opts into commit/push/PR creation after passing tests and
  accepted review;
- `--delivery-dry-run` previews delivery commands without staging, committing,
  pushing, or creating a PR; and
- `--base-branch` selects the PR base when origin discovery is unavailable.

## Verification

Run the complete Python suite from the repository root:


```sh
python3 -m unittest discover -s tests -v
```

The suite covers successful multi-task missions, dependency-aware delegation,
developer/test recovery, rejected-review follow-ups, blocked safety cases, limit
exhaustion, reviewed delivery, and a bridge-driven journey ending at
`awaiting_approval` with GitHub delivery mocked. Deterministic Mission Control
fixtures in `app/src/lib/missionControlFixtures.json` cover planning, delegation,
adaptive follow-up, blocked, and approval-ready states, plus continuous setup,
observing, deciding, working, evaluating, paused, completed, cycle/time limits,
blocked, no-action, regression, cancellation, and approval-boundary states.
For deterministic visual review, run the Vite app and append
`?fixture=<state>` (for example, `?fixture=working`). The fixture catalog lists
every supported state and the 320px, 768px, and 1440px review widths. Fixture
controls are intentionally disabled so review cannot mutate a real run.

Verify the desktop layers as well:

```sh
cd app
npm run build
cd src-tauri
cargo check
```

These checks type-check and build the React Mission Control UI, then compile-check
the Rust/Tauri bridge. They do not merge, deploy, or contact GitHub.
