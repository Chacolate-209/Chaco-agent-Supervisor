<template>
  <section v-if="visible" class="semantic-memory-window">
        <header class="panel-header">
          <div class="panel-heading">
            <div class="panel-title-row">
              <div class="panel-title">{{ modeMeta.title }}</div>
              <div class="panel-count">{{ modeMeta.count }}</div>
            </div>
            <div class="panel-subtitle">{{ modeMeta.subtitle }}</div>
          </div>
          <div class="panel-actions">
            <button
              v-if="panelTab === 'memory'"
              type="button"
              class="header-button compact"
              @click="openAllMemory"
            >
              全部记忆
            </button>
            <button
              type="button"
              class="header-button"
              :disabled="isRefreshingCurrentMode"
              @click="refreshCurrentMode(true)"
            >
              刷新
            </button>
          </div>
        </header>

        <div class="panel-top-tabs">
          <button
            type="button"
            class="top-tab"
            :class="{ active: panelTab === 'memory' }"
            @click="setPanelTab('memory')"
          >
            记忆
          </button>
          <button
            type="button"
            class="top-tab"
            :class="{ active: panelTab === 'agents' }"
            @click="setPanelTab('agents')"
          >
            调度
          </button>
        </div>

        <div v-if="panelTab === 'memory'" class="panel-body">
          <div class="reference-summary">
            <span>本轮引用</span>
            <span>{{ currentFacts.length }} 条</span>
          </div>
          <div class="content-area">
            <div v-if="referenceLoading && !currentFacts.length" class="empty-state">
              正在加载本轮引用...
            </div>
            <template v-else>
              <div v-if="referenceError" class="reference-warning">
                {{ referenceError }}
                <button type="button" class="text-button" @click="refreshCurrentReferences(true)">重试</button>
              </div>
              <div v-if="currentFacts.length === 0" class="empty-state">
                <span>本轮回答没有引用长期记忆</span>
                <span class="empty-hint">需要管理完整记忆时，点击右上角“全部记忆”。</span>
              </div>
              <SemanticMemoryFactCard
                v-for="fact in currentFacts"
                :key="fact.id"
                :fact="fact"
                @updated="applyFactUpdate"
              />
            </template>
          </div>
        </div>

        <div v-else class="panel-body agents-body">
          <div v-if="!conversationId" class="empty-state">当前无系统会话，发送消息后可查看调度对象</div>
          <template v-else-if="!activeAgentSlot">
            <div class="toolbar">
              <div class="toolbar-meta">
                <span>本会话已调度 {{ scheduledAgents.length }} 个对象</span>
              </div>
            </div>
            <div class="direct-agent-create">
              <select v-model="newAgentProvider" class="direct-agent-select">
                <option v-for="provider in directAgentProviders" :key="provider" :value="provider">
                  {{ provider }}
                </option>
              </select>
              <button type="button" class="text-button" :disabled="newAgentCreating" @click="createDirectAgent">
                {{ newAgentCreating ? '创建中…' : '+ Agent 对话' }}
              </button>
            </div>
            <div class="section-label">咨询记录（每个 CLI 一个独立会话）</div>
            <div v-if="consultationsLoading" class="empty-state tiny">加载咨询记录...</div>
            <div v-else-if="consultationsError" class="empty-state tiny">{{ consultationsError }}</div>
            <div v-else-if="consultations.length === 0" class="empty-state tiny">
              本会话还没有咨询记录
            </div>
            <div
              v-for="item in consultations"
              :key="item.provider"
              class="workspace-row"
            >
              <div class="workspace-meta">
                <span class="workspace-label">{{ item.provider }}</span>
                <span class="workspace-path">{{ item.message_count }} 条 · {{ item.updated_at }}</span>
              </div>
              <button type="button" class="trash-toggle" @click="clearConsultation(item.provider)">
                清空
              </button>
            </div>
            <div class="content-area">
              <div v-if="agentsLoading && !scheduledAgents.length" class="empty-state">正在加载调度对象...</div>
              <div v-else-if="agentsError" class="empty-state">
                {{ agentsError }}
                <button type="button" class="text-button" @click="refreshScheduledAgents">重试</button>
              </div>
              <div v-else-if="scheduledAgents.length === 0" class="empty-state">
                本会话尚未调度智能体
              </div>
              <button
                v-for="agent in scheduledAgents"
                :key="agent.agent_slot_id"
                type="button"
                class="agent-card"
                :class="{ highlighted: highlightedAgentSlot === agent.agent_slot_id }"
                @click="openAgentThread(agent)"
              >
                <div class="agent-card-title">{{ agent.display_name || agent.agent_slot_id }}</div>
                <div class="agent-card-meta">
                  <span>{{ formatAgentKind(agent) }}</span>
                  <span>{{ agentStateLabel(agent) }}</span>
                  <span>{{ agent.message_count || 0 }} 条</span>
                </div>
                <div v-if="agent.last_task_title" class="agent-card-task">
                  {{ agent.last_task_title }}
                </div>
              </button>

              <div class="section-label">
                任务包
                <button type="button" class="trash-toggle" @click="toggleTrash">
                  {{ trashOpen ? '收起回收站' : '回收站' }}
                </button>
              </div>
              <div v-if="packagesLoading" class="empty-state">加载任务包...</div>
              <div v-else-if="taskPackages.length === 0" class="empty-state tiny">暂无任务包记录</div>
              <div
                v-for="pkg in taskPackages"
                :key="pkg.package_id"
                class="package-card"
              >
                <button type="button" class="package-card-main" @click="openTaskPackage(pkg)">
                  <div class="package-title">{{ pkg.title || pkg.package_id }}</div>
                  <div class="package-meta">
                    <span>{{ (pkg.participant_agents || []).join('、') || '暂无参与智能体' }}</span>
                    <span>{{ pkg.runtime_status || pkg.status }}</span>
                    <span v-if="pkg.queue_depth">排队 {{ pkg.queue_depth }}</span>
                    <span>{{ pkg.turn_count || 1 }} 轮</span>
                  </div>
                  <div v-if="pkg.last_turn_result?.summary" class="package-last">
                    上次：{{ pkg.last_turn_result.summary }}
                  </div>
                </button>
                <button type="button" class="package-delete" title="删除任务包" @click.stop="removeTaskPackage(pkg)">删除</button>
              </div>
              <template v-if="trashOpen">
                <div class="section-label">回收站（可恢复）</div>
                <div v-if="trashLoading" class="empty-state tiny">加载回收站...</div>
                <div v-else-if="trashPackages.length === 0" class="empty-state tiny">回收站为空</div>
                <div
                  v-for="pkg in trashPackages"
                  :key="`trash-${pkg.package_id}`"
                  class="package-card"
                >
                  <div class="package-card-main">
                    <div class="package-title">{{ pkg.title || pkg.package_id }}</div>
                    <div class="package-meta">
                      <span>删除于 {{ pkg.deleted_at || '未知' }}</span>
                    </div>
                  </div>
                  <button type="button" class="package-delete" @click.stop="restorePackage(pkg)">恢复</button>
                </div>
              </template>
            </div>
          </template>
          <template v-else>
            <!-- 独立气泡适配器：不复用主管 ChatMessage（think/tool 多块结构） -->
            <ScheduledAgentThreadPanel
              :conversation-id="conversationId"
              :agent-slot-id="activeAgentSlot"
              :display-name="activeAgentDisplayName"
              :kind="activeAgentKind"
              :provider="activeAgentProvider"
              :cli-run-id="activeAgentCliRunId"
              :cli-run-ids="activeAgentCliRunIds"
              :messages="threadMessages"
              :running="activeAgentRunning"
              :native-bound="activeAgentNativeBound"
              :thread-status="activeAgentStatus"
              @back="closeAgentThread"
              @refresh="refreshActiveAgentThread"
            />
          </template>
        </div>
  </section>

  <Teleport to="body">
    <div v-if="allMemoryOpen" class="memory-modal-backdrop" @click.self="closeAllMemory">
      <section class="memory-modal" role="dialog" aria-modal="true" aria-label="全部长期记忆">
        <header class="memory-modal-header">
          <div>
            <div class="memory-modal-title">全部长期记忆</div>
            <div class="memory-modal-subtitle">搜索、确认、忽略或修正系统保存的长期事实</div>
          </div>
          <div class="memory-modal-actions">
            <button type="button" class="header-button" :disabled="factsLoading" @click="refreshFacts(true)">
              刷新
            </button>
            <button type="button" class="modal-close" aria-label="关闭" @click="closeAllMemory">×</button>
          </div>
        </header>

        <div class="memory-modal-toolbar">
          <div class="toolbar">
            <input
              v-model.trim="searchText"
              class="toolbar-input"
              type="text"
              placeholder="搜索文本、结构或实体"
            />
            <div class="toolbar-meta">{{ filteredFacts.length }} / {{ facts.length }}</div>
          </div>
          <div class="filter-row">
            <button
              v-for="item in filterOptions"
              :key="item.value"
              type="button"
              class="filter-chip"
              :class="{ active: activeFilter === item.value }"
              @click="activeFilter = item.value"
            >
              {{ item.label }}
            </button>
          </div>
        </div>

        <div class="memory-modal-content">
          <div v-if="factsLoading && !facts.length" class="empty-state">正在加载长期记忆...</div>
          <div v-else-if="factsError" class="empty-state">
            {{ factsError }}
            <button type="button" class="text-button" @click="refreshFacts(true)">重试</button>
          </div>
          <div v-else-if="filteredFacts.length === 0" class="empty-state">当前没有可显示的记忆卡片</div>
          <SemanticMemoryFactCard
            v-for="fact in filteredFacts"
            :key="fact.id"
            :fact="fact"
            @updated="applyFactUpdate"
          />
        </div>
      </section>
    </div>
  </Teleport>
</template>

<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { message } from 'ant-design-vue'
import { semanticMemoryAPI } from '@/api/semanticMemory'
import {
  clearConsultationHistory,
  deleteTaskPackage,
  createDirectAgent as createDirectAgentApi,
  getAgentThread,
  getConversationWorkspace,
  listConsultations,
  listScheduledAgents,
  listTaskPackageTrash,
  listTaskPackages,
  restoreTaskPackage,
  setConversationWorkspace
} from '@/api/scheduledAgents'
import ScheduledAgentThreadPanel from '@/components/ScheduledAgentThreadPanel.vue'
import SemanticMemoryFactCard from '@/components/SemanticMemoryFactCard.vue'

const props = defineProps({
  visible: {
    type: Boolean,
    default: true
  },
  conversationId: {
    type: String,
    default: ''
  }
})

const PANEL_TAB_KEY = 'semantic-memory-window-panel-tab'
const POLL_INTERVAL_MS = 30000
const PROJECTION_POLL_INTERVAL_MS = 1500
const PROJECTION_POLL_MAX_ATTEMPTS = 120
const LIVE_THREAD_POLL_MS = 4000
const AGENT_INDEX_POLL_MS = 5000

const filterOptions = [
  { label: '全部', value: 'all' },
  { label: '待确认', value: 'proposed' },
  { label: '事实', value: 'fact' },
  { label: '计划', value: 'plan' },
  { label: '已忽略', value: 'ignored' }
]

const panelTab = ref(readPanelTab())
const scheduledAgents = ref([])
const agentsLoading = ref(false)
const consultations = ref([])
const consultationsLoading = ref(false)
const consultationsError = ref('')
const taskPackages = ref([])
const packagesLoading = ref(false)
const trashOpen = ref(false)
const trashLoading = ref(false)
const trashPackages = ref([])
const conversationWorkspace = ref('')
const activeAgentSlot = ref('')
const threadMessages = ref([])
const threadLoading = ref(false)
const highlightedAgentSlot = ref('')
const activeAgentDisplayName = ref('')
const activeAgentKind = ref('')
const activeAgentProvider = ref('')
const activeAgentCliRunId = ref('')
const activeAgentCliRunIds = ref([])
const activeAgentRunning = ref(false)
const activeAgentNativeBound = ref(false)
const activeAgentStatus = ref('')
const activeNativeNote = ref('')
const newAgentProvider = ref('claude')
const newAgentCreating = ref(false)
const directAgentProviders = ['claude', 'codex', 'opencode', 'antigravity', 'deepseek_harness']
let highlightClearTimer = null
let livePollHandle = null
let threadRetryHandle = null
let quietThreadLoadInFlight = false
const facts = ref([])
const factsLoading = ref(false)
const factsError = ref('')
const currentMemoryRefs = ref([])
const referencedFacts = ref([])
const referenceLoading = ref(false)
const referenceError = ref('')
const allMemoryOpen = ref(false)
const agentsError = ref('')
const searchText = ref('')
const activeFilter = ref('all')

let pollHandle = null
let agentIndexPollHandle = null
let projectionPollHandle = null
let projectionPollInFlight = false
let projectionPollAttempts = 0
let referenceRequestVersion = 0
const canRunBackgroundRefresh = () => props.visible && !document.hidden

const filteredFacts = computed(() => {
  const keyword = searchText.value.trim().toLowerCase()

  return (facts.value || []).filter((fact) => {
    const state = (fact?.state || fact?.status || '').toLowerCase()
    if (activeFilter.value === 'ignored') {
      if (state !== 'ignored') {
        return false
      }
    } else if (activeFilter.value === 'proposed') {
      if (state !== 'proposed') {
        return false
      }
    } else if (activeFilter.value !== 'all') {
      if ((fact?.fact_type || '').toLowerCase() !== activeFilter.value) {
        return false
      }
      // default list hides ignored (still available via 已忽略 filter)
      if (state === 'ignored' || state === 'expired') {
        return false
      }
    }

    if (!keyword) {
      return true
    }

    const searchable = [
      fact?.text,
      fact?.subject,
      fact?.predicate,
      fact?.value,
      ...(Array.isArray(fact?.entity_refs) ? fact.entity_refs : [])
    ]
      .filter(Boolean)
      .join(' ')
      .toLowerCase()

    return searchable.includes(keyword)
  })
})

const currentFacts = computed(() => {
  const freshById = new Map()
  ;[...(facts.value || []), ...(referencedFacts.value || [])].forEach((fact) => {
    if (fact?.id != null) freshById.set(String(fact.id), fact)
  })

  return (currentMemoryRefs.value || []).map((reference) => {
    const fresh = freshById.get(String(reference?.id)) || {}
    const merged = { ...reference, ...fresh }
    merged.state = merged.state || merged.status || 'proposed'
    return merged
  })
})

const modeMeta = computed(() => {
  if (panelTab.value === 'agents') {
    return {
      title: '调度对象',
      subtitle: '本系统会话内已调度的智能体；点进可看上下文并单独跟进',
      count: String(scheduledAgents.value.length)
    }
  }
  return {
    title: '本轮引用',
    subtitle: '仅显示主管生成当前回答时实际采用的长期记忆',
    count: String(currentFacts.value.length)
  }
})

const isRefreshingCurrentMode = computed(() =>
  panelTab.value === 'agents'
    ? agentsLoading.value || packagesLoading.value || threadLoading.value
    : referenceLoading.value
)

const refreshCurrentMode = async (force = false) => {
  if (panelTab.value === 'agents') {
    if (activeAgentSlot.value) {
      await loadThreadMessages(activeAgentSlot.value)
    } else {
      await Promise.all([refreshScheduledAgents(), refreshTaskPackages()])
    }
    return
  }
  await refreshCurrentReferences(force)
}

async function removeTaskPackage(pkg) {
  const cid = String(props.conversationId || '').trim()
  const packageId = String(pkg?.package_id || '').trim()
  if (!cid || !packageId) return
  if (!window.confirm(`删除任务包“${pkg?.title || packageId}”？任务包将停止使用并移入可恢复目录。`)) return
  try {
    const res = await deleteTaskPackage(cid, packageId)
    const data = res?.data || res || {}
    const deleted = data.deleted || {}
    if (deleted.pending) {
      message.info(deleted.message || '当前轮完成后删除')
    } else {
      message.success('任务包已删除，可在回收站恢复')
    }
    await refreshTaskPackages()
  } catch (error) {
    message.error(error?.response?.data?.message || '删除任务包失败')
  }
}

async function refreshTrash() {
  const cid = String(props.conversationId || '').trim()
  if (!cid) {
    trashPackages.value = []
    return
  }
  trashLoading.value = true
  try {
    const res = await listTaskPackageTrash(cid)
    const data = res?.data || res || {}
    trashPackages.value = Array.isArray(data.packages) ? data.packages : []
  } catch (error) {
    console.warn('load task package trash failed', error)
    trashPackages.value = []
  } finally {
    trashLoading.value = false
  }
}

async function toggleTrash() {
  trashOpen.value = !trashOpen.value
  if (trashOpen.value) await refreshTrash()
}

async function restorePackage(pkg) {
  const cid = String(props.conversationId || '').trim()
  const packageId = String(pkg?.package_id || '').trim()
  if (!cid || !packageId) return
  try {
    await restoreTaskPackage(cid, packageId)
    message.success('任务包已恢复')
    await Promise.all([refreshTrash(), refreshTaskPackages()])
  } catch (error) {
    message.error(error?.response?.data?.message || '恢复任务包失败')
  }
}

function readPanelTab() {
  return localStorage.getItem(PANEL_TAB_KEY) === 'agents' ? 'agents' : 'memory'
}

function setPanelTab(tab) {
  panelTab.value = tab === 'agents' ? 'agents' : 'memory'
  localStorage.setItem(PANEL_TAB_KEY, panelTab.value)
  if (panelTab.value === 'agents') {
    closeAgentThread()
    refreshScheduledAgents()
    refreshConsultations()
    refreshTaskPackages()
    return
  }
  stopLiveThreadPoll()
  refreshCurrentReferences(true)
}

async function refreshScheduledAgents() {
  const cid = String(props.conversationId || '').trim()
  if (!cid) {
    scheduledAgents.value = []
    agentsError.value = ''
    return
  }
  agentsLoading.value = true
  try {
    const res = await listScheduledAgents(cid)
    const data = res?.data || res || {}
    scheduledAgents.value = Array.isArray(data.agents) ? data.agents : []
    const active = scheduledAgents.value.find(
      (item) => String(item?.agent_slot_id || '') === String(activeAgentSlot.value || '')
    )
    if (active && !threadMessages.value.length && Array.isArray(active.recent_messages)) {
      threadMessages.value = active.recent_messages
    }
    agentsError.value = ''
  } catch (error) {
    console.warn('load scheduled agents failed', error)
    agentsError.value = '调度对象加载失败'
    scheduledAgents.value = []
  } finally {
    agentsLoading.value = false
  }
}

async function createDirectAgent() {
  const cid = String(props.conversationId || '').trim()
  if (!cid) {
    message.info('当前无系统会话')
    return
  }
  newAgentCreating.value = true
  try {
    const res = await createDirectAgentApi(cid, { provider: newAgentProvider.value })
    const data = res?.data || res || {}
    await refreshScheduledAgents()
    if (data.agent) await openAgentThread(data.agent)
  } catch (error) {
    message.error(error?.response?.data?.message || '新建 Agent 对话失败')
  } finally {
    newAgentCreating.value = false
  }
}

async function refreshConsultations() {
  const cid = String(props.conversationId || '').trim()
  if (!cid) {
    consultations.value = []
    consultationsError.value = ''
    return
  }
  consultationsLoading.value = true
  try {
    const res = await listConsultations(cid)
    const data = res?.data || res || {}
    consultations.value = Array.isArray(data.consultations) ? data.consultations : []
    consultationsError.value = ''
  } catch (error) {
    console.warn('load consultations failed', error)
    consultationsError.value = '咨询记录加载失败'
    consultations.value = []
  } finally {
    consultationsLoading.value = false
  }
}

async function clearConsultation(provider) {
  const cid = String(props.conversationId || '').trim()
  const name = String(provider || '').trim()
  if (!cid || !name) return
  if (!window.confirm(`清空 ${name} 在本项目的咨询历史？下次咨询会重新开始。`)) return
  try {
    await clearConsultationHistory(cid, name)
    message.success(`${name} 咨询历史已清空`)
    await refreshConsultations()
  } catch (error) {
    message.error(error?.response?.data?.message || '清空咨询历史失败')
  }
}

async function refreshTaskPackages() {
  const cid = String(props.conversationId || '').trim()
  if (!cid) {
    taskPackages.value = []
    conversationWorkspace.value = ''
    return
  }
  packagesLoading.value = true
  try {
    const [res, workspaceRes] = await Promise.all([
      listTaskPackages(cid, { limit: 30 }),
      getConversationWorkspace(cid).catch(() => null)
    ])
    const data = res?.data || res || {}
    taskPackages.value = Array.isArray(data.packages) ? data.packages : []
    const workspaceData = workspaceRes?.data || workspaceRes || {}
    conversationWorkspace.value = String(workspaceData.workspace_dir || '')
  } catch (error) {
    console.warn('load task packages failed', error)
    taskPackages.value = []
  } finally {
    packagesLoading.value = false
  }
}

async function chooseConversationWorkspace() {
  const cid = String(props.conversationId || '').trim()
  if (!cid) return
  let selected = ''
  try {
    if (window.electronAPI?.dialog?.selectDirectory) {
      selected = await window.electronAPI.dialog.selectDirectory({
        title: '选择会话工作区（所有 CLI 共用）',
        buttonLabel: '使用这个目录'
      })
    } else {
      selected = window.prompt('输入会话工作区绝对路径', conversationWorkspace.value || '') || ''
    }
  } catch (error) {
    return
  }
  const target = String(selected || '').trim()
  if (!target) return
  try {
    const res = await setConversationWorkspace(cid, target)
    const data = res?.data || res || {}
    conversationWorkspace.value = String(data.workspace_dir || target)
    message.success('会话工作区已设置')
    await refreshTaskPackages()
  } catch (error) {
    message.error(error?.response?.data?.message || '设置会话工作区失败')
  }
}

async function openTaskPackage(pkg) {
  const slot = String(pkg?.agent_slot_id || '').trim()
  if (!slot) {
    message.info('这个任务包还没有绑定调度对象')
    return
  }
  const agent = scheduledAgents.value.find((item) => item?.agent_slot_id === slot) || {
    agent_slot_id: slot,
    display_name: slot,
    last_task_title: pkg?.title || ''
  }
  await openAgentThread(agent)
}

async function openAgentThread(agent) {
  const slot = String(agent?.agent_slot_id || '').trim()
  if (!slot) return
  // Read the durable thread before mounting NativeCliTerminal.  The card index
  // may be a few seconds behind; mounting from that stale value can briefly
  // start a writable PTY even though the supervisor has already entered the
  // background-running state.
  let latest = agent || {}
  let latestMessages = Array.isArray(agent?.recent_messages) ? agent.recent_messages : []
  threadLoading.value = true
  try {
    const cid = String(props.conversationId || '').trim()
    const res = await getAgentThread(cid, slot, { limit: 200, include_native: 0 })
    const data = res?.data || res || {}
    latest = { ...latest, ...(data.thread || {}) }
    latestMessages = Array.isArray(data.messages) ? data.messages : latestMessages
    activeNativeNote.value = String(data.native?.note || '')
  } catch (error) {
    console.warn('load latest scheduled agent state failed', error)
  } finally {
    threadLoading.value = false
  }
  activeAgentDisplayName.value = String(latest?.display_name || slot)
  activeAgentKind.value = String(latest?.kind || latest?.provider_name || '')
  activeAgentProvider.value = String(latest?.provider_name || '')
  activeAgentCliRunId.value = String(latest?.cli_run_id || '')
  activeAgentCliRunIds.value = Array.isArray(latest?.cli_run_ids) ? latest.cli_run_ids : []
  activeAgentRunning.value = String(latest?.status || '') === 'running'
  activeAgentNativeBound.value = !!latest?.native_bound || !!latest?.native_session_id
  activeAgentStatus.value = String(latest?.status || '')
  threadMessages.value = latestMessages
  activeAgentSlot.value = slot
  startLiveThreadPoll(slot)
}

function closeAgentThread() {
  stopLiveThreadPoll()
  if (threadRetryHandle) {
    window.clearTimeout(threadRetryHandle)
    threadRetryHandle = null
  }
  activeAgentSlot.value = ''
  activeAgentDisplayName.value = ''
  activeAgentKind.value = ''
  activeAgentProvider.value = ''
  activeAgentCliRunId.value = ''
  activeAgentCliRunIds.value = []
  activeAgentRunning.value = false
  activeAgentNativeBound.value = false
  activeAgentStatus.value = ''
  activeNativeNote.value = ''
  threadMessages.value = []
}

function stopLiveThreadPoll() {
  if (livePollHandle) {
    window.clearInterval(livePollHandle)
    livePollHandle = null
  }
}

function startLiveThreadPoll(slot) {
  stopLiveThreadPoll()
  livePollHandle = window.setInterval(() => {
    if (!canRunBackgroundRefresh() || String(activeAgentSlot.value || '') !== String(slot || '')) {
      return
    }
    loadThreadMessages(slot, { quiet: true })
  }, LIVE_THREAD_POLL_MS)
}

async function loadThreadMessages(slot, options = {}) {
  const cid = String(props.conversationId || '').trim()
  if (!cid || !slot) return
  const quiet = !!options.quiet
  if (quiet && quietThreadLoadInFlight) return
  if (quiet) quietThreadLoadInFlight = true
  if (!quiet) threadLoading.value = true
  try {
    const res = await getAgentThread(cid, slot, { limit: 200, include_native: 0 })
    const data = res?.data || res || {}
    if (String(activeAgentSlot.value || '') !== String(slot || '')) return
    threadMessages.value = Array.isArray(data.messages) ? data.messages : []
    const thread = data.thread || {}
    activeAgentKind.value = String(thread.kind || thread.provider_name || activeAgentKind.value || '')
    activeAgentProvider.value = String(thread.provider_name || activeAgentProvider.value || '')
    activeAgentCliRunId.value = String(thread.cli_run_id || '')
    activeAgentCliRunIds.value = Array.isArray(thread.cli_run_ids) ? thread.cli_run_ids : []
    activeAgentRunning.value = String(thread.status || '') === 'running'
    activeAgentNativeBound.value = !!thread.native_bound
    activeAgentStatus.value = String(thread.status || '')
    activeNativeNote.value = String(data.native?.note || '')
  } catch (error) {
    const canRetry = !quiet && options.retry !== false && String(activeAgentSlot.value || '') === String(slot || '')
    if (canRetry) {
      if (threadRetryHandle) window.clearTimeout(threadRetryHandle)
      threadRetryHandle = window.setTimeout(() => {
        threadRetryHandle = null
        if (String(activeAgentSlot.value || '') === String(slot || '')) {
          loadThreadMessages(slot, { retry: false })
        }
      }, 800)
    } else if (!quiet) {
      message.error('加载智能体上下文失败')
    }
  } finally {
    if (quiet) quietThreadLoadInFlight = false
    if (!quiet) threadLoading.value = false
  }
}

async function refreshActiveAgentThread() {
  const slot = String(activeAgentSlot.value || '').trim()
  if (!slot) return
  await Promise.all([
    loadThreadMessages(slot, { quiet: true }),
    refreshScheduledAgents(),
    refreshTaskPackages()
  ])
}

function setHighlightedAgent(slot) {
  const next = String(slot || '').trim()
  highlightedAgentSlot.value = next
  if (highlightClearTimer) {
    window.clearTimeout(highlightClearTimer)
    highlightClearTimer = null
  }
  if (next) {
    highlightClearTimer = window.setTimeout(() => {
      if (highlightedAgentSlot.value === next) {
        highlightedAgentSlot.value = ''
      }
      highlightClearTimer = null
    }, 8000)
  }
}

function formatAgentKind(agent) {
  const kind = String(agent?.kind || '').toLowerCase()
  const provider = String(agent?.provider_name || '').trim()
  if (kind === 'toolkit') return '内置 Toolkit'
  if (kind === 'cli') return provider ? `外部 CLI · ${provider}` : '外部 CLI'
  return kind || provider || '-'
}

function agentStateLabel(agent) {
  const status = String(agent?.status || '').toLowerCase()
  const kind = String(agent?.kind || '').toLowerCase()
  if (status === 'running') return '运行中'
  if (status === 'failed' || status === 'error') return '异常'
  if (status === 'completed') return '已完成'
  if (status === 'completed_with_warnings') return '降级完成'
  if (status === 'recovered') return '历史恢复'
  if (kind === 'toolkit') return '就绪'
  return agent?.native_bound ? '已绑定会话' : '独立会话'
}

/**
 * Called by IntactView when a schedule/delegate step is observed over SSE.
 * Switches to 调度 tab, refreshes list, highlights agent.
 */
async function notifyScheduledAgent(hint = {}) {
  const preferredSlot = String(hint.agentSlotId || hint.agent_slot_id || '').trim()
  panelTab.value = 'agents'
  localStorage.setItem(PANEL_TAB_KEY, 'agents')
  activeAgentSlot.value = ''
  await Promise.all([refreshScheduledAgents(), refreshTaskPackages()])
  let slot = preferredSlot
  if (!slot && scheduledAgents.value.length) {
    // Prefer most recently updated (list is sorted by updated_at desc).
    slot = String(scheduledAgents.value[0]?.agent_slot_id || '').trim()
  }
  if (slot) {
    setHighlightedAgent(slot)
    const agent = scheduledAgents.value.find((item) => item?.agent_slot_id === slot) || {
      agent_slot_id: slot
    }
    await openAgentThread(agent)
  }
}

defineExpose({
  notifyScheduledAgent,
  setPanelTab,
  refreshScheduledAgents,
  setCurrentMemoryRefs,
  beginMemoryTurn
})

function applyFactUpdate(updatedFact) {
  const factId = updatedFact?.id
  if (!factId) {
    return
  }

  facts.value = (facts.value || []).map((item) =>
    String(item?.id) === String(factId) ? { ...item, ...updatedFact } : item
  )
  referencedFacts.value = (referencedFacts.value || []).map((item) =>
    String(item?.id) === String(factId) ? { ...item, ...updatedFact } : item
  )
  currentMemoryRefs.value = (currentMemoryRefs.value || []).map((item) =>
    String(item?.id) === String(factId) ? { ...item, ...updatedFact } : item
  )
  if (isProjectionPending(updatedFact)) projectionPollAttempts = 0
  ensureProjectionPolling()
}

function isProjectionPending(fact) {
  const status = String(fact?.projection_status || '').trim().toLowerCase()
  const revision = Number(fact?.revision || 1)
  const projectedRevision = Number(fact?.projection_revision || 0)
  if (status === 'pending') return true
  if (status === 'failed' || status === 'disabled') return false
  return Number.isFinite(revision)
    && Number.isFinite(projectedRevision)
    && projectedRevision < revision
}

function pendingProjectionIds() {
  const ids = new Set()
  ;[...(facts.value || []), ...(referencedFacts.value || []), ...(currentMemoryRefs.value || [])]
    .forEach((fact) => {
      const id = Number(fact?.id ?? fact?.doc_id)
      if (Number.isInteger(id) && id > 0 && isProjectionPending(fact)) {
        ids.add(id)
      }
    })
  return [...ids]
}

function stopProjectionPolling({ resetAttempts = true } = {}) {
  if (projectionPollHandle) {
    window.clearTimeout(projectionPollHandle)
    projectionPollHandle = null
  }
  if (resetAttempts) projectionPollAttempts = 0
}

function ensureProjectionPolling(delay = PROJECTION_POLL_INTERVAL_MS) {
  if (!pendingProjectionIds().length) {
    stopProjectionPolling()
    return
  }
  if (!canRunBackgroundRefresh() || projectionPollHandle || projectionPollInFlight) return
  if (projectionPollAttempts >= PROJECTION_POLL_MAX_ATTEMPTS) return
  projectionPollHandle = window.setTimeout(() => {
    projectionPollHandle = null
    refreshPendingProjections()
  }, Math.max(250, Number(delay) || PROJECTION_POLL_INTERVAL_MS))
}

async function refreshPendingProjections() {
  const ids = pendingProjectionIds()
  if (!ids.length || projectionPollInFlight || !canRunBackgroundRefresh()) return
  projectionPollInFlight = true
  projectionPollAttempts += 1
  try {
    const data = await semanticMemoryAPI.listFacts({
      ids: ids.join(','),
      limit: ids.length,
      include_expired: 1
    })
    for (const fact of (Array.isArray(data?.facts) ? data.facts : [])) {
      const factId = fact?.id
      if (!factId) continue
      facts.value = (facts.value || []).map((item) =>
        String(item?.id) === String(factId) ? { ...item, ...fact } : item
      )
      referencedFacts.value = (referencedFacts.value || []).map((item) =>
        String(item?.id) === String(factId) ? { ...item, ...fact } : item
      )
      currentMemoryRefs.value = (currentMemoryRefs.value || []).map((item) =>
        String(item?.id) === String(factId) ? { ...item, ...fact } : item
      )
    }
  } catch (_error) {
    // The normal 30-second refresh remains as a fallback. Keep this quiet so
    // transient projection polling never produces repeated toast errors.
  } finally {
    projectionPollInFlight = false
    if (pendingProjectionIds().length) {
      ensureProjectionPolling()
    } else {
      stopProjectionPolling()
    }
  }
}

function normalizeMemoryRefs(value) {
  const seen = new Set()
  return (Array.isArray(value) ? value : []).reduce((result, item) => {
    const id = Number(item?.id ?? item?.doc_id)
    if (!Number.isInteger(id) || id <= 0 || seen.has(id)) return result
    seen.add(id)
    result.push({
      ...item,
      id,
      state: item?.state || item?.status || 'proposed'
    })
    return result
  }, [])
}

function beginMemoryTurn() {
  referenceRequestVersion += 1
  currentMemoryRefs.value = []
  referencedFacts.value = []
  referenceLoading.value = false
  referenceError.value = ''
}

async function setCurrentMemoryRefs(value) {
  beginMemoryTurn()
  currentMemoryRefs.value = normalizeMemoryRefs(value)
  await refreshCurrentReferences(true)
}

async function refreshCurrentReferences(force = false) {
  if (referenceLoading.value && !force) return
  const ids = currentMemoryRefs.value.map((item) => item.id)
  if (!ids.length) {
    referencedFacts.value = []
    referenceError.value = ''
    return
  }
  const requestVersion = ++referenceRequestVersion
  try {
    referenceLoading.value = true
    const data = await semanticMemoryAPI.listFacts({
      ids: ids.join(','),
      limit: ids.length,
      include_expired: 1
    })
    if (requestVersion === referenceRequestVersion) {
      referencedFacts.value = Array.isArray(data?.facts) ? data.facts : []
      referenceError.value = ''
      ensureProjectionPolling()
    }
  } catch (error) {
    if (requestVersion === referenceRequestVersion) {
      referenceError.value = '刷新本轮引用失败，当前显示回答生成时的快照'
    }
  } finally {
    if (requestVersion === referenceRequestVersion) {
      referenceLoading.value = false
    }
  }
}

async function openAllMemory() {
  allMemoryOpen.value = true
  await refreshFacts(true)
}

function closeAllMemory() {
  allMemoryOpen.value = false
}

async function refreshFacts(force = false) {
  if (factsLoading.value && !force) {
    return
  }

  try {
    factsLoading.value = true
    const data = await semanticMemoryAPI.listFacts({ limit: 500 })
    facts.value = Array.isArray(data?.facts) ? data.facts : []
    factsError.value = ''
    ensureProjectionPolling()
  } catch (error) {
    factsError.value = '获取长期记忆失败'
    if (force) {
      message.error('获取长期记忆失败')
    }
  } finally {
    factsLoading.value = false
  }
}

function handleVisibilityChange() {
  if (!canRunBackgroundRefresh()) {
    return
  }
  refreshCurrentMode()
  ensureProjectionPolling(250)
}

// conversation switch: drop previous thread view and reload THIS conversation's scheduled agents/sessions
watch(
  () => props.conversationId,
  async () => {
    beginMemoryTurn()
    closeAgentThread()
    scheduledAgents.value = []
    taskPackages.value = []
    consultations.value = []
    consultationsError.value = ''
    agentsError.value = ''
    const cid = String(props.conversationId || '').trim()
    if (!cid) {
      return
    }
    // Always reload index for the new conversation_id, even if currently on 记忆 tab,
    // so the 调度 panel/count matches the steward conversation after switching topics.
    await Promise.all([refreshScheduledAgents(), refreshConsultations(), refreshTaskPackages()])
  }
)

onMounted(async () => {
  if (panelTab.value === 'agents') {
    await Promise.all([refreshScheduledAgents(), refreshConsultations(), refreshTaskPackages()])
  }

  // A collaborative child CLI is registered after the steward toolkit has
  // already started.  Keep the index fresh while the dispatch tab is visible
  // so that late-created child sessions appear without reopening the panel.
  agentIndexPollHandle = window.setInterval(() => {
    if (!canRunBackgroundRefresh() || panelTab.value !== 'agents') return
    Promise.all([refreshScheduledAgents(), refreshConsultations(), refreshTaskPackages()])
  }, AGENT_INDEX_POLL_MS)

  pollHandle = window.setInterval(() => {
    if (!canRunBackgroundRefresh()) {
      return
    }
    refreshCurrentMode()
  }, POLL_INTERVAL_MS)

  document.addEventListener('visibilitychange', handleVisibilityChange)
})

onUnmounted(() => {
  stopLiveThreadPoll()
  stopProjectionPolling()
  if (agentIndexPollHandle) {
    window.clearInterval(agentIndexPollHandle)
    agentIndexPollHandle = null
  }
  if (threadRetryHandle) {
    window.clearTimeout(threadRetryHandle)
    threadRetryHandle = null
  }
  if (pollHandle) {
    window.clearInterval(pollHandle)
    pollHandle = null
  }
  if (highlightClearTimer) {
    window.clearTimeout(highlightClearTimer)
    highlightClearTimer = null
  }

  document.removeEventListener('visibilitychange', handleVisibilityChange)
})
</script>

<style scoped>
.semantic-memory-window {
  width: 100%;
  height: 100%;
  min-height: 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  border-radius: 16px;
  border: 1px solid rgba(var(--tech-silver-rgb), 0.14);
  background:
    radial-gradient(1200px 480px at 18% 0%, rgba(var(--tech-cyan-rgb), 0.1), transparent 55%),
    radial-gradient(900px 420px at 88% 8%, rgba(var(--tech-blue-rgb), 0.12), transparent 50%),
    rgba(8, 12, 22, 0.78);
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.04);
  backdrop-filter: blur(16px);
}

.panel-header {
  display: flex;
  gap: 12px;
  justify-content: space-between;
  padding: 16px 16px 12px;
  border-bottom: 1px solid rgba(var(--tech-silver-rgb), 0.12);
  flex-shrink: 0;
}

.panel-heading {
  min-width: 0;
  flex: 1;
}

.panel-title-row {
  display: flex;
  align-items: center;
  gap: 8px;
}

.panel-title {
  font-size: 16px;
  font-weight: 700;
  color: var(--command-ink);
}

.panel-count {
  padding: 3px 8px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 700;
  color: rgba(var(--tech-cyan-rgb), 0.95);
  background: rgba(var(--tech-cyan-rgb), 0.14);
}

.panel-subtitle {
  margin-top: 6px;
  font-size: 12px;
  line-height: 1.5;
  color: var(--command-ink-soft);
}

.panel-top-tabs {
  display: flex;
  gap: 8px;
  padding: 10px 16px 0;
  flex-shrink: 0;
}

.top-tab {
  flex: 1;
  border: 1px solid rgba(var(--tech-silver-rgb), 0.16);
  border-radius: 999px;
  padding: 6px 10px;
  background: rgba(15, 23, 42, 0.04);
  color: var(--command-ink-soft);
  font-size: 12px;
  font-weight: 700;
  cursor: pointer;
}

.top-tab.active {
  background: rgba(var(--tech-cyan-rgb), 0.16);
  border-color: rgba(var(--tech-cyan-rgb), 0.4);
  color: var(--command-ink);
}

.agents-body {
  display: flex;
  flex-direction: column;
  min-height: 0;
  flex: 1;
}

.agent-card,
.package-card {
  width: 100%;
  text-align: left;
  border: 1px solid rgba(var(--tech-silver-rgb), 0.14);
  border-radius: 14px;
  padding: 10px 12px;
  margin-bottom: 8px;
  background: rgba(255, 255, 255, 0.04);
  color: inherit;
  cursor: pointer;
  transition: box-shadow 0.2s ease, border-color 0.2s ease, background 0.2s ease;
}

.package-card {
  display: flex;
  align-items: stretch;
  padding: 0;
  overflow: hidden;
}

.package-card-main {
  flex: 1;
  min-width: 0;
  border: 0;
  padding: 10px 12px;
  background: transparent;
  color: inherit;
  text-align: left;
  cursor: pointer;
}

.package-delete {
  border: 0;
  border-left: 1px solid rgba(var(--tech-silver-rgb), 0.14);
  padding: 0 11px;
  background: transparent;
  color: rgba(255, 170, 170, 0.9);
  cursor: pointer;
}

.package-delete:hover {
  background: rgba(180, 50, 50, 0.18);
}

.trash-toggle {
  margin-left: auto;
  border: 1px solid rgba(var(--tech-silver-rgb), 0.22);
  border-radius: 6px;
  padding: 1px 8px;
  background: transparent;
  color: rgba(var(--tech-silver-rgb), 0.85);
  font-size: 11px;
  cursor: pointer;
}

.trash-toggle:hover {
  border-color: rgba(var(--tech-blue2-rgb), 0.45);
  color: #fff;
}

.workspace-row {
  display: flex;
  align-items: center;
  gap: 10px;
  margin: 8px 0;
  padding: 8px 10px;
  border: 1px solid rgba(var(--tech-silver-rgb), 0.16);
  border-radius: 8px;
}

.workspace-meta {
  display: flex;
  flex-direction: column;
  min-width: 0;
  flex: 1;
  gap: 2px;
}

.workspace-label {
  font-size: 11px;
  color: var(--command-ink-soft);
}

.workspace-path {
  font-size: 12px;
  color: var(--command-ink);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.workspace-path.unset {
  color: rgba(255, 190, 120, 0.9);
}

.agent-card:hover,
.package-card:hover {
  background: rgba(var(--tech-blue-rgb), 0.12);
  border-color: rgba(var(--tech-blue2-rgb), 0.35);
}

.agent-card.highlighted {
  border-color: rgba(var(--tech-cyan-rgb), 0.7);
  background: rgba(var(--tech-cyan-rgb), 0.14);
  box-shadow: 0 0 0 2px rgba(var(--tech-cyan-rgb), 0.18);
  animation: agent-pulse 1.2s ease-in-out 2;
}

@keyframes agent-pulse {
  0%, 100% { transform: scale(1); }
  50% { transform: scale(1.015); }
}

.agent-card-title,
.package-last {
  margin-top: 4px;
  font-size: 11px;
  line-height: 1.45;
  color: rgba(82, 96, 104, 0.82);
  overflow: hidden;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
}

.package-title {
  font-size: 13px;
  font-weight: 700;
  color: var(--command-ink);
}

.agent-card-meta,
.package-meta,
.agent-card-task {
  margin-top: 4px;
  font-size: 11px;
  color: var(--command-ink-soft);
  display: flex;
  gap: 10px;
  flex-wrap: wrap;
}

.section-label {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 12px 0 6px;
  font-size: 12px;
  font-weight: 700;
  color: var(--command-ink-soft);
}

.panel-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-shrink: 0;
}

.header-button,
.filter-chip,
.text-button,
.primary-button {
  border: none;
  outline: none;
  cursor: pointer;
  transition: all 0.2s ease;
}

.header-button,
.text-button,
.primary-button {
  padding: 8px 12px;
  border-radius: 12px;
  font-size: 12px;
  font-weight: 600;
}

.header-button,
.text-button {
  color: var(--command-ink);
  background: rgba(15, 23, 42, 0.05);
  box-shadow: inset 0 0 0 1px rgba(var(--tech-silver-rgb), 0.16);
}

.header-button:hover,
.text-button:hover {
  background: rgba(255, 255, 255, 0.12);
}

.header-button:disabled,
.text-button:disabled,
.primary-button:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.header-button.compact {
  padding: 6px 10px;
  color: rgba(var(--tech-cyan-rgb), 0.92);
}

.primary-button {
  color: var(--command-ink);
  background: var(--tech-accent-gradient);
  box-shadow: 0 8px 16px rgba(var(--tech-blue-rgb), 0.22);
}

.panel-body {
  min-height: 0;
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 14px;
}

.toolbar,
.filter-row {
  flex-shrink: 0;
}

.toolbar {
  display: flex;
  align-items: center;
  gap: 10px;
}

.toolbar-input,
.field-select,
.card-textarea {
  width: 100%;
  border: 1px solid rgba(var(--tech-silver-rgb), 0.16);
  border-radius: 14px;
  background: rgba(0, 0, 0, 0.28);
  color: var(--command-ink);
  outline: none;
  color-scheme: dark;
}

.toolbar-input {
  padding: 10px 12px;
  font-size: 13px;
}

.toolbar-input:focus,
.field-select:focus,
.card-textarea:focus {
  border-color: rgba(var(--tech-cyan-rgb), 0.45);
  box-shadow: 0 0 0 3px rgba(var(--tech-cyan-rgb), 0.12);
}

.toolbar-meta {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  flex-shrink: 0;
  font-size: 12px;
  color: var(--command-ink-soft);
}

.filter-row {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.filter-chip {
  padding: 7px 12px;
  border-radius: 999px;
  font-size: 12px;
  color: var(--command-ink-soft);
  background: rgba(255, 255, 255, 0.06);
  box-shadow: inset 0 0 0 1px rgba(var(--tech-silver-rgb), 0.14);
}

.filter-chip.active {
  color: var(--command-ink);
  background: rgba(var(--tech-cyan-rgb), 0.22);
}

.content-area {
  flex: 1;
  min-height: 0;
  overflow: auto;
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding-right: 2px;
}

.reference-summary {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 12px;
  color: var(--command-ink-soft);
}

.empty-hint {
  color: var(--command-ink-faint);
}

.reference-warning {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 9px 11px;
  border-radius: 12px;
  font-size: 11px;
  color: rgba(255, 219, 153, 0.88);
  background: rgba(155, 105, 25, 0.14);
  box-shadow: inset 0 0 0 1px rgba(255, 191, 82, 0.18);
}

.memory-modal-backdrop {
  position: fixed;
  inset: 0;
  z-index: 2400;
  display: grid;
  place-items: center;
  padding: 28px;
  background: rgba(2, 5, 11, 0.72);
  backdrop-filter: blur(10px);
}

.memory-modal {
  width: min(860px, 92vw);
  height: min(780px, 88vh);
  min-height: 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  border: 1px solid rgba(var(--command-gold-rgb), 0.4);
  border-radius: 22px;
  color: var(--command-ink);
  background:
    radial-gradient(900px 360px at 12% 0%, rgba(var(--command-blue-rgb), 0.08), transparent 58%),
    linear-gradient(150deg, #fbfcfc, #e8ecec 62%, #f4f6f5);
  box-shadow: 0 30px 90px rgba(0, 0, 0, 0.52);
}

.memory-modal-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 18px;
  padding: 20px 22px 16px;
  border-bottom: 1px solid rgba(var(--tech-silver-rgb), 0.12);
}

.memory-modal-title {
  font-size: 18px;
  font-weight: 750;
}

.memory-modal-subtitle {
  margin-top: 5px;
  font-size: 12px;
  color: var(--command-ink-soft);
}

.memory-modal-actions {
  display: flex;
  align-items: center;
  gap: 8px;
}

.modal-close {
  width: 34px;
  height: 34px;
  padding: 0;
  border: 0;
  border-radius: 11px;
  cursor: pointer;
  font-size: 22px;
  line-height: 1;
  color: var(--command-ink-soft);
  background: rgba(255, 255, 255, 0.06);
}

.memory-modal-toolbar {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 14px 22px;
  border-bottom: 1px solid rgba(var(--tech-silver-rgb), 0.1);
}

.memory-modal-content {
  flex: 1;
  min-height: 0;
  overflow: auto;
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 16px 22px 22px;
}

.empty-state {
  padding: 18px 14px;
  border-radius: 16px;
  text-align: center;
  font-size: 12px;
  color: var(--command-ink-soft);
  background: rgba(255, 255, 255, 0.04);
  box-shadow: inset 0 0 0 1px rgba(var(--tech-silver-rgb), 0.1);
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 10px;
}

.empty-state.tiny {
  padding: 8px 0;
  font-size: 12px;
  background: transparent;
  box-shadow: none;
}

.memory-card {
  padding: 14px;
  border-radius: 16px;
  background: rgba(255, 255, 255, 0.05);
  box-shadow: inset 0 0 0 1px rgba(var(--tech-silver-rgb), 0.12);
}

.memory-card.editing {
  box-shadow: inset 0 0 0 1px rgba(var(--tech-cyan-rgb), 0.35);
}

.memory-card.state-ignored {
  opacity: 0.62;
}

.memory-card.state-resolved {
  background: rgba(112, 204, 155, 0.08);
}

.memory-card.saving {
  opacity: 0.78;
}

.card-top,
.card-footer {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 10px;
}

.card-evidence {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin: 0 0 8px;
}

.evidence-chip {
  font-size: 11px;
  padding: 2px 8px;
  border-radius: 999px;
  background: rgba(var(--command-blue-rgb), 0.12);
  color: var(--command-ink);
}

.evidence-chip.muted {
  background: rgba(255, 255, 255, 0.06);
  color: var(--command-ink-soft);
}

.text-button.accent {
  color: #7ec8ff;
  font-weight: 600;
}

.text-button.danger {
  color: #a8843f;
}

.tag-row {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.tag {
  display: inline-flex;
  align-items: center;
  padding: 4px 8px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 700;
}

.tag-type {
  color: rgba(126, 200, 255, 0.95);
  background: rgba(var(--tech-blue-rgb), 0.18);
}

.tag-state {
  color: var(--command-ink-soft);
  background: rgba(255, 255, 255, 0.08);
}

.card-time {
  font-size: 11px;
  color: var(--command-ink-faint);
}

.card-text-block {
  margin-top: 10px;
}

.card-text {
  font-size: 13px;
  line-height: 1.6;
  color: var(--command-ink);
  white-space: pre-wrap;
}

.card-textarea {
  min-height: 92px;
  resize: vertical;
  padding: 10px 12px;
  font-size: 13px;
  line-height: 1.55;
}

.card-structure {
  margin-top: 9px;
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  font-size: 12px;
  color: var(--command-ink-soft);
}

.structure-sep {
  color: var(--command-ink-faint);
}

.entity-list,
.chip-list {
  margin-top: 10px;
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.entity-chip {
  display: inline-flex;
  align-items: center;
  padding: 4px 9px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 600;
  color: rgba(126, 200, 255, 0.95);
  background: rgba(var(--tech-blue-rgb), 0.16);
}

.card-footer {
  margin-top: 12px;
}

.state-editor {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.field-label {
  flex-shrink: 0;
  font-size: 12px;
  font-weight: 600;
  color: var(--command-ink-soft);
}

.field-select {
  min-width: 122px;
  padding: 8px 12px;
  font-size: 12px;
}

.card-actions {
  display: flex;
  gap: 8px;
  align-items: center;
  flex-wrap: wrap;
}

@media (max-width: 980px) {
  .panel-header,
  .card-top,
  .card-footer {
    flex-direction: column;
    align-items: stretch;
  }

  .panel-actions {
    align-items: stretch;
  }

  .toolbar {
    flex-direction: column;
    align-items: stretch;
  }

  .toolbar-meta,
  .state-editor {
    justify-content: space-between;
  }

  .card-actions {
    justify-content: flex-end;
  }

  .memory-modal-backdrop {
    padding: 12px;
  }

  .memory-modal {
    width: 100%;
    height: min(900px, 94vh);
  }

  .memory-modal-header,
  .memory-modal-toolbar,
  .memory-modal-content {
    padding-left: 14px;
    padding-right: 14px;
  }
}
</style>
