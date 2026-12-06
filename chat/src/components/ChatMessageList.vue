<template>
  <div class="message-list">
    <template v-for="(message, index) in messages" :key="message.id || `message-${index}`">
      <div v-if="message.type === 'date-divider'" class="date-divider">
        <span>{{ message.text }}</span>
      </div>
      <div v-else class="message-row" :class="`message-row--${message.type}`">
        <ChatMessage :message="message" />
      </div>
    </template>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import ChatMessage from './ChatMessage.vue'

const props = defineProps({
  messages: {
    type: Array,
    default: () => []
  }
})

const messages = computed(() => props.messages || [])
</script>

<style scoped lang="less">
.message-list {
  display: flex;
  flex-direction: column;
  gap: 0;
  width: 100%;
}

.message-row {
  display: flex;
  width: 100%;
  min-width: 0;
}

.message-row--sent {
  justify-content: flex-end;
}

.message-row--received {
  justify-content: flex-start;
}

.date-divider {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 12px;
  padding: 10px 0 18px;

  &::before,
  &::after {
    content: '';
    width: min(18%, 92px);
    height: 1px;
    background: linear-gradient(90deg, transparent, rgba(var(--command-gold-rgb), .48));
  }

  &::after {
    background: linear-gradient(90deg, rgba(var(--command-gold-rgb), .48), transparent);
  }

  span {
    padding: 0;
    border: 0;
    border-radius: 0;
    color: var(--command-ink-faint);
    background: transparent;
    font-size: 10px;
    line-height: 16px;
    letter-spacing: .14em;
  }
}
</style>
