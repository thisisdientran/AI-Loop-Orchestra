import { invoke } from "@tauri-apps/api/core";
import { listen, type UnlistenFn } from "@tauri-apps/api/event";
import { open } from "@tauri-apps/plugin-dialog";
import { openUrl } from "@tauri-apps/plugin-opener";

export type LoopEvent = {
  at?: string;
  phase: string;
  status: string;
  [key: string]: unknown;
};

export type LoopState = {
  run_id: string;
  status: string;
  terminal_reason: string;
  task?: { title?: string; description?: string };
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
