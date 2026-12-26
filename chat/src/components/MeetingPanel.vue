<template>
  <div class="meeting-panel">
    <div class="meeting-toolbar">
      <span class="meeting-mode-tag">协作频道</span>
      <div class="meeting-toolbar-actions">
        <button type="button" class="meeting-small-btn" :disabled="meeting.running" @click="openRecords">
          记录<span v-if="records.length">（{{ records.length }}）</span>
        </button>
        <button type="button" class="meeting-small-btn" :disabled="meeting.running || actionBusy" @click="newMeeting">
          新会议
        </button>
      </div>
    </div>

    <div v-if="!conversationId" class="meeting-empty">打开话题后可发起会议</div>

    <div v-else-if="recordsOpen" class="meeting-records">
      <div class="meeting-records-head">
        <button type="button" class="meeting-link-btn" @click="backToMeeting">← 返回会议</button>
        <span class="meeting-records-title">
          {{ activeRecord ? '会议记录详情' : '会议记录' }}
        </span>
      </div>
      <template v-if="!activeRecord">
        <div v-if="recordsLoading" class="meeting-empty tiny">正在加载记录…</div>
        <div v-else-if="!records.length" class="meeting-empty tiny">还没有归档的会议记录</div>
        <button
          v-for="record in records"
          :key="record.record_id"
          type="button"
          class="meeting-record-item"
          @click="openRecord(record)"
        >
          <strong>{{ record.title || '会议记录' }}</strong>
          <span>{{ record.message_count }} 条发言 · {{ formatTime(record.archived_at) }}</span>
        </button>
      </template>
      <template v-else>
        <div v-if="activeRecordLoading" class="meeting-empty tiny">正在加载会议记录…</div>
        <template v-else>
          <div class="meeting-record-meta">
            <strong>{{ activeRecord.title || '会议记录' }}</strong>
            <span>{{ formatTime(activeRecord.archived_at) }} 归档 · {{ (activeRecord.messages || []).length }} 条</span>
          </div>
          <div class="meeting-record-messages">
            <div
              v-for="msg in activeRecord.messages || []"
              :key="msg.id || `${msg.round}-${msg.created_at}`"
              class="meeting-msg"
              :class="`is-${msg.role}`"
            >
              <div class="meeting-msg-head">
                <span class="meeting-msg-author">{{ messageAuthor(msg) }}</span>
              </div>
              <div class="meeting-msg-body">{{ msg.text }}</div>
            </div>
          </div>
          <div class="meeting-record-actions">
            <button
              type="button"
              class="meeting-primary-btn"
              :disabled="actionBusy || meeting.running"
              @click="restoreRecord(activeRecord)"
            >
              载入到当前会议
            </button>
          </div>
        </template>
      </template>
    </div>

    <div v-else class="meeting-main">
      <aside class="meeting-agent-rail" aria-label="可选会议智能体">
        <div class="meeting-rail-label">点选智能体</div>
        <div v-if="loading && !agents.length" class="meeting-empty tiny">加载中…</div>
        <template v-else>
          <button
            type="button"
            class="meeting-agent-item is-supervisor"
            :class="{ selected: supervisorSelected }"
            :disabled="meeting.running || drafting || actionBusy"
            @click="toggleSupervisor"
            @mouseenter="showSupervisorInfo($event)"
            @mouseleave="hideAgentInfo"
          >
            <span class="meeting-supervisor-mark">主</span>
            <span class="meeting-agent-copy">
              <strong>主管</strong>
              <small>自动选人起草</small>
            </span>
          </button>
          <button
            v-for="agent in agents"
            :key="agent.agent_slot_id"
            type="button"
            class="meeting-agent-item"
            :class="{ selected: selectedSlots.includes(agent.agent_slot_id) }"
            :disabled="meeting.running || drafting || actionBusy"
            @click="toggleAgent(agent)"
            @mouseenter="showAgentInfo(agent, $event)"
            @mouseleave="hideAgentInfo"
            @focus="showAgentInfo(agent, $event)"
            @blur="hideAgentInfo"
          >
            <CliBrandIcon :provider="agent.provider_name || 'cli'" size="sm" />
            <span class="meeting-agent-copy">
              <strong>{{ agent.display_name || agent.agent_slot_id }}</strong>
              <small v-if="selectedSlots.includes(agent.agent_slot_id)">
                第 {{ selectedSlots.indexOf(agent.agent_slot_id) + 1 }} 位
              </small>
              <small v-else>{{ agentStateLabel(agent) }}</small>
            </span>
          </button>
          <div v-if="!agents.length" class="meeting-empty tiny">本话题暂无智能体</div>
        </template>
      </aside>

      <section class="meeting-chat">
        <div ref="messagesEl" class="meeting-messages">
          <div v-if="errorText" class="meeting-error">{{ errorText }}</div>
          <div
            v-if="!meeting.messages.length && !meeting.draft && !meeting.running"
            class="meeting-empty tiny"
          >
            选好智能体（或主管），在下面发布一个话题开始会议
          </div>

          <div
            v-for="msg in meeting.messages"
            :key="msg.id || `${msg.round}-${msg.created_at}`"
            class="meeting-msg"
            :class="`is-${msg.role}`"
          >
            <div class="meeting-msg-head">
              <span class="meeting-msg-author">{{ messageAuthor(msg) }}</span>
              <span v-if="msg.to">→ {{ meetingSpeakerName(msg.to) }}</span>
              <span v-if="msg.role === 'agent' && msg.status === 'failed'" class="meeting-msg-failed">未返回</span>
            </div>
            <div v-if="msg.role === 'user' && (msg.title || msg.background || msg.agenda)" class="meeting-msg-context">
              <div v-if="msg.title"><b>会议：</b>{{ msg.title }}</div>
              <div v-if="msg.background"><b>背景：</b>{{ msg.background }}</div>
              <div v-if="msg.agenda"><b>议程：</b>{{ msg.agenda }}</div>
            </div>
            <div class="meeting-msg-body">{{ msg.text }}</div>
            <div v-if="msg.file" class="meeting-msg-context">共享文件 {{ msg.file }}</div>
          </div>

          <div v-if="meeting.draft" class="meeting-draft">
            <div class="meeting-draft-label">主管起草的会议（请确认）</div>
            <strong class="meeting-draft-title">{{ meeting.draft.title }}</strong>
            <p v-if="meeting.draft.background" class="meeting-draft-text">
              <b>背景：</b>{{ meeting.draft.background }}
            </p>
            <p v-if="meeting.draft.agenda" class="meeting-draft-text">
              <b>议程：</b>{{ meeting.draft.agenda }}
            </p>
            <ol class="meeting-draft-invitees">
              <li v-for="invite in meeting.draft.invitees" :key="invite.agent_slot_id">
                <span>{{ invite.display_name }}</span>
                <small v-if="invite.reason">{{ invite.reason }}</small>
              </li>
            </ol>
            <div class="meeting-draft-hint">可在左侧调整邀请对象与顺序，然后点“确认并开会”。</div>
          </div>

          <template v-if="meeting.running">
            <div
              v-for="slot in meeting.queue || []"
              :key="`pending-${slot}`"
              class="meeting-msg is-agent is-pending"
            >
              <div class="meeting-msg-head">
                <span class="meeting-msg-author">{{ meetingSpeakerName(slot) }}</span>
                <span class="meeting-pending-status">
                  {{ slot === meeting.current_speaker ? '发言中…' : '等待发言' }}
                </span>
              </div>
            </div>
          </template>
        </div>

        <div class="meeting-composer">
          <div v-if="selectedSlots.length || supervisorSelected" class="meeting-selected">
            <span v-if="supervisorSelected" class="meeting-chip is-supervisor">主管起草</span>
            <span v-for="(slot, index) in selectedSlots" :key="slot" class="meeting-chip">
              <b>{{ index + 1 }}</b>{{ meetingSpeakerName(slot) }}
            </span>
          </div>
          <textarea
            v-model="topic"
            class="meeting-input"
            rows="2"
            :disabled="meeting.running || drafting || actionBusy"
            :placeholder="composerPlaceholder"
            @keydown.enter.exact.prevent="primaryAction"
          />
          <div class="meeting-composer-actions">
            <button
              v-if="meeting.draft"
              type="button"
              class="meeting-link-btn"
              :disabled="meeting.running || actionBusy"
              @click="cancelDraft"
            >
              取消草稿
            </button>
            <button
              type="button"
              class="meeting-primary-btn"
              :disabled="primaryDisabled"
              @click="primaryAction"
            >
              {{ primaryLabel }}
            </button>
          </div>
        </div>
      </section>
    </div>

    <Teleport to="body">
      <div
        v-if="hoverInfo"
        class="meeting-agent-popover"
        :style="{ left: `${hoverInfo.x}px`, top: `${hoverInfo.y}px` }"
      >
        <template v-if="hoverInfo.kind === 'supervisor'">
          <strong>主管</strong>
          <span class="meeting-popover-sub">自动选择相关智能体并起草一次会议</span>
          <p>主管会读取当前会话的最近上下文；选中它后不能同时点选其他智能体。不会执行任务或修改文件。</p>
        </template>
        <template v-else>
          <strong>{{ hoverInfo.agent.display_name || hoverInfo.agent.agent_slot_id }}</strong>
          <span class="meeting-popover-sub">
            {{ hoverInfo.agent.provider_name }} · {{ agentStateLabel(hoverInfo.agent) }}
          </span>
          <p>
            <b>上次做的：</b>
            {{ hoverInfo.agent.last_task_title || hoverInfo.agent.last_turn_input || '暂无记录' }}
          </p>
          <p>
            <b>负责的包：</b>
            {{ hoverInfo.agent.last_package_title || hoverInfo.agent.last_package_id || '暂无任务包' }}
          </p>
          <p class="meeting-popover-note">受邀后按点选顺序发言，只返回最终观点。</p>
        </template>
      </div>
    </Teleport>
  </div>
</template>

<script setup>
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { message } from 'ant-design-vue'
import CliBrandIcon from '@/components/cli/CliBrandIcon.vue'
import {
  createMeetingSupervisorDraft,
  getConversationMeeting,
  getConversationMeetingRecord,
  restoreConversationMeetingRecord,
  runConversationMeeting,
  startNewConversationMeeting
} from '@/api/scheduledAgents'

const props = defineProps({
  conversationId: {
    type: String,
    default: ''
  }
})

const emit = defineEmits(['loading', 'state'])

const POLL_MS = 1000

function emptyMeeting() {
  return {
    meeting_id: '',
    title: '',
    running: false,
    current_speaker: '',
    queue: [],
    round: 0,
    invitees: [],
    draft: null,
    messages: []
  }
}

const meeting = ref(emptyMeeting())
const records = ref([])
const agents = ref([])
const selectedSlots = ref([])
const supervisorSelected = ref(false)
const topic = ref('')
const loading = ref(false)
const actionBusy = ref(false)
const drafting = ref(false)
const errorText = ref('')
const hoverInfo = ref(null)
const recordsOpen = ref(false)
const recordsLoading = ref(false)
const activeRecord = ref(null)
const activeRecordLoading = ref(false)
const messagesEl = ref(null)

let pollTimer = null
let pollInFlight = false

const agentBySlot = computed(() => {
  const map = new Map()
  for (const agent of agents.value || []) {
    const slot = String(agent?.agent_slot_id || '')
    if (slot) map.set(slot, agent)
  }
  return map
})

const draft = computed(() => meeting.value?.draft || null)

const primaryLabel = computed(() => {
  if (meeting.value.running) return '发言中…'
  if (drafting.value) return '主管起草中…'
  if (supervisorSelected.value) return '让主管起草会议'
  if (draft.value) return '确认并开会'
  return selectedSlots.value.length ? '发布话题' : '发送消息'
})

const primaryDisabled = computed(() => {
  if (!props.conversationId) return true
  if (meeting.value.running || drafting.value || actionBusy.value) return true
  if (!topic.value.trim()) return true
  if (supervisorSelected.value) return agents.value.length === 0
  return false
})

const composerPlaceholder = computed(() => {
  if (meeting.value.running) return '会议发言中，请稍候…'
  if (supervisorSelected.value) return '描述你想讨论的话题，主管会起草会议并自动选人…'
  if (draft.value) return '确认或补充话题后，点“确认并开会”…'
  if (selectedSlots.value.length) return '输入问题，邀请选中的智能体依次回复…'
  return '向协作频道发消息…'
})

function unwrap(res) {
  return res?.data && typeof res.data === 'object' ? res.data : (res || {})
}

function formatTime(value) {
  const text = String(value || '').trim()
  if (!text) return ''
  const date = new Date(text)
  if (Number.isNaN(date.getTime())) return text
  const pad = (num) => String(num).padStart(2, '0')
  return `${date.getMonth() + 1}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`
}

function agentStateLabel(agent) {
  const status = String(agent?.status || '').toLowerCase()
  if (status === 'running') return '运行中'
  if (status === 'queued') return '排队中'
  if (status.startsWith('interactive')) return '终端占用'
  if (status === 'waiting_decision') return '待决策'
  if (status === 'failed' || status === 'error') return '异常'
  return '就绪'
}

function meetingSpeakerName(slot) {
  const agent = agentBySlot.value.get(String(slot || ''))
  if (agent) return agent.display_name || agent.agent_slot_id || slot
  const invitee = (meeting.value.invitees || []).find((item) => item.agent_slot_id === slot)
  return invitee?.display_name || slot
}

function messageAuthor(msg) {
  if (!msg) return ''
  if (msg.role === 'user') return '用户'
  if (msg.role === 'system') return '系统'
  const provider = msg.provider_name ? ` · ${msg.provider_name}` : ''
  return `${msg.speaker_name || '智能体'}${provider}`
}

function showAgentInfo(agent, event) {
  showPopover({ kind: 'agent', agent }, event)
}

function showSupervisorInfo(event) {
  showPopover({ kind: 'supervisor' }, event)
}

function showPopover(payload, event) {
  if (!event?.currentTarget) {
    hoverInfo.value = payload
    return
  }
  const rect = event.currentTarget.getBoundingClientRect()
  const width = 240
  let x = rect.right + 10
  if (x + width > window.innerWidth - 8) x = Math.max(8, rect.left - width - 10)
  let y = rect.top
  if (y + 170 > window.innerHeight - 8) y = Math.max(8, window.innerHeight - 180)
  hoverInfo.value = { ...payload, x, y }
}

function hideAgentInfo() {
  hoverInfo.value = null
}

function stopPolling() {
  if (pollTimer) {
    window.clearInterval(pollTimer)
    pollTimer = null
  }
}

function ensurePolling() {
  if (!pollTimer && props.conversationId) pollTimer = window.setInterval(pollMeeting, POLL_MS)
}

function applyData(data, { syncSelection = false } = {}) {
  const previousMessages = meeting.value.messages
  const wasAtBottom = !messagesEl.value ||
    messagesEl.value.scrollHeight - messagesEl.value.scrollTop - messagesEl.value.clientHeight < 40
  const payload = unwrap(data)
  const nextMeeting = payload.meeting && typeof payload.meeting === 'object'
    ? payload.meeting
    : emptyMeeting()
  meeting.value = {
    ...emptyMeeting(),
    ...nextMeeting,
    messages: Array.isArray(nextMeeting.messages) ? nextMeeting.messages : [],
    invitees: Array.isArray(nextMeeting.invitees) ? nextMeeting.invitees : [],
    queue: Array.isArray(nextMeeting.queue) ? nextMeeting.queue : []
  }
  if (Array.isArray(payload.records)) records.value = payload.records
  if (Array.isArray(payload.agents)) agents.value = payload.agents
  const valid = new Set(agents.value.map((agent) => String(agent?.agent_slot_id || '')))
  selectedSlots.value = selectedSlots.value.filter((slot) => valid.has(slot))
  if (syncSelection) {
    selectedSlots.value = (meeting.value.invitees || [])
      .map((item) => String(item?.agent_slot_id || ''))
      .filter((slot) => slot && valid.has(slot))
    supervisorSelected.value = false
  }
  ensurePolling()
  emitState()
  if (syncSelection || (wasAtBottom && previousMessages.at(-1)?.id !== meeting.value.messages.at(-1)?.id)) {
    scrollToBottom()
  }
}

async function loadMeeting({ silent = false, syncSelection = false } = {}) {
  const cid = String(props.conversationId || '').trim()
  if (!cid) {
    meeting.value = emptyMeeting()
    records.value = []
    agents.value = []
    selectedSlots.value = []
    supervisorSelected.value = false
    ensurePolling()
    emitState()
    return
  }
  if (!silent) {
    loading.value = true
    emit('loading', true)
  }
  try {
    const data = await getConversationMeeting(cid)
    if (cid !== String(props.conversationId || '').trim()) return
    applyData(data, { syncSelection })
    errorText.value = ''
  } catch (error) {
    if (cid !== String(props.conversationId || '').trim()) return
    errorText.value = error?.response?.data?.message || error?.message || '会议数据加载失败'
    if (!silent) meeting.value = emptyMeeting()
  } finally {
    if (!silent) {
      loading.value = false
      emit('loading', false)
    }
  }
}

async function pollMeeting() {
  if (pollInFlight || actionBusy.value || drafting.value || document.hidden) return
  const cid = String(props.conversationId || '').trim()
  if (!cid) {
    stopPolling()
    return
  }
  pollInFlight = true
  try {
    const res = await getConversationMeeting(cid)
    if (cid !== String(props.conversationId || '').trim()) return
    applyData(res, { syncSelection: false })
    errorText.value = ''
  } catch (_error) {
    // transient polling errors: keep the last known transcript
  } finally {
    pollInFlight = false
  }
}

function scrollToBottom() {
  nextTick(() => {
    const el = messagesEl.value
    if (el) el.scrollTop = el.scrollHeight
  })
}

function emitState() {
  emit('state', {
    count: (meeting.value.messages || []).length,
    running: Boolean(meeting.value.running)
  })
}

function toggleAgent(agent) {
  if (meeting.value.running || drafting.value || actionBusy.value) return
  const slot = String(agent?.agent_slot_id || '').trim()
  if (!slot) return
  if (supervisorSelected.value) {
    supervisorSelected.value = false
    selectedSlots.value = []
  }
  const index = selectedSlots.value.indexOf(slot)
  if (index >= 0) {
    selectedSlots.value.splice(index, 1)
  } else {
    selectedSlots.value.push(slot)
  }
}

function toggleSupervisor() {
  if (meeting.value.running || drafting.value || actionBusy.value) return
  if (supervisorSelected.value) {
    supervisorSelected.value = false
    return
  }
  supervisorSelected.value = true
  selectedSlots.value = []
  if (meeting.value.draft) {
    meeting.value = { ...meeting.value, draft: null }
  }
}

function cancelDraft() {
  if (meeting.value.running || actionBusy.value) return
  meeting.value = { ...meeting.value, draft: null }
}

async function requestDraft() {
  const cid = String(props.conversationId || '').trim()
  const text = topic.value.trim()
  if (!cid || !text || drafting.value) return
  drafting.value = true
  errorText.value = ''
  try {
    const data = await createMeetingSupervisorDraft(cid, text)
    const nextDraft = data?.draft
    if (!nextDraft || !Array.isArray(nextDraft.invitees)) {
      throw new Error('主管没有返回可用的会议草稿')
    }
    meeting.value = { ...meeting.value, draft: nextDraft }
    selectedSlots.value = nextDraft.invitees
      .map((item) => String(item?.agent_slot_id || ''))
      .filter((slot) => agentBySlot.value.has(slot))
    supervisorSelected.value = false
    message.success('主管已起草会议，确认后可开始')
    scrollToBottom()
  } catch (error) {
    errorText.value = error?.response?.data?.message || error?.message || '主管起草会议失败'
    message.error(errorText.value)
  } finally {
    drafting.value = false
  }
}

async function submitRound() {
  const cid = String(props.conversationId || '').trim()
  const text = topic.value.trim()
  if (!cid || !text || actionBusy.value) return
  actionBusy.value = true
  errorText.value = ''
  try {
    const useDraft = Boolean(meeting.value.draft)
    const data = await runConversationMeeting(cid, {
      topic: text,
      agent_slot_ids: [...selectedSlots.value],
      use_draft: useDraft
    })
    if (data?.meeting) {
      const nextMeeting = data.meeting
      meeting.value = {
        ...emptyMeeting(),
        ...nextMeeting,
        messages: Array.isArray(nextMeeting.messages) ? nextMeeting.messages : [],
        invitees: Array.isArray(nextMeeting.invitees) ? nextMeeting.invitees : [],
        queue: Array.isArray(nextMeeting.queue) ? nextMeeting.queue : []
      }
    }
    topic.value = ''
    ensurePolling()
    emitState()
    scrollToBottom()
  } catch (error) {
    errorText.value = error?.response?.data?.message || error?.message || '会议发言启动失败'
    message.error(errorText.value)
  } finally {
    actionBusy.value = false
  }
}

function primaryAction() {
  if (primaryDisabled.value) return
  if (supervisorSelected.value) {
    requestDraft()
    return
  }
  submitRound()
}

async function refresh() {
  await loadMeeting({ silent: false, syncSelection: false })
}

async function newMeeting() {
  const cid = String(props.conversationId || '').trim()
  if (!cid || meeting.value.running || actionBusy.value) return
  if (
    (meeting.value.messages || []).length &&
    !window.confirm('把当前会议归档到“记录”，并开始一场新会议？')
  ) {
    return
  }
  actionBusy.value = true
  errorText.value = ''
  try {
    const data = await startNewConversationMeeting(cid)
    selectedSlots.value = []
    supervisorSelected.value = false
    topic.value = ''
    applyData(data, { syncSelection: false })
    message.success('已开始新会议')
  } catch (error) {
    errorText.value = error?.response?.data?.message || error?.message || '新会议创建失败'
    message.error(errorText.value)
  } finally {
    actionBusy.value = false
  }
}

async function openRecords() {
  if (meeting.value.running) return
  recordsOpen.value = true
  activeRecord.value = null
  recordsLoading.value = true
  try {
    const data = await getConversationMeeting(String(props.conversationId || '').trim())
    const payload = unwrap(data)
    if (Array.isArray(payload.records)) records.value = payload.records
    if (payload.meeting?.id || payload.meeting?.meeting_id) {
      meeting.value = {
        ...emptyMeeting(),
        ...payload.meeting,
        messages: Array.isArray(payload.meeting.messages) ? payload.meeting.messages : [],
        invitees: Array.isArray(payload.meeting.invitees) ? payload.meeting.invitees : [],
        queue: Array.isArray(payload.meeting.queue) ? payload.meeting.queue : []
      }
      ensurePolling()
    }
  } catch (_error) {
    // keep last known list
  } finally {
    recordsLoading.value = false
  }
}

function backToMeeting() {
  if (activeRecord.value) {
    activeRecord.value = null
    return
  }
  recordsOpen.value = false
}

async function openRecord(record) {
  const cid = String(props.conversationId || '').trim()
  const rid = String(record?.record_id || '').trim()
  if (!cid || !rid) return
  activeRecordLoading.value = true
  activeRecord.value = null
  try {
    const data = await getConversationMeetingRecord(cid, rid)
    activeRecord.value = unwrap(data)?.record || null
    if (!activeRecord.value) throw new Error('会议记录为空')
  } catch (error) {
    message.error(error?.response?.data?.message || error?.message || '会议记录加载失败')
  } finally {
    activeRecordLoading.value = false
  }
}

async function restoreRecord(record) {
  const cid = String(props.conversationId || '').trim()
  const rid = String(record?.record_id || '').trim()
  if (!cid || !rid || actionBusy.value || meeting.value.running) return
  if (!window.confirm('把这条记录载入为当前会议？当前会议会先归档到记录。')) return
  actionBusy.value = true
  try {
    const data = await restoreConversationMeetingRecord(cid, rid)
    applyData(data, { syncSelection: true })
    recordsOpen.value = false
    activeRecord.value = null
    topic.value = ''
    message.success('会议记录已载入')
  } catch (error) {
    message.error(error?.response?.data?.message || error?.message || '载入会议记录失败')
  } finally {
    actionBusy.value = false
  }
}

watch(
  () => props.conversationId,
  async () => {
    hoverInfo.value = null
    recordsOpen.value = false
    activeRecord.value = null
    topic.value = ''
    supervisorSelected.value = false
    selectedSlots.value = []
    errorText.value = ''
    await loadMeeting({ syncSelection: true })
  }
)

onMounted(async () => {
  await loadMeeting({ syncSelection: true })
})

onUnmounted(() => {
  stopPolling()
  hoverInfo.value = null
})

defineExpose({ refresh, reload: loadMeeting })
</script>

<style scoped>
.meeting-panel {
  flex: 1 1 auto;
  min-height: 0;
  min-width: 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.meeting-toolbar {
  flex: none;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 8px 14px;
  border-bottom: 1px solid rgba(var(--tech-silver-rgb), 0.1);
}

.meeting-mode-tag {
  font-size: 11px;
  color: var(--command-ink-soft);
  opacity: 0.85;
}

.meeting-toolbar-actions {
  display: flex;
  gap: 6px;
}

.meeting-small-btn,
.meeting-link-btn {
  border: 1px solid rgba(var(--tech-silver-rgb), 0.18);
  border-radius: 8px;
  padding: 4px 8px;
  background: rgba(255, 255, 255, 0.04);
  color: var(--command-ink);
  font-size: 11px;
  cursor: pointer;
}

.meeting-small-btn:hover,
.meeting-link-btn:hover {
  border-color: rgba(var(--tech-blue2-rgb), 0.45);
}

.meeting-small-btn:disabled,
.meeting-link-btn:disabled {
  opacity: 0.45;
  cursor: default;
}

.meeting-link-btn {
  border: none;
  background: transparent;
  padding: 4px 2px;
  color: var(--command-ink-soft);
}

.meeting-empty {
  margin: auto;
  padding: 18px 14px;
  text-align: center;
  font-size: 12px;
  line-height: 1.6;
  color: var(--command-ink-soft);
}

.meeting-empty.tiny {
  padding: 10px 6px;
  font-size: 11px;
}

.meeting-main {
  flex: 1 1 auto;
  min-height: 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.meeting-agent-rail {
  flex: none;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  padding: 8px 12px;
  border-bottom: 1px solid rgba(var(--tech-silver-rgb), 0.12);
}

.meeting-rail-label {
  flex: none;
  font-size: 10px;
  font-weight: 700;
  color: var(--command-ink-soft);
  opacity: 0.75;
  margin-right: 2px;
}

.meeting-agent-item {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  max-width: 100%;
  border: 1px solid rgba(var(--tech-silver-rgb), 0.16);
  border-radius: 10px;
  padding: 5px 8px;
  background: rgba(255, 255, 255, 0.04);
  color: inherit;
  text-align: left;
  cursor: pointer;
}

.meeting-agent-item:hover {
  border-color: rgba(var(--tech-blue2-rgb), 0.45);
  background: rgba(var(--tech-blue-rgb), 0.12);
}

.meeting-agent-item.selected {
  border-color: rgba(var(--tech-cyan-rgb), 0.7);
  background: rgba(var(--tech-cyan-rgb), 0.14);
  box-shadow: inset 0 0 0 1px rgba(var(--tech-cyan-rgb), 0.18);
}

.meeting-agent-item:disabled {
  cursor: default;
  opacity: 0.7;
}

.meeting-agent-copy {
  display: flex;
  flex-direction: column;
  min-width: 0;
  gap: 1px;
}

.meeting-agent-copy strong {
  max-width: 150px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 12px;
  line-height: 1.3;
}

.meeting-agent-copy small {
  font-size: 10px;
  line-height: 1.2;
  color: var(--command-ink-soft);
  white-space: nowrap;
}

.meeting-supervisor-mark {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 22px;
  border-radius: 50%;
  background: rgba(var(--tech-blue-rgb), 0.24);
  color: var(--command-ink);
  font-size: 11px;
  font-weight: 700;
  flex: none;
}

.meeting-agent-item.is-supervisor.selected {
  border-color: rgba(var(--tech-blue2-rgb), 0.7);
  background: rgba(var(--tech-blue-rgb), 0.18);
}

.meeting-chat {
  flex: 1 1 auto;
  min-height: 0;
  display: flex;
  flex-direction: column;
}

.meeting-messages {
  flex: 1 1 auto;
  min-height: 0;
  overflow-y: auto;
  padding: 10px 12px 6px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.meeting-error {
  border-radius: 10px;
  padding: 7px 9px;
  font-size: 11px;
  line-height: 1.5;
  color: rgba(255, 170, 170, 0.95);
  background: rgba(160, 40, 40, 0.18);
  border: 1px solid rgba(255, 140, 140, 0.25);
}

.meeting-msg {
  display: flex;
  flex-direction: column;
  gap: 4px;
  max-width: 100%;
  border-radius: 10px;
  padding: 8px 10px;
  background: rgba(255, 255, 255, 0.045);
  border: 1px solid rgba(var(--tech-silver-rgb), 0.1);
}

.meeting-msg.is-user {
  background: rgba(var(--tech-blue-rgb), 0.12);
  border-color: rgba(var(--tech-blue2-rgb), 0.25);
}

.meeting-msg.is-system {
  background: transparent;
  border-style: dashed;
  font-size: 11px;
  color: var(--command-ink-soft);
}

.meeting-msg.is-pending {
  opacity: 0.8;
  border-style: dashed;
}

.meeting-msg-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  font-size: 11px;
  font-weight: 700;
  color: var(--command-ink-soft);
}

.meeting-msg.is-user .meeting-msg-author {
  color: var(--command-ink);
}

.meeting-msg-body {
  font-size: 12px;
  line-height: 1.65;
  color: var(--command-ink);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.meeting-msg-context {
  display: grid;
  gap: 2px;
  border-radius: 8px;
  padding: 6px 8px;
  background: rgba(255, 255, 255, 0.04);
  font-size: 11px;
  line-height: 1.55;
  color: var(--command-ink-soft);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.meeting-msg-failed,
.meeting-pending-status {
  font-size: 10px;
  font-weight: 600;
  color: var(--command-ink-soft);
  white-space: nowrap;
}

.meeting-msg.is-agent .meeting-msg-author {
  color: var(--command-blue, #275d7b);
}

.meeting-draft {
  display: flex;
  flex-direction: column;
  gap: 6px;
  border-radius: 12px;
  padding: 10px 12px;
  border: 1px dashed rgba(var(--tech-cyan-rgb), 0.45);
  background: rgba(var(--tech-cyan-rgb), 0.07);
}

.meeting-draft-label {
  font-size: 10px;
  font-weight: 700;
  color: var(--command-ink-soft);
}

.meeting-draft-title {
  font-size: 13px;
  color: var(--command-ink);
}

.meeting-draft-text {
  margin: 0;
  font-size: 11px;
  line-height: 1.6;
  color: var(--command-ink);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.meeting-draft-invitees {
  margin: 0;
  padding-left: 18px;
  display: grid;
  gap: 4px;
  font-size: 11px;
  line-height: 1.5;
  color: var(--command-ink);
}

.meeting-draft-invitees small {
  display: block;
  color: var(--command-ink-soft);
  font-size: 10px;
}

.meeting-draft-hint {
  font-size: 10px;
  color: var(--command-ink-soft);
}

.meeting-composer {
  flex: none;
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 8px 12px 10px;
  border-top: 1px solid rgba(var(--tech-silver-rgb), 0.12);
  background: rgba(255, 255, 255, 0.025);
}

.meeting-selected {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  max-height: 48px;
  overflow-y: auto;
}

.meeting-chip {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  max-width: 100%;
  border-radius: 999px;
  padding: 2px 8px;
  background: rgba(var(--tech-blue-rgb), 0.12);
  border: 1px solid rgba(var(--tech-blue2-rgb), 0.22);
  font-size: 10px;
  line-height: 1.5;
  color: var(--command-ink);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.meeting-chip b {
  font-size: 9px;
  opacity: 0.75;
}

.meeting-chip.is-supervisor {
  background: rgba(var(--tech-cyan-rgb), 0.1);
  border-color: rgba(var(--tech-cyan-rgb), 0.35);
}

.meeting-input {
  width: 100%;
  resize: none;
  border-radius: 10px;
  border: 1px solid rgba(var(--tech-silver-rgb), 0.2);
  padding: 7px 9px;
  background: rgba(255, 255, 255, 0.05);
  color: var(--command-ink);
  font: inherit;
  font-size: 12px;
  line-height: 1.5;
  outline: none;
}

.meeting-input:focus {
  border-color: rgba(var(--tech-blue2-rgb), 0.5);
}

.meeting-input::placeholder {
  color: var(--command-ink-soft);
  opacity: 0.75;
}

.meeting-composer-actions {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 8px;
}

.meeting-primary-btn {
  border: 1px solid rgba(var(--tech-blue-rgb), 0.35);
  border-radius: 8px;
  padding: 5px 12px;
  background: rgba(var(--tech-blue-rgb), 0.2);
  color: var(--command-ink);
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
}

.meeting-primary-btn:hover:not(:disabled) {
  background: rgba(var(--tech-blue-rgb), 0.3);
}

.meeting-primary-btn:disabled {
  opacity: 0.45;
  cursor: default;
}

.meeting-records {
  flex: 1 1 auto;
  min-height: 0;
  overflow-y: auto;
  padding: 10px 12px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.meeting-records-head {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 2px;
}

.meeting-records-title {
  font-size: 12px;
  font-weight: 700;
  color: var(--command-ink);
}

.meeting-record-item {
  display: flex;
  flex-direction: column;
  gap: 3px;
  width: 100%;
  border: 1px solid rgba(var(--tech-silver-rgb), 0.14);
  border-radius: 10px;
  padding: 8px 10px;
  background: rgba(255, 255, 255, 0.04);
  color: inherit;
  text-align: left;
  cursor: pointer;
}

.meeting-record-item:hover {
  border-color: rgba(var(--tech-blue2-rgb), 0.4);
  background: rgba(var(--tech-blue-rgb), 0.12);
}

.meeting-record-item strong {
  font-size: 12px;
  color: var(--command-ink);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.meeting-record-item span {
  font-size: 10px;
  color: var(--command-ink-soft);
}

.meeting-record-meta {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.meeting-record-meta strong {
  font-size: 13px;
  color: var(--command-ink);
}

.meeting-record-meta span {
  font-size: 10px;
  color: var(--command-ink-soft);
}

.meeting-record-messages {
  display: flex;
  flex-direction: column;
  gap: 6px;
  flex: 1 1 auto;
  min-height: 0;
}

.meeting-record-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}

.meeting-agent-popover {
  position: fixed;
  z-index: 4000;
  width: 240px;
  padding: 10px 11px;
  border-radius: 12px;
  border: 1px solid rgba(var(--tech-blue2-rgb), 0.35);
  background: #f7fafc;
  color: #16324a;
  box-shadow: 0 12px 30px rgba(20, 40, 70, 0.22);
  font-size: 11px;
  line-height: 1.55;
  pointer-events: none;
}

.meeting-agent-popover strong {
  display: block;
  font-size: 13px;
  margin-bottom: 2px;
}

.meeting-agent-popover p {
  margin: 5px 0 0;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.meeting-popover-sub {
  display: block;
  font-size: 10px;
  color: #55718a;
}

.meeting-popover-note {
  color: #55718a;
}

@media (max-width: 1180px) {
  .meeting-agent-copy strong {
    max-width: 108px;
  }
}
</style>
