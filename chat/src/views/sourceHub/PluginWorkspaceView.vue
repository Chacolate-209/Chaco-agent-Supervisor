<template>
  <section class="generic-plugin">
    <header class="gp-head">
      <div>
        <span class="gp-eyebrow">PLUGIN / {{ pluginId }}</span>
        <h2>{{ descriptor?.name || pluginId }}</h2>
        <p>{{ descriptor?.description || '已安装的信源插件' }}</p>
      </div>
      <div class="gp-meta">
        <span>{{ descriptor?.version || '—' }}</span>
        <span :class="['gp-status', descriptor?.enabled === false ? 'off' : 'on']">
          {{ descriptor?.enabled === false ? '已停用' : '可用' }}
        </span>
      </div>
    </header>

    <div class="gp-body">
      <aside class="gp-actions">
        <header>动作</header>
        <button
          v-for="action in actions"
          :key="action"
          type="button"
          :class="['gp-action', { active: action === selectedAction }]"
          @click="selectedAction = action"
        >{{ action }}</button>
        <p v-if="!actions.length" class="gp-empty">该插件没有暴露动作</p>
      </aside>

      <div class="gp-run">
        <label class="gp-label">
          <span>参数（JSON）</span>
          <textarea v-model="payloadText" rows="8" spellcheck="false" />
        </label>
        <div class="gp-run-bar">
          <button type="button" class="gp-primary" :disabled="running || !selectedAction" @click="runAction">
            {{ running ? '执行中…' : `执行 ${selectedAction || '动作'}` }}
          </button>
          <button type="button" class="gp-ghost" :disabled="running" @click="payloadText = '{}'">清空</button>
        </div>
        <pre v-if="resultText" class="gp-result">{{ resultText }}</pre>
        <p v-else class="gp-empty">结果会显示在这里</p>
      </div>
    </div>
  </section>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import { message } from 'ant-design-vue'
import {
  listSourceHubActions,
  listSourceHubPlugins,
  runSourceHubAction
} from '@/api/sourceHub'

const props = defineProps({ pluginId: { type: String, required: true } })

const descriptor = ref(null)
const actions = ref([])
const selectedAction = ref('')
const payloadText = ref('{}')
const running = ref(false)
const resultText = ref('')

const load = async () => {
  try {
    const listing = await listSourceHubPlugins({ include_disabled: true })
    const rows = Array.isArray(listing?.plugins) ? listing.plugins : []
    descriptor.value = rows.find((row) => row.plugin_id === props.pluginId) || null
    const result = await listSourceHubActions(props.pluginId)
    actions.value = Array.isArray(result?.actions) ? result.actions : []
    selectedAction.value = actions.value[0] || ''
  } catch (error) {
    message.error(error?.response?.data?.error || error?.message || '读取插件失败')
  }
}

const runAction = async () => {
  if (!selectedAction.value) return
  let payload = {}
  try {
    payload = payloadText.value.trim() ? JSON.parse(payloadText.value) : {}
  } catch {
    message.error('参数不是合法 JSON')
    return
  }
  running.value = true
  resultText.value = ''
  try {
    const data = await runSourceHubAction(props.pluginId, selectedAction.value, payload)
    resultText.value = JSON.stringify(data, null, 2)
  } catch (error) {
    resultText.value = `错误：${error?.response?.data?.error || error?.message || error}`
  } finally {
    running.value = false
  }
}

onMounted(load)
</script>

<style scoped>
.generic-plugin { padding: 24px; color: #d7f7f2; }
.gp-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; border-bottom: 1px solid rgba(128, 255, 231, .16); padding-bottom: 14px; }
.gp-eyebrow { font-size: 11px; letter-spacing: .18em; color: #6fa8a8; }
.gp-head h2 { margin: 4px 0; font-size: 22px; }
.gp-head p { margin: 0; color: #9fc6c2; max-width: 720px; }
.gp-meta { display: flex; gap: 10px; font-size: 12px; color: #8fb3b8; }
.gp-status.on { color: #74f5c8; }
.gp-status.off { color: #f5a874; }
.gp-body { display: grid; grid-template-columns: 220px minmax(0, 1fr); gap: 20px; padding-top: 18px; }
.gp-actions header { font-size: 12px; color: #6fa8a8; margin-bottom: 8px; }
.gp-action { display: block; width: 100%; text-align: left; padding: 8px 10px; margin-bottom: 6px; background: rgba(16, 46, 48, .6); border: 1px solid rgba(128, 255, 231, .12); color: #cdeee8; border-radius: 6px; cursor: pointer; }
.gp-action.active { border-color: #80ffe7; background: rgba(20, 93, 94, .6); }
.gp-label { display: block; font-size: 12px; color: #6fa8a8; }
.gp-label textarea { width: 100%; margin-top: 6px; background: rgba(8, 28, 30, .8); color: #d7f7f2; border: 1px solid rgba(128, 255, 231, .18); border-radius: 6px; padding: 10px; font-family: Consolas, monospace; font-size: 12px; }
.gp-run-bar { display: flex; gap: 10px; margin-top: 10px; }
.gp-primary { padding: 8px 14px; background: #80ffe7; color: #062826; border: 0; border-radius: 6px; font-weight: 600; cursor: pointer; }
.gp-ghost { padding: 8px 14px; background: transparent; color: #9fc6c2; border: 1px solid rgba(128, 255, 231, .24); border-radius: 6px; cursor: pointer; }
.gp-result { margin-top: 14px; max-height: 420px; overflow: auto; padding: 12px; background: rgba(6, 22, 24, .9); border: 1px solid rgba(128, 255, 231, .18); border-radius: 6px; font-size: 12px; white-space: pre-wrap; }
.gp-empty { color: #6f8f93; font-size: 12px; }
</style>
