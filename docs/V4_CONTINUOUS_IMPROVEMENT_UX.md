# V4 Continuous Improvement UX Specification

Status: implementation-ready  
Task: V4-001  
Audience: product, design, frontend, engine, and QA  

## 1. Experience intent

V4 changes Loop from “give the team a mission” to “help this product improve within boundaries.” A person chooses a repository, identifies which available product signals Loop may observe, and chooses a plain-language run budget. Loop then repeats a transparent cycle:

**Observe signals → choose one opportunity → use the V3 agent team → evaluate the result → propose what is next.**

The experience must answer these questions without requiring engine knowledge:

1. What did Loop inspect and how fresh/reliable is it?
2. What improvement did it choose, and why this one now?
3. What is the V3 team doing and what boundaries remain?
4. Did the change improve the product, with what evidence?
5. Why did Loop continue, pause, stop, or need help?
6. What does Loop propose to improve next?

V4 reuses the current Mission Control visual language: calm local-workspace framing, dark mission banner, cards, status chips, task/evidence rows, and explicit human approval boundaries. It replaces the V3 goal-first hierarchy with a continuous-run hierarchy. “Task” remains a V3 execution detail inside an improvement cycle, not the top-level object.

## 2. Language and object model

- **Continuous run:** the bounded session configured by the person.
- **Improvement cycle / iteration:** one complete observe, decide, work, and evaluate sequence. The UI uses “cycle” in headings and “iteration” only in help text/API-oriented advanced settings.
- **Signal:** product evidence Loop can read, such as tests, repository history, issue data, usage or feedback files, accessibility checks, performance reports, and prior Loop results.
- **Opportunity:** a concrete product problem or improvement inferred from one or more signals.
- **Chosen improvement:** the single opportunity being executed in the current cycle.
- **V3 team:** planner/coordinator, assigned specialists, tester, UX reviewer where required, and independent reviewer.
- **Evaluation:** before/after evidence plus tests and reviews used to decide improved, inconclusive, or regressed.
- **Next proposal:** the best currently known opportunity after evaluation; a proposal is not yet authorized work when the run is paused or complete.

Avoid “autonomous forever,” “optimal,” and unsupported success claims. Prefer “within this run’s limits,” “highest-ranked from available evidence,” and “evidence suggests.”

## 3. Primary journey

### 3.1 Empty / first entry

The existing setup shell becomes **Continuous improvement**.

- Hero title: “Let Loop find what to improve next.”
- Supporting copy: “Loop observes the product evidence you allow, chooses one useful improvement at a time, sends it through the V3 team, evaluates the result, and repeats within your limits.”
- Three boundary statements remain visible: evidence before action, bounded work, and human control.
- Primary action: **Set up a continuous run**.
- Secondary link: **How continuous runs work**, opening an in-place explainer rather than navigating away.
- Returning users also see resumable paused runs and the latest completed run, with repository, stopped time, and primary action.

### 3.2 Setup

Use a single reviewable page on desktop and four short steps on narrow screens. Preserve entered values when moving between sections.

#### Section A — Product and direction

1. **Repository** (required): existing repository picker, local-path summary, and “Work stays inside this folder.”
2. **Product direction** (optional): “What outcomes should Loop favor?” Placeholder: “For example: make onboarding easier and keep existing behavior stable.” Helper: “Leave blank and Loop will rank opportunities from available evidence.” This is durable guidance, not a task request.

#### Section B — Signals Loop may observe

Show discovered sources after repository selection. Each row has source name, availability, last updated time, what Loop reads, and include/exclude control.

Initial source groups:

- Repository: code structure, tests, lint/type/build output, TODO/FIXME markers, change history, prior `.loop` results.
- Product evidence: locally available analytics exports, performance/accessibility reports, issue or feedback files.
- Connected sources: issue tracker, feedback, or analytics connectors only when already configured and explicitly enabled.

Defaults: include local repository signals; do not enable a connected/external source silently. Unavailable sources stay visible under **Other signals you can add** with setup guidance. Show a privacy note: “Loop only observes selected sources. It does not send messages or change source data.”

If no usable source is found, the setup remains editable and the primary action changes to **Choose at least one signal**.

#### Section C — Run budget

Heading: **How much room should Loop have?**  
Helper: “A cycle means finding, implementing, and evaluating one improvement. Loop may stop earlier when evidence is weak, work is blocked, or you pause it.”

Present three radio-card presets and an Advanced option. Show the expected scope, not a completion promise.

| Preset | Limits | Plain-language recommendation | Tradeoff |
| --- | --- | --- | --- |
| Quick | Up to **2 cycles** or **30 minutes**, whichever comes first | “Try this first” for a new repository, a demo, or a quick health pass. Likely to address one small, well-supported improvement. | Fastest and easiest to review; may stop before larger or dependent opportunities can be completed. |
| Balanced | Up to **5 cycles** or **2 hours**, whichever comes first | **Recommended** for most regular product work. Gives Loop room to learn from an early change and apply that evidence to later choices. | Broader coverage with a moderate review load; can make several related changes. |
| Thorough | Up to **10 cycles** or **6 hours**, whichever comes first | For a mature test suite, a planned improvement session, and someone available to review a larger result. | Deepest exploration and highest time/review cost; more changed files and findings may accumulate. |
| Custom | Person sets **1–50 cycles** and **10 minutes–24 hours** | For teams that already understand their repository and review capacity. | Greater control, with greater risk of an oversized review. |

Preset cards show an approximate label (“Small review,” “Medium review,” “Large review”) and the exact stop rule. Balanced is selected by default. Never select Thorough based only on repository size.

**Recommendation logic:** after signal discovery, Loop may display “Balanced fits this repository” with up to two reasons such as “tests are available” or “several recent feedback items were found.” Recommend Quick when signal coverage or validation is weak. Recommend Thorough only when validation is healthy, at least two independent signal types exist, and the likely review size is disclosed. This recommendation changes the highlight, not the person’s selection.

**Advanced custom controls** are collapsed by default and include cycle limit, total time, maximum implementation attempts per cycle, optional per-cycle time cap, and “pause before each new cycle.” Validate inline; never silently clamp. Show a natural-language summary: “Loop can complete at most 7 cycles over 3 hours and will ask before starting each new cycle.”

#### Section D — Safety and start review

- Local changes are the default. PR preparation remains a separate explicit opt-in.
- State: “Loop will not merge, deploy, reset, clean, modify secrets, or expand beyond this repository.”
- Show selected signals, direction, preset/limits, PR choice, and estimated review size in a compact **Run summary**.
- Primary action: **Start observing**.
- Secondary action: **Save setup and exit**.

### 3.3 Observe

After start, move immediately to Mission Control. Do not show an empty backlog as the primary content.

- Phase banner: **Observing product signals** with elapsed time, cycle `1 of 5`, and **Pause**.
- Primary panel: **Signals found**, updated progressively. Rows show source, finding summary, timestamp/freshness, confidence (`High`, `Medium`, `Low` plus text), and status.
- Coverage summary: “4 of 6 selected sources checked”; errors are source-specific and do not erase successful findings.
- An activity line explains the current action: “Checking test and accessibility results.”
- Until there is evidence, show: “Loop is checking the signals you selected. No improvement has been chosen yet.”
- A **How Loop uses signals** disclosure explains that a finding becomes a candidate, not an automatic task.

### 3.4 Decide

When observation completes, the main panel becomes **Choosing the next improvement**.

- Show a ranked opportunity shortlist (default top three) with problem statement, affected user/outcome, supporting signals, expected impact, confidence, effort/risk, and why now.
- Pin the winner in **Chosen for cycle N**. Required rationale sentence: “Loop chose [opportunity] because [strongest evidence], it is expected to [outcome], and it fits the remaining [time/cycles].”
- Show **Why not the others?** as a disclosure on each deferred opportunity, using concrete reasons such as lower confidence, dependency, excessive scope, already addressed, or insufficient remaining budget.
- If candidates tie or all evidence is weak, pause for a human choice rather than inventing certainty.
- People can **Choose a different opportunity**, **Skip**, or **Pause run** before implementation starts. Choosing a different item records the human decision in the timeline.

### 3.5 Work with the V3 team

The chosen improvement becomes a bounded V3 mission within the cycle. Retain the existing task backlog, active agent, changes, tests, UX review, discoveries, and blockers, but nest them under **Cycle N · Working on [improvement]**.

Persistent cycle header:

- current phase and plain-language activity;
- cycle and total budget (`Cycle 2 of 5 · 57 min left`);
- improvement title and one-line rationale;
- **Pause** action;
- **Stop after this cycle** action in the overflow menu.

Main hierarchy during work:

1. **Current activity** — task, phase, responsible agent, start time, and live status.
2. **Cycle plan and progress** — V3 tasks, dependencies, attempts, and acceptance criteria.
3. **Evidence being collected** — baseline measures, tests, reviews, and changed files.
4. **Details** — agents, discoveries, activity log, and technical diagnostics.

Announce phase changes, but do not animate the whole layout. The activity log is history, not the primary progress indicator.

### 3.6 Evaluate

After implementation and V3 validation, show **Evaluating this improvement** before another cycle may start.

- Evaluation checks: acceptance criteria, deterministic tests, independent review, UX review when required, safety checks, and the relevant before/after product signal.
- Result is one of **Improved**, **Inconclusive**, or **Regressed**; color is never the only cue.
- Evidence card compares baseline and after values, measurement window/source, and confidence. If a metric cannot be remeasured in-run, say “Long-term effect not yet measurable” and use proxy evidence explicitly labeled as such.
- Summary formula: “[Result] — [what changed]. [Evidence]. [remaining uncertainty].”
- Show changed files and V3 validation evidence behind **Review implementation details**.
- For inconclusive results, Loop may propose a measurement/follow-up cycle, but cannot label the product improved.
- For regression, stop continuation by default, preserve diagnostics, and offer **Review changes**, **Ask V3 team to fix**, or **End run**. Revert is never automatic.

Before continuing, record the cycle result in **Improvement history**, refresh signals affected by the change, and recompute the shortlist. The next cycle may not simply reuse the pre-change ranking.

### 3.7 Continue, pause, and complete

When continuation is allowed, show a five-second non-blocking transition: **Next proposed improvement** with reason and **Pause before it starts**. Skip the countdown when “pause before each new cycle” is enabled or when human input is required.

At terminal completion, show in this order:

1. **Run outcome** — completed, limit reached, blocked, or stopped by person, with the exact reason.
2. **Impact summary** — cycles attempted/completed; improved, inconclusive, regressed counts; time used; files changed.
3. **Improvement history** — each chosen improvement, rationale, result, and evidence.
4. **Next proposed improvement** — title, rationale, supporting signals, confidence, and why it was not started.
5. **Review and handoff** — local changes or PR awaiting approval, validation, and explicit no-merge/no-deploy statement.
6. Actions: **Review changes**, **Resume with new limits** where safe, **Start a new run**, and **Export run summary** when supported.

“Resume with new limits” opens setup with signals/direction preserved and clearly marks that the budget is being extended. It never resumes a regression or safety block without an explicit resolution path.

## 4. Information architecture

### Global run chrome (always visible after start)

- Loop / Continuous Improvement
- repository and run ID
- semantic run status
- cycle/time budget remaining
- Pause/Resume; overflow for Stop after cycle and End run

### Primary content by phase

- Observing: signal coverage and findings
- Deciding: chosen improvement and rationale, then alternatives
- Working: current V3 activity and cycle task plan
- Evaluating: before/after result and confidence
- Terminal: run outcome, history, and next proposal

### Persistent secondary content

Use tabs or anchored sections: **Overview**, **Signals**, **Cycle details**, **History**. Keep blockers as an alert near the affected content and in Overview; do not rely on a distant sidebar.

### Progressive disclosure

Show plain-language outcome, reason, and next action first. Put raw logs, agent IDs, task IDs, file lists, full signal payloads, advanced limits, and complete validation output in disclosures. Remember disclosure state during the current session. A disclosure must have a specific label (“Show 8 changed files”), not “More.” Critical blockers, regressions, and stop reasons are never collapsed by default.

## 5. State specification

| State | Required presentation | Primary actions and transition |
| --- | --- | --- |
| **Empty** | Explain the loop, boundaries, and what setup requires. Show resumable runs if any. Never imply signals have been inspected. | Set up a continuous run → Setup. Resume → Paused run. |
| **Observing** | Phase, cycle/budget, selected-source coverage, progressive findings, freshness/confidence, source errors, “no choice yet.” | Pause → Paused. Enough evidence → Deciding. No usable evidence → Blocked. |
| **Deciding** | Ranked shortlist, chosen opportunity, required rationale, supporting signals, alternatives and deferral reasons. | Continue automatically/countdown, choose another, skip, or pause. Weak/tied evidence → Paused for choice. |
| **Working** | Chosen improvement and rationale remain visible; current V3 task/agent, plan, attempts, changes, validation, cycle/budget. | Pause, stop after cycle. Work complete → Evaluating. Recoverable V3 issue stays Working with explanation; unresolved issue → Blocked. |
| **Evaluating** | Checks in progress, baseline/after evidence, confidence, and result when known. Do not show success before evaluation ends. | Improved/inconclusive → next proposal. Regressed → Paused by default. No trustworthy evaluation → Blocked or Inconclusive as applicable. |
| **Paused** | Calm persistent banner: who/what paused it, when, safely preserved state, active phase, remaining budget, and what will happen on resume. No live animation. | Resume, adjust remaining limits, review details, or end run. Human-choice pause also offers the needed decision. |
| **Completed** | Exact voluntary/natural stop reason, impact summary, history, next proposal, local/PR handoff, and human approval boundary. | Review changes, start new run; resume only if completion reason permits. |
| **Limit reached** | Distinguish cycle limit from time limit. State whether work stopped between cycles or mid-cycle, what is preserved, incomplete work, and next proposal. This is a bounded stop, not a failure. | Review changes, resume with new limits, end. Never extend automatically. |
| **Blocked** | Name affected phase, plain-language cause, consequence, preserved work, and actionable resolution. Technical error is secondary. Separate signal-source degradation from repository/safety/work blockers. | Retry safe step, change source/configuration, review work, or end. Safety/permission blocks require explicit human resolution. |

In addition, a person may choose **Stop after this cycle** (finish evaluation, then Completed) or **End now** (confirmation explains partial work, then Completed with “Stopped by you”). Closing the app must not be represented as a completed run; recover it as Paused/interrupted when persistence supports resume.

## 6. Stop and continuation rules

Loop starts another cycle only when all are true:

- the current cycle reached an evaluation result;
- no regression, unresolved blocker, or required human choice exists;
- at least one credible eligible opportunity exists;
- enough cycle and time budget remains to start safely;
- the person has not paused, selected stop-after-cycle, or ended the run.

Loop stops and states the exact reason when:

- cycle limit is reached;
- time limit is reached or remaining time is below the safe-start threshold;
- no credible opportunity remains (“No supported improvement found”);
- a blocker or regression requires a person;
- selected signals are unavailable or too stale to decide responsibly;
- the person pauses/ends the run;
- PR handoff reaches awaiting human approval.

If time expires mid-step, the engine finishes only the smallest safe persistence boundary, then shows Limit reached. It must not start new implementation work after the limit. Budget displays use “about” for estimates and exact timestamps in details.

## 7. Human control and trust requirements

- Pause is always visible and takes effect at the next safe boundary; immediately acknowledge “Pause requested.”
- End now requires confirmation and explains what remains on disk. Pause and Stop after cycle do not require confirmation.
- Changing an opportunity, excluding a signal, extending limits, retrying, and choosing a regression recovery are logged as human decisions.
- Never enable external signals, delivery, messages, commits, pushes, PRs, merges, or deployments by inference. PR creation stays explicit opt-in; merge/deploy are out of scope.
- Never auto-revert, discard, reset, or clean changes. Describe partial changes and let the person review them.
- Preserve and display the original setup, budget changes, decision rationale, evidence provenance, and terminal reason for auditability.
- Show low confidence and missing evidence without hiding the opportunity, but require a human choice before acting when confidence is below the implementation threshold.
- A person can inspect selected signals and planned scope before any code changes begin.

## 8. Accessibility requirements

Implementation and QA must verify:

- Full keyboard operation with logical focus order; native controls where possible; visible `:focus-visible` indicator at least 2 CSS px and not color-only.
- A **Skip to current cycle** link; landmarks for header, navigation, main, and complementary details; one page `h1` and ordered heading levels.
- Phase/status changes announced through a polite live region. Blockers, regression, connection loss, and limit reached use an assertive alert once; streaming activity rows are not individually announced.
- Pause, resume, preset cards, source toggles, disclosures, tabs, and opportunity selection expose programmatic name, role, state, and disabled reason. Radio cards remain actual radios.
- Every icon has text or an accessible name. Improved/inconclusive/regressed and confidence states use text and shape/icon in addition to color.
- Text and meaningful icons meet WCAG AA contrast (4.5:1 normal text; 3:1 large text and UI components). Do not use the current small muted uppercase labels as the only identification for a section or state.
- Touch targets are at least 44 × 44 CSS px. Error messages are linked to fields; focus moves to the error summary only after failed submission.
- Respect `prefers-reduced-motion`; remove pulsing/countdown motion and provide equivalent text. Never use rapid flashing. Pause stops nonessential motion.
- Budget countdowns are not the only way to act; screen readers receive milestone announcements (for example, 10 minutes remaining), not updates every second.
- Signal charts or before/after visuals include equivalent text/table values, units, source, and measurement time.
- At 200% zoom and 320 CSS px width, content reflows with no two-dimensional page scrolling; code/file values may scroll within their own labeled region.

## 9. Responsive layout requirements

### Wide (≥ 1024 px)

- Sticky global run header.
- Main content uses a 2:1 grid: phase-specific primary narrative on the left; budget/current activity/control summary on the right.
- Signals, rationale, blockers, evaluation, and next proposal stay in the main reading column. The right rail may contain agents and technical details but never the sole explanation of state.

### Medium (600–1023 px)

- Single main column with a compact sticky run-control bar.
- Secondary panels follow primary content; Overview/Signals/Cycle details/History tabs remain reachable without horizontal scrolling.
- Setup may use two columns only when labels and recommendation copy remain untruncated.

### Narrow (320–599 px)

- Setup becomes four steps with Back/Continue and a final review; preset cards stack.
- Run header shows state, cycle, and Pause; repository/run ID move into a disclosure.
- Phase stepper becomes text (“Step 2 of 4 · Deciding”), not a horizontally clipped track.
- Tables become labeled stacked rows; primary action is sticky at the bottom but never covers focused content or alerts.
- Preserve the order: state → chosen/current item → reason/evidence → action → details.

## 10. Key component/content contract

The frontend should be able to render the experience from structured data, without parsing agent prose. Minimum UI-facing fields:

- run: ID, repository, status, phase, started/paused/finished times, direction, selected preset, configured/current limits, terminal reason;
- cycle: index, status, started/finished times, chosen opportunity ID, V3 mission/task snapshot, evaluation ID;
- signal: source, kind, availability, selected state, freshness, finding, confidence, provenance, error;
- opportunity: title, problem, user/outcome, supporting signal IDs, expected impact, confidence, effort/risk, rank, eligibility, selection/deferral reason;
- decision: chosen opportunity, rationale, alternatives, actor (`loop` or human), timestamp;
- evaluation: result, summary, baseline, after, units, source/time window, confidence, uncertainty, tests/reviews, changed files;
- next proposal: opportunity and rationale, supporting signals, confidence, not-started reason;
- control event: pause requested/effective, resumed, limits changed, stop-after-cycle, ended, and actor/time.

Status labels and terminal reasons are engine-provided stable enums mapped to reviewed UI copy. Unknown states use “Status unavailable” plus details; never expose raw enum text as the only user-facing explanation.

## 11. Verification checklist

An implementation is UX-complete only when QA can demonstrate:

1. A first-time user can select a repository, understand/select Quick, Balanced, Thorough, or Custom, review selected signals, and start without knowing engine terminology.
2. Each required state—Empty, Observing, Deciding, Working, Evaluating, Paused, Completed, Limit reached, and Blocked—has fixture/story coverage and the required actions/content above.
3. A run visibly connects each chosen improvement to source signals and a plain-language rationale.
4. Evaluation never calls work improved without before/after or explicitly labeled proxy evidence; inconclusive and regressed paths are distinct.
5. Completion and limit-reached screens preserve the next proposed improvement and explain why it was not started.
6. Pause, resume, stop-after-cycle, end-now, opportunity override, source selection, and limit extension are operable and recorded.
7. Keyboard-only, screen-reader announcements, reduced motion, contrast, 200% zoom, 320 px, medium, and wide layouts meet Sections 8–9.
8. Advanced settings remain collapsed by default, preset tradeoffs remain visible before selection, and technical V3 detail never displaces the current cycle outcome/reason/action.
9. Local-only and PR-opt-in boundaries are accurate in setup, active run, and completion states; no copy implies automatic merge or deploy.

## 12. Out of scope for this specification

- Designing or authorizing new external data connectors.
- Automatic merge, deployment, rollback, destructive cleanup, or secret modification.
- Cross-repository improvement runs.
- Claiming long-term product impact when the available measurement window cannot support it.
