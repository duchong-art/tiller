<script setup lang="ts">
import { onMounted, ref } from "vue";
import { api } from "./api";
import RunView from "./views/RunView.vue";
import EvalView from "./views/EvalView.vue";
import ContractView from "./views/ContractView.vue";
import GuideView from "./views/GuideView.vue";

const tab = ref<"run" | "eval" | "contract" | "guide">("run");
const modelReady = ref(false);
const showDialog = ref(false);
const form = ref({ baseUrl: "", apiKey: "", model: "" });
const saving = ref(false);
const err = ref("");

const tabs = [
  { key: "run", label: "运行" },
  { key: "eval", label: "评测" },
  { key: "contract", label: "动作契约" },
  { key: "guide", label: "怎么讲" },
] as const;

async function refreshHealth() {
  try { modelReady.value = (await api.health()).modelReady; } catch { modelReady.value = false; }
}

async function saveModel() {
  saving.value = true; err.value = "";
  try {
    await api.setModel(form.value);
    showDialog.value = false;
    await refreshHealth();
  } catch (e) { err.value = String((e as Error).message); }
  finally { saving.value = false; }
}

onMounted(refreshHealth);
</script>

<template>
  <header class="topbar">
    <div class="brand">
      <span class="mark">T</span>
      <span>
        <strong>Tiller</strong>
        <small>浏览器操作 Agent 工作台</small>
      </span>
    </div>
    <button v-for="t in tabs" :key="t.key" class="nav-btn" :class="{ active: tab === t.key }"
            @click="tab = t.key">{{ t.label }}</button>
    <span class="spacer" />
    <span class="status-dot"><span class="dot" :class="{ on: modelReady }" />{{ modelReady ? "真实模型已接入" : "剧本剖面（离线可跑）" }}</span>
    <button class="btn ghost small" @click="showDialog = true">接入模型</button>
  </header>

  <main class="wrap">
    <RunView v-if="tab === 'run'" :model-ready="modelReady" />
    <EvalView v-else-if="tab === 'eval'" :model-ready="modelReady" />
    <ContractView v-else-if="tab === 'contract'" />
    <GuideView v-else />
  </main>

  <div v-if="showDialog" class="modal-mask" @click.self="showDialog = false">
    <div class="modal">
      <h3>接入 OpenAI 兼容 VLM</h3>
      <div class="muted">DeepSeek / Qwen-VL / GPT-4o 均可。Key 只存服务端进程内存，不落盘、不进仓库。</div>
      <label>Base URL</label>
      <input v-model="form.baseUrl" placeholder="https://api.deepseek.com/v1" />
      <label>模型名（需支持图片输入）</label>
      <input v-model="form.model" placeholder="qwen-vl-max" />
      <label>API Key</label>
      <input v-model="form.apiKey" type="password" placeholder="sk-..." />
      <div v-if="err" style="color:var(--bad);font-size:12px;margin-top:8px">{{ err }}</div>
      <div class="row">
        <button class="btn ghost" @click="showDialog = false">取消</button>
        <button class="btn" :disabled="saving" @click="saveModel">{{ saving ? "保存中…" : "保存" }}</button>
      </div>
    </div>
  </div>
</template>
