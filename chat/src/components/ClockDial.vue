<template>
  <div class="clock-dial">
    <div class="dial-head">
      <button type="button" :class="{ active: mode === 'hour' }" @click="mode = 'hour'">{{ hh }}</button>
      <span>:</span>
      <button type="button" :class="{ active: mode === 'minute' }" @click="mode = 'minute'">{{ mm }}</button>
      <span class="dial-label">{{ mode === 'hour' ? '选小时' : '选分钟' }}</span>
    </div>
    <svg class="dial-face" viewBox="0 0 240 240" @pointerdown="startDrag" @pointermove="drag" @pointerup="endDrag">
      <circle cx="120" cy="120" r="112" class="face" />
      <g class="ticks">
        <line v-for="n in 60" :key="n" :x1="tick(n, n % 5 === 0 ? 96 : 103).x" :y1="tick(n, n % 5 === 0 ? 96 : 103).y"
              :x2="tick(n, 106).x" :y2="tick(n, 106).y" :class="{ major: n % 5 === 0 }" />
      </g>
      <g class="numbers">
        <text v-for="n in 12" :key="n" :x="numPos(n).x" :y="numPos(n).y">{{ n }}</text>
      </g>
      <line :x1="120" :y1="120" :x2="hand.x" :y2="hand.y" class="hand" />
      <circle cx="120" cy="120" r="6" class="hub" />
      <circle :cx="hand.x" :cy="hand.y" r="14" class="handle" />
    </svg>
    <div class="dial-actions">
      <button type="button" class="ghost" @click="setNow">此刻</button>
      <span class="dial-value">{{ hh }}:{{ mm }}</span>
    </div>
  </div>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import dayjs from 'dayjs'

const props = defineProps({
  modelValue: { type: Object, default: null }
})
const emit = defineEmits(['update:modelValue'])

const mode = ref('hour')
const hour = ref(9)
const minute = ref(0)

const pad = (n) => String(n).padStart(2, '0')
const hh = computed(() => pad(hour.value))
const mm = computed(() => pad(minute.value))

watch(() => props.modelValue, (value) => {
  if (value && value.hour) {
    hour.value = value.hour()
    minute.value = value.minute()
  }
}, { immediate: true })

const emitValue = () => {
  const base = props.modelValue || dayjs()
  emit('update:modelValue', dayjs(base).hour(hour.value).minute(minute.value).second(0))
}

const tick = (index, radius) => {
  const angle = (index / 60) * Math.PI * 2 - Math.PI / 2
  return { x: 120 + Math.cos(angle) * radius, y: 120 + Math.sin(angle) * radius }
}
const numPos = (n) => {
  const angle = (n / 12) * Math.PI * 2 - Math.PI / 2
  return { x: 120 + Math.cos(angle) * 82, y: 120 + Math.sin(angle) * 82 + 5 }
}
const handAngle = computed(() => {
  if (mode.value === 'hour') return ((hour.value % 12) / 12) * 360
  return (minute.value / 60) * 360
})
const hand = computed(() => {
  const angle = (handAngle.value * Math.PI) / 180 - Math.PI / 2
  return { x: 120 + Math.cos(angle) * 86, y: 120 + Math.sin(angle) * 86 }
})

let dragging = false
const startDrag = (event) => {
  dragging = true
  applyPoint(event)
}
const drag = (event) => { if (dragging) applyPoint(event) }
const endDrag = () => { dragging = false }

const applyPoint = (event) => {
  const svg = event.currentTarget
  const rect = svg.getBoundingClientRect()
  const x = event.clientX - rect.left - rect.width / 2
  const y = event.clientY - rect.top - rect.height / 2
  let angle = (Math.atan2(y, x) * 180) / Math.PI + 90
  if (angle < 0) angle += 360
  if (mode.value === 'hour') {
    const value = Math.round(angle / 30) % 12
    hour.value = value === 0 ? 12 : value
  } else {
    minute.value = Math.round(angle / 6) % 60
  }
  emitValue()
}

const setNow = () => {
  const now = dayjs()
  hour.value = now.hour()
  minute.value = now.minute()
  emitValue()
}
</script>

<style scoped>
.clock-dial { display: flex; flex-direction: column; gap: 8px; align-items: stretch; }
.dial-head { display: flex; align-items: baseline; gap: 4px; font-size: 26px; color: var(--command-ink); }
.dial-head button { border: none; background: transparent; font-size: 26px; font-weight: 650; color: var(--command-ink-soft); cursor: pointer; padding: 0 4px; border-radius: 8px; }
.dial-head button.active { color: var(--command-ink); background: rgba(var(--command-blue-rgb), .12); }
.dial-label { margin-left: auto; font-size: 12px; color: var(--command-ink-faint); }
.dial-face { width: 100%; max-width: 280px; margin: 0 auto; touch-action: none; cursor: pointer; }
.face { fill: rgba(255, 255, 255, .72); stroke: rgba(var(--command-gold-rgb), .45); stroke-width: 1.5; }
.ticks line { stroke: rgba(34, 42, 46, .28); stroke-width: 1; }
.ticks line.major { stroke: rgba(34, 42, 46, .6); stroke-width: 2; }
.numbers text { fill: var(--command-ink); font-size: 15px; text-anchor: middle; }
.hand { stroke: var(--command-gold); stroke-width: 3; stroke-linecap: round; }
.hub { fill: var(--command-gold); }
.handle { fill: rgba(var(--command-gold-rgb), .18); stroke: var(--command-gold); stroke-width: 2; }
.dial-actions { display: flex; align-items: center; justify-content: space-between; }
.dial-actions .ghost { border: 1px solid rgba(var(--command-gold-rgb), .4); background: #fff; border-radius: 8px; padding: 4px 10px; color: var(--command-ink); cursor: pointer; font-size: 12px; }
.dial-value { font-size: 13px; color: var(--command-ink-soft); font-variant-numeric: tabular-nums; }
</style>
