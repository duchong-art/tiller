# Tiller

**浏览器操作 Agent 工作台** —— Keel 的姊妹篇：把「VLM 驱动浏览器」这件事里最容易翻车的四件事摊开给你看。

不做聊天机器人套壳，不做第 N 个「帮我打开某网站」。Tiller 用四个虚构客服工单当剧本，让 Agent 在真实 Chromium 里操作一个演示中台，演示 GUI Agent 工程里真正的难点：

1. **模型看到的页面 ≠ 真实 DOM** —— 每步先产出 role/name 结构化元素快照（ref 锚点），动作必须引用观测里真实存在的 ref。幻觉 ref、过期 ref、只读控件，全部在校验层拦下，结构化错误回灌模型做有界重试，坏动作永远打不到浏览器。
2. **危险操作不能靠模型自觉** —— 关闭工单、删除记录这类按钮在页面里标 `data-danger`。不带 `confirm` 的高危点击由运行时闸门直接拦截并记入轨迹；确认后的动作一次运行只放行一次。
3. **点了 ≠ 生效** —— 每个动作执行后做前后状态比对（URL + 可见文本 + 输入值），「点了但页面没变化」按无效操作打回重新决策，杜绝空转刷步数。
4. **没有证据的句子出不去** —— 最终回复由规则批评器核对：完成时话术（「已通知仓库」）必须能在页面证据或动作记录里找到；单号/门牌等实体必须原样出现在快照里。命中即强制修订。

评测闭环拆在两处：**运行与轨迹在 Tiller，打分账本在 Keel**。同一批工单跑 grounded / basic 两套提示词策略，轨迹指标（步数、坏动作回灌、危险拦截、空转打回、批评次数）推给 Keel 的评测内核逐维评级，回来还能标金标、算 Cohen's Kappa、按任意 rubric 版本预演改判——Tiller 不另记一套分。

## 快速开始

```bash
npm install                # 根目录：仅 dev 用的 concurrently
npm run setup              # Python venv + 依赖 + Chromium + 前端依赖
npm run dev                # API :8788 + Web :5174（/api 已代理）
```

打开 http://127.0.0.1:5174 ：

- **运行** —— 选工单、选剖面，SSE 实时播轨迹：提案、拦截、修复、危险确认、验证打回、批评、修订，按真实顺序出现；右侧同步播浏览器截图。
- **评测** —— 一键重跑整批 grounded vs basic，左右并排看指标，投 GSB 票并记录归因；连上 Keel 后同一行还会并列内核的逐维分数与失效标签，可就地标金标、跑 Kappa 校准、换 rubric 版本预演。
- **动作契约** —— 七个动作的协议与运行时硬规则。
- **怎么讲** —— 三分钟演示脚本和追问应答。

```bash
npm test                   # pytest 单元测试：校验器 / 批评器 / 剧本剖面 / 运行时主链路 / 内核载荷转换
npm run test:e2e           # 真实 Chromium + FastAPI 端到端冒烟（T3 全流程）
npm run typecheck          # 前端 vue-tsc
npm run build              # 前端构建
```

## 评测内核依赖

**运行页与浏览器运行时完全独立**，不连 Keel 也能跑完整轨迹、看拦截与批评。**评测页的打分、金标、Kappa 需要 Keel 起在 `:8787`**（`backend/app/config.py` 的 `KEEL_EVAL_CORE` 可改）：

```bash
cd ../keel && npm run dev      # 评测内核 :8787
```

Keel 不在时评测页不会静默半残：内核栏直接显示「未连接」并区分两种原因——连不上（`unreachable`，Keel 没起）与被拒收（`rejected`，Keel 版本未注册 `tiller` 场景或载荷不合词表），点「重试连接」即恢复。轨迹与 GSB 票照常存在 Tiller 自己的库里，补连上再点同步即可打分，不丢数据。

## 接真实模型（可选）

顶栏「接入模型」填任意 OpenAI 兼容**多模态**接口的 Base URL、模型名和 API Key（Qwen-VL / GPT-4o / DeepSeek-VL 均可），切到「真实模型」剖面即走同一套内核：截图 + 元素快照进，动作 JSON 出，坏 JSON 先剥壳再解析，解析失败同样回灌重试。配置只活在 `config.py` 的进程内字典里，重启即清，既不写库也不进仓库。未配置时该剖面被服务端直接拒绝，**运行页本身不需要任何外部服务**——只有评测页的打分依赖 Keel（见上节）。

## 架构

```
backend/app/
  runtime.py        主循环：observe → propose → validate → danger gate → act → verify → finish → critique
  actions.py        动作协议、ref 校验、结构化错误（stale_ref / disabled / bad_enum …）
  actor.py          Playwright 适配层：元素快照 + 截图 + 动作落 DOM，ref 在这里映射回真实元素
  critic.py         规则批评器：无证据承诺 + 实体核对（不调模型）
  providers.py      剧本剖面（确定性、失败路径写死）与 OpenAI 兼容 VLM provider
  evalcore.py       Keel 评测内核的远程客户端：载荷转换 + 错误分类（unreachable / rejected / bad_payload）
  fixtures/         四个工单剧本 + 演示中台（四个静态页面，虚构数据）
  db.py             sqlite3：runs / events / evals / votes 持久化，另存一份内核批次缓存（keel 列）
  main.py           FastAPI API + SSE + 演示站静态服务 + 评测内核代理路由
web/src/            Vue 3 + Vite，四个页面，无 UI 框架
```

设计约束：

- **确定性优先** —— 剧本剖面的每条坏棋（幻觉 ref、误点无效按钮、无证据承诺）都是写死的，演示可复现；真实模型剖面走完全相同的校验-拦截-批评管线，没有为演示另开分支。
- **页面即工具** —— 浏览器不是黑盒：观测有结构（role/name/ref），执行有回执（状态比对），失败有语义（结构化错误）。
- **一份轨迹，一处账本** —— 前端展示的每一步就是服务端存下的同一条事件；评测指标由轨迹推导，但**分数只由 Keel 的 rubric 引擎产出**，Tiller 缓存内核批次而不自己算分，两边不会各算一套对不上的账。

## 说明

演示站点的工单、客户、订单号全部为虚构剧本，与任何真实业务无关。

打分口径不在本仓库：rubric 版本、金标集与 Kappa 校准统一由 Keel 的评测内核按 `tiller` 场景记账。Tiller 只保证送出去的载荷符合内核词表（profile 取 `grounded/basic`，指标名与批评器失效类型由 `backend/tests/test_evalcore.py` 钉住），漂移会被内核整批拒收而不是静默错算。
