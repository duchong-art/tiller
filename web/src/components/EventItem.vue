<script setup lang="ts">
import { computed } from "vue";
import type { TraceEvent } from "../types";

const props = defineProps<{ event: TraceEvent; selected?: boolean }>();
const emit = defineEmits<{ (e: "pick", shotUrl: string): void }>();

type Tone = "gray" | "blue" | "green" | "red" | "orange";

const META: Record<string, { title: string; tone: Tone }> = {
  run_started: { title: "开始运行", tone: "gray" },
  observation: { title: "页面观测", tone: "gray" },
  action_proposed: { title: "模型提案", tone: "blue" },
  action_invalid: { title: "动作被拦下", tone: "orange" },
  danger_blocked: { title: "危险操作拦截", tone: "red" },
  danger_confirmed: { title: "确认后放行", tone: "red" },
  action_executed: { title: "动作执行", tone: "green" },
  verify_failed: { title: "验证未通过", tone: "orange" },
  critic_flagged: { title: "批评器标记", tone: "red" },
  revision: { title: "修订通过", tone: "green" },
  step_finished: { title: "单步结束", tone: "gray" },
  run_finished: { title: "运行结束", tone: "gray" },
};

const meta = computed(() => META[props.event.type] ?? { title: props.event.type, tone: "gray" as Tone });
const p = computed(() => props.event.payload as Record<string, any>);

const shot = computed(() =>
  p.value.shotUrl ?? p.value.summary?.shotUrl ?? "");

const headline = computed(() => {
  switch (props.event.type) {
    case "observation": return `${p.value.url} · ${p.value.elementCount} 个可交互元素 · epoch ${p.value.epoch}`;
    case "action_proposed": return JSON.stringify(p.value.raw);
    case "action_invalid": return p.value.error?.message ?? "";
    case "danger_blocked": return `目标「${p.value.name}」带 danger 标记，未确认不放行`;
    case "danger_confirmed": return `「${p.value.name}」已确认，闸门放行`;
    case "action_executed": return JSON.stringify(p.value.summary) + (p.value.changed ? "（页面已变化）" : "（无变化）");
    case "verify_failed": return `动作 ${p.value.ref} 执行后页面状态无变化`;
    case "critic_flagged": return (p.value.verdicts ?? []).map((v: any) => v.reason).join("；");
    case "revision": return p.value.answer ?? "";
    case "run_finished": return p.value.metrics?.success ? "任务完成" : `失败：${p.value.metrics?.failureReason}`;
    default: return p.value.prompt ?? "";
  }
});

const detail = computed(() => {
  if (props.event.type === "run_finished") return JSON.stringify(p.value.metrics, null, 1);
  if (props.event.type === "observation") return undefined;
  return undefined;
});
</script>

<template>
  <div class="ev" :class="[meta.tone, { selected, clickable: !!shot }]" @click="shot && emit('pick', shot)">
    <span class="seq">{{ event.seq }}</span>
    <span class="tag" :class="meta.tone">{{ meta.title }}</span>
    <span class="body">
      <span class="head mono">{{ headline }}</span>
      <span v-if="event.payload.note" class="note">{{ event.payload.note }}</span>
      <span v-if="event.type === 'action_invalid'" class="sub mono">来源: {{ p.source }} · 建议: {{ (p.error?.suggestions || []).join(' ') }}</span>
      <span v-if="detail" class="sub mono">{{ detail }}</span>
    </span>
  </div>
</template>

<style scoped>
.ev {
  display: flex; gap: 10px; align-items: flex-start;
  padding: 7px 10px; border-radius: 8px; border: 1px solid transparent;
}
.ev.clickable { cursor: pointer; }
.ev:hover { background: #fafbfc; }
.ev.selected { border-color: var(--blue); background: var(--blue-soft); }
.seq { color: var(--muted); font-size: 11px; width: 20px; text-align: right; flex: none; padding-top: 2px; }
.tag { flex: none; padding: 1px 8px; border-radius: 10px; font-size: 12px; font-weight: 600; }
.tag.gray { background: #f0f2f5; color: #667; }
.tag.blue { background: var(--blue-soft); color: var(--blue); }
.tag.green { background: #e9f7ef; color: var(--green); }
.tag.red { background: #fdecec; color: var(--red); }
.tag.orange { background: #fdf3e3; color: var(--orange); }
.body { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.head { word-break: break-all; }
.ev.red .head { color: var(--red); }
.ev.orange .head { color: var(--orange); }
.note { color: #667; font-size: 12px; }
.sub { color: var(--muted); white-space: pre-wrap; }
</style>
