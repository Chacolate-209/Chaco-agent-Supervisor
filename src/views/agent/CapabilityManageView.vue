<template>
  <div class="capability-manage" :class="{ embedded }">
    <header class="manage-header">
      <div>
        <PageBackLink v-if="!embedded" />
        <h2>能力中心</h2>
        <p>
          维护管家非核心工具启停与 CLI 工作画像。Skills 请做成文件包后导入工作区/临时区，
          不再用全局 skill_id 给管家勾选；专项角色授权仍在角色管理页。
        </p>
      </div>
      <div class="header-actions">
        <button class="btn" :disabled="busy" @click="refreshAll">刷新</button>
        <button class="btn" :disabled="busy" @click="syncWorkProfiles">同步画像草稿</button>
        <button class="btn" @click="openDialog('skill-create')">创建 Skill 包</button>
        <button v-if="!embedded" class="btn" @click="goBack">返回</button>
      </div>
    </header>
    <div v-if="noticeText" class="alert success">{{ noticeText }}</div>

    <section class="manage-body">
      <div class="panel">
        <div class="row head">
          <strong>工具列表</strong>
          <span>{{ filteredTools.length }}</span>
        </div>
        <div class="chips">
          <span>All {{ summary.total || 0 }}</span>
          <span>Toggle {{ summary.toggle || 0 }}</span>
          <span>Profile {{ summary.profile || 0 }}</span>
          <span>CLI 画像 {{ summary.cli_profile || 0 }}</span>
          <span>Enabled {{ summary.enabled || 0 }}</span>
        </div>
        <div class="filters">
          <button v-for="item in typeFilters" :key="item.value" class="btn small" :class="{ active: filterType === item.value }" @click="filterType = item.value">
            {{ item.label }}
          </button>
          <input v-model.trim="searchText" class="input" placeholder="按 key / 标题 / server 搜索" />
        </div>
        <div class="tool-list">
          <button v-for="tool in filteredTools" :key="tool.key" class="tool-item" :class="{ active: selectedToolKey === tool.key }" @click="selectedToolKey = tool.key">
            <div class="row">
              <strong>{{ tool.title || tool.key }}</strong>
              <span class="type">{{ getDisplayGroupLabel(tool) }}</span>
            </div>
            <div class="muted">{{ tool.key }}</div>
            <div class="row">
              <span v-if="toolSupportsProfiles(tool)" class="muted">profiles {{ Array.isArray(tool.profiles) ? tool.profiles.length : 0 }}</span>
              <button v-if="canToggleAction(tool)" class="btn small" :disabled="busy" @click.stop="toggleToolAction(tool)">
                {{ getActionLabel(tool) }}
              </button>
            </div>
          </button>
          <div v-if="filteredTools.length === 0" class="muted">暂无可展示工具</div>
        </div>
      </div>

      <div class="panel">
        <div class="row head">
          <strong>工具详情</strong>
          <span>{{ selectedTool ? getDisplayGroupLabel(selectedTool) : '-' }}</span>
        </div>

        <div v-if="selectedTool" class="detail">
          <div><span class="label">Key</span><code>{{ selectedTool.key }}</code></div>
          <div><span class="label">状态</span>{{ getStatusText(selectedTool) }}</div>
          <div><span class="label">Server</span>{{ selectedTool.server_name || '-' }}</div>
          <div><span class="label">Tool</span>{{ selectedTool.tool_name || '-' }}</div>
          <div><span class="label">描述</span>{{ selectedTool.description || '暂无描述' }}</div>
          <div><span class="label">边界</span>{{ getBoundaryText(selectedTool) }}</div>

          <div class="profile-box work-profile-box">
            <div class="row head">
              <div>
                <div class="label">工作画像（自动选型说明）</div>
                <div class="muted">suitable_for / 偏好等供本机调度 brief 使用；不替代工具启停与命令模板。</div>
              </div>
              <span class="type">{{ workProfileDraft?.draft_status || 'none' }}</span>
            </div>
            <div v-if="workProfileError" class="alert error">{{ workProfileError }}</div>
            <div v-else-if="workProfileNotice" class="alert success">{{ workProfileNotice }}</div>
            <div v-if="workProfileLoading" class="muted">加载画像中…</div>
            <template v-else-if="workProfileDraft">
              <div><span class="label">Entry ID</span><code>{{ workProfileDraft.id }}</code></div>
              <div><span class="label">Kind</span>{{ workProfileDraft.kind || '-' }}</div>
              <div>
                <span class="label">Title</span>
                <input v-model.trim="workProfileDraft.title" class="input" placeholder="画像标题" />
              </div>
              <div>
                <span class="label">Suitable For</span>
                <textarea v-model="workProfileDraft.suitable_for" class="input area short" placeholder="适合什么任务（自动选型必填）"></textarea>
              </div>
              <div>
                <span class="label">Not Suitable For</span>
                <textarea v-model="workProfileDraft.not_suitable_for" class="input area short" placeholder="不适合什么任务"></textarea>
              </div>
              <div class="row wrap">
                <div style="flex:1;min-width:140px">
                  <span class="label">Selection Group</span>
                  <input v-model.trim="workProfileDraft.selection_group" class="input" placeholder="default / coding_agents" />
                </div>
                <div style="flex:1;min-width:100px">
                  <span class="label">Preference Rank</span>
                  <input v-model.number="workProfileDraft.preference_rank" class="input" type="number" min="0" />
                </div>
                <div style="flex:1;min-width:120px">
                  <span class="label">Draft Status</span>
                  <select v-model="workProfileDraft.draft_status" class="input">
                    <option value="draft">draft</option>
                    <option value="confirmed">confirmed</option>
                    <option value="rejected">rejected</option>
                  </select>
                </div>
              </div>
              <div>
                <span class="label">Tags（逗号分隔）</span>
                <input v-model.trim="workProfileTagsText" class="input" placeholder="coding, review" />
              </div>
              <div>
                <span class="label">Capabilities</span>
                <div v-if="!(workProfileDraft.capabilities || []).length" class="muted">暂无子能力（可先同步草稿）</div>
                <div v-for="(cap, idx) in workProfileDraft.capabilities || []" :key="`${cap.id || idx}`" class="cap-row">
                  <label class="cap-enable">
                    <input v-model="cap.enabled" type="checkbox" />
                    <strong>{{ cap.name || cap.id }}</strong>
                  </label>
                  <input v-model.trim="cap.description" class="input" placeholder="子能力描述（进入 brief 需要）" />
                </div>
              </div>
              <div class="row wrap">
                <button class="btn" :disabled="workProfileSaving || workProfileLoading" @click="saveWorkProfileDraft">
                  {{ workProfileSaving ? '保存中…' : '保存工作画像' }}
                </button>
                <button class="btn" :disabled="workProfileSaving || workProfileLoading" @click="reloadWorkProfile">重新加载</button>
              </div>
            </template>
            <div v-else class="muted">
              当前条目暂无关联工作画像。可点「同步画像草稿」从本机 CLI / Skill 草稿生成。
            </div>
          </div>

          <div v-if="selectedToolSupportsProfiles" class="profile-box">
            <div>
              <div class="label">Profiles</div>
              <div class="chips">
                <button
                  v-for="profile in selectedToolProfiles"
                  :key="`${selectedTool.key}-${profile.profile_id}`"
                  class="btn small"
                  :class="{ active: activeProfileId === profile.profile_id }"
                  :disabled="profileLoading || profileSaving"
                  @click="loadProfileDraft(profile.profile_id)"
                >
                  {{ profile.title || profile.profile_id }}
                </button>
                <button class="btn small" :disabled="profileLoading || profileSaving" @click="startCreateProfile">+ New</button>
              </div>
            </div>
            <div class="muted">这里维护站点范围、默认参数和 prompt；团队里只负责选择 profile_id。</div>
            <div v-if="profileError" class="alert error">{{ profileError }}</div>
            <div v-else-if="profileNotice" class="alert success">{{ profileNotice }}</div>

            <template v-if="profileDraft">
              <div><span class="label">Profile ID</span><input v-model.trim="profileDraft.profile_id" class="input" placeholder="例如 cn_ai_news" /></div>
              <div><span class="label">Title</span><input v-model.trim="profileDraft.title" class="input" placeholder="Profile 标题" /></div>
              <div><span class="label">Description</span><textarea v-model="profileDraft.description" class="input area short"></textarea></div>
              <div><span class="label">Defaults JSON</span><textarea v-model="profileDraftDefaultsText" class="input area code" spellcheck="false"></textarea></div>
              <div><span class="label">Prompt Text</span><textarea v-model="profileDraft.prompt_text" class="input area" spellcheck="false"></textarea></div>
              <div><span class="label">Path</span>{{ profileDraft.path || '-' }}</div>
              <div class="row wrap">
                <button class="btn" :disabled="profileLoading || profileSaving" @click="reloadActiveProfile">Reload</button>
                <button class="btn" :disabled="profileLoading || profileSaving" @click="saveProfileDraft">
                  {{ profileSaving ? 'Saving...' : 'Save Profile' }}
                </button>
              </div>
            </template>
          </div>

          <div><span class="label">参数</span><pre>{{ prettyJson(selectedTool.parameters || {}) }}</pre></div>
          <div><span class="label">来源</span><pre>{{ prettyJson(selectedTool.source || {}) }}</pre></div>
        </div>

        <div v-else class="muted">请先选择左侧工具</div>
      </div>
    </section>

    <div v-if="activeDialog" class="dialog-backdrop" @click.self="closeDialog">
      <div class="dialog-panel wide">
        <CapabilityCreateView
          v-if="activeDialog === 'skill-create'"
          embedded
          @close="closeDialog"
          @saved="handleCapabilitySaved"
        />
      </div>
    </div>
  </div>
</template>

<script setup>
import PageBackLink from '@/components/PageBackLink.vue'
import { computed, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import CapabilityCreateView from './CapabilityCreateView.vue'

const props = defineProps({
  embedded: { type: Boolean, default: false }
})

const router = useRouter()
const busy = ref(false)
const tools = ref([])
const summary = ref({ total: 0, toggle: 0, profile: 0, cli_profile: 0, enabled: 0 })
const coreToolKeys = ref([])
const selectedToolKey = ref('')
const filterType = ref('all')
const searchText = ref('')
const activeDialog = ref('')
const noticeText = ref('')
const profileDraft = ref(null)
const profileDraftDefaultsText = ref('{}')
const profileLoading = ref(false)
const profileSaving = ref(false)
const profileError = ref('')
const profileNotice = ref('')
const activeProfileToolName = ref('')
const activeProfileId = ref('')
const workProfileEntries = ref([])
const workProfileDraft = ref(null)
const workProfileTagsText = ref('')
const workProfileLoading = ref(false)
const workProfileSaving = ref(false)
const workProfileError = ref('')
const workProfileNotice = ref('')

const typeFilters = [
  { label: '全部', value: 'all' },
  { label: '可启停', value: 'toggle' },
  { label: 'Profile', value: 'profile' },
  { label: 'CLI 画像', value: 'cli_profile' }
]

const goBack = () => router.go(-1)
const openDialog = (name) => {
  noticeText.value = ''
  activeDialog.value = String(name || '')
}
const closeDialog = () => {
  activeDialog.value = ''
}
const handleCapabilitySaved = async (payload = {}) => {
  const skillId = String(payload?.skill?.skill_id || payload?.skill_id || '').trim()
  if (skillId) {
    noticeText.value = `Skill 包已保存：${skillId}。请从文件仓/聊天「导入 Skills」拷到工作区使用，不再给管家勾选 available。`
  } else {
    noticeText.value = '能力配置已更新'
  }
  closeDialog()
  await syncWorkProfiles({ quiet: true })
  await refreshAll()
}

const prettyJson = (value) => {
  try {
    return JSON.stringify(value || {}, null, 2)
  } catch {
    return '{}'
  }
}

const cloneJsonValue = (value, fallback) => {
  try {
    return JSON.parse(JSON.stringify(value ?? fallback))
  } catch {
    return fallback
  }
}

const normalizeToolPattern = (value) => {
  const text = String(value || '').trim()
  if (!text) return ''
  if (text.includes('---')) return text
  for (const sep of [':', '/', '.']) {
    if (!text.includes(sep)) continue
    const idx = text.indexOf(sep)
    const left = text.slice(0, idx).trim()
    const right = text.slice(idx + 1).trim()
    if (left && right) return `${left}---${right}`
  }
  return text
}

const matchesToolPattern = (toolKey, pattern) => {
  const key = normalizeToolPattern(toolKey)
  const normalized = normalizeToolPattern(pattern)
  if (!key || !normalized) return false
  return normalized.endsWith('*')
    ? key.startsWith(normalized.slice(0, -1))
    : key === normalized
}

const isCoreResidentToolKey = (value) =>
  (Array.isArray(coreToolKeys.value) ? coreToolKeys.value : []).some((pattern) => matchesToolPattern(value, pattern))

const getManagementMode = (tool) => {
  const explicit = String(tool?.management_mode || '').trim()
  if (explicit) return explicit
  const serverName = String(tool?.server_name || '').trim()
  if (serverName === 'site_scoped_search' || serverName === 'paper_search') return 'profile'
  return 'toggle'
}

const getDisplayGroup = (tool) => {
  const explicit = String(tool?.display_group || '').trim()
  if (explicit && explicit !== 'mcp') return explicit
  if (String(tool?.type || '').trim() === 'work_profile' || String(tool?.management_mode || '') === 'work_profile') {
    return 'cli_profile'
  }
  const mode = getManagementMode(tool)
  if (mode === 'profile') return 'profile'
  return 'toggle'
}

const getDisplayGroupLabel = (tool) => {
  const group = getDisplayGroup(tool)
  if (group === 'profile') return 'Profile'
  if (group === 'cli_profile') return 'CLI 画像'
  return 'Tool'
}

const canToggleEnabled = (tool) => {
  if (getDisplayGroup(tool) === 'cli_profile') return false
  if (tool?.can_global_enable === true) return true
  if (tool?.can_global_enable === false) return false
  return getManagementMode(tool) === 'toggle'
}

const canToggleAction = (tool) => canToggleEnabled(tool)

const getActionLabel = (tool) => {
  if (canToggleEnabled(tool)) return tool?.enabled ? '管家已启用' : '给管家启用'
  return ''
}

const getStatusText = (tool) => {
  const mode = getManagementMode(tool)
  if (mode === 'profile') return 'Profile 配置项，不参与全局启停'
  return tool?.enabled ? '管家/主智能体已启用' : '管家/主智能体未启用'
}

const getBoundaryText = (tool) => {
  const mode = getManagementMode(tool)
  if (getDisplayGroup(tool) === 'cli_profile') {
    return 'CLI 工作画像只影响本机 auto 选型 brief；命令模板与启停在“本机与辅助设备”页面维护。'
  }
  return '这里控制管家非核心工具启停。专项角色工具与功能包请到 /agent-management 配置。'
}

const resolveWorkProfileId = (tool) => {
  if (!tool) return ''
  const explicit = String(tool.work_profile_id || tool?.source?.work_profile_id || '').trim()
  if (explicit) return explicit
  // Match preloaded entries by catalog key / resource id.
  const key = String(tool.key || '').trim()
  const hit = (workProfileEntries.value || []).find((entry) => {
    const ref = entry?.ref || {}
    return (
      String(entry.id || '') === key ||
      String(ref.resource_id || '') === key ||
      String(ref.target || '') === String(tool.tool_name || '')
    )
  })
  return hit ? String(hit.id || '') : ''
}

const emptyWorkProfileDraft = (entryId, tool) => ({
  id: entryId,
  kind: getDisplayGroup(tool) === 'cli_profile' ? 'cli_agent' : 'toolkit_runtime',
  title: String(tool?.title || tool?.key || entryId || ''),
  suitable_for: '',
  not_suitable_for: '',
  selection_group: 'default',
  preference_rank: 100,
  draft_status: 'draft',
  tags: [],
  capabilities: [],
  enabled: true
})

const applyWorkProfileDraft = (entry) => {
  if (!entry) {
    workProfileDraft.value = null
    workProfileTagsText.value = ''
    return
  }
  workProfileDraft.value = {
    id: String(entry.id || ''),
    kind: String(entry.kind || ''),
    title: String(entry.title || ''),
    suitable_for: String(entry.suitable_for || ''),
    not_suitable_for: String(entry.not_suitable_for || ''),
    selection_group: String(entry.selection_group || 'default'),
    preference_rank: Number(entry.preference_rank || 100),
    draft_status: String(entry.draft_status || 'draft'),
    tags: Array.isArray(entry.tags) ? [...entry.tags] : [],
    capabilities: Array.isArray(entry.capabilities)
      ? entry.capabilities.map((cap) => ({
          id: String(cap?.id || ''),
          name: String(cap?.name || cap?.id || ''),
          description: String(cap?.description || ''),
          enabled: cap?.enabled !== false,
          source: String(cap?.source || ''),
          source_ref: String(cap?.source_ref || '')
        }))
      : [],
    enabled: entry.enabled !== false
  }
  workProfileTagsText.value = (workProfileDraft.value.tags || []).join(', ')
}

const fetchWorkProfileEntries = async () => {
  const response = await fetch('/api/capability-registry/entries')
  const data = await response.json().catch(() => ({}))
  workProfileEntries.value = Array.isArray(data.entries) ? data.entries : []
  return workProfileEntries.value
}

const loadWorkProfileForSelected = async () => {
  const tool = selectedTool.value
  workProfileError.value = ''
  workProfileNotice.value = ''
  if (!tool) {
    applyWorkProfileDraft(null)
    return
  }
  workProfileLoading.value = true
  try {
    if (!(workProfileEntries.value || []).length) {
      await fetchWorkProfileEntries()
    }
    let entryId = resolveWorkProfileId(tool)
    let entry = (workProfileEntries.value || []).find((item) => String(item.id || '') === entryId)
    if (!entry && entryId) {
      const response = await fetch(`/api/capability-registry/entries/${encodeURIComponent(entryId)}`)
      const data = await response.json().catch(() => ({}))
      if (response.ok && data?.entry) entry = data.entry
    }
    if (!entry && getDisplayGroup(tool) === 'cli_profile' && entryId) {
      applyWorkProfileDraft(emptyWorkProfileDraft(entryId, tool))
      return
    }
    applyWorkProfileDraft(entry || null)
  } catch (error) {
    workProfileError.value = error instanceof Error ? error.message : 'failed to load work profile'
    applyWorkProfileDraft(null)
  } finally {
    workProfileLoading.value = false
  }
}

const reloadWorkProfile = async () => {
  await fetchWorkProfileEntries()
  await loadWorkProfileForSelected()
}

const saveWorkProfileDraft = async () => {
  const draft = workProfileDraft.value
  if (!draft?.id) {
    workProfileError.value = 'entry id missing'
    return
  }
  workProfileSaving.value = true
  workProfileError.value = ''
  workProfileNotice.value = ''
  try {
    const tags = String(workProfileTagsText.value || '')
      .split(/[,，]/)
      .map((item) => item.trim())
      .filter(Boolean)
    const response = await fetch(`/api/capability-registry/entries/${encodeURIComponent(draft.id)}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        title: String(draft.title || '').trim(),
        suitable_for: String(draft.suitable_for || ''),
        not_suitable_for: String(draft.not_suitable_for || ''),
        selection_group: String(draft.selection_group || 'default').trim() || 'default',
        preference_rank: Number(draft.preference_rank || 100),
        draft_status: String(draft.draft_status || 'draft'),
        tags,
        capabilities: Array.isArray(draft.capabilities) ? draft.capabilities : [],
        enabled: draft.enabled !== false
      })
    })
    const data = await response.json().catch(() => ({}))
    if (!response.ok || !data?.entry) throw new Error(String(data?.error || 'failed to save work profile'))
    applyWorkProfileDraft(data.entry)
    await fetchWorkProfileEntries()
    workProfileNotice.value = data.entry.draft_status === 'confirmed'
      ? '画像已保存并 confirmed，可进入自动选型 brief。'
      : '画像已保存（仍为 draft 时不会进入自动选型）。'
  } catch (error) {
    workProfileError.value = error instanceof Error ? error.message : 'failed to save work profile'
  } finally {
    workProfileSaving.value = false
  }
}

const syncWorkProfiles = async ({ quiet = false } = {}) => {
  busy.value = true
  try {
    const response = await fetch('/api/capability-registry/sync', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ include_cli: true, include_mcp: false })
    })
    const data = await response.json().catch(() => ({}))
    if (!response.ok) throw new Error(String(data?.error || 'sync failed'))
    await fetchWorkProfileEntries()
    await fetchCatalog()
    await loadWorkProfileForSelected()
    if (!quiet) {
      noticeText.value = `画像同步完成：共 ${data.entries_total ?? (workProfileEntries.value || []).length} 条`
    }
  } catch (error) {
    if (!quiet) {
      noticeText.value = ''
      workProfileError.value = error instanceof Error ? error.message : 'sync failed'
    }
    console.error('sync work profiles failed', error)
  } finally {
    busy.value = false
  }
}

const getToolProfileToolName = (tool) => {
  const name = String(tool?.server_name || '').trim()
  return name === 'site_scoped_search' || name === 'paper_search' ? name : ''
}

const toolSupportsProfiles = (tool) => {
  if (tool?.can_edit_profiles === true) return true
  return !!getToolProfileToolName(tool)
}

const filteredTools = computed(() => {
  const q = String(searchText.value || '').trim().toLowerCase()
  return (tools.value || []).filter((tool) => {
    if (filterType.value !== 'all' && getDisplayGroup(tool) !== filterType.value) return false
    if (!q) return true
    return [tool.key, tool.title, tool.server_name, tool.tool_name, tool.description]
      .map((item) => String(item || '').toLowerCase())
      .join(' ')
      .includes(q)
  })
})
const selectedTool = computed(() =>
  filteredTools.value.find((item) => item.key === String(selectedToolKey.value || '')) || filteredTools.value[0] || null
)
const selectedToolSupportsProfiles = computed(() => toolSupportsProfiles(selectedTool.value))
const selectedToolProfiles = computed(() => (Array.isArray(selectedTool.value?.profiles) ? selectedTool.value.profiles : []))

const clearProfileEditor = () => {
  profileDraft.value = null
  profileDraftDefaultsText.value = '{}'
  profileLoading.value = false
  profileSaving.value = false
  profileError.value = ''
  profileNotice.value = ''
  activeProfileToolName.value = ''
  activeProfileId.value = ''
}

const setProfileDraft = (profile, toolName) => {
  const defaults = profile?.defaults && typeof profile.defaults === 'object'
    ? cloneJsonValue(profile.defaults, {})
    : {}
  profileDraft.value = {
    tool_name: toolName,
    profile_id: String(profile?.profile_id || '').trim(),
    title: String(profile?.title || '').trim(),
    description: String(profile?.description || '').trim(),
    editable: profile?.editable !== false,
    defaults,
    prompt_text: String(profile?.prompt_text || ''),
    path: String(profile?.path || '')
  }
  profileDraftDefaultsText.value = prettyJson(defaults)
}

const buildNewProfileId = (toolName) => {
  const existing = new Set(
    selectedToolProfiles.value
      .map((item) => String(item?.profile_id || '').trim())
      .filter(Boolean)
  )
  let index = existing.size + 1
  const prefix = toolName === 'paper_search' ? 'paper_custom_' : 'site_custom_'
  while (existing.has(`${prefix}${index}`)) index += 1
  return `${prefix}${index}`
}

const applyProfileSummaries = (toolName, profiles) => {
  tools.value = (tools.value || []).map((item) =>
    getToolProfileToolName(item) === toolName
      ? { ...item, profiles: Array.isArray(profiles) ? profiles : [] }
      : item
  )
}

const fetchProfileSummaries = async (toolName) => {
  const response = await fetch(`/api/multi-agent/tools/profiles?tool_name=${encodeURIComponent(toolName)}`)
  const data = await response.json().catch(() => ({}))
  const profiles = Array.isArray(data.profiles) ? data.profiles : []
  applyProfileSummaries(toolName, profiles)
  return profiles
}

const loadProfileDraft = async (profileId) => {
  const toolName = getToolProfileToolName(selectedTool.value)
  const id = String(profileId || '').trim()
  if (!toolName || !id) return
  profileLoading.value = true
  profileError.value = ''
  profileNotice.value = ''
  try {
    const response = await fetch(`/api/multi-agent/tools/profiles/${encodeURIComponent(toolName)}/${encodeURIComponent(id)}`)
    const data = await response.json().catch(() => ({}))
    if (!response.ok || !data?.profile) throw new Error(String(data?.error || 'failed to load tool profile'))
    setProfileDraft(data.profile, toolName)
    activeProfileToolName.value = toolName
    activeProfileId.value = String(data.profile.profile_id || id).trim()
  } catch (error) {
    profileError.value = error instanceof Error ? error.message : 'failed to load tool profile'
  } finally {
    profileLoading.value = false
  }
}

const startCreateProfile = () => {
  const toolName = getToolProfileToolName(selectedTool.value)
  if (!toolName) return
  profileError.value = ''
  profileNotice.value = ''
  setProfileDraft(
    {
      profile_id: buildNewProfileId(toolName),
      title: '',
      description: '',
      editable: true,
      defaults: {},
      prompt_text: '',
      path: ''
    },
    toolName
  )
  activeProfileToolName.value = toolName
  activeProfileId.value = ''
}

const reloadActiveProfile = async () => {
  if (!activeProfileId.value) {
    startCreateProfile()
    return
  }
  await loadProfileDraft(activeProfileId.value)
}

const saveProfileDraft = async () => {
  const toolName = getToolProfileToolName(selectedTool.value)
  const draft = profileDraft.value
  if (!toolName || !draft) return
  const profileId = String(draft.profile_id || '').trim()
  if (!profileId) {
    profileError.value = 'profile_id is required'
    return
  }
  let defaults = {}
  try {
    const parsed = JSON.parse(String(profileDraftDefaultsText.value || '{}'))
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      throw new Error('Defaults JSON must be an object')
    }
    defaults = parsed
  } catch (error) {
    profileError.value = error instanceof Error ? error.message : 'invalid defaults json'
    return
  }
  profileSaving.value = true
  profileError.value = ''
  profileNotice.value = ''
  try {
    const response = await fetch(`/api/multi-agent/tools/profiles/${encodeURIComponent(toolName)}/${encodeURIComponent(profileId)}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        title: String(draft.title || '').trim() || profileId,
        description: String(draft.description || '').trim(),
        defaults,
        editable: draft.editable !== false,
        prompt_text: String(draft.prompt_text || '')
      })
    })
    const data = await response.json().catch(() => ({}))
    if (!response.ok || !data?.profile) throw new Error(String(data?.error || 'failed to save tool profile'))
    await fetchProfileSummaries(toolName)
    setProfileDraft(data.profile, toolName)
    activeProfileToolName.value = toolName
    activeProfileId.value = String(data.profile.profile_id || profileId).trim()
    profileNotice.value = 'Profile saved.'
  } catch (error) {
    profileError.value = error instanceof Error ? error.message : 'failed to save tool profile'
  } finally {
    profileSaving.value = false
  }
}

const buildToolSummary = (list) => ({
  total: list.length,
  toggle: list.filter((item) => getDisplayGroup(item) === 'toggle').length,
  profile: list.filter((item) => getDisplayGroup(item) === 'profile').length,
  cli_profile: list.filter((item) => getDisplayGroup(item) === 'cli_profile').length,
  enabled: list.filter((item) => canToggleEnabled(item) && item.enabled).length
})

const sortTools = (list) => {
  const order = { cli_profile: 0, profile: 1, toggle: 2 }
  return [...(Array.isArray(list) ? list : [])].sort((a, b) => {
    const groupDelta = (order[getDisplayGroup(a)] ?? 99) - (order[getDisplayGroup(b)] ?? 99)
    if (groupDelta !== 0) return groupDelta
    return String(a?.title || a?.key || '').localeCompare(String(b?.title || b?.key || ''))
  })
}

const fetchCatalog = async () => {
  const response = await fetch('/api/multi-agent/tools/catalog')
  const data = await response.json().catch(() => ({}))
  coreToolKeys.value = Array.isArray(data.core_tool_keys) ? data.core_tool_keys : []
  const enabledKeys = new Set(Array.isArray(data.enabled_tool_keys) ? data.enabled_tool_keys : [])
  const rawTools = (Array.isArray(data.tools) ? data.tools : []).map((item) => {
    return {
      ...item,
      enabled: item?.enabled === true || enabledKeys.has(String(item?.key || '')),
      selected: false
    }
  })

  const map = new Map()
  for (const item of rawTools) {
    const key = String(item?.key || '').trim()
    if (!key || key === 'skill---run' || isCoreResidentToolKey(key)) continue
    if (String(item?.type || '') === 'mcp' || String(item?.display_group || '') === 'mcp') continue
    map.set(key, item)
  }

  // Inject local CLI work profiles (not in multi-agent catalog).
  try {
    if (!(workProfileEntries.value || []).length) {
      await fetchWorkProfileEntries()
    }
  } catch {
    // ignore; list may still work without profiles
  }
  for (const entry of workProfileEntries.value || []) {
    if (String(entry?.kind || '') !== 'cli_agent') continue
    const entryId = String(entry.id || '').trim()
    if (!entryId) continue
    const key = `work_profile---${entryId}`
    const target = String(entry?.ref?.target || entryId)
    map.set(key, {
      key,
      server_name: 'local_cli',
      tool_name: target,
      title: `${entry.title || target}（工作画像）`,
      type: 'work_profile',
      description: String(entry.suitable_for || entry.notes || '本机 CLI 工作画像'),
      parameters: {},
      source: { origin: 'work_profile', work_profile_id: entryId, target },
      work_profile_id: entryId,
      enabled: entry.enabled !== false,
      display_group: 'cli_profile',
      management_mode: 'work_profile',
      can_global_enable: false,
      can_edit_profiles: false,
      team_bind_visible: false,
      draft_status: entry.draft_status
    })
  }

  const normalizedTools = sortTools(Array.from(map.values()))
  tools.value = normalizedTools
  summary.value = buildToolSummary(normalizedTools)
}

const toggleToolEnabled = async (tool) => {
  if (!tool?.key || !canToggleEnabled(tool)) return
  busy.value = true
  try {
    const response = await fetch('/api/multi-agent/tools/enabled', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ tool_key: tool.key, enabled: !tool.enabled })
    })
    const data = await response.json().catch(() => ({}))
    const enabledKeys = new Set(Array.isArray(data.enabled_tool_keys) ? data.enabled_tool_keys : [])
    tools.value = (tools.value || []).map((item) => ({
      ...item,
      enabled: canToggleEnabled(item) ? enabledKeys.has(String(item?.key || '')) : false
    }))
    summary.value = buildToolSummary(tools.value || [])
    noticeText.value = '管家/主智能体工具可用状态已更新'
  } catch (error) {
    console.error('toggle tool enabled failed', error)
  } finally {
    busy.value = false
  }
}

const toggleToolAction = async (tool) => {
  return toggleToolEnabled(tool)
}

const refreshAll = async () => {
  busy.value = true
  try {
    await fetchWorkProfileEntries()
    await fetchCatalog()
    await loadWorkProfileForSelected()
  } catch (error) {
    console.error('refresh capability failed', error)
  } finally {
    busy.value = false
  }
}

watch(
  () => filteredTools.value.map((item) => item.key).join('|'),
  () => {
    if (!filteredTools.value.length) {
      selectedToolKey.value = ''
      return
    }
    if (!filteredTools.value.some((item) => item.key === selectedToolKey.value)) {
      selectedToolKey.value = filteredTools.value[0].key
    }
  },
  { immediate: true }
)

watch(
  () => selectedTool.value?.key || '',
  async () => {
    profileError.value = ''
    profileNotice.value = ''
    await loadWorkProfileForSelected()
    const toolName = getToolProfileToolName(selectedTool.value)
    if (!toolName) {
      clearProfileEditor()
      return
    }
    const profiles = selectedToolProfiles.value
    const preferred =
      activeProfileToolName.value === toolName &&
      profiles.some((item) => String(item?.profile_id || '').trim() === activeProfileId.value)
        ? activeProfileId.value
        : String(profiles[0]?.profile_id || '').trim()
    if (preferred) {
      await loadProfileDraft(preferred)
      return
    }
    setProfileDraft(
      {
        profile_id: buildNewProfileId(toolName),
        title: '',
        description: '',
        editable: true,
        defaults: {},
        prompt_text: '',
        path: ''
      },
      toolName
    )
    activeProfileToolName.value = toolName
    activeProfileId.value = ''
  },
  { immediate: true }
)

onMounted(refreshAll)
</script>

<style scoped>
.capability-manage {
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
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-height: 0;
  box-sizing: border-box;
  padding: 14px;
  color: var(--text-main);
  background: linear-gradient(180deg, #0b1118, #101824);
  font-family: "Noto Sans SC", "Microsoft YaHei", system-ui, sans-serif;
  overflow: hidden;
  position: relative;
}

.capability-manage:not(.embedded) {
  height: 100dvh;
}

.capability-manage.embedded {
  height: 100%;
  padding: 0;
  background: transparent;
}

.manage-header,
.panel,
.tool-item,
.profile-box,
.alert,
pre,
.input,
.btn,
.chips span,
.type,
.dialog-panel {
  border: 1px solid var(--line);
  border-radius: 8px;
}

.manage-header,
.panel,
.tool-item,
.profile-box,
.alert {
  background: rgba(17, 27, 40, 0.9);
}

.manage-header {
  flex: 0 0 auto;
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 14px;
  min-height: 66px;
  padding: 14px 16px;
  border-bottom-color: var(--line-strong);
}

.manage-header h2,
.head strong {
  margin: 0;
  color: #eef7ff;
  line-height: 1.2;
}

.manage-header h2 {
  font-size: 22px;
}

.manage-header p {
  max-width: 760px;
  margin: 6px 0 0;
  color: var(--text-dim);
  font-size: 12px;
  line-height: 1.5;
}

.muted,
.label {
  color: var(--text-dim);
}

.header-actions,
.row.wrap,
.chips,
.filters {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.header-actions {
  justify-content: flex-end;
}

.manage-body {
  display: grid;
  grid-template-columns: minmax(320px, 0.9fr) minmax(0, 1.1fr);
  gap: 12px;
  min-height: 0;
  flex: 1 1 auto;
  overflow: hidden;
}

.panel {
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-width: 0;
  min-height: 0;
  overflow: hidden;
  padding: 12px;
}

.head,
.row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.tool-list,
.detail {
  display: grid;
  align-content: flex-start;
  gap: 8px;
  min-height: 0;
  overflow: auto;
}

.tool-item {
  display: grid;
  gap: 6px;
  padding: 10px 11px;
  color: inherit;
  text-align: left;
  background: rgba(21, 35, 58, 0.84);
  cursor: pointer;
}

.tool-item:hover,
.tool-item.active,
.btn.active {
  border-color: rgba(102, 207, 251, 0.82);
  background: rgba(20, 47, 76, 0.92);
  box-shadow: inset 0 0 0 1px rgba(84, 199, 247, 0.16);
}

.btn {
  min-height: 32px;
  padding: 0 11px;
  color: #d7ecff;
  background: rgba(14, 26, 44, 0.9);
  cursor: pointer;
  font-size: 12px;
}

.btn:hover:not(:disabled) {
  border-color: var(--line-strong);
  background: rgba(22, 54, 86, 0.9);
}

.btn:disabled {
  cursor: not-allowed;
  opacity: 0.55;
}

.btn.small {
  min-height: 26px;
  padding: 0 8px;
  font-size: 11px;
}

.input {
  width: 100%;
  box-sizing: border-box;
  padding: 8px 10px;
  color: var(--text-main);
  background: rgba(8, 16, 28, 0.88);
  outline: none;
}

.input:focus {
  border-color: var(--line-strong);
}

.area {
  min-height: 180px;
  resize: vertical;
}

.area.short {
  min-height: 80px;
}

.area.code {
  min-height: 140px;
  font-family: Consolas, monospace;
}

.label {
  display: block;
  margin-bottom: 4px;
  font-size: 11px;
  text-transform: uppercase;
  letter-spacing: 0;
}

.type,
.chips span {
  padding: 3px 8px;
  color: var(--text-soft);
  background: rgba(24, 37, 53, 0.74);
  font-size: 11px;
}

.profile-box {
  display: grid;
  gap: 8px;
  padding: 10px;
}

.work-profile-box .cap-row {
  display: grid;
  gap: 6px;
  margin-bottom: 8px;
  padding: 8px;
  border: 1px dashed var(--line);
  border-radius: 8px;
}

.work-profile-box .cap-enable {
  display: flex;
  align-items: center;
  gap: 8px;
}

.work-profile-box select.input {
  appearance: auto;
}

.alert {
  flex: 0 0 auto;
  padding: 10px 12px;
}

.alert.error {
  color: #fecaca;
  border-color: rgba(248, 113, 113, 0.42);
  background: rgba(127, 29, 29, 0.28);
}

.alert.success {
  color: #bbf7d0;
  border-color: rgba(74, 222, 128, 0.4);
  background: rgba(20, 83, 45, 0.28);
}

.dialog-backdrop {
  position: fixed;
  inset: 0;
  z-index: 60;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 18px;
  background: rgba(2, 8, 15, 0.74);
  backdrop-filter: blur(8px);
}

.dialog-panel {
  width: min(980px, calc(100vw - 36px));
  height: min(760px, calc(100dvh - 36px));
  overflow: hidden;
  background: #0f1824;
  box-shadow: 0 18px 56px rgba(0, 0, 0, 0.42);
}

.dialog-panel.wide {
  width: min(1320px, calc(100vw - 36px));
}

.dialog-panel :deep(.skill-workbench) {
  height: 100%;
  min-height: 0;
}

pre {
  margin: 0;
  max-height: 280px;
  overflow: auto;
  padding: 10px;
  white-space: pre-wrap;
  word-break: break-word;
  color: #d8e7f8;
  background: rgba(8, 16, 28, 0.88);
}

code {
  word-break: break-all;
  color: #8fdcff;
}

@media (max-width: 1024px) {
  .capability-manage:not(.embedded) {
    height: auto;
    min-height: 100dvh;
    overflow: auto;
  }

  .manage-header,
  .manage-body {
    grid-template-columns: 1fr;
  }

  .manage-header {
    flex-direction: column;
  }

  .manage-body {
    overflow: visible;
  }
}
</style>
