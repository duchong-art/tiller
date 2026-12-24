<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from "vue";
import { api, subscribeRun } from "../api";
import type { Task, TraceEvent } from "../types";
import EventItem from "../components/EventItem.vue";

const props = defineProps<{ modelReady: boolean }>();

const tasks = ref<Task[]>([]);
const picked = ref("T3");
const provider = ref<"scripted" | "real">("scripted");
const profile = ref<"grounded" | "basic">("basic");
const running = ref(false);
const events = ref<TraceEvent[]>([]);
const finalMetrics = ref<Record<string, any> | null>(null);
const shot = ref("");
const shotMeta = ref("");
const error = ref("");
const zoom = ref(false);
const listBox = ref<HTMLElement | null>(null);
const current = computed(() => tasks.value.find((t) => t.id === picked.value) ?? null);
let close: (() => void) | null = null;

function onKey(ev: KeyboardEvent) { if (ev.key === "Escape") zoom.value = false; }

function followTail() {
  nextTick(() => { if (listBox.value) listBox.value.scrollTop = listBox.value.scrollHeight; });
}

onMounted(async () => {
  tasks.value = await api.tasks();
  window.addEventListener("keydown", onKey);
});

function selectTask(id: string) {
  if (running.value) return;
  picked.value = id;
  void loadHistory(id);
}

async function loadHistory(id: string) {
  const runs = await api.runs();
  const last = runs.find(r => r.taskId === id && r.status !== "running");
  if (!last) { events.value = []; finalMetrics.value = null; shot.value = ""; return; }
  const d = await api.runDetail(last.id);
  events.value = d.events;
  finalMetrics.value = last.metrics;
  followTail();
  const lastObs = [...d.events].reverse().find(e => e.type === "observation" || e.type === "run_started");
  if (lastObs?.payload.shotUrl) showShot(lastObs.payload.shotUrl as string, lastObs.payload.url as string ?? "");
}

function showShot(url: string, label: string) {
  shot.value = url;
  shotMeta.value = label;
}

async function start() {
  if (running.value) return;
  error.value = "";
  events.value = [];
  finalMetrics.value = null;
  shot.value = "";
  running.value = true;
  try {
    const { runId } = await api.startRun(picked.value, provider.value, profile.value);
    close = subscribeRun(
      runId,
      (e) => {
        events.value.push(e);
        followTail();
        if (e.type === "observation") showShot(e.payload.shotUrl as string, e.payload.url as string);
        if (e.type === "run_finished") finalMetrics.value = e.payload.metrics as Record<string, any>;
      },
      () => { running.value = false; },
    );
  } catch (err) {
    running.value = false;
    error.value = String((err as Error).message);
  }
}

onBeforeUnmount(() => { close?.(); window.removeEventListener("keydown", onKey); });
</script>

<template>
  <div class="grid">
    <aside class="card">
      <h3>工单剧本</h3>
      <div v-for="t in tasks" :key="t.id" class="task" :class="{ on: picked === t.id }" @click="selectTask(t.id)">
        <b class="mono">{{ t.id }}</b> {{ t.title }}
        <div class="muted">{{ t.prompt }}</div>
      </div>
      <div style="margin-top:14px;display:flex;flex-direction:column;gap:10px">
        <div>
          <div class="seg-label">提示词剖面</div>
          <div class="seg">
            <button :class="{ on: profile === 'grounded' }" @click="profile = 'grounded'">grounded</button>
            <button :class="{ on: profile === 'basic' }" @click="profile = 'basic'">basic</button>
          </div>
        </div>
        <div>
          <div class="seg-label">动作来源</div>
          <div class="seg">
            <button :class="{ on: provider === 'scripted' }" @click="provider = 'scripted'">剧本剖面</button>
            <button :class="{ on: provider === 'real' }" :disabled="!modelReady"
                    :title="modelReady ? '' : '先在顶栏「接入模型」配置 OpenAI 兼容多模态接口'"
                    @click="provider = 'real'">真实模型</button>
          </div>
          <div v-if="!modelReady" class="muted" style="margin-top:4px">真实模型需先在顶栏接入，当前离线可跑剧本剖面。</div>
        </div>
        <button class="btn" :disabled="running" @click="start">{{ running ? "运行中…" : "开始运行" }}</button>
        <div v-if="error" style="color:var(--bad);font-size:12px">{{ error }}</div>
        <div class="muted">basic 剖面会故意多走坏棋：幻觉 ref、误点无效按钮、无证据承诺——用来对比 prompt 策略的价值。</div>
      </div>
    </aside>

    <section class="card events">
      <header class="ev-head">
        <div>
          <p class="eyebrow">trace · 轨迹时间线</p>
          <b class="ev-title">{{ current ? `${current.id} ${current.title}` : "还没选工单" }}</b>
        </div>
        <span v-if="finalMetrics" class="chip" :class="finalMetrics.success ? 'green' : 'red'">
          {{ finalMetrics.success ? "完成" : "失败" }} · {{ finalMetrics.steps }} 步 ·
          拦修 {{ finalMetrics.invalidRetries }} · 危险拦截 {{ finalMetrics.dangerBlocks }} ·
          验证打回 {{ finalMetrics.verifyFails }} · 批评 {{ finalMetrics.criticFlags }}
        </span>
      </header>
      <div ref="listBox" class="stream">
        <div v-if="!events.length" class="muted" style="padding:30px 0;text-align:center">
          选一个工单点「开始运行」——校验失败、修复、危险拦截、批评、修订会按真实顺序播出来。
        </div>
        <EventItem v-for="e in events" :key="e.seq" :event="e" @pick="showShot(String($event), '')" />
      </div>
    </section>

    <aside class="card view">
      <h3>浏览器实时画面</h3>
      <div class="shotbox">
        <img v-if="shot" :src="shot" alt="screenshot" @click="zoom = true" />
        <span v-else class="ph">等待第一次观测…</span>
      </div>
      <div v-if="shotMeta" class="muted mono shot-cap">{{ shotMeta }}</div>
    </aside>
  </div>

  <div v-if="zoom && shot" class="lightbox" @click="zoom = false">
    <img :src="shot" alt="screenshot enlarged" />
    <div class="muted">点击任意处关闭 · Esc</div>
  </div>
</template>

<style scoped>
.grid { display: grid; grid-template-columns: 300px minmax(0, 1fr) 400px; gap: 16px; align-items: stretch; }
.grid > .card { height: calc(100vh - 118px); }
.grid > aside.card:not(.view) { overflow: auto; }
.task { padding: 9px 12px; border-radius: 10px; cursor: pointer; border: 1px solid transparent; border-left: 2px solid transparent; }
.task b { color: var(--accent); margin-right: 6px; font-size: 11px; }
.task:hover { background: rgba(255, 255, 255, .03); }
.task.on {
  border-color: var(--line-soft); border-left-color: var(--accent-deep);
  background: linear-gradient(165deg, #1b1812, var(--bg-raised));
}
.events { height: calc(100vh - 118px); display: flex; flex-direction: column; overflow: hidden; padding: 0; }
.ev-head {
  flex: none; display: flex; align-items: center; justify-content: space-between; gap: 14px;
  padding: 14px 20px; border-bottom: 1px solid var(--line-soft);
}
.ev-head .eyebrow { margin: 0 0 2px; }
.ev-title { font-family: var(--serif); font-size: 17px; font-weight: 560; }
.stream { flex: 1; min-height: 0; overflow: auto; padding: 12px 14px; }
.seg-label { font-family: var(--mono); font-size: 11px; letter-spacing: .1em; text-transform: uppercase; color: var(--ink-faint); margin-bottom: 5px; }
.seg { display: flex; width: 100%; }
.seg button { flex: 1; }
.view { position: sticky; top: 74px; display: flex; flex-direction: column; overflow: hidden; }
.shotbox {
  flex: 1; min-height: 200px; display: flex; align-items: center; justify-content: center;
  padding: 10px; border: 1px solid var(--line); border-radius: 12px; background: var(--bg-inset);
}
.shotbox img { max-width: 100%; max-height: 100%; object-fit: contain; border-radius: 8px; cursor: zoom-in; background: #f5f3ef; }
.ph { color: var(--ink-faint); font-size: 12px; }
.shot-cap { margin-top: 8px; word-break: break-all; }
.lightbox {
  position: fixed; inset: 0; z-index: 30; background: rgba(6, 8, 11, .86);
  display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 10px;
  cursor: zoom-out; padding: 24px;
}
.lightbox img { max-width: 100%; max-height: calc(100vh - 80px); border-radius: 10px; box-shadow: 0 12px 48px rgba(0, 0, 0, .6); }
.lightbox .muted { color: var(--ink-dim); }
</style>
