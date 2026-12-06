import { computed, onMounted, onUnmounted, ref } from 'vue'

const defaultWindowState = {
  mode: 'web',
  isImmersive: false,
  isCompact: false,
  isMinimized: false,
  isQuitting: false,
  shortcut: '',
  shortcutLabel: ''
}

export function useDesktopWindow() {
  const isElectronDesktop = computed(() => {
    return typeof window !== 'undefined' && Boolean(window.electronAPI?.window)
  })

  const windowState = ref({ ...defaultWindowState })
  let unsubscribe = null

  const mergeWindowState = (payload) => {
    if (!payload || typeof payload !== 'object') {
      return
    }
    windowState.value = {
      ...windowState.value,
      ...payload
    }
  }

  const refreshWindowState = async () => {
    if (!isElectronDesktop.value) {
      return windowState.value
    }

    try {
      const nextState = await window.electronAPI.window.getState()
      mergeWindowState(nextState)
    } catch (error) {
      console.error('get electron window state failed', error)
    }

    return windowState.value
  }

  const runWindowAction = async (action) => {
    if (!isElectronDesktop.value || typeof window.electronAPI?.window?.[action] !== 'function') {
      return windowState.value
    }

    try {
      const nextState = await window.electronAPI.window[action]()
      mergeWindowState(nextState)
    } catch (error) {
      console.error(`run electron window action failed: ${action}`, error)
    }

    return windowState.value
  }

  onMounted(() => {
    if (!isElectronDesktop.value) {
      return
    }

    refreshWindowState()
    unsubscribe = window.electronAPI.window.onStateChanged((payload) => {
      mergeWindowState(payload)
    })
  })

  onUnmounted(() => {
    if (typeof unsubscribe === 'function') {
      unsubscribe()
      unsubscribe = null
    }
  })

  return {
    isElectronDesktop,
    windowState,
    refreshWindowState,
    enterImmersive: () => runWindowAction('enterImmersive'),
    enterCompact: () => runWindowAction('enterCompact'),
    toggleWindowMode: () => runWindowAction('toggleMode'),
    minimizeWindow: () => runWindowAction('minimize'),
    quitDesktopApp: () => runWindowAction('quit')
  }
}
