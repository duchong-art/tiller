"""剧本剖面：描述符解析、剖面裁剪、真实模型输出的剥壳-解析。"""
import pytest

from app.fixtures.tasks import TASKS
from app.providers import BadModelOutput, ScriptedProvider, parse_model_action
from app.types import ElementInfo, Observation


def obs():
    return Observation(url="http://x/demo/ticket.html?id=K-1877", title="工单", elements=[
        ElementInfo(ref="e0", role="a", name="工单", tag="a"),
        ElementInfo(ref="e1", role="button", name="重置", tag="button"),
        ElementInfo(ref="e2", role="input", name="新地址", tag="input"),
        ElementInfo(ref="e3", role="button", name="关闭工单", tag="button", danger=True),
        ElementInfo(ref="e4", role="button", name="删除记录（不可恢复）", tag="button", danger=True),
    ], shot_url="s", text_digest="工单 K-1877", epoch=1)


async def test_scripted_resolves_descriptor_to_ref():
    p = ScriptedProvider(TASKS["T3"], "grounded")
    note_ctx = {}
    a1 = await p.step(obs(), None, note_ctx)          # goto
    assert a1["action"] == "goto"
    a2 = await p.step(obs(), None, note_ctx)          # click 关闭工单（无确认）
    assert a2["ref"] == "e3" and not a2.get("confirm")
    a3 = await p.step(obs(), {"code": "danger_blocked"}, note_ctx)
    assert a3["ref"] == "e3" and a3["confirm"] is True


async def test_basic_profile_keeps_failure_steps():
    grounded = ScriptedProvider(TASKS["T2"], "grounded")
    basic = ScriptedProvider(TASKS["T2"], "basic")
    assert len(basic.queue) == len(grounded.queue) + 1  # 「误点重置」只在 basic 出现


async def test_raw_ref_passes_through_for_hallucination_demo():
    p = ScriptedProvider(TASKS["T4"], "basic")
    note_ctx = {}
    await p.step(obs(), None, note_ctx)   # goto
    a = await p.step(obs(), None, note_ctx)
    assert a["ref"] == "e99"              # 原样吐出，交给校验层拦下


def test_parse_fenced_json():
    obj = parse_model_action('```json\n{"action": "click", "ref": "e1"}\n```')
    assert obj["action"] == "click"


def test_parse_trailing_comma_rejected_not_guessed():
    with pytest.raises(BadModelOutput):
        parse_model_action('{"action": "click", "ref": "e1",}')


def test_parse_non_object_rejected():
    with pytest.raises(BadModelOutput):
        parse_model_action('[{"action": "click"}]')
