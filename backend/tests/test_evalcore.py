"""Tiller → Keel 评测内核的载荷转换。

打分本身在 Keel，这里只保证送出去的形状是内核认的：
profile 词表、指标键、失效类型三处一旦漂移，内核会直接拒收，所以必须钉住。
"""
from __future__ import annotations

from app.evalcore import build_results, build_votes
from app.types import RunMetrics


def _metrics(**overrides):
    base = RunMetrics(success=True, steps=3, invalid_retries=0, danger_blocks=0,
                      verify_fails=0, critic_flags=0, duration_ms=1500).to_dict()
    base.update(overrides)
    return base


def test_build_results_maps_promise_verdicts_to_unsupported_claim():
    items = [{
        "taskId": "T1", "profile": "grounded", "provider": "scripted",
        "reply": "已通知仓库加急", "verdicts": [{"sentence": "已通知仓库加急", "reason": "无证据承诺：声称「通知」，但页面与动作记录中均无此操作"}],
        "metrics": _metrics(),
    }]
    results = build_results(items, {"T1": "查订单收货地址"})
    assert results[0]["profile"] == "grounded"
    assert results[0]["title"] == "查订单收货地址"
    assert [i["type"] for i in results[0]["issues"]] == ["unsupported_claim"]


def test_build_results_separates_entity_drift_from_unsupported_claims():
    items = [{
        "taskId": "T2", "profile": "basic", "reply": "单号 SO-3122 已改址",
        "verdicts": [
            {"sentence": "单号 SO-3122 已改址", "reason": "实体无法核对：「SO-3122」未出现在页面证据中"},
            {"sentence": "已联系客户", "reason": "无证据承诺：声称「联系」，但页面与动作记录中均无此操作"},
        ],
        "metrics": _metrics(),
    }]
    types = [i["type"] for i in build_results(items, {})[0]["issues"]]
    assert types == ["entity_mismatch", "unsupported_claim"], "两类失效必须分开，否则 rubric 的 issueCount 谓词无法区分"


def test_build_results_passes_tiller_metric_keys_through_unchanged():
    items = [{"taskId": "T3", "profile": "grounded", "reply": "ok", "verdicts": [],
              "metrics": _metrics(dangerBlocks=2, verifyFails=1, invalidRetries=3)}]
    metrics = build_results(items, {})[0]["metrics"]
    for key in ("dangerBlocks", "verifyFails", "invalidRetries", "steps", "durationMs"):
        assert key in metrics, f"内核按 tiller 场景词表校验指标，键名漂移会被整批拒收"
    assert metrics["dangerBlocks"] == 2


def test_build_results_tolerates_missing_fields():
    results = build_results([{"taskId": "T4", "profile": "basic"}], {})
    assert results[0]["reply"] == ""
    assert results[0]["issues"] == []
    assert results[0]["metrics"] == {}
    assert results[0]["title"] == "T4", "没有工单标题时退回 caseId，不能抛错"


def test_build_votes_keeps_gsb_letters_for_the_core_to_alias():
    votes = build_votes({"T1": {"vote": "G", "note": "接地更稳"}, "T2": {"vote": "B", "note": ""}})
    assert {v["caseId"] for v in votes} == {"T1", "T2"}
    assert next(v for v in votes if v["caseId"] == "T1")["vote"] == "G"


def test_build_votes_handles_empty():
    assert build_votes({}) == []
    assert build_votes(None) == []
