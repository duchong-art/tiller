"""动作校验：坏 ref / 臆造 ref / disabled / 非法字段都被抓住并给出结构化错误。"""
import pytest

from app.actions import ActionError, validate_action
from app.types import ElementInfo, Observation


def make_obs(elements: list[ElementInfo] | None = None) -> Observation:
    els = elements if elements is not None else [
        ElementInfo(ref="e0", role="button", name="保存地址", tag="button"),
        ElementInfo(ref="e1", role="input", name="新地址", tag="input"),
        ElementInfo(ref="e2", role="input", name="当前地址", tag="input", disabled=True),
        ElementInfo(ref="e3", role="button", name="关闭工单", tag="button", danger=True),
    ]
    return Observation(url="http://x/demo/customer.html", title="客户", elements=els,
                       shot_url="/api/shots/r/001.png", text_digest="客户 C-77", epoch=3)


def test_unknown_action():
    with pytest.raises(ActionError) as ex:
        validate_action({"action": "hover", "ref": "e0"}, make_obs())
    assert ex.value.code == "unknown_action"
    assert "click" in ex.value.suggestions


def test_hallucinated_ref():
    with pytest.raises(ActionError) as ex:
        validate_action({"action": "click", "ref": "e99"}, make_obs())
    assert ex.value.code == "stale_ref"
    assert ex.value.suggestions  # 必须给可行动候选


def test_disabled_element_blocked():
    with pytest.raises(ActionError) as ex:
        validate_action({"action": "click", "ref": "e2"}, make_obs())
    assert ex.value.code == "disabled"


def test_fill_requires_text():
    with pytest.raises(ActionError) as ex:
        validate_action({"action": "fill", "ref": "e1", "text": ""}, make_obs())
    assert ex.value.code == "missing_field"


def test_goto_path_guard():
    with pytest.raises(ActionError) as ex:
        validate_action({"action": "goto", "path": "https://evil.example/x"}, make_obs())
    assert ex.value.code == "bad_field"
    ok = validate_action({"action": "goto", "path": "/demo/index.html"}, make_obs())
    assert ok["path"] == "/demo/index.html"


def test_click_resolves_target_and_confirm():
    a = validate_action({"action": "click", "ref": "e3"}, make_obs())
    assert a["target"].danger and a["confirm"] is False
    a2 = validate_action({"action": "click", "ref": "e3", "confirm": True}, make_obs())
    assert a2["confirm"] is True


def test_not_a_dict():
    with pytest.raises(ActionError) as ex:
        validate_action('{"action": "click"}', make_obs())
    assert ex.value.code == "not_object"
