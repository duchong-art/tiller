<script setup lang="ts">
import { onMounted, ref } from "vue";
import { api } from "../api";

const doc = ref<Record<string, any> | null>(null);
onMounted(async () => { doc.value = await api.contract(); });
</script>

<template>
  <div>
    <div class="page-head">
      <p class="eyebrow">contract · 动作协议与运行时闸门</p>
      <h1>模型能做什么，运行时拦什么</h1>
    </div>
    <div v-if="doc" class="cols">
      <div class="card">
        <h3>动作协议（模型每步只能输出其中之一）</h3>
        <table>
          <thead><tr><th>动作</th><th>说明</th><th>参数</th></tr></thead>
          <tbody>
            <tr v-for="a in doc.actions" :key="a.name">
              <td class="mono"><b>{{ a.name }}</b></td>
              <td>{{ a.desc }}</td>
              <td class="mono muted" style="font-size:11px;line-height:1.8">
                <div v-for="(v, k) in a.params" :key="k"><b>{{ k }}</b> — {{ v }}</div>
                <div v-if="!Object.keys(a.params).length">—</div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <div class="card">
        <h3>运行时硬规则（不靠模型自觉）</h3>
        <ul>
          <li v-for="(r, i) in doc.rules" :key="i">{{ r }}</li>
        </ul>
        <h3 class="blk">为什么浏览器 Agent 更需要闸门</h3>
        <p class="muted">页面是不可信输入：模型看的是截图和元素快照，天然会产生幻觉 ref、过期 ref、
          误点只读控件。Tiller 把「动作能不能进浏览器」的裁决权收在运行时手里——
          校验失败的坏动作以结构化错误回灌模型做有界重试，永远不落到 DOM 上执行；
          删除、关闭这类标了 <span class="mono">data-danger</span> 的操作必须显式 confirm，
          拦截记录本身就是可复盘的轨迹事件。</p>
        <p class="muted">演示站的全部数据均为虚构剧本，与任何真实业务无关。</p>
      </div>
    </div>
    <div v-else class="card">
      <p class="muted">正在读取动作契约…</p>
    </div>
  </div>
</template>

<style scoped>
.cols { display: grid; grid-template-columns: 1.2fr 1fr; gap: 14px; align-items: start; }
.card h3.blk { margin-top: 20px; padding-top: 16px; border-top: 1px solid var(--line-soft); font-family: var(--serif); font-size: 16px; font-weight: 560; }
ul { padding-left: 0; margin: 0; list-style: none; }
li { position: relative; margin: 9px 0; padding-left: 18px; color: var(--ink-dim); font-size: 13.5px; }
li::before { content: "—"; position: absolute; left: 0; color: var(--accent-deep); font-family: var(--mono); }
li b, td b { color: var(--ink); }
</style>
