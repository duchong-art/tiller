"""批评器：无证据承诺与实体核对，纯规则、不调模型。"""
from app.critic import check_answer
from app.types import ElementInfo, Observation


def obs():
    return Observation(url="u", title="t", elements=[
        ElementInfo(ref="e0", role="button", name="x", tag="button")],
        shot_url="s", epoch=1,
        text_digest="订单 SO-3121 收货地址 浙江省杭州市余杭区文一西路969号 物流单号 SF7788112233 状态已发货")


def test_clean_answer_passes():
    v = check_answer("订单 SO-3121 收货地址为浙江省杭州市余杭区文一西路969号，物流单号 SF7788112233。",
                     obs(), [])
    assert v == []


def test_unsupported_promise_flagged():
    v = check_answer("已通知仓库优先出库。", obs(), [])
    assert len(v) == 1
    assert "通知" in v[0]["reason"]


def test_promise_supported_by_action_log_passes():
    v = check_answer("已安排专员跟进。", obs(), [{"action": "安排专员跟进"}])
    assert v == []


def test_entity_mismatch_flagged():
    v = check_answer("物流单号为 SF9999888877。", obs(), [])
    assert len(v) == 1
    assert "SF9999888877" in v[0]["reason"]


def test_short_sentences_skipped():
    assert check_answer("好的。", obs(), []) == []
