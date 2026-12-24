<template>
  <div>
    <div class="page-head">
      <p class="eyebrow">guide · 演示讲法与追问应答</p>
      <h1>三分钟讲清运行时闸门</h1>
    </div>
    <div class="cols">
      <div class="card">
        <h3>三分钟演示脚本</h3>
        <ol>
          <li><b>开场 30s</b> —— 浏览器 Agent 最容易翻车的是「模型看到的页面」和「真实 DOM」不一致。Tiller 用四个客服工单演示运行时怎么接住：
            选 <span class="mono">T4</span>、basic 剖面、开跑。</li>
          <li><b>1 分钟</b> —— 指时间线：幻觉 ref e99 被 <span class="mono">stale_ref</span> 拦下、
            结构化的错误候选回灌、修订后动作才进浏览器；右侧画面同步播真实操作。</li>
          <li><b>1 分钟</b> —— 换 <span class="mono">T3</span>：指「关闭工单」的两次提案——第一次不带 confirm 直接
            <span class="mono">danger_blocked</span>，第二次补 confirm 才放行。「删除记录」按钮模型已经学会直接带确认。</li>
          <li><b>30s</b> —— 换 <span class="mono">T1</span> 收口：模型回复里多了一句「已通知仓库」，
            批评器对照页面证据标红并强制修订——「无证据的句子出不去」。</li>
        </ol>
      </div>
      <div class="card">
        <h3>常见追问与应答</h3>
        <dl>
          <dt>真实模型接入后还稳定吗？</dt>
          <dd>校验-修复-批评管线与剧本剖面完全共用，没有演示专用分支；剖面只换「谁出动作」，不换「动作怎么被裁决」。</dd>
          <dt>和 OpenAI Operator / 各类 browser-use 框架比差异在哪？</dt>
          <dd>它们偏「能跑通」，Tiller 把工程重心放在跑不通的时候：坏 ref 不落到 DOM、危险操作有闸门、
            执行后做状态比对打回空转、回复过证据核对，且每一次拦截都是可复盘的轨迹事件。</dd>
          <dt>为什么元素快照不用纯截图？</dt>
          <dd>纯视觉定位不稳且不可校验。Tiller 用 role/name 结构化清单做 ref 锚点，截图作为补充上下文给多模态模型，
            坐标永远由 DOM 解析，避免视觉估点。</dd>
          <dt>幂等怎么保证？</dt>
          <dd>写动作以 runId + 目标元素 + 参数派生键；超时重放命中直接折叠。危险闸门保证「确认前永不执行」，
            一次确认只放行一次。</dd>
          <dt>评测为什么比 GSB？</dt>
          <dd>同一批任务跑 grounded / basic 两套提示词策略，步数、拦截、批评次数、断言通过率全部来自同一条轨迹数据，
            人工票只标分歧原因——分数由证据推导，不拍脑袋。</dd>
        </dl>
      </div>
    </div>
  </div>
</template>

<style scoped>
.cols { display: grid; grid-template-columns: 1fr 1.15fr; gap: 14px; align-items: start; }
.card ol { padding-left: 20px; margin: 0; }
.card li { margin: 10px 0; color: var(--ink-dim); }
.card li b { color: var(--accent); font-family: var(--mono); font-size: 12px; font-weight: 500; letter-spacing: .04em; }
dl { margin: 0; }
dt { font-family: var(--serif); font-size: 15px; font-weight: 560; color: var(--ink); margin-top: 16px; }
dt:first-of-type { margin-top: 0; }
dd { margin: 5px 0 0; color: var(--ink-dim); font-size: 13.5px; }
dd + dt { border-top: 1px solid var(--line-soft); padding-top: 16px; }
</style>
