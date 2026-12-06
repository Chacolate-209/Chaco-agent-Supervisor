<template>
  <section ref="anchor" class="worker-dock" :class="{ 'worker-dock--detached': detached }" aria-label="Worker 面板停靠位">
    <div class="worker-dock__frame" aria-hidden="true">
      <span></span><span></span><span></span><span></span>
    </div>
    <div v-if="!desktop" class="worker-dock__message">
      <b>WORKER</b>
      <small>桌面版将在这里放置原生面板</small>
    </div>
    <div v-else-if="detached" class="worker-dock__target">
      <span class="worker-dock__cross" aria-hidden="true"></span>
      <b>WORKER DOCK</b>
      <button type="button" class="worker-dock__return" :disabled="busy" @click="dockHere">
        {{ busy ? '…' : '↥' }}
      </button>
    </div>
    <p v-else-if="error" class="worker-dock__error" role="status">{{ error }}</p>
  </section>
</template>

<script setup>
import { nextTick, onMounted, onUnmounted, ref } from 'vue'

const anchor = ref(null)
const detached = ref(false)
const busy = ref(false)
const error = ref('')
const desktop = Boolean(window.electronAPI?.workerDock)
let resizeObserver
let pollTimer
let stopSyncListener
let initialized = false
let syncTimer

function anchorRect() {
  const rect = anchor.value?.getBoundingClientRect()
  if (!rect) return null
  return { x: rect.x, y: rect.y, width: 250, height: 170 }
}

async function syncAnchor(initialize = false) {
  if (!desktop || !anchor.value) return
  window.clearTimeout(syncTimer)
  syncTimer = window.setTimeout(async () => {
    const rect = anchorRect()
    if (!rect) return
    try {
      const result = initialize
        ? await window.electronAPI.workerDock.initialize(rect)
        : await window.electronAPI.workerDock.updateAnchor(rect)
      if (result?.ok === false) throw new Error(result.error || 'Worker 启动失败')
      initialized = true
      detached.value = result?.docked === false || result?.state?.docked === false
      error.value = ''
    } catch (reason) {
      error.value = reason?.message || 'Worker 面板未能停靠'
    }
  }, initialize ? 0 : 45)
}

async function refreshState() {
  if (!desktop || busy.value) return
  try {
    const result = await window.electronAPI.workerDock.getState()
    if (!result?.available) {
      error.value = '尚未构建 Worker 桌面程序'
      return
    }
    if (result?.running) detached.value = result.docked === false
  } catch {
    // A transient state-file read must not disturb the native panel.
  }
}

async function dockHere() {
  const rect = anchorRect()
  if (!rect || busy.value) return
  busy.value = true
  error.value = ''
  try {
    const result = await window.electronAPI.workerDock.dock(rect)
    if (result?.ok === false) throw new Error(result.error || 'Worker 归位失败')
    detached.value = false
  } catch (reason) {
    error.value = reason?.message || 'Worker 归位失败'
  } finally {
    busy.value = false
  }
}

onMounted(async () => {
  if (!desktop) return
  await nextTick()
  resizeObserver = new ResizeObserver(() => {
    if (initialized) void syncAnchor(false)
  })
  resizeObserver.observe(anchor.value)
  stopSyncListener = window.electronAPI.workerDock.onSyncRequest(() => syncAnchor(false))
  await window.electronAPI.workerDock.setHomeVisible(true)
  void syncAnchor(true)
  pollTimer = window.setInterval(refreshState, 700)
})

onUnmounted(() => {
  window.clearTimeout(syncTimer)
  window.clearInterval(pollTimer)
  resizeObserver?.disconnect()
  stopSyncListener?.()
  if (desktop) void window.electronAPI.workerDock.setHomeVisible(false)
})
</script>

<style scoped>
.worker-dock {
  position: relative;
  width: 250px;
  height: 170px;
  flex: 0 0 250px;
  color: #dcecf5;
}
.worker-dock__frame { position: absolute; inset: 0; opacity: .38; pointer-events: none; }
.worker-dock__frame span { position: absolute; width: 22px; height: 22px; border-color: #57798c; }
.worker-dock__frame span:nth-child(1) { left: 0; top: 0; border-left: 1px solid; border-top: 1px solid; }
.worker-dock__frame span:nth-child(2) { right: 0; top: 0; border-right: 1px solid; border-top: 1px solid; }
.worker-dock__frame span:nth-child(3) { left: 0; bottom: 0; border-left: 1px solid; border-bottom: 1px solid; }
.worker-dock__frame span:nth-child(4) { right: 0; bottom: 0; border-right: 1px solid; border-bottom: 1px solid; }
.worker-dock__message, .worker-dock__return, .worker-dock__error {
  position: absolute;
  inset: 12px;
  display: grid;
  place-content: center;
  gap: 7px;
  margin: 0;
  border: 1px solid rgba(62, 93, 113, .28);
  background: rgba(226, 239, 247, .28);
  text-align: center;
}
.worker-dock--detached {
  border-bottom: 2px solid #b79046;
  background: linear-gradient(105deg, rgba(16, 44, 64, .82), rgba(49, 86, 110, .62));
  box-shadow: 0 13px 30px rgba(22, 50, 69, .18), inset 0 1px rgba(255, 255, 255, .24);
  clip-path: polygon(0 0, calc(100% - 15px) 0, 100% 15px, 100% 100%, 0 100%);
}
.worker-dock__target {
  position: absolute;
  inset: 9px;
  display: grid;
  place-items: center;
  align-content: center;
  gap: 5px;
  color: #f4e0aa;
  text-align: center;
}
.worker-dock__target b { font-size: 11px; letter-spacing: .2em; }
.worker-dock__cross { position: absolute; inset: 10px; border: 1px solid rgba(185, 215, 230, .28); pointer-events: none; }
.worker-dock__cross::before, .worker-dock__cross::after { content: ""; position: absolute; background: rgba(192, 220, 233, .2); }
.worker-dock__cross::before { left: 50%; top: 8px; bottom: 8px; width: 1px; }
.worker-dock__cross::after { top: 50%; left: 8px; right: 8px; height: 1px; }
.worker-dock__target .worker-dock__return {
  position: relative;
  inset: auto;
  display: inline-flex;
  min-width: 30px;
  min-height: 26px;
  padding: 0 8px;
  border: 1px solid rgba(237, 204, 133, .55);
  color: #f4e0aa;
  background: rgba(10, 31, 45, .5);
  z-index: 1;
}
.worker-dock__message b { letter-spacing: .2em; font-size: 12px; }
.worker-dock__message small, .worker-dock__error { font-size: 11px; color: #526b7d; }
.worker-dock__return {
  cursor: pointer;
  color: #274a60;
  font: 600 12px/1.4 "Segoe UI", sans-serif;
}
.worker-dock__return:hover, .worker-dock__return:focus-visible { border-color: #9a743c; color: #78531e; }
</style>
