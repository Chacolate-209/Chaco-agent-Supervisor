<template>
  <div
    ref="viewport"
    class="viewport"
    @wheel.prevent="wheel"
    @pointerdown="down"
    @pointermove="move"
    @pointerup="up"
    @pointercancel="up"
    @click.capture="guard"
  >
    <div v-if="!ready" class="map-loading" role="status">
      <button v-if="failed" @click="retry">地图加载失败，点击重试</button>
      <span v-else>正在进入基地…</span>
    </div>
    <img
      class="preload"
      :key="attempt"
      src="@/assets/role-base.png"
      alt=""
      fetchpriority="high"
      @load="ready = true"
      @error="failed = true"
    />
    <div v-if="ready" class="world" :style="worldStyle">
      <StationScene
        :counts="counts"
        :dim="dim"
        :lights="lights"
        :express="express"
        :effects="effects"
        @use="interact"
      />
      <svg v-if="visiblePaths.length" class="paths" :viewBox="'0 0 ' + width + ' ' + height">
        <polyline v-for="pet in visiblePaths" :key="pet.role.id" :points="line(pet)" />
      </svg>
      <button
        v-for="pet in pets"
        :key="pet.role.id"
        class="pet"
        :aria-label="pet.role.name"
        :title="pet.role.guest ? '巡游访客' : pet.role.name + ' · ' + pet.role.cli_provider"
        :style="{ transform: 'translate3d(' + pet.x + 'px,' + pet.y + 'px,0)', '--size': badgeScale }"
        :class="{
          riding: pet.lift,
          swing: pet.action === 'swing',
          sleeping: pet.action === 'sleep',
          dancing: pet.action === 'dance',
          selected: focusId === pet.role.id
        }"
        @click="choose(pet)"
      >
        <span v-if="!pet.role.guest || pet.activity" class="tag">{{
          pet.role.guest ? pet.activity : pet.role.name + (pet.activity ? ' · ' + pet.activity : '')
        }}</span>
        <span
          class="sprite"
          :style="{
            backgroundImage: art(pet.role.cli_provider),
            backgroundPosition: ((pet.frame % 4) * 100) / 3 + '% ' + (pet.frame < 4 ? 0 : 100) + '%',
            transform: 'scaleX(' + pet.face + ')'
          }"
        ></span>
      </button>
      <div
        v-if="effect"
        :key="effect.id"
        class="effect"
        :style="{ left: effect.x + 'px', top: effect.y - 105 + 'px' }"
      >
        {{ effect.text }}
      </div>
    </div>
  </div>
  <footer class="map-controls">
    <span>{{ tip || '滚轮缩放 · 拖动画面 · 点击菱形使用物品' }}</span>
    <div>
      <button :aria-pressed="showRoutes" title="显示角色当前路线" @click="showRoutes = !showRoutes">
        路线
      </button>
      <button :disabled="zoom <= 1" aria-label="缩小" @click="scaleAt(zoom / 1.25)"><MinusOutlined /></button>
      <button title="查看全景" @click="reset">{{ Math.round(zoom * 100) }}%</button>
      <button :disabled="zoom >= 3" aria-label="放大" @click="scaleAt(zoom * 1.25)"><PlusOutlined /></button>
      <button title="查看全景" aria-label="查看全景" @click="reset"><CompressOutlined /></button>
    </div>
  </footer>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref, reactive, shallowRef, watch, triggerRef } from 'vue'
import { MinusOutlined, PlusOutlined, CompressOutlined } from '@ant-design/icons-vue'
import { advance, spawn, cast, headTo, art, closest } from './residents'
import { width, height, byName } from './layout.mjs'
import StationScene from './StationScene.vue'
const props = defineProps({ state: { type: Object, required: true }, counts: Object })
const emit = defineEmits(['open', 'role'])
const dim = reactive({})
const effects = reactive({})
const lights = ref(true)
const express = ref(false)
const showRoutes = ref(false)
const viewport = ref(null)
const ready = ref(false),
  failed = ref(false),
  attempt = ref(0)
function retry() {
  failed.value = false
  attempt.value++
}
const pets = shallowRef([])
const tip = ref('')
const effect = ref(null)
const focusId = ref('')
const zoom = ref(1)
const size = ref({ w: 0, h: 0 })
const pan = ref({ x: 0, y: 0 })
const fit = computed(() => Math.min(size.value.w / width, size.value.h / height))
const scale = computed(() => fit.value * zoom.value)
const badgeScale = computed(() => Math.max(0.85, Math.min(3.1, 1 / (scale.value || 1))))
const worldStyle = computed(() => ({
  '--size': badgeScale.value,
  width: width + 'px',
  height: height + 'px',
  transform: `translate(${pan.value.x}px,${pan.value.y}px) scale(${scale.value})`
}))
const clamp = (v, total, visible) =>
  total <= visible ? (visible - total) / 2 : Math.min(0, Math.max(visible - total, v))
function position(x, y) {
  pan.value = {
    x: clamp(x, width * scale.value, size.value.w),
    y: clamp(y, height * scale.value, size.value.h)
  }
}
function reset() {
  zoom.value = 1
  position(0, 0)
}
function scaleAt(value, x = size.value.w / 2, y = size.value.h / 2) {
  const previous = zoom.value
  zoom.value = Math.max(1, Math.min(3, value))
  const ratio = zoom.value / previous
  position(x - (x - pan.value.x) * ratio, y - (y - pan.value.y) * ratio)
}
function wheel(e) {
  const bounds = viewport.value.getBoundingClientRect()
  scaleAt(zoom.value * Math.exp(-e.deltaY * 0.0015), e.clientX - bounds.left, e.clientY - bounds.top)
}
let drag,
  moved = false
function down(e) {
  if (e.button !== 0) return
  moved = false
  drag = { x: e.clientX, y: e.clientY, start: pan.value, id: e.pointerId }
}
function move(e) {
  if (drag?.id !== e.pointerId) return
  const dx = e.clientX - drag.x,
    dy = e.clientY - drag.y
  if (!moved && Math.hypot(dx, dy) < 5) return
  moved = true
  viewport.value.setPointerCapture(e.pointerId)
  position(drag.start.x + dx, drag.start.y + dy)
}
function up(e) {
  if (drag?.id === e.pointerId) drag = null
}
function guard(e) {
  if (moved && e.detail) e.stopPropagation()
}

let timer
function notice(text, room) {
  tip.value = text
  effect.value = room ? { x: room.x + room.w / 2, y: room.y - 62, text, id: Date.now() } : null
  clearTimeout(timer)
  timer = setTimeout(() => {
    tip.value = ''
    effect.value = null
    focusId.value = ''
  }, 5500)
}
function choose(pet) {
  if (!pet.role.guest) return emit('role', pet.role)
  pet.frame = 5
  pet.wait = 0.8
  pet.activity = '你好！'
  notice('巡游访客只在地图中玩耍，不参与讨论。')
}
const visiblePaths = computed(() =>
  pets.value.filter(
    (p) => p.path.length && (showRoutes.value || p.task?.manual || p.role.id === focusId.value)
  )
)
const line = (p) => [p, ...p.path].map((v) => v.x + ',' + (v.y - 6)).join(' ')
const timers = new Map()
function temporary(key, callback, duration = 5200) {
  clearTimeout(timers.get(key))
  timers.set(key, setTimeout(callback, duration))
}
function activate(room, action) {
  effects[room.name] = action
  temporary(room.name, () => delete effects[room.name])
}
function sendTo(room, id, item = room.items[0], count = 1) {
  const group = id ? pets.value.filter((p) => p.role.id === id) : closest(pets.value, room, item, count)
  if (!group.length) return
  const gathering = group.length > 1 ? { members: group } : null
  group.forEach((pet, i) => {
    headTo(pet, room, item, (i - (group.length - 1) / 2) * Math.min(101, room.w / group.length), true)
    if (gathering) pet.task.gathering = gathering
  })
  focusId.value = group[0].role.id
  notice((group.length > 1 ? group.length + ' 位居民' : group[0].role.name) + ' 正前往' + room.name, room)
}
function interact(room, item) {
  const action = item.action
  if (['讨论室', '留言板', '信箱', '游乐厅'].includes(action)) return emit('open', action)
  if (action === 'arcade') return emit('open', '节奏挑战')
  if (action === 'telescope') return emit('open', '观星台')
  if (action === 'lamp') {
    dim[room.name] = !dim[room.name]
    return notice(room.name + (dim[room.name] ? '已熄灯' : '已亮灯'))
  }
  if (action === 'lights') {
    lights.value = !lights.value
    return notice(lights.value ? '已开启走廊照明' : '已切换夜间照明')
  }
  if (action === 'delivery') {
    express.value = true
    temporary('delivery', () => (express.value = false), 9500)
    return notice('快递车正在中层连廊加速送件')
  }
  if (action === 'sleep') dim[room.name] = true
  if (action === 'book') dim[room.name] = false
  sendTo(room, null, item, action === 'gather' ? pets.value.length : action === 'pair' ? 2 : 1)
}
function arrive(pet, task) {
  const room = byName[task.room]
  if (task.gathering) {
    const group = task.gathering
    const waiting = group.members.some((p) => pets.value.includes(p) && p.task?.gathering === group)
    pet.wait = waiting ? 25 : 8
    if (waiting) {
      pet.activity = '等同伴'
      return
    }
    for (const member of group.members) {
      if (member.action === task.action && member.room === task.room) {
        member.wait = 8
        member.activity = task.activity
      }
    }
  }
  activate(room, task.action)
  if (!task.manual) return
  const outcomes = {
    book: ['翻开《山间夜行》', '翻开《星座图鉴》', '翻开《机械玩偶手册》'][Math.floor(Math.random() * 3)],
    coffee: '咖啡冲好了 ☕',
    cake: '拿到一块草莓蛋糕',
    water: '花坛浇好水了',
    dance: '开始跳舞 ♪',
    robot: '机器人已充能，巡游加速',
    sleep: '睡着了…',
    pair: '下午茶时间',
    swing: '荡起了秋千',
    gather: '在圆桌就座'
  }
  if (task.action === 'robot') {
    express.value = true
    temporary('delivery', () => (express.value = false), 12000)
  }
  if (outcomes[task.action])
    notice((task.gathering ? '大家' : pet.role.name) + ' · ' + outcomes[task.action], room)
}
function locate(id) {
  const pet = pets.value.find((p) => p.role.id === id)
  if (!pet) return
  zoom.value = 1.8
  position(size.value.w / 2 - pet.x * scale.value, size.value.h / 2 - (pet.y - 60) * scale.value)
  focusId.value = id
  notice(pet.role.name + ' · ' + (pet.activity || (pet.lift ? '乘电梯' : '散步')))
}
defineExpose({ locate, sendTo })
watch(
  () => props.state,
  (state) => {
    const today = new Date()
    const date = new Date(today.getTime() - today.getTimezoneOffset() * 60000).toISOString().slice(0, 10)
    pets.value = cast(state.roles).map((role, i) => {
      const pet = pets.value.find((p) => p.role.id === role.id) || spawn(role, i)
      pet.role = role
      const plan = state.residents[role.id]
      if (plan?.day === date && pet.day !== date) {
        pet.route = [...plan.route]
        pet.day = date
      }
      const job = state.queue.find((j) => j.role === role.id)
      if (job && !pet.busy) headTo(pet, byName[job.daily ? '信箱' : '讨论室'])
      pet.busy = !!job
      return pet
    })
  },
  { immediate: true }
)
let frame,
  observer,
  last = 0
function draw(now) {
  if (ready.value && now - last >= 32) {
    const dt = Math.min(0.09, (now - last) / 1000)
    for (const pet of pets.value) {
      const arrived = advance(pet, dt, now)
      if (arrived) arrive(pet, arrived)
    }
    triggerRef(pets)
    last = now
  }
  frame = requestAnimationFrame(draw)
}
onMounted(() => {
  observer = new ResizeObserver(([entry]) => {
    size.value = { w: entry.contentRect.width, h: entry.contentRect.height }
    reset()
  })
  observer.observe(viewport.value)
  frame = requestAnimationFrame(draw)
})
onBeforeUnmount(() => {
  observer?.disconnect()
  cancelAnimationFrame(frame)
  clearTimeout(timer)
  timers.forEach(clearTimeout)
})
</script>

<style scoped src="./map.css"></style>
