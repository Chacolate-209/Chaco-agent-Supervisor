<template>
  <div
    v-if="notices.length"
    class="schedule-notice-bar"
    :class="{ 'schedule-notice-bar--home': route.name === 'home' }"
    role="status"
    aria-live="polite"
  >
    <article
      v-for="notice in notices"
      :key="notice.id"
      class="schedule-notice"
      :class="`schedule-notice--${notice.type}`"
    >
      <div class="schedule-notice__head">
        <span class="schedule-notice__label">{{ notice.label }}</span>
        <span class="schedule-notice__time">{{ formatTime(notice.createdAt) }}</span>
        <button
          type="button"
          class="schedule-notice__close"
          aria-label="关闭通知"
          @click.stop="dismissScheduleNotice(notice.id)"
        >
          ×
        </button>
      </div>
      <button
        type="button"
        class="schedule-notice__body"
        :class="{ 'is-link': Boolean(notice.conversationId) }"
        @click="openNotice(notice)"
      >
        {{ notice.text }}
      </button>
      <div v-if="notice.conversationId" class="schedule-notice__hint">
        {{ isCurrentConversation(notice) ? '当前对话' : '点击查看对应对话' }}
      </div>
    </article>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import {
  dismissScheduleNotice,
  scheduleNoticeState
} from '@/stores/scheduleNotice'

const route = useRoute()
const router = useRouter()

const notices = computed(() => scheduleNoticeState.notices)

const ACTIVE_CONVERSATION_KEY = 'intact-view-active-conversation-id'

const isCurrentConversation = (notice) => {
  if (route.name !== 'intact') return false
  try {
    return (
      String(localStorage.getItem(ACTIVE_CONVERSATION_KEY) || '').trim() ===
      String(notice?.conversationId || '').trim()
    )
  } catch (error) {
    return false
  }
}

const formatTime = (timestamp) => {
  try {
    return new Date(timestamp).toLocaleTimeString('zh-CN', {
      hour: '2-digit',
      minute: '2-digit'
    })
  } catch (error) {
    return ''
  }
}

const openNotice = (notice) => {
  const conversationId = String(notice?.conversationId || '').trim()
  dismissScheduleNotice(notice.id)
  if (!conversationId) return
  if (route.name === 'intact') {
    window.dispatchEvent(
      new CustomEvent('chaco:open-conversation', { detail: { conversationId } })
    )
    return
  }
  try {
    sessionStorage.setItem('chaco-pending-schedule-conversation', conversationId)
  } catch (error) {
    // private mode / storage disabled: the conversation switch just won't happen
  }
  router.push('/intact')
}
</script>

<style lang="less" scoped>
.schedule-notice-bar {
  position: fixed;
  top: 34px;
  left: 50%;
  z-index: 10030;
  display: flex;
  width: min(560px, 92vw);
  flex-direction: column;
  gap: 8px;
  transform: translateX(-50%);
  pointer-events: none;
}

.schedule-notice-bar--home {
  top: 88px;
  left: clamp(24px, 4.5vw, 80px);
  width: min(420px, calc(100vw - 48px));
  transform: none;
}

.schedule-notice {
  position: relative;
  padding: 9px 12px 10px;
  border: 1px solid rgba(var(--tech-cyan-rgb), 0.32);
  border-left: 3px solid #5eead4;
  background: linear-gradient(135deg, rgba(8, 26, 42, 0.96), rgba(6, 17, 30, 0.94));
  box-shadow: 0 10px 24px rgba(1, 8, 18, 0.32), inset 0 0 0 1px rgba(255, 255, 255, 0.04);
  /* The card keeps its dark metal surface in both themes, so its base text
     colour must stay light: inheriting the page ink (#222a2e) made the whole
     reminder unreadable on this background. */
  color: #edf6fb;
  pointer-events: auto;
  backdrop-filter: blur(10px);
  clip-path: polygon(0 0, 100% 0, 100% calc(100% - 8px), calc(100% - 8px) 100%, 0 100%);
  animation: schedule-notice-in 0.18s ease-out;
}

.schedule-notice--schedule_agent_result {
  border-left-color: #fbbf24;
  border-color: rgba(251, 191, 36, 0.28);
}

.schedule-notice--schedule_proactive {
  border-left-color: #60a5fa;
  border-color: rgba(96, 165, 250, 0.28);
}

.schedule-notice__head {
  display: flex;
  align-items: center;
  gap: 8px;
}

.schedule-notice__label {
  font-size: 12px;
  font-weight: 700;
  letter-spacing: 0.08em;
  color: #78f4df;
}

.schedule-notice--schedule_agent_result .schedule-notice__label {
  color: #fcd34d;
}

.schedule-notice--schedule_proactive .schedule-notice__label {
  color: #93c5fd;
}

.schedule-notice__time {
  font-size: 11px;
  color: rgba(206, 232, 247, 0.6);
}

.schedule-notice__close {
  margin-left: auto;
  padding: 0 2px;
  border: 0;
  background: transparent;
  color: rgba(206, 232, 247, 0.62);
  font-size: 16px;
  line-height: 1;
  cursor: pointer;
}

.schedule-notice__close:hover {
  color: #ffffff;
}

.schedule-notice__body {
  display: block;
  width: 100%;
  margin-top: 4px;
  padding: 0;
  border: 0;
  background: transparent;
  /* The card keeps its dark metal surface in both themes; inheriting the
     page text colour made the reminder body unreadable.  The fill colour is
     pinned too: a themed -webkit-text-fill-color would otherwise win over
     `color` for text painting. */
  color: #edf6fb !important;
  -webkit-text-fill-color: #edf6fb;
  font: inherit;
  font-size: 13px;
  line-height: 1.5;
  text-align: left;
  white-space: pre-wrap;
  word-break: break-word;
  cursor: default;
}

.schedule-notice__body.is-link {
  cursor: pointer;
}

.schedule-notice__hint {
  margin-top: 4px;
  font-size: 11px;
  color: rgba(120, 244, 223, 0.72);
}

@keyframes schedule-notice-in {
  from {
    opacity: 0;
    transform: translateY(-6px);
  }
  to {
    opacity: 1;
    transform: translateY(0);
  }
}
</style>
