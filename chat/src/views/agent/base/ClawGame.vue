<template>
  <div class="game">
    <h3>抓娃娃机 · 已抓到 {{ score }} 只</h3>
    <div class="cabinet">
      <div
        v-for="(toy, i) in toys"
        :key="i"
        class="toy"
        :style="{
          left: (win === i ? x : toy.x) + '%',
          bottom: (win === i ? 60 - depth : 4) + '%',
          backgroundImage: art(toy.id)
        }"
      ></div>
      <div class="claw" :style="{ left: x + '%', height: 17 + depth + '%' }">
        <svg viewBox="0 0 64 54" :class="{ closed: win >= 0 }" aria-hidden="true">
          <path
            d="M28 11 L10 21 L5 42 L14 49 M36 11 L54 21 L59 42 L50 49"
            stroke="#fff2cc"
            stroke-width="5"
            stroke-linecap="round"
            fill="none"
          />
          <rect x="21" y="2" width="22" height="16" rx="6" fill="#f3b744" stroke="#ffedb5" stroke-width="3" />
        </svg>
      </div>
    </div>
    <button @click="grab" :disabled="phase !== 'aim'">下爪</button>
    <p aria-live="polite">{{ result || '等爪子移到玩偶正上方，再按下爪。' }}</p>
  </div>
</template>
<script setup>
import { ref, onMounted, onBeforeUnmount } from 'vue'
import { art } from './residents'
const choices = ['codex', 'claude', 'qwen', 'opencode', 'grok', 'deepseek_harness', 'antigravity']
const toys = ref([16, 49, 82].map((x, i) => ({ x, id: choices[i] })))
const phase = ref('aim'),
  x = ref(5),
  depth = ref(0),
  win = ref(-1),
  score = ref(0),
  result = ref('')
let frame,
  last = 0,
  dir = 1
function grab() {
  if (phase.value !== 'aim') return
  result.value = '抓取中…'
  phase.value = 'down'
}
function tick(now) {
  const dt = Math.min((now - last) / 1000, 0.06)
  last = now
  if (phase.value === 'aim') {
    x.value += dt * dir * 47
    if (x.value >= 94 || x.value <= 5) dir = x.value >= 94 ? -1 : 1
  } else if (phase.value === 'down') {
    depth.value = Math.min(56, depth.value + dt * 104)
    if (depth.value === 56) {
      win.value = toys.value.findIndex((t) => Math.abs(t.x - x.value) < 7)
      phase.value = 'up'
    }
  } else {
    depth.value = Math.max(0, depth.value - dt * 91)
    if (!depth.value) {
      if (win.value >= 0) {
        score.value++
        const toy = toys.value[win.value]
        toy.id = choices[(choices.indexOf(toy.id) + 3) % choices.length]
        result.value = '抓到了！'
      } else result.value = '差一点，再试试！'
      phase.value = 'aim'
      win.value = -1
    }
  }
  frame = requestAnimationFrame(tick)
}
onMounted(() => {
  frame = requestAnimationFrame(tick)
})
onBeforeUnmount(() => cancelAnimationFrame(frame))
</script>
<style scoped>
.game {
  text-align: center;
  color: #27445a;
}
.cabinet {
  position: relative;
  height: 265px;
  border: 7px double #d2aa62;
  overflow: hidden;
  background: radial-gradient(#4787ad, #152844);
  border-radius: 28px;
  box-shadow: inset 0 -12px 0 #e6eef3;
  margin: 16px auto;
}
.toy {
  position: absolute;
  width: 21%;
  aspect-ratio: 7/6;
  background-size: 400% 200%;
  transform: translateX(-50%);
}
.claw {
  position: absolute;
  width: 5px;
  background: #ffe6a4;
  transform: translateX(-50%);
  box-shadow: 0 0 4px #ffffff90;
}
.claw svg {
  position: absolute;
  width: 64px;
  left: 50%;
  top: 100%;
  transform: translate(-50%, -6px);
  transition: scale 0.12s;
}
.claw svg.closed {
  transform: translate(-50%, -6px) scaleX(0.72);
}
.game button {
  background: #21466b;
  color: white;
  border: 2px solid #ddb25e;
  border-radius: 22px;
  padding: 8px 30px;
  cursor: pointer;
  font-size: 16px;
}
</style>
