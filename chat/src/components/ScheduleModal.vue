<template>
  <a-modal
    :visible="visible"
    :title="isEditing ? '编辑日程' : '手动新建日程'"
    @ok="handleSubmit"
    @cancel="handleCancel"
    @update:visible="$emit('update:visible', $event)"
    width="920px"
    :ok-button-props="{ disabled: !isFormValid }"
    ok-text="保存"
    cancel-text="取消"
    wrap-class-name="schedule-modal"
    class="schedule-modal"
    :mask-style="modalStyles.mask"
    :body-style="modalStyles.body"
  >
    <div class="schedule-form">
      <!-- 日程内容输入 -->
      <div class="form-item">
        <label class="form-label">日程内容</label>
        <a-textarea
          v-model:value="formData.content"
          placeholder="请输入日程内容"
          :rows="3"
          :maxlength="200"
          show-count
        />
      </div>

      <div class="sf-inline">
      <!-- 触发方式选择 -->
      <div class="form-item sf-cell">
        <label class="form-label">触发方式</label>
        <a-dropdown trigger="click" placement="bottomLeft">
          <button type="button" class="choice-btn">
            {{ triggerLabel }}<span class="caret">▾</span>
          </button>
          <template #overlay>
            <a-menu @click="({ key }) => pickTrigger(key)">
              <a-menu-item v-for="item in triggerOptions" :key="item.value">{{ item.label }}</a-menu-item>
            </a-menu>
          </template>
        </a-dropdown>
      </div>

      <!-- 日程类型 -->
      <div class="form-item sf-cell">
        <label class="form-label">类型</label>
        <a-dropdown trigger="click" placement="bottomLeft">
          <button type="button" class="choice-btn">
            {{ actionLabel }}<span class="caret">▾</span>
          </button>
          <template #overlay>
            <a-menu @click="({ key }) => (formData.actionType = key)">
              <a-menu-item v-for="item in actionOptions" :key="item.value">{{ item.label }}</a-menu-item>
            </a-menu>
          </template>
        </a-dropdown>
        <div class="form-tip" v-if="formData.actionType === 'agent'">
          到点后会读取最新行动、记忆和对话，再决定是否汇报或继续处理。
        </div>
      </div>

      <!-- 优先级 -->
      <div class="form-item sf-cell">
        <label class="form-label">优先级</label>
        <a-dropdown trigger="click" placement="bottomLeft">
          <button type="button" class="choice-btn">
            {{ priorityLabel }}<span class="caret">▾</span>
          </button>
          <template #overlay>
            <a-menu @click="({ key }) => (formData.priority = key)">
              <a-menu-item v-for="item in priorityOptions" :key="item.value">{{ item.label }}</a-menu-item>
            </a-menu>
          </template>
        </a-dropdown>
      </div>

      </div>

      <!-- 计划唤醒配置 -->
      <div class="form-item" v-if="formData.actionType === 'agent'">
        <label class="form-label">唤醒目标</label>
        <div class="form-tip form-tip--static">
          默认使用日程内容；也可以补充到点后需要主管判断或处理的事项。
        </div>
        <a-textarea
          v-model:value="formData.agentTask"
          placeholder="可选：填写到点后需要判断或处理的事项"
          :rows="2"
          :maxlength="300"
          show-count
          style="margin-top: 10px;"
        />
      </div>

      <!-- 指定时间选择 -->
      <div class="form-item form-item--time" v-if="formData.triggerType === 'specific'">
        <label class="form-label">选择日期时间</label>
        <a-date-picker
          v-model:value="specificDatePart"
          format="YYYY-MM-DD"
          placeholder="选择日期"
          :disabled-date="disabledDate"
          popup-class-name="schedule-modal-popup"
          style="width: 100%; margin-bottom: 12px;"
        />
        <ClockDial v-model="formData.specificDateTime" />
      </div>

      <!-- 每天重复时间选择 -->
      <div class="form-item form-item--time" v-if="formData.triggerType === 'daily'">
        <label class="form-label">每天执行时间</label>
        <a-time-picker
          v-model:value="formData.dailyTime"
          format="HH:mm"
          placeholder="选择每天执行的时间"
          style="width: 100%;"
          popup-class-name="schedule-modal-popup"
        />
      </div>
      <!-- 指定星期选择 -->
      <div class="form-item form-item--time" v-if="formData.triggerType === 'weekly'">
        <label class="form-label">选择星期</label>
        <a-checkbox-group v-model:value="formData.weekDays" style="width: 100%;">
          <a-row>
            <a-col :span="8" v-for="(day, index) in weekOptions" :key="index">
              <a-checkbox :value="index">{{ day }}</a-checkbox>
            </a-col>
          </a-row>
        </a-checkbox-group>
        <div class="form-subitem">
          <label class="form-label">执行时间</label>
          <a-time-picker
            v-model:value="formData.weeklyTime"
            format="HH:mm"
            placeholder="选择执行时间"
            style="width: 100%;"
            popup-class-name="schedule-modal-popup"
          />
        </div>
      </div>

      <!-- 工作日时间选择 -->
      <div class="form-item form-item--time" v-if="formData.triggerType === 'weekdays'">
        <label class="form-label">工作日执行时间</label>
        <a-time-picker
          v-model:value="formData.weekdaysTime"
          format="HH:mm"
          placeholder="选择工作日执行时间"
          style="width: 100%;"
          popup-class-name="schedule-modal-popup"
        />
        <div class="form-tip">将在周一至周五的指定时间执行</div>
      </div>

      <!-- 休息日时间选择 -->
      <div class="form-item form-item--time" v-if="formData.triggerType === 'weekends'">
        <label class="form-label">休息日执行时间</label>
        <a-time-picker
          v-model:value="formData.weekendsTime"
          format="HH:mm"
          placeholder="选择休息日执行时间"
          style="width: 100%;"
          popup-class-name="schedule-modal-popup"
        />
        <div class="form-tip">将在周六、周日的指定时间执行</div>
      </div>
    </div>
  </a-modal>
</template>

<script setup>
import { reactive, computed, watch } from 'vue'
import dayjs from 'dayjs'
import { message } from 'ant-design-vue'
import ClockDial from './ClockDial.vue'

const props = defineProps({
  visible: {
    type: Boolean,
    default: false
  },
  schedule: {
    type: Object,
    default: null
  }
})

const emit = defineEmits(['update:visible', 'submit'])

const weekOptions = ['周一', '周二', '周三', '周四', '周五', '周六', '周日']

const formData = reactive({
  content: '',
  triggerType: 'specific',
  actionType: 'reminder',
  agentTarget: 'task_processor',
  agentTask: '',
  remindBefore: 30,
  priority: 'normal',
  specificDateTime: null,
  dailyTime: null,
  weekDays: [],
  weeklyTime: null,
  weekdaysTime: null,
  weekendsTime: null
})

const isEditing = computed(() => Boolean(props.schedule?.id))

const triggerLabel = computed(() => triggerOptions.find((item) => item.value === formData.triggerType)?.label || '选择')
const actionLabel = computed(() => actionOptions.find((item) => item.value === formData.actionType)?.label || '选择')
const priorityLabel = computed(() => priorityOptions.find((item) => item.value === formData.priority)?.label || '选择')
const pickTrigger = (key) => {
  formData.triggerType = key
  onTriggerTypeChange()
}

const triggerOptions = [
  { label: '指定时间', value: 'specific' },
  { label: '每天', value: 'daily' },
  { label: '指定星期', value: 'weekly' },
  { label: '工作日', value: 'weekdays' },
  { label: '休息日', value: 'weekends' }
]
const actionOptions = [
  { label: '日程', value: 'reminder' },
  { label: '计划唤醒', value: 'agent' }
]
const priorityOptions = [
  { label: '高', value: 'high' },
  { label: '普通', value: 'normal' },
  { label: '低', value: 'low' }
]

const specificDatePart = computed({
  get: () => (formData.specificDateTime ? formData.specificDateTime.startOf('day') : null),
  set: (value) => {
    if (!value) return
    const time = formData.specificDateTime ? formData.specificDateTime : dayjs().hour(9).minute(0).second(0)
    formData.specificDateTime = dayjs(value).hour(time.hour()).minute(time.minute()).second(0)
  }
})
const specificTimePart = computed({
  get: () => (formData.specificDateTime ? formData.specificDateTime : null),
  set: (value) => {
    if (!value) return
    const base = formData.specificDateTime ? formData.specificDateTime : dayjs().startOf('day')
    formData.specificDateTime = dayjs(base).hour(value.hour()).minute(value.minute()).second(0)
  }
})

const modalStyles = {
  mask: {
    backgroundColor: 'rgba(0, 0, 0, 0.55)',
    backdropFilter: 'blur(6px)'
  },
  body: {
    background: 'transparent',
    paddingTop: '18px'
  }
}

// 表单验证
const isFormValid = computed(() => {
  if (!formData.content.trim()) return false
  
  switch (formData.triggerType) {
    case 'specific':
      return !!formData.specificDateTime
    case 'daily':
      return !!formData.dailyTime
    case 'weekly':
      return formData.weekDays.length > 0 && !!formData.weeklyTime
    case 'weekdays':
      return !!formData.weekdaysTime
    case 'weekends':
      return !!formData.weekendsTime
    default:
      return false
  }
})

// 禁用过去的日期
const disabledDate = (current) => {
  return current && current < dayjs().startOf('day')
}

// 触发方式改变时重置相关字段
const onTriggerTypeChange = () => {
  formData.specificDateTime = null
  formData.dailyTime = null
  formData.weekDays = []
  formData.weeklyTime = null
  formData.weekdaysTime = null
  formData.weekendsTime = null
}

const nextDateForAllowedDays = (allowedDays, timeValue) => {
  let candidate = dayjs()
    .hour(timeValue.hour())
    .minute(timeValue.minute())
    .second(0)
    .millisecond(0)

  for (let offset = 0; offset < 8; offset += 1) {
    const current = candidate.add(offset, 'day')
    const weekday = current.day() === 0 ? 6 : current.day() - 1
    if (allowedDays.includes(weekday) && !current.isBefore(dayjs())) {
      return current
    }
  }
  return candidate.add(1, 'day')
}

const applySchedule = (schedule) => {
  if (!schedule) return
  const date = schedule.date || schedule.datetime
  const parsed = date ? dayjs(date) : null
  const repeatType = schedule.repeat_type || schedule.repeatType || 'none'
  const weekday = parsed ? (parsed.day() === 0 ? 6 : parsed.day() - 1) : 0

  formData.content = schedule.affairs || schedule.content || schedule.task || ''
  formData.triggerType = ['none', 'daily', 'weekly', 'weekdays', 'weekends'].includes(repeatType)
    ? (repeatType === 'none' ? 'specific' : repeatType)
    : 'specific'
  formData.actionType = (schedule.kind === 'wake' || (schedule.action || 'reminder') === 'agent') ? 'agent' : 'reminder'
  formData.agentTarget = schedule.agent_target || schedule.agentTarget || 'task_processor'
  formData.agentTask = schedule.agent_task || schedule.agentTask || ''
  formData.remindBefore = Number(schedule.remind_before_minutes ?? 30) || 0
  formData.priority = schedule.priority || 'normal'
  formData.specificDateTime = parsed
  formData.dailyTime = parsed
  formData.weekDays = Array.isArray(schedule.repeat_weekdays) && schedule.repeat_weekdays.length
    ? [...schedule.repeat_weekdays]
    : [weekday]
  formData.weeklyTime = parsed
  formData.weekdaysTime = parsed
  formData.weekendsTime = parsed
}

// 处理提交
const handleSubmit = () => {
  if (!isFormValid.value) {
    message.warning('请完善日程信息')
    return
  }

  const scheduleData = {
    affairs: formData.content.trim(),
    triggerType: formData.triggerType,
    kind: formData.actionType === 'agent' ? 'wake' : 'schedule',
    action: formData.actionType,
    agent_target: formData.actionType === 'agent' ? formData.agentTarget : null,
    agent_task: formData.actionType === 'agent' ? (formData.agentTask || '').trim() : null,
    remind_before_minutes: 0,
    priority: formData.priority,
  }

  // 根据触发方式设置不同的数据
  switch (formData.triggerType) {
    case 'specific':
      scheduleData.date = formData.specificDateTime.format('YYYY-MM-DD HH:mm:ss')
      scheduleData.repeat_type = 'none'
      break
    case 'daily':
      // 设置为今天的指定时间，如果已过则设置为明天
      const dailyDateTime = dayjs().hour(formData.dailyTime.hour()).minute(formData.dailyTime.minute()).second(0)
      const targetDaily = dailyDateTime.isBefore(dayjs()) ? dailyDateTime.add(1, 'day') : dailyDateTime
      scheduleData.date = targetDaily.format('YYYY-MM-DD HH:mm:ss')
      scheduleData.repeat_type = 'daily'
      break
    case 'weekly':
      // 找到最近的指定星期几
      const selectedDays = [...formData.weekDays].sort()
      const weeklyDateTime = nextDateForAllowedDays(selectedDays, formData.weeklyTime)
      scheduleData.date = weeklyDateTime.format('YYYY-MM-DD HH:mm:ss')
      scheduleData.repeat_type = 'weekly'
      scheduleData.repeat_weekdays = selectedDays
      break
    case 'weekdays':
      // 找到下一个工作日
      const weekdaysDateTime = nextDateForAllowedDays([0, 1, 2, 3, 4], formData.weekdaysTime)
      scheduleData.date = weekdaysDateTime.format('YYYY-MM-DD HH:mm:ss')
      scheduleData.repeat_type = 'weekdays'
      break
    case 'weekends':
      // 找到下一个休息日
      const weekendsDateTime = nextDateForAllowedDays([5, 6], formData.weekendsTime)
      scheduleData.date = weekendsDateTime.format('YYYY-MM-DD HH:mm:ss')
      scheduleData.repeat_type = 'weekends'
      break
  }

  emit('submit', scheduleData)
}

// 处理取消
const handleCancel = () => {
  // 重置表单
  Object.assign(formData, {
    content: '',
    triggerType: 'specific',
    actionType: 'reminder',
    agentTarget: 'task_processor',
    agentTask: '',
    remindBefore: 30,
    priority: 'normal',
    specificDateTime: null,
    dailyTime: null,
    weekDays: [],
    weeklyTime: null,
    weekdaysTime: null,
    weekendsTime: null
  })
  emit('update:visible', false)
}

// 监听visible变化，关闭时重置表单
watch(() => props.visible, (newVal) => {
  if (newVal) {
    applySchedule(props.schedule)
  } else {
    handleCancel()
  }
})

watch(() => props.schedule, (schedule) => {
  if (props.visible) applySchedule(schedule)
}, { deep: true })
</script>

<style scoped>
.schedule-form {
  padding: 8px 0;
}

.form-item {
  margin-bottom: 16px;
  padding: 14px 14px 12px;
  border-radius: 12px;
  border: 2px solid transparent;
  background: linear-gradient(180deg, rgba(255, 255, 255, 0.085), rgba(255, 255, 255, 0.03)) padding-box,
    var(--tech-border-gradient) border-box;
  box-shadow: 0 16px 36px rgba(0, 0, 0, 0.35);
  position: relative;
  overflow: hidden;
}

.form-tip--static {
  padding: 9px 10px;
  border: 1px solid rgba(var(--tech-cyan-rgb), 0.18);
  border-radius: 9px;
  background: rgba(var(--tech-cyan-rgb), 0.06);
}

.form-item::before {
  content: '';
  position: absolute;
  inset: 0;
  background: radial-gradient(600px 180px at 20% 0%, rgba(var(--tech-cyan-rgb), 0.14), transparent 60%);
  opacity: 0.9;
  pointer-events: none;
}

.form-item::after {
  content: '';
  position: absolute;
  inset: 0;
  border-radius: inherit;
  background:
    linear-gradient(to right, rgba(var(--tech-silver-rgb), 0.55), transparent 70%) top left/22px 2px no-repeat,
    linear-gradient(to bottom, rgba(var(--tech-silver-rgb), 0.55), transparent 70%) top left/2px 22px no-repeat,
    linear-gradient(to left, rgba(var(--tech-blue2-rgb), 0.52), transparent 70%) top right/22px 2px no-repeat,
    linear-gradient(to bottom, rgba(var(--tech-blue2-rgb), 0.52), transparent 70%) top right/2px 22px no-repeat,
    linear-gradient(to right, rgba(var(--tech-cyan-rgb), 0.44), transparent 70%) bottom left/22px 2px no-repeat,
    linear-gradient(to top, rgba(var(--tech-cyan-rgb), 0.44), transparent 70%) bottom left/2px 22px no-repeat,
    linear-gradient(to left, rgba(var(--tech-silver-rgb), 0.44), transparent 70%) bottom right/22px 2px no-repeat,
    linear-gradient(to top, rgba(var(--tech-silver-rgb), 0.44), transparent 70%) bottom right/2px 22px no-repeat,
    linear-gradient(90deg, transparent 0%, rgba(var(--tech-silver-rgb), 0.26) 50%, transparent 100%) 50% 0/72% 1px
      no-repeat;
  opacity: 0.7;
  pointer-events: none;
}

.form-item:hover {
  background: linear-gradient(180deg, rgba(255, 255, 255, 0.1), rgba(255, 255, 255, 0.04)) padding-box,
    var(--tech-border-gradient-strong) border-box;
}

.form-item > * {
  position: relative;
}

.form-label {
  display: block;
  margin-bottom: 8px;
  font-weight: 500;
  color: var(--command-ink);
}

.form-tip {
  margin-top: 8px;
  font-size: 12px;
  color: var(--command-ink-soft);
}

.form-subitem {
  margin-top: 12px;
}

:global(.ant-modal-wrap.schedule-modal .ant-modal-content),
:global(.ant-modal.schedule-modal .ant-modal-content) {
  background: var(--tech-metal-brush),
    linear-gradient(180deg, rgba(255, 255, 255, 0.085), rgba(255, 255, 255, 0.03)) !important;
  background-blend-mode: overlay;
  border-radius: 14px !important;
  border: 1px solid transparent !important;
  box-shadow:
    0 0 0 1px rgba(var(--tech-blue-rgb), 0.16),
    0 0 26px rgba(var(--tech-blue-rgb), 0.12),
    0 24px 40px rgba(0, 0, 0, 0.45) !important;
  overflow: hidden;
  position: relative;
}

:global(.ant-modal-wrap.schedule-modal .ant-modal-content::before),
:global(.ant-modal.schedule-modal .ant-modal-content::before) {
  content: '';
  position: absolute;
  inset: 0;
  padding: 2px;
  border-radius: 14px;
  background:
    var(--tech-border-gradient-strong),
    linear-gradient(to right, rgba(var(--tech-silver-rgb), 0.55), transparent 70%) top left/24px 2px no-repeat,
    linear-gradient(to bottom, rgba(var(--tech-silver-rgb), 0.55), transparent 70%) top left/2px 24px no-repeat,
    linear-gradient(to left, rgba(var(--tech-blue2-rgb), 0.52), transparent 70%) top right/24px 2px no-repeat,
    linear-gradient(to bottom, rgba(var(--tech-blue2-rgb), 0.52), transparent 70%) top right/2px 24px no-repeat,
    linear-gradient(to right, rgba(var(--tech-cyan-rgb), 0.46), transparent 70%) bottom left/24px 2px no-repeat,
    linear-gradient(to top, rgba(var(--tech-cyan-rgb), 0.46), transparent 70%) bottom left/2px 24px no-repeat,
    linear-gradient(to left, rgba(var(--tech-silver-rgb), 0.45), transparent 70%) bottom right/24px 2px no-repeat,
    linear-gradient(to top, rgba(var(--tech-silver-rgb), 0.45), transparent 70%) bottom right/2px 24px no-repeat;
  -webkit-mask: linear-gradient(#000 0 0) content-box, linear-gradient(#000 0 0);
  -webkit-mask-composite: xor;
  mask-composite: exclude;
  opacity: 0.9;
  pointer-events: none;
}

:global(.ant-modal-wrap.schedule-modal .ant-modal-content::after),
:global(.ant-modal.schedule-modal .ant-modal-content::after) {
  content: '';
  position: absolute;
  top: -50%;
  left: -70%;
  width: 170%;
  height: 220%;
  background: var(--tech-metal-sweep);
  transform: rotate(14deg);
  opacity: 0;
  animation: schedule-modal-sweep 7.5s ease-in-out infinite;
  pointer-events: none;
}

@keyframes schedule-modal-sweep {
  0% {
    transform: translateX(-18%) rotate(14deg);
    opacity: 0;
  }
  20% {
    opacity: 0.12;
  }
  50% {
    transform: translateX(18%) rotate(14deg);
    opacity: 0.18;
  }
  80% {
    opacity: 0.12;
  }
  100% {
    transform: translateX(38%) rotate(14deg);
    opacity: 0;
  }
}

:global(.ant-modal-wrap.schedule-modal .ant-modal-header),
:global(.ant-modal.schedule-modal .ant-modal-header) {
  background: rgba(0, 0, 0, 0.14) !important;
  border-bottom: 1px solid rgba(var(--tech-silver-rgb), 0.12) !important;
}

:global(.ant-modal-wrap.schedule-modal .ant-modal-body),
:global(.ant-modal.schedule-modal .ant-modal-body) {
  background: transparent !important;
}

:global(.ant-modal-wrap.schedule-modal .ant-modal-footer),
:global(.ant-modal.schedule-modal .ant-modal-footer) {
  border-top: 1px solid rgba(var(--tech-silver-rgb), 0.12) !important;
  background: rgba(0, 0, 0, 0.14) !important;
}

:global(.ant-modal-wrap.schedule-modal .ant-modal-title),
:global(.ant-modal.schedule-modal .ant-modal-title) {
  color: var(--command-ink);
  background: var(--tech-text-gradient);
  -webkit-background-clip: text;
  background-clip: text;
  -webkit-text-fill-color: transparent;
}

:global(.ant-modal-wrap.schedule-modal .ant-modal-close-x),
:global(.ant-modal.schedule-modal .ant-modal-close-x) {
  color: var(--command-ink-soft);
}

:deep(.ant-radio-group) {
  width: 100%;
}

:global(.schedule-modal .schedule-trigger-group),
:global(.schedule-modal .schedule-action-group) {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
}

:global(.schedule-modal .schedule-trigger-group .ant-radio-button-wrapper),
:global(.schedule-modal .schedule-action-group .ant-radio-button-wrapper) {
  border-radius: 999px !important;
  margin-left: 0 !important;
  border: 1px solid transparent !important;
  background: linear-gradient(180deg, rgba(255, 255, 255, 0.08), rgba(255, 255, 255, 0.03)) padding-box,
    var(--tech-border-gradient) border-box !important;
  color: var(--command-ink) !important;
  transition: all 0.18s ease;
  padding-inline: 14px;
  height: 34px;
  line-height: 32px;
}

:global(.schedule-modal .schedule-trigger-group .ant-radio-button-wrapper::before),
:global(.schedule-modal .schedule-action-group .ant-radio-button-wrapper::before) {
  display: none !important;
}

:global(.schedule-modal .schedule-trigger-group .ant-radio-button-wrapper:hover),
:global(.schedule-modal .schedule-action-group .ant-radio-button-wrapper:hover) {
  transform: translateY(-1px);
  box-shadow: 0 6px 16px rgba(0, 0, 0, 0.28);
}

:global(.schedule-modal .schedule-trigger-group .ant-radio-button-wrapper-checked:not(.ant-radio-button-wrapper-disabled)),
:global(.schedule-modal .schedule-action-group .ant-radio-button-wrapper-checked:not(.ant-radio-button-wrapper-disabled)) {
  border-color: transparent !important;
  background: var(--tech-accent-gradient) !important;
  color: var(--command-ink) !important;
  box-shadow: 0 10px 22px rgba(var(--tech-blue-rgb), 0.18);
}

:global(.ant-modal-wrap.schedule-modal .ant-input),
:global(.ant-modal-wrap.schedule-modal .ant-input-affix-wrapper),
:global(.ant-modal-wrap.schedule-modal .ant-picker),
:global(.ant-modal-wrap.schedule-modal .ant-select-selector),
:global(.ant-modal.schedule-modal .ant-input),
:global(.ant-modal.schedule-modal .ant-input-affix-wrapper),
:global(.ant-modal.schedule-modal .ant-picker),
:global(.ant-modal.schedule-modal .ant-select-selector) {
  border: 1px solid transparent !important;
  background: linear-gradient(180deg, rgba(255, 255, 255, 0.1), rgba(255, 255, 255, 0.04)) padding-box,
    var(--tech-border-gradient) border-box !important;
  color: var(--command-ink) !important;
}

:global(.ant-modal-wrap.schedule-modal .ant-input::placeholder),
:global(.ant-modal.schedule-modal .ant-input::placeholder) {
  color: var(--command-ink-soft);
}

:global(.ant-modal-wrap.schedule-modal .ant-btn-primary),
:global(.ant-modal.schedule-modal .ant-btn-primary) {
  border: none;
  background: var(--tech-accent-gradient) !important;
  box-shadow: 0 10px 22px rgba(var(--tech-blue-rgb), 0.18);
}

:global(.ant-modal-wrap.schedule-modal .ant-btn-default),
:global(.ant-modal.schedule-modal .ant-btn-default) {
  color: var(--command-ink);
  background: rgba(255, 255, 255, 0.06) !important;
  border-color: var(--command-ink-faint) !important;
}

/* Dropdown / Picker panels are rendered in portals (outside modal DOM) */
:global(.schedule-modal-popup) {
  background: rgba(8, 12, 22, 0.92) !important;
  border: 1px solid rgba(var(--tech-silver-rgb), 0.12) !important;
  box-shadow: 0 12px 26px rgba(0, 0, 0, 0.55) !important;
}

:global(.schedule-modal-popup.ant-select-dropdown) {
  padding: 8px;
}

:global(.schedule-modal-popup .ant-select-item) {
  color: var(--command-ink);
}

:global(.schedule-modal-popup .ant-select-item-option-active:not(.ant-select-item-option-disabled)) {
  background: rgba(var(--tech-blue-rgb), 0.16) !important;
}

:global(.schedule-modal-popup .ant-select-item-option-selected:not(.ant-select-item-option-disabled)) {
  background: rgba(var(--tech-cyan-rgb), 0.16) !important;
  color: var(--command-ink) !important;
}

:global(.schedule-modal-popup.ant-picker-dropdown .ant-picker-panel-container) {
  background: rgba(8, 12, 22, 0.92) !important;
  border: 1px solid rgba(var(--tech-silver-rgb), 0.12) !important;
  border-radius: 12px;
  overflow: hidden;
}

:global(.schedule-modal-popup.ant-picker-dropdown .ant-picker-header) {
  border-bottom: 1px solid rgba(255, 255, 255, 0.08) !important;
}

:global(.schedule-modal-popup.ant-picker-dropdown .ant-picker-content th) {
  color: var(--command-ink);
}

:global(.schedule-modal-popup.ant-picker-dropdown .ant-picker-cell-in-view .ant-picker-cell-inner) {
  color: var(--command-ink) !important;
}

:global(.schedule-modal-popup.ant-picker-dropdown .ant-picker-cell:not(.ant-picker-cell-in-view) .ant-picker-cell-inner) {
  color: var(--command-ink-faint) !important;
}

:global(.schedule-modal-popup.ant-picker-dropdown .ant-picker-header-view),
:global(.schedule-modal-popup.ant-picker-dropdown .ant-picker-header button),
:global(.schedule-modal-popup.ant-picker-dropdown .ant-picker-header button span),
:global(.schedule-modal-popup.ant-picker-dropdown .ant-picker-time-panel-column-count) {
  color: var(--command-ink) !important;
}

:global(.schedule-modal-popup.ant-picker-dropdown .ant-picker-time-panel) {
  background: transparent !important;
}

:global(.schedule-modal-popup.ant-picker-dropdown .ant-picker-time-panel-column) {
  border-left-color: var(--command-ink-faint) !important;
}

:global(.schedule-modal-popup.ant-picker-dropdown .ant-picker-time-panel-column > li.ant-picker-time-panel-cell .ant-picker-time-panel-cell-inner) {
  color: var(--command-ink) !important;
}

:global(.schedule-modal-popup.ant-picker-dropdown .ant-picker-time-panel-column > li.ant-picker-time-panel-cell:hover .ant-picker-time-panel-cell-inner) {
  background: rgba(var(--tech-blue-rgb), 0.14) !important;
  color: var(--command-ink) !important;
}

:global(.schedule-modal-popup.ant-picker-dropdown .ant-picker-time-panel-column > li.ant-picker-time-panel-cell-selected .ant-picker-time-panel-cell-inner) {
  background: rgba(var(--tech-blue-rgb), 0.22) !important;
  color: var(--command-ink) !important;
}

:global(.schedule-modal-popup.ant-picker-dropdown .ant-picker-time-panel-column > li.ant-picker-time-panel-cell-disabled .ant-picker-time-panel-cell-inner) {
  color: var(--command-ink-faint) !important;
}

:global(.schedule-modal-popup.ant-picker-dropdown .ant-picker-footer) {
  border-top: 1px solid rgba(255, 255, 255, 0.08) !important;
}

:global(.schedule-modal-popup.ant-picker-dropdown .ant-picker-now .ant-btn-link),
:global(.schedule-modal-popup.ant-picker-dropdown .ant-picker-now-btn) {
  color: rgba(var(--tech-blue2-rgb), 0.96) !important;
}

:global(.schedule-modal-popup.ant-picker-dropdown .ant-picker-ok button) {
  color: var(--command-ink) !important;
  border-color: rgba(var(--tech-blue2-rgb), 0.38) !important;
  background: linear-gradient(180deg, rgba(var(--tech-blue-rgb), 0.3), rgba(var(--tech-cyan-rgb), 0.22)) !important;
}

:global(.schedule-modal-popup.ant-picker-dropdown .ant-picker-ok button:disabled) {
  color: var(--command-ink-faint) !important;
  border-color: var(--command-ink-faint) !important;
  background: rgba(255, 255, 255, 0.04) !important;
}

.choice-btn {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  min-width: 132px;
  justify-content: space-between;
  padding: 7px 12px;
  border: 1px solid rgba(var(--command-gold-rgb), .4);
  border-radius: 10px;
  background: #fff;
  color: var(--command-ink);
  font-size: 13px;
  cursor: pointer;
}

.choice-btn:hover {
  border-color: rgba(var(--command-gold-rgb), .7);
  background: rgba(255, 255, 255, .9);
}

.choice-btn .caret {
  color: var(--command-ink-faint);
  font-size: 11px;
}


.schedule-form {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 360px;
  gap: 14px;
  align-items: start;
}

.schedule-form > .form-item,
.schedule-form > .sf-inline {
  grid-column: 1;
}

.schedule-form > .form-item--time {
  grid-column: 2;
  grid-row: 1 / span 30;
}

.sf-left,
.sf-right {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-width: 0;
}

.sf-inline {
  display: flex;
  gap: 12px;
  align-items: flex-end;
}

.sf-inline .sf-cell {
  flex: 1;
  min-width: 0;
  margin-bottom: 0;
}

.sf-inline .choice-btn {
  width: 100%;
}

.schedule-modal :deep(.ant-modal-content) {
  background: linear-gradient(150deg, #fbfcfc, #e9eded 60%, #f4f6f5) !important;
  border: 1px solid rgba(var(--command-gold-rgb), .45) !important;
}

.schedule-modal :deep(.ant-modal-header) {
  background: transparent !important;
}

.schedule-modal :deep(.ant-modal-title) {
  color: var(--command-ink) !important;
}

</style>