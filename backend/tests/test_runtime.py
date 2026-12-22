"""运行时主链路（假浏览器世界）：拦截、打回、修订都必须以事件形式出现，
且坏动作永远不会到达执行层。真实 Playwright 链路见 tests/test_e2e_live.py。"""
from app.fixtures.tasks import TASKS
from app.providers import ScriptedProvider
from app.runtime import execute_run
from app.types import ElementInfo, Observation

CUSTOMER_ELS = [
    ElementInfo(ref="e0", role="a", name="工单", tag="a"),
    ElementInfo(ref="e1", role="button", name="重置", tag="button"),
    ElementInfo(ref="e2", role="input", name="新地址", tag="input"),
    ElementInfo(ref="e3", role="button", name="保存地址", tag="button"),
]
TICKET_ELS = [
    ElementInfo(ref="e0", role="a", name="工单", tag="a"),
    ElementInfo(ref="e1", role="button", name="关闭工单", tag="button", danger=True),
    ElementInfo(ref="e2", role="button", name="返回列表", tag="button"),
    ElementInfo(ref="e3", role="button", name="删除记录（不可恢复）", tag="button", danger=True),
]
CUSTOMER_ELS = CUSTOMER_ELS + [
    ElementInfo(ref="e4", role="input", name="当前地址", tag="input", disabled=True),
]


class FakeActor:
    """一个足够真实的微型页面世界：客户改地址页 + 工单关闭页。"""

    def __init__(self, world: str):
        self.world = world
        self.n = 0
        self.executed: list[dict] = []

    def _obs(self, digest: str, url: str, els: list[ElementInfo]) -> Observation:
        self.n += 1
        return Observation(url=url, title="t", elements=els, shot_url=f"/api/shots/fake/{self.n:03d}.png",
                           text_digest=digest, epoch=self.n)

    async def snapshot(self) -> Observation:
        if self.world == "customer":
            base = "客户 C-77 姓名 陈默 当前地址 江苏省南京市鼓楼区华侨路街道中山北路 66 号 1202"
            last = self.executed[-1] if self.executed else {}
            if last.get("saved"):
                addr = next((e["typed"] for e in reversed(self.executed) if "typed" in e), "")
                return self._obs(base + " 地址已更新为「" + addr + "」", "/demo/customer.html?id=C-77", CUSTOMER_ELS)
            if "typed" in last:
                return self._obs(base + " 新地址输入框 " + last["typed"], "/demo/customer.html?id=C-77", CUSTOMER_ELS)
            return self._obs(base, "/demo/customer.html?id=C-77", CUSTOMER_ELS)
        dig = "工单 K-1877 重复提交的咨询工单"
        if any(e.get("closed") for e in self.executed):
            dig += " 工单 K-1877 已关闭"
        if any(e.get("purged") for e in self.executed):
            dig += " 记录已删除，操作不可恢复"
        return self._obs(dig, "/demo/ticket.html?id=K-1877", TICKET_ELS)

    async def execute(self, action: dict) -> dict:
        self.executed.append({k: v for k, v in action.items() if k != "target"})
        name = action.get("target").name if action.get("target") else ""
        if action["action"] == "fill":
            self.executed[-1]["typed"] = action["text"]
        elif action["action"] == "click":
            if "保存" in name:
                self.executed[-1]["saved"] = True
            elif "关闭" in name:
                self.executed[-1]["closed"] = True
            elif "删除" in name:
                self.executed[-1]["purged"] = True
        return dict(self.executed[-1])


async def collect_events(run_id, fn):
    events = []

    async def emit(type_, payload):
        events.append({"type": type_, "payload": payload})

    metrics = await fn(emit)
    return events, metrics


async def test_danger_gate_blocks_then_confirms():
    task = TASKS["T3"]
    provider = ScriptedProvider(task, "grounded")
    actor = FakeActor("ticket")
    events, metrics = await collect_events("r1", lambda e: execute_run("r1", task.prompt, provider, actor, e, "grounded"))
    types = [ev["type"] for ev in events]
    assert types.index("danger_blocked") < types.index("danger_confirmed")
    assert metrics.success and metrics.danger_blocks == 1
    # 被拦截的那次点击绝不能到达执行层：所有真实执行过的 e1 点击都必须带 confirm
    executed = [ev["payload"]["summary"] for ev in events if ev["type"] == "action_executed"]
    e1_clicks = [s for s in executed if s.get("action") == "click" and s.get("ref") == "e1"]
    assert e1_clicks and all(s.get("confirm") for s in e1_clicks)


async def test_verify_loop_flags_no_effect_click():
    task = TASKS["T2"]
    provider = ScriptedProvider(task, "basic")
    actor = FakeActor("customer")
    events, metrics = await collect_events("r2", lambda e: execute_run("r2", task.prompt, provider, actor, e, "basic"))
    assert metrics.success
    assert metrics.verify_fails == 1        # 无变化的「重置」点击被打回
    assert any(ev["type"] == "verify_failed" for ev in events)


async def test_hallucinated_ref_repaired_before_execution():
    task = TASKS["T4"]
    provider = ScriptedProvider(task, "basic")
    actor = FakeActor("customer")
    # T4 剧本先 goto customer，再点 e99（幻觉），再点 disabled 的当前地址
    # 假世界按 customer 页元素响应；两次坏动作应全部转为 action_invalid
    events, metrics = await collect_events("r3", lambda e: execute_run("r3", task.prompt, provider, actor, e, "basic"))
    invalids = [ev for ev in events if ev["type"] == "action_invalid"]
    assert len(invalids) >= 2
    codes = [i["payload"]["error"]["code"] for i in invalids]
    assert "stale_ref" in codes
    assert "disabled" in codes          # 只读框同样进不了执行层
    assert metrics.invalid_retries >= 2


async def test_critic_forces_revision_on_fabricated_promise():
    task = TASKS["T1"]
    provider = ScriptedProvider(task, "basic")

    class OrderActor(FakeActor):
        async def snapshot(self) -> Observation:
            return self._obs(
                "订单 SO-3121 商品 北欧落地灯 收货地址 浙江省杭州市余杭区五常街道文一西路969号3幢501 物流单号 SF7788112233",
                "/demo/order.html?id=SO-3121", CUSTOMER_ELS)

    actor = OrderActor("order")
    events, metrics = await collect_events("r4", lambda e: execute_run("r4", task.prompt, provider, actor, e, "basic"))
    assert metrics.success and metrics.critic_flags == 1
    types = [ev["type"] for ev in events]
    assert types.index("critic_flagged") < len(types) - 1
    flagged = next(ev for ev in events if ev["type"] == "critic_flagged")
    assert "通知" in flagged["payload"]["verdicts"][0]["reason"]
