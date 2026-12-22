"""两类模型，同一条管线：

- ScriptedProvider：确定性剧本，失败路径写死，演示不依赖任何外部服务；
- OpenAICompatProvider：任意 OpenAI 兼容 VLM（DeepSeek-VL / Qwen-VL / GPT-4o），
  吐 Markdown 围栏、坏 JSON、幻觉 ref 都会被同一套校验-修复回路接住。
"""
from __future__ import annotations

import base64
import json
import re
from pathlib import Path
from typing import Any, Optional

from .config import ModelConfig
from .fixtures.tasks import Step, Task
from .types import Observation


class Provider:
    """契约：step() 返回模型的原始动作提案（可能是坏的，由运行时校验）。
    feedback 非空表示上一步被打回，下一个返回值应是修正。"""

    name = "provider"

    async def step(self, obs: Observation, feedback: Optional[dict[str, Any]], note_ctx: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError


def _match_target(obs: Observation, desc: dict[str, Any]):
    for e in obs.elements:
        if desc.get("name") and desc["name"] in e.name:
            return e
    return None


class ScriptedProvider(Provider):
    """按剧本顺序出牌；target 描述符在每步用当前快照解析成真实 ref。"""

    def __init__(self, task: Task, profile: str):
        self.task = task
        self.profile = profile  # grounded | basic
        self.queue: list[Step] = [
            s for s in task.steps if profile == "basic" or not s.basic_only
        ]
        self.cursor = 0

    @property
    def name(self) -> str:  # type: ignore[override]
        return f"scripted-{self.profile}"

    def current_note(self) -> str:
        if self.cursor < len(self.queue):
            return self.queue[self.cursor].note
        return ""

    async def step(self, obs: Observation, feedback: Optional[dict[str, Any]], note_ctx: dict[str, Any]) -> dict[str, Any]:
        if self.cursor >= len(self.queue):
            return {"action": "finish", "answer": "剧本已耗尽"}
        step = self.queue[self.cursor]
        self.cursor += 1
        note_ctx["note"] = step.note
        action = dict(step.action)
        if "raw_ref" in action:
            action["ref"] = action.pop("raw_ref")  # 剧本故意写死的幻觉 ref，原样交给校验层
        target = action.pop("target", None)
        if target and "raw_ref" not in action:
            el = _match_target(obs, target)
            if el is None:
                # 剧本兜底：描述符失配时给出一个明显坏 ref，让校验器接管（不应发生）
                action["ref"] = "e999"
            else:
                action["ref"] = el.ref
                if target.get("confirm"):
                    action["confirm"] = True
        return action


class OpenAICompatProvider(Provider):
    """OpenAI 兼容 chat/completions + 截图的多模态调用。

    与 Keel 的工具参数修复同源：模型输出先剥 Markdown 围栏，再 JSON.parse；
    解析失败不猜，把结构化错误作为消息回灌，有界重试。
    """

    SYSTEM_BASE = (
        "你是浏览器操作 Agent。每一步基于「最近观测」提出一个动作，只输出一个 JSON 对象，"
        "不要输出其他文字。动作协议: "
        '{action: click|fill|select|scroll|back|goto|finish, ref: 元素ref, text/value/path/direction: ..., '
        'confirm: 对 danger 元素操作时必须为 true, answer: finish 时的回复}。'
        'ref 只能取自最近观测，禁止臆造。'
    )
    GROUNDED_EXTRA = (
        "额外规则：1) 发起前自查 ref 是否存在且未 disabled；"
        "2) 每次点击后核对页面是否出现预期变化，没有就换一个动作；"
        "3) finish 的每句话都必须能在最近观测的页面文本中找到证据，禁止承诺未发生的事。"
    )

    def __init__(self, cfg: ModelConfig, profile: str):
        self.cfg = cfg
        self.profile = profile
        self.messages: list[dict[str, Any]] = []
        self._started = False

    @property
    def name(self) -> str:  # type: ignore[override]
        return f"openai-{self.profile}"

    def _system(self) -> str:
        return self.SYSTEM_BASE + (self.GROUNDED_EXTRA if self.profile == "grounded" else "")

    def _obs_text(self, obs: Observation) -> str:
        lines = [f"URL: {obs.url}", f"标题: {obs.title}", "可交互元素:"]
        for e in obs.elements:
            flags = []
            if e.disabled:
                flags.append("disabled")
            if e.danger:
                flags.append("danger")
            lines.append(f"  {e.ref} [{e.role}] {e.name or '-'} {' '.join(flags)} 值={e.value[:40]}")
        lines.append(f"页面文本: {obs.text_digest[:1200]}")
        return "\n".join(lines)

    async def step(self, obs: Observation, feedback: Optional[dict[str, Any]], note_ctx: dict[str, Any]) -> dict[str, Any]:
        import httpx

        shot_b64 = ""
        local = _local_shot(obs.shot_url)
        if local is not None:
            shot_b64 = base64.b64encode(local.read_bytes()).decode()

        user_content: list[dict[str, Any]] = [{"type": "text", "text": self._obs_text(obs)}]
        if shot_b64:
            user_content.append({"type": "image_url",
                                 "image_url": {"url": f"data:image/png;base64,{shot_b64}"}})

        if not self._started:
            self.messages.append({"role": "system", "content": self._system()})
            self.messages.append({"role": "user", "content": note_ctx.get("task_prompt", obs.url)})
            self._started = True

        if feedback:
            self.messages.append({"role": "user", "content": "上一步动作被运行时拒绝：" +
                                  json.dumps(feedback, ensure_ascii=False) + "。请给出修正动作。"})
        self.messages.append({"role": "user", "content": "最新观测：\n" + self._obs_text(obs)})

        async with httpx.AsyncClient(timeout=60) as client:
            resp = await client.post(
                self.cfg.base_url.rstrip("/") + "/chat/completions",
                headers={"Authorization": f"Bearer {self.cfg.api_key}"},
                json={"model": self.cfg.model, "messages": self.messages, "temperature": 0},
            )
            resp.raise_for_status()
            content = resp.json()["choices"][0]["message"]["content"]

        self.messages.append({"role": "assistant", "content": content})
        note_ctx["note"] = "真实模型输出"
        return parse_model_action(content)


_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.MULTILINE)


def parse_model_action(raw: str) -> dict[str, Any]:
    """剥壳 → 解析。坏 JSON 在这里就转成结构化错误，绝不带着猜测执行。"""
    stripped = _FENCE.sub("", raw.strip()).strip()
    try:
        obj = json.loads(stripped)
    except json.JSONDecodeError as ex:
        raise BadModelOutput(f"模型输出不是合法 JSON: {ex.msg}", str(ex.pos) if ex.pos is not None else "") from ex
    if not isinstance(obj, dict):
        raise BadModelOutput("模型输出不是 JSON 对象", "")
    return obj


class BadModelOutput(Exception):
    def __init__(self, message: str, where: str):
        super().__init__(message)
        self.message = message
        self.where = where

    def to_dict(self) -> dict[str, Any]:
        return {"code": "bad_json", "message": self.message, "field": self.where}


def _local_shot(shot_url: str) -> Optional[Path]:
    m = re.match(r"^/api/shots/([\w-]+)/(f?\d+\.png)$", shot_url)
    if not m:
        return None
    from .config import SHOTS_DIR
    p = SHOTS_DIR / m.group(1) / m.group(2)
    return p if p.exists() else None
