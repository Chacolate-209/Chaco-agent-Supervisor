<template>
  <div ref="rootRef" class="desktop-dock" :class="{ expanded }">
    <button
      type="button"
      class="dock-toggle"
      :aria-expanded="expanded ? 'true' : 'false'"
      @click="toggleExpanded"
    >
      <span class="dock-toggle-arrow">{{ expanded ? '>' : '<' }}</span>
      <span class="dock-toggle-label">{{ expanded ? '收起' : '桌面控制' }}</span>
    </button>

    <div class="dock-panel">
      <div class="dock-drag-region">
        <div class="dock-title">桌面控制</div>
        <div class="dock-meta">
          <span class="dock-status">当前：{{ modeLabel }}</span>
          <span class="dock-status">{{ shortcutHint }}</span>
          <span v-if="state.isImmersive" class="dock-status">按 Esc 退出全屏</span>
          <span v-if="state.isQuitting" class="dock-status">正在退出...</span>
        </div>
      </div>

      <div class="dock-actions">
        <button
          type="button"
          class="dock-button"
          :class="{ active: state.isImmersive }"
          @click="runAction('enter-immersive')"
        >
          全屏
        </button>
        <button
          type="button"
          class="dock-button"
          :class="{ active: state.isCompact }"
          @click="runAction('enter-compact')"
        >
          窗口
        </button>
        <button type="button" class="dock-button subtle" @click="runAction('minimize')">
          最小化
        </button>
        <button type="button" class="dock-button danger" @click="runAction('quit')">
          退出
        </button>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'

const props = defineProps({
  state: {
    type: Object,
    default: () => ({})
  }
})

const emit = defineEmits(['enter-immersive', 'enter-compact', 'minimize', 'quit'])

const expanded = ref(false)
const rootRef = ref(null)

const modeLabel = computed(() => {
  if (props.state?.isImmersive) {
    return '全屏模式'
  }
  if (props.state?.isCompact) {
    return '窗口模式'
  }
  return '桌面模式'
})

const shortcutHint = computed(() => {
  if (props.state?.shortcutLabel) {
    return `快捷返回：${props.state.shortcutLabel}`
  }
  return '未设置全局快捷键'
})

const toggleExpanded = () => {
  expanded.value = !expanded.value
}

const runAction = (action) => {
  expanded.value = false
  emit(action)
}

const handlePointerDownOutside = (event) => {
  const target = event?.target
  if (!expanded.value || !rootRef.value || !(target instanceof Node)) {
    return
  }
  if (!rootRef.value.contains(target)) {
    expanded.value = false
  }
}

watch(expanded, (value) => {
  if (typeof document === 'undefined') {
    return
  }
  if (value) {
    document.addEventListener('pointerdown', handlePointerDownOutside)
    return
  }
  document.removeEventListener('pointerdown', handlePointerDownOutside)
})

onBeforeUnmount(() => {
  if (typeof document !== 'undefined') {
    document.removeEventListener('pointerdown', handlePointerDownOutside)
  }
})
</script>

<style scoped lang="less">
.desktop-dock {
  position: fixed;
  top: 50%;
  right: 0;
  z-index: 11000;
  transform: translateY(-50%);
  pointer-events: none;
}

.dock-toggle,
.dock-panel {
  pointer-events: auto;
}

.dock-toggle {
  position: relative;
  z-index: 2;
  width: 40px;
  min-height: 152px;
  border: 1px solid rgba(126, 168, 214, 0.28);
  border-right: none;
  border-radius: 18px 0 0 18px;
  background:
    linear-gradient(180deg, rgba(13, 28, 49, 0.96), rgba(9, 20, 38, 0.9)),
    radial-gradient(circle at top, rgba(84, 162, 241, 0.18), transparent 40%);
  color: rgba(236, 246, 255, 0.96);
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 10px;
  cursor: pointer;
  -webkit-app-region: no-drag;
  box-shadow:
    0 14px 26px rgba(3, 8, 18, 0.3),
    inset 0 1px 0 rgba(255, 255, 255, 0.08);
  transition: transform 0.2s ease, background 0.2s ease, box-shadow 0.2s ease;
}

.dock-toggle:hover {
  transform: translateX(-2px);
}

.dock-toggle-arrow {
  font-size: 14px;
  font-weight: 800;
  line-height: 1;
}

.dock-toggle-label {
  writing-mode: vertical-rl;
  text-orientation: mixed;
  font-size: 11px;
  font-weight: 800;
  letter-spacing: 0.14em;
  line-height: 1.2;
}

.dock-panel {
  position: absolute;
  top: 50%;
  right: 48px;
  width: 208px;
  padding: 14px;
  border-radius: 20px 0 0 20px;
  border: 1px solid rgba(126, 168, 214, 0.28);
  background:
    linear-gradient(180deg, rgba(11, 22, 41, 0.94), rgba(9, 18, 35, 0.82)),
    radial-gradient(circle at top left, rgba(77, 150, 231, 0.16), transparent 42%);
  color: rgba(234, 244, 255, 0.96);
  box-shadow:
    0 18px 34px rgba(3, 8, 18, 0.34),
    inset 0 1px 0 rgba(255, 255, 255, 0.08);
  backdrop-filter: blur(18px);
  opacity: 0;
  visibility: hidden;
  pointer-events: none;
  transform: translate3d(18px, -50%, 0) scale(0.98);
  transition: opacity 0.22s ease, transform 0.22s ease, visibility 0.22s ease;
}

.desktop-dock.expanded .dock-panel {
  opacity: 1;
  visibility: visible;
  pointer-events: auto;
  transform: translate3d(0, -50%, 0) scale(1);
}

.dock-drag-region {
  margin-bottom: 12px;
  -webkit-app-region: drag;
}

.dock-title {
  font-size: 15px;
  font-weight: 800;
  letter-spacing: 0.06em;
}

.dock-meta {
  margin-top: 8px;
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 5px;
}

.dock-status {
  color: rgba(190, 213, 240, 0.84);
  font-size: 11px;
  line-height: 1.45;
}

.dock-actions {
  display: flex;
  flex-direction: column;
  gap: 10px;
  -webkit-app-region: no-drag;
}

.dock-button {
  width: 100%;
  border: none;
  border-radius: 999px;
  padding: 10px 12px;
  background: rgba(255, 255, 255, 0.08);
  color: rgba(233, 244, 255, 0.92);
  font-size: 12px;
  font-weight: 700;
  cursor: pointer;
  box-shadow: inset 0 0 0 1px rgba(161, 192, 228, 0.18);
  transition: transform 0.2s ease, background 0.2s ease, box-shadow 0.2s ease;
}

.dock-button:hover {
  transform: translateY(-1px);
}

.dock-button.active {
  background: linear-gradient(135deg, rgba(42, 130, 228, 0.96), rgba(69, 155, 241, 0.84));
  color: #fff;
  box-shadow:
    0 10px 18px rgba(18, 86, 164, 0.28),
    inset 0 0 0 1px rgba(202, 227, 255, 0.16);
}

.dock-button.subtle {
  background: rgba(255, 255, 255, 0.04);
}

.dock-button.danger {
  background: linear-gradient(135deg, rgba(181, 59, 59, 0.94), rgba(225, 91, 91, 0.82));
  color: #fff;
  box-shadow:
    0 10px 18px rgba(116, 20, 20, 0.26),
    inset 0 0 0 1px rgba(255, 228, 228, 0.12);
}

@media (max-width: 640px) {
  .desktop-dock {
    top: auto;
    bottom: 18px;
    transform: none;
  }

  .dock-toggle {
    min-height: 138px;
  }

  .dock-panel {
    top: auto;
    bottom: 0;
    transform: translate3d(18px, 0, 0) scale(0.98);
  }

  .desktop-dock.expanded .dock-panel {
    transform: translate3d(0, 0, 0) scale(1);
  }
}
</style>
