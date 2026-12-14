<template>
  <section class="cli-terminal" :class="{ 'is-running': running, 'is-compact': compact }">
    <header v-if="!compact" class="terminal-header">
      <span class="terminal-lights" aria-hidden="true"><i></i><i></i><i></i></span>
      <strong>{{ providerLabel }}</strong>
      <span class="terminal-cwd" :title="workspace">{{ workspace || 'Chaco workspace' }}</span>
      <button
        v-if="controllable && running && runId"
        type="button"
        class="terminal-stop"
        :disabled="stopping"
        @click="stopRun"
      >{{ stopping ? 'stopping' : 'stop' }}</button>
      <span class="terminal-state" :class="{ running }">{{ running ? 'running' : 'ready' }}</span>
    </header>

    <div ref="scrollRef" class="terminal-body" aria-live="polite">
      <div v-if="!entries.length" class="terminal-empty">{{ running ? '等待 CLI 输出…' : '暂无终端输出' }}</div>
      <div v-for="entry in entries" :key="entry.key" class="terminal-line" :class="entry.kind">
        <span class="terminal-prefix">{{ entry.prefix }}</span>
        <pre>{{ entry.text }}</pre>
      </div>
      <div v-if="running" class="terminal-line cursor-line"><span class="terminal-prefix">›</span><span class="cursor"></span></div>
    </div>
  </section>
</template>

<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import api from '@/api'
import { formatCliTerminalText } from '@/utils/cliOutputFormatter'

const props = defineProps({
  provider: { type: String, default: '' },
  workspace: { type: String, default: '' },
  messages: { type: Array, default: () => [] },
  events: { type: Array, default: () => [] },
  running: { type: Boolean, default: false },
  runId: { type: String, default: '' },
  controllable: { type: Boolean, default: false },
  compact: { type: Boolean, default: false },
  stopBase: { type: String, default: '/agent/cli-runs' }
})

const scrollRef = ref(null)
const stopping = ref(false)
const providerLabel = computed(() => String(props.provider || 'CLI').replace(/^./, (char) => char.toUpperCase()))

const entries = computed(() => {
  const output = (props.events || []).map((event) => {
    const type = String(event?.type || 'output')
    const channel = String(event?.channel || 'system')
    const normalizedType = String(event?.normalized_type || '')
    const isStatus = type === 'status' || (type === 'lifecycle' && !['error', 'final'].includes(normalizedType))
    const isError = channel === 'stderr' || normalizedType === 'error'
    return {
      key: `event-${event?.run_id || 'run'}-${event?.seq || `${type}-${event?.timestamp}`}`,
      kind: isStatus ? 'status' : (isError ? 'stderr' : 'stdout'),
      prefix: isStatus ? '•' : (isError ? '!' : '$'),
      text: formatCliTerminalText(event?.display_text || event?.text || '', { protocolEvent: true })
    }
  }).filter((item) => item.text)
  const liveReplyTexts = new Set(
    output
      .filter((item) => item.kind === 'stdout')
      .map((item) => item.text.replace(/\s+/g, ' ').trim())
  )
  const history = (props.messages || []).map((item, index) => ({
    key: `message-${item.id || index}`,
    kind: item.role === 'user' ? 'input' : 'reply',
    prefix: item.role === 'user' ? '›' : '◆',
    text: formatCliTerminalText(item.content || item.text || '')
  })).filter((item) => (
    item.text
    && !(item.kind === 'reply' && liveReplyTexts.has(item.text.replace(/\s+/g, ' ').trim()))
  ))
  return [...history, ...output]
})

const scrollToBottom = async () => {
  await nextTick()
  if (scrollRef.value) scrollRef.value.scrollTop = scrollRef.value.scrollHeight
}

const stopRun = async () => {
  if (!props.runId || stopping.value) return
  stopping.value = true
  try {
    await api.post(`${props.stopBase}/${encodeURIComponent(props.runId)}/stop`, { reason: 'user_requested_from_terminal' })
  } finally {
    stopping.value = false
  }
}

watch(entries, scrollToBottom, { deep: true })
watch(() => props.running, scrollToBottom)
</script>

<style scoped>
.cli-terminal { min-height: 0; display: flex; flex-direction: column; overflow: hidden; border: 1px solid rgba(135, 168, 205, .24); border-radius: 12px; background: #080d15; box-shadow: inset 0 1px rgba(255,255,255,.04), 0 14px 36px rgba(0,0,0,.26); color: #c8d5e5; font: 13px/1.58 ui-monospace, SFMono-Regular, Consolas, "Cascadia Mono", monospace; }
.terminal-header { display: flex; align-items: center; gap: 9px; min-height: 38px; padding: 0 12px; border-bottom: 1px solid rgba(135,168,205,.15); color: #dce8f8; background: linear-gradient(180deg, #172334, #101925); font-family: Inter, "Segoe UI", sans-serif; font-size: 12px; }
.terminal-lights { display: inline-flex; gap: 5px; } .terminal-lights i { width: 8px; height: 8px; border-radius: 50%; background: #53677f; } .terminal-lights i:first-child { background: #8ba6bd; } .terminal-lights i:nth-child(2) { background: #d6b564; } .terminal-lights i:last-child { background: #d7dee5; }
.terminal-cwd { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: #7993b1; }
.terminal-state { margin-left: auto; color: #74869d; text-transform: uppercase; font-size: 10px; letter-spacing: .08em; } .terminal-state.running { color: #d6b564; }
.terminal-stop { margin-left: auto; border: 1px solid rgba(214,181,100,.5); padding: 2px 8px; color: #d6b564; background: rgba(214,181,100,.08); font: inherit; font-size: 10px; text-transform: uppercase; cursor: pointer; } .terminal-stop:disabled { opacity: .55; cursor: wait; } .terminal-stop + .terminal-state { margin-left: 0; }
.terminal-body { flex: 1; overflow: auto; padding: 13px 14px 18px; max-height: 62vh; scrollbar-color: #405670 transparent; }
.is-compact .terminal-body { min-height: 0; max-height: none; }
.terminal-line { display: flex; gap: 10px; align-items: flex-start; margin: 1px 0; } .terminal-prefix { flex: 0 0 11px; font-weight: 700; color: #5f7895; user-select: none; } .terminal-line pre { flex: 1; min-width: 0; margin: 0; white-space: pre-wrap; overflow-wrap: anywhere; font: inherit; }
.terminal-line.input { margin-top: 11px; color: #eef6ff; } .terminal-line.input .terminal-prefix { color: #8fb6d6; } .terminal-line.reply { color: #d6e5f5; margin: 7px 0 13px; } .terminal-line.reply .terminal-prefix { color: #d6b564; }
.terminal-line.stdout { color: #b9c8d9; } .terminal-line.stdout .terminal-prefix { color: #7196bd; } .terminal-line.stderr { color: #d8c189; } .terminal-line.stderr .terminal-prefix { color: #d6b564; } .terminal-line.status { color: #8fa8c1; margin-top: 8px; } .terminal-line.status .terminal-prefix { color: #f1c96d; }
.terminal-empty { color: #6d8198; } .cursor-line { margin-top: 5px; } .cursor { display: inline-block; width: 7px; height: 16px; background: #d6b564; animation: blink 1s step-end infinite; } @keyframes blink { 50% { opacity: 0; } }
</style>
