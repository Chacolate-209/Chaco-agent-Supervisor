<template>
  <div class="remote-tui">
    <div class="remote-tui-bar">
      <span class="dot" :class="stateClass" />
      <span class="label">{{ title }}</span>
      <span class="spacer" />
      <button type="button" class="ghost" @click="reconnect" :disabled="connecting">重连</button>
      <button type="button" class="ghost" @click="close" :disabled="connecting">关闭</button>
    </div>
    <div ref="host" class="remote-tui-host" />
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { Terminal } from '@xterm/xterm'
import { FitAddon } from '@xterm/addon-fit'
import '@xterm/xterm/css/xterm.css'
import { openChildTerminal } from '@/api/children'

const props = defineProps({
  childId: { type: String, required: true },
  cliId: { type: String, default: 'opencode' },
  rows: { type: Number, default: 30 },
  cols: { type: Number, default: 100 }
})
const emit = defineEmits(['closed', 'session'])

const host = ref(null)
const state = ref('idle')
const connecting = ref(false)
let terminal = null
let fitAddon = null
let socket = null
let resizeObserver = null

const title = computed(() => `${props.cliId} · 远程 TUI`)
const stateClass = computed(() => ({ ready: state.value === 'open', busy: connecting.value, error: state.value === 'error' }))

const send = (payload) => {
  if (socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify(payload))
}

const disconnect = () => {
  if (!socket) return
  const current = socket
  socket = null
  current.onopen = null
  current.onmessage = null
  current.onerror = null
  current.onclose = null
  try { current.close() } catch (error) { /* ignore */ }
}

const connect = async () => {
  if (connecting.value) return
  connecting.value = true
  state.value = 'connecting'
  disconnect()
  try {
    const info = await openChildTerminal(props.childId, {
      cli_id: props.cliId,
      rows: terminal?.rows || props.rows,
      cols: terminal?.cols || props.cols
    })
    if (!info?.success) throw new Error(info?.error || '远程终端启动失败')
    emit('session', { terminalId: info.terminal_id, folder: info.folder || '' })
    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
    const url = `${protocol}//${window.location.host}/api/agent/children/${encodeURIComponent(props.childId)}/terminal/${encodeURIComponent(info.terminal_id)}/ws?ticket=${encodeURIComponent(info.ticket)}`
    const ws = new WebSocket(url)
    socket = ws
    ws.onopen = () => {
      state.value = 'open'
      send({ type: 'resize', rows: terminal?.rows || props.rows, cols: terminal?.cols || props.cols })
      terminal?.focus()
    }
    ws.onmessage = (event) => {
      try {
        const payload = JSON.parse(event.data || '{}')
        if (payload.type === 'output') terminal?.write(String(payload.data || ''))
        else if (payload.type === 'ready') state.value = 'open'
        else if (payload.type === 'exit') {
          terminal?.write(`\r\n[远程 CLI 已退出${payload.code == null ? '' : `（${payload.code}）`}]\r\n`)
          state.value = 'idle'
        }
      } catch (error) { /* ignore malformed frame */ }
    }
    ws.onerror = () => { state.value = 'error' }
    ws.onclose = () => { if (state.value === 'open') state.value = 'idle' }
  } catch (error) {
    state.value = 'error'
    terminal?.write(`\r\n[${error?.message || '连接失败'}]\r\n`)
  } finally {
    connecting.value = false
  }
}

const reconnect = () => connect()
const close = () => {
  send({ type: 'close' })
  disconnect()
  emit('session', null)
  emit('closed')
}

onMounted(async () => {
  terminal = new Terminal({
    cursorBlink: true,
    fontSize: 13,
    scrollback: 4000,
    theme: { background: '#071018', foreground: '#dbeafe', cursor: '#d6b564' }
  })
  fitAddon = new FitAddon()
  terminal.loadAddon(fitAddon)
  terminal.open(host.value)
  terminal.onData((data) => send({ type: 'input', data }))
  resizeObserver = new ResizeObserver(() => {
    try { fitAddon.fit() } catch (error) { return }
    send({ type: 'resize', rows: terminal.rows, cols: terminal.cols })
  })
  resizeObserver.observe(host.value)
  await connect()
})

onBeforeUnmount(() => {
  resizeObserver?.disconnect()
  disconnect()
  terminal?.dispose()
  terminal = null
})
</script>

<style scoped>
.remote-tui {
  display: flex;
  flex-direction: column;
  min-height: 320px;
  border: 1px solid rgba(var(--command-gold-rgb), .3);
  border-radius: 12px;
  background: #071018;
  overflow: hidden;
}

.remote-tui-bar {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 6px 10px;
  font-size: 12px;
  color: #bcecff;
  background: rgba(9, 20, 32, .95);
  border-bottom: 1px solid rgba(125, 211, 252, .18);
}

.remote-tui-bar .spacer { flex: 1; }
.remote-tui-bar .dot { width: 8px; height: 8px; border-radius: 50%; background: #64748b; }
.remote-tui-bar .dot.ready { background: #4ade80; }
.remote-tui-bar .dot.busy { background: #fbbf24; }
.remote-tui-bar .dot.error { background: #f87171; }

.remote-tui-bar button {
  border: 1px solid rgba(125, 211, 252, .25);
  border-radius: 6px;
  background: transparent;
  color: #9fd6ff;
  padding: 2px 8px;
  cursor: pointer;
  font-size: 12px;
}

.remote-tui-host {
  flex: 1;
  min-height: 280px;
  padding: 6px 8px;
}
</style>
