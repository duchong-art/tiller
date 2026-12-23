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
  provider?: string;
  reply?: string;
  verdicts?: { sentence: string; reason: string; verb?: string }[];
}

/** 打分账本在 Keel，Tiller 只缓存内核批次 */
export interface RubricSummary {
  id: string;
  suite: string;
  name: string;
  version: number;
  dimensions: { key: string; label: string }[];
}

export interface KeelSync {
  batchId: string;
  rubric: RubricSummary | null;
  scores: Record<string, { scores: Record<string, number>; tags: string[] }>;
  gold: Record<string, { scores: Record<string, number>; note: string }>;
  syncedAt: number;
}

export interface EvalCoreStatus {
  connected: boolean;
  coreUrl: string;
  reason?: string;
  kind?: string;
  suite?: { key: string; label: string; profiles: string[]; metrics: string[]; active: RubricSummary };
}

export interface RescoreReport {
  rubric: { id: string; name: string; version: number };
  rows: {
    caseId: string;
    profile: string;
    oldScores: Record<string, number>;
    newScores: Record<string, number>;
    changed: boolean;
  }[];
  summary: { total: number; changed: number; improved: number; degraded: number };
}

export interface CalibrationReport {
  batchId: string;
  suite: string;
  rubric: { name: string; version: number } | null;
  pairs: number;
  agreement: number;
  kappa: number;
  dimensions: { key: string; label: string; pairs: number; agreement: number; kappa: number }[];
  disagreements: { caseId: string; profile: string; dimension: string; label: string; machine: number; gold: number }[];
}

export interface EvalBatch {
  id: string;
  status: string;
  createdAt?: number;
  items: EvalItem[];
  keel: KeelSync | null;
  votes: Record<string, { vote: string; note: string }>;
}

/** 历史批次摘要：列表只回这些，整包结果按 id 再取 */
export interface EvalSummary {
  id: string;
  status: string;
  createdAt: number;
  count: number;
  provider: string;
  keelBatchId: string | null;
}

export type EventType =
  | "run_started" | "observation" | "action_proposed" | "action_invalid"
  | "danger_blocked" | "danger_confirmed" | "action_executed" | "verify_failed"
  | "critic_flagged" | "revision" | "step_finished" | "run_finished";
