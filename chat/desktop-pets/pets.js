const pets = new Map()
const width = 76
const mascotByProvider = new Map([
  ['codex', 'gpt'],
  ['claude', 'claude'],
  ['deepseek_harness', 'deepseek'],
  ['antigravity', 'gemini'],
  ['gemini', 'gemini'],
  ['qwen', 'qwen'],
  ['grok', 'grok'],
  ['opencode', 'opencode']
])
const blinkingMascots = new Set(['deepseek', 'claude'])
const walkingFrames = ['walk-1', 'walk-2', 'walk-3', 'walk-4']
const motionFrames = [...walkingFrames, 'held', 'air', 'land', 'rest']
const stepFrameMs = 105
const firstTouchdown = .50
const secondTouchdown = .83
const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)')
const runningStatuses = new Set(['running', 'starting', 'queued', 'continuing', 'recovering'])
const idleBeforeRest = 18000
const attentionLabels = { input: '需要输入', decision: '待决定', failed: '执行失败' }
const sounds = Object.fromEntries(Object.entries({ land: .65, grab: .58, blip: .48 }).map(([name, volume]) => {
  const sound = new Audio(`sounds/${name}.wav`)
  sound.volume = volume
  sound.preload = 'auto'
  return [name, sound]
}))
let previousTick = performance.now()
let lastBlip = 0
let lastLanding = 0
let speakingPet = null
const resultQueue = []
const celebrations = []

function wakePet(pet, now = performance.now()) {
  pet.lastActive = now
  pet.resting = false
  pet.returning = false
  pet.parked = false
  pet.gestureUntil = 0
  pet.nextGesture = now + 6500 + Math.random() * 7000
}

function react(pet, kind, duration = 750, now = performance.now()) {
  wakePet(pet, now)
  pet.walking = false
  pet.reaction = kind
  pet.reactionUntil = now + duration
  pet.until = pet.reactionUntil + 450
}

function canReact(pet) {
  return !pet.hidden && !pet.attentionId && !pet.press && !pet.fall && !pet.resultOpen && !pet.reaction
}

function playSound(name) {
  const now = performance.now()
  if (name === 'blip' && now - lastBlip < 105) return
  if (name === 'land' && now - lastLanding < 135) return
  if (name === 'blip') lastBlip = now
  if (name === 'land') lastLanding = now
  const sound = sounds[name]
  sound.currentTime = 0
  void sound.play().catch(() => {})
}

function clamp(x) {
  return Math.round(Math.max(0, Math.min(x, innerWidth - width)))
}

function floorTop(pet) {
  return Math.max(0, innerHeight - pet.element.offsetHeight - 4)
}

function dropPet(pet, { delay = 0, fromTop = 0, released = false, drift = 0 } = {}) {
  wakePet(pet)
  pet.reaction = null
  pet.fall?.cancel()
  clearTimeout(pet.landingSound)
  pet.walking = false
  const height = floorTop(pet) - Math.max(0, Math.min(fromTop, floorTop(pet)))
  pet.dragTop = null
  pet.element.style.top = ''
  const duration = Math.round(Math.min(940, 330 + height * .62))
  pet.until = performance.now() + delay + duration + 660
  if (reducedMotion.matches) {
    pet.landingSound = setTimeout(() => playSound('land'), delay)
    return
  }
  const bounce = Math.min(23, Math.max(8, height / 18))
  const startX = pet.x
  pet.x = clamp(startX + drift)
  const offsetX = startX - pet.x
  if (offsetX) pet.direction = offsetX > 0 ? -1 : 1
  const animation = pet.element.animate([
    {
      transform: `translateY(-${height}px) translateX(${offsetX}px) scale(${released ? '1' : '.86, 1.12'})`,
      easing: 'cubic-bezier(.55,.05,.93,.75)'
    },
    { transform: `translateY(0) translateX(${Math.round(offsetX * .18)}px) scale(1.2,.76)`, offset: firstTouchdown, easing: 'ease-out' },
    { transform: `translateY(-${bounce}px) scale(.94,1.07)`, offset: .69, easing: 'ease-in' },
    { transform: 'translateY(0) scale(1.08,.91)', offset: secondTouchdown, easing: 'ease-out' },
    { transform: 'translateY(-6px) scale(.99,1.03)', offset: .92 },
    { transform: 'translateY(0) translateX(0) scale(1)' }
  ], { duration, delay, fill: 'backwards' })
  pet.fall = animation
  pet.landingSound = setTimeout(() => playSound('land'), delay + duration * firstTouchdown)
  function updateFallingBounds() {
    if (pet.fall !== animation) return
    if (animation.playState === 'finished' || animation.playState === 'idle') pet.fall = null
    else requestAnimationFrame(updateFallingBounds)
    draw()
  }
  requestAnimationFrame(updateFallingBounds)
}

function showNextResult() {
  if (speakingPet || !resultQueue.length) return
  const { pet, notice } = resultQueue.shift()
  speakingPet = pet
  wakePet(pet)
  pet.walking = false
  const bubble = pet.bubble
  bubble.hidden = false
  pet.resultOpen = true
  const letters = Array.from(notice.text)
  const speed = letters.length > 64 ? 28 : 38
  let index = 0
  const reveal = () => {
    const letter = letters[index]
    bubble.textContent += letter
    if (index % 3 === 0 && /[\p{L}\p{N}]/u.test(letter)) playSound('blip')
    index += 1
    draw()
    if (index < letters.length) {
      pet.resultTimer = setTimeout(reveal, /[，。！？,.!?]/u.test(letter) ? speed * 2 : speed)
    } else {
      pet.resultTimer = setTimeout(() => {
        bubble.hidden = true
        pet.resultOpen = false
        pet.until = performance.now() + 650
        speakingPet = null
        showNextResult()
        draw()
      }, 4300)
    }
  }
  bubble.textContent = ''
  reveal()
}

function clearPetResult(pet) {
  clearTimeout(pet.resultTimer)
  pet.resultOpen = false
  pet.bubble.hidden = true
  for (let i = resultQueue.length - 1; i >= 0; i -= 1) {
    if (resultQueue[i].pet === pet) resultQueue.splice(i, 1)
  }
  if (speakingPet === pet) speakingPet = null
}

function addMascot(element, provider) {
  const mascot = mascotByProvider.get(provider)
  if (!mascot) return
  const sprite = document.createElement('span')
  sprite.className = 'mascot'
  sprite.setAttribute('aria-hidden', 'true')
  const idle = document.createElement('img')
  idle.alt = ''
  idle.draggable = false
  idle.addEventListener('load', () => { element.dataset.hasMascot = 'true' }, { once: true })
  idle.addEventListener('error', () => sprite.remove(), { once: true })
  idle.src = `art/${mascot}.png`
  sprite.append(idle)
  const gesture = document.createElement('img')
  gesture.className = 'mascot-gesture'
  gesture.alt = ''
  gesture.draggable = false
  gesture.src = `art/${mascot}-gesture.webp`
  void gesture.decode().then(() => {
    sprite.append(gesture)
    element.dataset.hasGesture = 'true'
  }, () => {})
  if (blinkingMascots.has(mascot)) {
    const blink = document.createElement('img')
    blink.className = 'mascot-blink'
    blink.alt = ''
    blink.draggable = false
    blink.addEventListener('load', () => sprite.classList.add('mascot--blinking'), { once: true })
    blink.addEventListener('error', () => blink.remove(), { once: true })
    blink.src = `art/${mascot}-blink.png`
    sprite.append(blink)
  }
  element.insertBefore(sprite, element.lastElementChild)
  const motion = document.createElement('span')
  motion.className = 'mascot-motion'
  const atlas = new Image()
  atlas.src = `art/${mascot}-motion.webp`
  void atlas.decode().then(() => {
    motion.style.backgroundImage = `url("${atlas.src}")`
    sprite.append(motion)
    draw()
  }, () => {})
  return motion
}

function updateMascotFrame(pet, now) {
  if (!pet.motion?.isConnected) return
  const walking = pet.walking && !pet.press && !pet.fall && !pet.reaction && !reducedMotion.matches
  pet.walkStarted = walking ? (pet.walkStarted ?? now) : null

  let frame
  if (pet.press?.dragged) {
    frame = 'held'
  } else if (pet.fall) {
    const progress = pet.fall.effect.getComputedTiming().progress ?? 0
    if ((progress >= firstTouchdown && progress < .62) || (progress >= secondTouchdown && progress < .90)) {
      frame = 'land'
    } else {
      frame = progress < .96 ? 'air' : undefined
    }
  } else if (pet.resting && !pet.press) {
    frame = 'rest'
  } else if (walking) {
    frame = walkingFrames[Math.floor((now - pet.walkStarted) / stepFrameMs) % walkingFrames.length]
  }

  const { dataset } = pet.element
  if (dataset.frame === frame) return
  if (frame) {
    const index = motionFrames.indexOf(frame)
    pet.motion.style.backgroundPosition = `${(index % 4) * 100 / 3}% ${index < 4 ? 0 : 100}%`
    dataset.frame = frame
  } else {
    delete dataset.frame
  }
}

function createPet(row, index) {
  const element = document.createElement('button')
  element.type = 'button'
  element.className = 'pet'
  element.tabIndex = -1
  element.innerHTML = '<span class="robot"><i class="antenna"></i><i class="head"></i><i class="eyes"></i><i class="foot"></i><i class="foot"></i></span><span class="label"></span>'
  const motion = addMascot(element, row.provider)
  const reaction = document.createElement('span')
  reaction.className = 'pet-reaction'
  reaction.setAttribute('aria-hidden', 'true')
  element.insertBefore(reaction, element.lastElementChild)
  const bubble = document.createElement('button')
  bubble.type = 'button'
  bubble.tabIndex = -1
  bubble.className = 'pet-result'
  bubble.hidden = true
  bubble.title = '打开 CLI 终端'
  bubble.addEventListener('click', () => window.desktopPets.open(row.key))
  const badge = document.createElement('button')
  badge.type = 'button'
  badge.tabIndex = -1
  badge.className = 'pet-attention'
  badge.hidden = true
  badge.addEventListener('click', () => window.desktopPets.open(row.key, pet.attentionId))
  document.body.append(element)
  document.body.append(bubble)
  document.body.append(badge)
  const pet = {
    element, bubble, badge, motion, reactionElement: reaction,
    mascot: mascotByProvider.get(row.provider),
    x: clamp(row.x == null ? innerWidth - (index + 1) * (width + 14) : row.x - width / 2),
    direction: -1, until: 0, walking: false, press: null, dragTop: null, resultOpen: false,
    lastActive: performance.now(), nextGreeting: 0, nextPat: 0, stroke: null
  }
  wakePet(pet)

  element.addEventListener('contextmenu', (event) => {
    event.preventDefault()
    window.desktopPets.showMenu(row.key)
  })

  element.addEventListener('pointerdown', (event) => {
    if (event.button !== 0 || pet.press) return
    element.setPointerCapture(event.pointerId)
    wakePet(pet)
    pet.reaction = null
    pet.stroke = null
    const bounds = element.getBoundingClientRect()
    const baseX = (bounds.left + bounds.right - width) / 2
    pet.press = {
      id: event.pointerId,
      x: event.screenX,
      y: event.screenY,
      offsetX: event.clientX - baseX,
      offsetY: event.clientY - bounds.top,
      samples: [],
      dragged: false
    }
    draw()
  })
  element.addEventListener('pointermove', (event) => {
    if (!pet.press) {
      const now = performance.now()
      const bounds = element.getBoundingClientRect()
      const head = event.clientY - bounds.top < 33 && Math.abs(event.clientX - bounds.left - bounds.width / 2) < 24
      if (event.pointerType !== 'mouse' || !canReact(pet) || !head || now < pet.nextPat) {
        pet.stroke = null
        return
      }
      const stroke = pet.stroke && now - pet.stroke.started < 1200
        ? pet.stroke
        : { x: event.clientX, distance: 0, direction: 0, reversals: 0, started: now }
      const dx = event.clientX - stroke.x
      if (Math.abs(dx) >= 3) {
        const direction = Math.sign(dx)
        if (stroke.direction && stroke.direction !== direction) stroke.reversals += 1
        stroke.distance += Math.abs(dx)
        stroke.direction = direction
        stroke.x = event.clientX
      }
      pet.stroke = stroke
      if (stroke.reversals >= 2 && stroke.distance >= 30) {
        pet.stroke = null
        pet.nextPat = now + 2600
        react(pet, 'pat')
        playSound('blip')
        draw()
      }
      return
    }
    if (pet.press.id !== event.pointerId) return
    if (!pet.press.dragged && Math.hypot(event.screenX - pet.press.x, event.screenY - pet.press.y) > 5) {
      pet.press.dragged = true
      pet.fall?.cancel()
      pet.fall = null
      clearTimeout(pet.landingSound)
      element.dataset.held = 'true'
      playSound('grab')
    }
    if (pet.press.dragged) {
      const now = performance.now()
      pet.press.samples = pet.press.samples.filter(sample => now - sample.time <= 110)
      pet.press.samples.push({ x: event.clientX, time: now })
      pet.x = clamp(event.clientX - pet.press.offsetX)
      pet.dragTop = Math.max(0, Math.min(floorTop(pet), event.clientY - pet.press.offsetY))
      draw()
    }
  })
  element.addEventListener('pointerleave', () => { pet.stroke = null })
  element.addEventListener('pointerup', (event) => {
    if (pet.press?.id !== event.pointerId) return
    const { dragged, offsetY, samples } = pet.press
    pet.press = null
    delete element.dataset.held
    pet.walking = false
    pet.until = performance.now() + 2000
    if (dragged) {
      const releaseX = pet.x
      const first = samples[0]
      const last = samples.at(-1)
      const drift = first && last !== first && performance.now() - last.time < 85
        ? Math.max(-150, Math.min(150, (last.x - first.x) / Math.max(16, last.time - first.time) * 115))
        : 0
      dropPet(pet, { fromTop: pet.dragTop, released: true, drift })
      window.desktopPets.move(row.key, pet.x + width / 2, offsetY, pet.x - releaseX)
    }
    else window.desktopPets.open(row.key)
    draw()
  })
  element.addEventListener('lostpointercapture', () => {
    const wasDragging = pet.press?.dragged
    pet.press = null
    delete element.dataset.held
    if (wasDragging) dropPet(pet, { fromTop: pet.dragTop, released: true })
    draw()
  })
  return pet
}

function addHitRegion(regions, bounds) {
  const x = Math.max(0, Math.floor(bounds.left))
  const y = Math.max(0, Math.floor(bounds.top))
  const right = Math.min(innerWidth, Math.ceil(bounds.right))
  const bottom = Math.min(innerHeight, Math.ceil(bounds.bottom))
  if (right > x && bottom > y) regions.push({ x, y, width: right - x, height: bottom - y })
}

let lastRegions = ''
function draw() {
  const regions = []
  const now = performance.now()
  for (const pet of pets.values()) {
    if (pet.hidden) continue
    const left = pet.x + 'px'
    const walking = String(pet.walking && !pet.press)
    const direction = pet.direction < 0 ? 'left' : 'right'
    if (pet.element.style.left !== left) pet.element.style.left = left
    if (pet.element.dataset.walking !== walking) pet.element.dataset.walking = walking
    if (pet.element.dataset.direction !== direction) pet.element.dataset.direction = direction
    const pose = pet.reaction || (pet.resting ? 'rest' : '')
    if (pet.element.dataset.pose !== pose) {
      pet.element.dataset.pose = pose
      pet.reactionElement.textContent = { pat: '♥', greet: '✧', celebrate: '✦', rest: 'ᶻ' }[pose] || ''
    }
    updateMascotFrame(pet, now)
    const gesture = now < pet.gestureUntil && !pet.press && !pet.fall && !pet.resultOpen && !pet.reaction &&
      (!pet.element.dataset.frame || (pet.mascot === 'deepseek' && pose === 'rest'))
    const activeGesture = gesture && !reducedMotion.matches ? pet.mascot : ''
    if (pet.element.dataset.gesture !== activeGesture) pet.element.dataset.gesture = activeGesture
    const top = pet.dragTop === null ? '' : pet.dragTop + 'px'
    if (pet.element.style.top !== top) pet.element.style.top = top
    const bounds = pet.element.getBoundingClientRect()
    addHitRegion(regions, pose === 'celebrate' || pose === 'greet'
      ? { left: bounds.left, top: bounds.top - 7, right: bounds.right, bottom: bounds.bottom }
      : bounds)
    if (pet.resultOpen) {
      pet.bubble.style.left = Math.max(6, Math.min(pet.x + width / 2 - 111, innerWidth - 228)) + 'px'
      const above = bounds.top - pet.bubble.offsetHeight - 10
      const bubbleTop = above >= 0 ? above : Math.min(bounds.bottom + 10, innerHeight - pet.bubble.offsetHeight)
      pet.bubble.style.top = Math.max(0, bubbleTop) + 'px'
      addHitRegion(regions, pet.bubble.getBoundingClientRect())
    }
    if (pet.attentionId) {
      const badgeX = Math.max(0, Math.min(innerWidth - pet.badge.offsetWidth, bounds.right - 17))
      pet.badge.style.left = `${badgeX}px`
      pet.badge.style.top = `${Math.max(0, bounds.top + 2)}px`
      addHitRegion(regions, pet.badge.getBoundingClientRect())
    }
  }
  const signature = JSON.stringify(regions)
  if (signature !== lastRegions) {
    window.desktopPets.hitRegions(regions)
    lastRegions = signature
  }
}

window.desktopPets.onRender((rows) => {
  const keys = new Set(rows.map(({ key }) => key))
  for (const [key, pet] of pets) {
    if (keys.has(key)) continue
    pet.fall?.cancel()
    clearTimeout(pet.landingSound)
    clearPetResult(pet)
    pet.element.remove()
    pet.bubble.remove()
    pet.badge.remove()
    pets.delete(key)
  }
  rows.forEach((row, index) => {
    const pet = pets.get(row.key) || createPet(row, index)
    pets.set(row.key, pet)
    if (Boolean(pet.hidden) !== Boolean(row.hidden)) {
      pet.hidden = row.hidden
      pet.element.hidden = row.hidden
      if (row.hidden) {
        pet.fall?.cancel()
        pet.fall = null
        pet.reaction = null
        clearTimeout(pet.landingSound)
        clearPetResult(pet)
      }
      wakePet(pet)
    }
    const running = runningStatuses.has(row.status)
    if (running !== pet.running) wakePet(pet)
    pet.running = running
    const target = JSON.stringify([row.slot, row.taskId || row.runId || ''])
    if (target !== pet.target) {
      if (!pet.press && !pet.hidden) {
        dropPet(pet, {
          delay: pet.target || row.dropTop != null ? 0 : Math.min(index * 80, 400),
          fromTop: pet.target ? 0 : row.dropTop ?? 0,
          released: !pet.target && row.dropTop != null,
          drift: pet.target ? 0 : row.drift ?? 0
        })
      }
      pet.target = target
    }
    const attentionId = row.attention?.id
    if (attentionId !== pet.attentionId) {
      pet.attentionId = attentionId
      if (attentionId) {
        wakePet(pet)
        pet.walking = false
        pet.badge.textContent = row.attention.kind === 'failed' ? '!' : '?'
        pet.badge.dataset.kind = row.attention.kind
        pet.badge.title = `${row.attention.label || row.label} · ${attentionLabels[row.attention.kind]} · 查看终端`
        pet.badge.setAttribute('aria-label', pet.badge.title)
      }
    }
    pet.badge.hidden = Boolean(pet.hidden) || !attentionId
    pet.element.dataset.provider = row.provider
    pet.element.dataset.running = String(running)
    pet.element.dataset.error = String(['failed', 'error', 'interrupted'].includes(row.status))
    pet.element.lastElementChild.textContent = row.label
    pet.element.setAttribute('aria-label', row.label + ' 终端')
  })
  showNextResult()
  draw()
})

window.desktopPets.onCompletions((key, notices) => {
  const pet = pets.get(key)
  if (!pet) return
  for (const notice of notices) {
    if (notice.text) resultQueue.push({ pet, notice })
  }
  showNextResult()
})

window.desktopPets.onCelebrate((keys) => {
  celebrations.push({ keys, expires: performance.now() + 20000 })
})

window.desktopPets.onAttention(() => playSound('blip'))

window.desktopPets.onPark((key) => {
  const pet = pets.get(key)
  if (pet && !pet.hidden) pet.returning = true
})

function updateParking(floorPets, distance) {
  const returning = floorPets.filter(pet => pet.returning || pet.parked)
  let edge = innerWidth - width - 8
  for (const pet of returning.reverse()) {
    if (pet.returning && canReact(pet)) {
      const goal = clamp(edge)
      const direction = Math.sign(goal - pet.x)
      const above = floorPets.find(other => other !== pet && other.x > pet.x)
      const below = floorPets.findLast(other => other !== pet && other.x < pet.x)
      const gap = direction > 0 ? (above?.x ?? Infinity) - pet.x : pet.x - (below?.x ?? -Infinity)
      // A walking pet can settle early when another pet is blocking the path.
      const travel = Math.min(Math.abs(goal - pet.x), Math.max(0, gap - width - 4))
      if (travel < 1 || reducedMotion.matches) {
        if (reducedMotion.matches) pet.x = clamp(pet.x + travel * direction)
        pet.returning = false
        pet.parked = pet.resting = true
        pet.walking = false
      } else {
        pet.direction = direction
        pet.walking = true
        pet.x = clamp(pet.x + Math.min(travel, Math.max(2, distance * 2.5)) * direction)
      }
    }
    edge = Math.min(pet.x, edge) - width - 6
  }
}

function updateIdleGesture(pet, now) {
  if (!pet.element.dataset.hasGesture || pet.walking || reducedMotion.matches || now < pet.nextGesture) return
  if ((pet.mascot === 'deepseek') !== pet.resting) return
  pet.gestureUntil = now + 850
  pet.nextGesture = now + 22000 + Math.random() * 13000
  pet.until = Math.max(pet.until, pet.gestureUntil + 200)
}

function updateCelebrations(now) {
  const next = celebrations[0]
  if (!next) return
  const members = next.keys.map(key => pets.get(key)).filter(pet => pet && !pet.hidden && !pet.attentionId)
  if (!members.length || now > next.expires) {
    celebrations.shift()
    return
  }
  if (members.some(pet => pet.running || pet.press || pet.fall || pet.reaction)) return
  celebrations.shift()
  const center = (Math.min(...members.map(pet => pet.x)) + Math.max(...members.map(pet => pet.x))) / 2
  for (const pet of members) {
    pet.direction = pet.x <= center ? 1 : -1
    react(pet, 'celebrate', 980, now)
    // Keep the hops local when another pet is already close by.
    let gap = Infinity
    for (const other of pets.values()) {
      const ahead = (other.x - pet.x) * pet.direction
      if (other !== pet && !other.hidden && ahead >= 0) gap = Math.min(gap, ahead)
    }
    const step = Math.min(Math.abs(center - pet.x), Math.max(0, gap - width - 8) / 2, 16)
    if (!reducedMotion.matches) pet.x = clamp(pet.x + step * pet.direction)
  }
  playSound('blip')
}

window.addEventListener('resize', () => {
  for (const pet of pets.values()) {
    pet.x = clamp(pet.x)
    if (pet.parked) {
      pet.parked = pet.resting = false
      pet.returning = true
    }
    if (pet.dragTop !== null) pet.dragTop = Math.min(pet.dragTop, floorTop(pet))
  }
  draw()
})

// Only the small hit regions and walking pets move. The rest of the window
// stays transparent and Windows routes clicks to the app underneath.
setInterval(() => {
  const now = performance.now()
  const distance = Math.min(2, (now - previousTick) * 0.03)
  previousTick = now
  updateCelebrations(now)
  const visiblePets = [...pets.values()].filter(pet => !pet.hidden)
  const floorPets = visiblePets.filter(pet => !pet.fall && !pet.press).sort((a, b) => a.x - b.x)
  for (const pet of visiblePets) {
    if (pet.reaction && now >= pet.reactionUntil) {
      if (pet.reaction === 'greet') pet.direction *= -1
      pet.reaction = null
    }
    if (!canReact(pet)) continue
    if (pet.parked) { updateIdleGesture(pet, now); continue }
    if (!pet.running && now - pet.lastActive >= idleBeforeRest) pet.returning = true
    if (pet.returning) continue
    if (!pet.running) updateIdleGesture(pet, now)
    if (now >= pet.until) {
      pet.walking = !pet.walking
      pet.until = now + 1400 + Math.random() * 2300
      if (pet.walking && Math.random() < 0.4) pet.direction *= -1
    }
    if (!pet.walking) continue
    const next = clamp(pet.x + distance * pet.direction)
    const neighbor = floorPets.find((other) => {
      if (other === pet) return false
      const gap = Math.abs(pet.x - other.x)
      const nextGap = Math.abs(next - other.x)
      return nextGap < width + 4 && nextGap < gap
    })
    if (neighbor && !pet.running && !neighbor.running && !neighbor.resting && !neighbor.returning && canReact(neighbor)
      && now >= pet.nextGreeting && now >= neighbor.nextGreeting && !celebrations.length) {
      pet.direction = neighbor.x >= pet.x ? 1 : -1
      neighbor.direction = -pet.direction
      pet.nextGreeting = neighbor.nextGreeting = now + 24000
      react(pet, 'greet', 800, now)
      react(neighbor, 'greet', 800, now)
    } else if (next === pet.x || neighbor) {
      pet.direction *= -1
      pet.walking = false
      pet.until = now + 750
    } else {
      pet.x = next
    }
  }
  updateParking(floorPets, distance)
  draw()
}, 48)
