<template>
  <div class="main-container">
    <aside class="conversation-rail" aria-label="历史话题">
      <PageBackLink />
      <div class="conversation-rail__head">
        <span>话题</span>
        <button type="button" class="conversation-rail__new" title="新建话题" aria-label="新建话题" @click="openNewConversationModal">＋</button>
      </div>
      <div v-if="isDefaultConversation" class="conversation-rail__tools">
        <button
          type="button"
          class="conversation-rail__clear"
          title="清空主页会话的上下文；共享笔记和日程会保留，较早对话摘要会清除"
          :disabled="state.isWaitingResponse"
          @click="clearHomeContext"
        >
          清空上下文
        </button>
      </div>
      <div v-if="state.loadingConversations" class="conversation-rail__empty">加载中...</div>
      <div v-else-if="!topicList.length" class="conversation-rail__empty">暂无话题</div>
      <div v-else class="conversation-rail__list">
        <button
          v-for="item in topicList"
          :key="item.conversation_id"
          type="button"
          class="conversation-rail__item"
          :class="{
            active: state.conversationId === item.conversation_id,
            'is-default': item.is_default
          }"
          :title="item.title"
          @click="switchConversation(item)"
        >
          <span class="conversation-rail__name">
            <span v-if="item.is_default" class="conversation-rail__badge">主页</span>
            {{ item.is_default ? '主页会话' : (item.workspace_name || '默认工作区') }}
          </span>
          <span class="conversation-rail__time">{{ pendingTurns.has(item.conversation_id) ? '查看进度' : formatConversationTime(item.updated_at) }}</span>
        </button>
      </div>
    </aside>
    <div class="left-panel">
      <SemanticMemoryWindow
        :key="state.conversationId"
        ref="semanticMemoryWindowRef"
        :conversation-id="state.conversationId || ''"
        :selected-agent-slot="terminalSelection?.agent?.agent_slot_id"
        @select-terminal="selectDispatchTerminal"
      />
    </div>
  <div class="chat-container">
    <ScheduledAgentThreadPanel
      v-if="terminalSelection"
      ref="dispatchTerminalPanel"
      :key="terminalSelection.key"
      :conversation-id="terminalSelection.conversationId"
      :selection="terminalSelection"
      @back="returnToSupervisor"
    />
    <div v-show="!terminalSelection" class="chat">
      <div class="tech-corners" aria-hidden="true">
        <div class="corner corner-tl"></div>
        <div class="corner corner-tr"></div>
        <div class="corner corner-bl"></div>
        <div class="corner corner-br"></div>
      </div>
      <div class="chat-header">
        <div class="chat-title-group">
          <h2>Chaco</h2>
          <div class="conversation-caption">{{ state.conversationTitle }}</div>
        </div>
        <div class="connection-status" :class="state.chatSseStatus">
          {{ state.chatSseStatus === 'connected' ? '已连接' : 
             state.chatSseStatus === 'error' ? '聊天连接错误' : '未连接' }}
        </div>
        <div class="header-actions">
          <a-button
            v-if="desktopPetBridge"
            :disabled="!state.conversationId"
            :loading="desktopPetsSaving"
            :type="desktopPetsEnabled ? 'primary' : 'default'"
            :aria-pressed="desktopPetsEnabled"
            class="action-button"
            @click="toggleConversationDesktopPets"
          >{{ desktopPetsEnabled ? '关闭桌宠' : '开启桌宠' }}</a-button>
  <a-tooltip :title="state.projectCaptureEnabled ? '项目收录已开启：本会话会建立项目图谱和经验卡' : '项目收录未开启：本会话只记录会话记忆'">
    <a-button
      :type="state.projectCaptureEnabled ? 'primary' : 'default'"
      :loading="state.projectCaptureSaving"
      class="action-button project-capture-button"
      @click="toggleProjectCapture"
    >
      <template #icon><FolderAddOutlined /></template>
      {{ state.projectCaptureEnabled ? '项目收录中' : '项目收录' }}
    </a-button>
  </a-tooltip>
      </div>
      </div>
      <div ref="chatBox" class="chat-box" @scroll="handleChatScroll">
        <!-- 欢迎消息 -->
        <div class="welcome-message" v-if="state.messages.length === 0">
          <h1>欢迎使用Chaco助手</h1>
          <div class="suggestion-grid">
            <div class="suggestion-card" v-for="(suggestion, index) in suggestions" 
                 :key="index" @click="usePrompt(suggestion.prompt)">
              <div class="suggestion-icon">{{ suggestion.icon }}</div>
              <div class="suggestion-content">
                <h3>{{ suggestion.title }}</h3>
                <p>{{ suggestion.description }}</p>
              </div>
            </div>
          </div>
        </div>
        <div v-if="hiddenMessageCount > 0" class="message-window-banner">
          <button
            v-if="canLoadOlderMessages"
            type="button"
            class="message-window-banner__action"
            @click="showOlderMessages"
          >
            展开更早消息
          </button>
          已折叠较早的 {{ hiddenMessageCount }} 条消息，当前仅渲染最近 {{ visibleMessages.length }} 条。
        </div>
        <ChatMessageList
          v-if="state.messages.length > 0"
          :messages="visibleMessages"
        />
      </div>
            <PendingQuestionCard
              :key="state.conversationId"
              :busy="state.isWaitingResponse"
              :on-decision="submitDecision"
              :conversation-id="state.conversationId || ''"
            />
            <div class="input-box">
              <a-button-group>
        <a-popover
          v-model:open="skillPickerOpen"
          trigger="click"
          placement="topLeft"
          overlay-class-name="skill-picker-popover"
          @openChange="handleSkillPickerOpenChange"
        >
          <template #content>
            <div class="skill-picker">
              <div class="skill-picker__head">
                <strong>导入 Skills</strong>
                <span class="skill-picker__hint">勾选后复制到临时区</span>
              </div>
              <input
                v-model.trim="skillPickerKeyword"
                class="skill-picker__search"
                type="text"
                placeholder="搜索 skill..."
              />
              <div v-if="skillCatalogLoading" class="skill-picker__empty">加载中...</div>
              <div v-else-if="filteredSkillCatalog.length === 0" class="skill-picker__empty">
                仓库暂无可用 Skill（请先在信源入库）
              </div>
              <div v-else class="skill-picker__list">
                <label
                  v-for="item in filteredSkillCatalog"
                  :key="item.source_path"
                  class="skill-picker__item"
                  :class="{ imported: item.imported, checked: selectedSkillPaths.includes(item.source_path) }"
                >
                  <input
                    type="checkbox"
                    :value="item.source_path"
                    :checked="selectedSkillPaths.includes(item.source_path)"
                    @change="toggleSkillPath(item.source_path)"
                  />
                  <div class="skill-picker__meta">
                    <div class="skill-picker__title">
                      {{ item.display_name || item.name }}
                      <span v-if="item.imported" class="skill-picker__badge">已导入</span>
                    </div>
                    <div class="skill-picker__desc">{{ item.description || item.source_path }}</div>
                  </div>
                </label>
              </div>
              <div class="skill-picker__options">
                <label class="skill-picker__field">
                  <span>目标 CLI</span>
                  <select v-model="skillTarget">
                    <option value="">由主管选择</option>
                    <option
                      v-for="agent in scheduledAgents"
                      :key="agent.agent_slot_id || agent.provider_name"
                      :value="agent.provider_name"
                    >
                      {{ agent.display_name || agent.provider_name }} · {{ agent.provider_name }}
                    </option>
                  </select>
                </label>
                <label class="skill-picker__field">
                  <span>任务说明（不写默认只读）</span>
                  <textarea
                    v-model="skillTaskNote"
                    rows="2"
                    placeholder="例如：用这些 skills 生成初稿并保存到工作区"
                  ></textarea>
                </label>
              </div>
              <div class="skill-picker__actions">
                <button
                  type="button"
                  class="skill-picker__btn ghost"
                  :disabled="skillCatalogLoading || skillImporting"
                  @click="refreshSkillCatalog"
                >
                  刷新
                </button>
                <button
                  type="button"
                  class="skill-picker__btn primary"
                  :disabled="skillImporting || selectedSkillPaths.length === 0"
                  @click="importSelectedSkills"
                >
                  {{ skillImporting ? '导入中...' : `导入到本会话 (${selectedSkillPaths.length})` }}
                </button>
              </div>
            </div>
          </template>
          <a-button
            type="text"
            title="从仓库勾选 Skills 导入本会话，随下一条消息带上"
            :class="{ 'active-mode': selectedSkillPaths.length > 0 || importedSkillCount > 0 }"
          >
            <template #icon><PlusOutlined /></template>
          </a-button>
        </a-popover>
      </a-button-group>
              <div v-if="pendingSkills.length" class="attached-skills">
                <span class="attached-skills__label">本次 skills</span>
                <span
                  v-for="name in pendingSkills"
                  :key="`pending-skill-${name}`"
                  class="attached-skills__chip"
                >
                  {{ name }}
                  <button type="button" @click="removePendingSkill(name)">×</button>
                </span>
                <span v-if="skillTarget" class="attached-skills__target">→ {{ skillTarget }}</span>
              </div>
              <a-input
                type="text"
                class="user-input"
                :value="state.inputText"
                @input="e => state.inputText = e.target.value"
                @keydown.enter="sendMessage"
                placeholder="描述要查询或执行的任务"
                :maxLength="2000"
              />
              <a-button
                v-if="state.isWaitingResponse"
                size="large"
                :disabled="!state.requestId || state.stopping"
                :loading="state.stopping"
                title="停止本轮任务"
                aria-label="停止本轮任务"
                @click="stopSupervisorTurn"
              >
                <template #icon><StopOutlined /></template>
              </a-button>
              <a-button
                v-else
                size="large"
                @click="handleSendWithPrevent"
                :disabled="!state.inputText"
                type="primary"
              >
                <template #icon><SendOutlined /></template>
              </a-button>
            </div>
          </div>

<a-modal
  v-model:open="state.newConversationModalVisible"
  title="新建话题"
  ok-text="创建"
  cancel-text="取消"
  :confirm-loading="state.newConversationCreating"
  @ok="confirmNewConversation"
>
  <div class="new-conversation-modal">
    <p class="new-conversation-hint">
      工作区默认自动分配；需要时在这里指定。开启项目收录后，本会话才会建立项目图谱和经验卡。
    </p>
    <div class="new-conversation-workspace">
      <span class="workspace-label">工作区</span>
      <span class="workspace-value">{{ state.newConversationWorkspace || '自动分配（按会话创建目录）' }}</span>
      <button class="workspace-pick" type="button" @click="newConversationWorkspacePicker = true">选择目录</button>
      <button v-if="state.newConversationWorkspace" class="workspace-pick" type="button" @click="state.newConversationWorkspace = ''">用默认</button>
    </div>
    <label class="project-capture-option">
      <input v-model="state.newConversationProjectCapture" type="checkbox" />
      <span>
        <strong>开启项目收录</strong>
        <small>任务完成时可能额外调用模型整理项目节点，消耗 token；关闭后不新增项目图谱。</small>
      </span>
    </label>
  </div>
</a-modal>
<DirectoryPicker v-model:open="newConversationWorkspacePicker" :initial="state.newConversationWorkspace" @select="applyNewConversationWorkspace" />

  </div>
</div>
</template>
      

<script setup>

import PageBackLink from '@/components/PageBackLink.vue'
import { computed, reactive, ref, nextTick, onMounted, onUnmounted, defineAsyncComponent, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  SendOutlined,
  StopOutlined,
  PlusOutlined,
  FolderAddOutlined
} from '@ant-design/icons-vue'
import {
  Button as AButton,
  Input as AInput,
  Tooltip as ATooltip,
  Popover as APopover
} from 'ant-design-vue'
import { message } from 'ant-design-vue'
import ChatMessageList from '../components/ChatMessageList.vue'
import ScheduledAgentThreadPanel from '@/components/ScheduledAgentThreadPanel.vue'
import PendingQuestionCard from '../components/PendingQuestionCard.vue'
import DirectoryPicker from '../components/DirectoryPicker.vue'
import { importWorkspaceSkill, listWorkspaceSkillCatalog } from '@/api/workspace'
import { listScheduledAgents } from '@/api/scheduledAgents'
import { onScheduleNotice, pushScheduleNotice } from '@/stores/scheduleNotice'
import {
  setConversationWorkspace,
  getConversationProjectCapture,
  setConversationProjectCapture
} from '@/api/scheduledAgents'
import { isHiddenInternalModuleEvent } from '@/utils/chatEventVisibility'
import { takeHomePrompt } from '@/utils/homePrompt'
import { chatClientId, pendingTurns } from '@/stores/supervisorTurns'
import { desktopPetBridge, desktopPetConversations, desktopPetTarget, selectedPetConversation, toggleDesktopPets } from '@/stores/desktopPets'

const route = useRoute()
const router = useRouter()
const SemanticMemoryWindow = defineAsyncComponent(() => import('@/components/SemanticMemoryWindow.vue'))
const semanticMemoryWindowRef = ref(null)
const terminalSelection = ref(null)
const dispatchTerminalPanel = ref(null)
let terminalSelectionId = 0
let supervisorScrollTop = 0
let terminalOpener = null

const selectDispatchTerminal = (selection) => {
  const conversationId = selection.conversationId || state.conversationId
  if (!conversationId || conversationId !== state.conversationId) return
  const current = terminalSelection.value
  if (current && current.conversationId === conversationId && current.packageId === selection.packageId &&
      current.agent?.agent_slot_id === selection.agent?.agent_slot_id &&
      current.agent?.last_task_id === selection.agent?.last_task_id &&
      current.pinnedRunId === selection.pinnedRunId && current.allowTakeover === selection.allowTakeover &&
      current.fromAttention === selection.fromAttention &&
      current.fromDesktopPet === selection.fromDesktopPet) {
    if (selection.allowTakeover && !selection.fromAttention) dispatchTerminalPanel.value?.openFromDesktopPet()
    return
  }
  if (!terminalSelection.value) supervisorScrollTop = chatBox.value?.scrollTop || 0
  terminalOpener = document.activeElement
  terminalSelection.value = {
    ...selection,
    conversationId,
    key: ++terminalSelectionId
  }
}

const returnToSupervisor = async () => {
  terminalSelection.value = null
  await nextTick()
  if (chatBox.value) chatBox.value.scrollTop = supervisorScrollTop
  terminalOpener?.focus()
  terminalOpener = null
}

const isDelegateScheduleModule = (payload = {}) => {
  const raw = [
    payload.module_name,
    payload.moduleName,
    payload.tool_name,
    payload.toolName,
    payload.module_label,
    payload.tool_label
  ]
    .map((item) => String(item || '').trim().toLowerCase())
    .filter(Boolean)
    .join(' ')
  return (
    raw.includes('delegate_agent')
    || raw.includes('agent_dispatch')
    || raw.includes('执行调度')
    || raw.includes('delegate')
  )
}

const notifySchedulePanel = (payload = {}) => {
  const slot =
    payload.agent_slot_id
    || payload.agentSlotId
    || payload.scheduled_agent?.agent_slot_id
    || payload.result?.agent_slot_id
    || payload.result?.scheduled_agent?.agent_slot_id
    || ''
  nextTick(() => {
    semanticMemoryWindowRef.value?.notifyScheduledAgent?.({
      agentSlotId: String(slot || '').trim()
    })
  })
}

const NEW_CONVERSATION_TITLE = '新话题'
const THINKING_PLACEHOLDER = '正在思考...'
const GENERIC_ERROR_MESSAGE = '抱歉，出现了一些错误，请稍后重试。'

const MAX_SEEN_CHAT_EVENTS = 400
const MAX_VISIBLE_MESSAGES = 140
const AUTO_SCROLL_THRESHOLD = 120
const TOP_SCROLL_THRESHOLD = 24
const REFRESH_INTERVAL = 2 * 60 * 1000
const ACTIVE_CONVERSATION_KEY = 'intact-view-active-conversation-id'
const suggestions = []

const state = reactive({
  messages: [],
  inputText: '',
  sseStatus: 'disconnected',
  chatSseStatus: 'disconnected',
  eventSource: null,
  chatEventSource: null,
  clientId: chatClientId,
  conversationId: '',
  conversationTitle: NEW_CONVERSATION_TITLE,
  projectCaptureEnabled: false,
  projectCaptureSaving: false,
  newConversationModalVisible: false,
  newConversationProjectCapture: false,
  newConversationWorkspace: '',
  newConversationCreating: false,
  conversations: [],
  loadingConversations: false,
  refreshTimer: null,
  isWaitingResponse: false,
  requestId: '',
  stopping: false,
  pendingResponseGroupId: ''
})

// The first response may still be queued, so the history API can lack the topic.
const topicList = computed(() => {
  const rows = [...state.conversations]
  for (const [id, turn] of pendingTurns) {
    if (!rows.some(row => row.conversation_id === id)) {
      rows.push({ conversation_id: id, title: turn.title, workspace_name: turn.title })
    }
  }
  return rows
})
let switchVersion = 0
const inputDrafts = new Map()
const chatBox = ref(null)
const visibleMessageLimit = ref(MAX_VISIBLE_MESSAGES)
const reachedTopOfVisibleWindow = ref(false)
const isDefaultConversation = computed(() => {
  if (!state.conversationId) return false
  const item = state.conversations.find(
    (row) => row?.conversation_id === state.conversationId
  )
  return Boolean(item?.is_default)
})

const clearHomeContext = async () => {
  const cid = state.conversationId
  if (!cid || state.isWaitingResponse) return
  if (!window.confirm('清空主页会话的上下文？共享笔记和日程会保留，较早对话摘要会清除。')) return
  try {
    const response = await fetch(
      `/api/chat/conversation/${encodeURIComponent(state.conversationId)}/clear`,
      { method: 'POST' }
    )
    const data = await response.json()
    if (!response.ok) {
      throw new Error(data?.error || '清空失败')
    }
    if (state.conversationId !== cid || state.isWaitingResponse) return
    resetChatView()
    state.messages = []
    state.conversationTitle = '主页会话'
    await loadConversationList()
    message.success(
      data?.deleted ? `已清空 ${data.deleted} 条上下文，共享笔记已保留` : '上下文已清空，共享笔记已保留'
    )
  } catch (error) {
    message.error(error?.message || '清空上下文失败')
  }
}

const visibleMessages = computed(() => {
  if (state.messages.length <= visibleMessageLimit.value) {
    return state.messages
  }
  return state.messages.slice(-visibleMessageLimit.value)
})
const hiddenMessageCount = computed(() => Math.max(0, state.messages.length - visibleMessages.value.length))
const canLoadOlderMessages = computed(() => hiddenMessageCount.value > 0 && reachedTopOfVisibleWindow.value)

const skillPickerOpen = ref(false)
const skillCatalogLoading = ref(false)
const skillImporting = ref(false)
const skillCatalog = ref([])
const selectedSkillPaths = ref([])
const skillPickerKeyword = ref('')
const skillTaskNote = ref('')
const skillTarget = ref('')
const pendingSkills = ref([])
const scheduledAgents = ref([])
const importedSkillCount = computed(
  () => (skillCatalog.value || []).filter((item) => item?.imported).length
)
const filteredSkillCatalog = computed(() => {
  const keyword = skillPickerKeyword.value.trim().toLowerCase()
  const rows = Array.isArray(skillCatalog.value) ? skillCatalog.value : []
  if (!keyword) return rows
  return rows.filter((item) => {
    const hay = [
      item?.display_name,
      item?.name,
      item?.description,
      item?.source_path
    ]
      .map((x) => String(x || '').toLowerCase())
      .join(' ')
    return hay.includes(keyword)
  })
})

const refreshSkillCatalog = async () => {
  const cid = state.conversationId
  skillCatalogLoading.value = true
  try {
    const data = await listWorkspaceSkillCatalog({ target_context: 'conversation', conversation_id: state.conversationId || '' })
    if (state.conversationId !== cid) return
    skillCatalog.value = Array.isArray(data?.items) ? data.items : []
    const available = new Set(skillCatalog.value.map((item) => item.source_path))
    selectedSkillPaths.value = selectedSkillPaths.value.filter((path) => available.has(path))
  } catch (error) {
    const msg = error?.response?.data?.message || error?.message || '加载 Skill 列表失败'
    message.error(msg)
  } finally {
    skillCatalogLoading.value = false
  }
}

const handleSkillPickerOpenChange = async (open) => {
  skillPickerOpen.value = open
  if (open) {
    await refreshSkillCatalog()
    await refreshScheduledAgents()
  }
}

const refreshScheduledAgents = async () => {
  const cid = String(state.conversationId || '').trim()
  if (!cid) {
    scheduledAgents.value = []
    return
  }
  try {
    const data = await listScheduledAgents(cid)
    if (state.conversationId !== cid) return
    scheduledAgents.value = Array.isArray(data?.agents) ? data.agents : []
  } catch (error) {
    if (state.conversationId === cid) scheduledAgents.value = []
  }
}

const removePendingSkill = (name) => {
  pendingSkills.value = pendingSkills.value.filter((item) => item !== name)
}

const toggleSkillPath = (sourcePath) => {
  const path = String(sourcePath || '').trim()
  if (!path) return
  if (selectedSkillPaths.value.includes(path)) {
    selectedSkillPaths.value = selectedSkillPaths.value.filter((item) => item !== path)
  } else {
    selectedSkillPaths.value = [...selectedSkillPaths.value, path]
  }
}

const importSelectedSkills = async () => {
  if (skillImporting.value || selectedSkillPaths.value.length === 0) return
  if (!state.conversationId) {
    state.conversationId = createConversationId()
    rememberConversation(state.conversationId)
  }
  const cid = state.conversationId
  skillImporting.value = true
  try {
    const data = await importWorkspaceSkill({
      source_paths: [...selectedSkillPaths.value],
      target_context: 'conversation',
      conversation_id: state.conversationId || ''
    })
    if (state.conversationId !== cid) return
    const count = Number(data?.count || data?.imported?.length || 0)
    const errCount = Array.isArray(data?.errors) ? data.errors.length : 0
    if (count > 0 && errCount === 0) {
      const importedNames = (Array.isArray(data?.imported) ? data.imported : [])
        .map((item) => String(item?.name || '').trim())
        .filter(Boolean)
      pendingSkills.value = [...new Set([...pendingSkills.value, ...importedNames])]
      message.success(`已导入 ${count} 个 Skill 到本会话；发送消息时带上`)
    } else if (count > 0) {
      message.warning(`已导入 ${count} 个，${errCount} 个失败`)
    } else {
      message.error(data?.error || data?.message || '导入 Skill 失败')
    }
    selectedSkillPaths.value = []
    await refreshSkillCatalog()
    if (count > 0 && errCount === 0) {
      skillPickerOpen.value = false
    }
  } catch (error) {
    const msg = error?.response?.data?.message || error?.message || '复制 Skill 失败'
    message.error(msg)
  } finally {
    skillImporting.value = false
  }
}

let chatRecoveryTimer = null
const chatRecoveryInFlight = new Set()
let latestChatEventTimestamp = 0

let messageIdCounter = 0
let scrollFrameId = 0
let stickToBottom = true
let generalSseReconnectTimer = null
let chatSseReconnectTimer = null
let viewActive = false
const seenChatEventKeys = new Set()
const seenChatEventOrder = []

const safeText = (value) => {
  if (value === null || value === undefined) {
    return ''
  }
  return String(value)
}

const normalizeStep = (value) => {
  const stepValue = Number(value)
  return Number.isFinite(stepValue) ? Math.trunc(stepValue) : null
}

const createMessageId = (prefix = 'msg') => {
  messageIdCounter += 1
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return `${prefix}-${crypto.randomUUID()}`
  }
  return `${prefix}-${Date.now()}-${messageIdCounter}`
}

const createConversationId = () => {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return `conv-${crypto.randomUUID()}`
  }
  return `conv-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`
}

const buildConversationTitle = (text) => {
  const normalized = safeText(text).replace(/\s+/g, ' ').trim()
  if (!normalized) {
    return NEW_CONVERSATION_TITLE
  }
  return normalized.length > 24 ? `${normalized.slice(0, 24)}...` : normalized
}

const createTextMessage = (text, type, extra = {}) => ({
  id: extra.id || createMessageId(type === 'sent' ? 'user' : 'message'),
  type,
  text: safeText(text),
  status: extra.status || 'final',
  memoryRefs: Array.isArray(extra.memoryRefs) ? extra.memoryRefs : [],
  createdAt: extra.createdAt || Date.now(),
  updatedAt: extra.updatedAt || Date.now()
})

const createMessageComponent = (component = {}) => ({
  id: component.id || createMessageId(component.type || 'component'),
  type: component.type || 'message',
  content: safeText(component.content),
  detail: safeText(component.detail),
  step: normalizeStep(component.step),
  agentName: safeText(component.agentName),
  toolName: safeText(component.toolName),
  moduleName: safeText(component.moduleName || component.module_name),
  operationName: safeText(component.operationName || component.operation_name),
  status: safeText(component.status),
  history: Array.isArray(component.history) ? component.history : [],
  cards: Array.isArray(component.cards) ? component.cards : [],
  query: safeText(component.query),
  count: Number.isFinite(Number(component.count)) ? Number(component.count) : null,
  searchMethod: safeText(component.searchMethod || component.search_method),
  cliRunId: safeText(component.cliRunId || component.cli_run_id),
  cliProvider: safeText(component.cliProvider || component.cli_provider),
  terminalChannel: safeText(component.terminalChannel || component.channel),
  responseState: safeText(component.responseState || component.response_state),
  memoryRefs: Array.isArray(component.memoryRefs || component.memory_refs)
    ? (component.memoryRefs || component.memory_refs)
    : [],
  placeholder: Boolean(component.placeholder)
})

const createAssistantMessageGroup = ({ id, pending = false, placeholder = '' } = {}) => {
  const group = {
    id: id || createMessageId('assistant-group'),
    type: 'received',
    status: pending ? 'pending' : 'final',
    responseState: '',
    createdAt: Date.now(),
    updatedAt: Date.now(),
    messageComponents: []
  }

  if (placeholder) {
    group.messageComponents.push(createMessageComponent({
      type: 'system',
      content: placeholder,
      placeholder: true
    }))
  }

  state.messages.push(group)
  return group
}

const findMessageById = (messageId) => {
  if (!messageId) {
    return null
  }
  return state.messages.find((item) => item.id === messageId) || null
}

const ensureAssistantGroup = (messageId = '', options = {}) => {
  const targetId = messageId || createMessageId('assistant-group')
  let group = findMessageById(targetId)
  if (!group) {
    group = createAssistantMessageGroup({
      id: targetId,
      pending: options.pending !== false,
      placeholder: options.placeholder || ''
    })
  }

  if (!Array.isArray(group.messageComponents)) {
    group.messageComponents = []
  }

  if (options.pending === true) {
    group.status = 'pending'
  } else if (options.pending === false) {
    group.status = 'final'
  }

  group.updatedAt = Date.now()
  return group
}

const stripPlaceholderComponents = (group) => {
  if (!group || !Array.isArray(group.messageComponents)) {
    return
  }

  const nextComponents = group.messageComponents.filter((component) => !component?.placeholder)
  if (nextComponents.length !== group.messageComponents.length) {
    group.messageComponents = nextComponents
  }
}

const appendComponentToGroup = (groupId, component, options = {}) => {
  const group = ensureAssistantGroup(groupId, {
    pending: options.pending !== false,
    placeholder: options.placeholder || ''
  })
  const normalizedComponent = createMessageComponent(component)

  if (normalizedComponent.type === 'cli_terminal' && normalizedComponent.cliRunId) {
    const existing = group.messageComponents.find((item) =>
      item?.type === 'cli_terminal' && item?.cliRunId === normalizedComponent.cliRunId
    )
    if (existing) {
      // Terminal output is replayed from the durable CLI event stream. Keep only a
      // small fallback here so the chat cache never grows with every stdout chunk.
      existing.content = safeText(normalizedComponent.content) || safeText(existing.content)
      existing.cliProvider = normalizedComponent.cliProvider || existing.cliProvider
      existing.terminalChannel = normalizedComponent.terminalChannel || existing.terminalChannel
      group.updatedAt = Date.now()
      scrollToBottom()
      return group.id
    }
  }

  if (
    normalizedComponent.content
    || normalizedComponent.detail
    || normalizedComponent.history.length > 0
    || normalizedComponent.cards.length > 0
    || normalizedComponent.agentName
    || normalizedComponent.toolName
    || normalizedComponent.type === 'cli_terminal'
    || normalizedComponent.type === 'error'
  ) {
    stripPlaceholderComponents(group)
  }

  group.messageComponents.push(normalizedComponent)
  group.updatedAt = Date.now()

  if (options.pending === false) {
    group.status = 'final'
  }

  scrollToBottom()
  return group.id
}

const replacePendingMessageGroup = (groupId, content, componentType = 'message') => {
  const group = ensureAssistantGroup(groupId, { pending: false })
  group.messageComponents = [
    createMessageComponent({
      type: componentType,
      content
    })
  ]
  group.status = 'final'
  group.updatedAt = Date.now()

  if (state.pendingResponseGroupId === groupId) {
    state.pendingResponseGroupId = ''
  }

  state.isWaitingResponse = false
  stopChatRecoveryTimer()
  scrollToBottom(true)
}

const completeResponseGroup = (groupId, fallbackContent = '', responseState = '') => {
  const targetId = groupId || state.pendingResponseGroupId
  const group = findMessageById(targetId)

  if (group) {
    stripPlaceholderComponents(group)
    if (!group.messageComponents.length && fallbackContent) {
      group.messageComponents = [
        createMessageComponent({
          type: 'message',
          content: fallbackContent
        })
      ]
    }
    group.status = 'final'
    if (responseState) {
      group.responseState = responseState
    }
    group.updatedAt = Date.now()
  }

  if (state.pendingResponseGroupId === targetId) {
    state.pendingResponseGroupId = ''
  }

  state.isWaitingResponse = false
  stopChatRecoveryTimer()
  scrollToBottom(true)
}

const buildChatEventKey = (payload) => {
  if (!payload || typeof payload !== 'object') {
    return ''
  }

  if (payload.timestamp !== undefined && payload.timestamp !== null) {
    return `ts:${payload.timestamp}`
  }

  const rawType = safeText(payload.type)
  if (rawType === 'file_cards') {
    const cards = Array.isArray(payload.cards)
      ? payload.cards
      : (Array.isArray(payload.file_items) ? payload.file_items : [])
    const cardSignature = cards
      .map((card) => safeText(card?.file_path || card?.path || card?.download_path || card?.file_name || card?.title))
      .filter(Boolean)
      .join(',')
    return [
      rawType,
      safeText(payload.bubbleId || payload.id),
      safeText(payload.query),
      safeText(payload.count ?? cards.length),
      cardSignature
    ].join('|')
  }

  if (rawType === 'cli_terminal') {
    const runId = safeText(payload.cli_run_id || payload.run_id)
    const channel = safeText(payload.channel || 'stdout')
    const text = safeText(payload.text ?? payload.content ?? payload.data ?? payload.message)
    return ['cli_terminal', runId, channel, text].join('|')
  }

  const role = safeText(payload.role)
  const step = normalizeStep(payload.step)
  const status = safeText(payload.status)
  const content = safeText(payload.content ?? payload.data ?? payload.message ?? payload.result)
  return [rawType, role, step ?? '', status, content].join('|')
}

const rememberChatEventKey = (key) => {
  if (!key) {
    return true
  }
  if (seenChatEventKeys.has(key)) {
    return false
  }

  seenChatEventKeys.add(key)
  seenChatEventOrder.push(key)
  if (seenChatEventOrder.length > MAX_SEEN_CHAT_EVENTS) {
    const oldestKey = seenChatEventOrder.shift()
    if (oldestKey) {
      seenChatEventKeys.delete(oldestKey)
    }
  }
  return true
}

const rememberLatestChatTimestamp = (payload) => {
  const timestamp = Number(payload?.timestamp)
  if (Number.isFinite(timestamp) && timestamp > latestChatEventTimestamp) {
    latestChatEventTimestamp = timestamp
  }
}

const clearGeneralSseReconnectTimer = () => {
  if (generalSseReconnectTimer) {
    clearTimeout(generalSseReconnectTimer)
    generalSseReconnectTimer = null
  }
}

const clearChatSseReconnectTimer = () => {
  if (chatSseReconnectTimer) {
    clearTimeout(chatSseReconnectTimer)
    chatSseReconnectTimer = null
  }
}

const stopChatRecoveryTimer = () => {
  if (chatRecoveryTimer) {
    clearInterval(chatRecoveryTimer)
    chatRecoveryTimer = null
  }
}

const updateStickToBottom = () => {
  const element = chatBox.value
  if (!element) {
    stickToBottom = true
    return
  }

  const distanceToBottom = element.scrollHeight - element.scrollTop - element.clientHeight
  stickToBottom = distanceToBottom <= AUTO_SCROLL_THRESHOLD
}

const updateReachedTopOfVisibleWindow = () => {
  const element = chatBox.value
  if (!element) {
    reachedTopOfVisibleWindow.value = false
    return
  }
  reachedTopOfVisibleWindow.value = element.scrollTop <= TOP_SCROLL_THRESHOLD
}

const updateChatViewportState = () => {
  updateStickToBottom()
  updateReachedTopOfVisibleWindow()
}

const handleChatScroll = () => {
  updateChatViewportState()
}

const showOlderMessages = () => {
  if (hiddenMessageCount.value <= 0) {
    return
  }
  visibleMessageLimit.value = Math.min(
    state.messages.length,
    visibleMessageLimit.value + MAX_VISIBLE_MESSAGES
  )
  nextTick(() => {
    const element = chatBox.value
    if (element) {
      element.scrollTop = 0
    }
    updateChatViewportState()
  })
}

const cancelScheduledScroll = () => {
  if (scrollFrameId) {
    window.cancelAnimationFrame(scrollFrameId)
    scrollFrameId = 0
  }
}

const scrollToBottom = (force = false) => {
  if (!force && !stickToBottom) {
    return
  }

  if (scrollFrameId) {
    return
  }

  scrollFrameId = window.requestAnimationFrame(() => {
    scrollFrameId = 0
    nextTick(() => {
      const element = chatBox.value
      if (!element) {
        return
      }
      element.scrollTop = element.scrollHeight
      stickToBottom = true
      reachedTopOfVisibleWindow.value = false
    })
  })
}

const resetChatView = () => {
  stopChatRecoveryTimer()
  latestChatEventTimestamp = 0

  seenChatEventKeys.clear()
  seenChatEventOrder.length = 0
  state.isWaitingResponse = false
  state.pendingResponseGroupId = ''
  state.requestId = ''
  state.stopping = false
  state.messages = []
  visibleMessageLimit.value = MAX_VISIBLE_MESSAGES
  cancelScheduledScroll()
  stickToBottom = true
  reachedTopOfVisibleWindow.value = false
  semanticMemoryWindowRef.value?.beginMemoryTurn?.()
}

let lastHomeHistoryId = 0
let homeHistoryBusy = false
const applyConversationHistory = (history) => {
  resetChatView()
  lastHomeHistoryId = Number((history || []).at(-1)?.id || 0)
  const nextMessages = []

  ;(history || []).forEach((item, index) => {
    const baseId = item?.id ?? index
    // Background pushes (schedule reminders / wake results) are stored with an
    // empty user side; skip the empty bubble instead of rendering it.
    if (String(item?.user || '').trim()) {
      nextMessages.push(createTextMessage(item.user, 'sent', {
        id: `history-user-${baseId}`
      }))
    }
    nextMessages.push(createTextMessage(item.assistant, 'received', {
      id: `history-assistant-${baseId}`,
      memoryRefs: item?.memory_refs || []
    }))
  })

  state.messages = nextMessages
  const cid = state.conversationId
  nextTick(() => {
    if (cid !== state.conversationId || state.isWaitingResponse) return
    const latestTurn = (history || []).at(-1)
    semanticMemoryWindowRef.value?.setCurrentMemoryRefs?.(latestTurn?.memory_refs || [])
    updateChatViewportState()
    scrollToBottom(true)
  })
}

const formatConversationTime = (value) => {
  if (!value) {
    return ''
  }
  const text = safeText(value).replace('T', ' ')
  return text.length > 16 ? text.slice(0, 16) : text
}

const loadConversationList = async () => {
  state.loadingConversations = true
  try {
    const response = await fetch('/api/chat/conversations?client_type=all&limit=100')
    const data = await response.json()
    state.conversations = Array.isArray(data?.conversations) ? data.conversations : []
  } catch (error) {
    console.error('加载话题列表失败:', error)
  } finally {
    state.loadingConversations = false
  }
}

const loadConversationHistory = async (conversationId) => {
  const response = await fetch(`/api/chat/history?conversation_id=${encodeURIComponent(conversationId)}`)
  if (!response.ok) {
    throw new Error(`加载话题失败: ${response.status}`)
  }
  return response.json()
}

let panelUpdate = Promise.resolve()
const rememberConversation = (conversationId) => {
  const value = String(conversationId || '').trim()
  if (value) {
    selectedPetConversation.value = value
    localStorage.setItem(ACTIVE_CONVERSATION_KEY, value)
    panelUpdate = panelUpdate.then(() => fetch('/api/workspace/desktop-panel/active-conversation', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ conversation_id: value })
    })).catch(() => {})
  }
}

const restoreActiveConversation = async ({ preserveOnError = false } = {}) => {
  const savedId = String(localStorage.getItem(ACTIVE_CONVERSATION_KEY) || '').trim()
  if (!savedId) return false
  try {
    await activateTopic({ conversation_id: savedId })
    return true
  } catch (error) {
    if (preserveOnError) {
      state.conversationId = savedId
      message.warning('上次会话暂时无法恢复，消息已留在输入框。')
      return null
    }
    console.warn('恢复上次话题失败，将创建新话题:', error)
    localStorage.removeItem(ACTIVE_CONVERSATION_KEY)
    return false
  }
}

const syncProjectCaptureState = async (conversationId) => {
  const cid = String(conversationId || '').trim()
  if (!cid) {
    state.projectCaptureEnabled = false
    return
  }
  try {
    const data = await getConversationProjectCapture(cid)
    if (cid !== state.conversationId) return
    state.projectCaptureEnabled = Boolean(data?.project_capture_enabled)
  } catch (error) {
    if (cid === state.conversationId) state.projectCaptureEnabled = false
  }
}

const toggleProjectCapture = async () => {
  const cid = String(state.conversationId || '').trim()
  if (!cid || state.projectCaptureSaving) return
  const next = !state.projectCaptureEnabled
  state.projectCaptureSaving = true
  try {
    const data = await setConversationProjectCapture(cid, next)
    if (cid !== state.conversationId) return
    state.projectCaptureEnabled = Boolean(data?.project_capture_enabled)
    message.success(next ? '已开启项目收录' : '已关闭项目收录')
  } catch (error) {
    message.error(error?.response?.data?.message || error?.message || '项目收录设置失败')
  } finally {
    state.projectCaptureSaving = false
  }
}

const openNewConversationModal = () => {
  state.newConversationProjectCapture = false
  state.newConversationModalVisible = true
}

const newConversationWorkspacePicker = ref(false)
const applyNewConversationWorkspace = (path) => {
  state.newConversationWorkspace = String(path || '')
}

const confirmNewConversation = async () => {
  state.newConversationCreating = true
  const projectCapture = Boolean(state.newConversationProjectCapture)
  state.newConversationModalVisible = false
  try {
    await createNewConversation({ projectCapture, workspaceDir: state.newConversationWorkspace, pickWorkspace: false })
  } finally {
    state.newConversationCreating = false
  }
}

const createNewConversation = async ({ projectCapture = false, pickWorkspace = true, workspaceDir = '' } = {}) => {

  ++switchVersion
  const cid = createConversationId()
  resetChatView()
  state.conversationId = cid
  state.conversationTitle = NEW_CONVERSATION_TITLE
  state.projectCaptureEnabled = false
  rememberConversation(state.conversationId)

  // A conversation owns one CLI workspace.  Pick it at creation (like choosing a
  // project); cancelling the picker keeps the server-side default.
  let resolvedWorkspace = String(workspaceDir || '')
  if (!resolvedWorkspace) {
    try {
      if (pickWorkspace && window.electronAPI?.dialog?.selectDirectory) {
        resolvedWorkspace = await window.electronAPI.dialog.selectDirectory({
          title: '选择本会话工作区（取消则使用默认目录）',
          buttonLabel: '使用此目录'
        })
      }
    } catch (error) {
      resolvedWorkspace = ''
    }
  }
  if (resolvedWorkspace) {
    try {
      await setConversationWorkspace(cid, resolvedWorkspace)
    } catch (error) {
      const detail = error?.response?.data?.message || error?.message || ''
      message.warning(detail ? `${detail} 本会话将使用默认目录。` : '工作区设置失败，将使用默认目录')
    }
  }

  try {
    const data = await setConversationProjectCapture(cid, projectCapture)
    if (cid !== state.conversationId) return
    state.projectCaptureEnabled = Boolean(data?.project_capture_enabled)
  } catch (error) {
    if (cid !== state.conversationId) return
    state.projectCaptureEnabled = false
    message.warning('项目收录设置失败，本会话按普通记忆处理')
  }

  await loadConversationList()
}

const activateTopic = async (item) => {
  const cid = item.conversation_id
  const version = ++switchVersion
  if (cid === state.conversationId) return
  const turn = pendingTurns.get(cid)
  const data = turn ? null : await loadConversationHistory(cid)
  if (version !== switchVersion || !viewActive) return
  resetChatView()
  state.conversationId = cid
  rememberConversation(cid)
  state.conversationTitle = turn?.title || item.title || data?.title || NEW_CONVERSATION_TITLE
  state.projectCaptureEnabled = false
  void syncProjectCaptureState(cid)
  if (turn) {
    state.messages = turn.messages
    state.pendingResponseGroupId = turn.groupId
    state.isWaitingResponse = true
    state.requestId = turn.requestId
    state.stopping = turn.stopping
    lastHomeHistoryId = turn.historyId
    latestChatEventTimestamp = turn.after
    if (turn.error) return failTurn(cid, turn, turn.error)
    startChatRecoveryTimer()
    if (turn.requestId) void syncChatMessages()
    scrollToBottom(true)
  } else {
    applyConversationHistory(data.history || [])
  }
}

const switchConversation = async (item) => {
  if (!item?.conversation_id) return
  try {
    await activateTopic(item)
  } catch (error) {
    console.error('切换话题失败:', error)
    message.error('切换话题失败')
  }
}

const handleSendWithPrevent = (event) => {
  event?.preventDefault?.()
  handleSend()
}

const handleSend = () => {
  if (state.inputText && !state.isWaitingResponse) {
    sendMessage()
  }
}

const startPeriodicRefresh = () => {
  if (state.refreshTimer) {
    clearInterval(state.refreshTimer)
  }

  state.refreshTimer = setInterval(() => {
    if (!state.eventSource || state.sseStatus !== 'connected') {
      connectSSE()
    }
  }, REFRESH_INTERVAL)
}

const appendMessage = (text, type) => {
  state.messages.push(createTextMessage(text, type))
  scrollToBottom()
}

let homeHistoryTimer
async function syncHomeConversationHistory() {
  const id = state.conversationId
  if (!viewActive || document.hidden || homeHistoryBusy || state.isWaitingResponse ||
      !state.conversations.some(item => item.is_default && item.conversation_id === id)) return
  homeHistoryBusy = true
  try {
    const response = await fetch('/api/chat/history?conversation_id=' + encodeURIComponent(id) +
      '&after_id=' + lastHomeHistoryId)
    if (!response.ok) return
    const { history } = await response.json()
    if (!viewActive || state.conversationId !== id || state.isWaitingResponse || !Array.isArray(history)) return
    for (const row of history) {
      lastHomeHistoryId = Math.max(lastHomeHistoryId, row.id)
      if (row.client_type !== 'floating_window' || !row.user) continue
      const assistantId = 'history-assistant-' + row.id
      if (state.messages.some(item => item.id === assistantId)) continue
      state.messages.push(
        createTextMessage(row.user, 'sent', { id: 'history-user-' + row.id }),
        createTextMessage(row.assistant, 'received', { id: assistantId, memoryRefs: row.memory_refs || [] })
      )
      scrollToBottom()
    }
  } catch {
    // A temporary disconnect is caught by the next history refresh.
  } finally {
    homeHistoryBusy = false
  }
}

const SCHEDULE_CHAT_TYPES = new Set([
  'schedule_reminder',
  'schedule_agent_result',
  'schedule_proactive'
])
let unsubscribeScheduleNotice = null

const handleScheduleNotice = (notice) => {
  if (!notice || !SCHEDULE_CHAT_TYPES.has(notice.type)) return
  if (notice.conversationId && notice.conversationId !== state.conversationId) return
  appendMessage(notice.text, 'received')
}

const enqueueScheduleNotice = (payload) => pushScheduleNotice(payload || {})

const openConversationById = async (conversationId) => {
  const target = String(conversationId || '').trim()
  if (target) await switchConversation({ conversation_id: target })
}

const handleOpenConversationEvent = (event) => {
  openConversationById(event?.detail?.conversationId)
}

const parseEventPayload = (rawText) => {
  try {
    return JSON.parse(rawText)
  } catch (_error) {
    try {
      return JSON.parse(
        safeText(rawText)
          .replace(/\n/g, '\\n')
          .replace(/\r/g, '\\r')
          .replace(/\t/g, '\\t')
      )
    } catch (nestedError) {
      console.error('无法解析 SSE 消息:', nestedError, rawText)
      return {
        type: 'message',
        data: rawText
      }
    }
  }
}

const connectSSE = () => {
  clearGeneralSseReconnectTimer()

  if (state.eventSource) {
    state.eventSource.close()
  }

  const eventSource = new EventSource('/api/connect/events')

  eventSource.onopen = () => {
    state.sseStatus = 'connected'
    clearGeneralSseReconnectTimer()
  }

  eventSource.onmessage = (event) => {
    try {
      if (event.data === 'Connected' || event.data === '{}') {
        return
      }

      const data = parseEventPayload(event.data)

      if (
        data.type === 'schedule_reminder'
        || data.type === 'schedule_agent_result'
        || data.type === 'schedule_proactive'
      ) {
        // Schedule events go to the notice bar first; a chat bubble is only
        // added for the conversation that is actually open.
        enqueueScheduleNotice(data)
      } else if (data.type === 'daily_report') {
        // Daily report is displayed in the home view.
      } else if (data.type === 'error') {
        console.error('SSE 错误:', data.message)
      } else if (data.type === 'message' && data.data && (!data.conversation_id || data.conversation_id === state.conversationId)) {
        appendMessage(data.data, 'received')
      }
    } catch (error) {
      if (event.data !== '{}' && event.data !== 'Connected') {
        console.error('处理 SSE 消息错误:', error)
        appendMessage(`收到系统消息: ${event.data}`, 'received')
      }
    }
  }

  eventSource.onerror = (error) => {
    console.error('SSE 连接错误:', error)
    state.sseStatus = 'error'
    state.eventSource = null

    const delay = 5000 + Math.random() * 5000
    clearGeneralSseReconnectTimer()
    generalSseReconnectTimer = window.setTimeout(() => {
      generalSseReconnectTimer = null
      if (viewActive && !state.eventSource) {
        state.sseStatus = 'disconnected'
        connectSSE()
      }
    }, delay)
  }

  state.eventSource = eventSource
}

const normalizeChatPayload = (payload) => {
  const rawType = safeText(payload?.type || 'message')
  const content = safeText(payload?.content ?? payload?.data ?? payload?.message ?? payload?.result)
  const detail = safeText(payload?.detail ?? payload?.full_content ?? payload?.fullContent)
  const step = normalizeStep(payload?.step)
  const responseState = safeText(payload?.response_state || payload?.responseState)

  if (isHiddenInternalModuleEvent(payload)) {
    return { ignore: true }
  }

  if (
    rawType === 'connected'
    || rawType === 'status'
    || rawType === 'state'
    || rawType === 'system_state'
    || rawType === 'heartbeat'
    || payload?.role === 'user'
  ) {
    return { ignore: true }
  }

  if (rawType === 'cli_terminal') {
    return {
      component: {
        type: 'cli_terminal',
        content: safeText(payload?.text ?? content),
        cliRunId: payload?.cli_run_id || payload?.run_id || '',
        cliProvider: payload?.cli_provider || payload?.provider || '',
        terminalChannel: payload?.channel || 'stdout'
      },
      terminal: false
    }
  }

  if (rawType === 'agent' || rawType === 'agent_result') {
    return {
      component: {
        type: 'agent',
        agentName: payload.agent_name || payload.agentName || 'Agent',
        content,
        detail,
        step
      },
      terminal: false
    }
  }

  if (rawType === 'think' || rawType === 'thinking') {
    return {
      component: {
        type: 'think',
        content: content || THINKING_PLACEHOLDER,
        detail,
        step,
        toolName: payload.module_label || payload.tool_name || payload.toolName || payload.module_name || '',
        moduleName: payload.module_name || '',
        operationName: payload.operation_label || payload.operation || '',
        status: payload.status || 'running'
      },
      terminal: false
    }
  }

  if (rawType === 'tool' || rawType === 'tool_result') {
    return {
      component: {
        type: 'tool',
        content,
        detail,
        step,
        toolName: payload.module_label || payload.tool_name || payload.toolName || payload.module_name || '',
        moduleName: payload.module_name || '',
        operationName: payload.operation_label || payload.operation || '',
        status: payload.status || '',
        history: payload.tool_history || payload.toolHistory || []
      },
      terminal: false
    }
  }

  if (rawType === 'file_cards') {
    const cards = Array.isArray(payload?.cards)
      ? payload.cards
      : (Array.isArray(payload?.file_items) ? payload.file_items : [])
    return {
      component: {
        type: 'file_cards',
        content: content || `已找到 ${cards.length} 个相关文件`,
        detail,
        step,
        cards,
        query: payload.query || '',
        count: payload.count ?? cards.length,
        searchMethod: payload.search_method || payload.searchMethod || ''
      },
      terminal: false
    }
  }

  if (rawType === 'system' || rawType === 'planning' || rawType === 'progress') {
    return {
      component: {
        type: 'system',
        content: content || 'System update',
        detail,
        step
      },
      terminal: false
    }
  }

  if (rawType === 'message') {
    return {
      component: {
        type: 'message',
        content,
        detail,
        step,
        responseState,
        memoryRefs: payload?.memory_refs || payload?.memoryRefs || []
      },
      terminal: true,
      responseState
    }
  }

  if (rawType === 'final' || rawType === 'complete' || rawType === 'done') {
    return {
      component: {
        type: 'message',
        content: content || '任务已完成',
        step,
        memoryRefs: payload?.memory_refs || payload?.memoryRefs || []
      },
      terminal: true
    }
  }

  if (rawType === 'error') {
    return {
      component: {
        type: 'error',
        content: content || GENERIC_ERROR_MESSAGE,
        detail,
        step
      },
      terminal: true
    }
  }

  if (rawType === 'task_complete') {
    return {
      terminal: true
    }
  }

  return {
    component: {
      type: 'system',
      content: content || JSON.stringify(payload),
      detail,
      step
    },
    terminal: false
  }
}

const handleChatPayload = (payload) => {
  if (!payload || typeof payload !== 'object') {
    return
  }

  const cid = state.conversationId
  const turn = pendingTurns.get(cid)
  if (!viewActive || !turn || !turn.requestId || payload.conversation_id !== cid ||
      payload.request_id !== turn.requestId || state.pendingResponseGroupId !== turn.groupId) return
  if (Number(payload.timestamp) <= turn.after) return
  const normalizedPayload = normalizeChatPayload(payload)
  if (normalizedPayload.ignore) {
    return
  }

  const chatEventKey = buildChatEventKey(payload)
  if (!rememberChatEventKey(chatEventKey)) {
    return
  }

  rememberLatestChatTimestamp(payload)
  turn.after = latestChatEventTimestamp

  const targetGroupId = turn.groupId
  if (normalizedPayload.component) {
    appendComponentToGroup(targetGroupId, normalizedPayload.component, {
      pending: !normalizedPayload.terminal
    })

    // 调度成功/出现后：切到「调度」tab 并高亮对应智能体
    const componentType = String(normalizedPayload.component?.type || '')
    if (
      (componentType === 'tool' || componentType === 'agent')
      && isDelegateScheduleModule(payload)
    ) {
      notifySchedulePanel(payload)
    }
  }

  if (normalizedPayload.terminal) {
    pendingTurns.delete(cid)
    completeResponseGroup(targetGroupId, normalizedPayload.component?.content, normalizedPayload.responseState)
    if (!state.conversations.some(item => item.conversation_id === cid)) void loadConversationList()
    if (normalizedPayload.component?.type === 'message') {
      nextTick(() => {
        if (state.conversationId !== cid || state.isWaitingResponse) return
        semanticMemoryWindowRef.value?.setCurrentMemoryRefs?.(
          normalizedPayload.component?.memoryRefs || []
        )
      })
    }
  }
}

const syncChatMessages = async (clientId = state.clientId) => {
  const cid = state.conversationId
  const id = state.requestId
  if (!clientId || !id || chatRecoveryInFlight.has(id)) {
    return
  }

  chatRecoveryInFlight.add(id)
  try {
    const after = latestChatEventTimestamp
    const params = new URLSearchParams({
      client_id: clientId,
      client_type: 'web', conversation_id: cid, request_id: id
    })
    if (after > 0) {
      params.set('after', String(after))
    }

    const response = await fetch(`/api/chat/messages?${params.toString()}`)
    if (!response.ok) {
      return
    }

    const payload = await response.json()
    const messages = Array.isArray(payload?.messages) ? payload.messages : []
    if (state.conversationId !== cid || state.requestId !== id) return
    messages.forEach(handleChatPayload)
    // A background turn may outlive the event cache or a backend restart.
    if (payload.pending === false && state.requestId === id && pendingTurns.has(cid)) {
      const data = await loadConversationHistory(cid)
      if (state.conversationId !== cid || state.requestId !== id || !pendingTurns.has(cid)) return
      const turn = pendingTurns.get(cid)
      if (Number(data.history?.at(-1)?.id || 0) > turn.historyId) {
        pendingTurns.delete(cid)
        applyConversationHistory(data.history)
        if (!state.conversations.some(item => item.conversation_id === cid)) void loadConversationList()
      } else {
        failTurn(cid, turn, '任务已结束，未找到本轮回复。')
      }
    }
  } catch (error) {
    console.warn('补拉聊天消息失败:', error)
  } finally {
    chatRecoveryInFlight.delete(id)
  }
}

const startChatRecoveryTimer = () => {
  stopChatRecoveryTimer()
  chatRecoveryTimer = setInterval(() => {
    if (!state.isWaitingResponse) {
      stopChatRecoveryTimer()
      return
    }
    const cid = state.conversationId
    const turn = pendingTurns.get(cid)
    if (turn?.error) return failTurn(cid, turn, turn.error)
    if (turn?.requestId && !state.requestId) state.requestId = turn.requestId
    void syncChatMessages()
  }, 4000)
}

const connectChatSSE = (clientId) => {
  if (!clientId) {
    return
  }

  clearChatSseReconnectTimer()

  if (state.chatEventSource) {
    state.chatEventSource.close()
  }

  state.chatSseStatus = 'disconnected'
  const eventSource = new EventSource(`/api/chat/sse?client_id=${clientId}&client_type=web`)

  eventSource.onopen = () => {
    state.chatSseStatus = 'connected'
    clearChatSseReconnectTimer()
  }

  eventSource.onmessage = (event) => {
    try {
      if (event.data === 'Connected') {
        return
      }
      handleChatPayload(JSON.parse(event.data))
    } catch (error) {
      console.error('处理聊天 SSE 消息错误:', error, event.data)
    }
  }

  eventSource.onerror = (error) => {
    console.error('聊天 SSE 连接错误:', error)
    state.chatSseStatus = 'error'

    if (state.chatEventSource === eventSource) {
      state.chatEventSource.close()
      state.chatEventSource = null
    }

    const delay = 3000 + Math.random() * 2000
    clearChatSseReconnectTimer()
    chatSseReconnectTimer = window.setTimeout(() => {
      chatSseReconnectTimer = null
      if (viewActive && state.isWaitingResponse) {
        connectChatSSE(clientId)
      }
    }, delay)
  }

  state.chatEventSource = eventSource
}

const stopSupervisorTurn = async () => {
  const id = state.requestId
  const turn = pendingTurns.get(state.conversationId)
  if (!turn || !id || !state.isWaitingResponse || state.stopping) return
  turn.stopping = state.stopping = true
  try {
    const response = await fetch('/api/chat/stop', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        request_id: id, client_id: state.clientId, conversation_id: state.conversationId
      })
    })
    if (response.status === 404) {
      turn.stopping = false
      if (state.requestId !== id) return
      await syncChatMessages()
      if (state.requestId === id && state.isWaitingResponse) {
        failTurn(state.conversationId, turn, '本轮已结束，请查看会话记录。')
      }
    } else if (!response.ok) {
      throw new Error('停止请求未成功，请重试')
    }
  } catch (error) {
    turn.stopping = false
    if (state.requestId !== id) return
    state.stopping = false
    message.error(error.message || '停止请求失败')
  }
}

const sendMessage = async ({ restoreDraftOnError = false } = {}) => {
  const text = state.inputText.trim()
  if (!text || state.isWaitingResponse) {
    return
  }

  const userInput = text
  semanticMemoryWindowRef.value?.beginMemoryTurn?.()

  if (!state.conversationId) {
    state.conversationId = createConversationId()
    rememberConversation(state.conversationId)
  }

  if (!state.messages.length || state.conversationTitle === NEW_CONVERSATION_TITLE) {
    state.conversationTitle = buildConversationTitle(userInput)
  }

  state.inputText = ''
  appendMessage(userInput, 'sent')

  const aiMessageGroupId = createAssistantMessageGroup({
    id: createMessageId('assistant-pending'),
    pending: true,
    placeholder: THINKING_PLACEHOLDER
  }).id

  const cid = state.conversationId
  const turn = beginPendingTurn(cid, aiMessageGroupId)
  const skills = { skills: pendingSkills.value, skill_note: skillTaskNote.value.trim(), skill_target: skillTarget.value }
  pendingSkills.value = []
  skillTaskNote.value = ''
  skillTarget.value = ''
  try {
    const response = await fetch('/api/chat/', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ message: userInput, client_id: state.clientId, conversation_id: cid, ...skills })
    })
    if (!response.ok) throw new Error('请求失败 ' + response.status)
    const data = await response.json()
    if (!data.request_id || data.conversation_id !== cid) {
      failTurn(cid, turn, data.task_error === 'queue_full' ? '任务队列已满，请稍后再试。' : GENERIC_ERROR_MESSAGE)
      return
    }
    acceptTurn(cid, turn, data.request_id)
  } catch (error) {
    if (cid === state.conversationId && restoreDraftOnError && !state.inputText) state.inputText = userInput
    failTurn(cid, turn, GENERIC_ERROR_MESSAGE)
  }
}

const beginPendingTurn = (cid, groupId) => {
  const turn = {
    groupId, messages: state.messages, title: state.conversationTitle,
    historyId: lastHomeHistoryId, after: 0, requestId: '', stopping: false
  }
  pendingTurns.set(cid, turn)
  state.pendingResponseGroupId = groupId
  state.requestId = ''
  state.stopping = false
  state.isWaitingResponse = true
  latestChatEventTimestamp = 0
  startChatRecoveryTimer()
  if (!state.chatEventSource || state.chatEventSource.readyState === 2) connectChatSSE(state.clientId)
  scrollToBottom(true)
  return turn
}

const acceptTurn = (cid, turn, id) => {
  turn.requestId = id
  if (!viewActive || state.conversationId !== cid || pendingTurns.get(cid) !== turn) return
  state.requestId = id
  // Catch events emitted before the POST acknowledgement.
  void syncChatMessages()
}

const failTurn = (cid, turn, error) => {
  turn.error = error
  if (state.conversationId !== cid || pendingTurns.get(cid) !== turn || !viewActive) return
  pendingTurns.delete(cid)
  replacePendingMessageGroup(turn.groupId, error, 'error')
}

const submitDecision = async (packageId, text) => {
  const cid = state.conversationId
  if (!cid || state.isWaitingResponse || pendingTurns.has(cid)) return false
  semanticMemoryWindowRef.value?.beginMemoryTurn?.()
  appendMessage(text, 'sent')
  const group = createAssistantMessageGroup({ pending: true, placeholder: THINKING_PLACEHOLDER })
  const turn = beginPendingTurn(cid, group.id)
  try {
    const response = await fetch('/api/chat/decision', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        conversation_id: cid, package_id: packageId, answer: text, client_id: state.clientId
      })
    })
    const data = await response.json()
    if (!response.ok || !data.response?.request_id || data.response.conversation_id !== cid) {
      failTurn(cid, turn, data.error === 'queue_full' ? '任务队列已满，请稍后再试。' : '提交决定失败，请重试。')
      return false
    }
    acceptTurn(cid, turn, data.response.request_id)
    return true
  } catch {
    failTurn(cid, turn, '提交决定失败，请重试。')
    return false
  }
}

const usePrompt = (prompt) => {
  state.inputText = prompt
  sendMessage()
}

const handleVisibilityChange = () => {
  if (document.visibilityState === 'visible') {
    nextTick(() => {
      updateChatViewportState()
      scrollToBottom()
    })
  }
}

const desktopPetsSaving = ref(false)
const terminalViewReady = ref(false)
const desktopPetsEnabled = computed(() => desktopPetConversations.value.includes(state.conversationId))

async function toggleConversationDesktopPets() {
  desktopPetsSaving.value = true
  try {
    await toggleDesktopPets(state.conversationId)
  } catch {
    message.error('桌宠开关更新失败')
  } finally {
    desktopPetsSaving.value = false
  }
}

watch([desktopPetTarget, terminalViewReady], ([pet, ready]) => {
  if (!pet || !ready) return
  desktopPetTarget.value = null
  if (pet.conversationId !== state.conversationId) return
  selectDispatchTerminal({
    conversationId: pet.conversationId,
    fromDesktopPet: true,
    allowTakeover: pet.mode === 'execute',
    fromAttention: Boolean(pet.fromAttention),
    pinnedRunId: pet.fromAttention ? pet.runId : '',
    title: pet.label + (pet.mode === 'consult' ? ' · 咨询' : pet.mode === 'audit' ? ' · 审计' : ''),
    agent: {
      agent_slot_id: pet.slot, provider_name: pet.provider, status: pet.status, last_task_id: pet.taskId,
      last_turn_id: pet.fromAttention && pet.mode === 'consult' ? pet.runId : ''
    }
  })
})

watch(() => state.conversationId, (cid, old) => {
  terminalSelection.value = null
  if (old) {
    if (state.inputText || pendingSkills.value.length || skillTaskNote.value || skillTarget.value) {
      inputDrafts.set(old, { text: state.inputText, skills: pendingSkills.value, note: skillTaskNote.value, target: skillTarget.value })
    } else inputDrafts.delete(old)
  }
  const draft = inputDrafts.get(cid)
  state.inputText = draft?.text || ''
  pendingSkills.value = draft?.skills || []
  skillTaskNote.value = draft?.note || ''
  skillTarget.value = draft?.target || ''
  skillPickerOpen.value = false
  selectedSkillPaths.value = []
  scheduledAgents.value = []
  skillCatalog.value = []
}, { flush: 'sync' })

onMounted(async () => {
  viewActive = true
  const creatingRole = route.query.createRole === '1'
  await loadConversationList()
  const homePrompt = takeHomePrompt()
  const restored = route.query.homeConversation === '1'
    ? false
    : await restoreActiveConversation({ preserveOnError: Boolean(homePrompt) })
  if (restored === false) {
    // The home conversation is the landing page; a new topic is an explicit
    // action, not the default.
    const homeConversation = state.conversations.find((item) => item?.is_default)
    if (homeConversation) {
      await switchConversation(homeConversation)
    } else {
      await createNewConversation({ projectCapture: false, pickWorkspace: !homePrompt && !creatingRole })
    }
  }
  if (!viewActive) return
  unsubscribeScheduleNotice = onScheduleNotice(handleScheduleNotice)
  window.addEventListener('chaco:open-conversation', handleOpenConversationEvent)
  try {
    const pendingConversation = sessionStorage.getItem('chaco-pending-schedule-conversation')
    if (pendingConversation && !homePrompt) {
      sessionStorage.removeItem('chaco-pending-schedule-conversation')
      await openConversationById(pendingConversation)
    }
  } catch (error) {
    // Storage may be unavailable; a pending jump is optional.
  }
  if (!state.chatEventSource) connectChatSSE(state.clientId)
  connectSSE()
  terminalViewReady.value = true
  startPeriodicRefresh()
  homeHistoryTimer = window.setInterval(syncHomeConversationHistory, 3500)
  document.addEventListener('visibilitychange', handleVisibilityChange)
  if (creatingRole) {
    const query = { ...route.query }
    delete query.createRole
    await router.replace({ query })
    state.inputText = '我想创建一个 Workbench 角色，请和我一起设计。'
  } else if (homePrompt) {
    state.inputText = homePrompt
    if (restored !== null && !state.isWaitingResponse) void sendMessage({ restoreDraftOnError: true })
  }
})

onUnmounted(() => {
  window.clearInterval(homeHistoryTimer)
  viewActive = false
  stopChatRecoveryTimer()
  cancelScheduledScroll()
  clearGeneralSseReconnectTimer()
  clearChatSseReconnectTimer()

  if (unsubscribeScheduleNotice) {
    unsubscribeScheduleNotice()
    unsubscribeScheduleNotice = null
  }
  window.removeEventListener('chaco:open-conversation', handleOpenConversationEvent)

  if (state.eventSource) {
    state.eventSource.close()
    state.sseStatus = 'disconnected'
    state.eventSource = null
  }

  if (state.chatEventSource) {
    state.chatEventSource.close()
    state.chatEventSource = null
  }

  if (state.refreshTimer) {
    clearInterval(state.refreshTimer)
  }

  document.removeEventListener('visibilitychange', handleVisibilityChange)
})
</script>
 <style lang="less" scoped>
.main-container {
  display: flex;
  align-items: stretch;
  gap: 8px;
  min-height: calc(100vh - 80px); // 调整高度，为顶部侧边栏按钮和其他UI元素留出空间
  background: var(--tech-app-bg);
  // 移除边距，改用内部组件处理布局
}

// 添加左侧面板内部样式
.left-panel {
  flex: 0 0 clamp(300px, 29vw, 440px);
  min-width: 0;
  height: calc(100vh - 2rem);
  position: relative;
  display: flex;
  overflow: hidden;
  padding: 1rem 0 1rem 1rem;
  margin-left: 60px;

  &:has(.meeting-panel) {
    flex: 0 0 clamp(420px, 46vw, 680px);
  }
}

.left-panel > * {
  flex: 1 1 auto;
  min-width: 0;
  min-height: 0;
  height: 100%;
}

.header-actions {
  display: flex;
  gap: 8px;
}

.chat-title-group {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}

.conversation-caption {
  max-width: 240px;
  font-size: 12px;
  color: var(--command-ink-soft);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.action-button {
  background: var(--tech-accent-gradient);
  border: none;
  transition: all 0.3s ease;
  &:hover {
    transform: translateY(-2px);
    box-shadow: 0 10px 22px rgba(var(--tech-blue-rgb), 0.22);
  }
  &:active {
    transform: translateY(0);
  }
}

.conversation-drawer-body {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.conversation-new-button {
  margin-bottom: 4px;
}

.conversation-empty {
  padding: 18px 12px;
  border: 1px solid rgba(var(--tech-silver-rgb), 0.1);
  border-radius: 12px;
  background: rgba(255, 255, 255, 0.04);
  color: var(--command-ink-soft);
  text-align: center;
}

.conversation-item {
  width: 100%;
  text-align: left;
  padding: 14px 14px 12px;
  border-radius: 14px;
  border: 1px solid rgba(var(--tech-silver-rgb), 0.12);
  background: rgba(255, 255, 255, 0.04);
  color: #fff;
  cursor: pointer;
  transition: all 0.2s ease;
}

.conversation-item:hover {
  border-color: rgba(var(--tech-blue2-rgb), 0.3);
  background: rgba(var(--tech-blue-rgb), 0.08);
  transform: translateY(-1px);
}

.conversation-item.active {
  border-color: rgba(var(--tech-cyan-rgb), 0.45);
  background: rgba(var(--tech-cyan-rgb), 0.1);
  box-shadow: 0 0 0 1px rgba(var(--tech-cyan-rgb), 0.08) inset;
}

.conversation-item__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 6px;
}

.conversation-item__title {
  flex: 1;
  min-width: 0;
  font-size: 14px;
  font-weight: 600;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.conversation-item__time {
  flex-shrink: 0;
  font-size: 11px;
  color: var(--command-ink-soft);
}

.conversation-item__meta {
  margin-bottom: 6px;
  font-size: 11px;
  color: var(--command-ink-faint);
}

.conversation-item__preview {
  font-size: 12px;
  line-height: 1.6;
  color: var(--command-ink-soft);
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.placeholder {
  background: rgba(255, 255, 255, 0.05);
  border-radius: 12px;
  border: 1px solid rgba(255, 255, 255, 0.1);
  padding: 2rem;
  height: calc(100vh - 2rem);
  display: flex;
  flex-direction: column;
  justify-content: center;
  align-items: center;
  color: #ffffff;
  text-align: center;
  
  h2 {
    margin-bottom: 1rem;
    color: var(--tech-blue-2);
  }
  
  p {
    color: var(--command-ink-soft);
  }
}

    .connection-status {
  font-size: 12px;
  padding: 4px 8px;
  border-radius: 4px;
  position: relative;
  padding-left: 22px;
  border: 1px solid transparent;

  &::before {
    content: '';
    position: absolute;
    left: 8px;
    top: 50%;
    transform: translateY(-50%);
    width: 8px;
    height: 8px;
    border-radius: 50%;
    animation: status-pulse 2.8s ease-in-out infinite;
  }
  
  &.connected {
    color: #628cb0;
    background: rgba(98, 140, 176, 0.1);
    border-color: rgba(98, 140, 176, 0.3);
    box-shadow: 0 0 8px rgba(98, 140, 176, 0.2);

    &::before {
      background: #628cb0;
      box-shadow: 0 0 8px rgba(98, 140, 176, 0.55);
    }
  }
  
  &.disconnected {
    color: #faad14;
    background: rgba(250, 173, 20, 0.1);
    border-color: rgba(250, 173, 20, 0.3);
    box-shadow: 0 0 8px rgba(250, 173, 20, 0.2);

    &::before {
      background: #faad14;
      box-shadow: 0 0 8px rgba(250, 173, 20, 0.6);
    }
  }
  
  &.error {
    color: #d6b564;
    background: rgba(214, 181, 100, 0.1);
    border-color: rgba(214, 181, 100, 0.3);
    box-shadow: 0 0 8px rgba(214, 181, 100, 0.2);

    &::before {
      background: #d6b564;
      box-shadow: 0 0 8px rgba(214, 181, 100, 0.55);
    }
  }
}
.chat-container {
  flex: 1 1 auto;
  min-width: 0;
  width: auto; // 调整宽度，确保不会与侧边栏重叠
  padding: 1rem 0.35rem 1rem 0;
  display: flex;
  justify-content: center;
  margin-left: 0;
  margin-right: 0;
}

.chat {
  width: 100%;
  height: calc(100vh - 2rem);
  display: flex;
  flex-direction: column;
  min-height: 0;
  background: rgba(8, 12, 22, 0.62);
  border-radius: 12px;
  border: 1px solid rgba(var(--tech-silver-rgb), 0.12);
  box-shadow:
    0 0 0 1px rgba(var(--tech-blue-rgb), 0.14),
    0 0 26px rgba(var(--tech-blue-rgb), 0.12),
    0 24px 40px rgba(0, 0, 0, 0.35);
  overflow: hidden;
  position: relative;
  isolation: isolate;

  &::before {
    content: '';
    position: absolute;
    inset: 0;
    padding: 1px;
    border-radius: 12px;
    background: var(--tech-border-gradient);
    -webkit-mask: linear-gradient(#000 0 0) content-box, linear-gradient(#000 0 0);
    -webkit-mask-composite: xor;
    mask-composite: exclude;
    opacity: 0.6;
    pointer-events: none;
  }
}

.schedule-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.empty-schedule {
  padding: 20px 12px;
  text-align: center;
  color: var(--command-ink-soft);
  background: rgba(255, 255, 255, 0.04);
  border: 1px dashed rgba(var(--tech-blue2-rgb), 0.28);
  border-radius: 12px;
}

.schedule-card-title {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.schedule-tags {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}

.schedule-tag {
  display: inline-flex;
  align-items: center;
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 12px;
  line-height: 18px;
  border: 1px solid rgba(255, 255, 255, 0.12);
  background: rgba(255, 255, 255, 0.06);
  color: var(--command-ink);
}

.schedule-tag--reminder {
  border-color: rgba(var(--tech-blue2-rgb), 0.35);
  background: rgba(var(--tech-blue-rgb), 0.12);
  color: #cfe6ff;
}

.schedule-tag--agent {
  border-color: rgba(98, 140, 176, 0.35);
  background: rgba(98, 140, 176, 0.12);
  color: #8fb6d6;
}

.schedule-tag--repeat {
  border-color: rgba(var(--tech-cyan-rgb), 0.32);
  background: rgba(var(--tech-cyan-rgb), 0.1);
  color: rgba(var(--tech-silver-rgb), 0.9);
}

.schedule-date {
  font-size: 12px;
  color: var(--command-ink);
}

.schedule-content {
  color: var(--command-ink);
  font-size: 14px;
  line-height: 20px;
  white-space: pre-wrap;
}

/* Ant Drawer / Card styling (scoped needs deep selectors) */
:deep(.schedule-drawer.ant-drawer .ant-drawer-content) {
  background: radial-gradient(1200px 600px at 20% 10%, rgba(var(--tech-cyan-rgb), 0.14), transparent 60%),
    radial-gradient(1000px 600px at 70% 20%, rgba(var(--tech-blue-rgb), 0.12), transparent 55%),
    rgba(8, 12, 22, 0.92);
}

:deep(.schedule-drawer.ant-drawer .ant-drawer-header) {
  border-bottom: 1px solid rgba(var(--tech-silver-rgb), 0.12);
  background: rgba(0, 0, 0, 0.18);
  backdrop-filter: blur(10px);
}

:deep(.schedule-drawer.ant-drawer .ant-drawer-title) {
  color: var(--command-ink);
  background: var(--tech-text-gradient);
  -webkit-background-clip: text;
  background-clip: text;
  -webkit-text-fill-color: transparent;
}

:deep(.schedule-drawer.ant-drawer .ant-drawer-body) {
  padding: 14px;
}

:deep(.schedule-drawer .ant-card.schedule-card) {
  position: relative;
  overflow: hidden;
  border-radius: 14px;
  border: 1px solid rgba(var(--tech-silver-rgb), 0.12);
  background: rgba(255, 255, 255, 0.04);
  box-shadow:
    0 10px 20px rgba(0, 0, 0, 0.25),
    0 0 0 1px rgba(var(--tech-blue-rgb), 0.14),
    0 0 18px rgba(var(--tech-blue-rgb), 0.1);
}

:deep(.schedule-drawer .ant-card.schedule-card::before) {
  content: '';
  position: absolute;
  inset: 0;
  padding: 1px;
  border-radius: 14px;
  background: var(--tech-border-gradient);
  -webkit-mask: linear-gradient(#000 0 0) content-box, linear-gradient(#000 0 0);
  -webkit-mask-composite: xor;
  mask-composite: exclude;
  opacity: 0.75;
  pointer-events: none;
}

:deep(.schedule-drawer .ant-card.schedule-card::after) {
  content: '';
  position: absolute;
  top: -40%;
  left: -60%;
  width: 160%;
  height: 180%;
  background: linear-gradient(90deg, transparent 0%, rgba(255, 255, 255, 0.08) 50%, transparent 100%);
  transform: rotate(12deg);
  opacity: 0;
  transition: opacity 0.25s ease;
  pointer-events: none;
}

:deep(.schedule-drawer .ant-card.schedule-card:hover::after) {
  opacity: 1;
}

:deep(.schedule-drawer .ant-card.schedule-card--reminder) {
  background: radial-gradient(800px 200px at 10% 0%, rgba(106, 179, 255, 0.16), transparent 55%),
    rgba(255, 255, 255, 0.035);
  box-shadow:
    0 10px 20px rgba(0, 0, 0, 0.25),
    0 0 0 1px rgba(106, 179, 255, 0.14),
    0 0 18px rgba(106, 179, 255, 0.1);
}

:deep(.schedule-drawer .ant-card.schedule-card--agent) {
  background: radial-gradient(800px 200px at 10% 0%, rgba(98, 140, 176, 0.16), transparent 55%),
    rgba(255, 255, 255, 0.03);
  box-shadow:
    0 10px 20px rgba(0, 0, 0, 0.25),
    0 0 0 1px rgba(98, 140, 176, 0.14),
    0 0 18px rgba(98, 140, 176, 0.1);
}

:deep(.schedule-drawer .ant-card.schedule-card .ant-card-head) {
  border-bottom: 1px solid rgba(255, 255, 255, 0.08);
  background: rgba(0, 0, 0, 0.12);
}

:deep(.schedule-drawer .ant-card.schedule-card .ant-card-head-title) {
  padding: 10px 12px;
}

:deep(.schedule-drawer .ant-card.schedule-card .ant-card-body) {
  padding: 12px;
}

.tech-corners {
  position: absolute;
  inset: 0;
  pointer-events: none;
  z-index: 2;
}

.corner {
  position: absolute;
  width: 36px;
  height: 36px;

  &::before,
  &::after {
    content: '';
    position: absolute;
    background: var(--tech-accent-gradient);
    box-shadow: 0 0 12px rgba(var(--tech-cyan-rgb), 0.22);
    opacity: 0.75;
    animation: corner-pulse 5s ease-in-out infinite;
  }

  &::before {
    width: 3px;
    height: 26px;
  }

  &::after {
    width: 26px;
    height: 3px;
  }
}

.corner-tl {
  top: -1px;
  left: -1px;
  &::before { top: 0; left: 0; }
  &::after { top: 0; left: 0; }
}

.corner-tr {
  top: -1px;
  right: -1px;
  &::before { top: 0; right: 0; }
  &::after { top: 0; right: 0; }
}

.corner-bl {
  bottom: -1px;
  left: -1px;
  &::before { bottom: 0; left: 0; }
  &::after { bottom: 0; left: 0; }
}

.corner-br {
  bottom: -1px;
  right: -1px;
  &::before { bottom: 0; right: 0; }
  &::after { bottom: 0; right: 0; }
}

.chat-box {
  flex: 1 1 auto;
  min-height: 0;
  align-items: flex-start;
  overflow-y: auto;
  padding: 1.2rem 1.2rem 2.2rem;
  display: flex;
  flex-direction: column;
  scroll-behavior: smooth;
  
  &::-webkit-scrollbar {
    width: 6px;
  }
  
  &::-webkit-scrollbar-track {
    background: rgba(255, 255, 255, 0.05);
    border-radius: 3px;
    border-left: 1px solid rgba(var(--tech-blue-rgb), 0.12);
  }
  
  &::-webkit-scrollbar-thumb {
    background: linear-gradient(180deg, rgba(var(--tech-blue2-rgb), 0.85) 0%, rgba(var(--tech-cyan-rgb), 0.75) 50%, rgba(var(--tech-blue2-rgb), 0.85) 100%);
    border-radius: 3px;
    border: 1px solid rgba(var(--tech-blue2-rgb), 0.28);
    box-shadow: 0 0 10px rgba(var(--tech-blue-rgb), 0.22);
    
    &:hover {
      background: linear-gradient(180deg, rgba(var(--tech-blue2-rgb), 0.95) 0%, rgba(var(--tech-cyan-rgb), 0.9) 50%, rgba(var(--tech-blue2-rgb), 0.95) 100%);
    }
  }

  // 添加 Firefox 的滚动条样式
  scrollbar-width: thin;
  scrollbar-color: rgba(var(--tech-blue2-rgb), 0.55) rgba(255, 255, 255, 0.05);
}

.message-window-banner {
  width: 100%;
  margin-bottom: 12px;
  padding: 10px 14px;
  border-radius: 12px;
  border: 1px solid rgba(var(--tech-blue2-rgb), 0.22);
  background: rgba(var(--tech-blue-rgb), 0.08);
  color: var(--command-ink-soft);
  font-size: 12px;
  line-height: 1.5;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.message-window-banner__action {
  order: 2;
  flex-shrink: 0;
  margin-left: auto;
  border: 1px solid rgba(var(--tech-cyan-rgb), 0.3);
  border-radius: 999px;
  background: rgba(var(--tech-cyan-rgb), 0.12);
  color: #fff;
  padding: 4px 10px;
  cursor: pointer;
  transition: background 0.2s ease, border-color 0.2s ease, transform 0.2s ease;
}

.message-window-banner__action:hover {
  background: rgba(var(--tech-cyan-rgb), 0.18);
  border-color: rgba(var(--tech-cyan-rgb), 0.45);
  transform: translateY(-1px);
}

.loading-older {
  text-align: center;
  padding: 8px 0;
  font-size: 12px;
  color: var(--command-ink-faint);
  &.no-more {
    color: var(--command-ink-faint);
  }
}

      .disclaimer-text {
        position: fixed;
        bottom: 0;
        left: 0;
        width: 100%;
        text-align: center;
        font-size: 12px;
        color: var(--command-ink-soft);
        padding: 8px 0;
        background: rgba(0, 0, 0, 0.2);
        border-top: 1px solid rgba(var(--tech-silver-rgb), 0.12);
        z-index: 1000;
      }
      
      .input-box {
        position: sticky;
        bottom: 0;
        width: 100%;
        display: flex;
        align-items: center;
        padding: 1.5rem;
        border-top: 1px solid rgba(var(--tech-silver-rgb), 0.12);
        background: rgba(0, 0, 0, 0.2);
        backdrop-filter: blur(10px);

        &::before {
          content: '';
          position: absolute;
          top: 0;
          left: 0;
          width: 100%;
          height: 1px;
          background: linear-gradient(
            90deg,
            transparent 0%,
            rgba(var(--tech-cyan-rgb), 0.75) 50%,
            transparent 100%
          );
          opacity: 0.6;
        }
      }
      
      .chat-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 0.8rem 1.2rem;
  border-bottom: 1px solid rgba(var(--tech-silver-rgb), 0.12);
  position: relative;
  
  &::before {
    content: '';
    position: absolute;
    top: 0;
    left: 0;
    width: 100%;
    height: 2px;
    background: linear-gradient(
      90deg,
      transparent 0%,
      rgba(var(--tech-cyan-rgb), 0.75) 50%,
      transparent 100%
    );
    animation: scan-line 6s linear infinite;
    will-change: transform, opacity;
    pointer-events: none;
  }
  
  h2 {
    color: #ffffff;
    margin: 0;
    font-size: 1.2rem;
    background: var(--tech-text-gradient);
    -webkit-background-clip: text;
    background-clip: text;
    -webkit-text-fill-color: transparent;
    filter: drop-shadow(0 0 10px rgba(var(--tech-blue2-rgb), 0.16));
  }
}
      
      .welcome-message {
        text-align: center;
        padding: 2rem;
        
        h1 {
          color: #ffffff;
          margin-bottom: 2rem;
        }
      }
      
      .suggestion-grid {
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(240px, 1fr));
        gap: 1rem;
        margin-top: 2rem;
      }
      
      .suggestion-card {
        background: rgba(255, 255, 255, 0.05);
        border: 1px solid rgba(var(--tech-silver-rgb), 0.12);
        border-radius: 12px;
        padding: 1.5rem;
        cursor: pointer;
        transition: all 0.3s ease;
        position: relative;
        overflow: hidden;
        
        &:hover {
          transform: translateY(-2px);
          background: rgba(255, 255, 255, 0.1);
          border-color: rgba(var(--tech-blue2-rgb), 0.35);
          box-shadow: 0 0 18px rgba(var(--tech-blue-rgb), 0.14);
        }

        &::after {
          content: '';
          position: absolute;
          top: 0;
          left: -100%;
          width: 100%;
          height: 100%;
          background: linear-gradient(
            90deg,
            transparent 0%,
            rgba(var(--tech-blue-rgb), 0.14) 50%,
            transparent 100%
          );
          transition: left 0.6s ease;
        }

        &:hover::after {
          left: 100%;
        }
      }
      
      .suggestion-icon {
        font-size: 2rem;
        margin-bottom: 1rem;
      }
      
      .suggestion-content {
        h3 {
          color: #ffffff;
          margin: 0 0 0.5rem 0;
        }
        
        p {
          color: var(--tech-text-muted);
          margin: 0;
          font-size: 0.9rem;
        }
      }     
      .user-input {
        flex: 1;
        height: 45px;
        padding: 0.5rem 1.2rem;
        background: rgba(255, 255, 255, 0.05);
        border: none;
        border-radius: 8px;
        box-shadow: 0 0 0 1px rgba(var(--tech-blue-rgb), 0.16);
        margin: 0 1rem;
        color: #ffffff;
        font-size: 16px;
        transition: all 0.3s ease;
        &:focus {
          outline: none;
          box-shadow:
            0 0 0 2px rgba(var(--tech-blue2-rgb), 0.32),
            0 0 16px rgba(var(--tech-cyan-rgb), 0.18);
          background: rgba(255, 255, 255, 0.1);
        }
        &:not(:placeholder-shown) {
          background-image:
            repeating-linear-gradient(
              90deg,
              transparent,
              transparent 14px,
              rgba(var(--tech-blue-rgb), 0.02) 14px,
              rgba(var(--tech-blue-rgb), 0.02) 28px
            );
        }
        &::placeholder {
          color: var(--command-ink-soft);
        }
      }
      .ant-btn-icon-only {
        font-size: 16px;
        border-radius: 8px;
        cursor: pointer;
        background: rgba(var(--tech-blue-rgb), 0.1);
        border: 1px solid rgba(var(--tech-blue2-rgb), 0.22);
        color: #ffffff;
        transition: all 0.3s ease;
      
        &:hover {
          background: rgba(var(--tech-blue-rgb), 0.18);
          transform: translateY(-2px);
        }
      
        &:active {
          transform: translateY(0);
        }
      }
      
      // 添加激活模式的样式
      .active-mode {
        background: var(--tech-accent-gradient) !important;
        color: white !important;
        border: 1px solid rgba(var(--tech-blue2-rgb), 0.45) !important;
        box-shadow: 0 0 10px rgba(var(--tech-blue-rgb), 0.22);
      }
      
      @media (max-width: 980px) {
        .main-container {
          flex-direction: column;
          min-height: auto;
        }

        .left-panel,
        .chat-container {
          width: 100%;
          flex: none;
          margin-left: 0;
          margin-right: 0;
        }

        .left-panel {
          height: 360px;
          min-height: 280px;
          max-height: 360px;
          padding: 1rem 1rem 0;
        }

        .chat-container {
          padding: 1rem;
        }

        .chat {
          height: auto;
          min-height: calc(100vh - 180px);
        }
      }

@keyframes status-pulse {
  0%, 100% {
    transform: translateY(-50%) scale(1);
    opacity: 1;
  }
  50% {
    transform: translateY(-50%) scale(1.2);
    opacity: 0.7;
  }
}

@keyframes scan-line {
  0% {
    transform: translateX(-100%);
    opacity: 0;
  }
  40% {
    opacity: 0.7;
  }
  100% {
    transform: translateX(100%);
    opacity: 0;
  }
}

@keyframes corner-pulse {
  0%, 100% {
    opacity: 0.6;
  }
  50% {
    opacity: 1;
  }
}

@media (max-width: 768px) {
  .main-container {
    gap: 0.75rem;
  }

  .left-panel {
    height: 320px;
    min-height: 240px;
    max-height: 320px;
    padding: 0.75rem 0.75rem 0;
  }

  .chat-container {
    padding: 0 0.75rem 0.75rem;
  }

  .chat {
    min-height: calc(100vh - 150px);
  }

  .chat::before {
    opacity: 0.4;
  }

  .tech-corners {
    display: none;
  }

  .chat-header {
    flex-wrap: wrap;
    align-items: flex-start;
    gap: 12px;
  }

  .chat-title-group,
  .conversation-caption {
    max-width: 100%;
  }

  .header-actions {
    width: 100%;
    justify-content: flex-end;
    flex-wrap: wrap;
  }

  .chat-header::before {
    display: none;
  }

  .chat-box {
    padding: 1rem 0.85rem 1.5rem;
  }

  .input-box {
    padding: 1rem;
  }

  .user-input {
    min-width: 0;
    margin: 0 0.75rem;
  }
}

@import "../styles/command/pages/intact-conversation.less";
/* Explicit conversation rail: topics are named after their CLI workspace. */
.conversation-rail {
  flex: 0 0 168px;
  width: 168px;
  height: calc(100vh - 2rem);
  margin: 1rem 0 0 60px;
  padding: 10px 8px;
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-height: 0;
  border: 1px solid rgba(var(--command-gold-rgb), 0.4);
  border-radius: 12px;
  background: linear-gradient(150deg, rgba(247, 249, 250, 0.88), rgba(230, 236, 239, 0.82));
  box-shadow: 0 8px 20px rgba(37, 47, 54, 0.08), inset 0 1px rgba(255, 255, 255, 0.7);
  color: var(--command-ink);
}

.conversation-rail__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 2px;
  color: var(--command-ink);
  font-size: 10px;
  letter-spacing: 0.16em;
  text-transform: uppercase;
  opacity: 0.78;
}

.conversation-rail__new {
  width: 22px;
  height: 22px;
  padding: 0;
  border-radius: 6px;
  border: 1px solid rgba(var(--command-gold-rgb), 0.6);
  background: rgba(255, 255, 255, 0.55);
  color: #513811;
  font-size: 14px;
  line-height: 1;
  cursor: pointer;
}
.conversation-rail__new:hover {
  border-color: rgba(var(--command-gold-rgb), 0.9);
  background: rgba(236, 215, 157, 0.55);
}

.conversation-rail__tools {
  display: flex;
  justify-content: flex-end;
}
.conversation-rail__clear {
  padding: 3px 8px;
  border: 1px solid rgba(var(--command-gold-rgb), 0.45);
  border-radius: 6px;
  background: rgba(255, 255, 255, 0.5);
  color: #6a4c17;
  font-size: 10px;
  letter-spacing: 0.04em;
  cursor: pointer;
}
.conversation-rail__clear:hover {
  border-color: rgba(var(--command-gold-rgb), 0.85);
  background: rgba(236, 215, 157, 0.55);
}

.conversation-rail__list {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-height: 0;
  overflow-y: auto;
  padding-right: 2px;
}
.conversation-rail__list::-webkit-scrollbar { width: 4px; }
.conversation-rail__list::-webkit-scrollbar-thumb { background: rgba(var(--tech-silver-rgb), 0.22); }

.conversation-rail__item {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 7px 8px;
  border: 1px solid rgba(var(--command-gold-rgb), 0.18);
  border-left: 2px solid rgba(var(--command-gold-rgb), 0.42);
  border-radius: 4px;
  background: rgba(255, 255, 255, 0.46);
  color: var(--command-ink);
  text-align: left;
  cursor: pointer;
}
.conversation-rail__item:hover {
  background: rgba(var(--command-blue-rgb), 0.1);
  border-left-color: rgba(var(--command-blue-rgb), 0.62);
}
.conversation-rail__item.active {
  background: rgba(var(--command-blue-rgb), 0.16);
  border-left-color: var(--command-blue);
}

/* The home conversation is pinned and visually distinct from topics. */
.conversation-rail__item.is-default {
  border-left: 3px solid #b8892f;
  border-color: rgba(184, 137, 47, 0.5);
  background: linear-gradient(135deg, rgba(214, 176, 95, 0.22), rgba(255, 255, 255, 0.55));
}
.conversation-rail__item.is-default.active {
  border-left-color: #8f6a1f;
  background: linear-gradient(135deg, rgba(214, 176, 95, 0.34), rgba(255, 255, 255, 0.62));
}
.conversation-rail__item.is-default .conversation-rail__name {
  font-weight: 650;
}
.conversation-rail__badge {
  display: inline-block;
  margin-right: 4px;
  padding: 0 4px;
  border-radius: 3px;
  background: rgba(184, 137, 47, 0.18);
  color: #7a5713;
  font-size: 9px;
  font-weight: 600;
  letter-spacing: 0.04em;
  vertical-align: 1px;
}
.conversation-rail__name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 12px;
}
.conversation-rail__time {
  font-size: 10px;
  color: rgba(24, 43, 78, 0.55);
}
.conversation-rail__empty {
  padding: 8px 4px;
  font-size: 11px;
  color: rgba(24, 43, 78, 0.5);
}

/* The rail owns the sidebar offset now. */
.left-panel { margin-left: 0; }

@media (max-width: 980px) {
  .conversation-rail {
    flex: none;
    width: 100%;
    height: auto;
    max-height: 150px;
    margin: 0;
    padding: 8px;
  }
  .conversation-rail__list {
    flex-direction: row;
    overflow-x: auto;
    overflow-y: hidden;
  }
  .conversation-rail__item {
    min-width: 128px;
    max-width: 168px;
  }
}

</style>

<style>
.skill-picker-popover .ant-popover-inner {
  background: rgba(10, 16, 28, 0.96);
  border: 1px solid rgba(120, 180, 220, 0.25);
  box-shadow: 0 12px 32px rgba(0, 0, 0, 0.45);
}

.skill-picker-popover .ant-popover-inner-content {
  padding: 0;
}

.skill-picker {
  width: min(360px, 78vw);
  color: rgba(235, 245, 255, 0.92);
}

.skill-picker__head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
  padding: 12px 12px 8px;
}

.skill-picker__hint {
  font-size: 12px;
  color: rgba(200, 220, 240, 0.55);
}

.skill-picker__search {
  display: block;
  width: calc(100% - 24px);
  margin: 0 12px 8px;
  padding: 6px 10px;
  border-radius: 8px;
  border: 1px solid rgba(120, 180, 220, 0.28);
  background: rgba(0, 0, 0, 0.28);
  color: inherit;
  outline: none;
}

.skill-picker__list {
  max-height: 280px;
  overflow: auto;
  padding: 0 6px 6px;
}

.skill-picker__item {
  display: flex;
  gap: 10px;
  align-items: flex-start;
  padding: 8px;
  border-radius: 8px;
  cursor: pointer;
}

.skill-picker__item:hover,
.skill-picker__item.checked {
  background: rgba(64, 160, 210, 0.14);
}

.skill-picker__item.imported {
  opacity: 0.85;
}

.skill-picker__item input {
  margin-top: 3px;
}

.skill-picker__title {
  font-size: 13px;
  font-weight: 600;
  display: flex;
  gap: 6px;
  align-items: center;
}

.skill-picker__badge {
  font-size: 11px;
  font-weight: 500;
  color: rgba(120, 220, 180, 0.95);
  border: 1px solid rgba(120, 220, 180, 0.35);
  border-radius: 999px;
  padding: 0 6px;
}

.skill-picker__desc {
  margin-top: 2px;
  font-size: 12px;
  line-height: 1.35;
  color: rgba(200, 220, 240, 0.62);
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.skill-picker__empty {
  padding: 18px 12px;
  text-align: center;
  color: rgba(200, 220, 240, 0.55);
  font-size: 13px;
}

.skill-picker__options { display: grid; gap: 8px; margin: 8px 0; }
.skill-picker__field { display: grid; gap: 4px; font-size: 12px; color: #6b7785; }
.skill-picker__field select,
.skill-picker__field textarea {
  width: 100%;
  border: 1px solid rgba(120, 132, 145, 0.28);
  border-radius: 6px;
  padding: 6px 8px;
  font-size: 13px;
  color: #24313c;
  background: #fff;
  resize: vertical;
}
.attached-skills { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; padding: 6px 2px; }
.attached-skills__label { font-size: 11px; color: #7b8794; }
.attached-skills__chip {
  display: inline-flex; align-items: center; gap: 4px;
  padding: 2px 7px; border-radius: 999px;
  border: 1px solid rgba(63, 108, 139, 0.35);
  background: rgba(63, 108, 139, 0.08);
  font-size: 12px; color: #2f5f7d;
}
.attached-skills__chip button { border: 0; background: none; cursor: pointer; color: #2f5f7d; padding: 0 2px; }
.attached-skills__target { font-size: 11px; color: #8a6a2e; }

.skill-picker__actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  padding: 10px 12px 12px;
  border-top: 1px solid rgba(120, 180, 220, 0.18);
}

.skill-picker__btn {
  border: 1px solid rgba(120, 180, 220, 0.3);
  border-radius: 8px;
  padding: 6px 12px;
  font-size: 13px;
  cursor: pointer;
  background: transparent;
  color: inherit;
}

.skill-picker__btn:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.skill-picker__btn.primary {
  background: linear-gradient(135deg, rgba(32, 160, 210, 0.85), rgba(40, 110, 210, 0.9));
  border-color: transparent;
}

.skill-picker__btn.ghost:hover:not(:disabled),
.skill-picker__btn.primary:hover:not(:disabled) {
  filter: brightness(1.08);
}

.project-capture-button {
  margin-right: 8px;
}

.new-conversation-modal {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.new-conversation-hint {
  margin: 0;
  color: var(--command-ink-soft);
  line-height: 1.6;
}

.new-conversation-workspace {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 10px 12px;
  border: 1px solid rgba(var(--command-gold-rgb), .3);
  border-radius: 10px;
  background: rgba(255, 255, 255, .5);
}

.workspace-label {
  color: var(--command-ink);
  font-weight: 600;
}

.workspace-value {
  flex: 1;
  min-width: 0;
  color: var(--command-ink-soft);
  font-size: 12px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.workspace-pick {
  border: 1px solid rgba(var(--command-gold-rgb), .4);
  border-radius: 8px;
  padding: 4px 10px;
  background: rgba(255, 255, 255, .7);
  color: var(--command-ink);
  cursor: pointer;
  font-size: 12px;
}

.project-capture-option {
  display: flex;
  gap: 10px;
  align-items: flex-start;
  padding: 12px;
  border: 1px solid rgba(120, 180, 220, 0.28);
  border-radius: 10px;
  background: rgba(38, 70, 100, 0.16);
  cursor: pointer;
}

.project-capture-option input {
  margin-top: 3px;
}

.project-capture-option span {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.project-capture-option small {
  color: var(--command-ink-soft);
  line-height: 1.5;
}

.project-capture-option strong {
  color: var(--command-ink);
}

</style>
