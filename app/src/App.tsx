import { useEffect, useMemo, useState } from "react";
import type { BridgeMessage, LoopEvent, LoopState } from "./lib/loopApi";
import { chooseRepository, openPullRequest, startLoop, subscribeToLoop } from "./lib/loopApi";

const phases = ["planning", "development", "testing", "reviewing", "delivery"];
const labels: Record<string, string> = {
  planning: "Planner", development: "Developer", testing: "Tester", reviewing: "Reviewer", delivery: "Delivery",
};

export default function App() {
  const [repo, setRepo] = useState("");
  const [goal, setGoal] = useState("");
  const [iterations, setIterations] = useState(2);
  const [runtime, setRuntime] = useState(180);
  const [deliver, setDeliver] = useState(false);
  const [running, setRunning] = useState(false);
  const [events, setEvents] = useState<LoopEvent[]>([]);
  const [result, setResult] = useState<LoopState | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let unlisten: (() => void) | undefined;
    subscribeToLoop((message: BridgeMessage) => {
      if (message.type === "event") setEvents((current) => [...current, message.event]);
      if (message.type === "complete") { setResult(message.state); setRunning(false); }
      if (message.type === "error") { setError(message.message); setRunning(false); }
    }).then((cleanup) => { unlisten = cleanup; });
    return () => unlisten?.();
  }, []);

  const currentPhase = events.length ? events[events.length - 1].phase : "";
  const prUrl = useMemo(() => {
    const delivery = [...events].reverse().find((event) => event.phase === "delivery" && typeof event.pr_url === "string");
    return typeof delivery?.pr_url === "string" ? delivery.pr_url : "";
  }, [events]);

  async function selectRepo() {
    const selected = await chooseRepository();
    if (selected) setRepo(selected);
  }

  async function run() {
    if (!repo || !goal.trim()) return;
    setError(""); setResult(null); setEvents([]); setRunning(true);
    try {
      await startLoop({ repo, goal: goal.trim(), max_iterations: iterations, max_runtime_seconds: runtime, deliver });
    } catch (cause) {
      setError(String(cause)); setRunning(false);
    }
  }

  return (
    <main className="shell">
      <header className="topbar"><div className="brand-mark">↻</div><div><div className="eyebrow">LOCAL DEVELOPMENT LOOP</div><h1>Loop</h1></div><span className="status-dot" /></header>
      {!running && !result && (
        <section className="card setup-card">
          <div className="section-heading"><span className="step">01</span><div><h2>Choose what to improve</h2><p>Loop will plan, implement, test, review, and prepare the result.</p></div></div>
          <label>Repository</label>
          <div className="repo-row"><div className={repo ? "path-field selected" : "path-field"}>{repo || "No repository selected"}</div><button className="secondary" onClick={selectRepo}>Choose…</button></div>
          <label htmlFor="goal">Goal</label><textarea id="goal" value={goal} onChange={(event) => setGoal(event.target.value)} placeholder="e.g. Add a focused regression test for the delivery flow" rows={3} />
          <div className="limits"><div><label htmlFor="iterations">Iterations</label><input id="iterations" type="number" min="1" max="10" value={iterations} onChange={(event) => setIterations(Number(event.target.value))} /></div><div><label htmlFor="runtime">Runtime (seconds)</label><input id="runtime" type="number" min="30" value={runtime} onChange={(event) => setRuntime(Number(event.target.value))} /></div></div>
          <label className="check-row"><input type="checkbox" checked={deliver} onChange={(event) => setDeliver(event.target.checked)} /><span>Create a pull request when accepted</span></label>
          {error && <div className="error">{error}</div>}
          <button className="primary start" disabled={!repo || !goal.trim()} onClick={run}>Start Loop <span>→</span></button>
        </section>
      )}
      {(running || result) && <section className="card progress-card">
        <div className="progress-header"><div><div className="eyebrow">{running ? "RUNNING NOW" : "RUN COMPLETE"}</div><h2>{result?.task?.title || goal}</h2></div><span className={running ? "pill active" : "pill done"}>{running ? "In progress" : result?.status}</span></div>
        <div className="timeline">{phases.map((phase) => { const phaseEvents = events.filter((event) => event.phase === phase); const complete = phaseEvents.some((event) => ["completed", "passed", "accepted", "dry_run", "awaiting_approval"].includes(event.status)); const active = currentPhase === phase && running; const latest = phaseEvents[phaseEvents.length - 1]; return <div className={`timeline-item ${complete ? "complete" : ""} ${active ? "active" : ""}`} key={phase}><div className="timeline-icon">{complete ? "✓" : active ? "·" : ""}</div><div><strong>{labels[phase]}</strong><small>{latest?.status || "Waiting"}</small></div></div>; })}</div>
        {result && <div className="result"><div className="result-icon">{result.status === "awaiting_approval" || result.status === "accepted" ? "✓" : "!"}</div><div><h3>{result.status === "awaiting_approval" ? "Your pull request is ready" : result.status === "accepted" ? "Loop accepted the changes" : "Loop stopped"}</h3><p>{result.terminal_reason}</p></div></div>}
        {prUrl && <button className="primary" onClick={() => openPullRequest(prUrl)}>Open Pull Request <span>↗</span></button>}
        {!running && <button className="text-button" onClick={() => { setResult(null); setEvents([]); setError(""); }}>Start another loop</button>}
      </section>}
    </main>
  );
}
