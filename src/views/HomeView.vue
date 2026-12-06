<template>
  <main class="home-command" :style="{ '--home-backdrop': `url(${commandRoomBackdrop})` }">
    <section class="deck-stage" aria-label="主页概览">
      <header class="system-mark">
        <span class="system-mark__sigil" aria-hidden="true">C</span>
        <b>CHACO</b>
      </header>

      <div class="deck-content">
        <HomePrompt :date-label="todayLabel" />
        <HomeAgenda :items="agenda" :ready="agendaReady" />
        <HomeSignal :count="pendingSources" :week="sourceWeek" />
      </div>

      <HomeStatus
        :active="activeTasks"
        :queued="queuedTasks"
        :dispatch="dispatchQueued"
        :runtime-ready="runtimeReady"
        :online="onlineWorkers"
        :worker-count="workers?.length ?? null"
      />
    </section>

    <div class="companion-bay">
      <HomeWorkerDock />
    </div>

    <nav class="command-deck" aria-labelledby="home-menu">
      <div class="command-menu">
        <h2 id="home-menu">指挥中心</h2>
        <RouterLink
          v-for="(item, index) in navigationItems"
          :key="item.to"
          :to="item.to"
          class="command-entry"
          :class="{ 'command-entry--primary': item.primary }"
          :style="{ '--entry-index': index }"
        >
          <component :is="item.icon" class="command-entry__icon" aria-hidden="true" />
          <span>{{ item.label }}</span>
          <ArrowRightOutlined class="command-entry__arrow" aria-hidden="true" />
        </RouterLink>
      </div>
    </nav>
  </main>
</template>

<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { RouterLink } from 'vue-router'
import {
  AlertOutlined,
  ApartmentOutlined,
  ArrowRightOutlined,
  CalendarOutlined,
  CommentOutlined,
  FolderOpenOutlined,
  SettingOutlined,
  UserOutlined
} from '@ant-design/icons-vue'

import api from '@/api'
import { listChildren } from '@/api/children'
import { getWeeklyReport } from '@/api/sourceHub'
import HomeAgenda from '@/components/home/HomeAgenda.vue'
import HomePrompt from '@/components/home/HomePrompt.vue'
import HomeSignal from '@/components/home/HomeSignal.vue'
import HomeStatus from '@/components/home/HomeStatus.vue'
import HomeWorkerDock from '@/components/home/HomeWorkerDock.vue'
import commandRoomBackdrop from '@/assets/home/command-room-background-v2.png'

const clock = ref(new Date())
const schedule = ref(null)
const runtime = ref(null)
const workers = ref(null)
const pendingSources = ref(0)
const sourceWeek = ref('')
let refreshTimer
let refreshing = false

const todayLabel = computed(() => clock.value.toLocaleDateString('zh-CN', {
  month: 'long',
  day: 'numeric',
  weekday: 'long'
}))
const agendaReady = computed(() => schedule.value !== null)
const agenda = computed(() => {
  const time = clock.value.toTimeString().slice(0, 5)
  return (schedule.value ?? [])
    .filter((item) => item.status === 'pending' && item.time >= time)
    .sort((a, b) => a.time.localeCompare(b.time))
})
const runtimeReady = computed(() => runtime.value !== null)
const laneStats = computed(() => Object.values(runtime.value?.execution_lanes ?? {}))
const activeTasks = computed(() =>
  laneStats.value.reduce((total, lane) => total + Number(lane?.active_tasks || 0), 0)
  + Number(runtime.value?.task_processor_dispatch?.active_tasks || 0)
)
const queuedTasks = computed(() =>
  laneStats.value.reduce((total, lane) => total + Number(lane?.queue_size || 0), 0)
)
const dispatchQueued = computed(() => Number(runtime.value?.task_processor_dispatch?.queue_size || 0))
const onlineWorkers = computed(() => (workers.value ?? []).filter((worker) => {
  const stamp = worker?.last_heartbeat?.at || worker?.last_probe?.at || ''
  const lastSeen = Date.parse(stamp)
  return Number.isFinite(lastSeen) && clock.value.getTime() - lastSeen < 10 * 60 * 1000
}).length)

async function loadDashboard() {
  if (refreshing || document.hidden) return
  refreshing = true
  clock.value = new Date()
  const quiet = { suppressErrorToast: true }
  try {
    await Promise.allSettled([
      api.get('/charts/schedule-timeline', quiet).then((result) => {
        if (Array.isArray(result?.data)) schedule.value = result.data
      }),
      api.get('/home/runtime-queues', quiet).then((result) => {
        if (result?.data) runtime.value = result.data
      }),
      listChildren(quiet).then((result) => {
        if (Array.isArray(result?.children)) workers.value = result.children
      }),
      getWeeklyReport({}, quiet).then((result) => {
        if (!Array.isArray(result?.channels)) return
        sourceWeek.value = result.week
        pendingSources.value = result.channels.reduce((total, group) =>
          total + group.items.filter((item) => !item.pushed_at).length, 0)
      })
    ])
  } finally {
    refreshing = false
  }
}

onMounted(() => {
  void loadDashboard()
  refreshTimer = window.setInterval(loadDashboard, 45000)
  document.addEventListener('visibilitychange', loadDashboard)
})

onUnmounted(() => {
  window.clearInterval(refreshTimer)
  document.removeEventListener('visibilitychange', loadDashboard)
})

const navigationItems = [
  { label: '与主管对话', to: '/intact', icon: CommentOutlined, primary: true },
  { label: '日程安排', to: '/schedule', icon: CalendarOutlined },
  { label: '角色工作台', to: '/multi-agent', icon: ApartmentOutlined },
  { label: '文件仓库', to: '/workspace', icon: FolderOpenOutlined },
  { label: '信源中心', to: '/source-hub', icon: AlertOutlined },
  { label: '系统设置', to: '/settings', icon: SettingOutlined },
  { label: '个人数据', to: '/profile', icon: UserOutlined }
]
</script>

<style lang="less" scoped>
@import "../styles/command/pages/home.less";
</style>
