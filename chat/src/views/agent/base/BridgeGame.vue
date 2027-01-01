<template>
  <div class="arena" :style="{ left: track.mid + 'px', top: track.y + 'px' }">
    <div class="score" :class="{ win: match.winner }">
      <span>{{ match.title }}</span
      ><strong>{{ match.label }}</strong>
    </div>
    <template v-if="match.kind === 'race'">
      <div class="start"></div>
      <div class="finish"></div>
      <div class="arrows" v-for="i in 3" :key="i" :style="{ left: (i - 2) * 197 + 'px' }"></div>
    </template>
    <template v-else>
      <div class="net"></div>
      <button
        v-if="match.phase === 'play'"
        class="ball"
        :class="{ hit: match.sim.flash > 0 }"
        aria-label="拍一下气球"
        :style="{
          transform:
            'translate(' +
            (match.sim.ball.x - track.mid) +
            'px,' +
            -match.sim.ball.h +
            'px) rotate(' +
            match.sim.ball.vx / 25 +
            'deg)'
        }"
        @click="$emit('tap')"
      >
        <svg viewBox="0 0 84 94">
          <defs>
            <radialGradient id="air-glow" cx="32%" cy="25%" r="76%">
              <stop stop-color="#fff5c7" />
              <stop offset=".5" stop-color="#ffba52" />
              <stop offset=".88" stop-color="#f05c55" />
              <stop offset="1" stop-color="#fc9072" />
            </radialGradient>
          </defs>
          <path
            d="M42 79C7 74 -6 7 42 6C90 7 77 74 42 79L48 86H36Z"
            fill="url(#air-glow)"
            stroke="#fff4ce"
            stroke-width="3"
          />
          <path d="M22 32Q23 21 37 17" stroke="white" stroke-width="6" stroke-linecap="round" fill="none" />
          <path d="M44 31L49 43L62 44L52 52L55 65L44 58L33 65L36 52L26 44L39 43Z" fill="#fffadd" />
        </svg>
      </button>
    </template>
    <div class="confetti" v-if="match.winner">
      <i
        v-for="i in 20"
        :key="i"
        :style="{ left: i * 41 - 430 + 'px', animationDelay: ((i * 377) % 950) + 'ms' }"
      ></i>
    </div>
  </div>
</template>
<script setup>
import { track } from './playground.mjs'
defineProps({ match: Object })
defineEmits(['tap'])
</script>
<style scoped>
.arena {
  position: absolute;
  pointer-events: none;
}
.score {
  z-index: 2;
  position: absolute;
  left: 0;
  bottom: 229px;
  display: flex;
  align-items: center;
  gap: 16px;
  white-space: nowrap;
  transform: translateX(-50%);
  background: linear-gradient(#254667, #10233e);
  box-shadow: 0 4px 0 #081528, 0 6px 20px #04142975, inset 0 0 0 3px #456886;
  color: #e3faff;
  font-size: 22px;
  font-weight: bold;
  letter-spacing: 1px;
  padding: 7px 24px;
  border: 3px solid #91dbe8;
  border-radius: 28px;
}
.score strong {
  color: #ffe08a;
  border-left: 2px solid #9bbccc;
  padding-left: 16px;
  min-width: 54px;
  text-align: center;
  max-width: 320px;
  text-overflow: ellipsis;
  overflow: hidden;
  font: bold 24px/1.4 system-ui;
  font-variant-numeric: tabular-nums;
}
.score.win {
  border-color: #ffdd79;
  box-shadow: 0 0 16px #ffac40;
}
.finish,
.start,
.net {
  position: absolute;
  bottom: -5px;
  height: 119px;
  width: 16px;
}
.start {
  left: -359px;
  border-inline: 3px solid #99eeff;
  background: #6ad9ef66;
}
.finish {
  left: 343px;
  background: repeating-conic-gradient(#f7faff 0 25%, #17243f 0 50%) 0 0/16px 16px;
  box-shadow: 0 0 9px #fff;
}
.finish:before {
  content: '';
  position: absolute;
  top: -30px;
  width: 52px;
  height: 32px;
  background: inherit;
  border: 2px solid #fff;
}
.arrows {
  position: absolute;
  top: -11px;
  width: 38px;
  height: 14px;
  clip-path: polygon(
    0 0,
    30% 0,
    50% 50%,
    30% 100%,
    0 100%,
    20% 50%,
    0 0,
    50% 0,
    80% 0,
    100% 50%,
    80% 100%,
    50% 100%,
    70% 50%,
    50% 0
  );
  background: #ffe17a;
}
.net {
  left: -5px;
  width: 10px;
  height: 62px;
  border: 2px solid #20345a;
  background: repeating-linear-gradient(135deg, #ffbd54 0 8px, #fff9e2 8px 16px);
  border-radius: 6px;
}
.arena .ball {
  z-index: 5;
  position: absolute;
  left: -42px;
  top: -47px;
  width: 84px;
  height: 94px;
  pointer-events: auto;
  cursor: pointer;
  padding: 0;
  background: none;
  border: 0;
  filter: drop-shadow(0 4px 5px #6b203885);
}
.ball svg {
  display: block;
  transition: scale 0.12s;
}
.ball.hit svg,
.ball:hover svg {
  scale: 1.16;
  filter: drop-shadow(0 0 9px gold);
}
.confetti i {
  position: absolute;
  top: -216px;
  width: 9px;
  height: 15px;
  background: #ffe377;
  animation: rain 1.15s linear infinite both;
}
.confetti i:nth-child(even) {
  background: #8cfaff;
}
.confetti i:nth-child(3n) {
  background: #ff987a;
}
@keyframes rain {
  from {
    transform: translateY(0) rotate(0);
    opacity: 0;
  }
  20% {
    opacity: 1;
  }
  to {
    transform: translate(55px, 218px) rotate(440deg);
    opacity: 0;
  }
}
</style>
