import assert from 'node:assert/strict'
import { createServer } from 'vite'
import { createPlayground } from '../src/views/agent/base/playground.mjs'
import { floorBounds, lifts, rooms } from '../src/views/agent/base/layout.mjs'

// Load the real resident loop including its Vite asset imports, without running
// the UI, calling the API or waiting for real time.
const vite = await createServer({
  server: { middlewareMode: true, hmr: false },
  optimizeDeps: { disabled: true }
})
const original = Math.random
try {
  const { cast, spawn, advance, walk, headTo } = await vite.ssrLoadModule(
    '/src/views/agent/base/residents.js'
  )
  let seed = 63
  Math.random = () => (seed = (seed * 16807) % 2147483647) / 2147483647
  for (const count of [0, 7, 16]) {
    const people = cast(
      Array.from({ length: count }, (_, id) => ({ id: String(id), cli_provider: 'codex' }))
    ).map(spawn)
    const play = createPlayground()
    let visits = 0,
      jobs = 0,
      lastGame,
      lastShow,
      lastEncounter,
      liftTrips = 0
    const counts = {}
    const record = (kind) => (counts[kind] = (counts[kind] || 0) + 1)
    const dt = 0.05
    for (let frame = 0; frame < 72000; frame++) {
      const now = frame * 50
      if (frame % 1031 === 0) {
        const pet = people[(frame / 1031) % people.length]
        play.interrupt(pet)
        headTo(pet, rooms[(jobs++ + 2) % rooms.length], undefined, 0, true)
      }
      if (frame % 1609 === 0) {
        const pet = people.find((p) => p.lift)
        if (pet) {
          play.interrupt(pet)
          headTo(pet, rooms[7])
          pet.busy = true
          pet.until = frame + 360
          liftTrips++
        }
      }
      play.tick(dt, now, people, walk)
      if (play.match && play.match !== lastGame) record(play.match.kind)
      if (play.show?.phase === 'play' && play.show !== lastShow) {
        lastShow = play.show
        record('shows')
      }
      if (play.social && play.social !== lastEncounter) record(play.social.kind)
      lastGame = play.match
      lastEncounter = play.social
      for (const p of people) {
        if (p.busy && frame >= p.until) p.busy = false
        if (!p.pose && advance(p, dt, now)) {
          visits++
          p.arrived = frame
        }
        assert(frame - (p.arrived || 0) < 2400, 'Resident stranded for two minutes')
        const bounds = floorBounds(p.y)
        const valid = bounds && p.x >= bounds.left && p.x <= bounds.right
        assert(valid || lifts.some((l) => l.x === p.x && p.y >= l.stops[0] && p.y <= l.stops.at(-1)))
      }
    }
    assert(liftTrips > 0)
    for (const kind of ['hello', 'five', 'bump', 'chase', 'race', 'balloon', 'shows'])
      assert(counts[kind] > 0, kind)
    console.log('1h', people.length, 'residents', visits, 'visits', liftTrips, 'lift redirects', counts)
  }
} finally {
  Math.random = original
  await vite.close()
}
