<template>
  <div class="structure" :class="{ dark: !lights }">
    <div
      v-for="c in corridors"
      :key="c.x + ':' + c.y"
      class="hall"
      :style="{ left: c.x + 'px', top: c.y - 119 + 'px', width: c.w + 'px' }"
    >
      <i></i>
    </div>
    <div
      v-for="l in lifts"
      :key="l.id"
      class="shaft"
      :style="{
        left: l.x - 58 + 'px',
        top: l.stops[0] - 154 + 'px',
        height: l.stops.at(-1) - l.stops[0] + 183 + 'px'
      }"
    >
      <i v-for="y in l.stops" :key="y" class="landing" :style="{ top: y - l.stops[0] + 31 + 'px' }">
        <b>▲ {{ l.id }} ▼</b>
      </i>
    </div>
    <div v-if="!playing" class="courier" :class="{ express: express }"><i></i></div>
    <div v-else-if="cart != null" class="courier race-cart" :style="{ left: cart - 32 + 'px' }"><i></i></div>
    <div
      v-for="r in rooms"
      :key="r.name"
      class="room"
      :class="{ dim: dim[r.name] }"
      :style="{ left: r.x + 'px', top: r.y - r.h + 6 + 'px', width: r.w + 'px', height: r.h + 'px' }"
    >
      <div class="paint" :class="{ studio: r.studio }" :style="cropStyle(r)"></div>
      <template v-for="obj in r.items" :key="obj.name">
        <button
          class="item"
          :title="obj.name + ' · ' + (obj.title || descriptions[obj.action])"
          :aria-label="r.name + ' · ' + obj.name"
          :style="{ left: obj.x + '%', top: obj.y + '%', width: obj.w + '%', height: obj.h + '%' }"
          :class="[obj.action, { active: effects[r.name] === obj.action }]"
          @click="emit('use', r, obj)"
        >
          <i class="beacon"></i><span>{{ obj.title || descriptions[obj.action] }}</span>
        </button>
      </template>
      <button
        class="hotspot"
        :class="{ primary: counts[r.name] !== undefined }"
        @click="emit('use', r, r.items[0])"
      >
        <b v-if="r.number">{{ r.number }}</b
        >{{ r.name }}<em v-if="counts[r.name]">{{ counts[r.name] }}</em>
      </button>
    </div>
  </div>
</template>
<script setup>
import { rooms, lifts, corridors } from './layout.mjs'
defineProps({
  counts: Object,
  dim: Object,
  lights: Boolean,
  effects: Object,
  express: Boolean,
  playing: Boolean,
  cart: Number
})
const emit = defineEmits(['use'])
const descriptions = {
  sleep: '上床休息',
  lamp: '开关灯',
  book: '翻阅书架',
  swing: '荡秋千',
  telescope: '观星',
  water: '给花浇水',
  讨论室: '查看讨论',
  gather: '集合居民',
  留言板: '查看留言',
  信箱: '查看信箱',
  delivery: '派出快递车',
  coffee: '冲咖啡',
  cake: '取甜点',
  pair: '双人下午茶',
  robot: '组装机器人',
  lights: '切换走廊灯',
  游乐厅: '抓娃娃',
  arcade: '节奏挑战',
  dance: '跳舞'
}
function cropStyle(r) {
  const [x, y, w, h] = r.crop
  return {
    backgroundSize: (1672 / w) * 100 + '% ' + (941 / h) * 100 + '%',
    backgroundPosition: (x / (1672 - w)) * 100 + '% ' + (y / (941 - h)) * 100 + '%',
    filter: r.tint || 'none'
  }
}
</script>
<style scoped>
.structure {
  position: absolute;
  inset: 0;
  --strip: #b3f6ff;
  --shine: #53dfff;
  --trim: #edc27b;
  --edge: #0d182d;
}
.structure.dark {
  --strip: #60728c;
  --shine: transparent;
}
.hall,
.shaft,
.landing,
.room,
.paint,
.courier {
  position: absolute;
  box-sizing: border-box;
}
.hall {
  height: 135px;
  border-block: 6px solid var(--edge);
  background: repeating-linear-gradient(90deg, #131f33 0 4px, #5f829d 5px 7px, transparent 8px 78px),
    linear-gradient(
      #496581 0%,
      #162e4b 7%,
      #0f2842b3 9%,
      #5e9cc080 76%,
      #0f2842 77%,
      #3b6283 84%,
      #b5d4e5 85%,
      #4c708c 95%,
      #163251 96%
    );
  box-shadow: 0 3px 0 #7d8ea1, 0 8px 14px #04132888, inset 0 4px #9eb8cf, inset 0 -5px #253850;
}
.hall:before,
.hall:after {
  content: '';
  position: absolute;
  left: 0;
  right: 0;
}
.hall:before {
  top: 11px;
  height: 5px;
  background: repeating-linear-gradient(
    90deg,
    transparent 0 10px,
    var(--strip) 10px 62px,
    transparent 62px 78px
  );
  filter: drop-shadow(0 0 7px var(--shine));
}
.hall:after {
  bottom: 27px;
  height: 22px;
  border-block: 2px solid #d9bf8c;
  background: repeating-linear-gradient(90deg, #66829a 0 3px, transparent 3px 26px);
}
.hall i {
  position: absolute;
  bottom: -16px;
  left: 5px;
  right: 5px;
  height: 9px;
  background: repeating-linear-gradient(135deg, #152742 0 22px, #607993 22px 26px);
}
.shaft {
  width: 116px;
  background: linear-gradient(90deg, #0e213a, #427098 22%, #244362 50%, #497a9d 80%, #12223c);
  border: 7px solid var(--edge);
  border-radius: 20px 20px 7px 7px;
  box-shadow: inset 0 0 0 3px #b89758, 0 8px 15px #08173399;
}
.shaft:before {
  content: '';
  position: absolute;
  inset: 9px 13px;
  background: repeating-linear-gradient(0deg, #a4cbdb52 0 4px, transparent 4px 30px);
  border-inline: 4px solid var(--strip);
  box-shadow: 0 0 11px var(--shine);
}
.landing {
  left: -7px;
  width: 116px;
  height: 135px;
  border: 4px solid #112440;
  background: linear-gradient(
    90deg,
    #b7cde2,
    #376084 11%,
    #152c50 12%,
    #4680a6 48%,
    #1a3657 50%,
    #396a91 52%,
    #132846 87%,
    #7194b1 90%,
    #eee
  );
  box-shadow: inset 0 5px #cfad72, inset 0 -8px #aac7dc;
  border-radius: 6px;
}
.landing b {
  position: absolute;
  top: -18px;
  left: 50%;
  transform: translateX(-50%);
  border: 2px solid #bfaa7e;
  background: #142743;
  color: var(--strip);
  font: 700 15px/1.4 monospace;
  white-space: nowrap;
  padding: 0 9px;
  border-radius: 5px;
}
.room {
  border-radius: 18px 18px 7px 7px;
  box-shadow: 0 0 0 4px #a2b4c8, 0 0 0 11px var(--edge), 0 7px 0 11px #56718a, 0 18px 15px 10px #04142599;
  background: #112a45;
}
.room:after {
  content: '';
  position: absolute;
  bottom: -15px;
  left: 14px;
  right: 14px;
  height: 5px;
  background: linear-gradient(90deg, var(--trim) 5%, transparent 5% 94%, var(--trim) 94%);
}
.paint {
  inset: 0;
  border-radius: inherit;
  background-image: url('@/assets/role-base.png');
  box-shadow: inset 0 0 15px 3px #142030ab;
  transition: opacity 0.45s;
}
.dim .paint {
  opacity: 0.31;
}
.paint.studio {
  background-image: url('@/assets/base-rooms.png');
}
.hotspot,
.item {
  position: absolute;
  line-height: 1;
  cursor: pointer;
}
.hotspot {
  z-index: 4;
  top: 0;
  left: 50%;
  transform: translate(-50%, -58%) scale(var(--size));
  display: flex;
  align-items: center;
  gap: 6px;
  background: linear-gradient(#243f5e, #14243e);
  color: #fff9e7;
  border: 1px solid #ecc790;
  white-space: nowrap;
  border-radius: 4px;
  padding: 5px 13px;
  font-size: 13px;
  font-weight: 600;
  letter-spacing: 1px;
  box-shadow: 0 2px 4px #07162a99;
}
.hotspot b {
  font: 12px monospace;
  color: #ffdc98;
}
.hotspot.primary,
.hotspot:hover {
  background: linear-gradient(#fffdf4, #ead4ab);
  color: #142945;
  border-color: #aa7f41;
}
.hotspot:hover b {
  color: inherit;
}
.hotspot em {
  font: 11px monospace;
  color: white;
  background: #26496d;
  padding: 3px 5px;
  border-radius: 9px;
}
.item {
  transform: translate(-50%, -50%);
  padding: 0;
  border: 0;
  border-radius: 15px;
  background: transparent;
  box-shadow: none;
}
.item .beacon {
  z-index: 2;
  position: absolute;
  left: 50%;
  top: 28%;
  width: 13px;
  height: 13px;
  background: #fffbe5;
  transform: translate(-50%, -50%) rotate(45deg);
  border: 2px solid #aa802d;
  box-shadow: 0 0 0 3px #152b4dc9, 0 0 15px 4px #ffffb4;
}
.item span {
  z-index: 5;
  position: absolute;
  visibility: hidden;
  top: 28%;
  left: 50%;
  white-space: nowrap;
  background: #122742f5;
  border: 1px solid #fadba1;
  color: white;
  padding: 6px 9px;
  border-radius: 4px;
  font-size: 12px;
  transform: translate(-50%, -50%) scale(var(--size));
}
.item:is(:hover, :focus-visible) {
  box-shadow: inset 0 0 22px #fff9b2, 0 0 14px #ffd38280;
}
.item:is(:hover, :focus-visible) span {
  visibility: visible;
}
.item:is(:hover, :focus-visible) .beacon {
  opacity: 0;
}
.item:is(:hover, :focus-visible) span {
  pointer-events: none;
}
.item .beacon::after {
  content: '';
  position: absolute;
  inset: -10px;
}
.item.active {
  box-shadow: inset 0 0 27px #ffed9ca6;
}
.item.active::after,
.item.讨论室::after,
.item.robot::after,
.item.coffee::after,
.item.water::after,
.item.游乐厅::after {
  content: '';
  position: absolute;
  pointer-events: none;
  inset: 20%;
  border-radius: 50%;
  background: #fff5a6aa;
  filter: blur(15px);
  animation: pulse 1.4s alternate infinite;
}
.item.讨论室::after {
  background: #73edffbd;
}
.item.robot::after {
  inset: 6% 10% auto 10%;
  height: 4px;
  background: #a2fafa;
  box-shadow: 0 0 9px cyan;
  filter: none;
  animation: scan 3s alternate ease-in-out infinite;
}
.item.coffee::after {
  background: #fff;
  animation: steam 2.8s infinite;
  inset: 17% 36% 24%;
}
.item.water::after {
  background: transparent;
}
.item.water.active::after {
  background: repeating-linear-gradient(105deg, transparent 0 12px, #88eaff 13px 16px);
  filter: none;
  animation: rain 0.7s infinite;
}
.courier {
  left: 642px;
  top: 864px;
  width: 64px;
  height: 48px;
  border: 4px solid #132948;
  background: linear-gradient(#fff, #7a9ebd);
  border-radius: 18px;
  box-shadow: 0 7px 0 -2px #122641;
  animation: patrol 12s linear infinite alternate;
}
.courier i {
  position: absolute;
  inset: 6px 5px 10px;
  background: #102644;
  border-radius: 10px;
}
.courier i:before {
  content: '';
  position: absolute;
  width: 5px;
  height: 10px;
  top: 6px;
  left: 13px;
  background: #9effff;
  box-shadow: 16px 0 #9effff, 0 0 7px cyan;
}
.courier.express {
  animation-duration: 2s;
  background: #feedb3;
}
.courier.race-cart {
  animation: none;
  background: #ffbf55;
}
.courier.express:after {
  content: '✉';
  position: absolute;
  top: -50px;
  color: #ffe2a5;
  font-size: 44px;
  left: 12px;
}
@keyframes patrol {
  to {
    transform: translateX(758px);
  }
}
@keyframes pulse {
  from {
    opacity: 0.15;
  }
  to {
    opacity: 1;
    box-shadow: inset 0 0 14px #fff799;
  }
}
@keyframes scan {
  to {
    transform: translateY(111px);
  }
}
@keyframes rain {
  from {
    transform: translateY(-67px);
  }
  to {
    transform: translateY(12px);
    opacity: 0;
  }
}
@keyframes steam {
  to {
    transform: translateY(-50px) scale(1.5);
    opacity: 0;
  }
}
@media (prefers-reduced-motion: reduce) {
  .structure *,
  .structure *::after {
    animation: none !important;
  }
}
</style>
