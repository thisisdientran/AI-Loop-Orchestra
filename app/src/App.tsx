import { useEffect, useMemo, useState } from "react";
import type {
  BridgeMessage,
  LoopEvent,
  LoopState,
  MissionSnapshot,
  ReviewResult,
  SpecialistAgent,
} from "./lib/loopApi";
import { chooseRepository, openPullRequest, startLoop, subscribeToLoop } from "./lib/loopApi";

const EMPTY_SNAPSHOT: MissionSnapshot = {
  mission: { original_request: "", summary: "", created_at: "" },
  tasks: [],
  active_work: null,
  agents: [],
  discoveries: [],
  blockers: [],
  changes: [],
  review_results: [],
  ux_reviews: [],
};

const SUCCESS = new Set(["accepted", "awaiting_approval", "dry_run"]);

function words(value: string) {
  return value.replace(/_/g, " ");
}

function humanName(value: string) {
  return words(value).replace(/\b\w/g, (letter) => letter.toUpperCase()).replace(/\bUx\b/g, "UX").replace(/\bUi\b/g, "UI");
}

function phaseStatusLabel(phase: string, status = "in_progress") {
  if (phase === "ux_planning") return status === "completed" ? "UX planning complete" : "UX planning in progress";
  if (phase === "ux_review") {
    if (status === "accepted") return "Visual UX review accepted";
    if (status === "rejected") return "Visual UX review changes requested";
    return "Visual UX review in progress";
  }

  const completedLabels: Record<string, string> = {
    "planning.completed": "Mission planning complete",
    "development.completed": "Implementation complete",
    "development.failed": "Implementation needs attention",
    "testing.passed": "Validation passed",
    "testing.failed": "Validation needs attention",
    "reviewing.accepted": "Independent review accepted",
    "reviewing.rejected": "Independent review changes requested",
    "delivery.awaiting_approval": "Delivery awaiting approval",
    "delivery.dry_run": "Delivery handoff preview complete",
  };
  if (completedLabels[`${phase}.${status}`]) return completedLabels[`${phase}.${status}`];

  const labels: Record<string, string> = {
    planning: "Mission planning in progress",
    development: "Implementation in progress",
    testing: "Validation in progress",
    reviewing: "Independent review in progress",
    delivery: "Delivery handoff in progress",
  };
  return labels[phase] || `${humanName(phase)} ${status === "completed" ? "complete" : "in progress"}`;
}

function uxReviewDecision(decision: string) {
  if (decision === "accepted") return "Visual UX review accepted";
  if (decision === "rejected") return "Visual UX review changes requested";
  return `Visual UX review ${words(decision)}`;
}

function time(value?: string) {
  if (!value) return "";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "" : date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

function findings(review?: ReviewResult | null) {
  if (!review) return "No independent review has completed yet.";
  return Array.isArray(review.findings) ? review.findings.join(" · ") : review.findings || "Review completed with no findings.";
}

function eventLabel(event: LoopEvent) {
  const subject = event.task_id ? `${event.task_id} · ` : "";
  const labels: Record<string, string> = {
    "planning.started": "Planner is inspecting the repository and shaping the backlog",
    "planning.completed": "Plan created and prioritized",
    "development.started": `${subject}Implementation started`,
    "development.completed": `${subject}Implementation completed`,
    "development.failed": `${subject}Implementation failed; follow-up queued`,
    "testing.started": `${subject}Validation started`,
    "testing.passed": `${subject}Validation passed`,
    "testing.failed": `${subject}Validation failed; plan will adapt`,
    "ux_planning.started": `${subject}UX Designer is inspecting the existing experience`,
    "ux_planning.completed": `${subject}UX requirements prepared for the developer`,
    "ux_review.started": `${subject}Visual UX review started`,
    "ux_review.accepted": `${subject}Visual UX review accepted the implementation`,
    "ux_review.rejected": `${subject}Visual UX review requested a fix`,
    "task.completed": `${subject}Task completed`,
    "reviewing.started": "Independent review started",
    "reviewing.accepted": "Independent review accepted the change set",
    "reviewing.rejected": "Review requested follow-up work",
    "delivery.started": "Preparing the pull request handoff",
    "delivery.awaiting_approval": "Pull request ready for human approval",
    "delivery.dry_run": "Pull request handoff preview completed",
  };
  return labels[event.type] || `${words(event.phase)} · ${words(event.status)}`;
}

function Empty({ children }: { children: React.ReactNode }) {
  return <div className="empty">{children}</div>;
}

function StatusIcon({ status }: { status: string }) {
  if (status === "completed" || status === "passed" || status === "accepted") return <span className="status-icon success">✓</span>;
  if (status === "in_progress" || status === "working" || status === "started") return <span className="status-icon working"><i /></span>;
  if (status === "failed" || status === "blocked" || status === "rejected") return <span className="status-icon danger">!</span>;
  return <span className="status-icon pending" />;
}

function AgentRow({ agent }: { agent: SpecialistAgent }) {
  return (
    <div className="agent-row">
      <div className="avatar">{agent.name.slice(0, 2).toUpperCase()}</div>
      <div className="agent-copy">
        <strong>{agent.name}</strong>
        <span>{agent.current_task_id || words(agent.role)}</span>
      </div>
      <span className={`agent-status ${agent.status}`}><i />{words(agent.status)}</span>
    </div>
  );
}

export default function App() {
  const [repo, setRepo] = useState("");
  const [goal, setGoal] = useState("");
  const [iterations, setIterations] = useState(5);
  const [runtime, setRuntime] = useState(900);
  const [deliver, setDeliver] = useState(false);
  const [selecting, setSelecting] = useState(false);
  const [running, setRunning] = useState(false);
  const [events, setEvents] = useState<LoopEvent[]>([]);
  const [result, setResult] = useState<LoopState | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let unlisten: (() => void) | undefined;
    subscribeToLoop((message: BridgeMessage) => {
      if (message.type === "event") setEvents((current) => [...current, message.event]);
      if (message.type === "complete") {
        setResult(message.state);
        setRunning(false);
      }
      if (message.type === "error") {
        setError(message.message);
        setRunning(false);
      }
    }).then((cleanup) => { unlisten = cleanup; }).catch((cause) => setError(String(cause)));
    return () => unlisten?.();
  }, []);

  const snapshot = useMemo<MissionSnapshot>(() => {
    if (result) return result;
    return [...events].reverse().find((event) => event.snapshot)?.snapshot || {
      ...EMPTY_SNAPSHOT,
      mission: { ...EMPTY_SNAPSHOT.mission, original_request: goal, summary: goal },
    };
  }, [events, goal, result]);

  const tests = events.filter((event) => event.phase === "testing" && event.test_result);
  const latestProgress = events[events.length - 1]?.progress;
  const completed = result?.final_outcome?.completed_task_ids.length ?? latestProgress?.completed_tasks ?? snapshot.tasks.filter((task) => task.status === "completed").length;
  const total = snapshot.tasks.length || latestProgress?.total_tasks || 0;
  const percent = total ? Math.round((completed / total) * 100) : running ? 8 : 0;
  const outcome = result?.final_outcome;
  const prUrl = outcome?.pr_url || outcome?.delivery?.pr_url || [...events].reverse().find((event) => event.pr_url)?.pr_url;
  const isComplete = Boolean(result);
  const isSuccess = Boolean(result && SUCCESS.has(result.status));
  const activeTask = snapshot.tasks.find((task) => task.id === snapshot.active_work?.task_id) || snapshot.tasks.find((task) => task.status === "in_progress");
  const latestEvent = events[events.length - 1];
  const activeEvent = snapshot.active_work
    ? [...events].reverse().find((event) => event.phase === snapshot.active_work?.phase && (!snapshot.active_work.task_id || event.task_id === snapshot.active_work.task_id))
    : latestEvent;
  const activePhaseLabel = snapshot.active_work
    ? phaseStatusLabel(snapshot.active_work.phase)
    : activeEvent
      ? phaseStatusLabel(activeEvent.phase, activeEvent.status)
      : "Coordinator is selecting the next step";
  const responsibleAgent = snapshot.active_work
    ? snapshot.agents.find((agent) => agent.id === snapshot.active_work?.agent_id)?.name || humanName(snapshot.active_work.agent_id)
    : activeEvent?.agent_id
      ? snapshot.agents.find((agent) => agent.id === activeEvent.agent_id)?.name || humanName(activeEvent.agent_id)
      : "Mission coordinator";
  const latestUxReviewEvent = [...events].reverse().find((event) => event.phase === "ux_review" || event.type.startsWith("ux_review."));
  const uxReviewInProgress = !snapshot.ux_reviews.length && running && (snapshot.active_work?.phase === "ux_review" || latestUxReviewEvent?.status === "started");
  const showPendingUxReview = !snapshot.ux_reviews.length && (snapshot.tasks.some((task) => task.ux_review_required) || Boolean(latestUxReviewEvent));
  const validationEvidenceCount = tests.length + snapshot.review_results.length + snapshot.ux_reviews.length + (showPendingUxReview ? 1 : 0);

  async function selectRepo() {
    setSelecting(true);
    setError("");
    try {
      const selected = await chooseRepository();
      if (selected) setRepo(selected);
    } catch (cause) {
      setError(`Could not open the repository picker: ${String(cause)}`);
    } finally {
      setSelecting(false);
    }
  }

  async function run() {
    if (!repo || !goal.trim() || running) return;
    setError("");
    setResult(null);
    setEvents([]);
    setRunning(true);
    try {
      await startLoop({ repo, goal: goal.trim(), max_iterations: iterations, max_runtime_seconds: runtime, deliver });
    } catch (cause) {
      setError(String(cause));
      setRunning(false);
    }
  }

  function reset() {
    setResult(null);
    setEvents([]);
    setError("");
  }

  if (!running && !result && events.length === 0) {
    return (
      <main className="setup-shell">
        <header className="app-header">
          <div className="brand"><span className="brand-mark">L</span><div><strong>Loop</strong><small>Mission Control</small></div></div>
          <span className="local-badge"><i /> Local workspace</span>
        </header>
        <section className="setup-hero">
          <div className="hero-copy">
            <span className="kicker">AUTONOMOUS ENGINEERING · V3</span>
            <h1>Give the team a mission.</h1>
            <p>Loop inspects your product, creates a prioritized plan, delegates to specialists, tests the work, and runs an independent review.</p>
            <div className="boundary-list">
              <div><span>01</span><p><strong>Autonomous, within bounds</strong>Iteration and runtime limits keep the team focused.</p></div>
              <div><span>02</span><p><strong>You see the whole mission</strong>Plans, activity, evidence, blockers, and changes stay visible.</p></div>
              <div><span>03</span><p><strong>Humans stay in control</strong>Loop never merges or deploys. A person must review and approve every PR.</p></div>
            </div>
          </div>
          <section className="setup-card">
            <div className="card-title"><span>New mission</span><small>Required fields</small></div>
            <label>Repository</label>
            <button className={`repo-picker ${repo ? "selected" : ""}`} onClick={selectRepo} disabled={selecting}>
              <span className="folder-icon">▰</span>
              <span><strong>{selecting ? "Opening picker…" : repo ? repo.split("/").slice(-1)[0] : "Choose a repository"}</strong><small>{repo || "Work stays inside this folder"}</small></span>
              <b>Choose</b>
            </button>
            <label htmlFor="goal">What should the team accomplish?</label>
            <textarea id="goal" value={goal} onChange={(event) => setGoal(event.target.value)} placeholder="Describe the product outcome, users, and what good looks like…" rows={5} />
            <div className="limit-grid">
              <div><label htmlFor="iterations">Max iterations</label><input id="iterations" type="number" min="1" max="20" value={iterations} onChange={(event) => setIterations(Math.max(1, Number(event.target.value)))} /></div>
              <div><label htmlFor="runtime">Time limit</label><div className="input-suffix"><input id="runtime" type="number" min="30" value={runtime} onChange={(event) => setRuntime(Math.max(30, Number(event.target.value)))} /><span>sec</span></div></div>
            </div>
            <label className="delivery-option">
              <input type="checkbox" checked={deliver} onChange={(event) => setDeliver(event.target.checked)} />
              <span><strong>Prepare a pull request after acceptance</strong><small>Explicit opt-in. Creates a reviewed handoff; never merges or deploys.</small></span>
            </label>
            <div className="approval-note"><span>⌾</span><p><strong>Human approval boundary</strong>{deliver ? "The run will stop at “Awaiting approval” after creating the PR." : "Changes remain local. No commit, push, PR, merge, or deploy."}</p></div>
            {error && <div className="error-banner" role="alert"><strong>Could not start the mission</strong><span>{error}</span></div>}
            <button className="primary-button" disabled={!repo || !goal.trim() || selecting} onClick={run}>Launch mission <span>→</span></button>
          </section>
        </section>
      </main>
    );
  }

  return (
    <main className="mission-shell">
      <header className="mission-topbar">
        <div className="brand compact"><span className="brand-mark">L</span><div><strong>Loop</strong><small>Mission Control</small></div></div>
        <div className="run-meta"><span className={`run-state ${running ? "live" : isSuccess ? "success" : "stopped"}`}><i />{running ? "Mission in progress" : result?.status === "awaiting_approval" ? "Awaiting approval" : words(result?.status || "stopped")}</span>{result?.run_id && <code>{result.run_id}</code>}</div>
      </header>

      <section className="mission-banner">
        <div><span className="kicker">{isComplete ? "MISSION RESULT" : "ORIGINAL REQUEST"}</span><h1>{snapshot.mission.summary || snapshot.mission.original_request || goal}</h1><p>{snapshot.mission.original_request || goal}</p></div>
        <div className="progress-ring" style={{ "--progress": `${percent * 3.6}deg` } as React.CSSProperties}><span>{percent}%</span><small>{completed}/{total || "—"} tasks</small></div>
      </section>

      {error && (
        <section className="failure-panel" role="alert">
          <div><span className="failure-icon">!</span><div><strong>The mission connection stopped</strong><p>{error}</p><small>Your latest visible plan and activity are preserved below.</small></div></div>
          <button onClick={run}>Retry mission</button>
        </section>
      )}

      {isComplete && (
        <section className={`outcome-panel ${isSuccess ? "accepted" : "blocked"}`}>
          <div className="outcome-heading">
            <span className="outcome-icon">{isSuccess ? "✓" : "!"}</span>
            <div><span className="kicker">{result?.status === "awaiting_approval" ? "HANDOFF READY" : isSuccess ? "MISSION ACCEPTED" : "PARTIAL / BLOCKED"}</span><h2>{outcome?.summary || result?.terminal_reason}</h2></div>
            {prUrl && <button className="primary-button small" onClick={() => openPullRequest(prUrl).catch((cause) => setError(String(cause)))}>Review pull request ↗</button>}
          </div>
          <div className="comparison-grid">
            <div><span>Original request</span><p>{outcome?.original_request || snapshot.mission.original_request}</p></div>
            <div><span>Final result</span><p>{outcome?.request_satisfied ? "Satisfied in full" : `${completed} of ${total} planned tasks completed`}</p><small>{outcome?.incomplete_task_ids.length ? `Incomplete: ${outcome.incomplete_task_ids.join(", ")}` : "All planned work completed"}</small></div>
            <div><span>Independent review</span><p className={outcome?.review?.decision === "accepted" ? "good" : ""}>{outcome?.review ? words(outcome.review.decision) : "Not completed"}</p><small>{findings(outcome?.review)}</small></div>
          </div>
          {!isSuccess && <div className="diagnostics">
            <div className="diagnostics-heading"><span className="kicker">RUN DIAGNOSTICS</span><strong>Why Loop stopped</strong><p>{result?.terminal_reason}</p></div>
            <div className="diagnostics-grid">
              <div><span>Blockers ({snapshot.blockers.length})</span>{snapshot.blockers.length ? <ul>{snapshot.blockers.map((item, index) => <li key={`${item.at}-${index}`}>{item.message}</li>)}</ul> : <p>None recorded.</p>}</div>
              <div><span>Reviewer findings</span><p>{findings(outcome?.review)}</p></div>
              <div><span>Discoveries ({snapshot.discoveries.length})</span>{snapshot.discoveries.length ? <ul>{snapshot.discoveries.map((item, index) => <li key={`${item.at}-${index}`}>{item.message}</li>)}</ul> : <p>None recorded.</p>}</div>
              <div><span>Changed files ({snapshot.changes.length})</span>{snapshot.changes.length ? <ul>{snapshot.changes.map((item) => <li key={item.path}><code>{item.path}</code></li>)}</ul> : <p>None detected.</p>}</div>
            </div>
          </div>}
          {result?.status === "awaiting_approval" && <div className="approval-strip"><span>⌾</span><p><strong>Human decision required</strong>Review the evidence and PR. Loop will not merge or deploy it.</p></div>}
        </section>
      )}

      <div className="dashboard-grid">
        <div className="main-column">
          <section className="panel">
            <div className="panel-heading"><div><span className="kicker">PRIORITIZED PLAN</span><h2>Task backlog</h2></div><span>{completed} of {total} complete</span></div>
            {!snapshot.tasks.length ? <Empty>{running ? "The planner is inspecting the repository. The prioritized backlog will appear here." : "No tasks were produced."}</Empty> : (
              <div className="task-list">{snapshot.tasks.map((task, index) => (
                <article className={`task-row ${task.status}`} key={task.id}>
                  <StatusIcon status={task.status} />
                  <div className="task-body">
                    <div className="task-title"><span>{String(index + 1).padStart(2, "0")}</span><strong>{task.title}</strong><code>{task.id}</code></div>
                    <p>{task.description}</p>
                    <div className="task-meta"><span className="role-tag">{words(task.assigned_specialist)}</span><span>P{task.priority}</span><span>{task.attempts} attempt{task.attempts === 1 ? "" : "s"}</span>{task.dependencies.length > 0 && <span>After {task.dependencies.join(", ")}</span>}</div>
                    {task.status === "in_progress" && task.acceptance_criteria.length > 0 && <details><summary>Acceptance criteria</summary><ul>{task.acceptance_criteria.map((criterion) => <li key={criterion}>{criterion}</li>)}</ul></details>}
                  </div>
                </article>
              ))}</div>
            )}
          </section>

          <section className="panel">
            <div className="panel-heading"><div><span className="kicker">LIVE ACTIVITY</span><h2>What the team is doing</h2></div>{running && <span className="live-label"><i /> Live</span>}</div>
            {!events.length ? <Empty>Connecting to the team and waiting for the first activity…</Empty> : (
              <div className="activity-list">{[...events].reverse().slice(0, 12).map((event) => (
                <div className="activity-row" key={event.id}><StatusIcon status={event.status} /><div><strong>{eventLabel(event)}</strong><span>{event.agent_id ? words(event.agent_id) : words(event.phase)}{event.duration_seconds !== undefined ? ` · ${event.duration_seconds.toFixed(1)}s` : ""}</span></div><time>{time(event.at)}</time></div>
              ))}</div>
            )}
          </section>

          <section className="two-panels">
            <div className="panel">
              <div className="panel-heading"><div><span className="kicker">CHANGED FILES</span><h2>Change set</h2></div><span>{snapshot.changes.length}</span></div>
              {!snapshot.changes.length ? <Empty>No file changes detected yet.</Empty> : <div className="file-list">{snapshot.changes.map((change) => <div key={change.path}><span>↳</span><code>{change.path}</code><small>{change.task_id}</small></div>)}</div>}
            </div>
            <div className="panel">
              <div className="panel-heading"><div><span className="kicker">VALIDATION</span><h2>Tests & reviews</h2></div><span>{validationEvidenceCount} item{validationEvidenceCount === 1 ? "" : "s"}</span></div>
              {!validationEvidenceCount ? <Empty>Validation evidence will appear after implementation.</Empty> : <div className="evidence-list">
                {tests.map((test) => <div key={test.id}><StatusIcon status={test.test_result?.passed ? "passed" : "failed"} /><span><strong>{test.task_id || "Test suite"}</strong><small>{test.test_result?.passed ? "Passed" : "Failed"} · {time(test.at)}</small></span></div>)}
                {showPendingUxReview && <div><StatusIcon status={uxReviewInProgress ? "in_progress" : "pending"} /><span><strong>{uxReviewInProgress ? "Visual UX review in progress" : "Visual UX review not yet available"}</strong><small>{uxReviewInProgress ? "The UI specialist is reviewing the implementation." : "Evidence will appear after the visual review begins."}</small></span></div>}
                {snapshot.ux_reviews.map((review) => <div key={`ux-${review.at}`}><StatusIcon status={review.decision} /><span><strong>{uxReviewDecision(review.decision)}</strong><small>{findings(review)}</small></span></div>)}
                {snapshot.review_results.map((review) => <div key={review.at}><StatusIcon status={review.decision} /><span><strong>Independent review</strong><small>{words(review.decision)} · {findings(review)}</small></span></div>)}
              </div>}
            </div>
          </section>
        </div>

        <aside className="side-column">
          <section className="panel active-card">
            <span className="kicker">CURRENT ACTIVITY</span>
            {running ? <><div className="active-pulse"><i /></div><h2>{activeTask?.title || (latestEvent ? eventLabel(latestEvent) : "Starting the mission")}</h2><p className="active-phase">{activePhaseLabel}</p><p className="active-agent">Responsible agent · {responsibleAgent}</p>{activeTask && <span className="active-task">{activeTask.id} · attempt {activeTask.attempts}</span>}</> : <><h2>{isSuccess ? "Work complete" : "Work stopped"}</h2><p>{result?.terminal_reason}</p></>}
          </section>
          <section className="panel">
            <div className="panel-heading"><div><span className="kicker">SPECIALISTS</span><h2>Agent status</h2></div><span>{snapshot.agents.filter((agent) => agent.status === "working").length} active</span></div>
            {!snapshot.agents.length ? <Empty>Specialists will appear after planning starts.</Empty> : <div className="agent-list">{snapshot.agents.map((agent) => <AgentRow agent={agent} key={agent.id} />)}</div>}
          </section>
          <section className="panel">
            <div className="panel-heading"><div><span className="kicker">DISCOVERIES</span><h2>Learnings</h2></div><span>{snapshot.discoveries.length}</span></div>
            {!snapshot.discoveries.length ? <Empty>No discoveries reported.</Empty> : <div className="note-list">{snapshot.discoveries.map((item, index) => <div key={`${item.at}-${index}`}><span>✦</span><p>{item.message}<small>{item.agent_id && words(item.agent_id)} {item.task_id && `· ${item.task_id}`}</small></p></div>)}</div>}
          </section>
          <section className="panel blocker-panel">
            <div className="panel-heading"><div><span className="kicker">BLOCKERS</span><h2>Needs attention</h2></div><span>{snapshot.blockers.length}</span></div>
            {!snapshot.blockers.length ? <Empty>No blockers. The mission is clear to proceed.</Empty> : <div className="note-list blockers">{snapshot.blockers.map((item, index) => <div key={`${item.at}-${index}`}><span>!</span><p>{item.message}<small>{item.agent_id && words(item.agent_id)} {item.task_id && `· ${item.task_id}`}</small></p></div>)}</div>}
          </section>
        </aside>
      </div>
      {!running && <footer className="mission-footer"><button className="secondary-button" onClick={reset}>Start another mission</button><span>Review and human approval are always required before merge or deploy.</span></footer>}
    </main>
  );
}
