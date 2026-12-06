<template>
  <CliTerminalTranscript
    :provider="provider"
    :events="displayEvents"
    :running="running"
    :run-id="runId"
    controllable
  />
</template>

<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import CliTerminalTranscript from './CliTerminalTranscript.vue'

const props = defineProps({
  runId: { type: String, default: '' },
  provider: { type: String, default: '' },
  initialText: { type: String, default: '' }
})

const events = ref([])
const lastSequence = ref(0)
const finished = ref(false)
let source = null
let reconnectTimer = null
let disposed = false

const terminalStates = new Set(['completed', 'failed', 'cancelled'])
const running = computed(() => Boolean(props.runId) && !finished.value)
const fallbackEvents = computed(() => {
  const text = String(props.initialText || '').trim()
  return text ? [{ type: 'output', channel: 'stdout', text, seq: 0 }] : []
})
const displayEvents = computed(() => (props.runId ? events.value : fallbackEvents.value))

const stopSource = () => {
  if (source) {
    source.close()
    source = null
  }
}

const clearReconnect = () => {
  if (reconnectTimer) {
    window.clearTimeout(reconnectTimer)
    reconnectTimer = null
  }
}

const scheduleReconnect = () => {
  clearReconnect()
  if (disposed || finished.value || !props.runId) return
  reconnectTimer = window.setTimeout(() => {
    reconnectTimer = null
    connect()
  }, 1200)
}

const acceptEvent = (event) => {
  const sequence = Number(event?.seq || 0)
  if (sequence > 0 && sequence <= lastSequence.value) return
  if (sequence > 0) lastSequence.value = sequence
  events.value.push(event)
  if (terminalStates.has(String(event?.status || '').toLowerCase())) {
    finished.value = true
    clearReconnect()
    stopSource()
  }
}

const connect = () => {
  if (disposed || finished.value || !props.runId || source) return

  const currentSource = new EventSource(
    `/api/agent/cli-runs/${encodeURIComponent(props.runId)}/events?after=${lastSequence.value}`
  )
  source = currentSource
  currentSource.addEventListener('cli_event', (message) => {
    try {
      acceptEvent(JSON.parse(message.data))
    } catch (error) {
      console.warn('无法解析 CLI 终端事件', error)
    }
  })
  currentSource.onerror = () => {
    if (source !== currentSource) return
    stopSource()
    scheduleReconnect()
  }
}

const reset = () => {
  clearReconnect()
  stopSource()
  events.value = []
  lastSequence.value = 0
  finished.value = false
  connect()
}

watch(() => props.runId, reset, { immediate: true })

onBeforeUnmount(() => {
  disposed = true
  clearReconnect()
  stopSource()
})
</script>
