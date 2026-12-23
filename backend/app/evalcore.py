"""Keel 评测内核的远程客户端。

Tiller 不自己实现 rubric / 金标 / Kappa —— 那套账由 Keel 统一记。
这里只做三件事：把跑完的轨迹指标推过去打分、取回逐维分数、把金标与校准结果透给前端。
Keel 不在时给出明确的可区分错误，绝不让评测页静默变成半残。
"""
from __future__ import annotations

from typing import Any, Optional

import httpx

from .config import KEEL_EVAL_CORE, SUITE_KEY

STATUS_TIMEOUT = 2.0
PUSH_TIMEOUT = 15.0


class EvalCoreError(Exception):
    """评测内核不可用的统一异常，kind 让上层能分情况降级。"""

    def __init__(self, kind: str, message: str, detail: Any = None) -> None:
        super().__init__(message)
        self.kind = kind          # unreachable | rejected | bad_payload
        self.message = message
        self.detail = detail


def _url(path: str, base: str) -> str:
    return f"{base.rstrip('/')}{path}"


async def _call(method: str, path: str, base: str, timeout: float,
                json_body: Optional[dict[str, Any]] = None) -> Any:
    url = _url(path, base)
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.request(method, url, json=json_body)
    except httpx.HTTPError as ex:
        raise EvalCoreError("unreachable", f"评测内核不可达：{url}（{ex.__class__.__name__}）") from ex

    if resp.status_code >= 400:
        try:
            payload = resp.json()
        except Exception:  # noqa: BLE002
            payload = {"error": resp.text[:200]}
        raise EvalCoreError(
            "rejected",
            str(payload.get("error") or f"评测内核返回 {resp.status_code}"),
            payload.get("errors") or payload.get("hint"),
        )
    try:
        return resp.json()
    except Exception as ex:  # noqa: BLE002
        raise EvalCoreError("bad_payload", "评测内核返回了非 JSON 响应") from ex


async def status(base: str = KEEL_EVAL_CORE) -> dict[str, Any]:
    """探测 Keel 是否在线并暴露 tiller 场景。"""
    data = await _call("GET", "/api/eval-core/status", base, STATUS_TIMEOUT)
    suites = {item["key"]: item for item in data.get("suites", [])}
    mine = suites.get(SUITE_KEY)
    if mine is None:
        raise EvalCoreError("rejected", "Keel 在线但未注册 tiller 场景，请确认 Keel 已更新到支持多场景的版本")
    return {"coreUrl": base, "suite": mine}


async def rubrics(base: str = KEEL_EVAL_CORE) -> list[dict[str, Any]]:
    data = await _call("GET", f"/api/eval-core/rubrics?suite={SUITE_KEY}", base, STATUS_TIMEOUT)
    return data.get("rubrics", [])


def build_results(items: list[dict[str, Any]], titles: dict[str, str]) -> list[dict[str, Any]]:
    """把 Tiller 的评测条目转成内核的 ingest 载荷。

    metrics 直接沿用运行时的 to_dict()，issues 由批评器的 verdicts 映射成带类型的失效，
    这样 Keel 的 issueCount 谓词与失效标签检索对两个场景用的是同一套语义。
    """
    results: list[dict[str, Any]] = []
    for item in items:
        verdicts = item.get("verdicts") or []
        issues = [
            {
                "type": "entity_mismatch" if "实体" in str(v.get("reason", "")) else "unsupported_claim",
                "span": v.get("sentence", ""),
                "label": v.get("reason", ""),
            }
            for v in verdicts
        ]
        results.append({
            "caseId": item["taskId"],
            "title": titles.get(item["taskId"], item["taskId"]),
            "profile": item["profile"],
            "model": item.get("provider", "scripted"),
            "reply": item.get("reply", ""),
            "draft": item.get("reply", ""),
            "metrics": item.get("metrics") or {},
            "issues": issues,
        })
    return results


def build_votes(votes: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for task_id, vote in (votes or {}).items():
        out.append({"caseId": task_id, "vote": vote.get("vote", "S"), "note": vote.get("note", "")})
    return out


async def ingest(results: list[dict[str, Any]], votes: list[dict[str, Any]], label: str,
                 rubric_id: Optional[str] = None, base: str = KEEL_EVAL_CORE) -> dict[str, Any]:
    body: dict[str, Any] = {"suite": SUITE_KEY, "label": label, "results": results, "votes": votes}
    if rubric_id:
        body["rubricId"] = rubric_id
    data = await _call("POST", "/api/eval-core/ingest", base, PUSH_TIMEOUT, body)
    return data.get("batch") or {}


async def put_gold(case_id: str, profile: str, scores: dict[str, int], note: str,
                   base: str = KEEL_EVAL_CORE) -> list[dict[str, Any]]:
    data = await _call("PUT", "/api/eval-core/gold", base, PUSH_TIMEOUT,
                       {"suite": SUITE_KEY, "caseId": case_id, "profile": profile, "scores": scores, "note": note})
    return data.get("gold", [])


async def gold_list(base: str = KEEL_EVAL_CORE) -> list[dict[str, Any]]:
    data = await _call("GET", f"/api/eval-core/gold?suite={SUITE_KEY}", base, STATUS_TIMEOUT)
    return data.get("gold", [])


async def calibrate(batch_id: Optional[str] = None, base: str = KEEL_EVAL_CORE) -> dict[str, Any]:
    body: dict[str, Any] = {"suite": SUITE_KEY}
    if batch_id:
        body["batchId"] = batch_id
    return await _call("POST", "/api/eval-core/calibrate", base, PUSH_TIMEOUT, body)


async def rescore(batch_id: str, rubric_id: str, base: str = KEEL_EVAL_CORE) -> dict[str, Any]:
    return await _call("POST", "/api/eval-core/rescore", base, PUSH_TIMEOUT,
                       {"suite": SUITE_KEY, "batchId": batch_id, "rubricId": rubric_id})
