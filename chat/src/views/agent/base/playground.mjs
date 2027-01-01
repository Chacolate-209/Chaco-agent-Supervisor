import { encounter, cheer, sprint, volley } from '../../../../desktop-pets/play.mjs'
import { floorBounds, planRoute, rooms } from './layout.mjs'
const studios = rooms.filter((room) => room.studio)

export const track = { left: 705, right: 1407, mid: 1056, y: 920 }
const free = (p) => !p.busy && !p.reserved && !p.route.length && p.action !== 'sleep'
const point = (x) => ({ x, y: track.y })
const games = { race: '走廊短跑', balloon: '气球对打' }
const visitorNames = {
  codex: 'GPT',
  antigravity: 'Gemini',
  deepseek_harness: 'DeepSeek',
  claude: 'Claude',
  grok: 'Grok',
  qwen: 'Qwen',
  opencode: 'OpenCode'
}

// Only spontaneous walks can be interrupted. Keep the original destination,
// including the device action, and re-plan from wherever the game ended.
function release(p) {
  p.pose = null
  if ('resume' in p) {
    p.path = p.resume ? planRoute(p, p.resume).points : []
    delete p.resume
  }
  p.cooldown = 7
}
function stage(p, x, y = track.y) {
  p.resume = p.path.at(-1)
  p.path = planRoute(p, { x, y }).points
  p.wait = 0
  p.activity = ''
  p.action = ''
  p.lift = false
  p.pose = {}
}

export function createPlayground(random = Math.random) {
  let match = null,
    show = null,
    nextShow = 40,
    previousRoom,
    social = null,
    scan = 0,
    quiet = 10,
    nextGame = 18 + random() * 14,
    previous
  const recent = new Map()
  function stopShow() {
    if (!show) return
    for (const p of show.members) {
      p.activity = ''
      release(p)
    }
    show = null
    nextShow = 30 + random() * 35
  }
  function startShow(room, item, pets, manual = true) {
    if (!room.studio || !room.items.includes(item)) return false
    const target = { x: room.x + room.w / 2, y: room.y }
    const available = pets
      .filter((p) => free(p) && (manual || (!p.pose && !p.cooldown)))
      .map((p) => ({ p, cost: planRoute(p, target).cost }))
      .sort((a, b) => a.cost - b.cost)
    const members = available.slice(0, item.places.length).map((row) => row.p)
    if (members.length < item.places.length) return false
    if (match) stopMatch()
    stopShow()
    members.forEach((p, i) => {
      interrupt(p)
      stage(p, room.x + (room.w * item.places[i]) / 832, room.y)
      p.activity = item.title
    })
    previousRoom = room
    show = { room, item, members, manual, t: 0, phase: 'gather', ready: 0, winner: random() < 0.5 ? 0 : 1 }
    return true
  }
  function tickShow(dt, now, walk) {
    show.t += dt
    if (show.phase === 'gather') {
      if (show.t > 30) return stopShow()
      show.ready = 0
      for (const p of show.members) {
        if (p.path.length && !walk(p, dt, now)) continue
        show.ready++
        p.face = p.x < show.room.x + show.room.w / 2 ? 1 : -1
        p.pose = { frame: 0 }
      }
      if (show.ready === show.members.length) {
        show.phase = 'play'
        show.t = 0
      }
    } else if (show.t >= 7) stopShow()
  }
  function stopMatch() {
    match.members.forEach(release)
    match = null
    nextGame = 60 + random() * 120
  }
  function stopSocial() {
    social.pair.forEach(release)
    social = null
    quiet = 0
  }
  function interrupt(p) {
    if (show?.members.includes(p)) stopShow()
    if (social?.pair.includes(p)) stopSocial()
    if (!match?.members.includes(p)) return
    if (match.players.includes(p)) return stopMatch()
    match.members.splice(match.members.indexOf(p), 1)
    release(p)
  }
  function start(kind, pets, manual = true) {
    if (match || show) return false
    const pool = pets.filter((p) => free(p) && (manual || !p.pose))
    if (pool.length < 2) return false
    const ranked = pool
      .map((p) => ({
        p,
        cost: planRoute(p, point(track.mid)).cost + random() * 700 + (p.cooldown > 0 ? 800 : 0)
      }))
      .sort((a, b) => a.cost - b.cost)
      .map((row) => row.p)
    const n = kind === 'race' ? Math.min(ranked.length, 2 + Math.floor(random() * 3)) : 2
    // Up to two spectators stand beside the lift doors.
    const players = ranked.slice(0, n)
    const members = ranked.slice(0, n + 2)
    for (const [i, p] of members.entries()) {
      interrupt(p)
      const line = kind === 'race' ? track.left : track.mid + (i ? 190 : -190)
      stage(p, i < n ? line : i === n ? 630 : 1482)
    }
    match = {
      kind,
      title: games[kind],
      members,
      players,
      phase: 'gather',
      t: 0,
      label: '集合中',
      winner: null
    }
    previous = kind
    return true
  }

  function tickMatch(dt, now, walk) {
    const m = match
    m.t += dt
    const racing = m.kind === 'race'
    if (m.phase === 'gather') {
      if (m.t > 20) return stopMatch()
      for (const [i, p] of m.members.entries()) {
        if (p.path.length && !walk(p, dt, now)) continue
        p.face = p.x < track.mid ? 1 : -1
        p.pose = { frame: 0 }
        if (i < m.players.length && racing) p.pose.lane = -i * 22
      }
      const atStart = m.players.filter((p) => !p.path.length).length
      m.label = '集合 ' + atStart + ' / ' + m.players.length
      if (atStart < m.players.length) return
      m.phase = 'count'
      m.t = 0
    }
    for (const [i, p] of m.members.slice(m.players.length).entries()) {
      if (p.path.length && !walk(p, dt, now)) continue
      p.face = p.x < track.mid ? 1 : -1
      p.pose = cheer(m.t + i * 0.27)
    }
    if (m.phase === 'count') {
      m.label = String(Math.ceil(3 - m.t * 1.4))
      if (m.t < 3 / 1.4) return
      m.phase = 'play'
      m.t = 0
      m.sim = racing
        ? sprint(m.players.length, track.left, track.right, random)
        : volley(track.left, track.right, random)
    }
    if (m.phase === 'play') {
      let result
      // Substeps keep head and obstacle contacts reliable at low frame rates.
      for (let left = dt; left > 0 && result === undefined; left -= 1 / 90)
        result = m.sim.step(Math.min(left, 1 / 90))
      m.players.forEach((p, i) => {
        const actor = (racing ? m.sim.runners : m.sim.players)[i]
        p.x = actor.x
        p.pose = actor.pose
        if (racing) p.pose.lane = -i * 22
      })
      m.label = racing ? (m.t < 0.7 ? '出发！' : m.t.toFixed(1) + ' s') : m.sim.hits + ' 次接球'
      if (result === undefined) return
      m.winner = m.players[result]
      m.order = [...m.players].sort((a, b) => b.x - a.x)
      const { guest, name, cli_provider } = m.winner.role
      m.label = (guest ? visitorNames[cli_provider] || name : name) + ' 获胜'
      m.phase = 'celebrate'
      m.t = 0
    }
    if (m.phase === 'celebrate') {
      m.players.forEach((p, i) => {
        if (racing) {
          const target = track.right - 34 - m.order.indexOf(p) * 116
          p.x += Math.sign(target - p.x) * Math.min(Math.abs(target - p.x), dt * 370)
          p.face = p === m.winner ? -1 : 1
        }
        p.pose =
          p === m.winner
            ? cheer(m.t, true)
            : m.t < 0.85
            ? { frame: 6, tilt: -18, cue: 'dizzy' }
            : cheer(m.t + i * 0.3)
        if (racing) p.pose.lane = -i * 22 * Math.max(0, 1 - m.t * 2)
      })
      if (m.t > 3.2) stopMatch()
    }
  }

  function meet(pets) {
    const invite = quiet > 22 && pets.length <= 7 && !match && nextGame > 5
    const walking = pets
      .filter(
        (p) =>
          free(p) &&
          !p.pose &&
          !p.lift &&
          !p.cooldown &&
          floorBounds(p.y) &&
          (invite || (p.path.length && p.y === p.path[0].y))
      )
      .sort((a, b) => a.y - b.y || a.x - b.x)
    for (let i = 1; i < walking.length; i++) {
      const a = walking[i - 1],
        b = walking[i],
        gap = b.x - a.x
      if (a.y !== b.y || gap < 61 || gap > (invite ? 530 : 135)) continue
      if (!invite && (a.face !== 1 || b.face !== -1)) continue
      const key = JSON.stringify([a.role.id, b.role.id].sort())
      if (recent.has(key)) continue
      recent.set(key, 3)
      if (!invite && random() > 0.25) continue
      recent.set(key, 25)
      const bounds = floorBounds(a.y)
      const direction = b.x + 305 < bounds.right ? 1 : -1
      const room = direction === 1 ? bounds.right - b.x : a.x - bounds.left
      let kind = ['hello', 'five', 'bump', 'chase'][Math.floor(random() * 4)]
      if (kind === 'chase' && room < 195) kind = 'five'
      social = { pair: [a, b], kind, t: 0, gap, direction, distance: Math.min(240, room - 50) }
      if (invite) {
        // Meet halfway on a single floor. The paused walks may start at a lift
        // or have several turns, so resume via the route planner afterwards.
        for (const p of social.pair) {
          p.resume = p.path.at(-1)
          p.action = p.activity = ''
          p.wait = 0
        }
      }
      break
    }
  }
  function tick(dt, now, pets, walk, auto = true) {
    if (social || match || show) {
      for (const p of [...(social?.pair || []), ...(match?.members || []), ...(show?.members || [])])
        if (!pets.includes(p) || !free(p)) interrupt(p)
    }
    for (const p of pets) if (p.cooldown) p.cooldown = Math.max(0, p.cooldown - dt)
    for (const [key, time] of recent) {
      if (time <= dt) recent.delete(key)
      else recent.set(key, time - dt)
    }
    if (auto && !match && !show && (nextGame -= dt) <= 0) {
      const kind = previous ? (previous === 'race' ? 'balloon' : 'race') : random() < 0.5 ? 'balloon' : 'race'
      if (!start(kind, pets, false)) nextGame = 6
    }
    if (match) tickMatch(dt, now, walk)
    if (auto && !match && !show && (nextShow -= dt) <= 0) {
      const choices = studios.filter((r) => r !== previousRoom)
      const room = choices[Math.floor(random() * choices.length)]
      const item = room.items[Math.floor(random() * room.items.length)]
      if (!startShow(room, item, pets, false)) nextShow = 5
    }
    if (show) tickShow(dt, now, walk)
    if (auto && !social) quiet += dt
    if (auto && !social && quiet >= 4 && (scan -= dt) <= 0) {
      scan = 0.1
      meet(pets)
    }
    if (social) {
      const s = social
      if (s.gap > 135) {
        const step = Math.min((s.gap - 120) / 2, dt * 185)
        s.pair.forEach((p, i) => {
          p.face = i ? -1 : 1
          p.x += step * p.face
          p.pose = { frame: Math.floor(now / 90) % 4 }
        })
        s.gap -= step * 2
        return
      }
      s.t += dt
      const result = encounter(s.kind, s.t, s.gap, s.direction, s.distance)
      s.pair.forEach((p, i) => {
        p.pose = result.pair[i]
        p.face = p.pose.face
        if (result.done && s.kind === 'chase') {
          p.x += p.pose.offset
          p.resume = p.path.at(-1)
        }
      })
      if (result.done) stopSocial()
    }
  }
  return {
    start,
    startShow,
    stopShow,
    get show() {
      return show
    },
    tick,
    interrupt,
    get match() {
      return match
    },
    get social() {
      return social
    },
    stop() {
      if (match) stopMatch()
    }
  }
}
