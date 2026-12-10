<template>
  <div class="workbench-floor-page">
    <header class="floor-header">
      <div class="floor-heading">
        <button class="page-back" type="button" title="返回首页" @click="goHome">← 首页</button>
        <div class="floor-title">
          <span class="floor-kicker">角色与任务</span>
          <h1>角色工作台</h1>
          <p>把角色放到工位，然后交代任务或设置定时执行。</p>
        </div>
      </div>
      <div class="floor-summary" aria-label="运行概况">
        <span><b>{{ summary.running }}</b> 执行中</span>
        <span><b>{{ summary.queued }}</b> 等待中</span>
        <span><b>{{ summary.scheduled }}</b> 定时任务</span>
        <button type="button" class="floor-icon-button" :disabled="loading" title="刷新" @click="refreshAll">↻</button>
      </div>
    </header>

    <div class="floor-layout">
      <main class="station-canvas">
        <div class="canvas-grid" aria-hidden="true"></div>
        <div class="canvas-rail top" aria-hidden="true"><span>工位</span></div>
        <section
          v-for="station in stations"
          :key="station.id"
          class="workstation"
          :class="[stationStatus(station), { occupied: Boolean(station.role_id), 'drop-ready': dragOverStation === station.id }]"
          :style="stationStyle(station)"
          @dragover.prevent="dragOverStation = station.id"
          @dragleave="dragOverStation = ''"
          @drop.prevent="dropRole(station, $event)"
          @dblclick="openStationRole(station)"
        >
          <header class="station-head">
            <span class="station-index">{{ station.id.replace('station-', '') }}</span>
            <strong>{{ station.label }}</strong>
            <span class="station-light"></span>
          </header>

          <template v-if="profileForStation(station)">
            <div class="station-role">
              <span class="station-avatar" :class="{ image: avatarUrl(profileForStation(station)) }">
                <img v-if="avatarUrl(profileForStation(station))" :src="avatarUrl(profileForStation(station))" :alt="profileForStation(station).name" />
                <span v-else>{{ avatarText(profileForStation(station)) }}</span>
              </span>
              <div class="station-role-copy">
                <strong>{{ profileForStation(station).name }}</strong>
                <small>{{ statusLabel(stationStatus(station)) }}</small>
              </div>
            </div>
            <div class="station-task">
              <span>{{ currentTask(station) }}</span>
              <small v-if="scheduleDescription(profileForStation(station))">◷ {{ scheduleDescription(profileForStation(station)) }}</small>
            </div>
            <footer class="station-actions">
              <button type="button" @click.stop="openAssignment(station, profileForStation(station), 'immediate')">开始任务</button>
              <button type="button" @click.stop="openAssignment(station, profileForStation(station), 'schedule')">设置定时</button>
              <button type="button" class="quiet" title="移出工位" @click.stop="removeFromStation(station)">×</button>
            </footer>
          </template>
          <button v-else type="button" class="empty-station" @click="selectEmptyStation(station)">
            <span>＋</span>
            <strong>拖入角色</strong>
            <small>也可以点击选择</small>
          </button>
        </section>

        <div v-if="!stations.length && !loading" class="floor-empty">工位布局尚未初始化。</div>
        <footer class="canvas-footer">
          <span>双击角色查看对话</span>
          <span>同一角色一次只执行一个任务</span>
        </footer>
      </main>

      <aside class="role-rail">
        <header class="role-rail-head">
          <div>
            <h2>角色栏</h2>
          </div>
          <button type="button" class="manage-role-button" @click="goRoleManagement">管理角色</button>
        </header>
        <label class="role-search">
          <span>⌕</span>
          <input v-model.trim="searchText" type="search" placeholder="搜索角色或职责" />
        </label>
        <div class="role-list">
          <article
            v-for="profile in filteredProfiles"
            :key="profile.id"
            class="role-card"
            :class="{ assigned: assignedStation(profile.id), selected: selectedEmptyStationId && selectedRoleId === profile.id }"
            draggable="true"
            @dragstart="startRoleDrag(profile, $event)"
            @dragend="finishRoleDrag"
            @click="chooseRoleForEmptyStation(profile)"
            @dblclick="openRole(profile.id)"
          >
            <span class="role-avatar" :class="{ image: avatarUrl(profile) }">
              <img v-if="avatarUrl(profile)" :src="avatarUrl(profile)" :alt="profile.name" />
              <span v-else>{{ avatarText(profile) }}</span>
            </span>
            <div class="role-card-main">
              <div class="role-name-row">
                <strong>{{ profile.name }}</strong>
                <span class="role-state" :class="roleStatus(profile.id)">{{ statusLabel(roleStatus(profile.id)) }}</span>
              </div>
              <p>{{ roleSubtitle(profile) }}</p>
              <div class="role-tags">
                <span v-for="provider in allowedProviders(profile).slice(0, 3)" :key="provider">{{ provider }}</span>
                <span v-if="profile.schedule?.enabled" class="scheduled-tag">定时</span>
              </div>
            </div>
            <span class="drag-mark">⋮⋮</span>
          </article>
          <div v-if="!filteredProfiles.length" class="role-empty">没有匹配的角色</div>
        </div>
        <button type="button" class="create-role-button" @click="goRoleCreation">＋ 创建角色</button>
      </aside>
    </div>

    <div v-if="assignmentOpen" class="assignment-mask" @click.self="closeAssignment">
      <section class="assignment-dialog">
        <header>
          <div>
            <span class="dialog-kicker">工位 {{ activeStation?.id?.replace('station-', '') }}</span>
            <h2>安排 {{ activeRole?.name }}</h2>
          </div>
          <button type="button" class="dialog-close" @click="closeAssignment">×</button>
        </header>

        <div class="assignment-tabs">
          <button type="button" :class="{ active: assignmentMode === 'immediate' }" @click="assignmentMode = 'immediate'">现在执行</button>
          <button type="button" :class="{ active: assignmentMode === 'schedule' }" @click="assignmentMode = 'schedule'">定时执行</button>
        </div>

        <div v-if="assignmentMode === 'immediate'" class="assignment-form">
          <label class="wide-field">
            <span>本次任务</span>
            <textarea v-model.trim="taskForm.message" rows="5" placeholder="说明要完成什么、交付什么，以及需要注意的条件。"></textarea>
          </label>
          <p class="mode-help wide-field">
            使用绑定 CLI：{{ activeRole?.cli_provider || '未绑定' }} · 工作区：{{ activeRole?.workspace_root || '-' }}
          </p>
        </div>

        <div v-else class="assignment-form schedule-form">
          <label>
            <span>周期</span>
            <select v-model="scheduleForm.schedule_type">
              <option value="weekly">每周</option>
              <option value="daily">每天</option>
              <option value="interval">固定间隔</option>
              <option value="once">仅运行一次</option>
            </select>
          </label>
          <label v-if="scheduleForm.schedule_type === 'weekly'">
            <span>星期</span>
            <select v-model.number="scheduleForm.weekday">
              <option v-for="day in weekdays" :key="day.value" :value="day.value">{{ day.label }}</option>
            </select>
          </label>
          <label v-if="['daily', 'weekly'].includes(scheduleForm.schedule_type)">
            <span>启动时间</span>
            <input v-model="scheduleForm.time" type="time" />
          </label>
          <label v-if="scheduleForm.schedule_type === 'interval'">
            <span>间隔分钟</span>
            <input v-model.number="scheduleForm.interval_minutes" type="number" min="5" step="5" />
          </label>
          <label v-if="scheduleForm.schedule_type === 'interval'">
            <span>首次启动</span>
            <input v-model="scheduleForm.start_at" type="datetime-local" />
          </label>
          <label v-if="scheduleForm.schedule_type === 'once'" class="wide-field">
            <span>启动时间</span>
            <input v-model="scheduleForm.run_at" type="datetime-local" />
          </label>
          <label class="wide-field">
            <span>定时任务</span>
            <textarea v-model.trim="scheduleForm.message" rows="4" placeholder="到点后发送给角色的任务说明。"></textarea>
          </label>
          <label class="schedule-enabled wide-field">
            <input v-model="scheduleForm.enabled" type="checkbox" />
            <span>启用这个定时任务</span>
          </label>
        </div>

        <footer class="dialog-actions">
          <button type="button" class="secondary" :disabled="submitting" @click="assignOnly">只放到工位</button>
          <button type="button" class="primary" :disabled="!canSubmit || submitting" @click="submitAssignment">
            {{ submitting ? '正在保存…' : assignmentMode === 'schedule' ? '保存定时任务' : '开始任务' }}
          </button>
        </footer>
      </section>
    </div>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { message } from 'ant-design-vue'
import {
  assignAgentWorkbenchStation,
  createAgentWorkbenchRun,
  getAgentWorkbenchBoard,
  listAgentWorkbenchProfiles,
  listAgentWorkbenchRuns,
  listWorkbenchCliProviders,
  updateAgentWorkbenchProfile
} from '@/api/agentWorkbench'

const router = useRouter()
const profiles = ref([])
const stations = ref([])
const runs = ref([])
const providers = ref([])
const loading = ref(false)
const submitting = ref(false)
const searchText = ref('')
const dragOverStation = ref('')
const draggedRoleId = ref('')
const assignmentOpen = ref(false)
const assignmentMode = ref('immediate')
const activeStation = ref(null)
const activeRole = ref(null)
const selectedEmptyStationId = ref('')
const selectedRoleId = ref('')
let pollTimer = null

const weekdays = [
  { value: 0, label: '星期一' }, { value: 1, label: '星期二' }, { value: 2, label: '星期三' },
  { value: 3, label: '星期四' }, { value: 4, label: '星期五' }, { value: 5, label: '星期六' },
  { value: 6, label: '星期日' }
]

const taskForm = reactive({ message: '', task_goal_id: '', execution_mode: 'collaborative', cli_provider: '' })
const scheduleForm = reactive({
  enabled: true, schedule_type: 'weekly', weekday: 0, time: '09:00', interval_minutes: 60,
  start_at: '', run_at: '', message: ''
})

const normalizeList = (value) => Array.isArray(value) ? value.map((item) => String(item || '').trim()).filter(Boolean) : []
const avatarUrl = (profile) => String(profile?.avatar_url || profile?.avatar?.url || '').trim()
const avatarText = (profile) => String(profile?.name || profile?.id || '角色').trim().slice(0, 2)

const filteredProfiles = computed(() => {
  const key = searchText.value.toLowerCase()
  if (!key) return profiles.value
  return profiles.value.filter((profile) => `${profile.name || ''} ${profile.persona || ''} ${profile.core_goal || ''}`.toLowerCase().includes(key))
})

const latestRunsByRole = computed(() => {
  const map = new Map()
  for (const run of runs.value) {
    const key = String(run.agent_id || '')
    if (!key) continue
    const current = map.get(key)
    const stamp = String(run.updated_at || run.created_at || '')
    const currentStamp = String(current?.updated_at || current?.created_at || '')
    if (!current || stamp > currentStamp) map.set(key, run)
  }
  return map
})

const summary = computed(() => {
  let running = 0
  let queued = 0
  for (const station of stations.value) {
    const status = stationStatus(station)
    if (status === 'running') running += 1
    if (status === 'queued') queued += 1
  }
  return { running, queued, scheduled: profiles.value.filter((item) => item.schedule?.enabled).length }
})

const activeRoleGoals = computed(() => Array.isArray(activeRole.value?.task_goals) ? activeRole.value.task_goals : [])
const activeRoleProviders = computed(() => {
  const allowed = new Set(normalizeList(activeRole.value?.allowed_cli_providers))
  return providers.value.filter((item) => item.enabled && item.callable && allowed.has(String(item.id)))
})
const canSubmit = computed(() => assignmentMode.value === 'schedule'
  ? Boolean(!scheduleForm.enabled || (scheduleForm.message && validScheduleTime()))
  : Boolean(taskForm.message))

const profileForStation = (station) => profiles.value.find((item) => String(item.id) === String(station.role_id)) || null
const assignedStation = (roleId) => stations.value.find((item) => String(item.role_id) === String(roleId)) || null
const latestRun = (roleId) => latestRunsByRole.value.get(String(roleId)) || null
const roleStatus = (roleId) => {
  const status = String(latestRun(roleId)?.status || '')
  if (['running', 'queued', 'failed'].includes(status)) return status
  return 'idle'
}
const stationStatus = (station) => station.role_id ? roleStatus(station.role_id) : 'empty'
const statusLabel = (status) => ({ empty: '空工位', idle: '空闲', running: '执行中', queued: '等待中', completed: '已完成', failed: '上次失败' }[status] || '空闲')
const currentTask = (station) => {
  const run = latestRun(station.role_id)
  if (!run) return '还没有任务'
  if (run.status === 'completed') return `上次完成：${run.task || run.user_message || '任务'}`
  if (run.status === 'failed') return run.error || run.message || '任务执行失败'
  return run.task || run.user_message || '正在处理任务'
}
const stationStyle = (station) => ({ left: `${Number(station.x || 0)}%`, top: `${Number(station.y || 0)}%` })
const allowedProviders = (profile) => normalizeList(profile?.allowed_cli_providers)
const roleSubtitle = (profile) => String(profile?.core_goal || profile?.persona || '未填写角色说明').slice(0, 76)

const scheduleDescription = (profile) => {
  const schedule = profile?.schedule
  if (!schedule?.enabled) return ''
  if (schedule.schedule_type === 'daily') return `每天 ${schedule.time || '09:00'}`
  if (schedule.schedule_type === 'weekly') return `每${weekdays.find((item) => item.value === Number(schedule.weekday))?.label || '周'} ${schedule.time || '09:00'}`
  if (schedule.schedule_type === 'interval') return `每 ${schedule.interval_minutes || 60} 分钟`
  return `单次 ${String(schedule.run_at || '').replace('T', ' ')}`
}

const refreshAll = async () => {
  loading.value = true
  try {
    const [boardData, profileData, runData, providerData] = await Promise.all([
      getAgentWorkbenchBoard(), listAgentWorkbenchProfiles(), listAgentWorkbenchRuns({ limit: 240 }), listWorkbenchCliProviders()
    ])
    stations.value = Array.isArray(boardData?.stations) ? boardData.stations : []
    profiles.value = Array.isArray(profileData?.profiles) ? profileData.profiles : []
    runs.value = Array.isArray(runData?.runs) ? runData.runs : []
    providers.value = Array.isArray(providerData?.providers) ? providerData.providers : []
  } catch (error) {
    message.error(error?.response?.data?.message || '加载角色工作台失败')
  } finally {
    loading.value = false
  }
}

const refreshRuntime = async () => {
  try {
    const [profileData, runData] = await Promise.all([listAgentWorkbenchProfiles(), listAgentWorkbenchRuns({ limit: 240 })])
    profiles.value = Array.isArray(profileData?.profiles) ? profileData.profiles : profiles.value
    runs.value = Array.isArray(runData?.runs) ? runData.runs : runs.value
  } catch (_) {}
}

const startRoleDrag = (profile, event) => {
  draggedRoleId.value = String(profile.id)
  event.dataTransfer.effectAllowed = 'move'
  event.dataTransfer.setData('text/chaco-role', draggedRoleId.value)
}
const finishRoleDrag = () => { draggedRoleId.value = ''; dragOverStation.value = '' }
const dropRole = (station, event) => {
  const roleId = event.dataTransfer.getData('text/chaco-role') || draggedRoleId.value
  const profile = profiles.value.find((item) => String(item.id) === String(roleId))
  dragOverStation.value = ''
  if (profile) openAssignment(station, profile, 'immediate')
}

const selectEmptyStation = (station) => {
  selectedEmptyStationId.value = station.id
  selectedRoleId.value = ''
  message.info('请选择一个角色')
}
const chooseRoleForEmptyStation = (profile) => {
  if (!selectedEmptyStationId.value) return
  selectedRoleId.value = profile.id
  const station = stations.value.find((item) => item.id === selectedEmptyStationId.value)
  if (station) openAssignment(station, profile, 'immediate')
  selectedEmptyStationId.value = ''
}

const resetTaskForm = (profile) => {
  taskForm.message = ''
  taskForm.task_goal_id = ''
  taskForm.execution_mode = 'direct'
  taskForm.cli_provider = String(profile?.cli_provider || '')
}
const loadScheduleForm = (profile) => {
  const schedule = profile?.schedule || {}
  scheduleForm.enabled = schedule.enabled !== false
  scheduleForm.schedule_type = String(schedule.schedule_type || 'weekly')
  scheduleForm.weekday = Number(schedule.weekday || 0)
  scheduleForm.time = String(schedule.time || '09:00')
  scheduleForm.interval_minutes = Math.max(5, Number(schedule.interval_minutes || 60))
  scheduleForm.start_at = String(schedule.start_at || '')
  scheduleForm.run_at = String(schedule.run_at || '')
  scheduleForm.message = String(schedule.message || '')
}
const openAssignment = (station, profile, mode = 'immediate') => {
  activeStation.value = station
  activeRole.value = profile
  assignmentMode.value = mode
  resetTaskForm(profile)
  loadScheduleForm(profile)
  assignmentOpen.value = true
}
const closeAssignment = () => { if (!submitting.value) assignmentOpen.value = false }

const persistStation = async () => {
  const data = await assignAgentWorkbenchStation(activeStation.value.id, activeRole.value.id)
  stations.value = Array.isArray(data?.stations) ? data.stations : stations.value
}
const assignOnly = async () => {
  if (!activeStation.value || !activeRole.value || submitting.value) return
  submitting.value = true
  try {
    await persistStation()
    assignmentOpen.value = false
    message.success('角色已放到工位')
  } catch (error) {
    message.error(error?.response?.data?.message || '安排工位失败')
  } finally { submitting.value = false }
}

const schedulePayload = () => {
  const base = {
    enabled: scheduleForm.enabled,
    schedule_type: scheduleForm.schedule_type,
    message: scheduleForm.message
  }
  if (scheduleForm.schedule_type === 'weekly') return { ...base, weekday: scheduleForm.weekday, time: scheduleForm.time }
  if (scheduleForm.schedule_type === 'daily') return { ...base, time: scheduleForm.time }
  if (scheduleForm.schedule_type === 'interval') return { ...base, interval_minutes: scheduleForm.interval_minutes, start_at: scheduleForm.start_at }
  return { ...base, run_at: scheduleForm.run_at }
}
const validScheduleTime = () => {
  if (scheduleForm.schedule_type === 'once') return Boolean(scheduleForm.run_at)
  if (scheduleForm.schedule_type === 'interval') return Number(scheduleForm.interval_minutes) >= 5
  return Boolean(scheduleForm.time)
}

const submitAssignment = async () => {
  if (!canSubmit.value || submitting.value) return
  submitting.value = true
  try {
    await persistStation()
    if (assignmentMode.value === 'schedule') {
      await updateAgentWorkbenchProfile(activeRole.value.id, { schedule: schedulePayload() })
      message.success(scheduleForm.enabled ? '定时任务已启用' : '定时任务已保存并暂停')
    } else {
      await createAgentWorkbenchRun({
        agent_id: activeRole.value.id,
        message: taskForm.message
      })
      message.success('任务已交给角色')
    }
    assignmentOpen.value = false
    await refreshRuntime()
  } catch (error) {
    message.error(error?.response?.data?.message || '安排任务失败')
  } finally { submitting.value = false }
}

const removeFromStation = async (station) => {
  const profile = profileForStation(station)
  if (profile?.schedule?.enabled && !window.confirm('移出工位不会停止这个角色的定时任务。仍要移出吗？')) return
  try {
    const data = await assignAgentWorkbenchStation(station.id, '')
    stations.value = Array.isArray(data?.stations) ? data.stations : stations.value
  } catch (error) {
    message.error(error?.response?.data?.message || '移出工位失败')
  }
}
const goHome = () => router.push('/home')
const openRole = (roleId) => router.push(`/multi-agent/role/${encodeURIComponent(roleId)}`)
const openStationRole = (station) => { if (station.role_id) openRole(station.role_id) }
const goRoleManagement = () => router.push('/agent-management')
const goRoleCreation = () => router.push({ name: 'intact', query: { createRole: '1' } })

onMounted(async () => {
  await refreshAll()
  pollTimer = window.setInterval(refreshRuntime, 3000)
})
onBeforeUnmount(() => { if (pollTimer) window.clearInterval(pollTimer) })
</script>

<style lang="less" scoped>
.workbench-floor-page {
  --ink: #17242d;
  --muted: #687782;
  --gold: #a97822;
  --blue: #3f718f;
  height: 100vh;
  min-height: 680px;
  display: flex;
  flex-direction: column;
  color: var(--ink);
  background:
    radial-gradient(circle at 18% 18%, rgba(255,255,255,.92), transparent 30%),
    linear-gradient(135deg, #edf0f1, #c5cbd0 52%, #e8eaeb);
  overflow: hidden;
}
.floor-heading { display: flex; align-items: center; gap: 18px; min-width: 0; }
.page-back { flex: 0 0 auto; height: 34px; padding: 0 12px; border: 1px solid rgba(154,111,31,.42); background: rgba(248,246,237,.7); color: #74551d; font: 700 12px/1 ui-monospace, Consolas, monospace; letter-spacing: .06em; cursor: pointer; }
.page-back:hover { background: rgba(255,248,225,.95); }
.floor-header { height: 104px; flex: 0 0 104px; display: flex; align-items: center; justify-content: space-between; padding: 0 30px 0 34px; border-bottom: 1px solid rgba(154,111,31,.55); box-shadow: inset 0 -4px rgba(255,255,255,.46); }
.floor-kicker, .dialog-kicker, .role-rail-head span { color: #8b661f; font: 700 10px/1.2 ui-monospace, Consolas, monospace; letter-spacing: .18em; }
.floor-title h1 { margin: 3px 0 2px; font-size: 28px; letter-spacing: .08em; }
.floor-title p { margin: 0; color: var(--muted); font-size: 13px; }
.floor-summary { display: flex; align-items: center; gap: 0; border: 1px solid rgba(65,84,96,.32); background: rgba(244,246,246,.65); box-shadow: 4px 5px 0 rgba(72,83,91,.11); }
.floor-summary > span { padding: 10px 15px; border-right: 1px solid rgba(65,84,96,.2); color: #596872; font-size: 12px; }
.floor-summary b { margin-right: 5px; color: var(--ink); font-size: 17px; }
.floor-icon-button { width: 40px; height: 40px; border: 0; background: transparent; color: var(--blue); font-size: 20px; cursor: pointer; }
.floor-layout { flex: 1; min-height: 0; display: grid; grid-template-columns: minmax(760px, 1fr) 326px; }
.station-canvas { position: relative; min-width: 0; overflow: hidden; border-right: 1px solid rgba(82,91,98,.36); background: linear-gradient(120deg, rgba(255,255,255,.35), transparent 45%), linear-gradient(180deg, #cfd4d7, #b7bec3); }
.canvas-grid { position: absolute; inset: 0; opacity: .32; background-image: linear-gradient(rgba(54,80,96,.16) 1px, transparent 1px), linear-gradient(90deg, rgba(54,80,96,.16) 1px, transparent 1px); background-size: 36px 36px; mask-image: linear-gradient(to bottom, transparent, #000 12%, #000 88%, transparent); }
.canvas-rail { position: absolute; left: 25px; right: 25px; top: 18px; height: 22px; border-top: 1px solid rgba(150,108,31,.6); color: #7d672f; font: 10px/20px ui-monospace, Consolas, monospace; letter-spacing: .16em; }
.canvas-rail::after { content: ''; position: absolute; right: 0; top: -4px; width: 8px; height: 8px; background: #a57727; transform: rotate(45deg); }
.workstation { position: absolute; width: min(28%, 300px); height: 188px; display: flex; flex-direction: column; border: 1px solid rgba(61,76,86,.48); background: linear-gradient(145deg, rgba(244,246,246,.96), rgba(207,213,217,.94)); box-shadow: 8px 10px 0 rgba(46,58,66,.14), inset 0 1px #fff; transition: transform .16s ease, box-shadow .16s ease; }
.workstation::before, .workstation::after { content: ''; position: absolute; width: 16px; height: 16px; border-color: #a97b28; pointer-events: none; }
.workstation::before { left: -4px; top: -4px; border-left: 2px solid; border-top: 2px solid; }
.workstation::after { right: -4px; bottom: -4px; border-right: 2px solid; border-bottom: 2px solid; }
.workstation:hover, .workstation.drop-ready { transform: translateY(-3px); box-shadow: 10px 14px 0 rgba(46,58,66,.17), 0 0 0 2px rgba(63,113,143,.26); }
.station-head { height: 33px; display: flex; align-items: center; gap: 9px; padding: 0 11px; border-bottom: 1px solid rgba(73,86,94,.25); background: rgba(238,240,241,.72); font-size: 11px; letter-spacing: .08em; }
.station-index { padding: 2px 5px; color: #f7f3e6; background: #9f762a; font-family: ui-monospace, Consolas, monospace; }
.station-light { width: 7px; height: 7px; margin-left: auto; border-radius: 50%; background: #75838c; box-shadow: 0 0 0 3px rgba(117,131,140,.12); }
.workstation.running .station-light { background: #3d7898; box-shadow: 0 0 10px #65a6c7; }
.workstation.queued .station-light { background: #b18534; box-shadow: 0 0 9px #d2ab59; }
.workstation.failed .station-light { background: #7c4c37; }
.station-role { display: flex; align-items: center; gap: 12px; padding: 12px 13px 7px; }
.station-avatar, .role-avatar { flex: 0 0 auto; display: grid; place-items: center; overflow: hidden; border: 1px solid rgba(50,97,126,.42); color: #315f7a; background: linear-gradient(135deg, #f6f7f7, #cad5dc); font-weight: 700; }
.station-avatar { width: 48px; height: 48px; }
.role-avatar { width: 44px; height: 52px; }
.station-avatar img, .role-avatar img { width: 100%; height: 100%; object-fit: cover; }
.station-role-copy { min-width: 0; display: grid; gap: 3px; }
.station-role-copy strong { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 17px; }
.station-role-copy small { color: var(--blue); font-size: 11px; }
.station-task { min-height: 45px; display: grid; gap: 3px; padding: 0 13px; overflow: hidden; }
.station-task > span { overflow: hidden; color: #4d5c66; font-size: 12px; line-height: 1.45; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; }
.station-task small { color: #8b6623; font-size: 10px; }
.station-actions { margin-top: auto; display: flex; height: 34px; border-top: 1px solid rgba(73,86,94,.22); }
.station-actions button { flex: 1; border: 0; border-right: 1px solid rgba(73,86,94,.2); color: #365f77; background: rgba(255,255,255,.25); cursor: pointer; }
.station-actions button:hover { background: rgba(255,250,235,.72); color: #7d5817; }
.station-actions button.quiet { flex: 0 0 34px; border-right: 0; }
.empty-station { flex: 1; display: grid; place-content: center; justify-items: center; gap: 4px; border: 0; color: #687680; background: transparent; cursor: pointer; }
.empty-station > span { color: #a87925; font-size: 28px; font-weight: 300; }
.empty-station strong { font-size: 13px; letter-spacing: .14em; }
.empty-station small { font-size: 10px; }
.canvas-footer { position: absolute; left: 28px; right: 28px; bottom: 15px; display: flex; justify-content: space-between; border-top: 1px solid rgba(87,99,106,.28); padding-top: 8px; color: #697780; font-size: 10px; letter-spacing: .08em; }
.role-rail { min-width: 0; display: flex; flex-direction: column; padding: 20px 18px 16px; background: linear-gradient(90deg, rgba(75,85,92,.12), rgba(255,255,255,.54) 8%, rgba(218,222,224,.96)); box-shadow: inset 1px 0 rgba(255,255,255,.8); }
.role-rail-head { display: flex; justify-content: space-between; align-items: flex-end; padding: 0 2px 13px; }
.role-rail-head h2 { margin: 3px 0 0; font-size: 22px; letter-spacing: .1em; }
.manage-role-button, .create-role-button { border: 1px solid rgba(154,111,31,.55); color: #78571c; background: rgba(248,246,237,.68); cursor: pointer; }
.manage-role-button { height: 30px; padding: 0 12px; }
.role-search { height: 38px; display: flex; align-items: center; gap: 8px; padding: 0 11px; border: 1px solid rgba(66,82,92,.32); background: rgba(244,246,246,.68); }
.role-search input { min-width: 0; flex: 1; border: 0; outline: 0; color: var(--ink); background: transparent; }
.role-list { flex: 1; min-height: 0; overflow: auto; display: grid; align-content: start; gap: 9px; padding: 13px 1px; }
.role-card { position: relative; display: flex; align-items: center; gap: 10px; min-height: 72px; padding: 8px 25px 8px 9px; border: 1px solid rgba(67,81,89,.3); background: linear-gradient(100deg, rgba(255,255,255,.78), rgba(207,213,216,.76)); box-shadow: 3px 4px 0 rgba(52,65,73,.1); cursor: grab; }
.role-card:hover, .role-card.selected { border-color: rgba(166,119,34,.75); transform: translateX(-2px); }
.role-card.assigned::before { content: ''; position: absolute; left: -1px; top: 12px; bottom: 12px; width: 3px; background: #3f718f; }
.role-card-main { min-width: 0; flex: 1; }
.role-name-row { display: flex; align-items: center; gap: 6px; }
.role-name-row strong { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.role-state { font-size: 9px; color: #64727a; }
.role-state.running { color: #2f688a; }
.role-state.failed { color: #815537; }
.role-card p { margin: 4px 0; overflow: hidden; color: #65737c; font-size: 10px; text-overflow: ellipsis; white-space: nowrap; }
.role-tags { display: flex; gap: 4px; overflow: hidden; }
.role-tags span { padding: 1px 5px; border: 1px solid rgba(56,104,133,.22); color: #476d84; background: rgba(233,241,245,.7); font-size: 8px; text-transform: uppercase; }
.role-tags .scheduled-tag { color: #805d1d; border-color: rgba(166,119,34,.3); }
.drag-mark { position: absolute; right: 7px; color: #89959c; font-size: 12px; letter-spacing: -2px; }
.create-role-button { height: 42px; font-weight: 700; letter-spacing: .08em; }
.role-empty, .floor-empty { padding: 30px 10px; text-align: center; color: #73808a; font-size: 12px; }
.assignment-mask { position: fixed; inset: 0; z-index: 1200; display: grid; place-items: center; padding: 24px; background: rgba(31,40,47,.48); backdrop-filter: blur(7px); }
.assignment-dialog { width: min(620px, 94vw); max-height: 88vh; overflow: auto; border: 1px solid rgba(164,119,34,.72); color: var(--ink); background: linear-gradient(145deg, #f2f4f4, #cbd1d4); box-shadow: 18px 24px 0 rgba(22,31,38,.18), inset 0 1px #fff; }
.assignment-dialog > header { display: flex; justify-content: space-between; align-items: flex-start; padding: 19px 22px 15px; border-bottom: 1px solid rgba(67,81,89,.28); }
.assignment-dialog h2 { margin: 4px 0 0; font-size: 22px; }
.dialog-close { width: 32px; height: 32px; border: 1px solid rgba(67,81,89,.28); background: transparent; cursor: pointer; }
.assignment-tabs { display: grid; grid-template-columns: 1fr 1fr; padding: 12px 22px 0; }
.assignment-tabs button { height: 38px; border: 0; border-bottom: 2px solid rgba(67,81,89,.22); color: #697680; background: transparent; cursor: pointer; }
.assignment-tabs button.active { border-color: #a67827; color: #694b16; font-weight: 700; }
.assignment-form { display: grid; grid-template-columns: 1fr 1fr; gap: 13px; padding: 18px 22px; }
.assignment-form label { display: grid; gap: 6px; color: #596771; font-size: 11px; }
.assignment-form .wide-field { grid-column: 1 / -1; }
.mode-help { margin: -5px 0 0; color: #65737c; font-size: 11px; }
.assignment-form textarea, .assignment-form select, .assignment-form input:not([type='checkbox']) { width: 100%; box-sizing: border-box; border: 1px solid rgba(62,82,94,.34); border-radius: 0; outline: 0; color: var(--ink); background: rgba(250,251,251,.72); padding: 9px 10px; font: inherit; font-size: 13px; }
.assignment-form textarea:focus, .assignment-form select:focus, .assignment-form input:focus { border-color: #9d7122; box-shadow: inset 3px 0 #a67826; }
.schedule-enabled { display: flex !important; grid-template-columns: auto 1fr; align-items: center; }
.dialog-actions { display: flex; justify-content: flex-end; gap: 9px; padding: 13px 22px 19px; border-top: 1px solid rgba(67,81,89,.22); }
.dialog-actions button { height: 38px; padding: 0 17px; border: 1px solid rgba(62,82,94,.34); cursor: pointer; }
.dialog-actions .secondary { color: #4f626e; background: rgba(255,255,255,.38); }
.dialog-actions .primary { border-color: #8e661f; color: #fff9e9; background: linear-gradient(135deg, #9a7229, #6f501b); }
.dialog-actions button:disabled { opacity: .45; cursor: not-allowed; }
@media (max-width: 1120px) { .floor-layout { grid-template-columns: minmax(650px, 1fr) 292px; } .workstation { width: 28%; } }
</style>
