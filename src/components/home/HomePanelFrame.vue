<template>
  <div class="home-panel-frame metal-frame" :class="{ 'is-expanded': expanded }">
    <div class="panel-header">
      <div class="panel-title">
        <div class="panel-title-main">{{ title }}</div>
        <div v-if="subtitle" class="panel-subtitle">{{ subtitle }}</div>
      </div>
      <div class="panel-actions">
        <a-button type="text" class="panel-toggle metal-button metal-button--ghost metal-button--pill" @click.stop="$emit('toggle')">
          <template #icon>
            <component :is="expanded ? ShrinkOutlined : ExpandOutlined" />
          </template>
        </a-button>
        <slot name="actions" />
      </div>
    </div>
    <div class="panel-body">
      <slot />
    </div>
  </div>
</template>

<script setup>
import { ExpandOutlined, ShrinkOutlined } from '@ant-design/icons-vue'

defineProps({
  title: { type: String, required: true },
  subtitle: { type: String, default: '' },
  expanded: { type: Boolean, default: false }
})

defineEmits(['toggle'])
</script>

<style scoped>
.home-panel-frame {
  position: relative;
  width: 100%;
  height: 100%;
  border-radius: 16px;
  --metal-radius: 16px;
  --metal-fill: linear-gradient(180deg, rgba(8, 12, 22, 0.82), rgba(6, 10, 18, 0.78));
  overflow: hidden;
}

.home-panel-frame::before {
  content: '';
  position: absolute;
  top: -45%;
  left: -60%;
  width: 160%;
  height: 190%;
  background: linear-gradient(90deg, transparent 0%, rgba(255, 255, 255, 0.06) 50%, transparent 100%);
  transform: rotate(10deg);
  opacity: 0;
  transition: opacity 0.25s ease;
  pointer-events: none;
}

.home-panel-frame:hover::before {
  opacity: 1;
}

.panel-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 12px 14px;
  position: relative;
  z-index: 2;
  border-bottom: 1px solid rgba(var(--tech-silver-rgb), 0.22);
  background:
    linear-gradient(120deg, rgba(var(--tech-silver-rgb), 0.22), rgba(202, 241, 245, 0.592)),
    linear-gradient(90deg, rgb(40, 93, 145), transparent 60%);
  backdrop-filter: blur(12px);
  box-shadow: inset 0 -1px 0 rgba(var(--tech-silver-rgb), 0.12);
}

.panel-title-main {
  font-size: 14px;
  font-weight: 600;
  background: linear-gradient(120deg, rgb(5, 119, 248), rgb(227, 220, 233));
  -webkit-background-clip: text;
  background-clip: text;
  -webkit-text-fill-color: transparent;
  text-shadow:
    0 2px 8px rgba(154, 81, 224, 0.28),
    0 0 16px rgba(106, 179, 255, 0.25);
}

.panel-subtitle {
  margin-top: 2px;
  font-size: 12px;
  color: rgba(var(--tech-silver-rgb), 0.7);
}

.panel-actions {
  display: flex;
  align-items: center;
  gap: 6px;
}

.panel-toggle {
  color: rgba(var(--tech-silver-rgb), 0.78);
  padding: 6px;
  min-width: 34px;
  height: 34px;
}

.panel-toggle:hover {
  color: rgba(255, 245, 210, 0.95);
}

.panel-body {
  height: calc(100% - 48px);
  padding: 12px;
  color: rgba(255, 255, 255, 0.92);
}

:deep(.ant-btn:not(.ant-btn-text):not(.ant-btn-link)) {
  border-radius: 12px;
  border: 2px solid transparent;
  background:
    linear-gradient(180deg, rgba(12, 18, 28, 0.95), rgba(6, 10, 16, 0.95)) padding-box,
    var(--tech-border-gradient-strong) border-box;
  color: rgba(230, 240, 255, 0.95);
  box-shadow:
    inset 0 1px 0 rgba(255, 255, 255, 0.18),
    inset 0 -6px 10px rgba(0, 0, 0, 0.35),
    0 10px 18px rgba(0, 0, 0, 0.45);
}

:deep(.ant-btn-primary:not(.ant-btn-text):not(.ant-btn-link)) {
  background:
    linear-gradient(135deg, rgba(50, 140, 255, 0.95), rgba(24, 202, 255, 0.92)) padding-box,
    var(--tech-border-gradient-strong) border-box;
  color: #ffffff;
}

.home-panel-frame.is-expanded {
  box-shadow:
    0 30px 60px rgba(0, 0, 0, 0.45),
    inset 0 0 36px rgba(var(--tech-silver-rgb), 0.12);
}
</style>
