<template>
  <section v-if="mode === '观星台'" class="observatory">
    <div class="sky">
      <svg viewBox="0 0 400 260" aria-hidden="true">
        <polyline :points="points" fill="none" stroke="#ffecab" stroke-width="2" />
      </svg>
      <button
        v-for="([x, y], i) in stars"
        :key="i"
        :aria-label="'星点 ' + (i + 1)"
        :style="{ left: x / 4 + '%', top: y / 2.6 + '%' }"
        :class="{ lit: i < progress, next: i === progress }"
        @click="connect(i)"
      >
        ✦
      </button>
    </div>
    <div class="info">
      <strong>{{ progress === stars.length ? sky.name + ' · 观测完成' : '点击闪烁的星点连成星座' }}</strong>
      <button @click="changeSky">切换星空</button>
    </div>
  </section>
  <section v-else class="arcade">
    <div class="info">
      <strong>得分 {{ score }}</strong
      ><span>{{ round }} / 8</span>
    </div>
    <div class="track">
      <i :style="{ left: target + '%' }"></i>
      <b :style="{ left: cursor + '%' }"></b>
    </div>
    <div class="info">
      <span aria-live="polite">{{ feedback || '光标进入金色区域时按下按钮或空格键' }}</span>
      <button ref="hitButton" @click="hit">{{ round === 8 ? '再来一局' : '击打' }}</button>
    </div>
  </section>
</template>
<script setup>
import { ref, computed, onMounted, onBeforeUnmount } from 'vue'
const props = defineProps({ mode: String })
const skies = [
  {
    name: '北斗七星',
    points: [
      [47, 58],
      [97, 71],
      [150, 99],
      [218, 109],
      [246, 177],
      [327, 180],
      [350, 101]
    ]
  },
  {
    name: '仙后座',
    points: [
      [44, 87],
      [121, 186],
      [207, 108],
      [268, 154],
      [347, 56]
    ]
  },
  {
    name: '夏季大三角',
    points: [
      [66, 88],
      [322, 53],
      [212, 210]
    ]
  }
]
const index = ref(0),
  progress = ref(0)
const sky = computed(() => skies[index.value])
const stars = computed(() => sky.value.points)
const points = computed(() =>
  stars.value
    .slice(0, progress.value)
    .concat(progress.value === 3 && index.value === 2 ? [stars.value[0]] : [])
    .map((p) => p.join(','))
    .join(' ')
)
function changeSky() {
  index.value = (index.value + 1) % skies.length
  progress.value = 0
}
function connect(i) {
  if (i === progress.value) progress.value++
}
const hitButton = ref(null),
  cursor = ref(0),
  target = ref(54),
  score = ref(0),
  round = ref(0),
  feedback = ref('')
let animation,
  start = 0,
  previous = 0
function run(now) {
  if (!previous) previous = now
  start = (start + Math.min(80, now - previous) * (0.072 + round.value * 0.009)) % 200
  previous = now
  cursor.value = 100 - Math.abs(start - 100)
  animation = requestAnimationFrame(run)
}
function hit() {
  if (round.value === 8) {
    score.value = round.value = 0
    feedback.value = ''
    previous = start = 0
    animation = requestAnimationFrame(run)
    return
  }
  const delta = Math.abs(cursor.value - target.value)
  const points = delta < 3 ? 100 : delta <= 10 ? 50 : 0
  score.value += points
  feedback.value = points === 100 ? '完美！ +100' : points ? '命中！ +50' : '错过了'
  round.value++
  if (round.value === 8) {
    cancelAnimationFrame(animation)
    feedback.value = '挑战完成 · ' + score.value + ' 分'
  } else target.value = target.value > 50 ? 12 + Math.random() * 32 : 56 + Math.random() * 32
}
onMounted(() => {
  if (props.mode === '节奏挑战') {
    hitButton.value?.focus()
    animation = requestAnimationFrame(run)
  }
})
onBeforeUnmount(() => cancelAnimationFrame(animation))
</script>
<style scoped>
.sky {
  position: relative;
  aspect-ratio: 400/260;
  background: linear-gradient(#020d3073, #1023484a), url('@/assets/base-dusk.png') center/cover;
  border: 4px solid #b3c4d2;
  border-radius: 18px;
  overflow: hidden;
}
.sky svg {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  pointer-events: none;
}
.sky button {
  position: absolute;
  transform: translate(-50%, -50%);
  font-size: 25px;
  line-height: 1.5;
  background: transparent;
  border: 0;
  color: #d5eaff;
  cursor: pointer;
  opacity: 0.7;
}
.sky button.next {
  border: 1px solid #fcecc0;
  border-radius: 50%;
  background: #21386299;
  animation: twinkle 1s alternate infinite;
  color: white;
  opacity: 1;
}
.sky button.lit {
  color: #ffdf83;
  opacity: 1;
}
@keyframes twinkle {
  to {
    text-shadow: 0 0 15px #ffc341, 0 0 22px white;
    color: #ffbb2e;
  }
}
.info {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin: 12px 0;
}
.info button {
  background: #14314f;
  color: white;
  border: 1px solid #d3ae67;
  border-radius: 7px;
  padding: 9px 16px;
  cursor: pointer;
  white-space: nowrap;
}
.track {
  position: relative;
  height: 65px;
  background: repeating-linear-gradient(90deg, #163558 0 8%, #26527f 8% 10%);
  border: 3px solid #8eaac4;
  border-radius: 12px;
  margin: 27px 0;
}
.track i,
.track b {
  position: absolute;
  transform: translateX(-50%);
}
.track i {
  width: 20%;
  inset-block: 0;
  background: #e9c05d;
  border-inline: 2px solid #ffeec9;
}
.track b {
  width: 8px;
  inset-block: -6px;
  background: white;
  border: 1px solid #17344e;
  border-radius: 6px;
  box-shadow: 0 0 10px #87ebff;
}
</style>
