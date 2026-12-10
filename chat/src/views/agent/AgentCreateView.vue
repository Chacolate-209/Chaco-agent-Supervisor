<template>
  <div class="agent-manager-page">
    <header class="manager-header">
      <div class="manager-heading">
        <button class="page-back" type="button" title="返回角色工作台" @click="goWorkbench">← 角色工作台</button>
        <div>
          <h1>角色管理</h1>
          <p>查看和配置已有角色。</p>
        </div>
      </div>
      <div class="header-actions">
        <button class="primary-button" type="button" @click="goRoleCreation">
          <PlusOutlined />
          由主管创建
        </button>
        <button class="secondary-button" type="button" :disabled="loading" @click="refreshAll">
          <ReloadOutlined />
          刷新
        </button>
      </div>
    </header>

    <main class="manager-layout">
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
  </div>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { PlusOutlined, ReloadOutlined } from '@ant-design/icons-vue'
import { listAgentWorkbenchProfiles } from '@/api/agentWorkbench'

const router = useRouter()

const profiles = ref([])
const loading = ref(false)
const error = ref('')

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

const refreshAll = async () => {
  loading.value = true
  error.value = ''
  try {
    await fetchProfiles()
  } catch (err) {
    console.error('refresh role manager failed', err)
    error.value = err?.response?.data?.message || err?.message || '刷新失败'
  } finally {
    loading.value = false
  }
}

const openConfig = (agentId) => {
  const id = String(agentId || '').trim()
  if (!id) return
  router.push(`/agent-management/${encodeURIComponent(id)}`)
}

const goRoleCreation = () => router.push({ name: 'intact', query: { createRole: '1' } })
const goWorkbench = () => router.push('/multi-agent')

onMounted(refreshAll)
</script>

<style scoped>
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

.header-actions {
  display: flex;
  gap: 10px;
  align-items: center;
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

</style>
