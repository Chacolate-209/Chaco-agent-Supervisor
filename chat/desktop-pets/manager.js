const path = require('path')
const { BrowserWindow, Menu, net, screen } = require('electron')

const REFRESH_MS = 2500
const HIDE_MS = 5 * 60 * 1000
const IDENTIFIER = /^[\w.:-]{1,180}$/
const attentionKinds = new Set(['input', 'decision', 'failed'])

function loadPets(origin, session, conversationId) {
  const url = new URL('/api/agent/conversations/' + encodeURIComponent(conversationId) + '/desktop-pets', origin)
  return new Promise((resolve, reject) => {
    const request = net.request({ url: url.href, session, useSessionCookies: true, redirect: 'error' })
    const timer = setTimeout(() => {
      request.abort()
      reject(new Error('Desktop pets request timed out'))
    }, 5000)
    const fail = (error) => {
      clearTimeout(timer)
      reject(error)
    }
    request.on('error', fail)
    request.on('response', (response) => {
      const chunks = []
      response.on('error', fail)
      response.on('data', (chunk) => chunks.push(chunk))
      response.on('end', () => {
        clearTimeout(timer)
        try {
          if (response.statusCode !== 200) throw new Error('Desktop pets request failed')
          resolve(JSON.parse(Buffer.concat(chunks).toString('utf8')))
        } catch (error) {
          reject(error)
        }
      })
    })
    request.end()
  })
}

function createDesktopPetManager({ getMainWindow, getOrigin, onOpen, onError, readMuted = () => false, saveMuted = () => {} }) {
  const conversations = new Map()
  const windows = new Map()
  const positions = new Map()
  let timer = null
  let renderedPets = new Map()
  let muted

  function closeWindow(id) {
    const entry = windows.get(id)
    windows.delete(id)
    if (entry && !entry.window.isDestroyed()) entry.window.destroy()
  }

  function syncWindows() {
    if (!conversations.size && !windows.size) return
    const displays = screen.getAllDisplays()
    const displayIds = new Set(displays.map(({ id }) => id))
    const main = getMainWindow()
    const fallback = main && !main.isDestroyed()
      ? screen.getDisplayMatching(main.getBounds()).id
      : screen.getPrimaryDisplay().id
    const petsByDisplay = new Map()
    renderedPets = new Map()
    for (const [conversationId, state] of conversations) {
      for (const pet of state.pets) {
        const key = JSON.stringify([conversationId, pet.provider])
        let position = positions.get(key)
        if (!position || !displayIds.has(position.displayId)) {
          position = { displayId: fallback, hiddenUntil: position?.hiddenUntil }
          positions.set(key, position)
        }
        const notice = state.attention.get(pet.provider)
        const attention = notice && !state.dismissed.has(notice.id) ? notice : null
        const row = { ...pet, conversationId, key, attention, hidden: position.hiddenUntil > Date.now() }
        renderedPets.set(key, row)
        if (!petsByDisplay.has(position.displayId)) petsByDisplay.set(position.displayId, [])
        petsByDisplay.get(position.displayId).push({ ...row, x: position.x, dropTop: position.dropTop, drift: position.drift })
      }
    }
    for (const key of positions.keys()) {
      if (!renderedPets.has(key)) positions.delete(key)
    }
    for (const id of windows.keys()) {
      if (!petsByDisplay.has(id)) closeWindow(id)
    }
    for (const display of displays) {
      const pets = petsByDisplay.get(display.id)
      if (!pets) continue
      const bounds = display.workArea
      const entry = windows.get(display.id) || createWindow(display.id, bounds)
      entry.pets = pets
      if (JSON.stringify(bounds) !== entry.bounds) {
        entry.window.setBounds(bounds)
        entry.bounds = JSON.stringify(bounds)
      }
      const signature = JSON.stringify(pets)
      if (entry.ready && entry.signature !== signature) {
        entry.window.webContents.send('desktop-pets:render', pets)
        entry.signature = signature
      }
      if (entry.ready) {
        for (const pet of pets) {
          if (pet.hidden) continue
          const state = conversations.get(pet.conversationId)
          const attention = pet.attention
          if (attention && attention.timestamp >= state.enabledAt && !state.announced.has(attention.id)) {
            state.announced.add(attention.id)
            entry.window.webContents.send('desktop-pets:attention')
          }
          const notices = state.pending.filter((notice) => notice.provider === pet.provider)
          if (!notices.length) continue
          state.pending = state.pending.filter((notice) => notice.provider !== pet.provider)
          entry.window.webContents.send('desktop-pets:completions', pet.key, notices)
        }
        for (const conversationId of new Set(pets.map(pet => pet.conversationId))) {
          const state = conversations.get(conversationId)
          const notice = state.celebration
          if (!notice || notice.timestamp < Date.now() / 1000 - 20 || entry.celebrated.has(notice.id)) continue
          const keys = pets.filter(pet =>
            !pet.hidden && pet.conversationId === conversationId && notice.providers.includes(pet.provider)
          ).map(pet => pet.key)
          if (!keys.length) continue
          entry.celebrated.set(notice.id, notice.timestamp)
          entry.window.webContents.send('desktop-pets:celebrate', keys)
        }
        for (const [noticeId, timestamp] of entry.celebrated) {
          if (timestamp < Date.now() / 1000 - 60) entry.celebrated.delete(noticeId)
        }
      }
    }
  }

  function createWindow(displayId, bounds) {
    const window = new BrowserWindow({
      ...bounds, show: false, frame: false, transparent: true, hasShadow: false,
      focusable: false, skipTaskbar: true, alwaysOnTop: true, resizable: false,
      fullscreenable: false, movable: false,
      webPreferences: {
        preload: path.join(__dirname, 'preload.js'),
        sandbox: true, contextIsolation: true, nodeIntegration: false,
        autoplayPolicy: 'no-user-gesture-required'
      }
    })
    const entry = { window, bounds: JSON.stringify(bounds), ready: false, pets: [], celebrated: new Map() }
    windows.set(displayId, entry)
    muted ??= readMuted()
    window.webContents.setAudioMuted(muted)
    window.setIgnoreMouseEvents(true)
    window.webContents.setWindowOpenHandler(() => ({ action: 'deny' }))
    window.webContents.on('will-navigate', (event) => event.preventDefault())
    window.on('closed', () => {
      if (windows.get(displayId) === entry) windows.delete(displayId)
    })
    window.webContents.on('render-process-gone', () => closeWindow(displayId))
    window.loadFile(path.join(__dirname, 'index.html')).then(() => {
      if (window.isDestroyed()) return
      entry.ready = true
      syncWindows()
    }).catch((error) => {
      if (windows.get(displayId) !== entry) return
      closeWindow(displayId)
      onError(error)
    })
    return entry
  }

  function senderEntry(event) {
    for (const [id, entry] of windows) {
      const contents = entry.window.webContents
      if (event.sender === contents && event.senderFrame === contents.mainFrame) return [id, entry]
    }
    return []
  }

  function updateHitRegions(event, rectangles) {
    const [, entry] = senderEntry(event)
    if (!entry || !Array.isArray(rectangles) || rectangles.length > entry.pets.length * 3) return
    const { width, height } = entry.window.getBounds()
    const valid = rectangles.filter((rect) => rect && ['x', 'y', 'width', 'height'].every((field) => Number.isInteger(rect[field]))
      && rect.x >= 0 && rect.y >= 0 && rect.width > 0 && rect.height > 0
      && rect.x + rect.width <= width && rect.y + rect.height <= height)
    if (!valid.length) {
      entry.window.setIgnoreMouseEvents(true)
      entry.mouseEnabled = false
      entry.window.hide()
      return
    }
    // A shaped Windows window passes clicks in the gaps through to apps below.
    entry.window.setShape(valid)
    if (!entry.mouseEnabled) {
      entry.window.setIgnoreMouseEvents(false)
      entry.mouseEnabled = true
    }
    if (!entry.window.isVisible()) entry.window.showInactive()
  }

  function open(event, key, noticeId) {
    const [, entry] = senderEntry(event)
    const pet = renderedPets.get(key)
    if (!pet || pet.hidden || !entry?.pets.some((row) => row.key === key)) return
    if (noticeId === undefined) {
      onOpen(pet)
      return
    }
    if (pet.attention?.id !== noticeId) return
    conversations.get(pet.conversationId).dismissed.add(noticeId)
    onOpen({ ...pet.attention, conversationId: pet.conversationId, fromAttention: true })
    syncWindows()
  }

  function showMenu(event, key) {
    const [, entry] = senderEntry(event)
    const pet = renderedPets.get(key)
    if (!pet || pet.hidden || !entry?.pets.some((row) => row.key === key)) return
    const isCurrent = () => !entry.window.isDestroyed() && entry.pets.some(row => row.key === key && !row.hidden)
    const items = [
      { label: '打开终端', click: () => { if (isCurrent()) onOpen(renderedPets.get(key)) } },
      { label: '回角落', click: () => { if (isCurrent()) entry.window.webContents.send('desktop-pets:park', key) } },
      { label: '隐藏 5 分钟', click: () => {
        if (!isCurrent()) return
        positions.get(key).hiddenUntil = Date.now() + HIDE_MS
        syncWindows()
      } },
      { type: 'separator' },
      { label: '静音（所有桌宠）', type: 'checkbox', checked: muted, click: ({ checked }) => {
        muted = checked
        for (const { window } of windows.values()) {
          if (!window.isDestroyed()) window.webContents.setAudioMuted(muted)
        }
        saveMuted(muted)
      } }
    ]
    Menu.buildFromTemplate(items).popup({ window: entry.window })
  }

  function move(event, key, localCenter, cursorOffsetY, drift = 0) {
    const [id, entry] = senderEntry(event)
    if (!entry?.pets.some((row) => row.key === key)
      || ![localCenter, cursorOffsetY, drift].every(Number.isFinite)) return
    const cursor = screen.getCursorScreenPoint()
    const display = screen.getDisplayNearestPoint(cursor)
    if (display.id === id) {
      positions.set(key, { displayId: id, x: localCenter })
      return
    }
    positions.set(key, {
      displayId: display.id,
      x: cursor.x - display.workArea.x,
      dropTop: cursor.y - display.workArea.y - cursorOffsetY,
      drift: Math.max(-150, Math.min(150, drift))
    })
    syncWindows()
  }

  async function refresh() {
    const main = getMainWindow()
    if (!main || main.isDestroyed()) return
    const origin = getOrigin()
    const session = main.webContents.session
    await Promise.allSettled([...conversations].map(async ([id, state]) => {
      if (state.loading) return
      state.loading = true
      try {
        const { pets, completions, celebration, attention } = await loadPets(origin, session, id)
        if (conversations.get(id) !== state || getMainWindow() !== main) return
        if (Array.isArray(pets)) state.pets = pets.filter((pet) =>
          typeof pet?.provider === 'string' && IDENTIFIER.test(pet.provider)
          && typeof pet.slot === 'string' && IDENTIFIER.test(pet.slot))
        if (Array.isArray(attention)) {
          state.attention = new Map(attention.filter(notice => notice && attentionKinds.has(notice.kind)
            && typeof notice.provider === 'string' && IDENTIFIER.test(notice.provider)
            && typeof notice.slot === 'string' && IDENTIFIER.test(notice.slot)
            && Number.isFinite(notice.timestamp)).map(notice => [notice.provider, {
            ...notice, id: JSON.stringify([notice.slot, notice.runId || notice.taskId || notice.timestamp, notice.kind])
          }]))
        }
        if (celebration?.id && Array.isArray(celebration.providers)
          && Number.isFinite(celebration.timestamp) && celebration.timestamp >= state.enabledAt) {
          state.celebration = celebration
        }
        if (Array.isArray(completions)) {
          for (const [runId, timestamp] of state.seen) {
            if (timestamp < Date.now() / 1000 - 60) state.seen.delete(runId)
          }
          for (const notice of completions) {
            if (!notice?.id || typeof notice.text !== 'string' || !Number.isFinite(notice.timestamp)
              || notice.timestamp < state.enabledAt || state.seen.has(notice.id)) continue
            state.seen.set(notice.id, notice.timestamp)
            state.pending.push(notice)
          }
          state.pending = state.pending.filter((notice) => notice.timestamp >= Date.now() / 1000 - 60)
          state.pending.sort((a, b) => a.timestamp - b.timestamp)
        }
      } catch {
        // Keep the previous snapshot through a transient backend restart.
      } finally {
        state.loading = false
      }
    }))
    if (getMainWindow() === main && conversations.size) syncWindows()
  }

  function setConversations(ids) {
    const next = new Set(Array.isArray(ids) ? ids.filter((id) => typeof id === 'string' && IDENTIFIER.test(id)) : [])
    for (const id of conversations.keys()) {
      if (!next.has(id)) conversations.delete(id)
    }
    for (const id of next) {
      if (!conversations.has(id)) {
        conversations.set(id, {
          pets: [], loading: false, enabledAt: Date.now() / 1000, seen: new Map(), pending: [],
          attention: new Map(), announced: new Set(), dismissed: new Set()
        })
      }
    }
    syncWindows()
    if (conversations.size) {
      if (!timer) timer = setInterval(refresh, REFRESH_MS)
      void refresh()
    } else {
      clearInterval(timer)
      timer = null
    }
  }

  function stop() {
    clearInterval(timer)
    timer = null
    conversations.clear()
    renderedPets.clear()
    positions.clear()
    for (const id of windows.keys()) closeWindow(id)
  }

  return { setConversations, syncWindows, stop, updateHitRegions, open, move, showMenu }
}

module.exports = { createDesktopPetManager }
