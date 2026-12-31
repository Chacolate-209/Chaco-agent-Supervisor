<script setup>
import { RouterView, useRoute, useRouter } from 'vue-router'
import { computed, onMounted, onUnmounted, watch } from 'vue'

import DesktopControlDock from '@/components/DesktopControlDock.vue'
import ScheduleNoticeBar from '@/components/ScheduleNoticeBar.vue'
import { loadStickerRegistry } from '@/composables/useMessageFormat'
import { useDesktopWindow } from '@/composables/useDesktopWindow'
import { pushScheduleNotice } from '@/stores/scheduleNotice'
import { desktopPetBridge, desktopPetConversations, desktopPetTarget, selectedPetConversation } from '@/stores/desktopPets'

const route = useRoute()
const router = useRouter()
let unsubscribeDesktopPets

onMounted(() => {
  if (!desktopPetBridge) return
  unsubscribeDesktopPets = desktopPetBridge.onOpenTerminal(async (pet) => {
    desktopPetTarget.value = pet
    if (router.currentRoute.value.name !== 'intact') await router.push({ name: 'intact' })
  })
})

watch([() => route.name, desktopPetConversations, selectedPetConversation], ([name, enabled, selected]) => {
  if (!desktopPetBridge || !name) return
  const visible = name !== 'login' && enabled.includes(selected) ? [selected] : []
  desktopPetBridge.setConversations(visible)
    .catch((error) => console.warn('桌宠状态同步失败', error))
}, { immediate: true })

onUnmounted(() => unsubscribeDesktopPets?.())

const {
  isElectronDesktop,
  windowState,
  enterImmersive,
  enterCompact,
  minimizeWindow,
  quitDesktopApp
} = useDesktopWindow()

let scheduleNoticeSource = null
let scheduleNoticeReconnectTimer = null

const closeScheduleNotices = () => {
  if (scheduleNoticeReconnectTimer) {
    clearTimeout(scheduleNoticeReconnectTimer)
    scheduleNoticeReconnectTimer = null
  }
  scheduleNoticeSource?.close()
  scheduleNoticeSource = null
}

const connectScheduleNotices = () => {
  if (scheduleNoticeSource) return
  if (typeof window === 'undefined' || typeof window.EventSource !== 'function') return
  const source = new EventSource('/api/connect/schedule-events')
  source.onmessage = (event) => {
    const raw = String(event?.data || '')
    if (!raw || raw === 'Connected' || raw === '{}') return
    try {
      const payload = JSON.parse(raw)
      if (payload && payload.type) {
        pushScheduleNotice(payload)
      }
    } catch (error) {
      // Heartbeats and non-JSON frames are expected; only real notices matter.
    }
  }
  source.onerror = () => {
    source.close()
    if (scheduleNoticeSource === source) {
      scheduleNoticeSource = null
    }
    if (scheduleNoticeReconnectTimer) {
      clearTimeout(scheduleNoticeReconnectTimer)
    }
    scheduleNoticeReconnectTimer = setTimeout(connectScheduleNotices, 5000)
  }
  scheduleNoticeSource = source
}

watch(
  () => route.name,
  (name) => {
    if (!name || name === 'login') {
      closeScheduleNotices()
      return
    }
    connectScheduleNotices()
  },
  { immediate: true }
)

onMounted(loadStickerRegistry)

onUnmounted(closeScheduleNotices)

const lockRouteViewport = computed(() =>
  isElectronDesktop.value && [
    'RemoteDevices',
    'source-hub',
    'source-hub-plugin',
    'source-hub-topic-news',
    'source-hub-github',
    'source-hub-bilibili',
    'source-hub-skills',
    'source-hub-warehouse',
    'bilibili-auth',
    'multi-agent',
    'AgentManagement',
    'WorkbenchAssignments',
    'workspace'
  ].includes(String(route.name || ''))
)


onMounted(loadStickerRegistry)
</script>

<template>
  <div class="app-container" :class="{ 'desktop-shell': isElectronDesktop }">
    <div
      v-if="isElectronDesktop && !windowState.isImmersive"
      class="desktop-window-drag-strip desktop-window-drag-strip--left"
      aria-hidden="true"
    >
      <span></span>
      <span></span>
      <span></span>
    </div>
    <div
      v-if="isElectronDesktop && !windowState.isImmersive"
      class="desktop-window-drag-strip desktop-window-drag-strip--right"
      aria-hidden="true"
    ></div>

    <DesktopControlDock
      v-if="isElectronDesktop"
      :state="windowState"
      @enter-immersive="enterImmersive"
      @enter-compact="enterCompact"
      @minimize="minimizeWindow"
      @quit="quitDesktopApp"
    />

    <ScheduleNoticeBar v-if="route.name !== 'login'" />

    <div class="app-shell">
      <RouterView v-slot="{ Component }">
        <main
          class="route-host"
          :class="{
            'desktop-route-host': isElectronDesktop,
            'desktop-route-host--locked': lockRouteViewport
          }"
        >
          <component :is="Component" />
        </main>
      </RouterView>
    </div>
  </div>
</template>

<style lang="less">
/* Global theme lives in `src/styles/tech-theme.less`. */
</style>

<style lang="less" scoped>
.app-container {
  min-height: 100dvh;
  position: relative;
  color: var(--tech-text);
  background: transparent;
}

.desktop-window-drag-strip {
  position: fixed;
  top: 0;
  z-index: 10000;
  height: 24px;
  box-sizing: border-box;
  display: flex;
  align-items: center;
  gap: 5px;
  background: linear-gradient(180deg, rgba(15, 37, 58, .32), rgba(15, 37, 58, 0));
  -webkit-app-region: drag;
  cursor: grab;
  user-select: none;
}

/* Leave the centered home/back button untouched: the drag surface is split
   into two bands with a gap around it, so window dragging and the button never
   overlap. */
.desktop-window-drag-strip--left {
  left: 0;
  width: calc(50% - 54px);
  justify-content: flex-start;
  padding-left: 96px;
}

.desktop-window-drag-strip--right {
  left: calc(50% + 54px);
  right: 0;
}

.desktop-window-drag-strip:active {
  cursor: grabbing;
}

.desktop-window-drag-strip span {
  width: 4px;
  height: 4px;
  border-radius: 999px;
  background: rgba(84, 122, 150, .55);
  box-shadow: 0 1px rgba(255, 255, 255, .55);
  pointer-events: none;
}

.app-shell,
.route-host {
  min-height: 100dvh;
}

.route-host.desktop-route-host {
  display: flex;
  min-height: 100dvh;
  flex-direction: column;
  overflow: auto;
  overscroll-behavior: contain;
}

.route-host.desktop-route-host.desktop-route-host--locked {
  height: 100dvh;
  overflow: hidden;
}

.route-host.desktop-route-host > * {
  flex: 1 1 auto;
  min-width: 0;
  min-height: 100%;
}

.route-host.desktop-route-host.desktop-route-host--locked > * {
  height: 100%;
  min-height: 0;
}

</style>
