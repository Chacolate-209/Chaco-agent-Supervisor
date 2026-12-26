<template>
  <section v-if="visible" class="semantic-memory-window">
        <header class="panel-header">
          <div class="panel-heading">
            <div class="panel-title-row">
              <div class="panel-title">{{ modeMeta.title }}</div>
              <div class="panel-count">{{ modeMeta.count }}</div>
            </div>
            <div v-if="modeMeta.subtitle" class="panel-subtitle">{{ modeMeta.subtitle }}</div>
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
          <button
            type="button"
            class="top-tab"
            :class="{ active: panelTab === 'meeting' }"
            @click="setPanelTab('meeting')"
          >
            会议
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

        <div v-else-if="panelTab === 'agents'" class="panel-body agents-body">
          <div v-if="!conversationId" class="empty-state">打开话题后可查看调度记录</div>
          <template v-else>
            <div class="direct-agent-create">
              <select v-model="newAgentProvider" class="direct-agent-select" aria-label="选择要打开的 CLI">
                <option v-for="provider in directAgentProviders" :key="provider" :value="provider">
                  {{ provider }}
                </option>
              </select>
              <button type="button" class="text-button" :disabled="newAgentCreating" @click="createDirectAgent">
                {{ newAgentCreating ? '打开中…' : '打开 CLI' }}
              </button>
            </div>
            <div class="content-area">
              <div v-if="agentsLoading && !scheduledAgents.length" class="empty-state">正在加载调度记录…</div>
              <div v-else-if="agentsError" class="empty-state">
                {{ agentsError }}
                <button type="button" class="text-button" @click="refreshScheduledAgents">重试</button>
              </div>
              <div v-else-if="scheduledAgents.length === 0" class="empty-state">
                本会话尚未调度智能体
              </div>
              <div
                v-for="row in scheduledAgentRows"
                :key="row.agent.agent_slot_id"
                class="agent-entry"
              >
                <button
                  type="button"
                  class="agent-card"
                  :class="{ highlighted: highlightedAgentSlot === row.agent.agent_slot_id }"
                  :aria-pressed="selectedAgentSlot === row.agent.agent_slot_id"
                  @click="openAgentThread(row.agent, false, row.pkg?.package_id)"
                >
                  <CliBrandIcon :provider="row.agent.provider_name || row.agent.kind" size="sm" />
                  <span class="dispatch-card-copy">
                    <strong :title="row.agent.last_task_title">{{ row.agent.last_task_title || row.agent.display_name || 'CLI 会话' }}</strong>
                    <span v-if="row.agent.last_turn_input" class="dispatch-card-input" :title="row.agent.last_turn_input">{{ row.agent.last_turn_input }}</span>
                  </span>
                  <span class="dispatch-card-status" :data-state="row.agent.status">{{ agentStateLabel(row.agent) }}</span>
                </button>
              </div>
              <details v-if="otherTaskPackages.length" class="dispatch-details">
                <summary>其他任务包（{{ otherTaskPackages.length }}）</summary>
                <div
                  v-for="pkg in otherTaskPackages"
                  :key="pkg.package_id"
                  class="package-card"
                >
                  <button type="button" class="package-card-main" @click="openTaskPackage(pkg)">
                    <div class="package-title">{{ pkg.title || pkg.package_id }}</div>
                    <div class="package-meta">
                      <span>{{ (pkg.participant_agents || []).join('、') || '暂无参与智能体' }}</span>
                      <span>{{ packageStateLabel(pkg) }}</span>
                    </div>
                  </button>
                  <button type="button" class="package-delete" title="删除任务包" @click.stop="removeTaskPackage(pkg)">删除</button>
                </div>
              </details>
              <details class="dispatch-details">
                <summary>咨询记录</summary>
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
              <div class="dispatch-trash">
                <button type="button" class="trash-toggle" @click="toggleTrash">
                  {{ trashOpen ? '收起任务包回收站' : '任务包回收站' }}
                </button>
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
              </details>
            </div>
          </template>
        </div>

        <MeetingPanel
          v-else
          ref="meetingPanelRef"
          :conversation-id="conversationId || ''"
          @loading="meetingRefreshing = $event"
          @state="meetingState = $event"
        />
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
  getConversationWorkspace,
  listConsultations,
  listScheduledAgents,
  listTaskPackageTrash,
  listTaskPackages,
  restoreTaskPackage,
  setConversationWorkspace
} from '@/api/scheduledAgents'
import CliBrandIcon from '@/components/cli/CliBrandIcon.vue'
import MeetingPanel from '@/components/MeetingPanel.vue'
import SemanticMemoryFactCard from '@/components/SemanticMemoryFactCard.vue'

const props = defineProps({
  visible: {
    type: Boolean,
    default: true
  },
  selectedAgentSlot: { type: String, default: '' },
  conversationId: {
    type: String,
    default: ''
  }
})

const emit = defineEmits(['select-terminal'])

const PANEL_TAB_KEY = 'semantic-memory-window-panel-tab'
const POLL_INTERVAL_MS = 30000
const PROJECTION_POLL_INTERVAL_MS = 1500
const PROJECTION_POLL_MAX_ATTEMPTS = 120
const AGENT_INDEX_POLL_MS = 5000

const filterOptions = [
  { label: '全部', value: 'all' },
  { label: '待确认', value: 'proposed' },
  { label: '事实', value: 'fact' },
  { label: '计划', value: 'plan' },
  { label: '已忽略', value: 'ignored' }
]

const panelTab = ref(readPanelTab())
const meetingPanelRef = ref(null)
const meetingRefreshing = ref(false)
const meetingState = ref({ count: 0, running: false })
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
const highlightedAgentSlot = ref('')
const newAgentProvider = ref('claude')
const newAgentCreating = ref(false)
const directAgentProviders = ['claude', 'codex', 'opencode', 'antigravity', 'deepseek_harness']
let highlightClearTimer = null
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
  if (panelTab.value === 'meeting') {
    return {
      title: '会议群聊',
      subtitle: '独立于调度，仅交流问询，不执行任务',
      count: meetingState.value?.count ? String(meetingState.value.count) : ''
    }
  }
  if (panelTab.value === 'agents') {
    return {
      title: '调度记录',
      subtitle: '',
      count: String(scheduledAgents.value.length)
    }
  }
  return {
    title: '本轮引用',
    subtitle: '仅显示主管生成当前回答时实际采用的长期记忆',
    count: String(currentFacts.value.length)
  }
})

const isRefreshingCurrentMode = computed(() => {
  if (panelTab.value === 'agents') {
    return agentsLoading.value || packagesLoading.value
  }
  if (panelTab.value === 'meeting') {
    return meetingRefreshing.value
  }
  return referenceLoading.value
})

const refreshCurrentMode = async (force = false) => {
  if (panelTab.value === 'meeting') {
    await meetingPanelRef.value?.refresh?.()
    return
  }
  if (panelTab.value === 'agents') {
    await Promise.all([refreshScheduledAgents(), refreshTaskPackages()])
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
  const saved = localStorage.getItem(PANEL_TAB_KEY)
  return saved === 'agents' || saved === 'meeting' ? saved : 'memory'
}

function setPanelTab(tab) {
  panelTab.value = tab === 'agents' || tab === 'meeting' ? tab : 'memory'
  localStorage.setItem(PANEL_TAB_KEY, panelTab.value)
  if (panelTab.value === 'meeting') {
    return
  }
  if (panelTab.value === 'agents') {
    refreshScheduledAgents()
    refreshConsultations()
    refreshTaskPackages()
    return
  }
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
    if (cid !== props.conversationId) return
    const data = res?.data || res || {}
    scheduledAgents.value = Array.isArray(data.agents) ? data.agents : []
    agentsError.value = ''
  } catch (error) {
    if (cid !== props.conversationId) return
    console.warn('load scheduled agents failed', error)
    agentsError.value = '调度记录加载失败'
    scheduledAgents.value = []
  } finally {
    if (cid === props.conversationId) agentsLoading.value = false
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
    if (data.agent) openAgentThread(data.agent, true)
  } catch (error) {
    message.error(error?.response?.data?.message || '打开 CLI 失败')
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
      listTaskPackages(cid, { limit: 60 }),
      getConversationWorkspace(cid).catch(() => null)
    ])
    if (cid !== props.conversationId) return
    const data = res?.data || res || {}
    taskPackages.value = Array.isArray(data.packages) ? data.packages : []
    const workspaceData = workspaceRes?.data || workspaceRes || {}
    conversationWorkspace.value = String(workspaceData.workspace_dir || '')
  } catch (error) {
    if (cid !== props.conversationId) return
    console.warn('load task packages failed', error)
    taskPackages.value = []
  } finally {
    if (cid === props.conversationId) packagesLoading.value = false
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

function openTaskPackage(pkg) {
  emit('select-terminal', { packageId: pkg.package_id, title: pkg.title })
}

function openAgentThread(agent, direct = false, historyPackageId = '') {
  if (agent?.agent_slot_id) emit('select-terminal', {
    agent, direct, historyPackageId: agent.last_package_id || historyPackageId
  })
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

const ACTIVE_PACKAGE_STATES = new Set(['running', 'queued', 'starting', 'pending', 'waiting_decision'])

function packageIsActive(pkg) {
  return ACTIVE_PACKAGE_STATES.has(String(pkg?.runtime_status || pkg?.status || '').toLowerCase())
}

function packageStateLabel(pkg) {
  const status = String(pkg?.runtime_status || pkg?.status || '').toLowerCase()
  if (status === 'running') return '执行中'
  if (status === 'queued') return '排队中'
  if (status === 'starting') return '启动中'
  if (status === 'pending') return '等待中'
  if (status === 'waiting_decision') return '待决策'
  if (status === 'completed' || status === 'done') return '已完成'
  if (status === 'failed' || status === 'error') return '失败'
  if (status === 'cancelled' || status === 'canceled') return '已取消'
  if (status === 'idle') return '空闲'
  return status || '空闲'
}

// A package belongs under the CLI that is running it now, or failing that,
// under the CLI that most recently ran it.  taskPackages is already sorted
// newest-first by the server, so the first match per slot is the latest;
// only an actively-running package may replace it.
const scheduledAgentRows = computed(() => {
  const slots = new Set((scheduledAgents.value || []).map((agent) => String(agent?.agent_slot_id || '')))
  const bySlot = new Map()
  for (const pkg of taskPackages.value || []) {
    const slot = String(pkg?.agent_slot_id || '').trim()
    if (!slot || !slots.has(slot)) continue
    const previous = bySlot.get(slot)
    if (!previous || (!packageIsActive(previous) && packageIsActive(pkg))) {
      bySlot.set(slot, pkg)
    }
  }
  return (scheduledAgents.value || []).map((agent) => ({
    agent,
    pkg: bySlot.get(String(agent?.agent_slot_id || '')) || null
  }))
})

const otherTaskPackages = computed(() => {
  const visible = new Set(scheduledAgentRows.value.map(({ agent, pkg }) => agent.last_package_id || pkg?.package_id))
  return taskPackages.value.filter(pkg => !visible.has(pkg.package_id))
})

function agentStateLabel(agent) {
  const status = String(agent?.status || '').toLowerCase()
  const kind = String(agent?.kind || '').toLowerCase()
  if (status === 'running') return '运行中'
  if (status === 'queued') return '排队中'
  if (status.startsWith('interactive')) return '手动接管'
  if (status === 'waiting_decision') return '待决策'
  if (status === 'failed' || status === 'error') return '异常'
  if (status === 'completed') return '已完成'
  if (status === 'completed_with_warnings') return '降级完成'
  if (status === 'recovered') return '历史恢复'
  if (kind === 'toolkit') return '就绪'
  return '就绪'
}

/**
 * Called by IntactView when a schedule/delegate step is observed over SSE.
 * Switches to 调度 tab, refreshes list, highlights agent.
 */
async function notifyScheduledAgent(hint = {}) {
  const preferredSlot = String(hint.agentSlotId || hint.agent_slot_id || '').trim()
  panelTab.value = 'agents'
  localStorage.setItem(PANEL_TAB_KEY, 'agents')
  await Promise.all([refreshScheduledAgents(), refreshTaskPackages()])
  let slot = preferredSlot
  if (!slot && scheduledAgents.value.length) {
    // Prefer most recently updated (list is sorted by updated_at desc).
    slot = String(scheduledAgents.value[0]?.agent_slot_id || '').trim()
  }
  if (slot) {
    setHighlightedAgent(slot)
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
  stopProjectionPolling()
  if (agentIndexPollHandle) {
    window.clearInterval(agentIndexPollHandle)
    agentIndexPollHandle = null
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

.agent-card {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) auto;
  align-items: start;
  gap: 9px;
  min-height: 52px;
}
.agent-entry { margin-bottom: 8px; }
.agent-entry .agent-card { margin-bottom: 8px; }
.dispatch-trash { display: flex; justify-content: flex-end; margin-top: 8px; }
.dispatch-card-copy { display: grid; gap: 4px; min-width: 0; }
.dispatch-card-copy strong { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 13px; }
.dispatch-card-input {
  display: -webkit-box;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  overflow: hidden;
  overflow-wrap: anywhere;
  font-size: 12px;
  line-height: 1.45;
}
.dispatch-card-status { white-space: nowrap; font-size: 11px; font-weight: 600; padding-top: 2px; }
.dispatch-card-status[data-state="running"] { color: var(--command-blue, #275d7b); }
.agent-card[aria-pressed="true"] {
  outline: 2px solid var(--command-blue, #396d8b);
  outline-offset: -2px;
}
.agent-card:focus-visible, .dispatch-details summary:focus-visible {
  outline: 2px solid var(--command-blue, #396d8b);
  outline-offset: -2px;
}
.dispatch-details { margin-top: 10px; }
.dispatch-details summary { cursor: pointer; min-height: 44px; line-height: 44px; font-size: 12px; font-weight: 600; }
@media (prefers-reduced-motion: reduce) {
  .agent-card { transition: none; }
}
</style>
