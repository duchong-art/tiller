<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from "vue";
import { api } from "../api";
import type { EvalBatch, EvalItem } from "../types";

const props = defineProps<{ modelReady: boolean }>();

const provider = ref<"scripted" | "real">("scripted");
const batch = ref<EvalBatch | null>(null);
const busy = ref(false);
const error = ref("");
const notes = ref<Record<string, string>>({});
let timer: number | undefined;

const rows = computed(() => {
  const map = new Map<string, { grounded?: EvalItem; basic?: EvalItem }>();
  for (const it of batch.value?.items ?? []) {
    const row = map.get(it.taskId) ?? {};
    row[it.profile as "grounded" | "basic"] = it;
    map.set(it.taskId, row);
  }
  return [...map.entries()];
});

const tally = computed(() => {
  const votes = batch.value?.votes ?? {};
  const t = { G: 0, S: 0, B: 0 };
  for (const v of Object.values(votes)) if (v.vote in t) t[v.vote as keyof typeof t]++;
  return t;
});

async function startBatch() {
  busy.value = true; error.value = ""; batch.value = null;
  try {
    const { evalId } = await api.startEval(provider.value);
    timer = window.setInterval(async () => {
      try {
        const b = await api.getEval(evalId);
        batch.value = b;
        if (b.status === "done") { window.clearInterval(timer); busy.value = false; }
      } catch { /* 服务重启等异常先忽略 */ }
    }, 1000);
  } catch (e) {
    busy.value = false;
    error.value = String((e as Error).message);
  }
}

async function castVote(taskId: string, vote: string) {
  if (!batch.value) return;
  await api.vote(batch.value.id, taskId, vote, notes.value[taskId] ?? "");
  batch.value = await api.getEval(batch.value.id);
}

onBeforeUnmount(() => window.clearInterval(timer));
</script>

<template>
  <div>
    <div class="bar card">
      <div class="seg">
        <button :class="{ on: provider === 'scripted' }" @click="provider = 'scripted'">剧本剖面</button>
        <button :class="{ on: provider === 'real' }" :disabled="!modelReady" @click="provider = 'real'">真实模型</button>
      </div>
      <button class="btn" :disabled="busy" @click="startBatch">{{ busy ? "整批重跑中…" : "一键重跑 grounded vs basic" }}</button>
      <span v-if="batch" class="chip gray">已跑 {{ batch.items.length }} / 8</span>
      <span v-if="batch?.status === 'done'" class="chip">
        人工裁决 G:S:B = {{ tally.G }}:{{ tally.S }}:{{ tally.B }}
      </span>
      <span v-if="error" style="color:var(--red);font-size:12px">{{ error }}</span>
      <span class="muted">GSB = Good / Same / Bad，站在 grounded 一侧裁决</span>
    </div>

    <div v-if="!batch" class="card empty">
      同一批工单，两种提示词策略各跑一遍。grounded 带自查规则（ref 自查、效果核对、证据回复），
      basic 不带——看多付出的步骤、拦截和批评次数都花在哪。
    </div>

    <div v-else class="card">
      <table>
        <thead>
          <tr>
            <th style="width:90px">工单</th>
            <th>grounded（带自查）</th>
            <th>basic（裸提示词）</th>
            <th style="width:230px">GSB 裁决 + 归因</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="[taskId, row] in rows" :key="taskId">
            <td><b class="mono">{{ taskId }}</b></td>
            <td><Cell :item="row.grounded" /></td>
            <td><Cell :item="row.basic" /></td>
            <td v-if="row.grounded && row.basic">
              <div class="votes">
                <button v-for="v in (['G','S','B'] as const)" :key="v" class="btn ghost small"
                        :class="{ win: batch?.votes?.[taskId]?.vote === v }" @click="castVote(taskId, v)">
                  {{ v === 'G' ? 'G grounded' : v === 'S' ? 'S 持平' : 'B basic' }}
                </button>
              </div>
              <input v-model="notes[taskId]" class="note" placeholder="分歧原因，如：basic 的 ref 幻觉靠重试兜住，但多烧 3 步"
                     @change="row.grounded && castVote(taskId, batch?.votes?.[taskId]?.vote || 'S')" />
            </td>
            <td v-else class="muted">等待两侧跑完</td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>

<script lang="ts">
import { defineComponent, h } from "vue";

const Cell = defineComponent({
  props: { item: { type: Object as () => EvalItem | undefined, default: undefined } },
  setup(p) {
    return () => {
      const it = p.item;
      if (!it) return h("span", { class: "muted" }, "运行中…");
      const m = it.metrics || {};
      const chip = (label: string, n: number) =>
        h("span", { class: n > 0 ? "chip orange" : "chip gray" }, `${label} ${n}`);
      return h("div", { class: "cells" }, [
        h("span", { class: it.assertionOk && m.success ? "chip green" : "chip red" },
          m.success ? (it.assertionOk ? "完成" : "完成·断言未过") : `失败(${m.failureReason ?? "?"})`),
        chip("步数", m.steps ?? 0),
        chip("拦修", m.invalidRetries ?? 0),
        chip("危险拦", m.dangerBlocks ?? 0),
        chip("验证打回", m.verifyFails ?? 0),
        chip("批评", m.criticFlags ?? 0),
        h("span", { class: "muted" }, `${((m.durationMs ?? 0) / 1000).toFixed(1)}s`),
      ]);
    };
  },
});
export default { components: { Cell } };
</script>

<style scoped>
.bar { display: flex; gap: 12px; align-items: center; margin-bottom: 14px; }
.empty { color: var(--muted); padding: 40px; text-align: center; }
.cells { display: flex; flex-wrap: wrap; gap: 5px; align-items: center; }
.votes { display: flex; gap: 6px; }
.votes .btn { white-space: nowrap; }
.btn.win { background: var(--blue); color: #fff; border-color: var(--blue); }
.note { width: 100%; margin-top: 6px; padding: 5px 8px; border: 1px solid var(--line); border-radius: 6px; font-size: 12px; }
</style>
