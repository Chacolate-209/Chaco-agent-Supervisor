<template>
  <button class="page-back-link" :class="{ inline }" type="button" title="返回首页" @click="goHome">
    <span aria-hidden="true">←</span>
    <span>首页</span>
  </button>
</template>

<script setup>
import { useRouter } from 'vue-router'

defineProps({ inline: { type: Boolean, default: false } })

const router = useRouter()
const goHome = () => router.push('/home')
</script>

<style scoped>
.page-back-link {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  margin: 0 0 6px;
  padding: 3px 9px;
  border: 1px solid rgba(150, 120, 60, 0.4);
  background: rgba(248, 246, 237, 0.7);
  color: #74551d;
  font: 700 11px/1.4 ui-monospace, Consolas, monospace;
  letter-spacing: 0.04em;
  cursor: pointer;
}

.page-back-link.inline {
  margin: 0;
}

.page-back-link:hover {
  background: rgba(255, 248, 225, 0.95);
}
</style>
