<template>
  <section class="home-agenda" aria-labelledby="home-agenda">
    <h2 id="home-agenda">
      <RouterLink to="/schedule">接下来 <ArrowRightOutlined aria-hidden="true" /></RouterLink>
    </h2>
    <ol v-if="items.length" class="agenda-nodes">
      <li v-for="(item, index) in items.slice(0, 3)" :key="item.id || item.time" :class="{ 'is-next': index === 0 }">
        <span class="agenda-node" aria-hidden="true"></span>
        <span class="agenda-copy">
          <time>{{ item.time || '--:--' }}</time>
          <span :title="item.affair">{{ item.affair || '未命名日程' }}</span>
        </span>
      </li>
    </ol>
    <p v-else>{{ ready ? '今天没有待办日程' : '日程暂未同步' }}</p>
  </section>
</template>

<script setup>
import { ArrowRightOutlined } from '@ant-design/icons-vue'
import { RouterLink } from 'vue-router'

defineProps({
  items: { type: Array, required: true },
  ready: Boolean
})
</script>

<style scoped>
.home-agenda {
  width: min(100%, 360px);
  padding: 13px 16px 14px;
  border: 1px solid rgba(83, 128, 155, .48);
  color: #eaf7ff;
  background: linear-gradient(135deg, rgba(13, 39, 55, .94), rgba(24, 61, 80, .86));
  box-shadow: 0 12px 28px rgba(18, 45, 63, .18), inset 0 1px rgba(255, 255, 255, .08);
  backdrop-filter: blur(12px);
}
h2 { margin: 0 0 9px; font-size: 13px; letter-spacing: .08em; }
h2 a { display: inline-flex; align-items: center; gap: 10px; color: #d9f3ff; text-decoration: none; }
h2 a:hover { color: #f0cd82; }
ol, p {
  margin: 0;
  padding: 2px 0 0;
}
ol { list-style: none; }
li { position: relative; display: grid; grid-template-columns: 15px minmax(0, 1fr); gap: 10px; min-height: 38px; font-size: 13px; }
li:not(:last-child)::after { content: ""; position: absolute; top: 16px; bottom: -1px; left: 5px; width: 1px; background: rgba(128, 210, 232, .34); }
.agenda-node { z-index: 1; width: 11px; height: 11px; margin-top: 4px; border: 2px solid #8bc8d8; border-radius: 50%; background: #173f54; box-shadow: 0 0 0 3px rgba(112, 200, 224, .09); }
.agenda-copy { display: grid; grid-template-columns: 50px minmax(0, 1fr); gap: 7px; align-items: start; min-width: 0; }
.agenda-copy > span { overflow: hidden; color: #edf8fc; text-overflow: ellipsis; white-space: nowrap; }
time { color: #a7cad8; font-variant-numeric: tabular-nums; }
.is-next { font-weight: 650; animation: next-schedule-in .35s ease-out; }
.is-next time { color: #f0cb78; }
.is-next .agenda-node { border-color: #f0cb78; background: #ad7a25; box-shadow: 0 0 0 4px rgba(240, 203, 120, .12); }
p { color: #b9d2dc; font-size: 13px; }
@keyframes next-schedule-in { from { opacity: .4; transform: translateX(-3px); } }
@media (prefers-reduced-motion: reduce) { .is-next { animation: none; } }
</style>
