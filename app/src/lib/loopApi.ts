import { invoke } from "@tauri-apps/api/core";
import { listen, type UnlistenFn } from "@tauri-apps/api/event";
import { open } from "@tauri-apps/plugin-dialog";
import { openUrl } from "@tauri-apps/plugin-opener";

export type Mission = {
  original_request: string;
  created_at: string;
  summary: string;
};

export type LoopTask = {
  id: string;
  priority: number;
  title: string;
  description: string;
  acceptance_criteria: string[];
  dependencies: string[];
  status: "pending" | "in_progress" | "completed" | string;
  assigned_specialist: string;
  ux_review_required?: boolean;
  ux_requirements?: string[];
  attempts: number;
  discoveries: string[];
  blockers: string[];
  changed_files: string[];
  review_result?: ReviewResult | null;
};

export type ActiveWork = {
  phase: string;
  agent_id: string;
  task_id?: string | null;
  started_at: string;
};

export type SpecialistAgent = {
  id: string;
  role: string;
  name: string;
  status: string;
  current_task_id?: string | null;
  completed_task_ids: string[];
  last_activity: string;
};

export type MissionNote = {
  message: string;
  task_id?: string | null;
  agent_id?: string | null;
  at: string;
};

export type ChangeRecord = {
  path: string;
  task_id?: string | null;
  detected_at: string;
};

export type ReviewResult = {
  decision: "accepted" | "rejected" | string;
  findings: string | string[];
  reviewer: string;
  at: string;
};

export type TokenUsageRecord = {
  role: string; model: string; input_tokens: number; output_tokens: number;
  total_tokens: number; cached_input_tokens: number; reused_context_tokens: number;
  usage_source: "reported" | "estimated" | string; context_mode?: string;
  sequence?: number; ok?: boolean; duration_seconds?: number;
};
export type QualityBenchmark = {
  quality_score?: number; successful_work_per_1k_tokens?: number;
  actual_tokens: number; baseline_tokens_estimate: number;
  estimated_tokens_saved: number; estimated_savings_percent: number;
  comparison_method: string;
};
export type StopGuidance = {
  status: string; category?: string; title?: string; why: string; preserved: string; recoverable: boolean; next_action: string;
};
export type PreflightCheck = { id: string; status: "ready" | "blocked" | string; title: string; message: string; action?: string; detail?: string };
export type PreflightResult = { ready: boolean; checks: PreflightCheck[]; note?: string };
export type CodexStatus = { connected: boolean; version?: string; category?: string; message?: string };
export type ChatMessage = { id: string; role: "user" | "assistant"; content: string; usage?: TokenUsageRecord };

export type MissionSnapshot = {
  mission: Mission;
  tasks: LoopTask[];
  active_work: ActiveWork | null;
  agents: SpecialistAgent[];
  discoveries: MissionNote[];
  blockers: MissionNote[];
  changes: ChangeRecord[];
  review_results: ReviewResult[];
  ux_reviews: ReviewResult[];
  token_usage?: TokenUsageRecord[];
  quality_benchmark?: QualityBenchmark;
  stop_guidance?: StopGuidance;
};

export type TestResult = { passed: boolean; summary: string };

export type LoopEvent = {
  id: string;
  at: string;
  type: string;
  phase: string;
  status: string;
  task_id?: string | null;
  agent_id?: string | null;
  progress: { completed_tasks: number; total_tasks: number; iteration: number };
  snapshot?: MissionSnapshot;
  test_result?: TestResult;
  review_result?: ReviewResult;
  changed_files?: string[];
  blocker?: MissionNote;
  pr_url?: string;
  duration_seconds?: number;
};

export type FinalCriterion = { task_id: string; criterion: string; met: boolean };

export type FinalOutcome = {
  status: string;
  summary: string;
  original_request: string;
  request_satisfied: boolean;
  completed_task_ids: string[];
  incomplete_task_ids: string[];
  acceptance_criteria: FinalCriterion[];
  changed_files: string[];
  review: ReviewResult | null;
  delivery?: { status?: string; pr_url?: string } | null;
  pr_url?: string | null;
  finished_at: string;
};

export type LoopState = MissionSnapshot & {
  run_id: string;
  started_at: string;
  phase: string;
  status: string;
  terminal_reason: string;
  iteration: number;
  task?: LoopTask | null;
  final_outcome?: FinalOutcome | null;
  events: LoopEvent[];
};

export type BridgeMessage =
  | { type: "event"; event: LoopEvent }
  | { type: "complete"; state: LoopState }
  | { type: "continuous_event"; event: ContinuousEvent }
  | { type: "continuous_complete"; snapshot: ContinuousSnapshot }
  | { type: "continuous_snapshot"; snapshot: ContinuousSnapshot }
  | { type: "planner_response"; request_id: string; ok: true; message: string; usage?: TokenUsageRecord; duration_seconds?: number }
  | { type: "planner_error"; request_id: string; ok?: false; category: string; title: string; message: string; next_action?: string; usage?: TokenUsageRecord }
  | { type: "error"; message: string };
export type ContinuousRunSummary = { run_id: string; status: string; updated_at: string; completed_cycles: number; max_cycles: number; terminal_reason: string };

export type ContinuousPresetId = "quick" | "balanced" | "thorough" | "custom";
export type ContinuousPreset = {
  id: Exclude<ContinuousPresetId, "custom">;
  label: string;
  max_cycles: number;
  max_runtime_seconds: number;
  per_mission_attempts: number;
  guidance: string;
};
export const CONTINUOUS_PRESETS: readonly ContinuousPreset[] = [
  { id: "quick", label: "Quick", max_cycles: 2, max_runtime_seconds: 1800, per_mission_attempts: 2, guidance: "Try this first for a new repository, demo, or quick health pass." },
  { id: "balanced", label: "Balanced", max_cycles: 5, max_runtime_seconds: 7200, per_mission_attempts: 3, guidance: "Recommended for most product work; balances coverage and review size." },
  { id: "thorough", label: "Thorough", max_cycles: 10, max_runtime_seconds: 21600, per_mission_attempts: 5, guidance: "Use with healthy validation and time to review a larger change set." },
] as const;

export type SignalSource = {
  id: string; kind: string; label: string; available: boolean;
  observed_at: string; diagnostic: string;
};
export type SignalObservation = {
  id: string; source_id: string; kind: string; summary: string; observed_at: string;
  evidence: Record<string, unknown>; severity: string; fingerprint: string;
};
export type ImprovementOpportunity = {
  id: string; fingerprint: string; title: string; description: string;
  source_observation_ids: string[]; acceptance_evidence: string[];
  priority: number; confidence: number; created_at: string;
  assigned_specialist: string; status: string;
};
export type ImprovementDecision = {
  action: "improve" | "no_action" | string;
  decided_at: string;
  opportunity_id?: string | null;
  goal?: Record<string, unknown> | null;
  reason_code: string;
  rationale: {
    summary: string; evidence_observation_ids: string[];
    confidence: number; factors: Record<string, unknown>;
  };
};
export type ImprovementCycle = {
  cycle_id: string; observed_at: string; status: string;
  sources: SignalSource[]; observations: SignalObservation[];
  opportunities: ImprovementOpportunity[];
  decision?: ImprovementDecision | null;
  execution?: ({ mission?: LoopState } & Record<string, unknown>) | null;
  evaluation?: Record<string, unknown> | null;
  next_step?: Record<string, unknown> | null;
  diagnostic?: string;
};
export type ContinuousControlEvent = {
  action: string; at: string; actor?: string; opportunity_id?: string;
  max_cycles?: number; max_runtime_seconds?: number; per_mission_attempts?: number;
};
export type ContinuousRun = {
  run_id: string; started_at: string; updated_at: string; status: string;
  preset: ContinuousPresetId; guidance: string;
  max_cycles: number; max_runtime_seconds: number; per_mission_attempts: number;
  cycle_ids: string[]; active_cycle_id?: string | null; completed_cycles: number;
  terminal_reason: string; elapsed_runtime_seconds: number;
  control_events: ContinuousControlEvent[];
  selected_local_sources: string[];
  prepare_pull_request: boolean;
  per_cycle_runtime_seconds: number;
  pause_before_cycle: boolean;
};
export type ContinuousSnapshot = {
  schema_version: 1; mode: "continuous"; run: ContinuousRun; phase: string;
  signal_coverage: SignalSource[]; observations: SignalObservation[];
  ranked_opportunities: ImprovementOpportunity[];
  selection?: ImprovementDecision | null;
  cycle_progress: { completed: number; limit: number; active_cycle_id?: string | null };
  nested_v3_work?: ({ mission?: LoopState } & Record<string, unknown>) | null;
  evaluation?: Record<string, unknown> | null; history: ImprovementCycle[];
  remaining_budget: { cycles: number; runtime_seconds: number; per_mission_attempts: number };
  terminal_reason: string; next_proposal?: Record<string, unknown> | null;
  recoverable: boolean;
  stalled?: boolean; stale_seconds?: number;
  token_usage?: TokenUsageRecord[];
  quality_benchmark?: QualityBenchmark;
  stop_guidance?: StopGuidance;
};
export type ContinuousEvent = {
  type: string; at: string; run: ContinuousRun; cycle?: ImprovementCycle | null;
  remaining_budget: ContinuousSnapshot["remaining_budget"];
};

export type OneTimeLoopRequest = {
  repo: string; mode?: "one_time"; goal: string; max_iterations: number;
  max_runtime_seconds: number; deliver: boolean;
};
export type ContinuousLoopRequest = {
  repo: string; mode: "continuous"; preset: ContinuousPresetId;
  max_cycles?: number; max_runtime_seconds?: number; per_mission_attempts?: number; per_cycle_runtime_seconds?: number;
  selected_local_sources?: string[]; product_direction?: string; prepare_pull_request?: boolean;
  pause_before_cycle?: boolean; run_id?: string;
};
export type ContinuousControl =
  | { control: "pause" | "resume" | "recover_stalled" | "stop_after_cycle" | "end_now"; payload?: Record<string, never> }
  | { control: "override_opportunity"; payload: { opportunity_id: string } }
  | { control: "change_limits"; payload: { max_cycles?: number; max_runtime_seconds?: number; per_mission_attempts?: number; per_cycle_runtime_seconds?: number } };

export async function chooseRepository(): Promise<string | null> {
  const selected = await open({ directory: true, multiple: false, title: "Choose a repository" });
  return typeof selected === "string" ? selected : null;
}

export async function runPreflight(repo: string): Promise<PreflightResult> {
  const response = await invoke<{ type: "preflight"; preflight: PreflightResult }>("preflight", { request: { action: "preflight", repo } });
  return response.preflight;
}

export async function openCodexLogin(): Promise<void> {
  await invoke("open_codex_login");
}

export async function getCodexStatus(): Promise<CodexStatus> {
  const response = await invoke<{ type: "codex_status"; status: CodexStatus }>("codex_status", { request: { action: "codex_status" } });
  return response.status;
}

export async function startPlannerChat(request: { request_id: string; messages: ChatMessage[]; workspace?: string }): Promise<void> {
  await invoke("start_planner_chat", { request });
}

export async function cancelPlannerChat(requestId: string): Promise<void> {
  await invoke("cancel_planner_chat", { requestId });
}

export async function subscribeToLoop(handler: (message: BridgeMessage) => void): Promise<UnlistenFn> {
  return listen<BridgeMessage>("loop-event", (event) => handler(event.payload));
}

export async function startLoop(request: OneTimeLoopRequest | ContinuousLoopRequest): Promise<void> {
  await invoke("start_loop", { request });
}

export async function discoverSignalSources(repo: string): Promise<SignalSource[]> {
  const response = await invoke<{ type: "signal_sources"; sources: SignalSource[] }>("discover_signal_sources", { request: { action: "signal_sources", repo } });
  return response.sources;
}

export async function listContinuousRuns(repo: string): Promise<ContinuousRunSummary[]> {
  const response = await invoke<{ type: "continuous_runs"; runs: ContinuousRunSummary[] }>("list_continuous_runs", { request: { action: "list_runs", repo } });
  return response.runs;
}

export async function controlContinuousRun(
  repo: string, runId: string, control: ContinuousControl,
): Promise<ContinuousSnapshot> {
  const response = await invoke<{ type: "continuous_snapshot"; snapshot: ContinuousSnapshot }>(
    "control_continuous_run",
    { request: { action: "control", repo, run_id: runId, control: control.control, payload: control.payload || {} } },
  );
  return response.snapshot;
}

export async function recoverContinuousRun(repo: string, runId: string): Promise<ContinuousSnapshot> {
  const response = await invoke<{ type: "continuous_snapshot"; snapshot: ContinuousSnapshot }>(
    "recover_continuous_run", { request: { action: "snapshot", repo, run_id: runId } },
  );
  return response.snapshot;
}

export async function openPullRequest(url: string): Promise<void> {
  await openUrl(url);
}
