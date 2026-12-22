export interface Task {
  id: string;
  title: string;
  prompt: string;
  start: string;
  assertContains: string[];
  demoSteps: number;
}

export interface Metrics {
  success: boolean;
  steps: number;
  invalidRetries: number;
  dangerBlocks: number;
  verifyFails: number;
  criticFlags: number;
  durationMs: number;
  failureReason: string | null;
}

export interface TraceEvent {
  runId: string;
  seq: number;
  type: string;
  payload: Record<string, unknown>;
}

export interface RunSummary {
  id: string;
  taskId: string;
  profile: string;
  provider: string;
  status: string;
  metrics: Metrics | null;
  createdAt: number;
}

export interface EvalItem {
  taskId: string;
  profile: string;
  runId: string;
  metrics: Metrics;
  assertionOk: boolean;
}

export interface EvalBatch {
  id: string;
  status: string;
  items: EvalItem[];
  votes: Record<string, { vote: string; note: string }>;
}

export type EventType =
  | "run_started" | "observation" | "action_proposed" | "action_invalid"
  | "danger_blocked" | "danger_confirmed" | "action_executed" | "verify_failed"
  | "critic_flagged" | "revision" | "step_finished" | "run_finished";
