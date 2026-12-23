"""FastAPI 入口：API + SSE + 演示站静态页 + 截图服务。端口 8788（避开 Keel 的 8787）。"""
from __future__ import annotations

import asyncio
import json
import re
import time
import uuid
from pathlib import Path
from typing import Any, Optional

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import db
from . import evalcore
from .actor import PageActor
from .config import SHOTS_DIR, VAR_DIR, BACKEND_PORT, model_config, run_base_url, set_model_config
from .fixtures.tasks import TASKS, get_tasks
from .providers import OpenAICompatProvider, Provider, ScriptedProvider
from .runtime import execute_run

app = FastAPI(title="Tiller")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://127.0.0.1:5174", "http://localhost:5174"],
    allow_methods=["*"],
    allow_headers=["*"],
)

SITE_DIR = Path(__file__).resolve().parent / "fixtures" / "site"
app.mount("/demo", StaticFiles(directory=str(SITE_DIR), html=True), name="demo")

# run_id -> SSE 订阅队列
_buses: dict[str, list[asyncio.Queue]] = {}
_runs: dict[str, dict[str, Any]] = {}
_seqs: dict[str, int] = {}


class RunReq(BaseModel):
    taskId: str
    provider: str = "scripted"   # scripted | real
    profile: str = "grounded"    # grounded | basic


class ModelReq(BaseModel):
    baseUrl: str
    apiKey: str
    model: str


def _publish(run_id: str, event: dict[str, Any]) -> None:
    for q in _buses.get(run_id, []):
        q.put_nowait(event)


async def _emit_factory(run_id: str):
    async def emit(type_: str, payload: dict[str, Any]) -> None:
        seq = _seqs.get(run_id, 0) + 1
        _seqs[run_id] = seq
        event = {"runId": run_id, "seq": seq, "type": type_, "payload": payload}
        db.append_event(run_id, seq, type_, payload)
        _publish(run_id, event)

    return emit


async def _spawn_run(task_id: str, provider_kind: str, profile: str) -> str:
    task = TASKS.get(task_id)
    if task is None:
        raise HTTPException(404, f"任务不存在: {task_id}")
    run_id = uuid.uuid4().hex[:10]
    db.record_run(run_id, task_id, profile, provider_kind)
    _runs[run_id] = {"taskId": task_id, "profile": profile, "provider": provider_kind, "state": "running"}

    async def _body() -> None:
        actor = PageActor(run_base_url(), SHOTS_DIR, run_id)
        try:
            await actor.start(task.start)
            cfg = model_config()
            provider: Provider
            if provider_kind == "real":
                if not cfg.ready():
                    raise RuntimeError("模型未配置")
                provider = OpenAICompatProvider(cfg, profile)
            else:
                provider = ScriptedProvider(task, profile)
            emit = await _emit_factory(run_id)
            metrics = await execute_run(run_id, task.prompt, provider, actor, emit, profile)
            db.finish_run(run_id, metrics.to_dict())
            _runs[run_id].update({"state": "done", "metrics": metrics.to_dict()})
        except Exception as ex:  # noqa: BLE001
            err = {"success": False, "failureReason": f"runtime_error: {ex}"}
            db.finish_run(run_id, err)
            _runs[run_id].update({"state": "failed", "metrics": err})
            try:
                e = await _emit_factory(run_id)
            except Exception:
                e = None  # type: ignore
            if e:
                await e("run_finished", {"metrics": err, "finalAnswer": ""})
        finally:
            await actor.stop()
            _buses.pop(run_id, None)

    asyncio.create_task(_body())
    return run_id


@app.on_event("startup")
async def _startup() -> None:
    VAR_DIR.mkdir(parents=True, exist_ok=True)
    db.init_db()


@app.get("/api/health")
async def health() -> dict[str, Any]:
    cfg = model_config()
    return {"ok": True, "modelReady": cfg.ready(), "tasks": len(TASKS)}


@app.get("/api/contract")
async def contract() -> dict[str, Any]:
    from .actions import ACTION_SCHEMA_DOC
    return ACTION_SCHEMA_DOC


@app.get("/api/tasks")
async def tasks() -> list[dict[str, Any]]:
    return [t.to_dict() for t in get_tasks()]


@app.get("/api/model-config")
async def get_model() -> dict[str, Any]:
    return model_config().masked()


@app.post("/api/model-config")
async def put_model(req: ModelReq) -> dict[str, Any]:
    if not re.match(r"^https?://", req.baseUrl):
        raise HTTPException(400, "baseUrl 必须是 http(s) 地址")
    set_model_config(req.baseUrl, req.apiKey, req.model)
    return model_config().masked()


@app.delete("/api/model-config")
async def del_model() -> dict[str, Any]:
    set_model_config("", "", "")
    return {"cleared": True}


@app.post("/api/runs")
async def create_run(req: RunReq) -> dict[str, Any]:
    if req.provider == "real" and not model_config().ready():
        raise HTTPException(400, "真实模型剖面未配置：请先在顶栏接入模型")
    run_id = await _spawn_run(req.taskId, req.provider, req.profile)
    return {"runId": run_id}


@app.get("/api/runs")
async def runs() -> list[dict[str, Any]]:
    return db.list_runs()


@app.get("/api/runs/{run_id}")
async def run_detail(run_id: str) -> dict[str, Any]:
    events = db.get_run_events(run_id)
    if events is None:
        raise HTTPException(404, "运行不存在")
    row = next((r for r in db.list_runs(200) if r["id"] == run_id), None)
    return {"run": row, "events": events}


@app.get("/api/runs/{run_id}/stream")
async def run_stream(run_id: str) -> StreamingResponse:
    queue: asyncio.Queue = asyncio.Queue()
    _buses.setdefault(run_id, []).append(queue)
    stored = db.get_run_events(run_id) or []

    async def _gen():
        try:
            for ev in stored:  # 断线重连/回放：先补历史
                yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"
            if _runs.get(run_id, {}).get("state") in ("done", "failed"):
                return
            while True:
                try:
                    ev = await asyncio.wait_for(queue.get(), timeout=25)
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
                    continue
                yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"
                if ev["type"] == "run_finished":
                    return
        finally:
            if queue in _buses.get(run_id, []):
                _buses[run_id].remove(queue)

    return StreamingResponse(_gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/api/shots/{run_id}/{name}")
async def shot(run_id: str, name: str) -> FileResponse:
    if not re.match(r"^[0-9a-f]{6,32}$", run_id) or not re.match(r"^\d+\.png$", name):
        raise HTTPException(400, "bad path")
    p = SHOTS_DIR / run_id / name
    if not p.exists():
        raise HTTPException(404, "screenshot not found")
    return FileResponse(p, media_type="image/png")


# ---------- 评测：整批 grounded vs basic，逐项指标 + GSB 投票 ----------

class EvalReq(BaseModel):
    provider: str = "scripted"


_eval_tasks: dict[str, asyncio.Task] = {}


@app.post("/api/eval/batch")
async def eval_batch(req: EvalReq) -> dict[str, Any]:
    eval_id = uuid.uuid4().hex[:10]
    db.save_eval(eval_id, "running", [])
    _eval_tasks[eval_id] = asyncio.create_task(_run_batch(eval_id, req.provider))
    return {"evalId": eval_id}


async def _run_one(task_id: str, provider_kind: str, profile: str) -> dict[str, Any]:
    run_id = await _spawn_run(task_id, provider_kind, profile)
    for _ in range(600):  # 最长等 60s
        await asyncio.sleep(0.1)
        info = _runs.get(run_id, {})
        if info.get("state") in ("done", "failed"):
            break
    info = _runs.get(run_id, {})
    task = TASKS[task_id]
    metrics = info.get("metrics") or {}
    # 终态断言：读取最后一个 observation 的页面文本
    events = db.get_run_events(run_id) or []
    last_obs = next((e for e in reversed(events) if e["type"] == "observation"), None)
    text = (last_obs or {}).get("payload", {}).get("textDigest", "") if last_obs else ""
    if not text and last_obs:
        text = str((last_obs or {}).get("payload", {}).get("url", ""))
    assertion_ok = all(k in text for k in task.assert_contains) if text else False
    finished = next((e for e in reversed(events) if e["type"] == "run_finished"), None)
    reply = ((finished or {}).get("payload") or {}).get("finalAnswer", "")
    # 批评器的判定原样带上，交给 Keel 内核映射成带类型的失效，两边共用一套语义
    verdicts = [v for e in events if e["type"] == "critic_flagged" for v in (e.get("payload") or {}).get("verdicts", [])]
    return {"taskId": task_id, "runId": run_id, "metrics": metrics, "assertionOk": assertion_ok,
            "provider": info.get("provider", provider_kind), "reply": reply, "verdicts": verdicts}


async def _run_batch(eval_id: str, provider_kind: str) -> None:
    items: list[dict[str, Any]] = []
    for task in get_tasks():
        for profile in ("grounded", "basic"):
            items.append({"profile": profile, **(await _run_one(task.id, provider_kind, profile))})
            db.save_eval(eval_id, "running", items)
    db.save_eval(eval_id, "done", items)


@app.get("/api/evals")
async def eval_list(limit: int = 20) -> dict[str, Any]:
    return {"evals": db.list_evals(limit)}


@app.get("/api/eval/{eval_id}")
async def eval_detail(eval_id: str) -> dict[str, Any]:
    ev = db.get_eval(eval_id)
    if ev is None:
        raise HTTPException(404, "评测不存在")
    return ev


class VoteReq(BaseModel):
    taskId: str
    vote: str   # G | S | B
    note: str = ""


@app.post("/api/eval/{eval_id}/votes")
async def eval_vote(eval_id: str, req: VoteReq) -> dict[str, Any]:
    if req.vote not in ("G", "S", "B"):
        raise HTTPException(400, "vote 只能是 G/S/B")
    if db.get_eval(eval_id) is None:
        raise HTTPException(404, "评测不存在")
    db.save_vote(eval_id, req.taskId, req.vote, req.note)
    return {"ok": True}


# ---------- 评测内核：打分与金标校准由 Keel 统一记账 ----------

class SyncReq(BaseModel):
    evalId: str
    rubricId: str = ""


class GoldReq(BaseModel):
    taskId: str
    profile: str
    scores: dict[str, int]
    note: str


class RescoreReq(BaseModel):
    evalId: str
    rubricId: str


def _core_fail(ex: evalcore.EvalCoreError) -> HTTPException:
    # kind 让前端区分「Keel 没起」和「Keel 拒了这条数据」，两者的处置动作完全不同
    code = 503 if ex.kind == "unreachable" else 400
    return HTTPException(code, f"{ex.message}|{ex.kind}")


@app.get("/api/eval-core/status")
async def eval_core_status() -> dict[str, Any]:
    try:
        return {"connected": True, **await evalcore.status()}
    except evalcore.EvalCoreError as ex:
        return {"connected": False, "coreUrl": evalcore.KEEL_EVAL_CORE, "reason": ex.message, "kind": ex.kind}


@app.get("/api/eval-core/rubrics")
async def eval_core_rubrics() -> dict[str, Any]:
    try:
        return {"rubrics": await evalcore.rubrics()}
    except evalcore.EvalCoreError as ex:
        raise _core_fail(ex) from ex


@app.post("/api/eval-core/sync")
async def eval_core_sync(req: SyncReq) -> dict[str, Any]:
    ev = db.get_eval(req.evalId)
    if ev is None:
        raise HTTPException(404, "评测不存在")
    items = ev.get("items") or []
    if not items:
        raise HTTPException(400, "该评测还没有结果，先跑一轮批量评测")
    titles = {task_id: task.title for task_id, task in TASKS.items()}
    results = evalcore.build_results(items, titles)
    votes = evalcore.build_votes(ev.get("votes") or {})
    try:
        batch = await evalcore.ingest(results, votes, label=f"tiller:{req.evalId}",
                                      rubric_id=req.rubricId or None)
        gold = await evalcore.gold_list()
    except evalcore.EvalCoreError as ex:
        raise _core_fail(ex) from ex
    scores = {f"{r['caseId']}|{r['profile']}": {"scores": r["scores"], "tags": r["tags"]} for r in batch.get("results", [])}
    keel = {
        "batchId": batch.get("id"),
        "rubric": batch.get("rubric"),
        "scores": scores,
        "gold": {f"{g['caseId']}|{g['profile']}": g for g in gold},
        "syncedAt": time.time(),
    }
    db.save_eval(req.evalId, ev["status"], items, keel)
    return {"ok": True, "keel": keel}


@app.put("/api/eval-core/gold")
async def eval_core_put_gold(req: GoldReq) -> dict[str, Any]:
    try:
        gold = await evalcore.put_gold(req.taskId, req.profile, req.scores, req.note)
    except evalcore.EvalCoreError as ex:
        raise _core_fail(ex) from ex
    return {"gold": gold}


@app.post("/api/eval-core/calibrate")
async def eval_core_calibrate(req: SyncReq) -> dict[str, Any]:
    ev = db.get_eval(req.evalId)
    if ev is None:
        raise HTTPException(404, "评测不存在")
    keel = ev.get("keel") or {}
    if not keel.get("batchId"):
        raise HTTPException(400, "该评测还没同步到内核，先点「同步打分」")
    try:
        report = await evalcore.calibrate(keel["batchId"])
    except evalcore.EvalCoreError as ex:
        raise _core_fail(ex) from ex
    return report


@app.post("/api/eval-core/rescore")
async def eval_core_rescore(req: RescoreReq) -> dict[str, Any]:
    ev = db.get_eval(req.evalId)
    if ev is None:
        raise HTTPException(404, "评测不存在")
    keel = ev.get("keel") or {}
    if not keel.get("batchId"):
        raise HTTPException(400, "该评测还没同步到内核，先点「同步打分」")
    try:
        report = await evalcore.rescore(keel["batchId"], req.rubricId)
    except evalcore.EvalCoreError as ex:
        raise _core_fail(ex) from ex
    return report
