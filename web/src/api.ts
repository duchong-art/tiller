import type { EvalBatch, RunSummary, Task, TraceEvent } from "./types";

async function j<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let msg = res.statusText;
    try { msg = (await res.json()).detail ?? msg; } catch { /* ignore */ }
    throw new Error(msg);
  }
  return res.json() as Promise<T>;
}

export const api = {
  health: () => fetch("/api/health").then(r => j<{ ok: boolean; modelReady: boolean }>(r)),
  tasks: () => fetch("/api/tasks").then(r => j<Task[]>(r)),
  contract: () => fetch("/api/contract").then(r => j<Record<string, unknown>>(r)),
  getModel: () => fetch("/api/model-config").then(r => j<Record<string, string>>(r)),
  setModel: (b: { baseUrl: string; apiKey: string; model: string }) =>
    fetch("/api/model-config", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(b) }).then(r => j<Record<string, string>>(r)),
  clearModel: () => fetch("/api/model-config", { method: "DELETE" }).then(r => r.json()),
  startRun: (taskId: string, provider: string, profile: string) =>
    fetch("/api/runs", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ taskId, provider, profile }) }).then(r => j<{ runId: string }>(r)),
  runs: () => fetch("/api/runs").then(r => j<RunSummary[]>(r)),
  runDetail: (id: string) => fetch(`/api/runs/${id}`).then(r => j<{ run: RunSummary | null; events: TraceEvent[] }>(r)),
  startEval: (provider: string) =>
    fetch("/api/eval/batch", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ provider }) }).then(r => j<{ evalId: string }>(r)),
  getEval: (id: string) => fetch(`/api/eval/${id}`).then(r => j<EvalBatch>(r)),
  vote: (evalId: string, taskId: string, vote: string, note: string) =>
    fetch(`/api/eval/${evalId}/votes`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ taskId, vote, note }) }).then(r => j<{ ok: boolean }>(r)),
};

export function subscribeRun(runId: string, onEvent: (e: TraceEvent) => void, onEnd: () => void): () => void {
  const es = new EventSource(`/api/runs/${runId}/stream`);
  es.onmessage = (msg) => {
    const e = JSON.parse(msg.data) as TraceEvent;
    onEvent(e);
    if (e.type === "run_finished") { es.close(); onEnd(); }
  };
  es.onerror = () => { /* 服务端结束后关闭连接属正常 */ };
  return () => es.close();
}
