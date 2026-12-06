<template>
  <footer class="home-status" aria-label="运行状态">
    <RouterLink to="/intact" :class="{ active: runtimeReady && active > 0 }">
      <span v-if="runtimeReady">{{ active }} 执行中 · {{ queued }} 排队 · {{ dispatch }} 待派发</span>
      <span v-else>任务状态暂未同步</span>
    </RouterLink>
    <RouterLink to="/remote-devices">
      <CloudServerOutlined aria-hidden="true" />
      <span>Worker<span v-if="workerCount !== null"> · {{ online }}/{{ workerCount }} 在线</span></span>
      <ArrowRightOutlined aria-hidden="true" />
    </RouterLink>
  </footer>
</template>

<script setup>
import { ArrowRightOutlined, CloudServerOutlined } from '@ant-design/icons-vue'
import { RouterLink } from 'vue-router'

defineProps({
  active: Number,
  queued: Number,
  dispatch: Number,
  online: Number,
  workerCount: { type: Number, default: null },
  runtimeReady: Boolean
})
</script>

<style scoped>
.home-status { display: flex; flex-wrap: wrap; align-items: center; gap: 1px 10px; width: fit-content; border-block: 1px solid #9aafbc; background: rgba(239,246,251,.86); }
a { position: relative; display: inline-flex; align-items: center; gap: 7px; padding: 9px 11px; color: var(--ink); font-size: 12px; text-decoration: none; overflow: hidden; }
a:hover { background: #f6faff; color: #73501c; }
a.active::after { content: ""; position: absolute; bottom: 0; left: 0; width: 42%; height: 2px; background: linear-gradient(90deg, transparent, #8e6625, transparent); animation: active-signal 2.6s ease-in-out infinite; }
@keyframes active-signal { from { transform: translateX(-100%); } to { transform: translateX(245%); } }
@media (prefers-reduced-motion: reduce) { a.active::after { animation: none; } }
</style>
