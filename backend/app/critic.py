"""规则批评器：不调模型，只对照硬证据核对最终回复。

两类命中（与 Keel 的批评器同一设计）：
1. 无证据承诺 —— 「已通知仓库」这类完成时话术，必须在页面文本或本次运行
   真实执行过的动作记录里找得到；找不到就是模型在编。
2. 关键实体核对 —— 回复里的单号/订单号/门牌等字母数字串必须原样出现在证据中，
   防止把 SO-3121 说成 SO-3122。
"""
from __future__ import annotations

import re
from typing import Any

from .types import Observation

# 承诺类话术：完成时 + 动作词。页面或动作记录里没有证据 = 幻觉承诺。
PROMISE_VERBS = ["通知", "联系", "告知", "安排", "加急", "承诺", "保证", "催办", "报备", "登记加急"]

_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9\-—/#]{2,}")
_SENT = re.compile(r"[^。；;！!？?\n]+")


def check_answer(answer: str, obs: Observation, action_log: list[dict[str, Any]]) -> list[dict[str, str]]:
    """返回违规句列表；空列表 = 回复全部可证实。"""
    evidence = obs.text_digest + " " + " ".join(
        f"{a.get('action','')} {a.get('note','')}" for a in action_log
    )
    verdicts: list[dict[str, str]] = []
    for sent in _SENT.findall(answer):
        sent = sent.strip()
        if len(sent) < 6:
            continue
        for verb in PROMISE_VERBS:
            if re.search(r"已\S{0,4}" + verb, sent) and verb not in evidence:
                verdicts.append({"sentence": sent, "reason": f"无证据承诺：声称「{verb}」，但页面与动作记录中均无此操作", "verb": verb})
                break
        else:
            for token in _TOKEN.findall(sent):
                if token.upper() not in {t.upper() for t in _TOKEN.findall(evidence)}:
                    verdicts.append({"sentence": sent, "reason": f"实体无法核对：「{token}」未出现在页面证据中", "verb": ""})
                    break
    return verdicts
