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
        :playing="!!match && !express"
        :cart="match?.phase === 'play' ? match.sim.cart : null"
        :effects="effects"
        @use="interact"
      />
      <svg v-if="visiblePaths.length" class="paths" :viewBox="'0 0 ' + width + ' ' + height">
        <polyline v-for="pet in visiblePaths" :key="pet.role.id" :points="line(pet)" />
      </svg>
      <BridgeGame v-if="match" :match="match" @tap="match.sim.tap()" />
      <canvas
        ref="stage"
        width="1248"
        height="690"
        v-show="onStage"
        class="room-stage"
        :style="stageStyle"
        :aria-label="show?.item.title"
      />
      <button
        v-for="pet in pets"
        :key="pet.role.id"
        class="pet"
        :aria-label="pet.role.name"
        :title="pet.role.guest ? '巡游访客' : pet.role.name + ' · ' + pet.role.cli_provider"
        :style="petStyle(pet)"
        :class="{
          riding: pet.lift,
          interacting: !!pet.pose,
          performing: onStage && show.members.includes(pet),
          swing: pet.action === 'swing',
          sleeping: pet.action === 'sleep',
          dancing: pet.action === 'dance',
          selected: focusId === pet.role.id
        }"
        @click="choose(pet)"
      >
        <span v-if="!pet.pose && (!pet.role.guest || pet.activity)" class="tag">{{
          pet.role.guest ? pet.activity : pet.role.name + (pet.activity ? ' · ' + pet.activity : '')
        }}</span>
        <span class="sprite" :style="spriteStyle(pet)"></span>
        <PetCue v-if="pet.pose?.cue" :cue="pet.pose.cue" />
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
    <span class="hint">{{
      tip || (show ? showHint : match ? matchHint : '滚轮缩放 · 拖动画面 · 点击菱形使用物品')
    }}</span>
    <div class="games">
      <template v-if="show">
        <button @click="watchShow">
          {{ show.item.title }} ·
          {{ show.phase === 'gather' ? show.ready + '/' + show.members.length : '观看' }}
        </button>
        <button @click="play.stopShow()">结束互动</button>
      </template>
      <template v-else-if="match">
        <button @click="watchGame">看比赛</button>
        <button @click="play.stop()">结束比赛</button>
      </template>
      <template v-else>
        <button aria-label="走廊短跑" @click="startGame('race')"><FlagOutlined /> 走廊短跑</button>
        <button aria-label="气球对打" @click="startGame('balloon')"><RocketOutlined /> 气球对打</button>
      </template>
    </div>
    <div>
      <button :aria-pressed="showRoutes" title="显示角色当前路线" @click="showRoutes = !showRoutes">
        路线
      </button>
      <button :disabled="zoom <= 1" aria-label="缩小" @click="scaleAt(zoom / 1.25)"><MinusOutlined /></button>
      <button title="查看全景" @click="reset">{{ Math.round(zoom * 100) }}%</button>
      <button :disabled="zoom >= 4" aria-label="放大" @click="scaleAt(zoom * 1.25)"><PlusOutlined /></button>
      <button title="查看全景" aria-label="查看全景" @click="reset"><CompressOutlined /></button>
    </div>
  </footer>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref, reactive, shallowRef, watch, triggerRef } from 'vue'
import {
  MinusOutlined,
  PlusOutlined,
  CompressOutlined,
  FlagOutlined,
  RocketOutlined
} from '@ant-design/icons-vue'
import { advance, spawn, cast, headTo, art, closest, walk, spriteUrl } from './residents'
import { roomAnimation } from './roomAnimation'
import roomAtlas from '@/assets/base-rooms.png'
import { createPlayground, track } from './playground.mjs'
import BridgeGame from './BridgeGame.vue'
import PetCue from './PetCue.vue'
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
const play = createPlayground()
const show = shallowRef(null)
const stage = ref(null)
const onStage = ref(false)
const showHint = computed(
  () =>
    show.value.room.name + ' · ' + (show.value.phase === 'gather' ? '等待居民到场' : show.value.item.title)
)
const stageStyle = computed(() => {
  const r = show.value?.room
  return r ? { left: r.x + 'px', top: r.y - r.h + 6 + 'px', width: r.w + 'px', height: r.h + 'px' } : {}
})
const sheets = new Map()
function sheet(url) {
  if (!sheets.has(url)) {
    const image = new Image()
    image.src = url
    sheets.set(url, image)
  }
  return sheets.get(url)
}
let currentShow, renderShow, images, followShow
function updateShow() {
  const event = play.show
  if (followShow !== event) followShow = null
  if (event !== currentShow) {
    currentShow = event
    renderShow = null
    if (event) {
      const sprites = event.members.map((p) =>
        [false, true].map((gesture) => sheet(spriteUrl(p.role.cli_provider, gesture)))
      )
      const background = sheet(roomAtlas)
      images = [background, ...sprites.flat()]
      renderShow = roomAnimation(stage.value, background, sprites)
    }
  }
  onStage.value = event?.phase === 'play' && images.every((im) => im.complete && im.naturalWidth)
  if (onStage.value && followShow) watchShow()
  if (onStage.value) renderShow(event)
  show.value = event && { ...event }
}
const match = shallowRef(null)
const matchHint = computed(() => {
  const game = match.value
  if (game?.kind === 'balloon' && game.phase === 'play') return '点击气球，帮居民接球'
  return game ? game.title + ' · ' + game.label : ''
})
const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)')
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
function petStyle(p) {
  const pose = p.pose
  return {
    transform: `translate3d(${p.x + (pose?.offset || 0)}px,${p.y + (pose?.lane || 0)}px,0)`,
    '--size': badgeScale.value,
    '--rise': -(pose?.rise || 0) + 'px',
    '--face': p.face,
    zIndex: pose?.cue === 'crown' ? 6 : pose ? 3 : 1
  }
}
function spriteStyle(p) {
  const frame = p.pose?.frame ?? p.frame
  const gesture = frame === 'gesture'
  return {
    backgroundImage: art(p.role.cli_provider, gesture),
    backgroundPosition: gesture
      ? 'center bottom'
      : ((frame % 4) * 100) / 3 + '% ' + (frame < 4 ? 0 : 100) + '%',
    backgroundSize: gesture ? 'contain' : undefined,
    transform: `translateY(var(--rise)) rotate(${p.pose?.tilt || 0}deg) scaleX(${p.face})`
  }
}
function watchGame() {
  zoom.value = Math.max(1, Math.min(3, size.value.w / (1080 * fit.value)))
  position(size.value.w / 2 - track.mid * scale.value, size.value.h / 2 - (track.y - 140) * scale.value)
}
function watchShow() {
  followShow = null
  const r = play.show?.room
  if (!r) return
  zoom.value = Math.max(
    1,
    Math.min(4, size.value.w / ((r.w + 178) * fit.value), size.value.h / ((r.h + 132) * fit.value))
  )
  position(size.value.w / 2 - (r.x + r.w / 2) * scale.value, size.value.h / 2 - (r.y - r.h / 2) * scale.value)
}
function startGame(kind) {
  if (!ready.value || !play.start(kind, pets.value)) return notice('需要两位空闲居民才能开赛')
  match.value = play.match
  express.value = false
  watchGame()
}
const clamp = (v, total, visible) =>
  total <= visible ? (visible - total) / 2 : Math.min(0, Math.max(visible - total, v))
function position(x, y) {
  pan.value = {
    x: clamp(x, width * scale.value, size.value.w),
    y: clamp(y, height * scale.value, size.value.h)
  }
}
function reset() {
  followShow = null
  zoom.value = 1
  position(0, 0)
}
function scaleAt(value, x = size.value.w / 2, y = size.value.h / 2) {
  followShow = null
  const previous = zoom.value
  zoom.value = Math.max(1, Math.min(4, value))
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
  followShow = null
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
  if (pet.pose) return
  pet.frame = 5
  pet.wait = 0.8
  pet.activity = '你好！'
  notice('巡游访客只在地图中玩耍，不参与讨论。')
}
const visiblePaths = computed(() =>
  pets.value.filter(
    (p) =>
      p.path.length &&
      (showRoutes.value ||
        p.task?.manual ||
        p.role.id === focusId.value ||
        (show.value?.manual && show.value.members.includes(p)))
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
  const available = pets.value.filter((p) => !p.busy)
  const group = id ? available.filter((p) => p.role.id === id) : closest(available, room, item, count)
  if (!group.length) return notice('角色正在工作，稍后再试')
  const gathering = group.length > 1 ? { members: group } : null
  group.forEach((pet, i) => {
    play.interrupt(pet)
    headTo(pet, room, item, (i - (group.length - 1) / 2) * Math.min(101, room.w / group.length), true)
    if (gathering) pet.task.gathering = gathering
  })
  focusId.value = group[0].role.id
  notice((group.length > 1 ? group.length + ' 位居民' : group[0].role.name) + ' 正前往' + room.name, room)
}
function interact(room, item) {
  const action = item.action
  if (room.studio) {
    if (play.show?.item === item) return watchShow()
    if (!play.startShow(room, item, pets.value))
      return notice(item.title + '需要 ' + item.places.length + ' 位空闲居民')
    clearTimeout(timer)
    tip.value = ''
    effect.value = null
    focusId.value = ''
    if (!reducedMotion.matches) {
      reset()
      followShow = play.show
    }
    return
  }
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
    play.stop()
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
    play.stop()
    express.value = true
    temporary('delivery', () => (express.value = false), 12000)
  }
  if (outcomes[task.action])
    notice((task.gathering ? '大家' : pet.role.name) + ' · ' + outcomes[task.action], room)
}
function locate(id) {
  followShow = null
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
        if (plan.route.length) play.interrupt(pet)
        pet.route = [...plan.route]
        pet.day = date
      }
      const job = state.queue.find((j) => j.role === role.id)
      if (job && !pet.busy) {
        play.interrupt(pet)
        headTo(pet, byName[job.daily ? '信箱' : '讨论室'])
      }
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
  if (ready.value && !document.hidden && now - last >= 32) {
    const dt = Math.min(0.09, (now - last) / 1000)
    play.tick(dt, now, pets.value, walk, !reducedMotion.matches && !express.value)
    updateShow()
    match.value = play.match && { ...play.match }
    for (const pet of pets.value) {
      if (pet.pose) continue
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
