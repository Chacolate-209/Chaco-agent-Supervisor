<template>
  <div class="agent-workbench role-conversation-workbench">
    <main class="chat-panel">
      <header class="chat-header">
        <button class="back-to-floor" type="button" title="返回角色基地" @click="goWorkbenchFloor">
          <span aria-hidden="true">←</span>
          <span class="back-label">角色基地</span>
        </button>
        <div class="role-chat-identity">
          <h1>
            <CliBrandIcon v-if="executionMode === 'direct' && selectedCliProvider" :provider="selectedCliProvider" size="md" />
            {{ activeProfile?.name || '未选择角色' }}
          </h1>
          <span>{{ profileAbilitySummary }}</span>
          <span v-if="activeProfile?.cli_provider" class="bound-cli">
            <CliBrandIcon :provider="activeProfile.cli_provider" size="sm" />
            {{ activeProfile.cli_provider }}
          </span>
          <span v-if="activeProfile && !availableCliProviders.length" class="warn-line">
            绑定的 CLI 不可用，请先检查 CLI 设置。
          </span>
        </div>
        <div v-if="activeProfile" class="conversation-tools">
          <div class="view-toggle" aria-label="对话视图">
            <button type="button" :class="{ active: viewMode === 'chat' }" @click="viewMode = 'chat'">对话</button>
            <button type="button" :class="{ active: viewMode === 'terminal' }" @click="viewMode = 'terminal'">终端</button>
          </div>
          <select v-model="selectedConversationId" class="conversation-select" :disabled="viewMode === 'terminal'" @change="handleConversationChange">
            <option
              v-for="item in conversationOptions"
              :key="item.conversation_id"
              :value="item.conversation_id"
            >
              {{ item.title }}{{ item.run_count ? ` · ${item.run_count}` : '' }}{{ formatConversationProviders(item.cli_providers) }}
            </option>
          </select>
          <button v-if="viewMode !== 'terminal'" class="icon-button" type="button" title="新会话" @click="createConversation">
            <PlusOutlined />
          </button>
          <button class="icon-button" type="button" title="配置角色" @click="goAgentConfig">
            <SettingOutlined />
          </button>
          <button
            v-if="viewMode !== 'terminal'"
            class="icon-button"
            type="button"
            title="删除当前会话"
            :disabled="!canDeleteConversation"
            @click="deleteCurrentConversation"
          >
            <DeleteOutlined />
          </button>
        </div>
      </header>

      <section v-if="viewMode === 'terminal' && activeProfile" class="terminal-view">
        <NativeCliTerminal
          mode="role"
          :agent-id="activeProfile.id"
          :conversation-id="selectedConversationKey"
          agent-slot-id="role"
          :provider="activeProfile.cli_provider"
          :running="running"
          :native-bound="activeNativeSessionBound"
          running-hint="角色正在后台运行，原生终端暂时只读；完成后会自动连接。"
          empty-hint="角色还没有可恢复的 CLI 会话，先回到「对话」发送一条消息建立会话。"
          @refresh="handleTerminalRefresh"
        />
      </section>
      <section v-else ref="messageListRef" class="message-list">
        <div v-if="!activeProfile" class="empty-box">角色不存在。</div>
          <div v-else-if="conversationMessages.length === 0" class="empty-box">
            还没有对话，可以直接输入任务。
          </div>

          <article v-for="item in conversationMessages" :key="item.id" class="message-row" :class="item.role">
            <span class="message-avatar" :class="{ image: getMessageAvatarUrl(item) }">
              <img v-if="getMessageAvatarUrl(item)" :src="getMessageAvatarUrl(item)" :alt="item.role === 'user' ? '用户' : activeProfile?.name || '角色'" />
              <span v-else>{{ getMessageAvatarText(item) }}</span>
            </span>
            <div class="message-bubble">
              <div class="message-meta">
                <strong>{{ item.role === 'user' ? '用户' : activeProfile?.name || '角色' }}</strong>
                <span>{{ item.time }}</span>
                <span v-if="item.taskGoalTitle" class="task-chip">{{ item.taskGoalTitle }}</span>
                <span v-if="item.status" class="run-status" :class="item.status">{{ formatStatus(item.status) }}</span>
              </div>
              <pre>{{ item.content }}</pre>
              <small v-if="item.native" class="native-tag">CLI 历史</small>
              <details v-if="item.steps.length" class="process-box">
                <summary>执行过程 · {{ item.steps.length }}</summary>
                <ol class="process-list">
                  <li v-for="step in item.steps" :key="step.key" class="process-step" :class="step.action">
                    <span class="step-index">S{{ step.displayIndex }}</span>
                    <span class="step-main">
                      <strong>{{ step.title }}</strong>
                      <small v-if="step.detail">{{ step.detail }}</small>
                    </span>
                  </li>
                </ol>
              </details>
            </div>
          </article>
      </section>

      <section class="composer">
        <textarea
          v-model="messageText"
          class="message-input"
          rows="4"
          placeholder="输入任务或补充说明。"
          :disabled="!activeProfile"
          @keydown.ctrl.enter.prevent="sendMessage"
        ></textarea>
        <div class="composer-footer">
          <div class="composer-left">
            <span>状态：{{ currentRunStatusLabel }}</span>
            <span v-if="activeProfile?.workspace_root" class="composer-workspace" :title="activeProfile.workspace_root">
              {{ activeProfile.workspace_root }}
            </span>
            <button
              v-if="activeProfile"
              class="secondary-button compact-button"
              type="button"
              @click="goAgentConfig"
            >
              配置
            </button>
          </div>
          <button class="primary-button" type="button" :disabled="!canSend" @click="sendMessage">
            <SendOutlined />
            <span>{{ running ? '执行中' : '发送' }}</span>
          </button>
        </div>
      </section>
    </main>

    <aside class="work-panel">
      <header class="panel-header work-panel-header">
        <div>
          <h2>工作详情</h2>
          <span>{{ currentRunStatusLabel }}</span>
        </div>
      </header>

      <nav v-if="activeProfile" class="inspector-tabs" aria-label="角色工作信息">
        <button type="button" :class="{ active: activeInspectorTab === 'overview' }" @click="activeInspectorTab = 'overview'">
          <span>概览</span>
          <small>目录</small>
        </button>
        <button type="button" :class="{ active: activeInspectorTab === 'records' }" @click="activeInspectorTab = 'records'">
          <span>记录</span>
          <small>{{ workRecords.length }}</small>
        </button>
        <button type="button" :class="{ active: activeInspectorTab === 'results' }" @click="activeInspectorTab = 'results'">
          <span>文件</span>
          <small>{{ resultFiles.length }}</small>
        </button>
      </nav>

      <div v-if="activeProfile" class="work-scroll">
        <section v-show="activeInspectorTab === 'overview'" class="rules-box inspector-page">
          <div class="section-title">
            <div>
              <h3>角色文件</h3>
              <p>所有会话和 CLI 使用同一个角色目录。</p>
            </div>
          </div>
          <div class="path-grid">
            <span>根目录</span>
            <code>{{ shortPath(draft.workspace_root) || '-' }}</code>
            <span>资料</span>
            <code>{{ shortPath(draft.materials_dir) || '-' }}</code>
            <span>过程</span>
            <code>{{ shortPath(draft.process_dir) || '-' }}</code>
            <span>结果</span>
            <code>{{ shortPath(draft.results_dir) || '-' }}</code>
            <span>.chaco</span>
            <code>{{ shortPath(draft.chaco_dir) || '-' }}</code>
            <span>人设</span>
            <code>{{ shortPath(draft.persona_path) || '-' }}</code>
            <span>规则</span>
            <code>{{ shortPath(draft.rules_path) || '-' }}</code>
          </div>
          <div class="row-actions">
            <button class="secondary-button compact-button" type="button" @click="revealPath('root')">角色</button>
            <button class="secondary-button compact-button" type="button" @click="revealPath('materials')">资料</button>
            <button class="secondary-button compact-button" type="button" @click="revealPath('work')">过程</button>
            <button class="secondary-button compact-button" type="button" @click="revealPath('results')">结果</button>
            <button class="secondary-button compact-button" type="button" :disabled="!draft.chaco_dir" @click="revealPath('chaco')">
              打开 .chaco
            </button>
            <button class="secondary-button compact-button" type="button" :disabled="!draft.persona_path" @click="revealPath('chaco', 'persona.md')">
              打开人设
            </button>
            <button class="secondary-button compact-button" type="button" :disabled="!draft.rules_path" @click="revealPath('chaco', 'rules.md')">
              打开规则
            </button>
            <button class="primary-button compact-button" type="button" :disabled="importingMaterials" @click="chooseMaterials">
              <UploadOutlined />
              <span>{{ importingMaterials ? '导入中' : '导入资料' }}</span>
            </button>
            <input
              ref="materialInputRef"
              class="hidden-file-input"
              type="file"
              multiple
              @change="importMaterials"
            />
          </div>
        </section>

        <section v-show="activeInspectorTab === 'records'" class="work-records-section inspector-page">
          <div class="picker-title">
            <span>工作记录</span>
            <small>{{ workRecords.length }}</small>
          </div>
          <div class="work-record-list">
            <article v-for="record in workRecords" :key="record.run_id" class="work-record-item">
              <header>
                <span class="run-status" :class="record.status">{{ formatStatus(record.status) }}</span>
                <time>{{ formatDate(record.finished_at) }}</time>
              </header>
              <strong>{{ record.task || '未命名任务' }}</strong>
              <p v-if="record.summary">{{ record.summary }}</p>
              <p v-if="record.error" class="work-record-error">{{ record.error }}</p>
              <small>
                {{ record.cli_provider || '未记录 CLI' }}<template v-if="record.model"> / {{ record.model }}</template>
                <template v-if="record.skills?.length"> · skills: {{ record.skills.join(' / ') }}</template>
                <template v-if="record.tools?.length"> · tools: {{ record.tools.join(' / ') }}</template>
              </small>
              <small v-if="record.validation?.length">已检查：{{ record.validation.join(' / ') }}</small>
            </article>
            <div v-if="!workRecords.length" class="empty-box compact">该角色还没有工作记录。</div>
          </div>
        </section>

        <section v-show="activeInspectorTab === 'results'" class="results-section inspector-page">
          <div class="picker-title">
            <span>结果文件</span>
            <small>{{ resultFiles.length }}</small>
          </div>
          <div class="row-actions">
            <button class="secondary-button compact-button" type="button" :disabled="resultsLoading" @click="fetchResults">
              <ReloadOutlined />
              <span>刷新</span>
            </button>
            <button class="primary-button compact-button" type="button" :disabled="submittingResults || selectedResultPaths.length === 0" @click="submitResults">
              <UploadOutlined />
              <span>提交到交换区</span>
            </button>
          </div>
          <div class="result-list">
            <label v-for="file in resultFiles" :key="file.path" class="result-item">
              <input v-model="selectedResultPaths" type="checkbox" :value="file.path" />
              <span class="result-main">
                <strong>{{ file.name }}</strong>
                <small>{{ formatBytes(file.size) }} · {{ formatDate(file.updated_at) }}</small>
                <em v-if="file.preview">{{ file.preview }}</em>
              </span>
              <button class="icon-button mini" type="button" title="打开文件" @click.prevent="openResult(file.path)">
                <FolderOpenOutlined />
              </button>
            </label>
            <div v-if="!resultFiles.length" class="empty-box compact">当前 results 目录还没有文件。</div>
          </div>
        </section>
      </div>

      <div v-else class="empty-box">请先选择角色。</div>
    </aside>

    <div v-if="importOpen" class="import-mask" @click.self="importOpen = false">
      <section class="import-panel">
        <header>
          <h3>导入 {{ selectedCliProvider || 'CLI' }} 会话</h3>
          <button class="icon-button" type="button" @click="importOpen = false">×</button>
        </header>
        <p class="hint">从该 CLI 本机目录读取真实会话并绑定到当前智能体。</p>
        <div v-if="importLoading" class="empty-box compact">正在扫描…</div>
        <button
          v-for="item in importableSessions"
          :key="item.session_id"
          type="button"
          class="import-item"
          :disabled="item.already_imported"
          @click="importSession(item)"
        >
          <strong>{{ item.title || item.session_id }}</strong>
          <small>{{ item.path || item.session_id }}</small>
          <em v-if="item.already_imported">已导入</em>
        </button>
        <div v-if="!importLoading && !importableSessions.length" class="empty-box compact">没有可导入的会话</div>
      </section>
    </div>
  </div>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { message } from 'ant-design-vue'
import {
  DeleteOutlined,
  FolderOpenOutlined,
  PlusOutlined,
  ReloadOutlined,
  SendOutlined,
  SettingOutlined,
  UploadOutlined
} from '@ant-design/icons-vue'
import {
  createAgentWorkbenchRun,
  deleteAgentWorkbenchConversation,
  getAgentWorkbenchRun,
  getWorkbenchCliThread,
  importAgentWorkbenchMaterials,
  importWorkbenchCliSession,
  listAgentWorkbenchConversations,
  listWorkbenchCliProviders,
  listAgentWorkbenchProfiles,
  listAgentWorkbenchResults,
  listAgentWorkbenchRuns,
  listAgentWorkRecords,
  listImportableCliSessions,
  openAgentWorkbenchResult,
  revealAgentWorkbenchPath,
  submitAgentWorkbenchResults,
} from '@/api/agentWorkbench'
import CliBrandIcon from '@/components/cli/CliBrandIcon.vue'
import NativeCliTerminal from '@/components/NativeCliTerminal.vue'

const router = useRouter()
const route = useRoute()

const profiles = ref([])
const cliProviders = ref([])
const selectedCliProvider = ref('')
const executionMode = ref('direct')
const runs = ref([])
const statusRuns = ref([])
const conversations = ref([])
const cliThreadMessages = ref([])
const importOpen = ref(false)
const importLoading = ref(false)
const importableSessions = ref([])
const resultFiles = ref([])
const workRecords = ref([])
const selectedResultPaths = ref([])
const selectedAgentId = ref('')
const selectedConversationId = ref('')
const pendingConversation = ref(null)
const selectedTaskGoalId = ref('')
const viewMode = ref('chat')
const activeRun = ref(null)
const loading = ref(false)
const running = ref(false)
const resultsLoading = ref(false)
const submittingResults = ref(false)
const importingMaterials = ref(false)
const messageText = ref('')
const pollTimer = ref(null)
const terminalEvents = ref([])
const activeInspectorTab = ref('overview')
let terminalEventSource = null
let terminalRunId = ''
const messageListRef = ref(null)
const materialInputRef = ref(null)

const draft = reactive({
  id: '',
  name: '',
  persona: '',
  system_prompt: '',
  core_goal: '',
  work_dir: '',
  workspace_root: '',
  chaco_dir: '',
  persona_path: '',
  rules_path: '',
  materials_dir: '',
  process_dir: '',
  results_dir: '',
  role_definition_path: '',
  preferences_path: '',
  work_log_path: '',
  role_skills_root: ''
})

const activeProfile = computed(() =>
  profiles.value.find((item) => String(item.id) === String(selectedAgentId.value)) || null
)

const availableCliProviders = computed(() => {
  const allowed = new Set(normalizeList(activeProfile.value?.allowed_cli_providers))
  return cliProviders.value.filter((item) => item?.enabled && item?.callable && allowed.has(String(item.id)))
})

const canSend = computed(() => Boolean(
  activeProfile.value
  && availableCliProviders.value.length
  && (executionMode.value !== 'direct' || selectedCliProvider.value)
  && messageText.value.trim()
  && !running.value
))
const profileAbilitySummary = computed(() => {
  if (!activeProfile.value) return '角色不存在'
  return String(activeProfile.value.duties || activeProfile.value.core_goal || activeProfile.value.persona || '未填写角色说明').slice(0, 96)
})
const defaultConversationId = computed(() => String(activeProfile.value?.conversation_id || activeProfile.value?.id || selectedAgentId.value || '').trim())
const selectedConversationKey = computed(() => String(selectedConversationId.value || defaultConversationId.value || '').trim())

const taskGoalOptions = computed(() => normalizeTaskGoals(activeProfile.value?.task_goals))

const activeNativeSessionBound = computed(() => {
  const profile = activeProfile.value
  if (!profile) return false
  const cid = selectedConversationKey.value
  return (profile.cli_sessions || []).some(
    (item) => String(item.conversation_id || '') === cid && String(item.native_session_id || '').trim()
  )
})

const currentRunStatusLabel = computed(() => {
  if (!activeRun.value) return '空闲'
  return formatStatus(activeRun.value.status)
})

const conversationOptions = computed(() => {
  if (!activeProfile.value) return []
  const defaultId = defaultConversationId.value
  const selectedId = selectedConversationKey.value
  const byId = new Map()
  byId.set(defaultId, {
    conversation_id: defaultId,
    title: '默认会话',
    run_count: 0,
    active_count: 0,
    latest_status: '',
    is_default: true
  })
  for (const item of conversations.value) {
    const id = String(item?.conversation_id || '').trim()
    if (!id) continue
    byId.set(id, {
      ...item,
      conversation_id: id,
      title: formatConversationTitle(item)
    })
  }
  if (pendingConversation.value?.conversation_id) {
    const id = String(pendingConversation.value.conversation_id)
    byId.set(id, pendingConversation.value)
  }
  if (selectedId && !byId.has(selectedId)) {
    byId.set(selectedId, {
      conversation_id: selectedId,
      title: formatConversationTitle({ conversation_id: selectedId }),
      run_count: 0,
      active_count: 0,
      latest_status: '',
      is_pending: true
    })
  }
  const defaultItem = byId.get(defaultId)
  const others = Array.from(byId.values())
    .filter((item) => String(item.conversation_id) !== String(defaultId))
    .sort((a, b) => String(b.last_at || b.updated_at || '').localeCompare(String(a.last_at || a.updated_at || '')))
  return defaultItem ? [defaultItem, ...others] : others
})

const activeConversation = computed(() =>
  conversationOptions.value.find((item) => String(item.conversation_id) === String(selectedConversationKey.value)) || null
)

const canDeleteConversation = computed(() =>
  Boolean(
    activeProfile.value
    && selectedConversationKey.value
    && selectedConversationKey.value !== defaultConversationId.value
    && !Number(activeConversation.value?.active_count || 0)
  )
)

const conversationRuns = computed(() =>
  runs.value
    .filter((item) =>
      String(item.agent_id) === String(selectedAgentId.value)
      && String(item.conversation_id || item.agent_id || '') === String(selectedConversationKey.value)
    )
    .slice()
    .sort((a, b) => String(a.created_at || '').localeCompare(String(b.created_at || '')))
)

const conversationMessages = computed(() => {
  const messages = (executionMode.value === 'direct' ? cliThreadMessages.value : []).map((item, index) => ({
      id: item.id || `cli-${index}`,
      role: item.role === 'user' ? 'user' : 'assistant',
      content: item.text || item.content || '',
      time: item.timestamp || '',
      taskGoalTitle: '',
      status: '',
      steps: [],
      native: true
    }))
  for (const run of conversationRuns.value) {
    const userText = String(run.user_message || run.task || '').trim()
    const taskGoalTitle = formatRunTaskGoalTitle(run)
    if (userText) {
      messages.push({
        id: `${run.run_id}-user`,
        role: 'user',
        content: userText,
        time: formatDate(run.created_at),
        taskGoalTitle,
        status: '',
        steps: []
      })
    }
    const status = String(run.status || '')
    const assistantText = getRunDisplayText(run)
    if (assistantText || ['queued', 'running'].includes(status)) {
      messages.push({
        id: `${run.run_id}-assistant`,
        role: 'assistant',
        content: assistantText || getRunningDisplayText(run),
        time: formatDate(run.updated_at || run.created_at),
        taskGoalTitle,
        status,
        steps: normalizeExecutionSteps(run.execution_steps)
      })
    }
  }
  return messages
})

const normalizeList = (value) => {
  if (Array.isArray(value)) {
    return [...new Set(value.map((item) => String(item || '').trim()).filter(Boolean))]
  }
  if (typeof value === 'string') {
    return normalizeList(value.split(/[\n,，]/))
  }
  return []
}

const normalizeTaskGoal = (goal, index = 0) => {
  const id = String(goal?.id || `task-${index + 1}`).trim()
  return {
    id,
    title: String(goal?.title || goal?.name || id).trim(),
    description: String(goal?.description || '').trim(),
    goal: String(goal?.goal || goal?.core_goal || '').trim(),
    guidance: String(goal?.guidance || goal?.prompt || '').trim()
  }
}

const normalizeTaskGoals = (value) => {
  if (!Array.isArray(value)) return []
  return value.map((item, index) => normalizeTaskGoal(item, index)).filter((item) => item.id)
}

const getAvatar = (profile) => {
  const name = String(profile?.name || profile?.id || '角色').trim()
  return name.slice(0, 2).toUpperCase()
}

const getAvatarUrl = (profile) => String(profile?.avatar_url || profile?.avatar?.url || '').trim()

const getMessageAvatarUrl = (item) => {
  if (String(item?.role || '') !== 'assistant') return ''
  return getAvatarUrl(activeProfile.value)
}

const getMessageAvatarText = (item) => {
  if (String(item?.role || '') === 'user') return '我'
  return getAvatar(activeProfile.value)
}

const getProfileSubtitle = (profile) => {
  const parts = []
  const pkg = String(profile?.function_package_id || '').trim()
  const toolCount = normalizeList(profile?.allowed_tool_keys).length
  const workspaceSkills = normalizeList(profile?.workspace_skills).length
  const cli = String(profile?.cli_provider || '').trim()
  const allowedCli = normalizeList(profile?.allowed_cli_providers)
  if (cli) parts.push(`默认 ${cli}`)
  if (allowedCli.length) parts.push(`可用 ${allowedCli.join('/')}`)
  if (pkg) parts.push(`功能包 ${pkg}`)
  if (toolCount) parts.push(`${toolCount} tools`)
  if (workspaceSkills) parts.push(`${workspaceSkills} workspace skills`)
  return parts.join(' · ') || '尚未配置可用 CLI'
}

const formatConversationProviders = (providers) => {
  const labels = normalizeList(providers).map((provider) => (
    provider === 'collaboration' ? '自动调度' : provider
  ))
  return labels.length ? ` · ${labels.join('/')}` : ''
}

const formatConversationTitle = (item) => {
  const id = String(item?.conversation_id || '').trim()
  if (!id) return '会话'
  if (id === String(item?.agent_id || activeProfile.value?.id || '')) return '默认会话'
  const source = item?.source_context && typeof item.source_context === 'object' ? item.source_context : {}
  const sourceType = String(source.source_type || '').trim()
  const platform = String(source.platform || '').trim().toLowerCase()
  const platformLabel = {
    qq: 'QQ',
    wechat: '微信',
    weixin: '微信',
    feishu: '飞书'
  }[platform] || (platform ? platform.toUpperCase() : '外部')
  const sender = String(source.sender_name || source.sender_id || source.conversation_id || '').trim()
  if (sourceType === 'webhook') return `${platformLabel} 外部事件${sender ? ` · ${sender}` : ''}`
  if (id.startsWith('manual:')) return '任务会话'
  if (id.startsWith('external:')) {
    const parts = id.split(':')
    return `${(parts[2] || '外部').toUpperCase()} · ${parts[parts.length - 1] || '会话'}`
  }
  return String(item?.title || id).slice(0, 64)
}

const getRunStatus = (agentId) => {
  const run = statusRuns.value.find((item) => String(item.agent_id) === String(agentId))
  return run?.status || 'idle'
}

const formatStatus = (status) => {
  const key = String(status || '').toLowerCase()
  if (key === 'queued') return '排队中'
  if (key === 'running') return '执行中'
  if (key === 'completed') return '已完成'
  if (key === 'failed') return '失败'
  return '空闲'
}

const normalizeExecutionSteps = (steps) => {
  if (!Array.isArray(steps)) return []
  return steps
    .map((step, index) => {
      const title = String(step?.title || '').trim()
      const detail = String(step?.detail || '').trim()
      const action = String(step?.action || 'step').trim() || 'step'
      const rawIndex = Number(step?.index)
      return {
        key: `${rawIndex || index + 1}-${action}-${title || detail || index}`,
        displayIndex: Number.isFinite(rawIndex) && rawIndex > 0 ? rawIndex : index + 1,
        action,
        title: title || formatStepTitle(action),
        detail
      }
    })
    .filter((step) => step.title || step.detail)
}

const formatStepTitle = (action) => {
  const key = String(action || '').toLowerCase()
  if (key === 'route') return '判断处理方式'
  if (key === 'tool_call') return '调用工具'
  if (key === 'tool_result') return '工具返回'
  return '执行步骤'
}

const formatRunTaskGoalTitle = (run) => {
  const titles = Array.isArray(run?.task_goal_titles)
    ? run.task_goal_titles.map((item) => String(item || '').trim()).filter(Boolean)
    : []
  if (titles.length) return titles.join(' / ')
  return String(run?.task_goal_title || run?.task_goal?.title || '').trim()
}

const getRunDisplayText = (run) => {
  const status = String(run?.status || '').toLowerCase()
  if (status === 'completed') {
    return String(run?.assistant_message || run?.final_text || run?.message || '').trim()
  }
  if (status === 'failed') {
    return String(run?.error || run?.message || '处理失败').trim()
  }
  if (status === 'queued' || status === 'running') {
    return getRunningDisplayText(run)
  }
  return String(run?.assistant_message || run?.final_text || run?.error || run?.message || '').trim()
}

const getRunningDisplayText = (run) => {
  const status = String(run?.status || '').toLowerCase()
  if (status === 'queued') return '已接收，等待处理'
  return String(run?.execution_mode || '') === 'direct'
    ? '指定的 CLI 正在执行'
    : '正在自动调度并执行'
}

const formatDate = (value) => {
  const text = String(value || '').trim()
  if (!text) return '-'
  return text.replace('T', ' ').slice(0, 19)
}

const formatBytes = (value) => {
  const size = Number(value || 0)
  if (size < 1024) return `${size} B`
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`
  return `${(size / 1024 / 1024).toFixed(1)} MB`
}

const shortPath = (value) => String(value || '').replace(/\\/g, '/')

const syncDraftFromProfile = (profile) => {
  if (!profile) return
  draft.id = String(profile.id || '')
  draft.name = String(profile.name || '')
  draft.persona = String(profile.persona || '')
  draft.system_prompt = String(profile.system_prompt || '')
  draft.core_goal = String(profile.core_goal || profile.task_template || '')
  draft.work_dir = String(profile.work_dir || profile.workspace_root || '')
  draft.workspace_root = String(profile.workspace_root || profile.work_dir || '')
  draft.chaco_dir = String(profile.chaco_dir || '')
  draft.persona_path = String(profile.persona_path || '')
  draft.rules_path = String(profile.rules_path || '')
  draft.materials_dir = String(profile.materials_dir || '')
  draft.process_dir = String(profile.process_dir || '')
  draft.results_dir = String(profile.results_dir || '')
  const roleRoot = String(profile.workspace_root || profile.work_dir || '').replace(/\\/g, '/')
  draft.role_definition_path = String(
    profile.role_definition_path || (roleRoot ? `${roleRoot.replace(/\/$/, '')}/ROLE.md` : '')
  )
  draft.preferences_path = String(
    profile.preferences_path || (roleRoot ? `${roleRoot.replace(/\/$/, '')}/PREFERENCES.md` : '')
  )
  draft.work_log_path = String(profile.work_log_path || (roleRoot ? `${roleRoot.replace(/\/$/, '')}/WORK_LOG.jsonl` : ''))
  draft.role_skills_root = String(profile.role_skills_root || (roleRoot ? `${roleRoot.replace(/\/$/, '')}/skills` : ''))
  const goals = normalizeTaskGoals(profile.task_goals)
  if (!goals.some((item) => String(item.id) === String(selectedTaskGoalId.value))) {
    selectedTaskGoalId.value = ''
  }
}

const scrollMessagesToBottom = async () => {
  await nextTick()
  const el = messageListRef.value
  if (el) el.scrollTop = el.scrollHeight
}

const fetchProfiles = async () => {
  const data = await listAgentWorkbenchProfiles()
  profiles.value = Array.isArray(data?.profiles) ? data.profiles : []
  if (!selectedAgentId.value || !profiles.value.some((item) => String(item.id) === String(selectedAgentId.value))) {
    selectedAgentId.value = String(profiles.value[0]?.id || '')
  }
  if (!selectedConversationId.value && selectedAgentId.value) {
    selectedConversationId.value = String(activeProfile.value?.conversation_id || selectedAgentId.value)
  }
  syncDraftFromProfile(activeProfile.value)
  if (!selectedCliProvider.value || !availableCliProviders.value.some((item) => item.id === selectedCliProvider.value)) {
    const preferred = String(activeProfile.value?.cli_provider || '').trim()
    selectedCliProvider.value = availableCliProviders.value.some((item) => item.id === preferred)
      ? preferred
      : String(availableCliProviders.value[0]?.id || '')
  }
}

const fetchCliProviders = async () => {
  const data = await listWorkbenchCliProviders()
  cliProviders.value = Array.isArray(data?.providers) ? data.providers : []
  if (!availableCliProviders.value.some((item) => item.id === selectedCliProvider.value)) {
    const preferred = String(activeProfile.value?.cli_provider || '').trim()
    selectedCliProvider.value = availableCliProviders.value.some((item) => item.id === preferred)
      ? preferred
      : String(availableCliProviders.value[0]?.id || '')
  }
}

const fetchStatusRuns = async () => {
  const data = await listAgentWorkbenchRuns({ limit: 100 })
  statusRuns.value = Array.isArray(data?.runs) ? data.runs : []
}

const fetchConversations = async () => {
  if (!activeProfile.value) {
    conversations.value = []
    return
  }
  const data = await listAgentWorkbenchConversations({ agent_id: activeProfile.value.id, limit: 80 })
  conversations.value = Array.isArray(data?.conversations) ? data.conversations : []
  if (!selectedConversationId.value) {
    selectedConversationId.value = defaultConversationId.value
  }
}

const fetchRuns = async () => {
  if (!activeProfile.value || !selectedConversationKey.value) {
    runs.value = []
    activeRun.value = null
    running.value = false
    return
  }
  const filters = {
    agent_id: activeProfile.value.id,
    conversation_id: selectedConversationKey.value,
    limit: 80
  }
  filters.cli_provider = executionMode.value === 'direct' ? selectedCliProvider.value : 'collaboration'
  const data = await listAgentWorkbenchRuns(filters)
  runs.value = Array.isArray(data?.runs) ? data.runs : []
  const latestForActive = runs.value.find((item) =>
    String(item.agent_id) === String(selectedAgentId.value)
    && String(item.conversation_id || item.agent_id || '') === String(selectedConversationKey.value)
  ) || null
  if (
    !activeRun.value
    || String(activeRun.value.agent_id) !== String(selectedAgentId.value)
    || String(activeRun.value.conversation_id || activeRun.value.agent_id || '') !== String(selectedConversationKey.value)
  ) {
    activeRun.value = latestForActive
  } else {
    const refreshed = runs.value.find((item) => String(item.run_id) === String(activeRun.value?.run_id))
    if (refreshed) activeRun.value = refreshed
  }
  running.value = ['queued', 'running'].includes(String(activeRun.value?.status || ''))
  if (executionMode.value === 'direct') await fetchCliThread()
  else cliThreadMessages.value = []
  await scrollMessagesToBottom()
}

const fetchCliThread = async () => {
  cliThreadMessages.value = []
  if (!selectedCliProvider.value || !selectedConversationKey.value) return
  try {
    const data = await getWorkbenchCliThread(activeProfile.value.id, {
      conversation_id: selectedConversationKey.value,
      provider: selectedCliProvider.value,
      limit: 200
    })
    cliThreadMessages.value = Array.isArray(data?.messages) ? data.messages : []
  } catch (error) {
    console.warn('load cli thread failed', error)
  }
}

const disconnectRunTerminal = () => {
  if (terminalEventSource) {
    terminalEventSource.close()
    terminalEventSource = null
  }
  terminalRunId = ''
}

const connectRunTerminal = (runId) => {
  const normalizedRunId = String(runId || '').trim()
  if (!normalizedRunId || executionMode.value !== 'direct' || !selectedCliProvider.value) return
  if (terminalEventSource && terminalRunId === normalizedRunId) return
  disconnectRunTerminal()
  terminalRunId = normalizedRunId
  terminalEvents.value = []
  const source = new EventSource(`/api/agent/cli-runs/${encodeURIComponent(normalizedRunId)}/events?after=0`)
  terminalEventSource = source
  source.addEventListener('cli_event', (event) => {
    try {
      const payload = JSON.parse(event.data || '{}')
      const seq = Number(payload?.seq || 0)
      if (!payload?.text || terminalRunId !== normalizedRunId) return
      if (terminalEvents.value.some((item) => Number(item?.seq || 0) === seq)) return
      terminalEvents.value.push(payload)
    } catch (error) {
      console.warn('parse terminal event failed', error)
    }
  })
  source.onerror = () => {
    // A completed stream also reaches here. Polling owns the run lifecycle;
    // close this socket so the browser does not reconnect forever, and let the
    // poller reconnect while the run is still active.
    if (terminalEventSource === source) {
      terminalEventSource = null
      try { source.close() } catch (error) { /* ignore */ }
    }
  }
}

const openImportSessions = async () => {
  if (!selectedCliProvider.value) {
    message.warning('请先为当前会话选择 CLI')
    return
  }
  importOpen.value = true
  importLoading.value = true
  try {
    const data = await listImportableCliSessions(activeProfile.value.id, { provider: selectedCliProvider.value })
    importableSessions.value = Array.isArray(data?.sessions) ? data.sessions : []
  } catch (error) {
    message.error(error?.response?.data?.message || '扫描 CLI 会话失败')
    importableSessions.value = []
  } finally {
    importLoading.value = false
  }
}

const importSession = async (item) => {
  if (!activeProfile.value || !item?.session_id) return
  try {
    const data = await importWorkbenchCliSession(activeProfile.value.id, {
      session_id: item.session_id,
      native_session_id: item.session_id,
      title: item.title || item.session_id,
      provider: selectedCliProvider.value
    })
    message.success('已导入 CLI 会话')
    importOpen.value = false
    await fetchConversations()
    if (data?.session?.conversation_id) {
      selectedConversationId.value = data.session.conversation_id
      await handleConversationChange()
    }
  } catch (error) {
    message.error(error?.response?.data?.message || '导入失败')
  }
}

const fetchResults = async () => {
  if (!activeProfile.value) {
    resultFiles.value = []
    selectedResultPaths.value = []
    return
  }
  resultsLoading.value = true
  try {
    const data = await listAgentWorkbenchResults(activeProfile.value.id)
    resultFiles.value = Array.isArray(data?.files) ? data.files : []
    const valid = new Set(resultFiles.value.map((item) => item.path))
    selectedResultPaths.value = selectedResultPaths.value.filter((path) => valid.has(path))
    if (data?.results_dir) draft.results_dir = String(data.results_dir)
    if (data?.workspace_root) draft.workspace_root = String(data.workspace_root)
  } catch (error) {
    console.error('fetch results failed', error)
    message.error(error?.response?.data?.message || '刷新结果失败')
  } finally {
    resultsLoading.value = false
  }
}

const fetchWorkRecords = async () => {
  if (!activeProfile.value) {
    workRecords.value = []
    return
  }
  try {
    const data = await listAgentWorkRecords(activeProfile.value.id, { limit: 60 })
    workRecords.value = Array.isArray(data?.records) ? data.records : []
  } catch (error) {
    console.warn('load role work records failed', error)
    workRecords.value = []
  }
}

const refreshAll = async () => {
  loading.value = true
  try {
    await fetchProfiles()
    await fetchCliProviders()
    await fetchStatusRuns()
    await fetchConversations()
    await fetchRuns()
    await fetchResults()
    await fetchWorkRecords()
    if (running.value) {
      startPolling()
      if (activeRun.value?.run_id) connectRunTerminal(activeRun.value.run_id)
    }
  } catch (error) {
    console.error('refresh agent workbench failed', error)
    message.error('刷新失败')
  } finally {
    loading.value = false
  }
}

const selectProfile = async (agentId) => {
  viewMode.value = 'chat'
  disconnectRunTerminal()
  terminalEvents.value = []
  selectedAgentId.value = String(agentId || '')
  const preferred = String(activeProfile.value?.cli_provider || '')
  selectedCliProvider.value = availableCliProviders.value.some((item) => item.id === preferred)
    ? preferred
    : String(availableCliProviders.value[0]?.id || '')
  const selectedProfile = profiles.value.find((item) => String(item.id) === String(agentId))
  selectedConversationId.value = String(selectedProfile?.conversation_id || agentId || '')
  pendingConversation.value = null
  runs.value = []
  activeRun.value = null
  running.value = false
  selectedResultPaths.value = []
  syncDraftFromProfile(activeProfile.value)
  selectedTaskGoalId.value = ''
  await fetchConversations()
  await fetchRuns()
  await fetchResults()
  await fetchWorkRecords()
  await scrollMessagesToBottom()
  if (['queued', 'running'].includes(String(activeRun.value?.status || ''))) startPolling()
}

const handleCliProviderChange = async () => {
  stopPolling()
  disconnectRunTerminal()
  terminalEvents.value = []
  runs.value = []
  activeRun.value = null
  running.value = false
  await fetchConversations()
  await fetchRuns()
}

const setExecutionMode = async (mode) => {
  const next = mode === 'direct' ? 'direct' : 'collaborative'
  if (executionMode.value === next) return
  executionMode.value = next
  stopPolling()
  disconnectRunTerminal()
  terminalEvents.value = []
  cliThreadMessages.value = []
  runs.value = []
  activeRun.value = null
  running.value = false
  await fetchConversations()
  await fetchRuns()
  if (['queued', 'running'].includes(String(activeRun.value?.status || ''))) startPolling()
}

const handleConversationChange = async () => {
  stopPolling()
  disconnectRunTerminal()
  terminalEvents.value = []
  runs.value = []
  activeRun.value = null
  running.value = false
  await fetchRuns()
  if (['queued', 'running'].includes(String(activeRun.value?.status || ''))) startPolling()
}

const createConversation = async () => {
  if (!activeProfile.value) return
  const stamp = new Date().toISOString().replace(/[-:.TZ]/g, '').slice(0, 14)
  const id = `manual:${activeProfile.value.id}:${stamp}`
  pendingConversation.value = {
    conversation_id: id,
    agent_id: activeProfile.value.id,
    title: `任务会话 ${stamp.slice(8, 12)}`,
    run_count: 0,
    active_count: 0,
    latest_status: '',
    is_pending: true
  }
  selectedConversationId.value = id
  await handleConversationChange()
}

const deleteCurrentConversation = async () => {
  if (!canDeleteConversation.value || !activeProfile.value) return
  const conversationId = selectedConversationKey.value
  if (!window.confirm('删除当前会话记录？')) return
  try {
    if (pendingConversation.value?.conversation_id === conversationId) {
      pendingConversation.value = null
    } else {
      await deleteAgentWorkbenchConversation({
        agent_id: activeProfile.value.id,
        conversation_id: conversationId
      })
    }
    selectedConversationId.value = defaultConversationId.value
    runs.value = []
    activeRun.value = null
    running.value = false
    await fetchConversations()
    await fetchRuns()
    message.success('会话已删除')
  } catch (error) {
    console.error('delete conversation failed', error)
    message.error(error?.response?.data?.message || '删除会话失败')
  }
}

const sendMessage = async () => {
  if (!canSend.value) return
  const text = messageText.value.trim()
  messageText.value = ''
  running.value = true
  try {
    const profile = activeProfile.value
    const data = await createAgentWorkbenchRun({
      agent_id: profile.id,
      message: text,
      conversation_id: selectedConversationKey.value
    })
    activeRun.value = data?.run || null
    pendingConversation.value = null
    await fetchConversations()
    await fetchStatusRuns()
    await fetchRuns()
    connectRunTerminal(activeRun.value?.run_id)
    startPolling()
  } catch (error) {
    console.error('send message failed', error)
    message.error(error?.response?.data?.message || '发送失败')
    messageText.value = text
    running.value = false
  }
}

const revealPath = async (kind, path = '') => {
  if (!activeProfile.value) return
  try {
    await revealAgentWorkbenchPath(activeProfile.value.id, { kind, path })
  } catch (error) {
    console.error('reveal path failed', error)
    message.error(error?.response?.data?.message || '打开目录失败')
  }
}

const chooseMaterials = () => {
  if (!activeProfile.value || importingMaterials.value) return
  materialInputRef.value?.click()
}

const importMaterials = async (event) => {
  if (!activeProfile.value) return
  const files = Array.from(event?.target?.files || [])
  if (event?.target) event.target.value = ''
  if (!files.length) return
  importingMaterials.value = true
  try {
    const formData = new FormData()
    files.forEach((file) => formData.append('files', file))
    const data = await importAgentWorkbenchMaterials(activeProfile.value.id, formData)
    if (data?.materials_dir) draft.materials_dir = String(data.materials_dir)
    message.success(`已导入 ${data?.imported_count || files.length} 个资料文件`)
  } catch (error) {
    console.error('import materials failed', error)
    message.error(error?.response?.data?.message || '导入资料失败')
  } finally {
    importingMaterials.value = false
  }
}

const openResult = async (path) => {
  if (!activeProfile.value || !path) return
  try {
    await openAgentWorkbenchResult(activeProfile.value.id, { path })
  } catch (error) {
    console.error('open result failed', error)
    message.error(error?.response?.data?.message || '打开文件失败')
  }
}

const submitResults = async () => {
  if (!activeProfile.value || selectedResultPaths.value.length === 0) return
  submittingResults.value = true
  try {
    const data = await submitAgentWorkbenchResults(activeProfile.value.id, { paths: selectedResultPaths.value })
    message.success(`已提交 ${data?.submitted_count || selectedResultPaths.value.length} 个文件到共享交换区`)
    selectedResultPaths.value = []
    await fetchResults()
  } catch (error) {
    console.error('submit results failed', error)
    message.error(error?.response?.data?.message || '提交失败')
  } finally {
    submittingResults.value = false
  }
}

const loadRun = async (runId) => {
  if (!runId) return
  try {
    const data = await getAgentWorkbenchRun(runId)
    activeRun.value = data?.run || null
  } catch (error) {
    console.error('load run failed', error)
  }
}

const stopPolling = () => {
  if (pollTimer.value) {
    window.clearInterval(pollTimer.value)
    pollTimer.value = null
  }
}

const startPolling = () => {
  stopPolling()
  const runId = String(activeRun.value?.run_id || '')
  if (!runId) return
  connectRunTerminal(runId)
  pollTimer.value = window.setInterval(async () => {
    await loadRun(runId)
    await fetchStatusRuns()
    await fetchConversations()
    await fetchRuns()
    running.value = ['queued', 'running'].includes(String(activeRun.value?.status || ''))
    if (running.value && !terminalEventSource) connectRunTerminal(runId)
    if (!running.value) {
      stopPolling()
      await fetchProfiles()
      await fetchResults()
      await fetchWorkRecords()
    }
  }, 2500)
}

const handleTerminalRefresh = async () => {
  await fetchStatusRuns()
  await fetchRuns()
}

const goAgentManagement = () => router.push('/agent-management')
const goWorkbenchFloor = () => router.push('/multi-agent')
const goAgentConfig = () => {
  const id = String(activeProfile.value?.id || selectedAgentId.value || '').trim()
  if (!id) return
  router.push({ path: `/agent-management/${encodeURIComponent(id)}`, query: { from: 'role' } })
}

watch(activeProfile, (profile) => {
  syncDraftFromProfile(profile)
})

watch(viewMode, async (mode) => {
  if (mode !== 'terminal') return
  try {
    await fetchProfiles()
  } catch (error) {
    console.warn('refresh profiles before opening TUI failed', error)
  }
})

watch(conversationMessages, () => {
  scrollMessagesToBottom()
})

onMounted(async () => {
  selectedAgentId.value = String(route.params.agentId || '').trim()
  selectedConversationId.value = ''
  await refreshAll()
  const discussion = history.state?.baseDiscussion
  if (discussion && activeProfile.value && discussion.role === activeProfile.value.id) {
    await createConversation()
    messageText.value = '基地讨论：' + discussion.topic + '\n你之前的回答：' + discussion.answer + '\n\n我想继续了解：'
    history.replaceState({ ...history.state, baseDiscussion: null }, '')
  }
})

onBeforeUnmount(() => {
  stopPolling()
  disconnectRunTerminal()
})
</script>

<style lang="less" scoped>
.agent-workbench {
  --bg-main: #0b1118;
  --bg-panel: #111b28;
  --bg-soft: #182535;
  --line: rgba(126, 149, 181, 0.28);
  --line-strong: rgba(72, 190, 213, 0.48);
  --text-main: #e0ebf7;
  --text-soft: #b7c7d9;
  --text-dim: #8195ad;
  --accent: #38c7d7;
  --accent-2: #58d39a;
  --danger: #ff9a9a;
  height: 100vh;
  min-height: 0;
  display: grid;
  grid-template-columns: 292px minmax(0, 1fr) 360px;
  box-sizing: border-box;
  border: 1px solid var(--line);
  background: linear-gradient(180deg, #0b1118, #101824);
  color: var(--text-main);
  overflow: hidden;
}

.role-conversation-workbench {
  grid-template-columns: minmax(520px, 1fr) 342px;
}

.back-to-floor {
  flex: 0 0 auto;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 36px;
  padding: 0 12px;
  margin-top: 1px;
  border: 1px solid rgba(166, 119, 34, .5);
  color: #74551d;
  background: rgba(248, 246, 237, .58);
  font: 700 12px/1 ui-monospace, Consolas, monospace;
  letter-spacing: .04em;
  cursor: pointer;
}

.back-to-floor:hover {
  background: rgba(255, 248, 225, .9);
}

.role-chat-identity {
  min-width: 180px;
  flex: 1;
}

.agent-list-panel,
.work-panel,
.chat-panel {
  min-height: 0;
  border-right: 1px solid var(--line);
  background: var(--bg-panel);
  overflow: hidden;
}

.work-panel {
  border-right: 0;
  border-left: 1px solid var(--line);
  background: #0d1622;
}

.chat-panel {
  display: flex;
  flex-direction: column;
  gap: 0;
  padding: 0;
  overflow: hidden;
  background: rgba(15, 24, 36, 0.96);
}

.panel-header,
.chat-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 0 16px;
  border-bottom: 1px solid var(--line);
}

.chat-header {
  flex: 0 0 auto;
  min-height: 76px;
  align-items: flex-start;
  padding: 16px 18px 14px;
  border-bottom: 1px solid var(--line);
  background: rgba(18, 28, 41, 0.86);
}

.conversation-tools {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 8px;
  min-width: 260px;
  max-width: min(460px, 48%);
}

.conversation-select {
  min-width: 0;
  width: 100%;
  height: 34px;
  border: 1px solid rgba(118, 163, 221, 0.34);
  border-radius: 8px;
  background: rgba(9, 18, 30, 0.92);
  color: var(--text-main);
  padding: 0 10px;
  outline: none;
}

.conversation-select:focus {
  border-color: var(--line-strong);
}

.execution-mode-switch {
  display: inline-grid;
  grid-template-columns: repeat(2, max-content);
  gap: 2px;
  padding: 3px;
  border: 1px solid rgba(118, 163, 221, 0.3);
  border-radius: 8px;
  background: rgba(9, 18, 30, 0.72);
}

.execution-mode-switch button {
  height: 28px;
  padding: 0 10px;
  border: 0;
  border-radius: 5px;
  background: transparent;
  color: var(--text-dim);
  font: inherit;
  font-size: 12px;
  cursor: pointer;
}

.execution-mode-switch button.active {
  color: #eef7ff;
  background: rgba(56, 199, 215, 0.18);
  box-shadow: inset 0 0 0 1px rgba(88, 211, 154, 0.32);
}

.panel-header {
  flex: 0 0 auto;
  min-height: 68px;
  background: linear-gradient(180deg, #0d1622, #101a27);
}

.panel-header h2,
.chat-header h1 {
  margin: 0;
  line-height: 1.2;
}

.panel-header h2 {
  color: #55d7e5;
  font-size: 21px;
  font-weight: 700;
}

.chat-header h1 {
  color: #eef7ff;
  font-size: 22px;
  font-weight: 700;
  display: inline-flex;
  align-items: center;
  gap: 8px;
}

.native-tag {
  display: inline-block;
  margin-top: 6px;
  color: rgba(180, 210, 240, 0.7);
}

.warn-line {
  display: block;
  margin-top: 6px;
  color: #ffcc80;
  font-size: 12px;
}

.import-mask {
  position: fixed;
  inset: 0;
  background: rgba(0, 0, 0, 0.55);
  z-index: 40;
  display: flex;
  align-items: center;
  justify-content: center;
}

.import-panel {
  width: min(520px, 92vw);
  max-height: 72vh;
  overflow: auto;
  background: #101925;
  border: 1px solid rgba(147, 189, 238, 0.22);
  border-radius: 16px;
  padding: 16px;
}

.import-panel header {
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.import-item {
  display: grid;
  gap: 4px;
  width: 100%;
  margin-top: 8px;
  text-align: left;
  color: inherit;
  background: rgba(255, 255, 255, 0.04);
  border: 1px solid rgba(147, 189, 238, 0.16);
  border-radius: 10px;
  padding: 10px;
  cursor: pointer;
}

.import-item small {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.panel-header span,
.chat-header span,
.agent-item small,
.composer-footer,
.message-meta,
.result-item small {
  color: var(--text-dim);
  font-size: 12px;
}

.section-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 8px 12px 4px;
  font-size: 12px;
  font-weight: 600;
  color: #94a3b8;
  text-transform: uppercase;
  letter-spacing: .5px;
}

.section-header .icon-button.compact {
  width: 24px;
  height: 24px;
  font-size: 12px;
}

.contact-list {
  min-height: 0;
  overflow-y: auto;
  padding: 4px 8px;
  max-height: 50%;
}

.agent-list,
.work-scroll {
  min-height: 0;
  overflow: auto;
}

.agent-list {
  height: calc(100vh - 126px);
  padding: 8px;
}

.agent-item {
  width: 100%;
  display: grid;
  grid-template-columns: 42px 1fr auto;
  align-items: center;
  gap: 10px;
  padding: 10px;
  border: 1px solid rgba(118, 163, 221, 0.24);
  border-radius: 8px;
  background: rgba(21, 35, 58, 0.84);
  color: inherit;
  cursor: pointer;
  text-align: left;
}

.agent-item:hover,
.agent-item.active {
  border-color: rgba(102, 207, 251, 0.82);
  background: rgba(20, 47, 76, 0.92);
  box-shadow: inset 0 0 0 1px rgba(84, 199, 247, 0.18);
}

.avatar {
  width: 38px;
  height: 38px;
  border-radius: 50%;
  display: grid;
  place-items: center;
  background: linear-gradient(140deg, rgba(37, 156, 178, 0.96), rgba(65, 196, 143, 0.86));
  color: #ffffff;
  font-size: 13px;
  font-weight: 700;
  overflow: hidden;
  flex: 0 0 auto;
}

.avatar.image {
  background: rgba(126, 149, 181, 0.22);
}

.avatar img,
.message-avatar img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
}

.agent-text {
  display: grid;
  gap: 3px;
  min-width: 0;
}

.agent-text strong {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: #e5f1ff;
}

.status-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: rgba(129, 149, 173, 0.72);
}

.status-dot.running,
.status-dot.queued {
  background: #f2b84b;
}

.status-dot.completed {
  background: var(--accent-2);
}

.status-dot.failed {
  background: var(--danger);
}

.composer-footer,
.message-meta,
.picker-title,
.row-actions {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.message-list {
  flex: 1 1 auto;
  min-height: 0;
  overflow: auto;
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 14px 18px 18px;
  border: 0;
  border-radius: 0;
  background: rgba(15, 24, 36, 0.96);
}

.message-row {
  display: flex;
  align-items: flex-start;
  gap: 9px;
}

.message-row.user {
  justify-content: flex-end;
}

.message-row.assistant {
  justify-content: flex-start;
}

.message-row.user .message-avatar {
  order: 2;
}

.message-avatar {
  width: 34px;
  height: 34px;
  border-radius: 50%;
  display: grid;
  place-items: center;
  flex: 0 0 auto;
  overflow: hidden;
  background: rgba(126, 149, 181, 0.28);
  color: #eef7ff;
  font-size: 12px;
  font-weight: 800;
}

.message-avatar.image {
  background: rgba(126, 149, 181, 0.18);
}

.message-bubble {
  max-width: min(760px, 86%);
  border: 1px solid rgba(118, 163, 221, 0.24);
  border-radius: 8px;
  padding: 10px 12px;
  background: rgba(21, 32, 47, 0.88);
  box-shadow: none;
}

.message-row.user .message-bubble {
  border-color: rgba(102, 207, 251, 0.5);
  background: rgba(20, 47, 76, 0.92);
}

.message-meta {
  margin-bottom: 6px;
}

.message-meta strong {
  color: #e5f1ff;
}

.message-bubble pre {
  margin: 0;
  white-space: pre-wrap;
  word-break: break-word;
  color: #d5e3f2;
  line-height: 1.6;
  font-family: "Noto Sans SC", "Segoe UI", sans-serif;
  font-size: 14px;
}

.process-box {
  margin-top: 10px;
  border-top: 1px solid rgba(108, 151, 210, 0.2);
  padding-top: 8px;
}

.process-box summary {
  cursor: pointer;
  color: var(--text-soft);
  font-size: 12px;
  font-weight: 700;
  user-select: none;
}

.process-list {
  max-height: 280px;
  overflow: auto;
  margin: 8px 0 0;
  padding: 0;
  display: grid;
  gap: 7px;
  list-style: none;
}

.process-step {
  display: grid;
  grid-template-columns: 42px minmax(0, 1fr);
  gap: 8px;
  align-items: start;
  padding: 8px;
  border: 1px solid rgba(126, 149, 181, 0.22);
  border-radius: 8px;
  background: rgba(10, 18, 28, 0.46);
}

.process-step.tool_call {
  border-color: rgba(102, 207, 251, 0.42);
  background: rgba(20, 47, 76, 0.58);
}

.process-step.tool_result {
  border-color: rgba(88, 211, 154, 0.42);
  background: rgba(25, 72, 55, 0.46);
}

.step-index {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  height: 22px;
  border-radius: 999px;
  background: rgba(126, 149, 181, 0.22);
  color: var(--text-main);
  font-size: 11px;
  font-weight: 800;
}

.step-main {
  min-width: 0;
  display: grid;
  gap: 3px;
}

.step-main strong {
  color: #f0f7ff;
  font-size: 12px;
}

.step-main small {
  color: var(--text-dim);
  font-size: 12px;
  line-height: 1.45;
  white-space: pre-wrap;
  word-break: break-word;
}

.composer {
  display: grid;
  gap: 8px;
  padding: 12px 18px;
  border-top: 1px solid var(--line);
  border-radius: 0;
  background: rgba(12, 20, 30, 0.88);
}

.message-input,
.field {
  width: 100%;
  box-sizing: border-box;
  border: 1px solid var(--line);
  border-radius: 8px;
  background: rgba(10, 21, 38, 0.88);
  color: var(--text-main);
  padding: 9px 10px;
  font: inherit;
  outline: none;
}

.message-input {
  resize: vertical;
  min-height: 86px;
}

.message-input:focus,
.field:focus {
  border-color: var(--line-strong);
  box-shadow: none;
}

.composer-footer {
  justify-content: space-between;
}

.composer-left {
  min-width: 0;
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.task-module-select {
  max-width: 210px;
  height: 28px;
  border: 1px solid var(--line);
  border-radius: 6px;
  padding: 0 8px;
  color: var(--text-main);
  background: rgba(10, 21, 38, 0.72);
  font: inherit;
  font-size: 12px;
}

.run-status {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 54px;
  height: 22px;
  border-radius: 999px;
  padding: 0 8px;
  background: rgba(126, 149, 181, 0.22);
  color: var(--text-soft);
  font-size: 12px;
  font-weight: 700;
}

.task-chip {
  display: inline-flex;
  align-items: center;
  max-width: 180px;
  height: 22px;
  border-radius: 999px;
  padding: 0 8px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  background: rgba(56, 199, 215, 0.14);
  color: #8fdcff;
  font-size: 12px;
  font-weight: 700;
}

.run-status.queued,
.run-status.running {
  background: rgba(242, 184, 75, 0.16);
  color: #ffd78a;
}

.run-status.completed {
  background: rgba(88, 211, 154, 0.16);
  color: #9de7be;
}

.run-status.failed {
  background: rgba(255, 154, 154, 0.16);
  color: var(--danger);
}

.work-scroll {
  height: calc(100vh - 65px);
  min-height: 0;
  padding: 14px;
  display: flex;
  flex-direction: column;
  gap: 14px;
  overflow: auto;
}

.picker-title span {
  font-weight: 700;
  font-size: 13px;
}

.mono,
code {
  font-family: "JetBrains Mono", "Consolas", monospace;
}

.rules-box,
.work-records-section,
.results-section {
  min-height: 0;
  display: grid;
  grid-template-rows: auto auto minmax(0, 1fr);
  gap: 10px;
  border: 1px solid rgba(118, 163, 221, 0.24);
  border-radius: 8px;
  padding: 10px 12px;
  background: rgba(21, 32, 47, 0.88);
}

.work-records-section {
  flex: 0 0 auto;
  grid-template-rows: auto minmax(0, 1fr);
}

.work-record-list {
  display: grid;
  gap: 8px;
  max-height: 260px;
  overflow: auto;
}

.work-record-item {
  padding: 9px 10px;
  border-radius: 8px;
  border: 1px solid rgba(118, 163, 221, 0.14);
  background: rgba(8, 18, 30, 0.52);
}

.work-record-item header {
  display: flex;
  justify-content: space-between;
  gap: 8px;
  color: var(--text-dim);
  font-size: 11px;
}

.work-record-item > strong,
.work-record-item > small {
  display: block;
  margin-top: 7px;
}

.work-record-item > p {
  margin: 6px 0 0;
  color: var(--text-dim);
  font-size: 12px;
  line-height: 1.45;
}

.work-record-item > .work-record-error {
  color: var(--danger);
}

.rules-box h3,
.rules-box p {
  margin: 0;
}

.rules-box h3 {
  font-size: 13px;
}

.section-title {
  display: flex;
  justify-content: space-between;
  gap: 10px;
}

.rules-box p {
  color: var(--text-dim);
  font-size: 12px;
  line-height: 1.5;
}

.path-grid {
  display: grid;
  grid-template-columns: 54px minmax(0, 1fr);
  gap: 6px 8px;
  color: var(--text-dim);
  font-size: 12px;
}

.path-grid code {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--text-main);
}

.row-actions {
  flex-wrap: wrap;
}

.results-section .picker-title,
.picker-title {
  justify-content: space-between;
}

.result-list {
  min-height: 0;
  display: grid;
  align-content: start;
  gap: 8px;
  overflow: auto;
}

.result-item {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) auto;
  gap: 8px;
  align-items: start;
  padding: 8px;
  border: 1px solid rgba(126, 149, 181, 0.22);
  border-radius: 8px;
  background: rgba(10, 18, 28, 0.46);
}

.result-main {
  display: grid;
  gap: 3px;
  min-width: 0;
}

.result-main strong {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 13px;
}

.result-main em {
  color: var(--text-dim);
  font-size: 12px;
  font-style: normal;
  line-height: 1.4;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.primary-button,
.secondary-button,
.icon-button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 7px;
  border: 1px solid transparent;
  border-radius: 8px;
  cursor: pointer;
  font-weight: 700;
}

.primary-button {
  height: 38px;
  padding: 0 13px;
  border-color: rgba(72, 190, 213, 0.48);
  background: linear-gradient(140deg, rgba(37, 156, 178, 0.96), rgba(65, 196, 143, 0.86));
  color: #ffffff;
}

.full-button {
  width: 100%;
}

.secondary-button {
  height: 38px;
  padding: 0 13px;
  border-color: var(--line);
  background: rgba(14, 26, 44, 0.9);
  color: var(--text-soft);
}

.compact-button {
  height: 32px;
  padding: 0 10px;
  font-size: 12px;
}

.hidden-file-input {
  display: none;
}

.icon-button {
  width: 36px;
  height: 36px;
  border-color: var(--line);
  background: rgba(14, 26, 44, 0.9);
  color: #d7ecff;
}

.icon-button.mini {
  width: 30px;
  height: 30px;
}

button:disabled,
textarea:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.empty-box {
  margin: 14px;
  padding: 18px;
  border-radius: 8px;
  border: 1px dashed rgba(126, 149, 181, 0.28);
  background: rgba(12, 20, 30, 0.72);
  color: var(--text-dim);
  text-align: center;
}

.empty-box.compact {
  margin: 0;
  padding: 10px;
}

@media (max-width: 1000px) {
  .back-to-floor .back-label {
    display: none;
  }
  .back-to-floor {
    width: 36px;
    padding: 0;
    justify-content: center;
  }
}

@media (max-width: 1180px) {
  .agent-workbench {
    grid-template-columns: 260px minmax(0, 1fr);
    grid-template-rows: minmax(0, 1fr) 360px;
  }

  .work-panel {
    grid-column: 1 / -1;
    border-left: 0;
    border-top: 1px solid var(--line);
  }

  .work-scroll {
    height: calc(360px - 65px);
    display: grid;
    grid-template-columns: minmax(0, 0.9fr) minmax(0, 1.1fr);
    align-items: start;
  }

  .rules-box,
  .results-section {
    min-height: 0;
  }
}

@media (max-width: 820px) {
  .agent-workbench {
    height: 100vh;
    min-height: 0;
    display: grid;
    grid-template-columns: 1fr;
    grid-template-rows: 220px minmax(0, 1fr) 300px;
    overflow: hidden;
  }

  .chat-header {
    flex-wrap: wrap;
    min-height: 112px;
  }

  .conversation-tools {
    width: 100%;
    max-width: none;
    min-width: 0;
  }

  .agent-list {
    height: calc(220px - 126px);
    max-height: none;
  }

  .work-scroll {
    height: calc(300px - 65px);
    display: grid;
    grid-template-columns: 1fr;
    overflow: auto;
  }
}

@import "../../styles/command/pages/workbench.less";

.bound-cli {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 2px 8px;
  border-radius: 999px;
  border: 1px solid rgba(147, 189, 238, 0.28);
  color: rgba(206, 228, 250, 0.86);
  font-size: 11px;
  letter-spacing: 0.04em;
}

.composer-workspace {
  max-width: 46ch;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: rgba(170, 196, 220, 0.6);
  font-size: 11px;
}

/* ---- Light command theme (unify with the workbench floor / settings) ---- */
.role-conversation-workbench {
  --bg-main: transparent;
  --bg-panel: rgba(247, 249, 250, 0.9);
  --bg-soft: rgba(236, 241, 243, 0.94);
  --line: rgba(150, 120, 60, 0.32);
  --line-strong: rgba(60, 110, 180, 0.45);
  --text-main: #222a2e;
  --text-soft: #52606a;
  --text-dim: #6f7b85;
  --accent: #2f7a9c;
  --accent-2: #2f8a64;
  --danger: #a8323d;
  background: transparent;
  border-color: var(--line);
  color: var(--text-main);
}

.role-conversation-workbench .chat-panel,
.role-conversation-workbench .work-panel,
.role-conversation-workbench .panel-header,
.role-conversation-workbench .chat-header,
.role-conversation-workbench .message-list,
.role-conversation-workbench .composer {
  background: rgba(247, 249, 250, 0.88);
}

.role-conversation-workbench .conversation-select,
.role-conversation-workbench .message-input,
.role-conversation-workbench .field,
.role-conversation-workbench .task-module-select,
.role-conversation-workbench .sidebar-search {
  background: #f7fafd;
  color: #1f2a33;
  border-color: rgba(60, 110, 180, 0.28);
}

.role-conversation-workbench .message-bubble {
  background: rgba(255, 255, 255, 0.74);
  border-color: rgba(150, 120, 60, 0.28);
  color: #1f2a33;
}

.role-conversation-workbench .message-row.user .message-bubble {
  background: rgba(214, 232, 240, 0.86);
}

.role-conversation-workbench .message-bubble pre {
  color: #1f2a33;
}

.role-conversation-workbench .secondary-button,
.role-conversation-workbench .icon-button,
.role-conversation-workbench .empty-box,
.role-conversation-workbench .work-record-item,
.role-conversation-workbench .import-panel,
.role-conversation-workbench .inspector-tabs button {
  background: rgba(255, 255, 255, 0.55);
  color: #222a2e;
  border-color: rgba(150, 120, 60, 0.3);
}

.role-conversation-workbench .primary-button {
  color: #072132;
  background: linear-gradient(135deg, rgba(105, 231, 246, 0.9), rgba(109, 193, 255, 0.86));
}

.role-conversation-workbench .primary-button:disabled,
.role-conversation-workbench .secondary-button:disabled {
  opacity: 0.5;
}

.view-toggle {
  display: inline-grid;
  grid-template-columns: repeat(2, max-content);
  gap: 2px;
  padding: 3px;
  border: 1px solid rgba(150, 120, 60, 0.3);
  border-radius: 8px;
  background: rgba(255, 255, 255, 0.55);
}

.view-toggle button {
  height: 26px;
  padding: 0 9px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: #5b6b76;
  font: 700 11px/1 ui-monospace, Consolas, monospace;
  cursor: pointer;
}

.view-toggle button.active {
  background: rgba(105, 231, 246, 0.35);
  color: #12384a;
}

.terminal-view {
  flex: 1 1 auto;
  min-height: 0;
  display: flex;
  padding: 14px 18px 18px;
}

.terminal-view .cli-terminal {
  flex: 1 1 auto;
}
</style>
