<template>
  <div class="agent-manager-page">
    <header class="manager-header">
      <div class="manager-heading">
        <button class="page-back" type="button" title="返回角色工作台" @click="goWorkbench">← 角色工作台</button>
        <div>
          <h1>角色管理</h1>
          <p>一个角色绑定一个 CLI、一个工作区。人设、职责和规则会写进工作区下的 <code>.chaco</code>，随时可改。</p>
        </div>
      </div>
      <div class="header-actions">
        <button class="secondary-button" type="button" :disabled="loading" @click="refreshAll">
          <ReloadOutlined />
          刷新
        </button>
      </div>
    </header>

    <main class="manager-layout">
      <section class="create-card">
        <div class="create-grid">
          <label class="field-label">
            <span>角色名称</span>
            <input v-model.trim="form.name" class="field" placeholder="例如：周报编辑" />
          </label>

          <label class="field-label">
            <span>工作区</span>
            <div class="workspace-row">
              <span class="workspace-value">{{ form.workspaceDir || '系统统一分配（创建后生成）' }}</span>
              <button class="secondary-button compact" type="button" @click="openWorkspacePicker">
                指定目录
              </button>
              <button v-if="form.workspaceDir" class="secondary-button compact" type="button" @click="form.workspaceDir = ''">
                用默认
              </button>
            </div>
          </label>

          <label class="field-label">
            <span>绑定 CLI</span>
            <select v-model="form.cliProvider" class="field">
              <option value="">请选择</option>
              <option v-for="item in cliProviders" :key="item.id" :value="item.id" :disabled="!item.callable">
                {{ item.label }}{{ item.callable ? '' : '（不可用）' }}
              </option>
            </select>
          </label>

          <label class="field-label">
            <span>人设</span>
            <textarea v-model="form.persona" class="field area" rows="3" placeholder="语气、身份、边界" />
          </label>

          <label class="field-label">
            <span>负责的功能</span>
            <textarea v-model="form.duties" class="field area" rows="3" placeholder="这个角色负责什么、产出什么" />
          </label>

          <label class="field-label">
            <span>规则（可选）</span>
            <textarea v-model="form.rules" class="field area" rows="3" placeholder="工作方式、检查项、禁忌" />
          </label>
        </div>

        <div class="create-actions">
          <span class="hint">保存后会生成 <code>.chaco/persona.md</code>、<code>rules.md</code> 和 <code>files/</code>。</span>
          <button class="primary-button" type="button" :disabled="loading || !canCreate" @click="createProfile">
            <PlusOutlined />
            创建角色
          </button>
        </div>
      </section>

      <div v-if="error" class="error-banner">{{ error }}</div>

      <section class="role-grid">
        <button
          v-for="profile in profiles"
          :key="profile.id"
          class="role-card"
          type="button"
          @click="openConfig(profile.id)"
        >
          <span class="avatar" :class="{ image: getAvatarUrl(profile) }">
            <img v-if="getAvatarUrl(profile)" :src="getAvatarUrl(profile)" :alt="profile.name || profile.id" />
            <span v-else>{{ getAvatar(profile) }}</span>
          </span>
          <span class="role-text">
            <strong>{{ profile.name || profile.id }}</strong>
            <small>{{ profileSummary(profile) }}</small>
            <small class="muted">{{ profile.workspace_dir || profile.workspace_root }}</small>
          </span>
          <span class="open-hint">配置 →</span>
        </button>
        <div v-if="!loading && !profiles.length" class="empty-box">暂无角色，先创建一个。</div>
        <div v-if="loading && !profiles.length" class="empty-box">加载中…</div>
      </section>
    </main>
    <DirectoryPicker v-model:open="workspacePickerOpen" :initial="form.workspaceDir" @select="applyWorkspace" />
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { message } from 'ant-design-vue'
import { PlusOutlined, ReloadOutlined } from '@ant-design/icons-vue'
import DirectoryPicker from '@/components/DirectoryPicker.vue'
import {
  createAgentWorkbenchProfile,
  listAgentWorkbenchProfiles,
  listWorkbenchCliProviders
} from '@/api/agentWorkbench'

const router = useRouter()

const profiles = ref([])
const loading = ref(false)
const cliProviders = ref([])
const error = ref('')
const form = reactive({
  name: '',
  workspaceDir: '',
  cliProvider: '',
  persona: '',
  duties: '',
  rules: ''
})

const canPickDirectory = Boolean(window.electronAPI?.dialog?.selectDirectory)
const canCreate = computed(
  () => Boolean(form.name.trim() && form.workspaceDir.trim() && form.cliProvider)
)

const getAvatar = (profile) => String(profile?.name || profile?.id || '角色').trim().slice(0, 2).toUpperCase()
const getAvatarUrl = (profile) => String(profile?.avatar_url || profile?.avatar?.url || '').trim()

const profileSummary = (profile) => {
  const cli = String(profile?.cli_provider || '').trim()
  const duties = String(profile?.duties || profile?.core_goal || '').trim()
  return [cli ? `CLI ${cli}` : '未绑定 CLI', duties].filter(Boolean).join(' · ')
}

const fetchProfiles = async () => {
  const data = await listAgentWorkbenchProfiles()
  profiles.value = Array.isArray(data?.profiles) ? data.profiles : []
}

const fetchCliProviders = async () => {
  const data = await listWorkbenchCliProviders()
  cliProviders.value = Array.isArray(data?.providers) ? data.providers : []
  if (!form.cliProvider) {
    const preferred =
      cliProviders.value.find((item) => item.id === 'codex' && item.callable) ||
      cliProviders.value.find((item) => item.callable)
    if (preferred?.id) form.cliProvider = preferred.id
  }
}

const refreshAll = async () => {
  loading.value = true
  error.value = ''
  try {
    await Promise.all([fetchProfiles(), fetchCliProviders()])
  } catch (err) {
    console.error('refresh role manager failed', err)
    error.value = err?.response?.data?.message || err?.message || '刷新失败'
  } finally {
    loading.value = false
  }
}

const workspacePickerOpen = ref(false)
const openWorkspacePicker = () => { workspacePickerOpen.value = true }
const applyWorkspace = (path) => { form.workspaceDir = String(path || '') }

const pickWorkspace = async () => {
  try {
    const selected = await window.electronAPI.dialog.selectDirectory({
      title: '选择角色工作区',
      buttonLabel: '使用此目录'
    })
    if (selected) form.workspaceDir = selected
  } catch (err) {
    message.warning('选择目录失败，可手动填写绝对路径')
  }
}

const openConfig = (agentId) => {
  const id = String(agentId || '').trim()
  if (!id) return
  router.push(`/agent-management/${encodeURIComponent(id)}`)
}

const createProfile = async () => {
  if (!canCreate.value) return
  loading.value = true
  error.value = ''
  try {
    const data = await createAgentWorkbenchProfile({
      name: form.name.trim(),
      workspace_dir: form.workspaceDir.trim(),
      cli_provider: form.cliProvider,
      persona: form.persona.trim(),
      duties: form.duties.trim(),
      rules: form.rules.trim()
    })
    const id = String(data?.profile?.id || '').trim()
    message.success('角色已创建')
    if (id) {
      router.push(`/agent-management/${encodeURIComponent(id)}`)
      return
    }
    await fetchProfiles()
  } catch (err) {
    console.error('create profile failed', err)
    error.value = err?.response?.data?.message || err?.message || '创建失败'
  } finally {
    loading.value = false
  }
}

const goWorkbench = () => router.push('/multi-agent')

onMounted(refreshAll)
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

.agent-manager-page {
  min-height: 100vh;
  padding: 24px;
  box-sizing: border-box;
  color: #222a2e;
  background: transparent;
}

.manager-header {
  display: flex;
  justify-content: space-between;
  gap: 16px;
  align-items: flex-start;
  margin-bottom: 20px;
}

.manager-heading {
  display: flex;
  align-items: flex-start;
  gap: 16px;
  min-width: 0;
}

.page-back {
  flex: 0 0 auto;
  height: 34px;
  margin-top: 2px;
  padding: 0 12px;
  border: 1px solid rgba(150, 120, 60, 0.42);
  background: rgba(248, 246, 237, 0.7);
  color: #74551d;
  font: 700 12px/1 ui-monospace, Consolas, monospace;
  letter-spacing: 0.04em;
  cursor: pointer;
}

.page-back:hover {
  background: rgba(255, 248, 225, 0.95);
}

.manager-header h1 {
  margin: 0 0 8px;
}

.manager-header p,
.muted,
small {
  color: rgba(24, 43, 78, 0.74);
}

code {
  color: #2f6fa8;
}

.header-actions {
  display: flex;
  gap: 10px;
  align-items: center;
}

.create-card {
  display: grid;
  gap: 14px;
  margin-bottom: 18px;
  padding: 16px;
  border: 1px solid rgba(150, 120, 60, 0.3);
  border-radius: 16px;
  background: rgba(247, 249, 250, 0.86);
}

.create-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}

.field-label {
  display: grid;
  gap: 6px;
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
:global(#app .agent-manager-page select.field) {
  background: #f7fafd !important;
  color: #162b4f !important;
}

:global(#app .agent-manager-page textarea.field) {
  background: #f7fafd !important;
  color: #162b4f !important;
  border-color: rgba(150, 120, 60, 0.34) !important;
}

.workspace-row {
  display: flex;
  gap: 8px;
}

.create-actions {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
}

.hint {
  font-size: 12px;
  color: rgba(24, 43, 78, 0.6);
}

.role-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(300px, 1fr));
  gap: 14px;
}

.role-card {
  display: flex;
  gap: 12px;
  align-items: center;
  text-align: left;
  border: 1px solid rgba(150, 120, 60, 0.3);
  border-radius: 16px;
  background: rgba(247, 249, 250, 0.88);
  color: inherit;
  padding: 14px;
  cursor: pointer;
}

.role-card:hover {
  border-color: rgba(97, 173, 255, 0.45);
}

.avatar {
  width: 44px;
  height: 44px;
  border-radius: 14px;
  display: grid;
  place-items: center;
  background: rgba(47, 127, 212, 0.25);
  overflow: hidden;
  flex: 0 0 auto;
  font-weight: 700;
}

.avatar.image img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}

.role-text {
  display: grid;
  gap: 4px;
  min-width: 0;
  flex: 1;
}

.role-text strong,
.role-text small {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.open-hint {
  color: #2f6fa8;
  font-weight: 700;
  flex: 0 0 auto;
}

.primary-button,
.secondary-button {
  border: none;
  border-radius: 999px;
  padding: 8px 14px;
  cursor: pointer;
  font-weight: 700;
  display: inline-flex;
  gap: 6px;
  align-items: center;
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

.empty-box,
.error-banner {
  padding: 12px 14px;
  border-radius: 12px;
}

.empty-box {
  border: 1px dashed rgba(150, 120, 60, 0.32);
  color: rgba(24, 43, 78, 0.74);
  grid-column: 1 / -1;
}

.error-banner {
  background: rgba(180, 60, 70, 0.12);
  color: #9c2a34;
  border: 1px solid rgba(180, 60, 70, 0.26);
  margin-bottom: 12px;
}

button:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

@media (max-width: 860px) {
  .create-grid {
    grid-template-columns: 1fr;
  }
}
</style>
