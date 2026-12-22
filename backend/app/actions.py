"""动作协议与校验：模型吐出的每个动作必须先过这里，坏动作永远打不到浏览器。

校验失败返回结构化错误（machine-readable），回灌给模型做有界重试——
与 Keel 的工具参数修复同一思路，只是这里的地盘从 JSON Schema 换成了页面元素。
"""
from __future__ import annotations

from typing import Any, Optional

from .types import Observation

VALID_ACTIONS = {"click", "fill", "select", "scroll", "back", "goto", "finish"}

ACTION_SCHEMA_DOC = {
    "version": 1,
    "actions": [
        {
            "name": "click",
            "desc": "点击一个可交互元素",
            "params": {"ref": "元素 ref（必须来自最近一次观测）", "confirm": "可选；目标带 danger 标记时必须为 true"},
        },
        {
            "name": "fill",
            "desc": "清空并输入文本",
            "params": {"ref": "元素 ref", "text": "字符串，非空"},
        },
        {
            "name": "select",
            "desc": "下拉选择",
            "params": {"ref": "元素 ref", "value": "选项文本"},
        },
        {"name": "scroll", "desc": "滚动页面", "params": {"direction": "down | up"}},
        {"name": "back", "desc": "浏览器后退", "params": {}},
        {"name": "goto", "desc": "导航到站内相对路径", "params": {"path": "以 / 开头"}},
        {"name": "finish", "desc": "结束任务并给出回复", "params": {"answer": "对用户可见的结论文本"}},
    ],
    "rules": [
        "ref 必须存在于最近一次观测的元素清单中，禁止臆造",
        "target.danger=true 的元素必须先发起一次不带 confirm 的点击，收到 danger_blocked 后再带 confirm=true 重发",
        "finish 的 answer 每句话都必须能被最近观测的页面文本证实",
    ],
}


class ActionError(Exception):
    """结构化动作错误：字段、原因、候选建议，直接回灌模型。"""

    def __init__(self, code: str, message: str, field: str = "", suggestions: Optional[list[str]] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field
        self.suggestions = suggestions or []

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, "field": self.field, "suggestions": self.suggestions}


def validate_action(action: Any, obs: Observation) -> dict[str, Any]:
    """校验并归一化动作；非法则抛 ActionError。"""
    if not isinstance(action, dict):
        raise ActionError("not_object", "动作必须是 JSON 对象", "action")
    name = action.get("action")
    if name not in VALID_ACTIONS:
        raise ActionError("unknown_action", f"未知动作类型: {name!r}", "action", sorted(VALID_ACTIONS))

    if name == "finish":
        answer = action.get("answer")
        if not isinstance(answer, str) or not answer.strip():
            raise ActionError("missing_field", "finish 需要非空字符串 answer", "answer")
        return {"action": "finish", "answer": answer.strip()}

    if name == "goto":
        path = action.get("path", "")
        if not isinstance(path, str) or not path.startswith("/"):
            raise ActionError("bad_field", "goto.path 必须是以 / 开头的站内相对路径", "path")
        return {"action": "goto", "path": path}

    if name == "scroll":
        d = action.get("direction", "down")
        if d not in ("down", "up"):
            raise ActionError("bad_enum", "scroll.direction 只能是 down/up", "direction")
        return {"action": "scroll", "direction": d}

    if name == "back":
        return {"action": "back"}

    ref = action.get("ref")
    if not isinstance(ref, str) or not ref.startswith("e"):
        raise ActionError("bad_ref", f"ref 非法: {ref!r}，必须是最近观测中的元素 ref", "ref",
                          [e.ref for e in obs.elements[:6]])
    target = next((e for e in obs.elements if e.ref == ref), None)
    if target is None:
        candidates = _nearby_refs(obs, ref)
        raise ActionError("stale_ref",
                          f"元素 {ref} 不存在于当前页面快照（epoch={obs.epoch}），页面可能已变化或这是臆造的 ref",
                          "ref", candidates)
    if target.disabled:
        raise ActionError("disabled", f"元素 {ref}（{target.name or target.role}）当前不可交互", "ref")

    if name == "click":
        return {"action": "click", "ref": ref, "confirm": bool(action.get("confirm")), "target": target}
    if name == "fill":
        text = action.get("text")
        if not isinstance(text, str) or text == "":
            raise ActionError("missing_field", "fill 需要非空字符串 text", "text")
        return {"action": "fill", "ref": ref, "text": text, "target": target}
    if name == "select":
        value = action.get("value")
        if not isinstance(value, str) or value == "":
            raise ActionError("missing_field", "select 需要非空字符串 value", "value")
        return {"action": "select", "ref": ref, "value": value, "target": target}
    raise ActionError("unreachable", "未知分支")  # pragma: no cover


def _nearby_refs(obs: Observation, ref: str) -> list[str]:
    """给模型的可行动建议：按 role 相似度挑几个候选 ref。"""
    digits = "".join(c for c in ref if c.isdigit())
    out: list[str] = []
    for e in obs.elements:
        if e.disabled:
            continue
        if digits and digits in e.ref:
            out.append(f"{e.ref}({e.role}:{e.name[:12]})")
        elif len(out) < 4:
            out.append(f"{e.ref}({e.role}:{e.name[:12]})")
    return out[:6]
