import { rooms, byName, destination, planRoute, distance } from './layout.mjs'
export { rooms } from './layout.mjs'
const atlases = import.meta.glob('../../../../desktop-pets/art/*-motion.webp', { eager: true, as: 'url' })
const gestures = import.meta.glob('../../../../desktop-pets/art/*-gesture.webp', { eager: true, as: 'url' })
export function spriteUrl(provider, gesture = false) {
  const id = { codex: 'gpt', antigravity: 'gemini', deepseek_harness: 'deepseek' }[provider] || provider
  const file = (key) =>
    gesture
      ? gestures[`../../../../desktop-pets/art/${key}-gesture.webp`]
      : atlases[`../../../../desktop-pets/art/${key}-motion.webp`]
  return file(id) || file('opencode')
}
export function art(provider, gesture = false) {
  return `url("${spriteUrl(provider, gesture)}")`
}
const pick = (list) => list[Math.floor(Math.random() * list.length)]
export function cast(roles) {
  const visitors = ['deepseek_harness', 'codex', 'claude', 'antigravity', 'opencode', 'qwen', 'grok']
    .filter((provider) => !roles.some((r) => r.cli_provider === provider))
    .slice(0, Math.max(0, 4 - roles.length))
    .map((cli_provider) => ({ id: 'visitor:' + cli_provider, name: '访客', cli_provider, guest: true }))
  return [...roles, ...visitors]
}

export function spawn(role, index) {
  const position = index % rooms.length
  const room = rooms[[5, 4, 10, 8, 0, 6, 1, 9, 7, 2, 3][position] ?? position]
  return {
    role,
    ...destination(room, room.items[0], index % 2 ? 42 : -42),
    face: 1,
    speed: 153 + Math.random() * 56,
    wait: (index % 4) * 0.9,
    activity: '',
    route: [],
    frame: 0,
    path: [],
    lift: false,
    action: '',
    room: room.name,
    task: null
  }
}

export function headTo(pet, room, item = room.items[0], offset = 0, manual = false, scheduled = false) {
  const to = destination(room, item, offset)
  pet.path = planRoute(pet, to).points
  pet.task = { room: room.name, activity: item.activity || room.name, action: item.action, manual, scheduled }
  pet.reserved = manual || scheduled
  pet.activity = ''
  pet.action = ''
  pet.wait = 0
}

export function closest(pets, room, item, amount = 1) {
  const to = destination(room, item)
  return pets
    .map((pet) => ({ pet, cost: planRoute(pet, to).cost }))
    .sort((a, b) => a.cost - b.cost)
    .slice(0, amount)
    .map((row) => row.pet)
}

export function advance(pet, dt, now) {
  if (pet.wait > 0) {
    pet.wait -= dt
    return
  }
  if (!pet.path.length) {
    if (pet.busy) return
    const planned = byName[pet.route.shift()]
    const next = planned || pick(rooms.filter((r) => r.name !== pet.room))
    const items = next.items.filter((i) => i.activity && !['gather', 'pair', 'delivery'].includes(i.action))
    headTo(pet, next, pick(items) || next.items[0], Math.random() * 54 - 27, false, !!planned)
  }
  if (!walk(pet, dt, now)) return
  const task = pet.task
  pet.task = null
  pet.room = task.room
  pet.activity = task.activity
  pet.action = task.action
  pet.frame = task.action === 'sleep' ? 7 : 4
  pet.wait = task.action === 'sleep' ? 12 : 4 + Math.random() * 4
  return task
}

export function walk(pet, dt, now) {
  const target = pet.path[0]
  pet.lift = target.y !== pet.y
  const length = distance(pet, target)
  const step = pet.speed * dt * (pet.lift ? 1.56 : 1)
  if (!pet.lift && target.x !== pet.x) pet.face = Math.sign(target.x - pet.x)
  pet.frame = pet.lift ? 4 : Math.floor(now / 100) % 4
  if (length > step) {
    if (pet.lift) pet.y += Math.sign(target.y - pet.y) * step
    else pet.x += pet.face * step
    return
  }
  pet.x = target.x
  pet.y = target.y
  pet.path.shift()
  if (pet.path.length) return
  pet.lift = false
  return true
}
