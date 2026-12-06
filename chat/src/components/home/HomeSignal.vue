<template>
  <RouterLink v-if="count > 0" class="home-signal" :to="{ name: 'source-hub-weekly', query: { pending: '1', week } }">
    <AlertOutlined aria-hidden="true" />
    <span>信源 · 本周待整理 <b :key="pulse">{{ count }}</b> 条</span>
    <ArrowRightOutlined aria-hidden="true" />
  </RouterLink>
</template>

<script setup>
import { ref, watch } from 'vue'
import { AlertOutlined, ArrowRightOutlined } from '@ant-design/icons-vue'
import { RouterLink } from 'vue-router'

const props = defineProps({ count: Number, week: String })
const pulse = ref(0)
watch(() => props.count, (count, previous) => {
  if (count > previous) pulse.value++
})
</script>

<style scoped>
.home-signal {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  min-height: 42px;
  padding: 0 20px 0 12px;
  color: #fff4d7;
  background: linear-gradient(105deg, #294457, #193549);
  clip-path: polygon(0 0, calc(100% - 11px) 0, 100% 11px, 100% 100%, 0 100%);
  font-size: 13px;
  text-decoration: none;
}
.home-signal:hover, .home-signal:focus-visible { color: #fff; background: #34586c; }
.home-signal:focus-visible { box-shadow: inset 0 0 0 2px #f5cf79; }
.home-signal b { display: inline-block; color: #f5cf79; font-variant-numeric: tabular-nums; animation: signal-change .55s ease-out; }
@keyframes signal-change { 40% { color: #fff; text-shadow: 0 0 9px #ffe6a2; } }
@media (prefers-reduced-motion: reduce) { .home-signal b { animation: none; } }
</style>
