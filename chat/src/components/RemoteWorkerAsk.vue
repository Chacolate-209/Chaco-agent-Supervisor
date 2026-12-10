<template>
  <section class="worker-ask">
    <header class="ask-head">
      <strong>{{ cliLabel }} · 一问一答</strong>
      <span class="ask-hint">该 CLI 没有交互终端，按单次任务执行</span>
    </header>

    <ol v-if="history.length" class="ask-history">
      <li v-for="item in history" :key="item.id" :class="['ask-item', item.state]">
        <div class="ask-q">{{ item.prompt }}</div>
        <div class="ask-a">
          <template v-if="item.state === 'running'">执行中…</template>
          <template v-else-if="item.state === 'failed'">{{ item.error || '执行失败' }}</template>
          <template v-else>{{ item.answer || '（没有返回内容）' }}</template>
        </div>
        <div class="ask-meta">{{ item.cli }} · {{ item.finishedAt || item.startedAt }}</div>
      </li>
    </ol>
    <p v-else class="ask-empty">把要这台设备做的事写下来，运行后结果会显示在这里。</p>

    <footer class="ask-compose">
      <textarea
        v-model="prompt"
        rows="3"
        :disabled="running"
        placeholder="让这台设备做什么…（Ctrl+Enter 运行）"
        @keydown.ctrl.enter.prevent="run"
        @keydown.meta.enter.prevent="run"
      ></textarea>
      <button class="primary" type="button" :disabled="running || !prompt.trim()" @click="run">
        {{ running ? '执行中…' : '运行' }}
      </button>
    </footer>
    <div v-if="error" class="ask-error">{{ error }}</div>
  </section>
</template>

<script setup>
import { computed, ref } from 'vue'
import { runChild } from '@/api/children'

const props = defineProps({
  childId: { type: String, required: true },
  cliId: { type: String, required: true },
  cliLabel: { type: String, default: '' }
})

const prompt = ref('')
const running = ref(false)
const error = ref('')
const history = ref([])

const now = () => new Date().toLocaleTimeString('zh-CN', { hour12: false })

async function run() {
  const text = prompt.value.trim()
  if (!text || running.value || !props.childId) return
  running.value = true
  error.value = ''
  const entry = {
    id: `${Date.now()}`,
    prompt: text,
    answer: '',
    error: '',
    state: 'running',
    cli: props.cliId,
    startedAt: now(),
    finishedAt: ''
  }
  history.value.unshift(entry)
  prompt.value = ''
  try {
    const data = await runChild(props.childId, {
      goal: text,
      cli_id: props.cliId,
      sync: true
    })
    const run = data?.response?.run || {}
    if (run.result_text) entry.answer = String(run.result_text)
    if (data?.success === false || run.status === 'failed') {
      entry.state = 'failed'
      entry.error = String(run.error || data?.error || '执行失败')
    } else {
      entry.state = 'done'
    }
  } catch (err) {
    entry.state = 'failed'
    const body = err?.response?.data || {}
    const run = body?.response?.run || {}
    entry.error = String(run.error || body.error || err?.message || '执行失败').slice(0, 400)
  } finally {
    entry.finishedAt = now()
    running.value = false
  }
}
</script>

<style scoped>
.worker-ask {
  display: flex;
  flex-direction: column;
  min-height: 320px;
  gap: 10px;
  padding: 14px 16px;
  border: 1px solid rgba(var(--command-gold-rgb), .35);
  border-radius: 12px;
  background: rgba(255, 255, 255, .78);
}

.ask-head {
  display: flex;
  align-items: baseline;
  gap: 10px;
}

.ask-head strong {
  color: var(--command-ink);
  font-size: 13px;
}

.ask-hint {
  color: var(--command-ink-faint);
  font-size: 12px;
}

.ask-history {
  display: flex;
  flex-direction: column;
  gap: 10px;
  margin: 0;
  padding: 0;
  list-style: none;
  overflow-y: auto;
  max-height: 46vh;
}

.ask-item {
  padding: 10px 12px;
  border: 1px solid rgba(34, 42, 46, .12);
  border-radius: 10px;
  background: #fff;
}

.ask-item.failed {
  border-color: rgba(196, 74, 74, .45);
}

.ask-q {
  color: var(--command-ink);
  font-size: 13px;
  white-space: pre-wrap;
}

.ask-a {
  margin-top: 6px;
  color: var(--command-ink-soft);
  font-size: 13px;
  white-space: pre-wrap;
  word-break: break-word;
}

.ask-meta {
  margin-top: 6px;
  color: var(--command-ink-faint);
  font-size: 11px;
}

.ask-empty {
  margin: 0;
  color: var(--command-ink-faint);
  font-size: 13px;
}

.ask-compose {
  display: flex;
  gap: 10px;
  align-items: flex-end;
}

.ask-compose textarea {
  flex: 1;
  min-height: 64px;
  padding: 8px 10px;
  border: 1px solid rgba(34, 42, 46, .18);
  border-radius: 10px;
  background: #fff;
  color: var(--command-ink);
  font-size: 13px;
  resize: vertical;
}

.ask-compose .primary {
  padding: 8px 18px;
  border: 1px solid rgba(var(--command-gold-rgb), .55);
  border-radius: 10px;
  background: rgba(var(--command-gold-rgb), .16);
  color: var(--command-ink);
  cursor: pointer;
}

.ask-compose .primary:disabled {
  opacity: .55;
  cursor: default;
}

.ask-error {
  color: #b23b3b;
  font-size: 12px;
}
</style>
