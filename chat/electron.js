const fs = require('fs')
const path = require('path')
const { spawn } = require('child_process')
const { app, BrowserWindow, Menu, ipcMain, globalShortcut, screen, dialog, shell } = require('electron')
const { getBackendState, startBackend, stopBackend, flushPendingLogsSync, voicePanelToken } = require('./backendProcess')
const { createDesktopPetManager } = require('./desktop-pets/manager')

const isDev = process.env.NODE_ENV === 'development'
app.commandLine.appendSwitch('disable-http-cache')

const RETURN_SHORTCUT_CANDIDATES = [
  'CommandOrControl+Shift+Space',
  'CommandOrControl+Shift+Enter',
  'CommandOrControl+Shift+1'
]
const STARTUP_READY_TIMEOUT_MS = Number(process.env.CHACO_DESKTOP_READY_TIMEOUT_MS || 20000)
const MAX_RENDERER_RECOVERY_ATTEMPTS = Number(process.env.CHACO_DESKTOP_MAX_RENDERER_RECOVERY_ATTEMPTS || 2)
const DEFAULT_COMPACT_SIZE = {
  width: 1180,
  height: 760
}

let mainWindow = null
let windowMode = 'immersive'
let compactBounds = null
let boundsSaveTimer = null
let windowBoundsPersistenceReady = false
let leaveFullScreenHandledByTransition = false
let activeReturnShortcut = ''
let currentStartUrl = ''
let quitRequested = false
let readyToShowTimer = null
let rendererRecoveryAttempts = 0
let rendererRecoveryInProgress = false
let suppressWindowAllClosedQuit = false
let pendingMainLog = ''
let mainLogFlushTimer = null
let workerDockInitialized = false
let workerDockRevision = 0
let workerDockLastControl = null
let workerPanelPid = null

const desktopPets = createDesktopPetManager({
  getMainWindow: () => mainWindow,
  getOrigin: () => getCurrentStartUrl(),
  readMuted: () => fs.existsSync(path.join(app.getPath('userData'), 'desktop-pets-muted')),
  saveMuted: (muted) => {
    try {
      const file = path.join(app.getPath('userData'), 'desktop-pets-muted')
      if (muted) fs.writeFileSync(file, '')
      else fs.rmSync(file, { force: true })
    } catch (error) {
      logMain('desktop-pets-preference-failed', error.message)
    }
  },
  onOpen: (pet) => {
    if (!mainWindow || mainWindow.isDestroyed()) return
    showAndFocusWindow()
    mainWindow.webContents.send('desktop-pets:open-terminal', pet)
  },
  onError: (error) => logMain('desktop-pets-window-failed', error.message)
})

const MAIN_LOG_PATH = path.join(
  process.env.TEMP || process.env.TMP || __dirname,
  'chaco-electron-main.log'
)

function workerDockFiles() {
  const root = app.getPath('userData')
  return {
    control: path.join(root, 'worker-dock-control.json'),
    state: path.join(root, 'worker-dock-state.json')
  }
}

function readJsonFile(filename) {
  try {
    return JSON.parse(fs.readFileSync(filename, 'utf8'))
  } catch (_error) {
    return null
  }
}

function readWorkerDockState() {
  return readJsonFile(workerDockFiles().state)
}

function processIsAlive(pid) {
  if (!Number.isInteger(Number(pid)) || Number(pid) <= 0) return false
  try {
    process.kill(Number(pid), 0)
    return true
  } catch (_error) {
    return false
  }
}

function resolveWorkerPanelExecutable() {
  const integrated = process.platform === 'win32'
    ? 'chaco-worker-integrated.exe'
    : 'chaco-worker-integrated'
  const standalone = process.platform === 'win32'
    ? 'chaco-worker-standalone.exe'
    : 'chaco-worker-standalone'
  const candidates = [
    process.env.CHACO_WORKER_PANEL_EXECUTABLE,
    app.isPackaged ? path.join(process.resourcesPath, 'worker-panel', integrated) : '',
    path.resolve(__dirname, '.desktop', 'worker-panel', integrated),
    path.resolve(__dirname, '..', 'chaco_worker', 'desktop', 'src-tauri', 'target', 'release', standalone),
    path.resolve(__dirname, '..', 'chaco_worker', 'desktop', 'src-tauri', 'target', 'debug', standalone)
  ].filter(Boolean)
  return candidates.find((candidate) => fs.existsSync(candidate)) || ''
}

function ensureWorkerPanelProcess() {
  const current = readWorkerDockState()
  if (processIsAlive(current?.pid)) {
    workerPanelPid = Number(current.pid)
    return { ok: true, pid: current.pid, reused: true }
  }
  const executable = resolveWorkerPanelExecutable()
  if (!executable) {
    return { ok: false, error: '未找到 Chaco Worker 桌面程序，请先构建 Worker。' }
  }
  const files = workerDockFiles()
  const projectWorkerRoot = path.resolve(__dirname, '..', 'chaco_worker')
  const packagedWorkerRoot = path.join(process.resourcesPath, 'worker-runtime')
  const workerRoot = app.isPackaged ? packagedWorkerRoot : projectWorkerRoot
  const packagedPython = path.join(process.resourcesPath, 'python-env', process.platform === 'win32' ? 'python.exe' : 'bin/python')
  const backend = getBackendState()
  const child = spawn(executable, [], {
    detached: true,
    stdio: 'ignore',
    windowsHide: true,
    env: {
      ...process.env,
      CHACO_WORKER_HOST_PID: String(process.pid),
      CHACO_VOICE_PANEL_TOKEN: backend.managed ? voicePanelToken : '',
      CHACO_VOICE_PANEL_URL: backend.baseUrl,
      CHACO_VOICE_OPEN_URL: new URL('/intact?homeConversation=1', currentStartUrl).href,
      CHACO_WORKER_DOCK_CONTROL: files.control,
      CHACO_WORKER_DOCK_STATE: files.state,
      CHACO_WORKER_PYTHONPATH: workerRoot,
      ...(app.isPackaged && fs.existsSync(packagedPython) ? { CHACO_WORKER_PYTHON: packagedPython } : {})
    }
  })
  child.unref()
  workerPanelPid = Number(child.pid)
  logMain('worker-panel-launched', { executable, pid: child.pid })
  return { ok: true, pid: child.pid, reused: false }
}

function normalizeDockRect(rect) {
  const value = rect && typeof rect === 'object' ? rect : {}
  const x = Number(value.x)
  const y = Number(value.y)
  if (!Number.isFinite(x) || !Number.isFinite(y)) {
    throw new Error('Worker 停靠位置无效。')
  }
  const width = Number(value.width)
  const height = Number(value.height)
  return {
    x,
    y,
    width: Number.isFinite(width) && width > 0 ? width : 250,
    height: Number.isFinite(height) && height > 0 ? height : 170
  }
}

function dockScreenPosition(rect) {
  if (!mainWindow || mainWindow.isDestroyed()) {
    throw new Error('主窗口尚未准备好。')
  }
  const anchor = normalizeDockRect(rect)
  const content = mainWindow.getContentBounds()
  const dipPoint = {
    x: Math.round(content.x + anchor.x),
    y: Math.round(content.y + anchor.y)
  }
  // The anchor may sit near the screen edge (the compact window is often
  // centered or dragged towards a corner).  Clamp it so the native worker
  // panel never opens partially outside the display.
  const display = screen.getDisplayNearestPoint(dipPoint)
  const area = display.workArea
  const clamped = {
    x: Math.min(Math.max(dipPoint.x, area.x), area.x + Math.max(0, area.width - anchor.width)),
    y: Math.min(Math.max(dipPoint.y, area.y), area.y + Math.max(0, area.height - anchor.height))
  }
  try {
    const physical = screen.dipToScreenPoint(clamped)
    return { x: physical.x, y: physical.y, physical: true }
  } catch (_error) {
    return { ...clamped, physical: false }
  }
}

function mainNativeWindowHandle() {
  if (process.platform !== 'win32' || !mainWindow || mainWindow.isDestroyed()) return null
  const handle = mainWindow.getNativeWindowHandle()
  if (!handle?.length) return null
  return Number(handle.length >= 8 ? handle.readBigUInt64LE(0) : BigInt(handle.readUInt32LE(0)))
}

function writeWorkerDockControl(next) {
  const files = workerDockFiles()
  const persistedRevision = Number(readJsonFile(files.control)?.revision || 0)
  workerDockRevision = Math.max(workerDockRevision + 1, persistedRevision + 1, Date.now())
  const control = {
    revision: workerDockRevision,
    docked: Boolean(next.docked),
    visible: Boolean(next.visible),
    x: Number(next.x || 0),
    y: Number(next.y || 0),
    physical: next.physical === true,
    ownerHwnd: next.docked ? mainNativeWindowHandle() : null
  }
  workerDockLastControl = control
  fs.writeFileSync(files.control, JSON.stringify(control))
  return control
}

function stopIntegratedWorkerPanel() {
  const state = readWorkerDockState()
  const pid = processIsAlive(workerPanelPid) ? workerPanelPid : Number(state?.pid || 0)
  if (!processIsAlive(pid)) return
  try {
    process.kill(pid)
    logMain('worker-panel-stopped', { pid })
  } catch (error) {
    logMain('worker-panel-stop-failed', { pid, error: error?.message || String(error) })
  }
  workerPanelPid = null
}

function workerIsCurrentlyDocked() {
  const state = readWorkerDockState()
  if (state && processIsAlive(state.pid)) return state.docked === true
  return workerDockLastControl?.docked === true
}

function syncWorkerDockVisibility(visible) {
  if (!workerDockLastControl || !workerIsCurrentlyDocked()) return
  writeWorkerDockControl({ ...workerDockLastControl, visible })
}

function requestWorkerDockAnchorSync() {
  if (!mainWindow || mainWindow.isDestroyed()) return
  mainWindow.webContents.send('worker-dock:sync-request')
}

function safeConsole(method, ...args) {
  try {
    const target = console[method]
    if (typeof target === 'function') {
      target(...args)
    }
  } catch (_error) {
    // Ignore broken stdout/stderr in packaged GUI mode.
  }
}

function logMain(message, extra) {
  const line = [
    new Date().toISOString(),
    message,
    extra === undefined ? '' : typeof extra === 'string' ? extra : JSON.stringify(extra)
  ]
    .filter(Boolean)
    .join(' | ')

  pendingMainLog += `${line}\n`
  if (!mainLogFlushTimer) {
    mainLogFlushTimer = setTimeout(flushMainLog, 80)
    if (typeof mainLogFlushTimer.unref === 'function') {
      mainLogFlushTimer.unref()
    }
  }
}

function flushMainLog() {
  mainLogFlushTimer = null
  const text = pendingMainLog
  pendingMainLog = ''
  if (!text) {
    return
  }
  fs.promises.appendFile(MAIN_LOG_PATH, text).catch(() => {
    // ignore logging failures
  })
}

function flushMainLogSync() {
  if (mainLogFlushTimer) {
    clearTimeout(mainLogFlushTimer)
    mainLogFlushTimer = null
  }
  const text = pendingMainLog
  pendingMainLog = ''
  if (!text) {
    return
  }
  try {
    fs.appendFileSync(MAIN_LOG_PATH, text)
  } catch (_error) {
    // ignore logging failures
  }
}

process.on('uncaughtException', (error) => {
  logMain('uncaughtException', error?.stack || String(error))
})

process.on('unhandledRejection', (reason) => {
  logMain('unhandledRejection', reason?.stack || String(reason))
})

logMain('electron-main-loaded', {
  pid: process.pid,
  isDev,
  resourcesPath: process.resourcesPath || '',
  cwd: process.cwd()
})

function clearReadyToShowTimer() {
  if (readyToShowTimer) {
    clearTimeout(readyToShowTimer)
    readyToShowTimer = null
  }
}

function markWindowStable() {
  clearReadyToShowTimer()
  rendererRecoveryAttempts = 0
  rendererRecoveryInProgress = false
}

function getDefaultStartUrl() {
  return isDev ? 'http://localhost:5090' : (getBackendState().baseUrl || 'http://127.0.0.1:7000')
}

function getCurrentStartUrl() {
  return currentStartUrl || getDefaultStartUrl()
}

function armReadyToShowTimer(expectedUrl) {
  clearReadyToShowTimer()
  readyToShowTimer = setTimeout(() => {
    readyToShowTimer = null
    recoverMainWindow('ready-to-show-timeout', { expectedUrl })
  }, STARTUP_READY_TIMEOUT_MS)
}

function recoverMainWindow(reason, details = {}) {
  if (rendererRecoveryInProgress) {
    logMain('window-recovery-skipped', { reason, details, recoveryInProgress: true })
    return
  }

  if (rendererRecoveryAttempts >= MAX_RENDERER_RECOVERY_ATTEMPTS) {
    logMain('window-recovery-exhausted', {
      reason,
      details,
      attempts: rendererRecoveryAttempts
    })
    return
  }

  rendererRecoveryInProgress = true
  rendererRecoveryAttempts += 1
  clearReadyToShowTimer()

  const attempt = rendererRecoveryAttempts
  const forceCompact = true
  const targetUrl = getCurrentStartUrl()

  logMain('window-recovery-begin', {
    reason,
    details,
    attempt,
    forceCompact,
    targetUrl
  })

  const recreateWindow = () => {
    try {
      createWindow(targetUrl, {
        forceCompact,
        skipSessionClear: forceCompact
      })
      rendererRecoveryInProgress = false
    } catch (error) {
      rendererRecoveryInProgress = false
      logMain('window-recovery-create-failed', error?.stack || String(error))
    }
  }

  const oldWindow = mainWindow
  if (!oldWindow || oldWindow.isDestroyed()) {
    mainWindow = null
    setTimeout(recreateWindow, 600)
    return
  }

  suppressWindowAllClosedQuit = true
  oldWindow.once('closed', () => {
    mainWindow = null
    setTimeout(() => {
      suppressWindowAllClosedQuit = false
      recreateWindow()
    }, 400)
  })

  try {
    oldWindow.destroy()
  } catch (error) {
    logMain('window-recovery-destroy-failed', error?.stack || String(error))
    suppressWindowAllClosedQuit = false
    mainWindow = null
    setTimeout(recreateWindow, 400)
  }
}

function getShortcutLabel(shortcut) {
  if (!shortcut) {
    return ''
  }

  const isMac = process.platform === 'darwin'
  const tokenMap = {
    CommandOrControl: isMac ? 'Cmd' : 'Ctrl',
    Command: 'Cmd',
    Control: 'Ctrl',
    Shift: 'Shift',
    Alt: isMac ? 'Option' : 'Alt',
    Option: 'Option',
    Super: isMac ? 'Cmd' : 'Win'
  }

  return shortcut
    .split('+')
    .map((token) => tokenMap[token] || token)
    .join('+')
}

function getDefaultCompactBounds() {
  const primaryDisplay = screen.getPrimaryDisplay()
  const workArea = primaryDisplay.workArea
  const width = Math.min(DEFAULT_COMPACT_SIZE.width, Math.max(980, workArea.width - 160))
  const height = Math.min(DEFAULT_COMPACT_SIZE.height, Math.max(680, workArea.height - 120))

  return {
    width,
    height,
    x: Math.round(workArea.x + (workArea.width - width) / 2),
    y: Math.round(workArea.y + (workArea.height - height) / 2)
  }
}

function normalizeBounds(bounds) {
  const fallback = getDefaultCompactBounds()
  const input = bounds || fallback
  const targetDisplay = screen.getDisplayMatching({
    x: Number(input.x || fallback.x),
    y: Number(input.y || fallback.y),
    width: Number(input.width || fallback.width),
    height: Number(input.height || fallback.height)
  })
  const workArea = targetDisplay.workArea
  const width = Math.min(
    Math.max(Number(input.width || fallback.width), 980),
    workArea.width
  )
  const height = Math.min(
    Math.max(Number(input.height || fallback.height), 680),
    workArea.height
  )
  const maxX = workArea.x + workArea.width - width
  const maxY = workArea.y + workArea.height - height

  return {
    width,
    height,
    x: Math.min(Math.max(Number(input.x || fallback.x), workArea.x), maxX),
    y: Math.min(Math.max(Number(input.y || fallback.y), workArea.y), maxY)
  }
}

function windowBoundsPath() {
  return path.join(app.getPath('userData'), 'window-bounds.json')
}

function readSavedWindowBounds() {
  try {
    const value = JSON.parse(fs.readFileSync(windowBoundsPath(), 'utf8'))
    const width = Number(value?.width)
    const height = Number(value?.height)
    const x = Number(value?.x)
    const y = Number(value?.y)
    if (![width, height, x, y].every(Number.isFinite)) {
      return null
    }
    return { width, height, x, y }
  } catch (_error) {
    return null
  }
}

function scheduleWindowBoundsSave() {
  if (!windowBoundsPersistenceReady) {
    return
  }
  if (boundsSaveTimer) {
    clearTimeout(boundsSaveTimer)
  }
  boundsSaveTimer = setTimeout(() => {
    boundsSaveTimer = null
    if (!mainWindow || mainWindow.isDestroyed() || mainWindow.isFullScreen() || mainWindow.isMinimized()) {
      return
    }
    try {
      const bounds = normalizeBounds(mainWindow.getBounds())
      fs.mkdirSync(path.dirname(windowBoundsPath()), { recursive: true })
      fs.writeFileSync(windowBoundsPath(), JSON.stringify(bounds))
    } catch (_error) {
      // Window position persistence is best effort.
    }
  }, 250)
}

function captureCompactBounds() {
  if (!mainWindow || mainWindow.isDestroyed()) {
    return
  }
  if (mainWindow.isFullScreen() || mainWindow.isMinimized()) {
    return
  }
  compactBounds = normalizeBounds(mainWindow.getBounds())
  scheduleWindowBoundsSave()
}

function getWindowState() {
  return {
    mode: windowMode,
    isImmersive: windowMode === 'immersive',
    isCompact: windowMode === 'compact',
    isMinimized: Boolean(mainWindow && !mainWindow.isDestroyed() && mainWindow.isMinimized()),
    isQuitting: quitRequested,
    shortcut: activeReturnShortcut,
    shortcutLabel: getShortcutLabel(activeReturnShortcut)
  }
}

function sendWindowState() {
  if (!mainWindow || mainWindow.isDestroyed()) {
    return
  }
  mainWindow.webContents.send('window-state-changed', getWindowState())
}

function scheduleDesktopBarSnapshot(reason) {
  if (!mainWindow || mainWindow.isDestroyed()) {
    return
  }

  setTimeout(async () => {
    if (!mainWindow || mainWindow.isDestroyed()) {
      return
    }

    try {
      const snapshot = await mainWindow.webContents.executeJavaScript(`
        (() => {
          const root = document.querySelector('.desktop-dock, .desktop-window-bar')
          if (!root) {
            return {
              reason: ${JSON.stringify(reason)},
              exists: false,
              href: window.location.href
            }
          }

          const toggle = root.querySelector('.dock-toggle, .edge-toggle')
          const panel = root.querySelector('.dock-panel, .bar-panel')
          const summarizeRect = (element) => {
            if (!element) return null
            const rect = element.getBoundingClientRect()
            return {
              x: Math.round(rect.x),
              y: Math.round(rect.y),
              width: Math.round(rect.width),
              height: Math.round(rect.height)
            }
          }

          return {
            reason: ${JSON.stringify(reason)},
            exists: true,
            href: window.location.href,
            className: root.className,
            text: (root.textContent || '').replace(/\\s+/g, ' ').trim().slice(0, 200),
            hasEdgeToggle: Boolean(toggle),
            hasBarPanel: Boolean(panel),
            toggleText: toggle ? (toggle.textContent || '').replace(/\\s+/g, ' ').trim() : '',
            panelText: panel ? (panel.textContent || '').replace(/\\s+/g, ' ').trim().slice(0, 200) : '',
            rootRect: summarizeRect(root),
            toggleRect: summarizeRect(toggle),
            panelRect: summarizeRect(panel),
            panelVisible: panel ? window.getComputedStyle(panel).visibility : '',
            panelOpacity: panel ? window.getComputedStyle(panel).opacity : '',
            panelPointerEvents: panel ? window.getComputedStyle(panel).pointerEvents : ''
          }
        })()
      `, true)
      logMain('desktop-bar-snapshot', snapshot)
    } catch (error) {
      logMain('desktop-bar-snapshot-failed', error?.stack || String(error))
    }
  }, 1800)
}

function showAndFocusWindow({ promote = false } = {}) {
  if (!mainWindow || mainWindow.isDestroyed()) {
    return
  }

  if (mainWindow.isMinimized()) {
    mainWindow.restore()
  }
  if (!mainWindow.isVisible()) {
    mainWindow.show()
  }

  if (promote) {
    mainWindow.setAlwaysOnTop(true, 'screen-saver')
    setTimeout(() => {
      if (mainWindow && !mainWindow.isDestroyed()) {
        mainWindow.setAlwaysOnTop(false)
      }
    }, 1200)
  }

  mainWindow.focus()
}

function enterImmersiveMode({ promote = false } = {}) {
  if (!mainWindow || mainWindow.isDestroyed()) {
    return getWindowState()
  }

  captureCompactBounds()
  windowMode = 'immersive'
  showAndFocusWindow({ promote })

  if (!mainWindow.isFullScreen()) {
    mainWindow.setFullScreen(true)
  }

  sendWindowState()
  return getWindowState()
}

function enterCompactMode({ promote = false } = {}) {
  if (!mainWindow || mainWindow.isDestroyed()) {
    return getWindowState()
  }

  const targetBounds = normalizeBounds(compactBounds || getDefaultCompactBounds())
  windowMode = 'compact'

  if (mainWindow.isFullScreen()) {
    leaveFullScreenHandledByTransition = true
    mainWindow.once('leave-full-screen', () => {
      leaveFullScreenHandledByTransition = false
      if (!mainWindow || mainWindow.isDestroyed()) {
        return
      }
      mainWindow.setBounds(targetBounds)
      showAndFocusWindow({ promote })
      sendWindowState()
    })
    mainWindow.setFullScreen(false)
    return getWindowState()
  }

  mainWindow.setBounds(targetBounds)
  showAndFocusWindow({ promote })
  sendWindowState()
  return getWindowState()
}

function toggleWindowMode() {
  if (windowMode === 'immersive') {
    return enterCompactMode()
  }
  return enterImmersiveMode()
}

function minimizeWindow() {
  if (mainWindow && !mainWindow.isDestroyed()) {
    mainWindow.minimize()
  }
  return getWindowState()
}

function quitDesktopApp() {
  if (quitRequested) {
    return getWindowState()
  }

  quitRequested = true
  logMain('quit-requested')
  setTimeout(() => {
    try {
      app.quit()
    } catch (error) {
      logMain('quit-request-failed', error?.stack || String(error))
    }
  }, 0)
  return getWindowState()
}

function registerGlobalShortcuts() {
  globalShortcut.unregisterAll()
  activeReturnShortcut = ''

  for (const shortcut of RETURN_SHORTCUT_CANDIDATES) {
    const registered = globalShortcut.register(shortcut, () => {
      if (!mainWindow || mainWindow.isDestroyed()) {
        return
      }
      enterImmersiveMode({ promote: true })
    })

    if (registered) {
      activeReturnShortcut = shortcut
      safeConsole('log', `Registered global shortcut: ${shortcut}`)
      break
    }
  }

  if (!activeReturnShortcut) {
    safeConsole(
      'warn',
      `Failed to register any global shortcut: ${RETURN_SHORTCUT_CANDIDATES.join(', ')}`
    )
  }
}

function bindMainWindowEvents() {
  if (!mainWindow) {
    return
  }

  mainWindow.on('resize', () => {
    captureCompactBounds()
    requestWorkerDockAnchorSync()
  })
  mainWindow.on('move', () => {
    captureCompactBounds()
    requestWorkerDockAnchorSync()
  })
  mainWindow.on('show', () => {
    logMain('window-show')
    requestWorkerDockAnchorSync()
  })
  mainWindow.on('hide', () => {
    logMain('window-hide')
    syncWorkerDockVisibility(false)
  })
  mainWindow.on('enter-full-screen', () => {
    windowMode = 'immersive'
    logMain('window-enter-full-screen')
    sendWindowState()
  })
  mainWindow.on('leave-full-screen', () => {
    if (leaveFullScreenHandledByTransition) {
      return
    }
    windowMode = 'compact'
    const targetBounds = normalizeBounds(compactBounds || getDefaultCompactBounds())
    mainWindow.setBounds(targetBounds)
    logMain('window-leave-full-screen')
    sendWindowState()
  })
  mainWindow.on('minimize', () => {
    sendWindowState()
    syncWorkerDockVisibility(false)
  })
  mainWindow.on('restore', () => {
    sendWindowState()
    requestWorkerDockAnchorSync()
  })
  mainWindow.on('focus', sendWindowState)
  mainWindow.on('close', () => {
    logMain('window-close')
  })
  mainWindow.on('unresponsive', () => logMain('window-unresponsive'))
  mainWindow.on('responsive', () => logMain('window-responsive'))
  mainWindow.on('closed', () => logMain('window-closed'))

  mainWindow.webContents.on('before-input-event', (event, input) => {
    if (windowMode === 'immersive' && input.key === 'Escape' && input.type === 'keyDown') {
      event.preventDefault()
      enterCompactMode()
    }
  })

  mainWindow.webContents.on(
    'did-fail-load',
    (_event, errorCode, errorDescription, validatedURL, isMainFrame) => {
      logMain('did-fail-load', {
        errorCode,
        errorDescription,
        validatedURL,
        isMainFrame: Boolean(isMainFrame)
      })
      if (isMainFrame && errorCode !== -3) {
        recoverMainWindow('did-fail-load', {
          errorCode,
          errorDescription,
          validatedURL
        })
      }
      safeConsole('log', 'Failed to load:', errorCode, errorDescription)
    }
  )

  mainWindow.webContents.on('did-finish-load', () => {
    markWindowStable()
    logMain('did-finish-load', { url: mainWindow?.webContents?.getURL?.() || '' })
    safeConsole('log', 'Page finished loading')
    sendWindowState()
    scheduleDesktopBarSnapshot('did-finish-load')
  })

  mainWindow.webContents.on('render-process-gone', (_event, details) => {
    logMain('render-process-gone', details)
    recoverMainWindow('render-process-gone', details)
  })

  mainWindow.webContents.on('did-start-navigation', (_event, url, isInPlace, isMainFrame) => {
    if (isMainFrame) {
      logMain('did-start-navigation', { url, isInPlace })
      setTimeout(() => {
        scheduleDesktopBarSnapshot(`after-navigation:${url}`)
      }, 1200)
    }
  })
}

function resolveWindowIcon() {
  const candidates = [
    path.join(__dirname, 'src/assets/favicon.png'),
    path.join(process.resourcesPath || '', 'src/assets/favicon.png')
  ]

  for (const candidate of candidates) {
    if (candidate && candidate.trim()) {
      try {
        if (require('fs').existsSync(candidate)) {
          return candidate
        }
      } catch (_error) {
        // ignore
      }
    }
  }

  return undefined
}

function createWindow(startUrl, options = {}) {
  const forceCompact = options.forceCompact !== false
  const skipSessionClear = Boolean(options.skipSessionClear)

  if (startUrl) {
    currentStartUrl = startUrl
  } else if (!currentStartUrl) {
    currentStartUrl = getDefaultStartUrl()
  }

  compactBounds = compactBounds || normalizeBounds(readSavedWindowBounds() || getDefaultCompactBounds())
  windowMode = forceCompact ? 'compact' : 'immersive'
  windowBoundsPersistenceReady = false

  mainWindow = new BrowserWindow({
    width: compactBounds.width,
    height: compactBounds.height,
    x: compactBounds.x,
    y: compactBounds.y,
    minWidth: 980,
    minHeight: 680,
    frame: false,
    movable: true,
    resizable: true,
    fullscreen: !forceCompact,
    fullscreenable: true,
    autoHideMenuBar: true,
    backgroundColor: '#d8dddf',
    show: false,
    icon: resolveWindowIcon(),
    webPreferences: {
      nodeIntegration: false,
      contextIsolation: true,
      enableRemoteModule: false,
      preload: path.join(__dirname, 'preload.js')
    }
  })

  logMain('create-window', {
    startUrl: currentStartUrl,
    bounds: compactBounds
  })

  Menu.setApplicationMenu(null)
  bindMainWindowEvents()

  const bustUrl = (() => {
    try {
      const url = new URL(currentStartUrl)
      url.searchParams.set('_desktop', String(Date.now()))
      return url.toString()
    } catch (_error) {
      return `${currentStartUrl}${currentStartUrl.includes('?') ? '&' : '?'}_desktop=${Date.now()}`
    }
  })()

  const loadWindowContent = async () => {
    if (!skipSessionClear) {
      try {
        await mainWindow.webContents.session.clearCache()
        await mainWindow.webContents.session.clearStorageData({
          storages: ['serviceworkers', 'cachestorage']
        })
        logMain('session-cache-cleared')
      } catch (error) {
        logMain('session-cache-clear-failed', error?.stack || String(error))
      }
    } else {
      logMain('session-cache-clear-skipped', { reason: 'window-recovery' })
    }

    logMain('load-window-url', { url: bustUrl })
    armReadyToShowTimer(bustUrl)
    await mainWindow.loadURL(bustUrl)
  }

  if (isDev) {
    safeConsole('log', 'Loading development server...')
    loadWindowContent()
    mainWindow.webContents.openDevTools({ mode: 'detach' })
  } else {
    loadWindowContent()
  }

  mainWindow.once('ready-to-show', () => {
    markWindowStable()
    logMain('ready-to-show')
    mainWindow.show()
    mainWindow.focus()
    sendWindowState()
    // Do not persist the transient bounds Electron reports while the window is
    // still being shown; only remember a position the user actually chose.
    setTimeout(() => {
      if (!mainWindow || mainWindow.isDestroyed()) {
        return
      }
      windowBoundsPersistenceReady = true
      captureCompactBounds()
    }, 800)
  })

  mainWindow.on('closed', () => {
    clearReadyToShowTimer()
    mainWindow = null
    desktopPets.stop()
  })

  return mainWindow
}

ipcMain.handle('get-version', () => app.getVersion())
ipcMain.handle('backend:get-state', () => getBackendState())
ipcMain.handle('window:get-state', () => getWindowState())
ipcMain.handle('window:enter-immersive', () => enterImmersiveMode())
ipcMain.handle('window:enter-compact', () => enterCompactMode())
ipcMain.handle('window:toggle-mode', () => toggleWindowMode())
ipcMain.handle('window:minimize', () => minimizeWindow())
ipcMain.handle('window:quit', () => quitDesktopApp())

function assertMainRenderer(event) {
  const contents = mainWindow?.webContents
  if (!contents || event.sender !== contents || event.senderFrame !== contents.mainFrame) {
    throw new Error('该操作只对主窗口开放。')
  }
  const source = new URL(event.senderFrame.url)
  const expected = new URL(currentStartUrl)
  if (source.origin === 'null' || source.origin !== expected.origin) {
    throw new Error('无法确认操作来源。')
  }
}

ipcMain.handle('desktop-pets:set-conversations', (event, ids) => {
  assertMainRenderer(event)
  if (process.platform === 'win32' && !quitRequested) desktopPets.setConversations(ids)
})
ipcMain.on('desktop-pets:hit-regions', desktopPets.updateHitRegions)
ipcMain.on('desktop-pets:open', desktopPets.open)
ipcMain.on('desktop-pets:move', desktopPets.move)
ipcMain.on('desktop-pets:menu', desktopPets.showMenu)

ipcMain.handle('worker-dock:initialize', (event, rect) => {
  assertMainRenderer(event)
  const processResult = ensureWorkerPanelProcess()
  if (!processResult.ok) return processResult
  const position = dockScreenPosition(rect)
  if (!workerDockInitialized) {
    workerDockInitialized = true
    writeWorkerDockControl({ ...position, docked: true, visible: true })
  } else if (workerIsCurrentlyDocked()) {
    writeWorkerDockControl({ ...position, docked: true, visible: true })
  }
  return { ok: true, docked: workerDockLastControl?.docked === true, state: readWorkerDockState(), control: workerDockLastControl }
})

ipcMain.handle('worker-dock:update-anchor', (event, rect) => {
  assertMainRenderer(event)
  if (!workerDockInitialized || !workerIsCurrentlyDocked()) {
    return { ok: true, docked: false, state: readWorkerDockState() }
  }
  const position = dockScreenPosition(rect)
  const visible = Boolean(mainWindow && !mainWindow.isDestroyed() && mainWindow.isVisible() && !mainWindow.isMinimized())
  const control = writeWorkerDockControl({ ...position, docked: true, visible })
  return { ok: true, docked: true, control }
})

ipcMain.handle('worker-dock:dock', (event, rect) => {
  assertMainRenderer(event)
  const processResult = ensureWorkerPanelProcess()
  if (!processResult.ok) return processResult
  workerDockInitialized = true
  const position = dockScreenPosition(rect)
  const control = writeWorkerDockControl({ ...position, docked: true, visible: true })
  return { ok: true, docked: true, control }
})

ipcMain.handle('worker-dock:set-home-visible', (event, visible) => {
  assertMainRenderer(event)
  syncWorkerDockVisibility(Boolean(visible) && !mainWindow?.isMinimized())
  return { ok: true, docked: workerIsCurrentlyDocked() }
})

ipcMain.handle('worker-dock:get-state', (event) => {
  assertMainRenderer(event)
  const state = readWorkerDockState()
  return {
    ok: true,
    available: Boolean(resolveWorkerPanelExecutable()),
    docked: state?.docked === true,
    running: processIsAlive(state?.pid),
    state
  }
})

ipcMain.handle('shell:open-external', async (_event, rawUrl) => {
  try {
    const target = new URL(String(rawUrl || '').trim())
    if (target.protocol !== 'https:') {
      return { ok: false, error: '只允许打开 HTTPS 链接' }
    }
    await shell.openExternal(target.toString())
    return { ok: true }
  } catch (error) {
    return { ok: false, error: error?.message || '无法打开链接' }
  }
})
ipcMain.handle('dialog:select-file', async (_event, options = {}) => {
  const result = await dialog.showOpenDialog(mainWindow, {
    title: options.title || '选择文件',
    defaultPath: options.defaultPath || undefined,
    buttonLabel: options.buttonLabel || '选择',
    properties: ['openFile'],
    filters: Array.isArray(options.filters) ? options.filters : undefined
  })

  if (result.canceled || !Array.isArray(result.filePaths) || result.filePaths.length === 0) {
    return ''
  }
  return result.filePaths[0] || ''
})

ipcMain.handle('dialog:select-directory', async (_event, options = {}) => {
  const result = await dialog.showOpenDialog(mainWindow, {
    title: options.title || '选择目录',
    defaultPath: options.defaultPath || undefined,
    buttonLabel: options.buttonLabel || '选择',
    properties: ['openDirectory']
  })
  if (result.canceled || !Array.isArray(result.filePaths) || result.filePaths.length === 0) {
    return ''
  }
  return result.filePaths[0] || ''
})

ipcMain.handle('dialog:select-files', async (_event, options = {}) => {
  const result = await dialog.showOpenDialog(mainWindow, {
    title: options.title || '选择资料文件',
    defaultPath: options.defaultPath || undefined,
    buttonLabel: options.buttonLabel || '加入当前工作',
    properties: ['openFile', 'multiSelections'],
    filters: Array.isArray(options.filters) ? options.filters : undefined
  })

  if (result.canceled || !Array.isArray(result.filePaths)) {
    return []
  }
  return result.filePaths.filter(Boolean)
})

const TEXT_FILE_EXTS = new Set(['.md', '.markdown', '.txt', '.text'])
const MAX_TEXT_FILE_BYTES = 512 * 1024

ipcMain.handle('fs:read-text-file', async (_event, filePath) => {
  const raw = String(filePath || '').trim()
  if (!raw) {
    return { ok: false, error: '未选择文件' }
  }
  const target = path.resolve(raw)
  const ext = path.extname(target).toLowerCase()
  if (!TEXT_FILE_EXTS.has(ext)) {
    return { ok: false, error: '仅支持 .md / .markdown / .txt' }
  }
  try {
    const stat = await fs.promises.stat(target)
    if (!stat.isFile()) {
      return { ok: false, error: '不是文件' }
    }
    if (stat.size > MAX_TEXT_FILE_BYTES) {
      return { ok: false, error: '文件过大（上限 512KB）' }
    }
    let text = (await fs.promises.readFile(target)).toString('utf8')
    if (text.charCodeAt(0) === 0xfeff) text = text.slice(1)
    return { ok: true, text, name: path.basename(target), path: target }
  } catch (err) {
    return { ok: false, error: err?.message || '读取失败' }
  }
})

app.whenReady().then(async () => {
  for (const name of ['display-added', 'display-removed', 'display-metrics-changed']) {
    screen.on(name, desktopPets.syncWindows)
  }
  logMain('app-whenReady')
  try {
    logMain('backend-start-begin')
    // During frontend development the normal Quart server is commonly already
    // running on port 7000. Reuse it instead of spawning a second desktop-mode
    // backend (and therefore a second scheduler) on 7001.
    const backend = await startBackend(app, { reuseAnyHealthy: isDev })
    logMain('backend-start-success', {
      baseUrl: backend.baseUrl,
      managed: backend.managed,
      pythonSource: backend.pythonSource || ''
    })
    const startUrl = isDev ? 'http://localhost:5090' : backend.baseUrl
    createWindow(startUrl)
    registerGlobalShortcuts()
  } catch (error) {
    logMain('backend-start-failed', error?.stack || String(error))
    safeConsole('error', 'Failed to start backend:', error)
    createWindow(`data:text/html;charset=utf-8,${encodeURIComponent(`
      <html>
        <body style="font-family:Segoe UI,sans-serif;background:#09111b;color:#f3f7ff;padding:32px;">
          <h2>Chaco backend failed to start</h2>
          <pre style="white-space:pre-wrap;background:#101826;padding:16px;border-radius:12px;">${String(error?.stack || error)}</pre>
        </body>
      </html>
    `)}`)
  }
})

app.on('window-all-closed', () => {
  logMain('window-all-closed')
  if (suppressWindowAllClosedQuit) {
    logMain('window-all-closed-suppressed')
    return
  }
  if (process.platform !== 'darwin') {
    quitRequested = true
    app.quit()
  }
})

app.on('activate', () => {
  logMain('app-activate')
  if (BrowserWindow.getAllWindows().length === 0) {
    createWindow(currentStartUrl)
  } else if (mainWindow) {
    showAndFocusWindow({ promote: true })
  }
})

app.on('will-quit', () => {
  quitRequested = true
  logMain('will-quit')
  stopIntegratedWorkerPanel()
  globalShortcut.unregisterAll()
  stopBackend()
  flushPendingLogsSync()
  flushMainLogSync()
})

app.on('before-quit', () => {
  quitRequested = true
  desktopPets.stop()
  logMain('before-quit')
})

app.on('quit', (_event, exitCode) => {
  logMain('quit', { exitCode })
  flushMainLogSync()
})
