<template>
  <section class="dispatch-terminal" aria-label="调度终端">
    <header class="dispatch-bar">
      <button ref="backButton" class="dispatch-action" type="button" @click="$emit('back')">← 返回主管</button>
      <div class="dispatch-heading">
        <CliBrandIcon :provider="provider" size="sm" />
        <strong :title="title">{{ title }}</strong>
        <span class="dispatch-state" :data-running="running">{{ statusLabel }}</span>
      </div>
      <button v-if="takeover || canTakeOver" class="dispatch-action" type="button" @click="takeover = !takeover">
        {{ takeover ? '退出接管' : '接管终端' }}
      </button>
    </header>
    <label v-if="attempts.length > 1" class="dispatch-history">
      <span>执行记录</span>
      <select v-model="attemptId" @change="selectAttempt">
        <option v-for="(attempt, index) in attempts" :key="attempt.task_id" :value="attempt.task_id">
          {{ index + 1 }} · {{ attempt.selection?.selected_target || '执行' }} · {{ statusText(attempt.status) }}
        </option>
      </select>
    </label>
    <div v-if="error" class="dispatch-empty" role="alert">
      {{ error }}
      <button class="dispatch-action" type="button" @click="initialize">重试</button>
    </div>
    <NativeCliTerminal
      v-else-if="takeover && slot"
      class="dispatch-output"
      :key="`${slot}:${attemptId}`"
      :conversation-id="conversationId"
      :agent-slot-id="slot"
      :task-id="attemptId"
      :provider="provider"
      :running="running"
      :native-bound="Boolean(thread.native_bound)"
      :allow-fresh-session="freshDirect"
      :thread-status="thread.status || ''"
      @refresh="refresh"
    />
    <div v-else-if="loading || !slot" class="dispatch-empty" role="status">
      {{ loading ? '正在加载执行记录…' : '这个任务包还没有执行记录。' }}
    </div>
    <CliTerminalTranscript
      v-else
      class="dispatch-output"
      :provider="provider"
      :messages="messages"
      :events="events"
      :running="running"
      :run-id="runId"
      :compact="true"
    />
  </section>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { getAgentThread, getTaskPackage } from '@/api/scheduledAgents'
import CliBrandIcon from '@/components/cli/CliBrandIcon.vue'
import CliTerminalTranscript from '@/components/CliTerminalTranscript.vue'
import NativeCliTerminal from '@/components/NativeCliTerminal.vue'

const props = defineProps({
  conversationId: { type: String, required: true },
  selection: { type: Object, required: true }
})
defineEmits(['back'])
defineExpose({ openFromDesktopPet })

const agent = props.selection.agent || {}
const backButton = ref(null)
const slot = ref(agent.agent_slot_id || '')
const attemptId = ref(agent.last_task_id || '')
const turnId = ref(agent.last_turn_id || '')
const attempts = ref([])
const thread = ref({})
const messages = ref([])
const events = ref([])
const takeover = ref(false)
const autoTakeoverPending = ref(Boolean(props.selection.fromDesktopPet && props.selection.allowTakeover && !props.selection.fromAttention))
const loading = ref(true)
const error = ref('')
let loadVersion = 0
let poll = null

const freshDirect = computed(() => !turnId.value && /\.u[0-9a-f]{6}$/.test(slot.value))
const provider = computed(() => thread.value.provider_name || agent.provider_name || agent.kind || 'cli')
const title = computed(() => props.selection.title || agent.last_task_title || agent.display_name || 'CLI 终端')
const runId = computed(() => props.selection.pinnedRunId || thread.value.cli_run_id || '')
const status = computed(() => (props.selection.fromAttention ? agent.status : thread.value.status) || agent.status || '')
const running = computed(() => ['running', 'starting', 'queued'].includes(status.value))
const interactiveState = computed(() => ['interactive_ready', 'interactive_attached'].includes(String(status.value || '').toLowerCase()))
const statusText = (state) => ({
  running: '运行中', starting: '启动中', queued: '排队中', completed: '已完成',
  completed_with_warnings: '完成（有警告）', waiting_decision: '待决策', needs_user_input: '需要输入', failed: '失败',
  error: '失败', cancelled: '已取消', interrupted: '已中断', recovered: '已恢复',
  interactive_attached: '手动接管', interactive_ready: '手动接管'
})[state] || '就绪'
const statusLabel = computed(() => takeover.value ? '手动接管' : statusText(status.value))
const canTakeOver = computed(() =>
  props.selection.allowTakeover !== false && !props.selection.packageId &&
  !loading.value && thread.value.kind === 'cli' && !running.value &&
  (freshDirect.value || (interactiveState.value && (!attemptId.value || thread.value.current_attempt)) ||
    (thread.value.native_bound && (thread.value.current_attempt || !turnId.value)))
)

function openFromDesktopPet() {
  if (takeover.value) return
  if (canTakeOver.value) takeover.value = true
  else autoTakeoverPending.value = true
}

watch(canTakeOver, (ready) => {
  if (ready && autoTakeoverPending.value) {
    autoTakeoverPending.value = false
    openFromDesktopPet()
  }
})

async function refresh() {
  if (!slot.value) return
  const version = ++loadVersion
  try {
    const response = await getAgentThread(props.conversationId, slot.value, {
      limit: 160,
      include_native: 0,
      turn_id: turnId.value || undefined,
      task_id: attemptId.value || undefined
    })
    if (version !== loadVersion) return
    const data = response?.data || response || {}
    thread.value = data.thread || {}
    messages.value = Array.isArray(data.messages) ? data.messages : []
    error.value = ''
  } catch (err) {
    if (version === loadVersion && loading.value) error.value = err?.response?.data?.message || '执行记录加载失败。'
  } finally {
    if (version === loadVersion) loading.value = false
  }
}

function selectAttempt() {
  const attempt = attempts.value.find(item => item.task_id === attemptId.value)
  if (!attempt) return
  thread.value = {}
  messages.value = []
  slot.value = attempt.agent_slot_id || ''
  turnId.value = attempt.turn_id || ''
  loading.value = true
  if (slot.value) void refresh()
  else loading.value = false
}

async function initialize() {
  error.value = ''
  loading.value = true
  if (props.selection.packageId) {
    const version = ++loadVersion
    try {
      const response = await getTaskPackage(props.conversationId, props.selection.packageId)
      if (version !== loadVersion) return
      const data = response?.data || response || {}
      attempts.value = (data.package?.turns || []).filter(item => item.task_id && item.agent_slot_id)
      const latest = attempts.value.at(-1)
      if (latest) {
        attemptId.value = latest.task_id
        selectAttempt()
        return
      }
    } catch (err) {
      if (version === loadVersion) error.value = err?.response?.data?.message || '任务包记录加载失败。'
    }
    if (version === loadVersion) loading.value = false
    return
  }
  await refresh()
  const historyPackageId = props.selection.historyPackageId
  if (historyPackageId && attemptId.value) {
    try {
      const response = await getTaskPackage(props.conversationId, historyPackageId)
      const data = response?.data || response || {}
      const turns = (data.package?.turns || []).filter(item => item.task_id && item.agent_slot_id)
      if (turns.some(item => item.task_id === attemptId.value)) attempts.value = turns
    } catch {
      // The current CLI transcript remains available if package history cannot be loaded.
    }
  }
  // A direct CLI session (fresh or already interactive) has no transcript to
  // show; entering takeover is the only useful view.  Previously only the
  // "打开 CLI" path passed selection.direct, so clicking an agent card fell
  // back to an empty transcript ("暂无终端输出").
  if (!props.selection.fromAttention && canTakeOver.value && (props.selection.direct || freshDirect.value || interactiveState.value)) {
    takeover.value = true
  }
}

watch(runId, (id, _previous, onCleanup) => {
  events.value = []
  if (!id) return
  const source = new EventSource(`/api/agent/cli-runs/${encodeURIComponent(id)}/events?after=0`)
  source.addEventListener('cli_event', (event) => {
    try {
      const row = JSON.parse(event.data)
      if (!row.text) return
      events.value.push(row)
      if (events.value.length > 1600) events.value.shift()
    } catch {
      // A malformed event does not prevent the rest of the replay.
    }
  })
  source.addEventListener('finished', () => {
    source.close()
    if (!takeover.value) void refresh()
  })
  onCleanup(() => source.close())
})

onMounted(() => {
  backButton.value?.focus({ preventScroll: !window.matchMedia('(max-width: 980px)').matches })
  void initialize()
  poll = window.setInterval(() => {
    if (!document.hidden && !loading.value && !error.value && !takeover.value) void refresh()
  }, 3500)
})
onBeforeUnmount(() => {
  loadVersion += 1
  window.clearInterval(poll)
})
</script>

<style scoped>
.dispatch-terminal {
  width: 100%;
  min-width: 0;
  height: calc(100vh - 2rem);
  min-height: 320px;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  color: #222c34;
  background: #e9eef0;
  border: 1px solid #a9b8bf;
  border-radius: 10px;
}
.dispatch-bar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px 12px;
  padding: 6px 10px;
  border-bottom: 1px solid #acbbc2;
  background: #f4f6f6;
}
.dispatch-heading { min-width: 0; flex: 1 1 150px; display: flex; align-items: center; gap: 8px; }
.dispatch-heading strong { min-width: 0; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
.dispatch-state { flex: none; color: #455661; font-size: 12px; padding-inline-start: 8px; border-inline-start: 1px solid #a9b8bf; }
.dispatch-state[data-running="true"] { color: #245875; }
.dispatch-action {
  min-height: 44px;
  white-space: nowrap;
  padding: 0 10px;
  border: 1px solid #a4b3bb;
  border-radius: 6px;
  color: #244d64;
  background: #fff;
  cursor: pointer;
}
.dispatch-action:hover { background: #e4edf1; }
.dispatch-action:focus-visible, .dispatch-history select:focus-visible { outline: 2px solid #27698c; outline-offset: 2px; }
.dispatch-history { display: flex; align-items: center; gap: 8px; padding: 4px 12px; font-size: 12px; }
.dispatch-history select { min-height: 44px; max-width: 75%; }
.dispatch-output { flex: 1; min-height: 0; overflow: hidden; }
.dispatch-output.native-cli-terminal, .dispatch-output.cli-terminal { min-height: 0; border: 0; border-radius: 0; }
.dispatch-empty { flex: 1; display: grid; place-content: center; justify-items: center; gap: 12px; padding: 16px; }
@media (max-width: 980px) { .dispatch-terminal { height: clamp(360px, 75vh, 850px); } }
</style>
