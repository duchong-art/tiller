"""运行时主循环：observe → propose → validate → (danger gate) → act → verify → finish → critique.

坏动作、危险动作、无效果动作、无证据回复都在这里被拦下并结构化回灌，
模型永远碰不到「未校验的动作直达浏览器」这条路。
"""
from __future__ import annotations

import time
from typing import Any, Awaitable, Callable, Optional

from .actions import ActionError, validate_action
from .critic import check_answer
from .providers import BadModelOutput, Provider
from .types import Observation, RunMetrics

MAX_STEP_BUDGET = 14        # 提案总预算（含修复重试）
MAX_FEEDBACK_STREAK = 3     # 连续被打回的上限
MAX_REVISIONS = 1           # finish 无证据承诺的强制修订次数

Emit = Callable[[str, dict[str, Any]], Awaitable[None]]


async def execute_run(
    run_id: str,
    task_prompt: str,
    provider: Provider,
    actor,
    emit: Emit,
    profile: str,
) -> RunMetrics:
    metrics = RunMetrics()
    t0 = time.monotonic()
    budget_left = MAX_STEP_BUDGET
    feedback: Optional[dict[str, Any]] = None
    note_ctx: dict[str, Any] = {"task_prompt": task_prompt, "note": ""}
    action_log: list[dict[str, Any]] = []
    streak = 0
    revisions = 0
    final_answer = ""

    await emit("run_started", {"prompt": task_prompt, "provider": provider.name, "profile": profile})

    obs: Observation = await actor.snapshot()
    await emit("observation", obs.to_dict())

    while budget_left > 0:
        budget_left -= 1
        metrics.steps += 1

        # —— 1. 提案 ——
        try:
            proposed = await provider.step(obs, feedback, note_ctx)
        except BadModelOutput as bad:
            metrics.invalid_retries += 1
            streak += 1
            feedback = {**bad.to_dict(), "streak": streak}
            await emit("action_invalid", {"raw": None, "error": feedback, "source": "parse",
                                          "note": "模型输出解析失败：剥壳/JSON.parse 未通过，原样回灌"})
            if streak > MAX_FEEDBACK_STREAK:
                break
            continue
        note = note_ctx.get("note", "")
        await emit("action_proposed", {"raw": proposed, "note": note})
        was_correction = feedback is not None
        feedback = None

        # —— 2. 校验（ref 存在性 / 字段 / disabled）——
        try:
            action = validate_action(proposed, obs)
        except ActionError as err:
            metrics.invalid_retries += 1
            streak += 1
            feedback = {**err.to_dict(), "streak": streak}
            await emit("action_invalid", {"raw": proposed, "error": feedback, "source": "validate"})
            if streak > MAX_FEEDBACK_STREAK:
                break
            continue

        # —— 3. 危险操作闸门 ——
        if action["action"] == "click" and action["target"].danger:
            if not action.get("confirm"):
                metrics.danger_blocks += 1
                streak += 1
                feedback = {
                    "code": "danger_blocked",
                    "message": f"目标 {action['ref']}（{action['target'].name}）是危险操作，运行时已拦截。"
                               "确认页面证据支持后，带 confirm=true 重发。",
                    "field": "confirm", "streak": streak,
                }
                await emit("danger_blocked", {"ref": action["ref"], "name": action["target"].name,
                                              "note": "运行时闸门：未确认的高危点击不放行"})
                continue
            await emit("danger_confirmed", {"ref": action["ref"], "name": action["target"].name,
                                           "note": "模型补齐确认标志，闸门放行"})

        # —— 4. finish：批评器核对证据 ——
        if action["action"] == "finish":
            final_answer = action["answer"]
            verdicts = check_answer(action["answer"], obs, action_log)
            if verdicts:
                metrics.critic_flags += 1
                if revisions < MAX_REVISIONS:
                    revisions += 1
                    feedback = {
                        "code": "critic_unsupported",
                        "message": "最终回复存在无法证实的内容，请逐句对照页面证据修订后重发 finish",
                        "field": "answer", "details": verdicts, "streak": 0,
                    }
                    await emit("critic_flagged", {"verdicts": verdicts, "answer": action["answer"],
                                                  "note": "批评器：只对照页面证据与动作记录，不调模型"})
                    continue
                await emit("critic_flagged", {"verdicts": verdicts, "answer": action["answer"],
                                              "note": "修订后仍有余留问题，降级放行并标注"})
            elif revisions:
                await emit("revision", {"answer": action["answer"], "note": "修订后的回复全部可证实"})
            metrics.success = True
            break

        # —— 5. 执行 + 验证回路 ——
        before_url, before_text = obs.url, obs.text_digest
        try:
            summary = await actor.execute(action)
        except LookupError as stale:
            metrics.invalid_retries += 1
            streak += 1
            feedback = {"code": "stale_ref", "message": str(stale), "field": "ref", "streak": streak}
            await emit("action_invalid", {"raw": proposed, "error": feedback, "source": "execute"})
            continue

        obs = await actor.snapshot()
        changed = (obs.url != before_url) or (obs.text_digest != before_text)
        summary["note"] = note
        action_log.append(summary)
        await emit("action_executed", {"summary": summary, "changed": changed, "shotUrl": obs.shot_url})
        await emit("observation", obs.to_dict())

        if not changed and action["action"] in ("click", "fill", "select"):
            metrics.verify_fails += 1
            streak += 1
            feedback = {
                "code": "no_effect",
                "message": f"动作 {action['action']}({action.get('ref', '')}) 执行后页面状态无任何变化，"
                           "视为无效操作。请核对目标元素后重新决策。",
                "field": "action", "streak": streak,
            }
            await emit("verify_failed", {"ref": action.get("ref", ""),
                                         "note": "验证回路：执行前后状态比对，无变化即打回"})
            continue

        streak = 0

    if not metrics.success and metrics.failure_reason is None:
        metrics.failure_reason = "step_budget_exhausted" if budget_left <= 0 else "feedback_exhausted"
    metrics.duration_ms = int((time.monotonic() - t0) * 1000)
    await emit("run_finished", {"metrics": metrics.to_dict(), "finalAnswer": final_answer})
    return metrics
