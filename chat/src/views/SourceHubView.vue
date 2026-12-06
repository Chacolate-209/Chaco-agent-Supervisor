<template>
  <div class="source-hub-view">
    <!-- Source intake console -->
    <template v-if="!activeChannelId">
      <div class="hub-stage">
        <header class="hub-header">
          <div class="hub-leading">
            <PageBackLink inline />
            <div class="hub-brand">
              <span class="hub-sigil">源</span>
              <span>
                <b>信源接入台</b>
                <small>SOURCE INTAKE DESK</small>
              </span>
            </div>
          </div>
          <div class="top-tools">
            <button type="button" class="tool" @click="openProfileEditor">关注画像</button>
            <button type="button" class="tool" @click="openPlugins">插件</button>
            <button type="button" class="tool" @click="goWeekly">本周报告</button>
            <button type="button" class="tool primary" @click="goWarehouse">历史档案</button>
          </div>
        </header>

        <div class="hub-board">
          <section class="active-source">
            <div class="source-code">SOURCE / {{ String(activeIndex + 1).padStart(2, '0') }}</div>
            <div class="source-emblem" :data-id="currentMeta?.id">{{ currentMeta?.icon }}</div>
            <div class="source-summary">
              <span>{{ currentDetail.eyebrow }}</span>
              <h1>{{ currentMeta?.name }}</h1>
              <p>{{ currentDetail.description }}</p>
            </div>
            <dl class="source-stats">
              <div><dt>采集方式</dt><dd>{{ currentDetail.mode }}</dd></div>
              <div><dt>处理去向</dt><dd>统一收集箱</dd></div>
              <div><dt>接入状态</dt><dd class="online">可用</dd></div>
            </dl>
            <button type="button" class="enter-main" @click="enterCurrent">
              <span>打开 {{ currentMeta?.name }}</span><b>↗</b>
            </button>
          </section>

          <nav class="source-register" aria-label="信源列表">
            <header>
              <span>已接入信源</span>
              <small>{{ channels.length }} CHANNELS</small>
            </header>
            <button
              v-for="(ch, idx) in channels"
              :key="ch.id"
              type="button"
              class="source-row"
              :class="{ active: idx === activeIndex }"
              @click="activeIndex = idx"
              @dblclick="enterChannel(ch)"
            >
              <span class="source-row__index">{{ String(idx + 1).padStart(2, '0') }}</span>
              <span class="source-row__icon">{{ ch.icon }}</span>
              <span class="source-row__copy"><b>{{ ch.name }}</b><small>{{ channelDetails[ch.id]?.short }}</small></span>
              <i></i>
            </button>
            <p class="register-hint">单击查看信源信息，双击直接进入。</p>
          </nav>
        </div>

        <footer class="hub-footer">
          <span><i></i> 所有资料先进入本周报告，勾选感兴趣的内容后再推送仓库。</span>
          <span>← → 切换 · Enter 进入</span>
        </footer>
      </div>
    </template>

    <!-- Fixed channel workspace -->
    <template v-else>
      <div class="plugin-workspace" :class="{ 'is-fullscreen': activeChannelId === 'topic_news' }">
        <div v-if="activeChannelId !== 'topic_news'" class="workspace-bar">
          <button type="button" class="back-btn" @click="backToHub">←</button>
          <strong class="ws-name">{{ currentMeta?.name || activeChannelId }}</strong>
        </div>
        <div v-else class="workspace-float-back">
          <button type="button" class="back-btn compact" @click="backToHub">←</button>
        </div>
        <div class="workspace-body">
          <component :is="channelComponent" :plugin-id="activeChannelId" />
        </div>
      </div>
    </template>

    <a-modal
      v-model:open="openProfile"
      title="画像"
      ok-text="保存"
      cancel-text="取消"
      :confirm-loading="savingProfile"
      width="640px"
      @ok="submitProfile"
    >
      <div class="profile-form">
        <label class="field"><span>目标</span><input v-model="profileForm.goal" type="text" /></label>
        <label class="field"><span>兴趣</span><input v-model="profileForm.interestsText" type="text" placeholder="逗号分隔" /></label>
        <label class="field"><span>技能</span><input v-model="profileForm.skillsText" type="text" placeholder="逗号分隔" /></label>
        <label class="field"><span>排除</span><input v-model="profileForm.excludeText" type="text" placeholder="逗号分隔" /></label>
      </div>
    </a-modal>

    <a-modal v-model:open="pluginOpen" title="信源插件" :footer="null" width="720px">
      <div class="plugin-manager">
        <div class="plugin-manager-bar">
          <label class="plugin-install">
            <input type="file" accept=".zip" :disabled="pluginBusy" @change="installPlugin" />
            <span>安装插件 zip</span>
          </label>
          <button type="button" class="plugin-link" @click="downloadTemplate">下载模板</button>
          <button type="button" class="plugin-link" :disabled="pluginBusy" @click="refreshPlugins">刷新</button>
        </div>
        <div v-for="row in pluginRows" :key="row.plugin_id" class="plugin-row">
          <div class="plugin-row-main">
            <strong>{{ row.name || row.plugin_id }}</strong>
            <small>
              {{ row.plugin_id }} · {{ row.version || '—' }} ·
              {{ row.builtin ? '内置' : '已安装' }} · {{ row.status || 'ready' }}
            </small>
          </div>
          <div class="plugin-row-actions">
            <button type="button" class="plugin-link" @click="openPlugin(row)">打开</button>
            <button type="button" class="plugin-link" :disabled="pluginBusy" @click="togglePlugin(row)">
              {{ row.enabled ? '停用' : '启用' }}
            </button>
            <button v-if="!row.builtin" type="button" class="plugin-link danger" :disabled="pluginBusy" @click="removePlugin(row)">
              卸载
            </button>
          </div>
        </div>
        <p v-if="!pluginRows.length" class="plugin-empty">还没有可用的插件</p>
      </div>
    </a-modal>
  </div>
</template>

<script setup>
import PageBackLink from '@/components/PageBackLink.vue'
import { computed, defineAsyncComponent, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { message } from 'ant-design-vue'
import {
  getSourceHubProfile,
  installSourceHubPlugin,
  listSourceHubPlugins,
  saveSourceHubProfile,
  setSourceHubPluginEnabled,
  uninstallSourceHubPlugin
} from '@/api/sourceHub'
import { SOURCE_CHANNELS, getChannel } from '@/sourceHub/channelCatalog'

const TopicNewsView = defineAsyncComponent(() => import('@/views/TopicNewsView.vue'))
const GithubView = defineAsyncComponent(() => import('@/views/sourceHub/GithubView.vue'))
const BilibiliView = defineAsyncComponent(() => import('@/views/sourceHub/BilibiliView.vue'))
const SkillsView = defineAsyncComponent(() => import('@/views/sourceHub/SkillsView.vue'))
const PluginWorkspaceView = defineAsyncComponent(() => import('@/views/sourceHub/PluginWorkspaceView.vue'))

const CHANNEL_COMPONENTS = {
  topic_news: TopicNewsView,
  github: GithubView,
  bilibili: BilibiliView,
  skills: SkillsView
}

const route = useRoute()
const router = useRouter()

const channels = SOURCE_CHANNELS
const channelDetails = {
  topic_news: {
    eyebrow: '专题追踪与摘要',
    short: '定向获取行业与主题动态',
    description: '围绕指定主题持续整理新闻、趋势和关键事件，形成可以复核和归档的资料。',
    mode: '主题订阅'
  },
  github: {
    eyebrow: '开源项目观察',
    short: '跟踪仓库、版本与技术变化',
    description: '关注代码仓库、版本发布和项目动向，把值得保留的技术信息送入统一收集箱。',
    mode: '仓库跟踪'
  },
  bilibili: {
    eyebrow: '视频内容采集',
    short: '保存视频资料与学习线索',
    description: '从视频内容中保留标题、摘要与相关资料，供后续学习、判断和知识归档。',
    mode: '人工收录'
  },
  skills: {
    eyebrow: '能力资源整理',
    short: '发现并管理可复用技能',
    description: '集中查看可用技能及其来源，为主管和工作角色补充可复用的任务能力。',
    mode: '能力目录'
  }
}
const activeIndex = ref(0)

const openProfile = ref(false)
const savingProfile = ref(false)
const profileForm = ref({
  goal: '',
  interestsText: '',
  skillsText: '',
  excludeText: ''
})

// Support both new fixed routes and legacy /source-hub/:pluginId
const activeChannelId = computed(() => {
  const name = String(route.name || '')
  if (name === 'source-hub-topic-news') return 'topic_news'
  if (name === 'source-hub-github') return 'github'
  if (name === 'source-hub-bilibili') return 'bilibili'
  if (name === 'source-hub-skills') return 'skills'
  if (name === 'source-hub-plugin-view') return String(route.params.pluginId || '').trim()
  const legacy = String(route.params.pluginId || route.params.channelId || '').trim()
  if (legacy === 'topic_news' || legacy === 'github' || legacy === 'bilibili' || legacy === 'skills') return legacy
  return ''
})

const isGenericPlugin = computed(
  () => Boolean(activeChannelId.value) && !CHANNEL_COMPONENTS[activeChannelId.value]
)
const currentMeta = computed(() => {
  if (isGenericPlugin.value) return null
  return getChannel(activeChannelId.value) || channels[activeIndex.value] || null
})
const currentDetail = computed(() => channelDetails[currentMeta.value?.id] || channelDetails.topic_news)
const channelComponent = computed(
  () => CHANNEL_COMPONENTS[activeChannelId.value] || (isGenericPlugin.value ? PluginWorkspaceView : null)
)

// Plugin manager
const pluginOpen = ref(false)
const pluginBusy = ref(false)
const pluginRows = ref([])

const refreshPlugins = async () => {
  pluginBusy.value = true
  try {
    const result = await listSourceHubPlugins({ include_disabled: true })
    pluginRows.value = Array.isArray(result?.plugins) ? result.plugins : []
  } catch (error) {
    message.error(error?.response?.data?.error || error?.message || '读取插件失败')
  } finally {
    pluginBusy.value = false
  }
}

const openPlugins = () => {
  pluginOpen.value = true
  refreshPlugins()
}

const installPlugin = async (event) => {
  const file = event?.target?.files?.[0]
  if (!file) return
  pluginBusy.value = true
  try {
    const result = await installSourceHubPlugin(file)
    message.success(`已安装 ${result?.plugin_id || ''}（${result?.status || 'ok'}）`)
    await refreshPlugins()
  } catch (error) {
    message.error(error?.response?.data?.error || error?.message || '安装失败')
  } finally {
    if (event?.target) event.target.value = ''
    pluginBusy.value = false
  }
}

const togglePlugin = async (row) => {
  try {
    await setSourceHubPluginEnabled(row.plugin_id, !row.enabled)
    await refreshPlugins()
  } catch (error) {
    message.error(error?.response?.data?.error || error?.message || '操作失败')
  }
}

const removePlugin = async (row) => {
  if (row.builtin) return
  if (!window.confirm(`卸载插件 ${row.name || row.plugin_id}？`)) return
  try {
    await uninstallSourceHubPlugin(row.plugin_id)
    message.success('已卸载')
    await refreshPlugins()
  } catch (error) {
    message.error(error?.response?.data?.error || error?.message || '卸载失败')
  }
}

const openPlugin = (row) => {
  pluginOpen.value = false
  const builtin = getChannel(row.plugin_id)
  if (row.builtin && builtin) {
    router.push({ name: builtin.routeName })
    return
  }
  router.push({ name: 'source-hub-plugin-view', params: { pluginId: row.plugin_id } })
}

const downloadTemplate = () => {
  window.open('/api/source-hub/plugins/template.zip', '_blank')
}

const splitCsv = (text) =>
  String(text || '')
    .split(/[,，\n]/)
    .map((p) => p.trim())
    .filter(Boolean)

const goWeekly = () => {
  router.push({ name: 'source-hub-weekly' })
}
const goWarehouse = () => {
  router.push({ name: 'source-hub-warehouse' })
}


const enterChannel = (ch) => {
  if (!ch) return
  router.push({ name: ch.routeName })
}

const enterCurrent = () => enterChannel(channels[activeIndex.value])

const slideBy = (delta) => {
  activeIndex.value = Math.min(Math.max(activeIndex.value + delta, 0), channels.length - 1)
}

const backToHub = () => router.push({ name: 'source-hub' })

const openProfileEditor = async () => {
  try {
    const result = await getSourceHubProfile()
    const profile = result?.profile || {}
    profileForm.value = {
      goal: profile.goal || '',
      interestsText: (profile.core_interests || profile.interests || []).join(', '),
      skillsText: (profile.skills || []).join(', '),
      excludeText: (profile.exclude_topics || []).join(', ')
    }
    openProfile.value = true
  } catch (err) {
    message.error(err?.response?.data?.error || err?.message || '读取失败')
  }
}

const submitProfile = async () => {
  savingProfile.value = true
  try {
    const interests = splitCsv(profileForm.value.interestsText)
    await saveSourceHubProfile({
      goal: profileForm.value.goal,
      interests,
      core_interests: interests,
      skills: splitCsv(profileForm.value.skillsText),
      exclude_topics: splitCsv(profileForm.value.excludeText),
      interest_weights: Object.fromEntries(interests.map((item, idx) => [item, Math.max(0.35, 1 - idx * 0.1)]))
    })
    openProfile.value = false
    message.success('已保存')
  } catch (err) {
    message.error(err?.response?.data?.error || err?.message || '保存失败')
    return Promise.reject(err)
  } finally {
    savingProfile.value = false
  }
}

const onKey = (e) => {
  if (activeChannelId.value) return
  if (e.key === 'ArrowLeft') slideBy(-1)
  if (e.key === 'ArrowRight') slideBy(1)
  if (e.key === 'Enter') enterCurrent()
}

onMounted(() => {
  window.addEventListener('keydown', onKey)
  // sync carousel index if deep-linked later
  const id = activeChannelId.value
  if (id) {
    const idx = channels.findIndex((c) => c.id === id)
    if (idx >= 0) activeIndex.value = idx
  }
})

onBeforeUnmount(() => window.removeEventListener('keydown', onKey))
</script>

<style lang="less" scoped>
.source-hub-view {
  --t: rgba(245, 249, 255, 0.92);
  --line: rgba(120, 180, 255, 0.18);
  min-height: 100%;
  height: 100%;
  color: var(--t);
  box-sizing: border-box;
  background:
    radial-gradient(ellipse 80% 50% at 50% 0%, rgba(40, 80, 140, 0.22), transparent 55%),
    #070b14;
}

.hub-stage {
  min-height: 100%;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: 28px 16px 40px;
  position: relative;
  gap: 18px;
}

.top-tools {
  position: absolute;
  top: 16px;
  right: 16px;
  display: flex;
  gap: 8px;
  z-index: 5;
}

.tool {
  border: 1px solid var(--line);
  background: rgba(255, 255, 255, 0.04);
  color: var(--t);
  border-radius: 999px;
  padding: 6px 12px;
  font-size: 12px;
  cursor: pointer;
}

.carousel {
  width: min(960px, 100%);
  display: grid;
  grid-template-columns: 48px 1fr 48px;
  align-items: center;
  gap: 4px;
  touch-action: pan-y;
  user-select: none;
}

.track-wrap {
  overflow: hidden;
  height: 320px;
}

.track {
  display: flex;
  height: 100%;
  transition: transform 0.35s cubic-bezier(0.22, 1, 0.36, 1);
}

.slide {
  flex: 0 0 100%;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 12px;
  box-sizing: border-box;
}

.slide-face {
  width: min(280px, 78vw);
  height: 280px;
  border-radius: 28px;
  border: 1px solid rgba(140, 190, 255, 0.2);
  background: linear-gradient(160deg, rgba(28, 42, 72, 0.95), rgba(10, 14, 26, 0.98));
  box-shadow: 0 24px 60px rgba(0, 0, 0, 0.45);
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 18px;
  cursor: pointer;
  transform: scale(0.82);
  opacity: 0.4;
  transition: transform 0.35s ease, opacity 0.35s ease, border-color 0.2s ease;
}

.slide.active .slide-face {
  transform: scale(1);
  opacity: 1;
  border-color: rgba(120, 200, 255, 0.55);
}

.slide.near .slide-face {
  transform: scale(0.9);
  opacity: 0.65;
}

.slide-face[data-id='bilibili'] {
  background: linear-gradient(160deg, rgba(70, 24, 48, 0.95), rgba(14, 10, 22, 0.98));
}
.slide-face[data-id='github'] {
  background: linear-gradient(160deg, rgba(24, 36, 58, 0.95), rgba(8, 12, 20, 0.98));
}
.slide-face[data-id='topic_news'] {
  background: linear-gradient(160deg, rgba(20, 48, 72, 0.95), rgba(8, 14, 24, 0.98));
}

.slide-icon {
  width: 72px;
  height: 72px;
  border-radius: 20px;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 32px;
  font-weight: 700;
  background: rgba(255, 255, 255, 0.06);
}

.slide-name {
  font-size: 22px;
  font-weight: 600;
}

.nav {
  width: 44px;
  height: 44px;
  border-radius: 50%;
  border: 1px solid var(--line);
  background: rgba(255, 255, 255, 0.04);
  color: var(--t);
  font-size: 28px;
  cursor: pointer;
}
.nav:disabled { opacity: 0.25; cursor: default; }

.dots { display: flex; gap: 8px; }
.dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  border: 0;
  padding: 0;
  background: rgba(255, 255, 255, 0.18);
  cursor: pointer;
}
.dot.on {
  background: #7ec8ff;
  box-shadow: 0 0 0 3px rgba(126, 200, 255, 0.18);
}

.enter-main {
  min-width: 140px;
  height: 42px;
  border-radius: 999px;
  border: 1px solid rgba(120, 200, 255, 0.4);
  background: linear-gradient(135deg, rgba(214, 181, 100, 0.22), rgba(59, 130, 246, 0.32));
  color: var(--t);
  font-size: 14px;
  font-weight: 600;
  cursor: pointer;
}

.plugin-workspace {
  display: flex;
  flex-direction: column;
  min-height: calc(100vh - 80px);
  height: 100%;
  padding: 10px 12px 12px;
  box-sizing: border-box;
}
.plugin-workspace.is-fullscreen {
  padding: 0;
  position: relative;
}
.workspace-bar {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 10px;
}
.ws-name { font-size: 15px; }
.workspace-float-back {
  position: absolute;
  top: 10px;
  right: 12px;
  z-index: 20;
}
.back-btn {
  border: 1px solid var(--line);
  background: rgba(8, 14, 26, 0.72);
  color: var(--t);
  border-radius: 8px;
  padding: 6px 10px;
  cursor: pointer;
}
.back-btn.compact { font-size: 12px; }
.workspace-body {
  flex: 1;
  min-height: 0;
  border: 1px solid rgba(120, 180, 255, 0.1);
  border-radius: 12px;
  overflow: auto;
  background: rgba(8, 12, 20, 0.3);
}
.is-fullscreen .workspace-body {
  border: 0;
  border-radius: 0;
  background: transparent;
}

.drawer-tools { display: flex; gap: 8px; margin-bottom: 12px; }
.drawer-tools select, .drawer-tools input, .field input {
  border: 1px solid #d9d9d9;
  border-radius: 6px;
  padding: 6px 8px;
  flex: 1;
}
.mini {
  border: 1px solid #d9d9d9;
  background: #fff;
  border-radius: 6px;
  padding: 6px 10px;
  cursor: pointer;
}
.mat-list, .pick-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
  max-height: 360px;
  overflow: auto;
}
.mat-row {
  display: flex;
  gap: 8px;
  align-items: center;
  font-size: 13px;
  padding: 6px 0;
  border-bottom: 1px solid rgba(0,0,0,0.06);
}
.mat-title {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.mat-row em { font-style: normal; color: #888; font-size: 11px; }
.drawer-foot { margin-top: 12px; display: flex; justify-content: space-between; gap: 8px; }
.empty { color: #999; padding: 20px 0; font-size: 13px; }
.modal-hint { margin: 0 0 10px; color: rgba(0,0,0,0.65); font-size: 13px; }
.field { display: flex; flex-direction: column; gap: 6px; margin-bottom: 10px; font-size: 12px; }
.check-row { display: flex; gap: 8px; align-items: center; margin-bottom: 10px; font-size: 13px; }
.profile-form { display: flex; flex-direction: column; gap: 4px; }

.plugin-manager { display: flex; flex-direction: column; gap: 10px; }
.plugin-manager-bar { display: flex; align-items: center; gap: 12px; padding-bottom: 10px; border-bottom: 1px solid rgba(0, 0, 0, .08); }
.plugin-install { position: relative; overflow: hidden; display: inline-flex; align-items: center; padding: 6px 12px; border: 1px solid rgba(0, 0, 0, .18); border-radius: 6px; cursor: pointer; font-size: 13px; }
.plugin-install input { position: absolute; inset: 0; opacity: 0; cursor: pointer; }
.plugin-link { background: transparent; border: 0; color: #1b6e63; cursor: pointer; font-size: 13px; padding: 4px 6px; }
.plugin-link.danger { color: #c0392b; }
.plugin-row { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 10px 0; border-bottom: 1px dashed rgba(0, 0, 0, .08); }
.plugin-row-main { display: flex; flex-direction: column; gap: 3px; min-width: 0; }
.plugin-row-main small { color: #888; font-size: 11px; }
.plugin-row-actions { display: flex; gap: 2px; }
.plugin-empty { color: #999; font-size: 13px; padding: 12px 0; }

@media (max-width: 640px) {
  .track-wrap { height: 260px; }
  .slide-face { height: 230px; }
}

@import "../styles/command/pages/source-hub.less";
</style>
