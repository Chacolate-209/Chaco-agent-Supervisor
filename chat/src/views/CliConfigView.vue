<template>
  <div class="cli-config-page" :class="{ embedded }">
    <header v-if="!embedded" class="page-header">
      <div>
        <h1>CLI 智能体</h1>
        <p>导入本机可恢复会话的智能体 CLI；后台使用结构化协议，进入会话时切换为原生 TUI。</p>
      </div>
      <div class="header-actions">
        <button class="ghost-button" type="button" :disabled="loading" @click="reload">刷新</button>
        <button class="ghost-button" type="button" :disabled="modelsLoading" @click="refreshModels">
          {{ modelsLoading ? '同步中…' : '刷新模型目录' }}
        </button>
        <button class="primary-button" type="button" :disabled="importing" @click="oneClickImport">
          {{ importing ? '导入中…' : '一键导入本机目录' }}
        </button>
      </div>
    </header>
    <div v-else class="embed-actions">
      <button class="ghost-button" type="button" :disabled="loading" @click="reload">刷新</button>
      <button class="ghost-button" type="button" :disabled="modelsLoading" @click="refreshModels">
        {{ modelsLoading ? '同步中…' : '刷新模型目录' }}
      </button>
      <button class="primary-button" type="button" :disabled="importing" @click="oneClickImport">
        {{ importing ? '导入中…' : '一键导入本机目录' }}
      </button>
    </div>

    <p v-if="notice" class="notice">{{ notice }}</p>
    <p v-if="error" class="error">{{ error }}</p>

    <section class="cli-grid">
      <article v-for="item in providerList" :key="item.id" class="cli-card">
        <div class="cli-card-head">
          <CliBrandIcon :provider="item.id" size="lg" />
          <div>
            <h2>{{ item.label }}</h2>
            <p>
              {{ item.available
                ? (item.binarySource === 'desktop_bundle' ? '已发现桌面版内置 CLI' : '已发现本机 CLI')
                : '未发现本机 CLI' }}
              ·
              {{ item.enabled ? '允许系统调用' : '禁止调用' }}
            </p>
          </div>
        </div>
        <p class="path">主目录：{{ item.homeDir || '未登记' }}</p>
        <p class="path">命令：{{ item.binaryPath || item.commandTemplate || '-' }}</p>
        <section v-if="!item.available && item.install" class="quick-install-panel">
          <div class="quick-install-title">
            <strong>快速安装</strong>
            <span>{{ installMethodLabel(item.install.method) }}</span>
          </div>
          <p v-if="item.install.requirements?.length" class="install-requirements">
            需要：{{ item.install.requirements.join(' · ') }}
          </p>
          <code v-if="item.install.command_preview" class="install-command">{{ item.install.command_preview }}</code>
          <p class="install-after">{{ item.install.after_install }}</p>
          <div class="install-actions">
            <button
              v-if="item.install.direct_install"
              class="primary-button compact"
              type="button"
              :disabled="installBusy(item.id)"
              @click="confirmInstall(item)"
            >
              {{ installBusy(item.id) ? '安装中…' : '一键安装' }}
            </button>
            <button
              v-if="item.install.official_url"
              class="ghost-button compact"
              type="button"
              @click="openOfficial(item.install.official_url)"
            >
              {{ item.install.direct_install ? '官方说明' : '打开下载页' }}
            </button>
          </div>
          <p v-if="installJobs[item.id]?.message" class="install-status" :class="installJobs[item.id]?.status">
            {{ installJobs[item.id].message }}
          </p>
          <details v-if="installJobs[item.id]?.output" class="install-log">
            <summary>安装日志</summary>
            <pre>{{ installJobs[item.id].output }}</pre>
          </details>
        </section>
        <div class="model-control">
          <div class="model-label-row">
            <label :for="`cli-model-${item.id}`">执行模型</label>
            <span v-if="item.catalog.source" class="model-source">{{ item.catalog.source }}</span>
          </div>
          <select
            v-if="!item.catalog.profile_managed"
            :id="`cli-model-${item.id}`"
            v-model="selectedModels[item.id]"
            :disabled="modelsLoading"
            @change="onModelSelect(item)"
          >
            <option value="">{{ inheritedModelLabel(item) }}</option>
            <option v-for="model in modelOptions(item)" :key="model.value" :value="model.value">
              {{ model.label }}
            </option>
            <option v-if="!(item.catalog.alias_mode && item.catalog.third_party)" value="__custom__">自定义模型标识…</option>
          </select>
          <div v-if="selectedModels[item.id] === '__custom__'" class="custom-model-row">
            <input
              v-model.trim="customModels[item.id]"
              class="field"
              type="text"
              placeholder="输入 CLI 接受的模型名称"
              @keyup.enter="saveCustomModel(item)"
            />
            <button
              class="ghost-button"
              type="button"
              :disabled="!customModels[item.id]"
              @click="saveCustomModel(item)"
            >
              应用
            </button>
          </div>
          <p v-if="item.catalog.profile_managed" class="model-hint">
            模型由 DeepSeek Harness 的 headless profile 管理；Chaco 只负责调度与会话续接。
          </p>
          <p v-else-if="item.catalog.alias_mode && item.catalog.third_party" class="model-hint">
            这里保存 Claude 别名；CC Switch 继续负责把别名映射到第三方模型。
          </p>
          <p v-else-if="item.catalog.warning" class="model-warning">{{ item.catalog.warning }}</p>
        </div>
        <p v-if="item.id === 'deepseek_harness'" class="model-hint">
          无人值守采用 workspace-write：工作区内可写和运行 Shell；越界升级没有审批通道时自动拒绝。
        </p>
        <div class="role-control">
          <div class="role-label-row">
            <span>调度定位</span>
            <span>按实际接入模型设置</span>
          </div>
          <div class="role-tags">
            <span v-for="tag in item.roleTags" :key="tag" class="role-tag selected">{{ tag }}</span>
            <span v-if="!item.roleTags.length" class="role-empty">未设置</span>
            <details class="role-tag-picker">
              <summary>＋ 标签</summary>
              <div class="role-tag-menu">
                <button
                  v-for="tag in roleTagOptions"
                  :key="tag"
                  type="button"
                  class="role-tag option"
                  :class="{ active: item.roleTags.includes(tag) }"
                  :disabled="item.roleTags.length >= 6 && !item.roleTags.includes(tag)"
                  @click.prevent="toggleRoleTag(item, tag)"
                >
                  {{ tag }}
                </button>
              </div>
            </details>
          </div>
        </div>
        <details class="work-profile" open>
          <summary>工作画像（给调度看的用户视角）</summary>
          <p class="work-profile-hint">
            这里写“这个 CLI 实际适合做什么”。保存后会自动标记为已确认，参与自动选型。
          </p>
          <label class="work-field">
            <span>适合做什么</span>
            <textarea
              v-model="item.profile.suitable_for"
              rows="2"
              class="field"
              placeholder="例如：仓库内代码实现、重构、调试；也能写技术文档"
            ></textarea>
          </label>
          <label class="work-field">
            <span>不适合做什么</span>
            <textarea
              v-model="item.profile.not_suitable_for"
              rows="2"
              class="field"
              placeholder="例如：纯设计稿、长视频剪辑、需要人工审批的系统操作"
            ></textarea>
          </label>
          <div class="cap-editor">
            <div class="cap-editor-head">
              <span>能力项</span>
              <button class="ghost-button compact" type="button" @click="addCapability(item)">+ 添加</button>
            </div>
            <div v-if="!(item.profile.capabilities || []).length" class="cap-empty">暂无，可留空</div>
            <div v-for="(cap, idx) in item.profile.capabilities || []" :key="cap.id || idx" class="cap-row">
              <input v-model="cap.name" class="field cap-name" placeholder="能力名" />
              <input v-model="cap.description" class="field cap-desc" placeholder="一句描述（会进入调度 brief）" />
              <button class="ghost-button compact" type="button" @click="removeCapability(item, idx)">移除</button>
            </div>
          </div>
          <div class="work-profile-actions">
            <button
              class="primary-button compact"
              type="button"
              :disabled="profileSaving[item.id]"
              @click="saveWorkProfile(item)"
            >
              {{ profileSaving[item.id] ? '保存中…' : '保存工作画像' }}
            </button>
            <span v-if="item.profile.draft_status === 'confirmed'" class="profile-status ok">已确认，参与自动选型</span>
            <span v-else class="profile-status">未确认，自动选型不会使用</span>
          </div>
        </details>
        <details class="advanced-config">
          <summary>高级命令配置</summary>
          <div class="advanced-grid">
            <label>
              <span>超时（秒）</span>
              <input v-model.number="item.raw.timeoutSec" class="field" type="number" min="1" />
            </label>
            <label>
              <span>工作目录</span>
              <input v-model.trim="item.raw.workdir" class="field" type="text" placeholder="PROJECT" />
            </label>
            <label>
              <span>输出协议</span>
              <input v-model.trim="item.raw.output" class="field" type="text" placeholder="jsonl" />
            </label>
            <label>
              <span>可执行文件</span>
              <input v-model.trim="item.raw.binaryPath" class="field" type="text" placeholder="留空则从 PATH 探测" />
            </label>
            <label class="wide">
              <span>后台新建命令</span>
              <input v-model.trim="item.raw.commandTemplate" class="field" type="text" />
            </label>
            <label class="wide">
              <span>后台续接命令</span>
              <input v-model.trim="item.raw.resumeCommandTemplate" class="field" type="text" />
            </label>
            <label class="wide">
              <span>原生 TUI 命令</span>
              <input v-model.trim="item.raw.interactiveCommandTemplate" class="field" type="text" />
            </label>
            <label class="wide">
              <span>继承环境变量（逗号分隔）</span>
              <input
                class="field"
                type="text"
                :value="formatList(item.raw.envFrom)"
                @change="updateListField(item, 'envFrom', $event.target.value)"
              />
            </label>
            <label class="wide">
              <span>必需环境变量（逗号分隔）</span>
              <input
                class="field"
                type="text"
                :value="formatList(item.raw.requiredEnv)"
                @change="updateListField(item, 'requiredEnv', $event.target.value)"
              />
            </label>
          </div>
          <div class="advanced-actions">
            <button class="ghost-button" type="button" @click="saveOne(item)">保存高级配置</button>
          </div>
        </details>
        <div class="row-actions">
          <label class="toggle">
            <input v-model="item.enabled" type="checkbox" @change="saveOne(item)" />
            允许系统调用
          </label>
          <button class="ghost-button" type="button" @click="pickHome(item)">选择目录</button>
        </div>
      </article>
    </section>

    <section class="manual-card">
      <h2>手动注册</h2>
      <p>如果 CLI 不在默认用户目录，选择它的实际配置文件夹。</p>
      <div class="manual-row">
        <select v-model="manualProvider">
          <option v-for="item in providerList" :key="item.id" :value="item.id">{{ item.label }}</option>
        </select>
        <input v-model.trim="manualHome" class="field" placeholder="例如 /home/you/.codex" />
        <button class="ghost-button" type="button" @click="pickManualHome">浏览</button>
        <input v-model.trim="manualBinary" class="field" placeholder="可执行文件路径（不在 PATH 时填写）" />
        <button class="ghost-button" type="button" @click="pickManualBinary">选择程序</button>
        <button class="primary-button" type="button" :disabled="!manualHome || registering" @click="registerManual">
          {{ registering ? '登记中…' : '登记' }}
        </button>
      </div>
    </section>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { message, Modal } from 'ant-design-vue'
import {
  getCliProviderInstall,
  importCliProviders,
  installCliProvider,
  listCliProviderModels,
  listCliProviders,
  registerCliProvider,
  saveCliProviders
} from '@/api/agent'
import CliBrandIcon from '@/components/cli/CliBrandIcon.vue'

defineProps({
  embedded: { type: Boolean, default: false }
})

const labels = {
  codex: 'Codex',
  claude: 'Claude',
  opencode: 'OpenCode',
  antigravity: 'Antigravity',
  deepseek_harness: 'DeepSeek Harness',
  qwen: 'Qwen Code',
  hermes: 'Hermes'
}

const roleTagOptions = [
  '主力执行',
  '简单任务',
  '快速',
  '低成本',
  '深度推理',
  '代码实现',
  '代码审查',
  '文档写作',
  '表格演示',
  '资料检索',
  '创意设计',
  '长任务'
]

const loading = ref(false)
const modelsLoading = ref(false)
const importing = ref(false)
const registering = ref(false)
const error = ref('')
const notice = ref('')
const providers = ref({})
const installs = ref({})
const installOptions = ref({})
const installJobs = ref({})
const modelCatalogs = ref({})
const selectedModels = ref({})
const customModels = ref({})
const manualProvider = ref('codex')
const manualHome = ref('')
const manualBinary = ref('')
const installPollTimers = new Map()
const providerKeys = ['codex', 'claude', 'opencode', 'antigravity', 'deepseek_harness', 'qwen', 'hermes']
const workProfiles = ref({})
const profileSaving = ref({})

const emptyWorkProfile = (id, title) => ({
  id: `cli.${id}.local`,
  kind: 'cli_agent',
  title,
  ref: { backend: 'delegate_agent', target: id, resource_id: id },
  enabled: true,
  suitable_for: '',
  not_suitable_for: '',
  capabilities: [],
  tags: [],
  draft_status: 'draft'
})

const loadWorkProfiles = async () => {
  const map = {}
  try {
    const response = await fetch('/api/capability-registry/entries')
    if (response.ok) {
      const data = await response.json()
      for (const entry of data?.entries || []) {
        const target = String(entry?.ref?.target || '').trim()
        if (entry?.kind === 'cli_agent' && target) {
          map[target] = entry
        }
      }
    }
  } catch (_error) {
    // Keep the card usable even when the registry endpoint is unavailable.
  }
  for (const id of providerKeys) {
    map[id] = { ...emptyWorkProfile(id, labels[id] || id), ...(map[id] || {}) }
  }
  workProfiles.value = map
}

const canSelectDir = computed(() => Boolean(window.electronAPI?.dialog))

const providerList = computed(() => {
  return providerKeys.map((id) => {
    const cfg = providers.value[id] || {}
    const inst = installs.value[id] || {}
    return {
      id,
      label: labels[id] || id,
      enabled: cfg.enabled !== false,
      detected: Boolean(inst.detected),
      // A remembered path is not proof that the CLI still exists.  The
      // backend validates configured paths and reports them through `inst`.
      available: Boolean(inst.callable || inst.binary_available),
      homeDir: cfg.homeDir || inst.home_dir || '',
      sessionsDir: inst.sessions_dir || '',
      binaryPath: inst.binary_path || cfg.binaryPath || '',
      binarySource: inst.binary_source || '',
      commandTemplate: cfg.commandTemplate || '',
      model: selectedModels.value[id] ?? cfg.model ?? '',
      roleTags: Array.isArray(cfg.roleTags) ? cfg.roleTags.slice(0, 6) : [],
      profile: workProfiles.value[id] || emptyWorkProfile(id, labels[id] || id),
      catalog: modelCatalogs.value[id] || {},
      install: installOptions.value[id] || null,
      raw: cfg
    }
  })
})

const reload = async () => {
  loading.value = true
  error.value = ''
  try {
    const data = await listCliProviders()
    providers.value = data?.providers || {}
    installs.value = data?.installs || {}
    installOptions.value = data?.install_options || {}
    Object.entries(providers.value).forEach(([id, cfg]) => {
      selectedModels.value[id] = String(cfg?.model || '')
    })
    await loadWorkProfiles()
    await loadModels(false)
  } catch (err) {
    error.value = err?.response?.data?.message || '加载 CLI 配置失败'
  } finally {
    loading.value = false
  }
}

const loadModels = async (refresh = false) => {
  modelsLoading.value = true
  try {
    const data = await listCliProviderModels(refresh)
    modelCatalogs.value = data?.catalogs || {}
    const claudeCatalog = modelCatalogs.value.claude || {}
    if (claudeCatalog.alias_mode && claudeCatalog.third_party) {
      const allowed = new Set((claudeCatalog.items || []).map(item => String(item?.value || '')))
      const configured = String(providers.value.claude?.model || '').trim()
      if (configured && !allowed.has(configured)) selectedModels.value.claude = ''
    }
  } catch (err) {
    message.error(err?.response?.data?.message || '加载模型目录失败')
  } finally {
    modelsLoading.value = false
  }
}

const refreshModels = async () => {
  await loadModels(true)
  message.success('模型目录已刷新')
}

const installMethodLabel = (method) => ({
  npm: 'npm',
  winget_or_npm: 'WinGet / npm',
  official_script: '官方脚本',
  official_download: '官方下载',
  bundled_or_manual: '桌面版 / 手动'
}[method] || '手动安装')

const installBusy = (provider) => ['queued', 'running'].includes(String(installJobs.value[provider]?.status || ''))

const openOfficial = async (url) => {
  const target = String(url || '').trim()
  if (!target.startsWith('https://')) return
  if (window.electronAPI?.openExternal) {
    const result = await window.electronAPI.openExternal(target)
    if (result?.ok === false) message.error(result.error || '无法打开官方页面')
    return
  }
  window.open(target, '_blank', 'noopener,noreferrer')
}

const updateInstallJob = (provider, job) => {
  installJobs.value = {
    ...installJobs.value,
    [provider]: { ...(installJobs.value[provider] || {}), ...(job || {}) }
  }
}

const scheduleInstallPoll = (provider, jobId) => {
  const previous = installPollTimers.get(provider)
  if (previous) window.clearTimeout(previous)
  const timer = window.setTimeout(() => pollInstall(provider, jobId), 1400)
  installPollTimers.set(provider, timer)
}

const pollInstall = async (provider, jobId) => {
  try {
    const data = await getCliProviderInstall(jobId)
    const job = data?.job || {}
    updateInstallJob(provider, job)
    if (['queued', 'running'].includes(job.status)) {
      scheduleInstallPoll(provider, jobId)
      return
    }
    installPollTimers.delete(provider)
    if (job.status === 'completed') {
      message.success('CLI 安装完成并已登记')
      await reload()
    } else {
      message.error(job.message || 'CLI 安装失败')
    }
  } catch (err) {
    installPollTimers.delete(provider)
    updateInstallJob(provider, {
      status: 'failed',
      message: err?.response?.data?.message || '无法读取安装进度'
    })
  }
}

const startInstall = async (item) => {
  try {
    const data = await installCliProvider(item.id)
    const job = data?.job || {}
    updateInstallJob(item.id, job)
    if (job.job_id) scheduleInstallPoll(item.id, job.job_id)
  } catch (err) {
    const text = err?.response?.data?.message || '无法启动安装'
    updateInstallJob(item.id, { status: 'failed', message: text })
    message.error(text)
  }
}

const confirmInstall = (item) => {
  Modal.confirm({
    title: `安装 ${item.label}`,
    content: `Chaco 将在本机运行固定的官方安装流程：${item.install?.command_preview || item.label}。安装后仍需由你在 CLI 内完成登录。`,
    okText: '开始安装',
    cancelText: '取消',
    onOk: () => startInstall(item)
  })
}

const modelOptions = (item) => {
  const options = Array.isArray(item.catalog?.items) ? [...item.catalog.items] : []
  const current = String(item.raw?.model || '').trim()
  if (current && !(item.catalog?.alias_mode && item.catalog?.third_party) && !options.some(model => model?.value === current)) {
    options.unshift({ value: current, label: current })
  }
  return options.filter(model => model?.value)
}

const inheritedModelLabel = (item) => {
  const mapped = String(item.catalog?.inherited_model_label || '').trim()
  if (mapped) return `跟随 CLI / CC Switch（当前 ${mapped}）`
  const inherited = String(item.catalog?.inherited_model || '').trim()
  return inherited ? `跟随 CLI / CC Switch（当前 ${inherited}）` : '跟随 CLI 默认设置'
}

const onModelSelect = async (item) => {
  if (selectedModels.value[item.id] === '__custom__') {
    customModels.value[item.id] = String(item.raw?.model || '')
    return
  }
  await saveOne(item)
}

const saveCustomModel = async (item) => {
  const value = String(customModels.value[item.id] || '').trim()
  if (!value) return
  selectedModels.value[item.id] = value
  await saveOne(item, value)
}

const toggleRoleTag = async (item, tag) => {
  const current = Array.isArray(item.roleTags) ? [...item.roleTags] : []
  if (!current.includes(tag) && current.length >= 6) {
    message.info('每个 CLI 最多选择 6 个定位标签')
    return
  }
  const next = current.includes(tag)
    ? current.filter(value => value !== tag)
    : [...current, tag].slice(0, 6)
  const raw = { ...(providers.value[item.id] || item.raw || {}), roleTags: next }
  providers.value = { ...providers.value, [item.id]: raw }
  await saveOne({ ...item, raw, roleTags: next })
}

const formatList = (value) => Array.isArray(value) ? value.join(', ') : String(value || '')

const updateListField = (item, key, value) => {
  if (!item?.raw || !key) return
  item.raw[key] = String(value || '')
    .split(/[,，;；\n]+/)
    .map(entry => entry.trim())
    .filter(Boolean)
}

const oneClickImport = async () => {
  importing.value = true
  error.value = ''
  try {
    const data = await importCliProviders()
    providers.value = data?.providers || providers.value
    installs.value = data?.installs || installs.value
    const names = (data?.imported || []).join('、') || '无新发现'
    notice.value = `已导入：${names}`
    message.success(notice.value)
  } catch (err) {
    error.value = err?.response?.data?.message || '导入失败'
  } finally {
    importing.value = false
  }
}

const saveOne = async (item, modelOverride = undefined) => {
  try {
    const selectedModel = modelOverride === undefined
      ? String(selectedModels.value[item.id] || '')
      : String(modelOverride || '')
    const payload = {
      [item.id]: {
        ...(item.raw || {}),
        enabled: item.enabled,
        homeDir: item.homeDir,
        model: selectedModel === '__custom__' ? String(item.raw?.model || '') : selectedModel,
        roleTags: Array.isArray(item.roleTags) ? item.roleTags.slice(0, 6) : []
      }
    }
    const data = await saveCliProviders(payload)
    if (data?.providers) {
      providers.value = data.providers
      selectedModels.value[item.id] = String(data.providers?.[item.id]?.model || '')
    }
    message.success(`${item.label} 配置已保存`)
  } catch (err) {
    message.error(err?.response?.data?.message || '保存失败')
  }
}

const addCapability = (item) => {
  if (!Array.isArray(item.profile.capabilities)) {
    item.profile.capabilities = []
  }
  item.profile.capabilities.push({
    id: `cap-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
    name: '',
    description: '',
    enabled: true,
    source: 'manual'
  })
}

const removeCapability = (item, index) => {
  if (Array.isArray(item.profile.capabilities)) {
    item.profile.capabilities.splice(index, 1)
  }
}

const saveWorkProfile = async (item) => {
  const profile = item.profile
  profile.id = `cli.${item.id}.local`
  profile.kind = 'cli_agent'
  profile.title = item.label
  profile.ref = { backend: 'delegate_agent', target: item.id, resource_id: item.id }
  profile.enabled = item.enabled
  profile.draft_status = 'confirmed'
  profile.user_edited_fields = Array.from(new Set([
    ...(Array.isArray(profile.user_edited_fields) ? profile.user_edited_fields : []),
    'title',
    'suitable_for',
    'not_suitable_for',
    'capabilities',
    'draft_status',
    'enabled'
  ]))
  profile.capabilities = (profile.capabilities || [])
    .map((cap) => ({
      id: String(cap.id || '').trim(),
      name: String(cap.name || '').trim(),
      description: String(cap.description || '').trim(),
      enabled: cap.enabled !== false,
      source: 'manual'
    }))
    .filter((cap) => cap.name || cap.description)
    .map((cap) => ({ ...cap, id: cap.id || `cap-${Date.now()}-${Math.random().toString(36).slice(2, 6)}` }))
  profileSaving.value = { ...profileSaving.value, [item.id]: true }
  try {
    const response = await fetch(`/api/capability-registry/entries/${encodeURIComponent(profile.id)}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(profile)
    })
    const data = await response.json().catch(() => ({}))
    if (!response.ok) {
      throw new Error(data?.error || '保存工作画像失败')
    }
    if (data?.entry) {
      workProfiles.value = { ...workProfiles.value, [item.id]: data.entry }
    }
    message.success(`${item.label} 工作画像已保存`)
  } catch (err) {
    message.error(err?.message || '保存工作画像失败')
  } finally {
    profileSaving.value = { ...profileSaving.value, [item.id]: false }
  }
}

const pickDirectory = async () => {
  if (!canSelectDir.value) return ''
  try {
    if (window.electronAPI.dialog.selectDirectory) {
      return await window.electronAPI.dialog.selectDirectory({
        title: '选择 CLI 配置目录',
        buttonLabel: '使用这个目录'
      })
    }
    return await window.electronAPI.dialog.selectFile({
      title: '选择 CLI 配置目录中的任意文件'
    })
  } catch {
    return ''
  }
}

const pickHome = async (item) => {
  const selected = await pickDirectory()
  if (!selected) return
  const dir = String(selected).replace(/[/\\][^/\\]+$/, '')
  manualProvider.value = item.id
  manualHome.value = window.electronAPI.dialog.selectDirectory ? selected : dir
  await registerManual()
}

const pickManualHome = async () => {
  const selected = await pickDirectory()
  if (!selected) return
  manualHome.value = window.electronAPI.dialog.selectDirectory ? selected : selected
}

const pickManualBinary = async () => {
  if (!window.electronAPI?.dialog?.selectFile) return
  try {
    const selected = await window.electronAPI.dialog.selectFile({
      title: '选择 CLI 可执行文件'
    })
    if (selected) manualBinary.value = selected
  } catch {
    // Keep the typed path when the native picker is unavailable/cancelled.
  }
}

const registerManual = async () => {
  if (!manualHome.value) return
  registering.value = true
  error.value = ''
  try {
    const data = await registerCliProvider({
      provider: manualProvider.value,
      home_dir: manualHome.value,
      binary_path: manualBinary.value
    })
    providers.value = data?.providers || providers.value
    notice.value = `已登记 ${manualProvider.value}`
    message.success(notice.value)
  } catch (err) {
    error.value = err?.response?.data?.message || '登记失败'
  } finally {
    registering.value = false
  }
}

onMounted(reload)
onBeforeUnmount(() => {
  installPollTimers.forEach(timer => window.clearTimeout(timer))
  installPollTimers.clear()
})
</script>

<style scoped>
.cli-config-page {
  color: #e8f1fb;
  display: grid;
  gap: 16px;
}
.page-header,
.embed-actions {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  align-items: center;
}
.cli-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
  gap: 12px;
}
.cli-card,
.manual-card {
  border: 1px solid rgba(147, 189, 238, 0.18);
  border-radius: 16px;
  padding: 14px;
  background: rgba(255, 255, 255, 0.03);
}
.cli-card-head {
  display: flex;
  gap: 10px;
  align-items: center;
}
.path {
  font-size: 12px;
  color: rgba(198, 216, 239, 0.7);
  word-break: break-all;
}
.model-control {
  display: grid;
  gap: 7px;
  margin-top: 12px;
  padding-top: 12px;
  border-top: 1px solid rgba(147, 189, 238, 0.12);
}
.quick-install-panel {
  display: grid;
  gap: 8px;
  margin-top: 12px;
  padding: 11px;
  border: 1px solid rgba(242, 189, 92, 0.28);
  border-radius: 12px;
  background: linear-gradient(135deg, rgba(135, 91, 22, 0.13), rgba(25, 91, 110, 0.1));
}
.quick-install-title,
.install-actions {
  display: flex;
  align-items: center;
  gap: 8px;
}
.quick-install-title { justify-content: space-between; }
.quick-install-title span { color: #f2c879; font-size: 11px; }
.install-requirements,
.install-after,
.install-status { margin: 0; font-size: 11px; line-height: 1.5; color: rgba(211, 228, 244, 0.72); }
.install-command {
  display: block;
  padding: 7px 8px;
  overflow: auto;
  border-radius: 8px;
  background: rgba(3, 10, 19, 0.7);
  color: #b9dced;
  font-size: 10px;
  white-space: nowrap;
}
.primary-button.compact,
.ghost-button.compact { padding: 6px 10px; font-size: 11px; }
.install-status.completed { color: #9fe7c1; }
.install-status.failed { color: #ffb4b8; }
.install-log summary { cursor: pointer; color: rgba(205, 236, 241, 0.7); font-size: 11px; }
.install-log pre {
  max-height: 160px;
  margin: 7px 0 0;
  padding: 8px;
  overflow: auto;
  border-radius: 8px;
  background: rgba(2, 7, 14, 0.82);
  color: rgba(211, 228, 244, 0.78);
  font: 10px/1.45 ui-monospace, SFMono-Regular, Consolas, monospace;
  white-space: pre-wrap;
  word-break: break-word;
}
.model-label-row,
.custom-model-row {
  display: flex;
  gap: 8px;
  align-items: center;
}
.model-label-row {
  justify-content: space-between;
  font-size: 13px;
  font-weight: 700;
}
.model-source {
  color: rgba(159, 231, 193, 0.78);
  font-size: 11px;
  font-weight: 500;
}
.model-hint,
.model-warning {
  margin: 0;
  font-size: 12px;
  line-height: 1.5;
}
.model-hint { color: rgba(159, 231, 193, 0.82); }
.model-warning { color: #f2c879; }
.role-control {
  display: grid;
  gap: 7px;
  margin-top: 10px;
}
.role-label-row {
  display: flex;
  justify-content: space-between;
  gap: 8px;
  color: rgba(198, 216, 239, 0.68);
  font-size: 11px;
}
.role-label-row > :first-child {
  color: #e8f1fb;
  font-size: 13px;
  font-weight: 700;
}
.role-tags {
  display: flex;
  gap: 6px;
  align-items: center;
  flex-wrap: wrap;
  min-height: 25px;
}
.role-tag,
.role-tag-picker summary {
  border: 1px solid rgba(102, 207, 211, 0.28);
  border-radius: 999px;
  padding: 3px 8px;
  color: rgba(205, 236, 241, 0.86);
  background: rgba(30, 111, 121, 0.12);
  font-size: 11px;
  line-height: 1.35;
}
.role-tag.selected {
  border-color: rgba(92, 224, 199, 0.44);
  color: #aef1df;
}
.role-empty {
  color: rgba(198, 216, 239, 0.46);
  font-size: 11px;
}
.role-tag-picker {
  position: relative;
}
.role-tag-picker summary {
  list-style: none;
  cursor: pointer;
  user-select: none;
}
.role-tag-picker summary::-webkit-details-marker { display: none; }
.role-tag-menu {
  position: absolute;
  z-index: 10;
  top: calc(100% + 7px);
  right: 0;
  width: 230px;
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  padding: 10px;
  border: 1px solid rgba(102, 207, 211, 0.3);
  border-radius: 12px;
  background: rgba(5, 14, 28, 0.98);
  box-shadow: 0 16px 36px rgba(0, 0, 0, 0.36);
}
.role-tag.option {
  cursor: pointer;
}
.role-tag.option.active {
  border-color: #f2bd5c;
  color: #ffd98d;
  background: rgba(184, 126, 24, 0.16);
}
.role-tag.option:disabled {
  cursor: not-allowed;
  opacity: 0.34;
}
.advanced-config {
  margin-top: 12px;
  border: 1px solid rgba(102, 207, 211, 0.2);
  border-radius: 12px;
  background: rgba(5, 14, 28, 0.34);
}
.advanced-config > summary {
  padding: 10px 12px;
  cursor: pointer;
  color: rgba(205, 236, 241, 0.82);
  font-size: 12px;
  font-weight: 700;
}
.advanced-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
  padding: 2px 12px 12px;
}
.advanced-grid label { display: grid; gap: 5px; min-width: 0; font-size: 11px; color: rgba(205, 226, 238, 0.68); }
.advanced-grid label.wide { grid-column: 1 / -1; }
.advanced-grid .field { min-width: 0; width: 100%; box-sizing: border-box; }
.advanced-actions { display: flex; justify-content: flex-end; padding: 0 12px 12px; }
.row-actions,
.manual-row {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  align-items: center;
  margin-top: 10px;
}
.field,
select {
  min-width: 220px;
  flex: 1;
  border-radius: 10px;
  border: 1px solid rgba(147, 189, 238, 0.22);
  background: rgba(5, 14, 28, 0.9);
  color: inherit;
  padding: 8px 10px;
}
.primary-button,
.ghost-button {
  border: none;
  border-radius: 999px;
  padding: 8px 12px;
  cursor: pointer;
  font-weight: 700;
}
.primary-button {
  background: linear-gradient(135deg, #2f7fd4, #1f5fa8);
  color: #fff;
}
.ghost-button {
  background: rgba(255, 255, 255, 0.08);
  color: #dcecff;
}
.notice { color: #9fe7c1; }
.error { color: #ffb4b8; }
.toggle {
  display: inline-flex;
  gap: 6px;
  align-items: center;
}

/* ---- Light command theme -------------------------------------------------
   The settings console (and the rest of the app) uses the light "command
   metal" surface; this view's original palette assumed a dark page, which
   made its cards and text unreadable when embedded there. */
.cli-config-page { color: var(--command-ink, #162b4f); }
.cli-card,
.manual-card {
  border-color: rgba(var(--command-gold-rgb, 180, 150, 90), 0.34);
  background: rgba(255, 255, 255, 0.46);
  box-shadow: 0 6px 16px rgba(18, 36, 72, 0.08);
}
.path { color: var(--command-ink-soft, rgba(24, 43, 78, 0.72)); }
.model-control { border-top-color: rgba(var(--command-blue-rgb, 60, 110, 180), 0.18); }
.model-label-row { color: var(--command-ink, #162b4f); }
.model-source,
.model-hint { color: #2f7a57; }
.model-warning { color: #9a6a12; }
.quick-install-panel {
  border-color: rgba(180, 140, 60, 0.4);
  background: rgba(255, 248, 228, 0.72);
}
.quick-install-title span { color: #9a6a12; }
.install-requirements,
.install-after,
.install-status { color: var(--command-ink-soft, rgba(24, 43, 78, 0.74)); }
.install-command {
  background: rgba(238, 242, 247, 0.92);
  color: #26405f;
}
.install-log summary { color: var(--command-ink-soft, rgba(24, 43, 78, 0.74)); }
.install-log pre {
  background: rgba(238, 242, 247, 0.92);
  color: #26405f;
}
.role-label-row { color: var(--command-ink-soft, rgba(24, 43, 78, 0.7)); }
.role-label-row > :first-child { color: var(--command-ink, #162b4f); }
.role-tag,
.role-tag-picker summary {
  border-color: rgba(60, 120, 170, 0.34);
  color: #26405f;
  background: rgba(214, 228, 242, 0.7);
}
.role-tag.selected {
  border-color: rgba(40, 140, 110, 0.5);
  color: #1f6f56;
}
.role-empty { color: rgba(24, 43, 78, 0.5); }
.role-tag-menu {
  border-color: rgba(60, 120, 170, 0.3);
  background: #f4f7fb;
  box-shadow: 0 16px 36px rgba(18, 36, 72, 0.18);
}
.role-tag.option.active {
  border-color: #c58f2a;
  color: #7a530c;
  background: rgba(214, 178, 92, 0.2);
}
.advanced-config {
  border-color: rgba(60, 120, 170, 0.24);
  background: rgba(255, 255, 255, 0.38);
}
.advanced-config > summary { color: var(--command-ink, #162b4f); }
.advanced-grid label { color: var(--command-ink-soft, rgba(24, 43, 78, 0.72)); }
.field,
select {
  border-color: rgba(60, 120, 170, 0.28);
  background: #f7fafd;
  color: #162b4f;
}
.ghost-button {
  border: 1px solid rgba(60, 120, 170, 0.28);
  background: rgba(255, 255, 255, 0.62);
  color: #26405f;
}
.primary-button {
  color: #072132;
  background: linear-gradient(135deg, rgba(105, 231, 246, 0.9), rgba(109, 193, 255, 0.86));
}
.notice { color: #1f6f56; }
.error { color: #a8323d; }
.work-profile {
  margin-top: 12px;
  padding: 10px 12px;
  border: 1px solid rgba(60, 120, 170, 0.18);
  border-radius: 10px;
  background: rgba(255, 255, 255, 0.38);
}
.work-profile > summary {
  cursor: pointer;
  font-weight: 700;
  color: #162b4f;
}
.work-profile-hint {
  margin: 6px 0 0;
  font-size: 11px;
  color: rgba(24, 43, 78, 0.62);
}
.work-field {
  display: flex;
  flex-direction: column;
  gap: 4px;
  margin-top: 8px;
  font-size: 12px;
  color: #26405f;
}
.work-field textarea {
  width: 100%;
  resize: vertical;
  min-height: 48px;
}
.cap-editor {
  margin-top: 10px;
}
.cap-editor-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 12px;
  font-weight: 700;
  color: #26405f;
}
.cap-empty {
  margin-top: 4px;
  font-size: 11px;
  color: rgba(24, 43, 78, 0.5);
}
.cap-row {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-top: 6px;
}
.cap-name {
  flex: 0 0 112px;
  width: 112px;
}
.cap-desc {
  flex: 1;
  min-width: 0;
}
.work-profile-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin-top: 10px;
}
.profile-status {
  font-size: 11px;
  color: #8a5a12;
}
.profile-status.ok {
  color: #1f6f56;
}
</style>
