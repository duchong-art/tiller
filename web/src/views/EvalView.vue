<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from "vue";
import { api } from "../api";
import type { CalibrationReport, EvalBatch, EvalCoreStatus, EvalItem, EvalSummary, KeelSync, RescoreReport, RubricSummary } from "../types";

const props = defineProps<{ modelReady: boolean }>();

const provider = ref<"scripted" | "real">("scripted");
const batch = ref<EvalBatch | null>(null);
const busy = ref(false);
const error = ref("");
const notes = ref<Record<string, string>>({});
let timer: number | undefined;

const core = ref<EvalCoreStatus | null>(null);
const rubrics = ref<RubricSummary[]>([]);
const pickedRubric = ref("");
const syncing = ref(false);
const coreMsg = ref("");
const calib = ref<CalibrationReport | null>(null);
const preview = ref<RescoreReport | null>(null);
const goldFor = ref<{ taskId: string; profile: string } | null>(null);
const goldScores = ref<Record<string, number>>({});
const goldNote = ref("");

const history = ref<EvalSummary[]>([]);
const titles = ref<Record<string, string>>({});

/** 内核账本里的 caseId 就是工单编号，页面上只给编号读的人对不上是哪件事 */
function nameOf(taskId: string) {
  return (titles.value[taskId] ?? "").split("（")[0].trim();
}
function labelOf(taskId: string) {
  const name = nameOf(taskId);
  return name ? `${taskId} ${name}` : taskId;
}

async function loadTitles() {
  try {
    const tasks = await api.tasks();
    titles.value = Object.fromEntries(tasks.map((t) => [t.id, t.title]));
  } catch {
    /* 标题拉不到就退回编号显示 */
  }
}

async function loadHistory() {
  try {
    history.value = (await api.listEvals()).evals;
  } catch {
    /* 历史拉不到不影响当前这一批 */
  }
}

/** 翻旧批次：整包结果按 id 取，内核数据跟着 keel 列一起回来 */
async function openEval(id: string) {
  if (!id || busy.value) return;
  calib.value = null;
  preview.value = null;
  goldFor.value = null;
  coreMsg.value = "";
  try {
    batch.value = await api.getEval(id);
  } catch (e) {
    error.value = String((e as Error).message);
  }
}

function stamp(seconds: number) {
  return new Date(seconds * 1000).toLocaleString("zh-CN", { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" });
}

const dims = computed(() => batch.value?.keel?.rubric?.dimensions ?? []);
const connected = computed(() => core.value?.connected === true);

const rows = computed(() => {
  const map = new Map<string, Record<string, EvalItem>>();
  for (const it of batch.value?.items ?? []) {
    const row = map.get(it.taskId) ?? {};
    row[it.profile] = it;
    map.set(it.taskId, row);
  }
  const keel = batch.value?.keel;
  return [...map.entries()].map(([taskId, row]) => ({
    taskId,
    cells: (["grounded", "basic"] as const).map(profile => {
      const key = `${taskId}|${profile}`;
      return { profile, item: row[profile], score: keel?.scores[key] ?? null, gold: keel?.gold[key] ?? null };
    }),
    ready: !!row.grounded && !!row.basic,
  }));
});

const tally = computed(() => {
  const votes = batch.value?.votes ?? {};
  const t = { G: 0, S: 0, B: 0 };
  for (const v of Object.values(votes)) if (v.vote in t) t[v.vote as keyof typeof t]++;
  return t;
});

/** 自动裁决：成功且断言通过的前提下，比「代价分 = 步数 + 各类拦截/打回/批评次数」 */
function penalty(m: any): number {
  return (m.steps ?? 0) + (m.invalidRetries ?? 0) + (m.verifyFails ?? 0) + (m.criticFlags ?? 0);
}

const autoTally = computed(() => {
  const t = { G: 0, S: 0, B: 0 };
  for (const row of rows.value) {
    const g = row.cells[0].item, b = row.cells[1].item;
    if (!g || !b) continue;
    const gOk = g.metrics.success && g.assertionOk, bOk = b.metrics.success && b.assertionOk;
    if (gOk && !bOk) t.G++;
    else if (!gOk && bOk) t.B++;
    else if (penalty(g.metrics) < penalty(b.metrics)) t.G++;
    else if (penalty(g.metrics) > penalty(b.metrics)) t.B++;
    else t.S++;
  }
  return t;
});

const conclusion = computed(() => {
  if (batch.value?.status !== "done") return null;
  const gs = rows.value.map(r => r.cells[0].item).filter(Boolean) as EvalItem[];
  const bs = rows.value.map(r => r.cells[1].item).filter(Boolean) as EvalItem[];
  if (!gs.length || !bs.length) return null;
  const avg = (list: EvalItem[], f: (m: any) => number) =>
    (list.reduce((s, it) => s + f(it.metrics), 0) / list.length).toFixed(1);
  const sum = (list: EvalItem[], f: (m: any) => number) =>
    list.reduce((s, it) => s + f(it.metrics), 0);
  const extraSteps = sum(bs, m => m.steps ?? 0) - sum(gs, m => m.steps ?? 0);
  const catches = sum(bs, m => (m.invalidRetries ?? 0) + (m.verifyFails ?? 0) + (m.criticFlags ?? 0));
  const t = autoTally.value;
  const verdict = t.G > t.B ? "grounded 占优" : t.B > t.G ? "basic 占优（异常，检查剧本）" : "两套策略持平";
  return {
    verdict,
    avgStepsG: avg(gs, m => m.steps ?? 0),
    avgStepsB: avg(bs, m => m.steps ?? 0),
    extraSteps, catches,
    danger: sum([...gs, ...bs], m => m.dangerBlocks ?? 0),
  };
});

async function startBatch() {
  busy.value = true; error.value = ""; batch.value = null; calib.value = null; preview.value = null; goldFor.value = null; coreMsg.value = "";
  try {
    const { evalId } = await api.startEval(provider.value);
    timer = window.setInterval(async () => {
      try {
        const b = await api.getEval(evalId);
        batch.value = b;
        if (b.status === "done") { window.clearInterval(timer); busy.value = false; void loadHistory(); }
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

function scoreClass(n: number | undefined) {
  return n === undefined ? "gray" : n >= 2 ? "green" : n === 1 ? "orange" : "red";
}

function setKeel(keel: KeelSync) {
  if (batch.value) batch.value = { ...batch.value, keel };
}

async function probeCore() {
  try {
    core.value = await api.coreStatus();
  } catch (e) {
    const reason = String((e as Error).message);
    core.value = { connected: false, coreUrl: "", reason, kind: "unreachable" };
    coreMsg.value = reason;
    return;
  }
  if (!core.value?.connected) {
    coreMsg.value = core.value?.reason ?? "";
    return;
  }
  coreMsg.value = "";
  try {
    rubrics.value = (await api.coreRubrics()).rubrics;
    pickedRubric.value = core.value.suite?.active?.id ?? rubrics.value[0]?.id ?? "";
  } catch (e) {
    coreMsg.value = String((e as Error).message);
  }
}

async function syncCore() {
  if (!batch.value) return;
  syncing.value = true; coreMsg.value = "";
  try {
    const { keel } = await api.coreSync(batch.value.id, pickedRubric.value);
    setKeel(keel);
    calib.value = null;
    preview.value = null;
    coreMsg.value = `已同步 ${Object.keys(keel.scores).length} 条到内核 · ${keel.rubric?.name ?? "?"} v${keel.rubric?.version ?? "?"}`;
  } catch (e) {
    coreMsg.value = String((e as Error).message);
  } finally {
    syncing.value = false;
  }
}

/** 换版预演：内核只算不写，落库走「同步打分」。这里展示旧分→新分的差分，别把它当已生效。 */
async function rescoreCore() {
  if (!batch.value?.keel?.batchId || !pickedRubric.value) return;
  syncing.value = true; coreMsg.value = "";
  try {
    preview.value = await api.coreRescore(batch.value.id, pickedRubric.value);
  } catch (e) {
    coreMsg.value = String((e as Error).message);
  } finally {
    syncing.value = false;
  }
}

/** 逐维列出改判：两版 rubric 的维度集合可能不同，比总分没有意义，只能比同一个维度键 */
function diffs(row: RescoreReport["rows"][number]) {
  const dimsOf = rubrics.value.find(r => r.id === preview.value?.rubric.id)?.dimensions ?? [];
  const label = (key: string) => dimsOf.find(d => d.key === key)?.label ?? key;
  const keys = new Set([...Object.keys(row.oldScores), ...Object.keys(row.newScores)]);
  return [...keys]
    .filter(key => row.oldScores[key] !== row.newScores[key])
    .map(key => ({ key, label: label(key), from: row.oldScores[key] ?? "—", to: row.newScores[key] ?? "—" }));
}

async function runCalibrate() {
  if (!batch.value) return;
  syncing.value = true; coreMsg.value = "";
  try {
    calib.value = await api.coreCalibrate(batch.value.id);
  } catch (e) {
    coreMsg.value = String((e as Error).message);
  } finally {
    syncing.value = false;
  }
}

function openGold(taskId: string, profile: string) {
  const cell = rows.value.find(r => r.taskId === taskId)?.cells.find(c => c.profile === profile);
  const base = cell?.gold?.scores ?? cell?.score?.scores ?? {};
  goldFor.value = { taskId, profile };
  goldScores.value = Object.fromEntries(dims.value.map(d => [d.key, Number(base[d.key] ?? 0)]));
  goldNote.value = cell?.gold?.note ?? "";
}

async function saveGold() {
  const target = goldFor.value;
  if (!target) return;
  try {
    const { gold } = await api.coreGold({ ...target, scores: goldScores.value, note: goldNote.value });
    const list = gold as { caseId: string; profile: string; scores: Record<string, number>; note: string }[];
    const keel = batch.value?.keel;
    if (keel) setKeel({ ...keel, gold: Object.fromEntries(list.map(g => [`${g.caseId}|${g.profile}`, { scores: g.scores, note: g.note }])) });
    calib.value = null;
    goldFor.value = null;
    coreMsg.value = `金标已存：${labelOf(target.taskId)}/${target.profile}`;
  } catch (e) {
    coreMsg.value = String((e as Error).message);
  }
}

onMounted(() => {
  void probeCore();
  void loadHistory();
  void loadTitles();
});
onBeforeUnmount(() => window.clearInterval(timer));
</script>

<template>
  <div>
    <div class="page-head">
      <p class="eyebrow">eval · grounded vs basic 对照</p>
      <h1>同一批工单，两套提示词策略</h1>
      <p class="stake">步数、拦截、批评次数、断言通过率全部来自同一条轨迹；打分、金标与 Kappa 由 Keel 评测内核记账。</p>
    </div>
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
      <span v-if="error" style="color:var(--bad);font-size:12px">{{ error }}</span>
      <span class="muted">GSB = Good / Same / Bad，站在 grounded 一侧裁决</span>
    </div>

    <div v-if="history.length" class="card hist">
      <span class="muted">历史批次 {{ history.length }} 个</span>
      <button v-for="h in history" :key="h.id" class="btn ghost small" :class="{ win: batch?.id === h.id }"
              :disabled="busy" :title="h.keelBatchId ? `内核批次 ${h.keelBatchId}` : '尚未同步到内核'" @click="openEval(h.id)">
        {{ h.id }} · {{ stamp(h.createdAt) }} · {{ h.count }}/8
        <b v-if="h.keelBatchId" class="kb">{{ h.keelBatchId }}</b>
      </button>
    </div>

    <div class="card core">
      <div class="line">
        <span class="chip" :class="connected ? 'green' : 'red'">
          评测内核 {{ connected ? `已连接 · ${core?.suite?.label ?? 'Keel'}` : '未连接' }}
        </span>
        <template v-if="connected">
          <select v-model="pickedRubric" class="pick">
            <option v-for="r in rubrics" :key="r.id" :value="r.id">{{ r.name }} · v{{ r.version }}</option>
          </select>
          <button class="btn small" :disabled="syncing || !batch?.items.length" @click="syncCore">同步打分</button>
          <button class="btn ghost small" :disabled="syncing || !batch?.keel?.batchId" @click="rescoreCore">换版预演</button>
          <button class="btn ghost small" :disabled="syncing || !batch?.keel?.batchId" @click="runCalibrate">Kappa 校准</button>
          <span v-if="batch?.keel" class="chip gray mono">内核批次 {{ batch.keel.batchId }}</span>
        </template>
        <span v-if="coreMsg" class="muted">{{ coreMsg }}</span>
      </div>
      <p v-if="!connected" class="muted tip">
        打分、金标、Kappa 都由 Keel 的评测内核记账（{{ core?.coreUrl || ':8787' }}）。
        内核不在不影响浏览器运行时，只影响这一栏——启动 Keel 后点重试即可接着打分。
        <button class="btn ghost small" @click="probeCore">重试连接</button>
        <template v-if="core?.kind === 'rejected'">（内核在线但拒收了这条通道，多半是 Keel 版本未注册 tiller 场景）</template>
      </p>
      <div v-if="preview" class="calib">
        <div class="line">
          <b class="ttl">换版预演 · {{ preview.rubric.name }} v{{ preview.rubric.version }}</b>
          <span class="chip gray">{{ preview.summary.changed }}/{{ preview.summary.total }} 条改判</span>
          <span class="muted">只算不写：确认无误后点「同步打分」才会按当前版本落库</span>
        </div>
        <div class="dis">
          <span v-for="(r, i) in preview.rows.filter(x => x.changed)" :key="i" class="chip orange">
            {{ labelOf(r.caseId) }}/{{ r.profile }}
            <b v-for="d in diffs(r)" :key="d.key">{{ d.label }} {{ d.from }}→{{ d.to }}</b>
          </span>
          <span v-if="!preview.rows.some(x => x.changed)" class="muted">这一版和当前账本判得一样</span>
        </div>
      </div>
      <div v-if="calib" class="calib">
        <div class="line">
          <b class="ttl">人机一致性</b>
          <span class="chip" :class="calib.kappa >= 0.6 ? 'green' : calib.kappa >= 0.4 ? 'orange' : 'red'">
            κ = {{ calib.kappa.toFixed(2) }} · 一致率 {{ (calib.agreement * 100).toFixed(0) }}% · {{ calib.pairs }} 条金标
          </span>
          <span class="muted">{{ calib.rubric ? `${calib.rubric.name} v${calib.rubric.version}` : '' }}</span>
        </div>
        <div class="line">
          <span v-for="d in calib.dimensions" :key="d.key" class="chip gray">
            {{ d.label }} κ {{ d.kappa.toFixed(2) }}
          </span>
        </div>
        <div v-if="calib.disagreements.length" class="dis">
          <span class="muted">分歧明细（金标→机器）：</span>
          <span v-for="(x, i) in calib.disagreements" :key="i" class="chip orange">
            {{ labelOf(x.caseId) }}/{{ x.profile }} {{ x.label }} {{ x.gold }}→{{ x.machine }}
          </span>
        </div>
      </div>
    </div>

    <div v-if="!batch" class="card empty">
      同一批工单，两种提示词策略各跑一遍。grounded 带自查规则（ref 自查、效果核对、证据回复），
      basic 不带——看多付出的步骤、拦截和批评次数都花在哪。跑完点「同步打分」让内核逐维评级。
    </div>

    <div v-else class="card">
      <table>
        <thead>
          <tr>
            <th style="width:132px">工单</th>
            <th>grounded（带自查）</th>
            <th>basic（裸提示词）</th>
            <th style="width:280px">GSB 裁决 + 归因</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="row in rows" :key="row.taskId">
            <td>
              <b>{{ nameOf(row.taskId) || row.taskId }}</b>
              <span class="tdim mono">{{ row.taskId }}</span>
            </td>
            <td v-for="cell in row.cells" :key="cell.profile">
              <Cell :item="cell.item" />
              <div v-if="cell.score" class="keel">
                <span class="muted kl">内核</span>
                <span v-for="d in dims" :key="d.key" class="chip" :class="scoreClass(cell.score.scores[d.key])">
                  {{ d.label }} {{ cell.score.scores[d.key] }}
                </span>
                <span v-for="t in cell.score.tags" :key="t" class="chip red">{{ t }}</span>
                <button class="btn ghost small" @click="openGold(row.taskId, cell.profile)">
                  {{ cell.gold ? '改金标 ✓' : '标金标' }}
                </button>
              </div>
            </td>
            <td v-if="row.ready">
              <div class="votes">
                <button v-for="v in (['G','S','B'] as const)" :key="v" class="btn ghost small"
                        :class="{ win: batch?.votes?.[row.taskId]?.vote === v }" @click="castVote(row.taskId, v)">
                  {{ v === 'G' ? 'G grounded' : v === 'S' ? 'S 持平' : 'B basic' }}
                </button>
              </div>
              <input v-model="notes[row.taskId]" class="note" placeholder="分歧原因，如：basic 幻觉靠重试兜住"
                     @change="castVote(row.taskId, batch?.votes?.[row.taskId]?.vote || 'S')" />
            </td>
            <td v-else class="muted">等待两侧跑完</td>
          </tr>
        </tbody>
      </table>
    </div>

    <div v-if="goldFor" class="card gold">
      <div class="line">
        <b>金标标注</b>
        <span class="chip mono">{{ labelOf(goldFor.taskId) }} / {{ goldFor.profile }}</span>
        <span class="muted">人评即真值，内核拿它算 Kappa；依据必填 2-200 字，金标也要可审计</span>
      </div>
      <div v-for="d in dims" :key="d.key" class="grow">
        <span class="glabel">{{ d.label }}</span>
        <button v-for="n in [0, 1, 2]" :key="n" class="btn ghost small"
                :class="{ win: goldScores[d.key] === n }" @click="goldScores[d.key] = n">{{ n }}</button>
      </div>
      <textarea v-model="goldNote" class="gnote" rows="2" placeholder="判定依据，如：改址动作真实生效但回复夸大了通知范围"></textarea>
      <div class="line">
        <button class="btn small" :disabled="goldNote.trim().length < 2" @click="saveGold">保存金标</button>
        <button class="btn ghost small" @click="goldFor = null">取消</button>
      </div>
    </div>

    <div v-if="conclusion" class="card concl">
      <h3>批次结论</h3>
      <div class="line">
        <span class="chip" :class="autoTally.G > autoTally.B ? 'green' : autoTally.B > autoTally.G ? 'red' : 'gray'">
          自动裁决 G:S:B = {{ autoTally.G }}:{{ autoTally.S }}:{{ autoTally.B }} → {{ conclusion.verdict }}
        </span>
        <span class="chip">人工裁决 G:S:B = {{ tally.G }}:{{ tally.S }}:{{ tally.B }}</span>
        <span class="muted">自动裁决口径：成功且断言通过优先，再比代价分（步数 + 拦修 + 打回 + 批评）</span>
      </div>
      <p class="muted">
        grounded 平均 {{ conclusion.avgStepsG }} 步 vs basic 平均 {{ conclusion.avgStepsB }} 步；
        basic 整批多烧 {{ conclusion.extraSteps }} 步，其中 {{ conclusion.catches }} 次是运行时替它兜底（坏动作拦截 / 验证打回 / 证据批评），
        危险操作共拦截 {{ conclusion.danger }} 次。
        结论：提示词自查决定少浪费步数，运行时闸门决定坏棋伤不到页面——两者缺一不可。
      </p>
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
.bar { display: flex; gap: 12px; align-items: center; margin-bottom: 14px; flex-wrap: wrap; }
.core { margin-bottom: 14px; }
.hist { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; margin-bottom: 14px; font-size: 12px; }
.hist > .muted { font-family: var(--mono); font-size: 11px; letter-spacing: .08em; text-transform: uppercase; margin-right: 2px; }
.hist .btn { font-size: 11px; padding: 4px 8px; font-family: var(--mono); }
.hist .btn.win { border-color: var(--accent-deep); color: var(--accent); background: rgba(216, 180, 101, .1); }
.hist .kb { margin-left: 6px; font-weight: 600; color: var(--ink-faint); }
.tdim { display: block; font-size: 11px; color: var(--ink-faint); letter-spacing: .04em; }
td > b { font-family: var(--serif); font-weight: 560; }
.concl { margin-top: 14px; }
.concl h3 { font-family: var(--serif); font-size: 17px; font-weight: 560; }
.line { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; margin-bottom: 8px; }
.tip { margin: 0; font-size: 12px; }
.pick { min-width: 210px; padding: 5px 26px 5px 9px; border: 1px solid var(--line); border-radius: 8px; font-size: 12px; background: var(--bg-inset); color: var(--ink); }
.pick:focus { outline: none; border-color: var(--accent-deep); }
.calib { display: flex; flex-direction: column; gap: 6px; margin-top: 10px; padding-top: 10px; border-top: 1px solid var(--line-soft); }
.ttl { font-family: var(--serif); font-size: 14px; font-weight: 560; color: var(--ink); }
.dis { display: flex; gap: 5px; flex-wrap: wrap; align-items: center; font-size: 12px; }
.dis b { font-weight: 600; margin-left: 5px; }
.dis b + b::before { content: "·"; margin-right: 4px; color: var(--ink-faint); font-weight: 400; }
.empty { color: var(--ink-faint); padding: 48px 40px; text-align: center; line-height: 1.9; border-style: dashed; }
.cells { display: flex; flex-wrap: wrap; gap: 5px; align-items: center; }
.keel { display: flex; flex-wrap: wrap; gap: 5px; align-items: center; margin-top: 8px; padding-top: 7px; border-top: 1px dashed var(--line); }
.kl { font-size: 11px; }
.votes { display: flex; gap: 6px; }
.votes .btn { white-space: nowrap; }
.btn.win { background: var(--accent); color: #14120a; border-color: transparent; font-weight: 600; }
.note { width: 100%; margin-top: 6px; padding: 5px 8px; border: 1px solid var(--line); border-radius: 7px; font-size: 12px; background: var(--bg-inset); color: var(--ink); }
.note::placeholder { color: var(--ink-faint); font-size: 11px; }
.gold { margin-bottom: 14px; }
.gold .line b { font-family: var(--serif); font-size: 16px; font-weight: 560; }
.grow { display: flex; gap: 6px; align-items: center; margin-bottom: 6px; }
.grow .btn.win { background: rgba(216, 180, 101, .16); color: var(--accent); border-color: var(--accent-deep); }
.glabel { width: 64px; font-family: var(--mono); font-size: 11px; letter-spacing: .06em; color: var(--ink-faint); }
.gnote { width: 100%; padding: 6px 8px; border: 1px solid var(--line); border-radius: 7px; font-size: 12px; margin-bottom: 8px; background: var(--bg-inset); color: var(--ink); font-family: inherit; }
.gnote::placeholder { color: var(--ink-faint); }
</style>
