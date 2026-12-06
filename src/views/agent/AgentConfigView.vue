<template>
  <div class="role-config-page">
    <header class="config-header">
      <div>
        <h1>{{ draft.name || '角色配置' }}</h1>
        <p>角色绑定一个 CLI 和一个工作区；人设、职责、规则会写进 <code>.chaco</code>，文件放在 <code>.chaco/files</code>。</p>
      </div>
      <div class="header-actions">
        <button class="secondary-button" type="button" @click="goBack">
          ← {{ fromRole ? '返回角色' : '角色列表' }}
        </button>
        <button class="secondary-button" type="button" :disabled="!agentId" @click="openChaco">打开 .chaco</button>
        <button class="primary-button" type="button" :disabled="saving || !canSave" @click="save">
          {{ saving ? '保存中…' : '保存' }}
        </button>
      </div>
    </header>

    <p v-if="notice" class="notice">{{ notice }}</p>
    <p v-if="error" class="error">{{ error }}</p>

    <main v-if="loaded" class="config-grid">
      <section class="panel">
        <h2>身份</h2>
        <label class="field-label">
          <span>名称</span>
          <input v-model.trim="draft.name" class="field" />
        </label>
        <label class="field-label">
          <span>绑定 CLI</span>
          <select v-model="draft.cli_provider" class="field">
            <option v-for="item in cliProviders" :key="item.id" :value="item.id" :disabled="!item.callable">
              {{ item.label }}{{ item.callable ? '' : '（不可用）' }}
            </option>
          </select>
        </label>
        <label class="field-label">
          <span>工作区</span>
          <div class="workspace-row">
            <span class="workspace-value">{{ draft.workspace_dir || '系统统一分配' }}</span>
            <button class="secondary-button compact" type="button" @click="workspacePickerOpen = true">指定目录</button>
            <button v-if="draft.workspace_dir" class="secondary-button compact" type="button" @click="draft.workspace_dir = ''">用默认</button>
          </div>
          <small class="hint">换工作区会重新开始 CLI 会话。</small>
        </label>
      </section>

      <section class="panel">
        <h2>人设与职责</h2>
        <label class="field-label">
          <span>人设</span>
          <textarea v-model="draft.persona" class="field area" rows="5" placeholder="语气、身份、边界" />
        </label>
        <label class="field-label">
          <span>负责的功能</span>
          <textarea v-model="draft.duties" class="field area" rows="5" placeholder="这个角色负责什么、产出什么" />
        </label>
      </section>

      <section class="panel">
        <h2>工作规则</h2>
        <label class="field-label">
          <span>规则（写入 <code>.chaco/rules.md</code>）</span>
          <textarea v-model="draft.rules" class="field area" rows="8" placeholder="工作方式、检查项、禁忌" />
        </label>
      </section>

      <section class="panel">
        <h2>本角色目录</h2>
        <dl class="path-list">
          <dt>工作区</dt><dd>{{ profile.workspace_root || '-' }}</dd>
          <dt>.chaco</dt><dd>{{ profile.chaco_dir || '-' }}</dd>
          <dt>人设</dt><dd>{{ profile.persona_path || '-' }}</dd>
          <dt>规则</dt><dd>{{ profile.rules_path || '-' }}</dd>
          <dt>文件</dt><dd>{{ profile.materials_dir || '-' }}</dd>
        </dl>
        <div class="panel-actions">
          <button class="secondary-button" type="button" @click="reveal('root')">打开工作区</button>
          <button class="secondary-button" type="button" @click="reveal('chaco')">打开 .chaco</button>
          <button class="secondary-button" type="button" @click="reveal('materials')">打开 files</button>
        </div>
      </section>
    </main>
    <DirectoryPicker v-model:open="workspacePickerOpen" :initial="draft.workspace_dir" @select="applyWorkspace" />
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import DirectoryPicker from '@/components/DirectoryPicker.vue'
import { useRoute, useRouter } from 'vue-router'
import {
  listAgentWorkbenchProfiles,
  listWorkbenchCliProviders,
  revealAgentWorkbenchPath,
  updateAgentWorkbenchProfile
} from '@/api/agentWorkbench'

const route = useRoute()
const router = useRouter()
const agentId = computed(() => String(route.params.agentId || '').trim())

const profile = ref({})
const cliProviders = ref([])
const loaded = ref(false)
const saving = ref(false)
const notice = ref('')
const error = ref('')
const draft = reactive({
  name: '',
  cli_provider: '',
  workspace_dir: '',
  persona: '',
  duties: '',
  rules: ''
})

const fromRole = computed(() => route.query.from === 'role')
const canPickDirectory = Boolean(window.electronAPI?.dialog?.selectDirectory)
const canSave = computed(
  () => Boolean(draft.name.trim() && draft.cli_provider && draft.workspace_dir.trim())
)

const load = async () => {
  error.value = ''
  try {
    const [profileData, cliData] = await Promise.all([
      listAgentWorkbenchProfiles(),
      listWorkbenchCliProviders()
    ])
    const rows = Array.isArray(profileData?.profiles) ? profileData.profiles : []
    const current = rows.find((item) => String(item.id) === agentId.value)
    if (!current) {
      error.value = '角色不存在'
      return
    }
    profile.value = current
    cliProviders.value = Array.isArray(cliData?.providers) ? cliData.providers : []
    draft.name = String(current.name || '')
    draft.cli_provider = String(current.cli_provider || '')
    draft.workspace_dir = String(current.workspace_dir || current.workspace_root || '')
    draft.persona = String(current.persona || '')
    draft.duties = String(current.duties || '')
    draft.rules = String(current.rules || '')
    loaded.value = true
  } catch (err) {
    error.value = err?.response?.data?.message || err?.message || '加载失败'
  }
}

const save = async () => {
  if (!canSave.value) return
  saving.value = true
  notice.value = ''
  error.value = ''
  try {
    const data = await updateAgentWorkbenchProfile(agentId.value, {
      name: draft.name.trim(),
      cli_provider: draft.cli_provider,
      workspace_dir: draft.workspace_dir.trim(),
      persona: draft.persona,
      duties: draft.duties,
      rules: draft.rules
    })
    if (data?.profile) {
      profile.value = data.profile
    }
    notice.value = '已保存，.chaco 里的文件已同步'
  } catch (err) {
    error.value = err?.response?.data?.message || err?.message || '保存失败'
  } finally {
    saving.value = false
  }
}

const workspacePickerOpen = ref(false)
const applyWorkspace = (path) => { draft.workspace_dir = String(path || '') }

const pickWorkspace = async () => {
  try {
    const selected = await window.electronAPI.dialog.selectDirectory({
      title: '选择角色工作区',
      buttonLabel: '使用此目录'
    })
    if (selected) draft.workspace_dir = selected
  } catch (err) {
    error.value = '选择目录失败，可手动填写绝对路径'
  }
}

const reveal = async (kind) => {
  try {
    await revealAgentWorkbenchPath(agentId.value, { kind })
  } catch (err) {
    error.value = err?.response?.data?.message || err?.message || '无法打开目录'
  }
}

const openChaco = () => reveal('chaco')
const goBack = () => {
  if (fromRole.value && agentId.value) {
    router.push(`/multi-agent/role/${encodeURIComponent(agentId.value)}`)
    return
  }
  router.push('/agent-management')
}

onMounted(load)
</script>

<style scoped>
.workspace-value {
  flex: 1;
  min-width: 0;
  padding: 8px 10px;
  border: 1px dashed rgba(var(--command-gold-rgb), .4);
  border-radius: 8px;
  font-size: 12px;
  color: var(--command-ink-soft);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.role-config-page {
  min-height: 100vh;
  padding: 24px;
  box-sizing: border-box;
  color: #222a2e;
  background: transparent;
}

.config-header {
  display: flex;
  justify-content: space-between;
  gap: 16px;
  align-items: flex-start;
  margin-bottom: 18px;
}

.config-header h1 {
  margin: 0 0 6px;
}

.config-header p {
  margin: 0;
  color: rgba(24, 43, 78, 0.72);
}

code {
  color: #2f6fa8;
}

.header-actions {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}

.config-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
}

.panel {
  display: grid;
  gap: 10px;
  padding: 16px;
  border: 1px solid rgba(150, 120, 60, 0.3);
  border-radius: 16px;
  background: rgba(247, 249, 250, 0.86);
}

.panel h2 {
  margin: 0 0 2px;
  font-size: 15px;
}

.field-label {
  display: grid;
  gap: 5px;
  font-size: 12px;
  color: rgba(24, 43, 78, 0.74);
}

.field {
  width: 100%;
  box-sizing: border-box;
  border-radius: 10px;
  border: 1px solid rgba(150, 120, 60, 0.34);
  background: #f7fafd;
  color: #162b4f;
  padding: 9px 11px;
}

.field.area {
  resize: vertical;
}

/* The global command theme styles bare `textarea` with `!important` (light
   paper + dark ink).  Beat it explicitly so these forms stay on dark input
   surfaces like the rest of the page. */
:global(#app .role-config-page select.field) {
  background: #f7fafd !important;
  color: #162b4f !important;
}

:global(#app .role-config-page textarea.field) {
  background: #f7fafd !important;
  color: #162b4f !important;
  border-color: rgba(150, 120, 60, 0.34) !important;
}

.workspace-row {
  display: flex;
  gap: 8px;
}

.hint {
  color: rgba(24, 43, 78, 0.55);
}

.path-list {
  display: grid;
  grid-template-columns: 64px minmax(0, 1fr);
  gap: 6px 10px;
  margin: 0;
  font-size: 12px;
}

.path-list dt {
  color: rgba(24, 43, 78, 0.58);
}

.path-list dd {
  margin: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: rgba(24, 43, 78, 0.8);
}

.panel-actions {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}

.primary-button,
.secondary-button {
  border: none;
  border-radius: 999px;
  padding: 8px 14px;
  cursor: pointer;
  font-weight: 700;
}

.secondary-button.compact {
  padding: 8px 10px;
  white-space: nowrap;
}

.primary-button {
  background: linear-gradient(135deg, rgba(105, 231, 246, 0.9), rgba(109, 193, 255, 0.86));
  color: #072132;
}

.secondary-button {
  background: rgba(255, 255, 255, 0.55);
  color: #26405f;
}

.notice,
.error {
  margin: 0 0 12px;
  padding: 10px 12px;
  border-radius: 10px;
}

.notice {
  background: rgba(40, 150, 100, 0.12);
  color: #1f6f56;
  border: 1px solid rgba(40, 150, 100, 0.24);
}

.error {
  background: rgba(160, 40, 50, 0.22);
  color: #ffd0d4;
}

button:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

@media (max-width: 900px) {
  .config-grid {
    grid-template-columns: 1fr;
  }
}
</style>
