<template>
  <div class="scheduled-agent-thread">
    <div class="thread-toolbar">
      <button type="button" class="text-button" @click="$emit('back')">返回列表</button>
      <div class="thread-meta">
        <span class="slot">{{ displayName || agentSlotId }}</span>
        <span v-if="kind" class="kind">{{ kindLabel }}</span>
        <span class="state" :class="{ running }">{{ stateLabel }}</span>
      </div>
    </div>

    <div v-if="isCli && running && !supportsLive" class="live-unsupported">
      系统暂不支持此cli输出解析
    </div>
    <CliTerminalTranscript
      v-else-if="isCli && running"
      class="thread-terminal"
      :provider="provider"
      :messages="messages"
      :events="terminalEvents"
      :running="running"
      :run-id="cliRunId"
    />
    <NativeCliTerminal
      v-else-if="isCli"
      class="thread-terminal"
      :conversation-id="conversationId"
      :agent-slot-id="agentSlotId"
      :provider="provider"
      :running="running"
      :native-bound="nativeBound"
      :allow-fresh-session="isFreshDirectSlot"
      :thread-status="threadStatus"
      @refresh="$emit('refresh')"
    />
    <CliTerminalTranscript
      v-else
      class="thread-terminal"
      :provider="provider || kind"
      :messages="messages"
      :events="terminalEvents"
      :running="running"
    />
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import CliTerminalTranscript from '@/components/CliTerminalTranscript.vue'
import NativeCliTerminal from '@/components/NativeCliTerminal.vue'

const props = defineProps({
  conversationId: { type: String, default: '' },
  agentSlotId: { type: String, default: '' },
  displayName: { type: String, default: '' },
  kind: { type: String, default: '' },
  provider: { type: String, default: '' },
  cliRunId: { type: String, default: '' },
  cliRunIds: { type: Array, default: () => [] },
  messages: { type: Array, default: () => [] },
  running: { type: Boolean, default: false },
  nativeBound: { type: Boolean, default: false },
  threadStatus: { type: String, default: '' }
})

defineEmits(['back', 'refresh'])

const terminalEvents = ref([])
const isCli = computed(() => String(props.kind || '').toLowerCase() === 'cli')
const LIVE_PARSED_PROVIDERS = new Set(['claude', 'codex', 'opencode'])
const supportsLive = computed(() => LIVE_PARSED_PROVIDERS.has(String(props.provider || '').toLowerCase()))
const isFreshDirectSlot = computed(() => /\.u[0-9a-f]{6}$/.test(String(props.agentSlotId || '')))
let terminalSources = []
const kindLabel = computed(() => {
  const value = String(props.kind || '').toLowerCase()
  if (value === 'toolkit') return '内置 Toolkit'
  if (value === 'cli') return `原生 CLI${props.provider ? ` · ${props.provider}` : ''}`
  return props.kind
})
const stateLabel = computed(() => {
  if (props.running) return '后台调度中 · 禁止输入'
  const status = String(props.threadStatus || '').toLowerCase()
  if (status === 'completed') return '已完成'
  if (status === 'completed_with_warnings') return '降级完成'
  if (['failed', 'error'].includes(status)) return '执行异常'
  if (status === 'recovered') return '历史恢复'
  if (props.nativeBound) return '会话已绑定'
  return '等待调度'
})

const disconnectTerminal = () => {
  terminalSources.forEach((source) => source.close())
  terminalSources = []
}

// Both toolkit and background CLI runs replay the durable event stream.  The
// CLI also owns a native TUI for interactive sessions, but background dispatch
// has no terminal window, so this transcript is its only live view.
const connectDispatchTranscript = (runId, runIds = []) => {
  disconnectTerminal()
  terminalEvents.value = []
  const ids = [...new Set([...runIds, runId].map((item) => String(item || '').trim()).filter(Boolean))]
  ids.forEach((id) => {
    const source = new EventSource(`/api/agent/cli-runs/${encodeURIComponent(id)}/events?after=0`)
    terminalSources.push(source)
    source.addEventListener('cli_event', (event) => {
      try {
        const payload = JSON.parse(event.data || '{}')
        if (!payload?.text || !terminalSources.includes(source)) return
        const key = `${payload?.run_id || id}:${payload?.seq || 0}`
        if (terminalEvents.value.some((item) => `${item?.run_id || id}:${item?.seq || 0}` === key)) return
        terminalEvents.value.push(payload)
        terminalEvents.value.sort((a, b) => Number(a?.timestamp || 0) - Number(b?.timestamp || 0))
      } catch (error) {
        console.warn('parse dispatch terminal event failed', error)
      }
    })
    source.onerror = () => {
      source.close()
      terminalSources = terminalSources.filter((item) => item !== source)
    }
  })
}

watch(
  [
    () => props.kind,
    () => isCli.value,
    () => props.cliRunId,
    () => (props.cliRunIds || []).map((item) => String(item || '').trim()).join('|')
  ],
  () => connectDispatchTranscript(props.cliRunId, props.cliRunIds),
  { immediate: true }
)

onBeforeUnmount(disconnectTerminal)
</script>

<style scoped>
.live-unsupported {
  flex: 1;
  display: grid;
  place-items: center;
  border: 1px solid rgba(135, 168, 205, .24);
  border-radius: 12px;
  background: #080d15;
  color: #8fa8c1;
  font-size: 13px;
}

.scheduled-agent-thread {
  display: flex;
  flex: 1;
  flex-direction: column;
  min-height: 0;
  gap: 8px;
}

.thread-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.text-button {
  border: none;
  padding: 4px 0;
  color: rgba(126, 200, 255, 0.95);
  font-size: 12px;
  font-weight: 700;
  background: transparent;
  cursor: pointer;
}

.thread-meta {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 8px;
  min-width: 0;
  color: rgba(255, 255, 255, 0.55);
  font-size: 11px;
}

.slot {
  overflow: hidden;
  color: rgba(255, 255, 255, 0.92);
  font-weight: 700;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.kind,
.state {
  flex: 0 0 auto;
  border: 1px solid rgba(94, 234, 212, 0.18);
  border-radius: 999px;
  padding: 3px 7px;
}

.state.running {
  border-color: rgba(251, 191, 36, 0.34);
  color: #fcd34d;
}

.thread-terminal {
  flex: 1;
  min-height: 0;
}
</style>
