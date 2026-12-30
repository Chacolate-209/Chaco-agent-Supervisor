const assert = require('node:assert/strict')
const http = require('node:http')
const { setTimeout: delay } = require('node:timers/promises')
const { app, BrowserWindow, ipcMain, Menu, screen } = require('electron')
const { createDesktopPetManager } = require('../desktop-pets/manager')

const replies = {
  'test-a': [
    { provider: 'codex', slot: 'cli.codex.test-a', label: 'Codex', status: 'running' },
    { provider: 'deepseek_harness', slot: 'consultant.deepseek_harness', label: '深度求索', status: 'active' }
  ],
  'test-b': [
    { provider: 'codex', slot: 'cli.codex.test-b', label: 'Codex', status: 'completed' }
  ]
}
let completions = [{ id: 'old-run', provider: 'codex', timestamp: Date.now() / 1000 - 10, text: '旧任务。' }]
let celebration
let attention = []

async function waitFor(check) {
  for (let i = 0; i < 100; i += 1) {
    const value = await check()
    if (value) return value
    await delay(50)
  }
  throw new Error('Desktop pets failed to reach the expected state')
}

app.whenReady().then(async () => {
  const server = http.createServer((req, res) => {
    const conversationId = req.url.split('/').at(-2)
    res.setHeader('Content-Type', 'application/json')
    res.end(JSON.stringify({
      pets: replies[conversationId] || [],
      completions: conversationId === 'test-a' ? completions : [],
      attention: conversationId === 'test-a' ? attention : [],
      celebration: conversationId === 'test-a' ? celebration : undefined
    }))
  })
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve))
  const main = new BrowserWindow({ show: false })
  let clicked
  let savedMuted
  let petMenu
  let reportedRegions = []
  const manager = createDesktopPetManager({
    getMainWindow: () => main,
    getOrigin: () => 'http://127.0.0.1:' + server.address().port,
    onOpen: (pet) => { clicked = pet },
    saveMuted: (muted) => { savedMuted = muted },
    onError: (error) => console.error(error)
  })
  ipcMain.on('desktop-pets:hit-regions', (event, regions) => {
    manager.updateHitRegions(event, regions)
    reportedRegions = regions
  })
  ipcMain.on('desktop-pets:open', manager.open)
  ipcMain.on('desktop-pets:move', manager.move)
  ipcMain.on('desktop-pets:menu', manager.showMenu)
  const popup = Menu.prototype.popup
  Menu.prototype.popup = function () { petMenu = this }
  try {
    manager.setConversations(['test-a', 'test-b'])
    const overlay = await waitFor(() => BrowserWindow.getAllWindows().find((win) => win !== main && win.isVisible()))
    const bounds = overlay.getBounds()
    const area = screen.getDisplayMatching(bounds).workArea
    assert(Math.abs(bounds.y + bounds.height - area.y - area.height) <= 4,
      JSON.stringify({ bounds, area }))
    assert(Math.abs(bounds.y - area.y) <= 4, JSON.stringify({ bounds, area }))
    assert.equal(await overlay.webContents.executeJavaScript('document.querySelectorAll(".pet").length'), 3)
    assert.match(await overlay.webContents.executeJavaScript('document.body.innerText'), /深度求索/)
    assert.equal(reportedRegions.length, 3)
    assert.equal(await overlay.webContents.executeJavaScript('document.querySelectorAll(".pet-result:not([hidden])").length'), 0)
    await waitFor(() => overlay.webContents.executeJavaScript('document.getAnimations().some(animation => animation.effect?.getKeyframes().some(frame => frame.transform?.includes("translateY(-")))'))
    await waitFor(() => overlay.webContents.executeJavaScript('!document.querySelector(".pet").getAnimations().length && !document.querySelectorAll(".pet")[2].getAnimations().length'))

    overlay.webContents.debugger.attach('1.3')
    const sendMouse = (type, x, y, buttons) => overlay.webContents.debugger.sendCommand(
      'Input.dispatchMouseEvent', { type, x, y, button: 'left', buttons, clickCount: 1 }
    )
    const third = reportedRegions[2]
    await sendMouse('mousePressed', third.x + 30, third.y + 22, 1)
    await sendMouse('mouseReleased', third.x + 30, third.y + 22, 0)
    await waitFor(() => clicked)
    assert.equal(clicked.conversationId, 'test-b')
    assert.equal(clicked.slot, 'cli.codex.test-b')

    const head = reportedRegions[0]
    await sendMouse('mouseMoved', head.x + 24, head.y + 19, 0)
    await sendMouse('mouseMoved', head.x + 49, head.y + 19, 0)
    await sendMouse('mouseMoved', head.x + 24, head.y + 19, 0)
    await sendMouse('mouseMoved', head.x + 49, head.y + 19, 0)
    await waitFor(() => overlay.webContents.executeJavaScript('document.querySelector(".pet").dataset.pose === "pat"'))
    assert.equal(clicked.slot, 'cli.codex.test-b')

    const initial = await overlay.webContents.executeJavaScript('document.querySelector(".pet").style.left')
    await waitFor(async () => await overlay.webContents.executeJavaScript('document.querySelector(".pet").style.left') !== initial)

    const beforeDrag = reportedRegions[0]
    const x = beforeDrag.x + 30
    const y = beforeDrag.y + 22
    const raisedY = Math.round(y / 5)
    clicked = null
    await sendMouse('mousePressed', x, y, 1)
    await sendMouse('mouseMoved', x - 20, raisedY, 1)
    await waitFor(() => reportedRegions[0].y < raisedY)
    await sendMouse('mouseMoved', x - 110, raisedY, 1)
    await waitFor(() => reportedRegions[0].x < beforeDrag.x - 80)
    assert.equal(reportedRegions.length, 3)
    assert(reportedRegions.every((region) => region.height < 100 && region.width < 100))
    await sendMouse('mouseReleased', x - 110, raisedY, 0)
    await waitFor(() => overlay.webContents.executeJavaScript(`{
      const firstThrow = pets.values().next().value
      firstThrow.flight?.vx < -400 && firstThrow.element.dataset.frame === 'land'
    }`))
    await waitFor(() => reportedRegions[0].y >= beforeDrag.y - 4)
    assert.equal(clicked, null)
    overlay.webContents.debugger.detach()

    const collision = await overlay.webContents.executeJavaScript(`(() => {
      const [first, second, third] = pets.values()
      const floor = floorTop(first)
      const right = innerWidth - width
      const now = performance.now()
      for (const [index, pet] of [first, second, third].entries()) {
        pet.flight = null
        pet.x = 100 + index * 64
        pet.walking = false
      }
      throwPet(first, floor, 2000)
      for (let step = 0; step < 10; step += 1) {
        stepFlights([first, second, third], floor, right, flightStep, now)
      }
      draw()
      const cascade = [first, second, third].map(pet => ({
        vx: pet.flight?.vx, top: pet.flight?.top, frame: pet.element.dataset.frame
      }))
      first.x = right - 1
      first.flight.top = 1
      first.flight.vx = 1800
      first.flight.vy = -1700
      stepFlights([first], floor, right, flightStep, now)
      const rebounds = first.flight.vx < 0 && first.flight.vy > 0 && first.x === right && first.flight.top === 0
      stepFlights([first, second, third], floor, right, flightStep, now + 5300)
      const settled = [first, second, third].every(pet => !pet.flight)
      return { cascade, rebounds, settled, floor }
    })()`)
    assert(collision.cascade.every(pet => pet.frame === 'land' && pet.top < collision.floor))
    assert(collision.cascade[2].vx > 500, JSON.stringify(collision))
    assert(collision.rebounds && collision.settled)

    manager.setConversations(['test-a'])
    await waitFor(async () => await overlay.webContents.executeJavaScript('document.querySelectorAll(".pet").length') === 2)
    await overlay.webContents.executeJavaScript(`
      window.petSoundsPlayed = []
      const originalPlay = HTMLMediaElement.prototype.play
      HTMLMediaElement.prototype.play = function () {
        window.petSoundsPlayed.push(this.src.split('/').at(-1))
        const playback = originalPlay.call(this)
        playback.then(() => { window.petAudioStarted = true }, () => {})
        return playback
      }
      void 0
    `)
    replies['test-a'][0] = { ...replies['test-a'][0], taskId: 'new-task', status: 'completed' }
    completions = [
      { id: 'run-1', provider: 'codex', timestamp: Date.now() / 1000, text: '交付好了。' },
      { id: 'run-2', provider: 'deepseek_harness', timestamp: Date.now() / 1000, text: '资料查好了。' }
    ]
    celebration = { id: 'team-finished', providers: ['codex', 'deepseek_harness'], timestamp: Date.now() / 1000 }
    manager.setConversations(['test-a'])
    await waitFor(() => overlay.webContents.executeJavaScript(
      'document.querySelector(".pet-result:not([hidden])")?.textContent === "交付好了。"'
    ))
    assert(await overlay.webContents.executeJavaScript('window.petSoundsPlayed.includes("blip.wav")'))
    await waitFor(() => overlay.webContents.executeJavaScript('document.querySelectorAll(\'[data-pose="celebrate"]\').length === 2'))
    await waitFor(() => overlay.webContents.executeJavaScript('Boolean(window.petAudioStarted)'))
    await waitFor(() => overlay.webContents.executeJavaScript(
      'document.querySelector(".pet-result:not([hidden])")?.textContent === "资料查好了。"'
    ))
    assert(await overlay.webContents.executeJavaScript('window.petSoundsPlayed.includes("land.wav")'))
    await waitFor(() => overlay.webContents.executeJavaScript('!document.querySelector(".pet-result:not([hidden])")'))
    manager.setConversations(['test-a'])
    await delay(300)
    assert.equal(await overlay.webContents.executeJavaScript('document.querySelectorAll(".pet-result:not([hidden])").length'), 0)
    assert.equal(await overlay.webContents.executeJavaScript('document.querySelectorAll(\'[data-pose="celebrate"]\').length'), 0)
    await overlay.webContents.executeJavaScript(`
      {
        const [first, second] = pets.values()
        const now = performance.now()
        first.x = 50
        second.x = 130
        first.direction = 1
        first.walking = true
        first.until = second.until = now + 1300
        first.nextGreeting = second.nextGreeting = 0
        wakePet(first, now)
        wakePet(second, now)
      }
    `)
    await waitFor(() => overlay.webContents.executeJavaScript(
      'document.querySelectorAll(\'[data-pose="greet"]\').length === 2'
    ))
    await overlay.webContents.executeJavaScript(`
      {
        const first = pets.values().next().value
        first.lastActive = performance.now() - idleBeforeRest - 100
        first.x = innerWidth - width - 68
      }
    `)
    await waitFor(() => overlay.webContents.executeJavaScript('document.querySelector(".pet").dataset.pose === "rest"'))
    assert(await overlay.webContents.executeJavaScript('pets.values().next().value.x >= innerWidth - width - 10'))
    replies['test-a'][0] = { ...replies['test-a'][0], taskId: 'wake-task', status: 'running' }
    manager.setConversations(['test-a'])
    await waitFor(() => overlay.webContents.executeJavaScript(`
      document.querySelector('.pet').dataset.running === 'true' &&
      document.querySelector('.pet').dataset.pose !== 'rest'
    `))

    // Exercise the packaged artwork through the real file:// renderer and CSP.
    replies['test-a'].push(
      { provider: 'claude', slot: 'cli.claude.test-a', label: 'Claude' },
      { provider: 'antigravity', slot: 'cli.antigravity.test-a', label: 'Antigravity' },
      { provider: 'qwen', slot: 'cli.qwen.test-a', label: 'Qwen Code' },
      { provider: 'grok', slot: 'cli.grok.test-a', label: 'Grok' },
      { provider: 'opencode', slot: 'cli.opencode.test-a', label: 'OpenCode' },
      { provider: 'hermes', slot: 'cli.hermes.test-a', label: 'Hermes' }
    )
    manager.setConversations(['test-a'])
    await waitFor(() => overlay.webContents.executeJavaScript(
      'document.querySelectorAll("[data-has-mascot=true]").length === 7 && document.querySelectorAll(".mascot--blinking").length === 2'
    ))
    const art = await overlay.webContents.executeJavaScript(`Object.fromEntries(
      [...document.querySelectorAll('.pet')].map(pet => [
        pet.dataset.provider, pet.querySelector('.mascot img')?.getAttribute('src') || null
      ])
    )`)
    assert.deepEqual(art, {
      codex: 'art/gpt.png',
      deepseek_harness: 'art/deepseek.png',
      claude: 'art/claude.png',
      antigravity: 'art/gemini.png',
      qwen: 'art/qwen.png',
      grok: 'art/grok.png',
      opencode: 'art/opencode.png',
      hermes: null
    })
    assert.equal(await overlay.webContents.executeJavaScript(
      'getComputedStyle(document.querySelector(\'[data-provider="hermes"] .robot\')).display'
    ), 'block')
    await waitFor(() => overlay.webContents.executeJavaScript('document.querySelectorAll(".mascot-motion").length === 7'))
    await waitFor(() => overlay.webContents.executeJavaScript('Array.from(pets.values()).every(pet => !pet.fall)'))
    const motion = await overlay.webContents.executeJavaScript(`
      Array.from(pets.values()).filter(pet => pet.motion).map(pet => {
        const now = performance.now()
        wakePet(pet, now)
        pet.reaction = null
        pet.walking = true
        pet.walkStarted = now
        const steps = Array.from({ length: 4 }, (_, index) => {
          updateMascotFrame(pet, now + index * stepFrameMs)
          return [pet.element.dataset.frame, pet.motion.style.backgroundPosition]
        })

        pet.press = { dragged: true }
        draw()
        const held = pet.element.dataset.frame
        const spriteVisible = getComputedStyle(pet.motion).display === 'block'
        const idleHidden = getComputedStyle(pet.element.querySelector('.mascot img')).display === 'none'
        pet.press = null

        dropPet(pet, { fromTop: floorTop(pet) - 300 })
        const fall = pet.fall
        fall.pause()
        const duration = fall.effect.getTiming().duration
        const falling = [.20, .52, .70, .85].map(progress => {
          fall.currentTime = duration * progress
          draw()
          return pet.element.dataset.frame
        })
        fall.cancel()
        pet.fall = null
        clearTimeout(pet.landingSound)
        pet.resting = true
        draw()
        const rest = pet.element.dataset.frame
        wakePet(pet)
        draw()
        const idleVisible = getComputedStyle(pet.element.querySelector('.mascot img')).display === 'block'
        return {
          provider: pet.element.dataset.provider,
          atlas: /([^/]+)"\\)$/.exec(pet.motion.style.backgroundImage)?.[1],
          steps, held, spriteVisible, idleHidden, falling, rest, idleVisible
        }
      })
    `)
    assert.deepEqual(Object.fromEntries(motion.map(({ provider, atlas }) => [provider, atlas])), {
      codex: 'gpt-motion.webp',
      deepseek_harness: 'deepseek-motion.webp',
      claude: 'claude-motion.webp',
      antigravity: 'gemini-motion.webp',
      qwen: 'qwen-motion.webp',
      grok: 'grok-motion.webp',
      opencode: 'opencode-motion.webp'
    })
    for (const sprite of motion) {
      assert.deepEqual(sprite.steps.map(([name]) => name), ['walk-1', 'walk-2', 'walk-3', 'walk-4'])
      assert.equal(new Set(sprite.steps.map(([, position]) => position)).size, 4)
      assert.equal(sprite.held, 'held')
      assert(sprite.spriteVisible && sprite.idleHidden)
      assert.deepEqual(sprite.falling, ['air', 'land', 'air', 'land'])
      assert.equal(sprite.rest, 'rest')
      assert(sprite.idleVisible)
    }
    await waitFor(() => overlay.webContents.executeJavaScript('document.querySelectorAll(".mascot-gesture").length === 7'))
    assert.equal(await overlay.webContents.executeJavaScript(`
      [...pets.values()].filter(pet => pet.mascot).filter(pet => {
        pet.reaction = null
        pet.walking = false
        pet.resting = pet.mascot === 'deepseek'
        pet.nextGesture = 0
        updateIdleGesture(pet, performance.now())
        draw()
        return getComputedStyle(pet.element.querySelector('.mascot-gesture')).display === 'block'
      }).length
    `), 7)

    // The consultation badge still opens its run when the same CLI is executing another task.
    clicked = null
    attention = [{
      provider: 'codex', label: 'Codex', slot: 'consultant.codex', mode: 'consult',
      runId: 'consult-test', status: 'needs_user_input', kind: 'input', timestamp: Date.now() / 1000
    }]
    const attentionBlips = () => overlay.webContents.executeJavaScript('window.petSoundsPlayed.filter(name => name === "blip.wav").length')
    const beforeAttention = await attentionBlips()
    manager.setConversations(['test-a'])
    await waitFor(() => overlay.webContents.executeJavaScript('document.querySelector(".pet-attention:not([hidden])")?.textContent === "?"'))
    await waitFor(async () => await attentionBlips() === beforeAttention + 1)
    manager.setConversations(['test-a'])
    await delay(250)
    assert.equal(await attentionBlips(), beforeAttention + 1)
    const badge = await overlay.webContents.executeJavaScript(`
      document.querySelector('.pet-attention:not([hidden])').getBoundingClientRect().toJSON()
    `)
    overlay.webContents.debugger.attach('1.3')
    await sendMouse('mousePressed', Math.round(badge.x + 10), Math.round(badge.y + 10), 1)
    await sendMouse('mouseReleased', Math.round(badge.x + 10), Math.round(badge.y + 10), 0)
    await waitFor(() => clicked)
    overlay.webContents.debugger.detach()
    assert.equal(clicked.slot, 'consultant.codex')
    assert.equal(clicked.runId, 'consult-test')
    assert(clicked.fromAttention)
    await waitFor(() => overlay.webContents.executeJavaScript('!document.querySelector(".pet-attention:not([hidden])")'))

    await overlay.webContents.executeJavaScript('document.querySelector(".pet").dispatchEvent(new MouseEvent("contextmenu", { cancelable: true }))')
    await waitFor(() => petMenu)
    const muteItem = petMenu.items.find(item => item.type === 'checkbox')
    muteItem.click()
    assert(savedMuted && overlay.webContents.isAudioMuted())
    const parkItem = petMenu.items.find(item => item.label === '回角落')
    parkItem.click()
    await waitFor(() => overlay.webContents.executeJavaScript('pets.values().next().value.parked'))
    const hideItem = petMenu.items.find(item => item.label.startsWith('隐藏'))
    hideItem.click()
    await waitFor(() => overlay.webContents.executeJavaScript('document.querySelector(".pet").hidden'))
    attention = []
    manager.setConversations([])
    assert(overlay.isDestroyed())
    console.log('Desktop pets smoke test passed')
  } finally {
    Menu.prototype.popup = popup
    manager.stop()
    main.destroy()
    server.close()
  }
}).then(() => app.exit(0), (error) => {
  console.error(error)
  app.exit(1)
})
