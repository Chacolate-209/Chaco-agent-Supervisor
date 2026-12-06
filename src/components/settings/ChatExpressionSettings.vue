<template>
  <details class="expression-settings">
    <summary>
      <span>
        <strong>高级聊天表述</strong>
        <small>人设、普通聊天、主动聊天与情绪表达</small>
      </span>
      <span class="summary-state">{{ loading ? '加载中' : saving ? '保存中' : '展开' }}</span>
    </summary>

    <div class="expression-body">
      <div class="expression-grid">
        <label class="expression-field expression-field--wide">
          <span>主体人设</span>
          <textarea v-model="form.basePersona" rows="4" :disabled="loading || saving"></textarea>
        </label>
        <label class="expression-field">
          <span>普通聊天方式</span>
          <textarea v-model="form.basicMode" rows="5" :disabled="loading || saving"></textarea>
        </label>
        <label class="expression-field">
          <span>主动聊天方式</span>
          <textarea v-model="form.proactiveMode" rows="5" :disabled="loading || saving"></textarea>
        </label>
        <label class="expression-field expression-field--wide">
          <span>情绪状态 JSON</span>
          <textarea
            v-model="form.moodStatesJson"
            class="json-editor"
            rows="12"
            spellcheck="false"
            :disabled="loading || saving"
          ></textarea>
        </label>
      </div>

      <div class="expression-actions">
        <button type="button" class="action-button muted" :disabled="loading || saving" @click="loadConfig">重载</button>
        <button type="button" class="action-button primary" :disabled="loading || saving" @click="saveConfig">
          {{ saving ? '保存中' : '保存高级表述' }}
        </button>
      </div>
      <p class="expression-notice">{{ notice || '保存时会保留上方的用户称呼与基础偏好，不再互相覆盖。' }}</p>
    </div>
  </details>
</template>

<script setup>
import { onMounted, reactive, ref } from 'vue'
import { getChatExpressionConfig, saveChatExpressionConfig } from '@/api/user'

const loading = ref(false)
const saving = ref(false)
const notice = ref('')
const fullConfig = ref({})
const form = reactive({
  basePersona: '',
  basicMode: '',
  proactiveMode: '',
  moodStatesJson: '{}'
})

const clone = (value) => {
  try {
    return JSON.parse(JSON.stringify(value || {}))
  } catch {
    return {}
  }
}

const applyConfig = (config) => {
  const value = clone(config)
  fullConfig.value = value
  form.basePersona = String(value?.base_persona?.core || '')
  form.basicMode = String(value?.chat_modes?.basic || '')
  form.proactiveMode = String(value?.chat_modes?.proactive || '')
  form.moodStatesJson = JSON.stringify(value?.mood_states || {}, null, 2)
}

const loadConfig = async () => {
  loading.value = true
  notice.value = ''
  try {
    const data = await getChatExpressionConfig()
    applyConfig(data?.config || {})
    notice.value = '高级聊天表述已加载'
  } catch (error) {
    notice.value = String(error?.response?.data?.message || error?.message || '加载失败')
  } finally {
    loading.value = false
  }
}

const saveConfig = async () => {
  let moodStates
  try {
    moodStates = JSON.parse(String(form.moodStatesJson || '{}'))
    if (!moodStates || typeof moodStates !== 'object' || Array.isArray(moodStates)) throw new Error('情绪状态必须是 JSON 对象')
  } catch (error) {
    notice.value = `情绪状态 JSON 无效：${error.message}`
    return
  }

  saving.value = true
  notice.value = ''
  try {
    const payload = clone(fullConfig.value)
    payload.base_persona = { ...(payload.base_persona || {}), core: String(form.basePersona || '').trim() }
    payload.chat_modes = {
      ...(payload.chat_modes || {}),
      basic: String(form.basicMode || '').trim(),
      proactive: String(form.proactiveMode || '').trim()
    }
    payload.mood_states = moodStates
    const data = await saveChatExpressionConfig(payload)
    applyConfig(data?.config || payload)
    notice.value = data?.message || '高级聊天表述已保存'
  } catch (error) {
    notice.value = String(error?.response?.data?.message || error?.response?.data?.error || error?.message || '保存失败')
  } finally {
    saving.value = false
  }
}

onMounted(loadConfig)
</script>

<style scoped>
.expression-settings {
  margin-top: 22px;
  border: 1px solid rgba(99, 125, 170, 0.32);
  border-radius: 16px;
  background: rgba(244, 248, 255, 0.48);
  overflow: hidden;
}
.expression-settings > summary {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 16px 18px;
  cursor: pointer;
  list-style: none;
}
.expression-settings > summary::-webkit-details-marker { display: none; }
.expression-settings summary span:first-child { display: grid; gap: 4px; }
.expression-settings summary strong { color: #17315b; }
.expression-settings summary small, .summary-state, .expression-notice { color: rgba(30, 55, 94, 0.68); }
.expression-body { padding: 0 18px 18px; border-top: 1px solid rgba(99, 125, 170, 0.22); }
.expression-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px; padding-top: 18px; }
.expression-field { display: grid; gap: 7px; color: #1e3963; font-weight: 650; }
.expression-field--wide { grid-column: 1 / -1; }
.expression-field textarea {
  width: 100%;
  box-sizing: border-box;
  resize: vertical;
  border: 1px solid rgba(98, 124, 168, 0.38);
  border-radius: 10px;
  padding: 10px 12px;
  color: #152b4c;
  background: rgba(255, 255, 255, 0.72);
}
.json-editor { font-family: Consolas, "SFMono-Regular", monospace; font-size: 12px; }
.expression-actions { display: flex; justify-content: flex-end; gap: 10px; margin-top: 14px; }
.expression-notice { margin: 10px 0 0; font-size: 12px; }
@media (max-width: 760px) {
  .expression-grid { grid-template-columns: 1fr; }
  .expression-field--wide { grid-column: auto; }
}
</style>
