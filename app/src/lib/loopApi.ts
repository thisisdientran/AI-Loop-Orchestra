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
  | { type: "error"; message: string };

export async function chooseRepository(): Promise<string | null> {
  const selected = await open({ directory: true, multiple: false, title: "Choose a repository" });
  return typeof selected === "string" ? selected : null;
}

export async function subscribeToLoop(handler: (message: BridgeMessage) => void): Promise<UnlistenFn> {
  return listen<BridgeMessage>("loop-event", (event) => handler(event.payload));
}

export async function startLoop(request: {
  repo: string;
  goal: string;
  max_iterations: number;
  max_runtime_seconds: number;
  deliver: boolean;
}): Promise<void> {
  await invoke("start_loop", { request });
}

export async function openPullRequest(url: string): Promise<void> {
  await openUrl(url);
}
