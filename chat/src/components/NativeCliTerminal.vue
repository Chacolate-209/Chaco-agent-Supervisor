<template>
  <div class="native-cli-terminal">
    <div ref="terminalHost" class="terminal-host" />
    <div v-if="overlayText" class="terminal-overlay">
      <span class="state-dot" :class="stateClass" />
      <span>{{ overlayText }}</span>
      <button
        v-if="canRetry"
        type="button"
        class="retry-button"
        @click="connectNativeTerminal"
      >
        重试
      </button>
    </div>
  </div>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { Terminal } from '@xterm/xterm'
import { FitAddon } from '@xterm/addon-fit'
import '@xterm/xterm/css/xterm.css'

import { closeAgentTerminal, openAgentTerminal } from '@/api/scheduledAgents'
import { closeAgentWorkbenchTerminal, openAgentWorkbenchTerminal } from '@/api/agentWorkbench'

const props = defineProps({
  conversationId: { type: String, required: true },
  agentSlotId: { type: String, required: true },
  provider: { type: String, default: '' },
  running: { type: Boolean, default: false },
  nativeBound: { type: Boolean, default: false },
  allowFreshSession: { type: Boolean, default: false },
  threadStatus: { type: String, default: '' },
  mode: { type: String, default: 'agent' },
  agentId: { type: String, default: '' },
  taskId: { type: String, default: '' },
  runningHint: { type: String, default: '' },
  emptyHint: { type: String, default: '' }
})

const emit = defineEmits(['refresh', 'state-change'])
const terminalHost = ref(null)
const state = ref('idle')
const errorText = ref('')
let terminal = null
let fitAddon = null
let socket = null
let resizeObserver = null
let opening = false
let disposed = false
let intentionallyClosing = false
let openedTerminal = null

const isRole = computed(() => props.mode === 'role')

const overlayText = computed(() => {
  if (props.running || state.value === 'background_running') {
    return props.runningHint || '主管正在后台调度，终端暂时只读；完成后会自动进入原生会话。'
  }
  if (state.value === 'opening') return '正在恢复原生 CLI 会话…'
  if (state.value === 'error') return errorText.value || '原生终端连接失败'
  if (!props.nativeBound) {
    if (props.allowFreshSession) return ''
    if (props.emptyHint) return props.emptyHint
    const status = String(props.threadStatus || '').toLowerCase()
    if (['completed', 'completed_with_warnings', 'failed', 'error', 'recovered'].includes(status)) {
      return '这是一条未绑定原生会话的旧任务记录，无法确定 resume ID；重新调度一次该 CLI 后即可进入 TUI。'
    }
    return '尚未绑定可恢复的 CLI 会话。'
  }
  return ''
})

const canRetry = computed(() => state.value === 'error' && !props.running && props.nativeBound)
const stateClass = computed(() => ({
  busy: props.running || state.value === 'background_running' || state.value === 'opening',
  error: state.value === 'error',
  ready: state.value === 'interactive_attached'
}))

function writeStatus(text) {
  if (!terminal || !text) return
  terminal.writeln(`\r\n\x1b[38;5;45m[Chaco]\x1b[0m ${text}`)
}

function websocketUrl(terminalId, ticket) {
  const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
  const host = window.location.host || '127.0.0.1:7000'
  return `${protocol}//${host}/api/agent/terminals/${encodeURIComponent(terminalId)}/ws?ticket=${encodeURIComponent(ticket)}`
}

function sendResize() {
  if (!terminal || !fitAddon) return
  try {
    fitAddon.fit()
  } catch (_error) {
    return
  }
  if (socket?.readyState === WebSocket.OPEN) {
    socket.send(JSON.stringify({ type: 'resize', rows: terminal.rows, cols: terminal.cols }))
  }
}

function closeSocket() {
  if (!socket) return
  const current = socket
  socket = null
  current.onopen = null
  current.onmessage = null
  current.onerror = null
  current.onclose = null
  try {
    current.close()
  } catch (_error) {
    // already closed
  }
}

async function connectNativeTerminal() {
  if (disposed || opening || props.running || (!props.nativeBound && !props.allowFreshSession)) return
  opening = true
  errorText.value = ''
  state.value = 'opening'
  emit('state-change', state.value)
  closeSocket()
  const target = { agentId: props.agentId, conversationId: props.conversationId, slot: props.agentSlotId, role: isRole.value }
  try {
    await nextTick()
    if (disposed) return
    sendResize()
    const result = isRole.value
      ? await openAgentWorkbenchTerminal(props.agentId, {
          conversation_id: props.conversationId,
          rows: terminal?.rows || 30,
          cols: terminal?.cols || 100
        })
      : await openAgentTerminal(props.conversationId, props.agentSlotId, {
          task_id: props.taskId || undefined,
          rows: terminal?.rows || 30,
          cols: terminal?.cols || 100
        })
    if (disposed) {
      if (result?.ready) {
        if (target.role) await closeAgentWorkbenchTerminal(target.agentId, target.conversationId)
        else await closeAgentTerminal(target.conversationId, target.slot, result.terminal_id)
      }
      return
    }
    if (!result?.ready) {
      state.value = result?.state || 'background_running'
      emit('state-change', state.value)
      return
    }
    openedTerminal = { ...target, id: result.terminal_id }
    const ws = new WebSocket(websocketUrl(result.terminal_id, result.ticket))
    socket = ws
    ws.onopen = () => {
      if (socket !== ws) return
      state.value = 'interactive_attached'
      emit('state-change', state.value)
      sendResize()
      terminal?.focus()
    }
    ws.onmessage = (event) => {
      if (socket !== ws) return
      try {
        const payload = JSON.parse(event.data || '{}')
        if (payload.type === 'output') {
          terminal?.write(String(payload.data || ''))
        } else if (payload.type === 'exit') {
          writeStatus(`CLI 已退出${payload.code == null ? '' : `（code ${payload.code}）`}`)
          state.value = 'idle'
          emit('state-change', state.value)
          emit('refresh')
        } else if (payload.type === 'error') {
          throw new Error(payload.message || 'PTY 连接失败')
        }
      } catch (error) {
        errorText.value = error?.message || '终端数据读取失败'
        state.value = 'error'
        emit('state-change', state.value)
      }
    }
    ws.onerror = () => {
      if (socket !== ws || intentionallyClosing) return
      errorText.value = '终端 WebSocket 连接失败'
      state.value = 'error'
      emit('state-change', state.value)
    }
    ws.onclose = () => {
      if (socket !== ws) return
      socket = null
      if (!intentionallyClosing && state.value === 'interactive_attached') {
        state.value = 'idle'
        emit('state-change', state.value)
        emit('refresh')
      }
    }
  } catch (error) {
    errorText.value = error?.response?.data?.message || error?.message || '原生终端启动失败'
    state.value = 'error'
    emit('state-change', state.value)
  } finally {
    opening = false
  }
}

function resetForBackground() {
  closeSocket()
  state.value = 'background_running'
  emit('state-change', state.value)
}

watch(
  () => props.running,
  (running, wasRunning) => {
    if (running) {
      resetForBackground()
      return
    }
    // This is the only refresh required after dispatch: the parent has
    // already polled the updated thread, so attach the native TUI directly.
    if (wasRunning) emit('refresh')
    connectNativeTerminal()
  }
)

watch(
  [() => props.running, state],
  ([running, currentState]) => {
    if (terminal) {
      terminal.options.disableStdin = !!running || currentState !== 'interactive_attached'
    }
  }
)

watch(
  () => [props.conversationId, props.agentSlotId, props.nativeBound, props.mode, props.agentId],
  () => {
    closeSocket()
    state.value = props.running ? 'background_running' : 'idle'
    connectNativeTerminal()
  }
)

onMounted(() => {
  terminal = new Terminal({
    disableStdin: true,
    convertEol: false,
    cursorBlink: true,
    cursorStyle: 'bar',
    fontFamily: 'Cascadia Mono, Consolas, monospace',
    fontSize: 13,
    lineHeight: 1.18,
    scrollback: 5000,
    theme: {
      background: '#071018',
      foreground: '#dbeafe',
      cursor: '#d6b564',
      selectionBackground: '#164e63aa',
      black: '#071018',
      brightBlack: '#64748b'
    }
  })
  fitAddon = new FitAddon()
  terminal.loadAddon(fitAddon)
  terminal.open(terminalHost.value)
  terminal.onData((data) => {
    if (props.running || state.value !== 'interactive_attached') return
    if (socket?.readyState === WebSocket.OPEN) {
      socket.send(JSON.stringify({ type: 'input', data }))
    }
  })
  resizeObserver = new ResizeObserver(sendResize)
  resizeObserver.observe(terminalHost.value)
  sendResize()
  if (props.running) resetForBackground()
  else connectNativeTerminal()
})

onBeforeUnmount(async () => {
  disposed = true
  intentionallyClosing = true
  resizeObserver?.disconnect()
  closeSocket()
  terminal?.dispose()
  terminal = null
  try {
    if (isRole.value) await closeAgentWorkbenchTerminal(props.agentId, props.conversationId)
    else if (openedTerminal) await closeAgentTerminal(openedTerminal.conversationId, openedTerminal.slot, openedTerminal.id)
  } catch (_error) {
    // Server shutdown/navigation should not block component teardown.
  }
})
</script>

<style scoped>
.native-cli-terminal {
  position: relative;
  flex: 1;
  min-height: 360px;
  overflow: hidden;
  border: 1px solid rgba(94, 234, 212, 0.2);
  border-radius: 12px;
  background: #071018;
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.04);
}

.terminal-host {
  position: absolute;
  inset: 10px 8px 8px 10px;
}

.terminal-overlay {
  position: absolute;
  inset: 0;
  z-index: 2;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 9px;
  padding: 24px;
  color: rgba(226, 232, 240, 0.78);
  font-size: 12px;
  text-align: center;
  background: rgba(7, 16, 24, 0.9);
  backdrop-filter: blur(4px);
}

.state-dot {
  width: 8px;
  height: 8px;
  flex: 0 0 auto;
  border-radius: 50%;
  background: #64748b;
}

.state-dot.busy {
  background: #fbbf24;
  box-shadow: 0 0 12px rgba(251, 191, 36, 0.65);
}

.state-dot.error {
  background: #d6b564;
}

.state-dot.ready {
  background: #8fb6d6;
}

.retry-button {
  border: 1px solid rgba(94, 234, 212, 0.34);
  border-radius: 999px;
  padding: 5px 11px;
  color: #8fb6d6;
  background: rgba(15, 118, 110, 0.18);
  cursor: pointer;
}

:deep(.xterm),
:deep(.xterm-viewport) {
  height: 100%;
}

:deep(.xterm-viewport) {
  scrollbar-color: rgba(94, 234, 212, 0.35) transparent;
  scrollbar-width: thin;
}
</style>
