<template>
  <article
    class="memory-card"
    :class="[
      `state-${factState}`,
      { editing: textEditing, saving }
    ]"
  >
    <div class="card-top">
      <div class="tag-row">
        <span class="tag tag-type">{{ typeLabelMap[fact.fact_type] || '事实' }}</span>
        <span class="tag tag-state">{{ stateLabelMap[factState] || factState }}</span>
        <span v-if="structurePending" class="tag tag-projection pending">结构重抽中</span>
        <span v-else-if="structureFailed" class="tag tag-projection failed">结构更新失败</span>
      </div>
      <div class="card-time">{{ formatTime(fact.updated_at) }}</div>
    </div>

    <div class="card-text-block">
      <div v-if="!textEditing" class="card-text">
        {{ fact.text || buildFallbackText(fact) }}
      </div>
      <textarea
        v-else
        v-model="textDraft"
        class="card-textarea"
        rows="4"
        placeholder="修改实际展示文本"
      />

      <div v-if="structurePending" class="structure-status">
        正在根据修改后的事实重新整理实体、关系和属性，旧结构已暂时隐藏。
      </div>
      <div v-else-if="structureFailed" class="structure-status failed">
        事实文本已经保存，但关联结构暂未更新；重新修改或稍后刷新可再次尝试。
      </div>
      <div v-else class="card-structure">
        <span>{{ fact.subject || '未填写主体' }}</span>
        <span class="structure-sep">/</span>
        <span>{{ fact.predicate || '未填写谓词' }}</span>
        <span class="structure-sep">/</span>
        <span>{{ fact.value || '未填写值' }}</span>
      </div>
    </div>

    <div
      v-if="!structurePending && !structureFailed && Array.isArray(fact.entity_refs) && fact.entity_refs.length"
      class="entity-list"
    >
      <span
        v-for="entity in fact.entity_refs"
        :key="`${fact.id}-${entity}`"
        class="entity-chip"
      >
        {{ entity }}
      </span>
    </div>

    <div v-if="fact.evidence_level || fact.memory_role || memoryMeta" class="card-evidence">
      <span v-if="fact.evidence_level" class="evidence-chip">
        证据 {{ evidenceLabelMap[fact.evidence_level] || fact.evidence_level }}
      </span>
      <span v-if="fact.memory_role" class="evidence-chip muted">
        {{ fact.memory_role }}
      </span>
      <span v-if="memoryMeta" class="evidence-chip muted">
        {{ memoryMeta }}
      </span>
    </div>

    <div class="card-footer">
      <label class="state-editor">
        <span class="field-label">状态</span>
        <select
          class="field-select"
          :value="factState"
          :disabled="saving"
          @change="handleStateChange"
        >
          <option
            v-for="item in stateOptions"
            :key="`${fact.id}-${item.value}`"
            :value="item.value"
          >
            {{ item.label }}
          </option>
        </select>
      </label>

      <div class="card-actions">
        <template v-if="textEditing">
          <button type="button" class="text-button" @click="cancelTextEdit">取消</button>
          <button type="button" class="primary-button" :disabled="saving" @click="saveTextEdit">
            保存文本
          </button>
        </template>
        <template v-else>
          <button
            v-if="factState === 'proposed'"
            type="button"
            class="text-button accent"
            :disabled="saving"
            @click="quickSetState('confirmed')"
          >
            确认
          </button>
          <button
            v-if="factState !== 'ignored'"
            type="button"
            class="text-button danger"
            :disabled="saving"
            @click="quickSetState('ignored')"
          >
            忽略
          </button>
          <button type="button" class="text-button" :disabled="saving" @click="startTextEdit">
            修改文本
          </button>
        </template>
      </div>
    </div>
  </article>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { message } from 'ant-design-vue'
import { semanticMemoryAPI } from '@/api/semanticMemory'

const props = defineProps({
  fact: {
    type: Object,
    required: true
  }
})

const emit = defineEmits(['updated'])
const saving = ref(false)
const textEditing = ref(false)
const textDraft = ref('')

const typeLabelMap = { fact: '事实', plan: '计划' }
const stateLabelMap = {
  proposed: '待确认',
  confirmed: '已确认',
  ignored: '已忽略',
  resolved: '已完成',
  expired: '已过期'
}
const evidenceLabelMap = {
  confirmed: '用户确认',
  stated: '用户陈述',
  inferred: '推断',
  weak: '弱'
}

const factState = computed(() => String(props.fact?.state || props.fact?.status || 'proposed').toLowerCase())
const projectionStatus = computed(() => String(props.fact?.projection_status || '').trim().toLowerCase())
const structurePending = computed(() => {
  const revision = Number(props.fact?.revision || 1)
  const projectedRevision = Number(props.fact?.projection_revision || 0)
  return projectionStatus.value === 'pending' || (
    Number.isFinite(revision) && Number.isFinite(projectedRevision) && projectedRevision < revision
    && !['failed', 'disabled'].includes(projectionStatus.value)
  )
})
const structureFailed = computed(() => projectionStatus.value === 'failed')

function shortDate(value) {
  const text = String(value || '').trim()
  if (!text) return ''
  return text.slice(0, 10)
}

// One compact chip instead of a new panel: strength + only the useful part of
// the validity window.  Fresh facts whose valid_at equals created_at stay quiet.
const memoryMeta = computed(() => {
  const parts = []
  const strength = Number(props.fact?.strength)
  if (Number.isFinite(strength)) {
    parts.push(`强度 ${Math.round(Math.max(0, Math.min(1, strength)) * 100)}%`)
  }
  const from = shortDate(props.fact?.valid_at)
  const to = shortDate(props.fact?.invalid_at)
  const created = shortDate(props.fact?.created_at)
  if (from && to) {
    parts.push(`${from} ~ ${to}`)
  } else if (from && created && from !== created) {
    parts.push(`自 ${from}`)
  } else if (from && !created) {
    parts.push(`自 ${from}`)
  }
  return parts.join(' · ')
})
const stateOptions = computed(() => {
  const options = [
    { label: '待确认', value: 'proposed' },
    { label: '已确认', value: 'confirmed' },
    { label: '已忽略', value: 'ignored' },
    { label: '已过期', value: 'expired' }
  ]
  if (String(props.fact?.fact_type || '').toLowerCase() === 'plan') {
    options.splice(2, 0, { label: '已完成', value: 'resolved' })
  }
  return options
})

watch(
  () => props.fact?.id,
  () => cancelTextEdit()
)

function buildFallbackText(fact) {
  return [fact?.subject, fact?.predicate, fact?.value].filter(Boolean).join(' / ')
}

function formatTime(value) {
  if (!value) return '--'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '--'
  return new Intl.DateTimeFormat('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit'
  }).format(date)
}

function startTextEdit() {
  textDraft.value = props.fact?.text || buildFallbackText(props.fact)
  textEditing.value = true
}

function cancelTextEdit() {
  textEditing.value = false
  textDraft.value = ''
}

async function saveTextEdit() {
  const factId = props.fact?.id
  if (!factId) return
  try {
    saving.value = true
    const nextText = textDraft.value.trim() || buildFallbackText(props.fact)
    const data = await semanticMemoryAPI.updateFact(factId, { text: nextText })
    emit('updated', data?.fact)
    cancelTextEdit()
    message.success('记忆文本已更新')
  } catch (error) {
    message.error('更新记忆文本失败')
  } finally {
    saving.value = false
  }
}

async function quickSetState(nextState) {
  await updateState(nextState)
}

async function handleStateChange(event) {
  await updateState(event?.target?.value)
}

async function updateState(nextState) {
  const factId = props.fact?.id
  if (!factId || !nextState || nextState === factState.value) return
  try {
    saving.value = true
    const data = await semanticMemoryAPI.updateFact(factId, { state: nextState })
    emit('updated', data?.fact)
    message.success('记忆状态已更新')
  } catch (error) {
    message.error('更新记忆状态失败')
  } finally {
    saving.value = false
  }
}
</script>

<style scoped>
.memory-card {
  padding: 14px;
  border-radius: 16px;
  background: rgba(255, 255, 255, 0.05);
  box-shadow: inset 0 0 0 1px rgba(var(--tech-silver-rgb), 0.12);
}
.memory-card.editing { box-shadow: inset 0 0 0 1px rgba(var(--tech-cyan-rgb), 0.35); }
.memory-card.state-ignored { opacity: 0.62; }
.memory-card.state-resolved { background: rgba(112, 204, 155, 0.08); }
.memory-card.saving { opacity: 0.78; }
.card-top, .card-footer { display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; }
.tag-row, .entity-list, .card-evidence, .card-actions { display: flex; flex-wrap: wrap; gap: 6px; }
.tag { display: inline-flex; align-items: center; padding: 4px 8px; border-radius: 999px; font-size: 11px; font-weight: 700; }
.tag-type { color: rgba(126, 200, 255, 0.95); background: rgba(var(--tech-blue-rgb), 0.18); }
.tag-state { color: var(--command-ink-soft); background: rgba(255, 255, 255, 0.08); }
.tag-projection.pending { color: #ffd58a; background: rgba(217, 164, 65, 0.16); }
.tag-projection.failed { color: #ffadad; background: rgba(218, 88, 88, 0.16); }
.card-time { font-size: 11px; color: var(--command-ink-faint); }
.card-text-block { margin-top: 10px; }
.card-text { font-size: 13px; line-height: 1.6; color: var(--command-ink); white-space: pre-wrap; }
.card-structure { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; font-size: 11px; color: var(--command-ink-soft); }
.structure-status { margin-top: 9px; font-size: 11px; line-height: 1.55; color: rgba(255, 213, 138, 0.82); }
.structure-status.failed { color: rgba(255, 173, 173, 0.82); }
.structure-sep { color: rgba(var(--tech-cyan-rgb), 0.48); }
.entity-list { margin-top: 10px; }
.entity-chip, .evidence-chip { padding: 2px 8px; border-radius: 999px; font-size: 11px; }
.entity-chip { color: var(--command-ink-soft); background: rgba(255, 255, 255, 0.06); }
.card-evidence { margin: 10px 0 8px; }
.evidence-chip { color: var(--command-ink); background: rgba(var(--command-blue-rgb), 0.12); }
.evidence-chip.muted { color: var(--command-ink-soft); background: rgba(15, 23, 42, 0.06); }
.card-footer { align-items: flex-end; margin-top: 12px; }
.state-editor { display: flex; flex-direction: column; gap: 5px; min-width: 104px; }
.field-label { font-size: 10px; color: var(--command-ink-faint); }
.field-select, .card-textarea { width: 100%; border: 1px solid rgba(var(--tech-silver-rgb), 0.16); border-radius: 12px; background: rgba(0, 0, 0, 0.28); color: var(--command-ink); outline: none; color-scheme: dark; }
.field-select { padding: 7px 9px; font-size: 11px; }
.card-textarea { box-sizing: border-box; resize: vertical; padding: 10px; font: inherit; }
.field-select:focus, .card-textarea:focus { border-color: rgba(var(--tech-cyan-rgb), 0.45); box-shadow: 0 0 0 3px rgba(var(--tech-cyan-rgb), 0.12); }
.text-button, .primary-button { border: none; outline: none; cursor: pointer; padding: 8px 10px; border-radius: 12px; font-size: 12px; font-weight: 600; transition: all 0.2s ease; }
.text-button { color: var(--command-ink); background: rgba(255, 255, 255, 0.06); box-shadow: inset 0 0 0 1px rgba(var(--tech-silver-rgb), 0.16); }
.text-button:hover { background: rgba(255, 255, 255, 0.12); }
.text-button.accent { color: #7ec8ff; }
.text-button.danger { color: #a8843f; }
.primary-button { color: var(--command-ink); background: var(--tech-accent-gradient); }
.text-button:disabled, .primary-button:disabled { opacity: 0.45; cursor: not-allowed; }
@media (max-width: 560px) {
  .card-footer { flex-direction: column; align-items: stretch; }
  .card-actions { justify-content: flex-end; }
}
</style>
