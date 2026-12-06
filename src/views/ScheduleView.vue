<template>
  <main class="schedule-page">
    <header class="schedule-hero">
      <div>
        <PageBackLink />
        <p class="eyebrow">PERSONAL AGENDA</p>
        <h1>日程</h1>
        <p class="hero-copy">安排日程与计划唤醒；也可以在互动页直接用自然语言创建。</p>
      </div>
      <div class="hero-actions">
        <a-button type="primary" @click="openCreate">
          <template #icon><PlusOutlined /></template>
          手动新建
        </a-button>
      </div>
    </header>

    <section class="agenda-toolbar" aria-label="日程筛选">
      <div class="date-controls">
        <a-button type="text" aria-label="前一天" @click="shiftDay(-1)"><LeftOutlined /></a-button>
        <button type="button" class="today-button" @click="selectToday">今天</button>
        <a-button type="text" aria-label="后一天" @click="shiftDay(1)"><RightOutlined /></a-button>
      </div>
      <div class="week-strip" role="tablist" aria-label="选择日期">
        <button
          v-for="day in weekDays"
          :key="day.iso"
          type="button"
          class="week-day"
          :class="{ active: day.iso === selectedDay, today: day.isToday }"
          @click="selectedDay = day.iso"
        >
          <span>{{ day.label }}</span>
          <strong>{{ day.number }}</strong>
          <i v-if="day.count" :title="`${day.count} 条日程`"></i>
        </button>
      </div>
      <div class="mode-switch" aria-label="显示范围">
        <button type="button" :class="{ active: displayMode === 'active' }" @click="displayMode = 'active'">待处理</button>
        <button type="button" :class="{ active: displayMode === 'all' }" @click="displayMode = 'all'">含历史</button>
      </div>
    </section>

    <section class="agenda-layout">
      <section class="timeline-panel" aria-live="polite">
        <div class="timeline-heading">
          <div>
            <p>{{ selectedDayLabel }}</p>
            <h2>{{ selectedEvents.length }} 项安排</h2>
          </div>
        </div>

        <div v-if="loading" class="timeline-empty">正在读取日程…</div>
        <div v-else-if="selectedEvents.length === 0" class="timeline-empty">
          <CalendarOutlined />
          <strong>这一天还没有日程</strong>
          <span>可以在互动里直接说“明天九点提醒我开会”，也可以手动新建。</span>
        </div>
        <ol v-else class="timeline-list">
          <li
            v-for="item in selectedEvents"
            :key="`${item.status || 'pending'}-${item.id}`"
            class="timeline-item"
            :class="[`is-${item.action}`, `is-${item.status}`]"
          >
            <time>{{ formatTime(item.date) }}</time>
            <button type="button" class="timeline-card" @click="selectedSchedule = item">
              <span class="item-pin"></span>
              <span class="item-meta">
                <span class="kind-label">
                  <BellOutlined v-if="item.action === 'reminder'" />
                  <ThunderboltOutlined v-else />
                  {{ item.kind === 'wake' || item.action === 'agent' ? '计划唤醒' : '日程' }}
                </span>
                <span v-if="item.repeat_type !== 'none'" class="repeat-label">{{ repeatText(item) }}</span>
                <span v-if="isWake(item) && item.wake_depth" class="repeat-label">
                  第 {{ item.wake_depth + 1 }} 次
                </span>
              </span>
              <strong>{{ item.affairs }}</strong>
              <span class="item-summary">{{ itemSummary(item) }}</span>
            </button>
          </li>
        </ol>
      </section>

      <aside class="detail-panel">
        <template v-if="selectedSchedule">
          <div class="detail-kicker">{{ formatDateTime(selectedSchedule.date) }}</div>
          <h2>{{ selectedSchedule.affairs }}</h2>
          <div class="detail-tags">
            <span :class="['status-pill', `status-${selectedSchedule.status}`]">{{ statusText(selectedSchedule.status) }}</span>
            <span class="kind-pill">{{ selectedSchedule.kind === 'wake' || selectedSchedule.action === 'agent' ? '计划唤醒' : '日程' }}</span>
          </div>
          <dl>
            <div>
              <dt>重复</dt>
              <dd>{{ repeatText(selectedSchedule) }}</dd>
            </div>
            <div v-if="selectedSchedule.kind === 'wake' || selectedSchedule.action === 'agent'">
              <dt>唤醒目标</dt>
              <dd>{{ selectedSchedule.agent_task || selectedSchedule.affairs }}</dd>
            </div>
            <div v-if="isWake(selectedSchedule)">
              <dt>唤醒链</dt>
              <dd>
                第 {{ (selectedSchedule.wake_depth || 0) + 1 }} 次
                <template v-if="selectedSchedule.wake_why">
                  · {{ selectedSchedule.wake_why }}
                </template>
              </dd>
            </div>
            <div v-if="selectedSchedule.execution_started_at">
              <dt>开始执行</dt>
              <dd>{{ formatDateTime(selectedSchedule.execution_started_at) }}</dd>
            </div>
            <div v-if="selectedSchedule.execution_result">
              <dt>执行结果</dt>
              <dd class="execution-output">{{ selectedSchedule.execution_result }}</dd>
            </div>
            <div v-if="selectedSchedule.execution_error">
              <dt>失败原因</dt>
              <dd class="execution-output execution-error">{{ selectedSchedule.execution_error }}</dd>
            </div>
          </dl>

          <section v-if="isWake(selectedSchedule)" class="wake-log">
            <header class="wake-log__head">
              <span>唤醒记录</span>
              <small v-if="wakeRunsLoading">读取中…</small>
              <small v-else-if="wakeRuns.length">{{ wakeRuns.length }} 次</small>
            </header>
            <p v-if="!wakeRunsLoading && !wakeRuns.length" class="wake-log__empty">
              这条唤醒还没有执行记录。
            </p>
            <ol v-else class="wake-log__list">
              <li
                v-for="run in wakeRuns"
                :key="`${run.schedule_run_id}-${run.type}-${run.at}`"
                class="wake-run"
                :class="`wake-run--${run.type}`"
              >
                <div class="wake-run__head">
                  <time>{{ formatDateTime(run.at) }}</time>
                  <span class="wake-run__tag">{{ runLabel(run) }}</span>
                </div>
                <p v-if="runContent(run)" class="wake-run__body">{{ runContent(run) }}</p>
                <p v-if="runNext(run)" class="wake-run__next">下次：{{ runNext(run) }}</p>
              </li>
            </ol>
          </section>
          <div v-if="selectedSchedule.status === 'pending'" class="detail-actions">
            <a-button @click="openEdit(selectedSchedule)">编辑</a-button>
            <a-popconfirm title="取消后会保留在历史记录中。确定取消这条日程吗？" @confirm="cancelSchedule(selectedSchedule)">
              <a-button danger>取消日程</a-button>
            </a-popconfirm>
            <a-button type="primary" @click="completeSchedule(selectedSchedule)">标记完成</a-button>
          </div>
          <div v-else-if="selectedSchedule.status === 'failed'" class="detail-actions">
            <a-popconfirm title="重试可能重复产生外部副作用。确定重新执行吗？" @confirm="retrySchedule(selectedSchedule)">
              <a-button type="primary">重新执行</a-button>
            </a-popconfirm>
            <a-popconfirm title="取消后会保留在历史记录中。确定取消这条失败日程吗？" @confirm="cancelSchedule(selectedSchedule)">
              <a-button danger>取消日程</a-button>
            </a-popconfirm>
          </div>
          <div v-else-if="selectedSchedule.status === 'running'" class="running-note">
            正在执行中；此页会自动刷新状态。执行中的任务不能在此页面强制中止。
          </div>
        </template>
        <div v-else class="detail-placeholder">
          <ClockCircleOutlined />
          <strong>选择一项日程</strong>
          <span>查看规则、执行方式，或进行编辑和完成操作。</span>
        </div>
      </aside>
    </section>

    <ScheduleModal
      v-model:visible="editorVisible"
      :schedule="editingSchedule"
      @submit="saveSchedule"
    />
  </main>
</template>

<script setup>
import PageBackLink from '@/components/PageBackLink.vue'
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import dayjs from 'dayjs'
import {
  BellOutlined,
  CalendarOutlined,
  ClockCircleOutlined,
  LeftOutlined,
  PlusOutlined,
  RightOutlined,
  ThunderboltOutlined
} from '@ant-design/icons-vue'
import { message } from 'ant-design-vue'
import api from '@/api'
import ScheduleModal from '@/components/ScheduleModal.vue'

const loading = ref(false)
const activeSchedules = ref([])
const historySchedules = ref([])
const selectedDay = ref(dayjs().format('YYYY-MM-DD'))
const displayMode = ref('active')
const selectedSchedule = ref(null)
const editorVisible = ref(false)
const editingSchedule = ref(null)
const wakeRuns = ref([])
const wakeRunsLoading = ref(false)
let refreshTimer = null

const normalizeSchedule = (item = {}) => ({
  ...item,
  action: item.action || item.schedule_action || item.action_type || 'reminder',
  date: item.date || item.datetime || '',
  affairs: item.affairs || item.content || item.task || '未命名日程',
  repeat_type: item.repeat_type || item.repeatType || 'none',
  repeat_weekdays: Array.isArray(item.repeat_weekdays) ? item.repeat_weekdays : [],
  status: item.status || 'pending',
  remind_before_minutes: Number(item.remind_before_minutes ?? 30) || 0
})

const unwrapList = (payload) => {
  const list = Array.isArray(payload) ? payload : payload?.data
  return Array.isArray(list) ? list.map(normalizeSchedule) : []
}

const recordsForDisplay = computed(() => (
  displayMode.value === 'all'
    ? [...activeSchedules.value, ...historySchedules.value]
    : activeSchedules.value
))

const selectedEvents = computed(() => recordsForDisplay.value
  .filter((item) => item.date.slice(0, 10) === selectedDay.value)
  .sort((left, right) => String(left.date).localeCompare(String(right.date))))

const weekStart = computed(() => {
  const day = dayjs(selectedDay.value)
  return day.subtract(day.day() === 0 ? 6 : day.day() - 1, 'day')
})

const weekDays = computed(() => Array.from({ length: 7 }, (_, offset) => {
  const day = weekStart.value.add(offset, 'day')
  const iso = day.format('YYYY-MM-DD')
  return {
    iso,
    label: ['一', '二', '三', '四', '五', '六', '日'][offset],
    number: day.format('D'),
    isToday: iso === dayjs().format('YYYY-MM-DD'),
    count: recordsForDisplay.value.filter((item) => item.date.slice(0, 10) === iso).length
  }
}))

const selectedDayLabel = computed(() => {
  const day = dayjs(selectedDay.value)
  if (selectedDay.value === dayjs().format('YYYY-MM-DD')) return `今天 · ${day.format('M 月 D 日')}`
  const weekLabel = ['日', '一', '二', '三', '四', '五', '六'][day.day()]
  return `${day.format('YYYY 年 M 月 D 日')} · 周${weekLabel}`
})

const loadSchedules = async () => {
  loading.value = true
  try {
    const [active, history] = await Promise.all([
      api.get('/connect/schedules'),
      api.get('/connect/schedules/history?limit=250')
    ])
    activeSchedules.value = unwrapList(active)
    historySchedules.value = unwrapList(history)
    if (selectedSchedule.value) {
      const current = [...activeSchedules.value, ...historySchedules.value]
        .find((item) => item.id === selectedSchedule.value.id)
      selectedSchedule.value = current || null
    }
  } catch (error) {
    message.error('读取日程失败')
  } finally {
    loading.value = false
  }
}

const shiftDay = (amount) => {
  selectedDay.value = dayjs(selectedDay.value).add(amount, 'day').format('YYYY-MM-DD')
}

const selectToday = () => {
  selectedDay.value = dayjs().format('YYYY-MM-DD')
}

const openCreate = () => {
  editingSchedule.value = null
  editorVisible.value = true
}

const openEdit = (schedule) => {
  editingSchedule.value = { ...schedule }
  editorVisible.value = true
}

const saveSchedule = async (payload) => {
  try {
    if (editingSchedule.value?.id) {
      await api.put(`/connect/schedule/${editingSchedule.value.id}`, payload)
      message.success('日程已更新')
    } else {
      await api.post('/connect/receive_data', payload)
      message.success('日程已创建')
    }
    editorVisible.value = false
    editingSchedule.value = null
    await loadSchedules()
  } catch (error) {
    message.error(editingSchedule.value?.id ? '更新日程失败' : '创建日程失败')
  }
}

const completeSchedule = async (schedule) => {
  try {
    await api.post(`/connect/schedule/${schedule.id}/complete`)
    message.success('已标记完成')
    await loadSchedules()
  } catch (error) {
    message.error('操作失败')
  }
}

const cancelSchedule = async (schedule) => {
  try {
    await api.post(`/connect/schedule/${schedule.id}/cancel`)
    message.success('日程已取消')
    await loadSchedules()
  } catch (error) {
    message.error('取消失败')
  }
}

const retrySchedule = async (schedule) => {
  try {
    await api.post(`/connect/schedule/${schedule.id}/retry`)
    message.success('已加入重试队列')
    await loadSchedules()
  } catch (error) {
    message.error('无法重试这条日程')
  }
}


const formatTime = (value) => String(value || '').slice(11, 16) || '--:--'
const formatDateTime = (value) => String(value || '').replace('T', ' ').slice(0, 16) || '未设定时间'
const statusText = (status) => ({
  pending: '待处理',
  running: '执行中',
  completed: '已完成',
  failed: '执行失败',
  cancelled: '已取消',
  expired: '已过期'
}[status] || '待处理')

const repeatText = (item) => {
  const type = item.repeat_type || 'none'
  if (type === 'daily') return '每天'
  if (type === 'weekdays') return '工作日'
  if (type === 'weekends') return '周末'
  if (type === 'weekly') {
    const labels = ['一', '二', '三', '四', '五', '六', '日']
    const values = (item.repeat_weekdays || []).map((value) => labels[value]).filter(Boolean)
    return values.length ? `每周${values.join('、')}` : '每周'
  }
  return '仅此一次'
}

const itemSummary = (item) => {
  if (item.status !== 'pending') return statusText(item.status)
  if (item.kind === 'wake' || item.action === 'agent') {
    const goal = item.agent_task || '到点由主管结合最新情况处理'
    const why = String(item.wake_why || '').trim()
    return why ? `${goal} · ${why}` : goal
  }
  return '到点提醒'
}

const isWake = (item) => Boolean(item) && (item.kind === 'wake' || item.action === 'agent')

const WAKE_RUN_TYPES = new Set(['wake', 'wake_failed', 'wake_missed', 'wake_interrupted'])

const loadWakeRuns = async (schedule) => {
  wakeRuns.value = []
  if (!isWake(schedule) || !schedule?.id) return
  wakeRunsLoading.value = true
  try {
    const result = await api.get(`/connect/schedule/${schedule.id}/runs`)
    const list = Array.isArray(result) ? result : result?.data
    wakeRuns.value = Array.isArray(list)
      ? list
        .filter((run) => WAKE_RUN_TYPES.has(String(run?.type || '')))
        .reverse()
        .slice(0, 20)
      : []
  } catch (error) {
    wakeRuns.value = []
  } finally {
    wakeRunsLoading.value = false
  }
}

const runLabel = (run) => ({
  wake: '已执行',
  wake_failed: '执行失败',
  wake_missed: '已错过',
  wake_interrupted: '执行中断'
}[run?.type] || '记录')

const runContent = (run) => String(run?.result?.content || run?.error || '').trim()

const runNext = (run) => {
  const next = run?.next_wake
  if (!next?.date) return ''
  const why = String(run?.decision?.next?.why || '').trim()
  const when = String(next.date).slice(0, 16)
  return why ? `${when}（${why}）` : when
}

watch(selectedDay, () => {
  if (selectedSchedule.value?.date?.slice(0, 10) !== selectedDay.value) {
    selectedSchedule.value = null
  }
})

watch(displayMode, () => {
  if (!selectedSchedule.value) return
  const stillVisible = recordsForDisplay.value.some((item) => item.id === selectedSchedule.value.id)
  if (!stillVisible) selectedSchedule.value = null
})

watch(() => selectedSchedule.value?.id, () => {
  loadWakeRuns(selectedSchedule.value)
})

onMounted(() => {
  loadSchedules()
  refreshTimer = window.setInterval(loadSchedules, 10000)
})

onBeforeUnmount(() => {
  if (refreshTimer) window.clearInterval(refreshTimer)
})
</script>

<style scoped>
.schedule-page {
  min-height: 100%;
  padding: clamp(22px, 3vw, 44px);
  color: rgba(242, 248, 255, 0.94);
  background:
    radial-gradient(900px 460px at 12% -8%, rgba(var(--tech-cyan-rgb), 0.18), transparent 63%),
    radial-gradient(880px 500px at 88% 14%, rgba(var(--tech-blue-rgb), 0.14), transparent 62%),
    #070c15;
}

.schedule-hero,
.agenda-toolbar,
.timeline-panel,
.detail-panel {
  border: 1px solid rgba(var(--tech-silver-rgb), 0.16);
  background: linear-gradient(155deg, rgba(255, 255, 255, 0.075), rgba(255, 255, 255, 0.018));
  box-shadow: 0 18px 48px rgba(0, 0, 0, 0.24);
  backdrop-filter: blur(14px);
}

.schedule-hero {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 28px;
  padding: 27px 30px;
  border-radius: 22px;
}

.eyebrow { margin: 0 0 7px; font-size: 11px; letter-spacing: 0.16em; color: rgba(var(--tech-cyan-rgb), 0.9); }
h1, h2, p { margin-top: 0; }
h1 { margin-bottom: 8px; font-size: clamp(28px, 3vw, 38px); letter-spacing: -0.04em; }
.hero-copy { margin-bottom: 0; color: rgba(225, 235, 248, 0.64); }
.hero-actions { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 10px; }

.agenda-toolbar { display: flex; align-items: center; gap: 20px; margin-top: 18px; padding: 12px 16px; border-radius: 16px; }
.date-controls, .mode-switch { display: flex; align-items: center; gap: 4px; }
.today-button, .mode-switch button, .week-day { border: 0; color: inherit; font: inherit; cursor: pointer; }
.today-button { padding: 6px 10px; border-radius: 8px; background: rgba(255, 255, 255, 0.06); }
.week-strip { display: grid; grid-template-columns: repeat(7, minmax(44px, 1fr)); flex: 1; gap: 5px; }
.week-day { position: relative; min-height: 51px; border-radius: 10px; background: transparent; color: rgba(225, 236, 247, 0.62); }
.week-day:hover { background: rgba(255, 255, 255, 0.055); }
.week-day span { display: block; font-size: 11px; }
.week-day strong { display: block; margin-top: 2px; font-size: 16px; font-weight: 650; }
.week-day i { position: absolute; right: 11px; bottom: 7px; width: 4px; height: 4px; border-radius: 50%; background: #72dcff; }
.week-day.active { color: white; background: linear-gradient(135deg, rgba(var(--tech-blue-rgb), 0.64), rgba(var(--tech-cyan-rgb), 0.38)); box-shadow: inset 0 0 0 1px rgba(255,255,255,0.2); }
.week-day.today:not(.active) strong { color: #78ddff; }
.mode-switch { padding: 3px; border-radius: 9px; background: rgba(0, 0, 0, 0.2); }
.mode-switch button { padding: 6px 8px; border-radius: 7px; color: rgba(225, 236, 247, 0.58); font-size: 12px; white-space: nowrap; }
.mode-switch button.active { color: white; background: rgba(255, 255, 255, 0.12); }

.agenda-layout { display: grid; grid-template-columns: minmax(0, 1.65fr) minmax(270px, 0.75fr); gap: 18px; margin-top: 18px; }
.timeline-panel, .detail-panel { min-height: 520px; border-radius: 20px; padding: 22px; }
.timeline-heading { display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; border-bottom: 1px solid rgba(255,255,255,0.08); padding-bottom: 17px; }
.timeline-heading p { margin-bottom: 5px; color: rgba(220, 234, 247, 0.55); font-size: 13px; }
.timeline-heading h2 { margin-bottom: 0; font-size: 20px; }
.timeline-empty, .detail-placeholder { min-height: 350px; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 11px; text-align: center; color: rgba(222, 235, 248, 0.55); }
.timeline-empty :deep(svg), .detail-placeholder :deep(svg) { font-size: 28px; color: rgba(var(--tech-cyan-rgb), 0.72); }
.timeline-empty strong, .detail-placeholder strong { color: rgba(241, 248, 255, 0.9); }
.timeline-empty span, .detail-placeholder span { max-width: 300px; font-size: 13px; line-height: 1.6; }
.timeline-list { position: relative; margin: 20px 0 0; padding: 0; list-style: none; }
.timeline-list::before { content: ''; position: absolute; left: 59px; top: 10px; bottom: 10px; width: 1px; background: linear-gradient(180deg, rgba(var(--tech-cyan-rgb), 0.64), rgba(159, 177, 197, 0.08)); }
.timeline-item { position: relative; display: grid; grid-template-columns: 48px minmax(0, 1fr); gap: 21px; margin-bottom: 15px; }
.timeline-item > time { padding-top: 13px; color: rgba(188, 210, 230, 0.7); font-size: 13px; font-variant-numeric: tabular-nums; text-align: right; }
.timeline-card { position: relative; display: flex; flex-direction: column; align-items: flex-start; width: 100%; min-height: 91px; padding: 13px 17px 14px; border: 1px solid rgba(var(--tech-silver-rgb), 0.15); border-radius: 13px; background: rgba(6, 13, 24, 0.48); color: inherit; text-align: left; cursor: pointer; transition: 0.18s ease; }
.timeline-card:hover { transform: translateX(2px); border-color: rgba(var(--tech-cyan-rgb), 0.46); background: rgba(14, 29, 46, 0.68); }
.item-pin { position: absolute; left: -27px; top: 19px; width: 11px; height: 11px; border: 2px solid #0b111b; border-radius: 50%; background: #7bcaff; box-shadow: 0 0 0 3px rgba(123, 202, 255, 0.16); }
.is-agent .item-pin { background: #628cb0; box-shadow: 0 0 0 3px rgba(98, 140, 176, 0.15); }
.is-completed .item-pin, .is-cancelled .item-pin, .is-expired .item-pin { background: #78889a; box-shadow: none; }
.is-failed .item-pin { background: #a8843f; box-shadow: 0 0 0 3px rgba(168, 132, 63, 0.16); }
.is-running .item-pin { animation: schedule-running-pulse 1.5s ease-in-out infinite; }
.item-meta { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; margin-bottom: 5px; }
.kind-label, .repeat-label { display: inline-flex; align-items: center; gap: 4px; font-size: 11px; color: #94d9ff; }
.is-agent .kind-label { color: #6f9bb6; }
.repeat-label { padding-left: 8px; border-left: 1px solid rgba(255,255,255,0.14); color: rgba(222, 235, 248, 0.52); }
.timeline-card strong { font-size: 15px; font-weight: 620; }
.item-summary { margin-top: 5px; color: rgba(222, 235, 248, 0.55); font-size: 12px; line-height: 1.45; }

.detail-panel { display: flex; flex-direction: column; }
.detail-kicker { color: rgba(var(--tech-cyan-rgb), 0.82); font-size: 12px; font-variant-numeric: tabular-nums; }
.detail-panel h2 { margin: 9px 0 14px; font-size: 22px; line-height: 1.35; }
.detail-tags { display: flex; flex-wrap: wrap; gap: 7px; margin-bottom: 19px; }
.status-pill, .kind-pill { padding: 4px 8px; border-radius: 999px; font-size: 11px; }
.status-pill { color: #c7edff; background: rgba(100, 195, 244, 0.15); }
.status-completed { color: #8fb6d6; background: rgba(98, 140, 176, 0.15); }
.status-running { color: #bfeaff; background: rgba(85, 187, 245, 0.18); }
.status-failed { color: #d6b564; background: rgba(168, 132, 63, 0.16); }
.status-cancelled, .status-expired { color: rgba(222, 231, 240, 0.65); background: rgba(163, 177, 190, 0.13); }
.kind-pill { color: rgba(234, 242, 249, 0.72); background: rgba(255,255,255,0.06); }

.wake-log { margin-top: 18px; padding-top: 14px; border-top: 1px solid rgba(255,255,255,0.08); }
.wake-log__head { display: flex; align-items: center; justify-content: space-between; margin-bottom: 9px; font-size: 12px; letter-spacing: 0.04em; color: rgba(212,228,243,0.62); }
.wake-log__head small { color: rgba(140,190,220,0.72); }
.wake-log__empty { margin: 0; font-size: 12px; color: rgba(222,235,248,0.42); }
.wake-log__list { display: flex; flex-direction: column; gap: 9px; max-height: 264px; margin: 0; padding: 0; overflow: auto; list-style: none; }
.wake-run { padding: 9px 10px; border-left: 2px solid rgba(123,202,255,0.5); border-radius: 9px; background: rgba(0,0,0,0.18); }
.wake-run--wake_failed { border-left-color: #d6b564; }
.wake-run--wake_missed, .wake-run--wake_interrupted { border-left-color: rgba(163,177,190,0.6); }
.wake-run__head { display: flex; align-items: center; justify-content: space-between; gap: 8px; font-size: 11px; color: rgba(188,210,230,0.7); }
.wake-run__tag { padding: 1px 6px; border-radius: 999px; background: rgba(123,202,255,0.14); color: #b7e6ff; }
.wake-run__body { max-height: 120px; margin: 6px 0 0; overflow: auto; font-size: 12px; line-height: 1.55; color: rgba(238,246,255,0.82); white-space: pre-wrap; }
.wake-run__next { margin: 5px 0 0; font-size: 11px; color: rgba(148,217,255,0.75); }
dl { margin: 0; }
dl div { padding: 13px 0; border-top: 1px solid rgba(255,255,255,0.08); }
dt { margin-bottom: 5px; color: rgba(212, 228, 243, 0.48); font-size: 11px; }
dd { margin: 0; color: rgba(241, 247, 255, 0.88); font-size: 13px; line-height: 1.55; white-space: pre-wrap; }
.execution-output { max-height: 180px; overflow: auto; padding: 9px; border-radius: 8px; background: rgba(0, 0, 0, 0.2); font-family: ui-monospace, SFMono-Regular, Consolas, monospace; font-size: 12px; }
.execution-error { color: #d6b564; }
.detail-actions { display: grid; grid-template-columns: 1fr 1fr; gap: 9px; margin-top: auto; padding-top: 22px; }
.detail-actions :deep(.ant-btn-primary) { grid-column: span 2; }
.running-note { margin-top: auto; padding: 13px; border-radius: 11px; background: rgba(82, 188, 247, 0.1); color: rgba(201, 235, 255, 0.84); font-size: 12px; line-height: 1.65; }

@keyframes schedule-running-pulse {
  0%, 100% { box-shadow: 0 0 0 3px rgba(117, 225, 174, 0.15); }
  50% { box-shadow: 0 0 0 7px rgba(117, 225, 174, 0.05); }
}

@media (max-width: 880px) {
  .schedule-page { padding: 18px; }
  .schedule-hero, .agenda-toolbar { align-items: stretch; flex-direction: column; }
  .hero-actions { justify-content: flex-start; }
  .agenda-toolbar { gap: 10px; }
  .agenda-layout { grid-template-columns: 1fr; }
  .detail-panel { min-height: 270px; }
}

@media (max-width: 540px) {
  .schedule-hero { padding: 22px; }
  .week-strip { gap: 2px; }
  .week-day { min-width: 0; min-height: 46px; }
  .week-day strong { font-size: 14px; }
  .timeline-panel, .detail-panel { padding: 16px; }
  .timeline-list::before { left: 49px; }
  .timeline-item { grid-template-columns: 39px minmax(0, 1fr); gap: 18px; }
  .item-pin { left: -25px; }
}
</style>
