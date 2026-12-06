<template>
  <div v-if="questions.length" class="decision-cards">
    <div v-for="item in questions" :key="item.package_id" class="decision-card">
      <div class="decision-card__head">
        <span class="decision-card__badge">待决定</span>
        <span class="decision-card__title">{{ item.title || item.package_id }}</span>
      </div>
      <div class="decision-card__question">{{ item.question }}</div>
      <div v-if="item.options && item.options.length" class="decision-card__options">
        <button
          v-for="option in item.options"
          :key="option"
          type="button"
          class="decision-card__option"
          :disabled="submitting[item.package_id]"
          @click="submit(item, option)"
        >
          {{ option }}
        </button>
      </div>
      <div class="decision-card__custom">
        <input
          v-model="drafts[item.package_id]"
          type="text"
          class="decision-card__input"
          :placeholder="item.default ? `默认：${item.default}` : '直接输入你的决定'"
          :disabled="submitting[item.package_id]"
          @keyup.enter="submit(item, drafts[item.package_id])"
        />
        <button
          type="button"
          class="decision-card__send"
          :disabled="submitting[item.package_id] || !String(drafts[item.package_id] || '').trim()"
          @click="submit(item, drafts[item.package_id])"
        >
          提交
        </button>
      </div>
    </div>
  </div>
</template>

<script setup>
import { onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'

const props = defineProps({
  conversationId: { type: String, default: '' },
  clientId: { type: String, default: '' },
})

const questions = ref([])
const drafts = reactive({})
const submitting = reactive({})
let timer = null

const load = async () => {
  const cid = String(props.conversationId || '').trim()
  if (!cid) {
    questions.value = []
    return
  }
  try {
    const response = await fetch(`/api/chat/pending-questions?conversation_id=${encodeURIComponent(cid)}`)
    if (!response.ok) return
    const payload = await response.json()
    const rows = Array.isArray(payload?.questions) ? payload.questions : []
    questions.value = rows
    for (const row of rows) {
      if (drafts[row.package_id] == null) drafts[row.package_id] = ''
    }
  } catch (error) {
    // Polling failures stay silent; the next tick retries.
  }
}

const submit = async (item, answer) => {
  const text = String(answer || '').trim()
  if (!text || submitting[item.package_id]) return
  submitting[item.package_id] = true
  try {
    const response = await fetch('/api/chat/decision', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        conversation_id: props.conversationId,
        package_id: item.package_id,
        answer: text,
        client_id: props.clientId,
      }),
    })
    if (response.ok) {
      questions.value = questions.value.filter((row) => row.package_id !== item.package_id)
      drafts[item.package_id] = ''
    }
  } finally {
    submitting[item.package_id] = false
  }
}

const start = () => {
  stop()
  load()
  timer = setInterval(load, 5000)
}

const stop = () => {
  if (timer) {
    clearInterval(timer)
    timer = null
  }
}

watch(
  () => props.conversationId,
  () => {
    questions.value = []
    start()
  },
)

onMounted(start)
onBeforeUnmount(stop)
</script>

<style scoped>
.decision-cards {
  width: 100%;
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 0 1.5rem 10px;
}

.decision-card {
  border: 1px solid #ffd591;
  background: #fffbe6;
  border-radius: 10px;
  padding: 10px 12px;
}

.decision-card__head {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 6px;
}

.decision-card__badge {
  font-size: 12px;
  color: #ad6800;
  background: #fff1b8;
  border-radius: 4px;
  padding: 1px 6px;
}

.decision-card__title {
  font-size: 13px;
  color: #613400;
  font-weight: 600;
}

.decision-card__question {
  font-size: 13px;
  color: #333;
  line-height: 1.5;
  margin-bottom: 8px;
  white-space: pre-wrap;
}

.decision-card__options {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 8px;
}

.decision-card__option {
  border: 1px solid #d9d9d9;
  background: #fff;
  border-radius: 6px;
  padding: 4px 10px;
  font-size: 12px;
  cursor: pointer;
}

.decision-card__option:hover {
  border-color: #faad14;
  color: #ad6800;
}

.decision-card__custom {
  display: flex;
  gap: 8px;
}

.decision-card__input {
  flex: 1;
  border: 1px solid #d9d9d9;
  border-radius: 6px;
  padding: 5px 8px;
  font-size: 12px;
}

.decision-card__send {
  border: none;
  background: #faad14;
  color: #fff;
  border-radius: 6px;
  padding: 5px 12px;
  font-size: 12px;
  cursor: pointer;
}

.decision-card__send:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
</style>
