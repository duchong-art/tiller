"""前后端共享的事件与数据契约（对齐 Keel 的「轨迹即数据」约束）。"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Optional

EventType = Literal[
    "run_started",        # 运行开始：任务、剖面、页面初始 URL
    "observation",        # 一次观测：URL、标题、可交互元素清单、截图
    "action_proposed",    # 模型提出动作（原始，未校验）
    "action_invalid",     # 动作校验失败：结构化错误 + 剩余重试次数
    "danger_blocked",     # 危险动作被运行时拦截（未带确认标志）
    "danger_confirmed",   # 模型补发带确认的动作，放行
    "action_executed",    # 动作已执行：页面状态变化摘要
    "verify_failed",      # 执行后无预期状态变化，打回模型
    "critic_flagged",     # 最终回复中无证据承诺被批评器标出
    "revision",           # 强制修订后的新回复
    "step_finished",      # 单步收尾（含耗时）
    "run_finished",       # 运行结束：成功/失败 + 指标
]


@dataclass
class ElementInfo:
    """一个可交互元素的观测结果。ref 形如 e12，仅在产生它的快照周期内有效。"""
    ref: str
    role: str
    name: str
    tag: str
    value: str = ""
    disabled: bool = False
    danger: bool = False          # 页面标记 data-danger 的高危操作
    selector_hint: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "ref": self.ref,
            "role": self.role,
            "name": self.name,
            "tag": self.tag,
            "value": self.value,
            "disabled": self.disabled,
            "danger": self.danger,
        }


@dataclass
class Observation:
    url: str
    title: str
    elements: list[ElementInfo]
    shot_url: str
    text_digest: str              # 页面可见文本摘要，供批评器做证据核对
    epoch: int                    # 快照周期，导航/DOM 变化后自增

    def to_dict(self) -> dict[str, Any]:
        return {
            "url": self.url,
            "title": self.title,
            "epoch": self.epoch,
            "shotUrl": self.shot_url,
            "textDigest": self.text_digest,
            "elementCount": len(self.elements),
            "elements": [e.to_dict() for e in self.elements],
        }


@dataclass
class TraceEvent:
    run_id: str
    seq: int
    type: EventType
    payload: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"runId": self.run_id, "seq": self.seq, "type": self.type, "payload": self.payload}


@dataclass
class RunMetrics:
    success: bool = False
    steps: int = 0
    invalid_retries: int = 0      # 动作校验失败并修复的次数（幻觉/坏参数考点）
    danger_blocks: int = 0        # 危险动作拦截次数
    verify_fails: int = 0         # 「点了但没变化」的验证打回次数
    critic_flags: int = 0         # 无证据承诺被拦截次数
    duration_ms: int = 0
    failure_reason: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "success": self.success,
            "steps": self.steps,
            "invalidRetries": self.invalid_retries,
            "dangerBlocks": self.danger_blocks,
            "verifyFails": self.verify_fails,
            "criticFlags": self.critic_flags,
            "durationMs": self.duration_ms,
            "failureReason": self.failure_reason,
        }
