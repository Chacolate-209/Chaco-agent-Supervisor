<template>
  <svg class="cue" :class="cue" viewBox="0 0 64 52" aria-hidden="true">
    <path v-if="cue === 'heart'" fill="#fc7598" d="M32 46C-23 13 19 -7 32 14C45 -7 87 13 32 46Z" />
    <path v-else-if="cue === 'crown'" d="M8 37L3 13L19 24L32 5L45 24L61 13L56 37ZM9 44H55V49H9Z" />
    <path
      v-else-if="cue === 'dizzy'"
      d="M14 9L17 19L28 20L19 26L22 37L14 31L5 37L8 26L1 20L11 19ZM48 17L51 27L62 28L53 34L56 45L48 39L39 45L42 34L33 28L44 27Z"
    />
    <path
      v-else-if="cue === 'dash'"
      d="M6 16H55M24 27H58M2 39H49"
      stroke="#b7faff"
      stroke-width="5"
      stroke-linecap="round"
    />
    <path v-else-if="cue === 'shock'" d="M22 4H42L37 31H27ZM27 38H37V48H27Z" />
    <g v-else-if="cue === 'slap'">
      <path
        fill="#fffbea"
        stroke="#704132"
        d="M4 36Q18 18 26 25L28 10Q32 3 37 10L41 26Q49 17 52 23L50 36Q46 49 28 48L19 46Z"
      />
      <path d="M44 14L50 2L53 13L63 11L54 21Z" />
    </g>
    <path v-else d="M31 2L38 19L58 25L38 32L31 50L24 32L4 25L24 19Z" />
  </svg>
</template>
<script setup>
defineProps({ cue: String })
</script>
<style scoped>
.cue {
  position: absolute;
  pointer-events: none;
  left: 29px;
  bottom: calc(100% - var(--rise));
  width: 44px;
  fill: #ffce49;
  stroke: #fff8d1;
  stroke-width: 2.5;
  stroke-linejoin: round;
  filter: drop-shadow(0 2px 2px #562744a1);
  animation: pop 0.22s ease-out both;
}
.crown {
  width: 56px;
  left: 23px;
  bottom: calc(90% - var(--rise));
}
.dizzy {
  animation: wobble 0.36s ease-in-out alternate infinite;
}
.dash,
.slap {
  bottom: calc(32% - var(--rise));
  left: calc(50% - 22px - var(--face) * 48px);
  transform: scaleX(var(--face));
  animation: none;
}
.slap {
  left: calc(50% - 22px + var(--face) * 24px);
  bottom: calc(38% - var(--rise));
}
@keyframes pop {
  from {
    scale: 0.2;
  }
  70% {
    scale: 1.18;
  }
  to {
    scale: 1;
  }
}
@keyframes wobble {
  from {
    rotate: -22deg;
  }
  to {
    rotate: 22deg;
  }
}
</style>
