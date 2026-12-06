import { reactive } from 'vue'

const MAX_VISIBLE_NOTICES = 3
const listeners = new Set()

export const scheduleNoticeState = reactive({
  notices: [],
  sequence: 0
})

const normalizeText = (value) => String(value || '').replace(/\s+/g, ' ').trim()

export const scheduleNoticeLabel = (type) => {
  switch (String(type || '')) {
    case 'schedule_reminder':
      return '日程提醒'
    case 'schedule_agent_result':
      return '计划唤醒结果'
    case 'schedule_proactive':
      return '日程通知'
    default:
      return '日程'
  }
}

/**
 * Feed one schedule event from either the dedicated notice stream or the
 * legacy chat stream. Returns the stored notice (or null when unusable).
 */
export const pushScheduleNotice = (payload = {}) => {
  const text = normalizeText(payload.data ?? payload.content ?? payload.message)
  if (!text) return null
  const type = String(payload.type || 'schedule_notice')
  const conversationId = String(payload.conversation_id || '').trim()
  const notice = {
    id: `schedule-notice-${++scheduleNoticeState.sequence}`,
    type,
    label: scheduleNoticeLabel(type),
    text,
    affair: normalizeText(payload.affair),
    conversationId,
    scheduleId: String(payload.schedule_id || '').trim(),
    runId: String(payload.schedule_run_id || '').trim(),
    createdAt: Date.now()
  }
  scheduleNoticeState.notices.push(notice)
  if (scheduleNoticeState.notices.length > MAX_VISIBLE_NOTICES) {
    scheduleNoticeState.notices.splice(
      0,
      scheduleNoticeState.notices.length - MAX_VISIBLE_NOTICES
    )
  }
  for (const listener of listeners) {
    try {
      listener(notice)
    } catch (error) {
      console.warn('日程通知监听失败:', error)
    }
  }
  return notice
}

export const dismissScheduleNotice = (noticeId) => {
  const index = scheduleNoticeState.notices.findIndex((item) => item.id === noticeId)
  if (index >= 0) {
    scheduleNoticeState.notices.splice(index, 1)
  }
}

export const onScheduleNotice = (listener) => {
  if (typeof listener !== 'function') return () => {}
  listeners.add(listener)
  return () => listeners.delete(listener)
}
