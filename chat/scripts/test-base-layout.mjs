import assert from 'node:assert/strict'
import { rooms, corridors, lifts, destination, planRoute } from '../src/views/agent/base/layout.mjs'

const targets = rooms.flatMap((room) => room.items.map((item) => destination(room, item)))
const platforms = [...rooms, ...corridors]
function check(start, end) {
  let from = start
  const route = planRoute(from, end)
  assert.ok(Number.isFinite(route.cost))
  for (const to of route.points) {
    if (from.x === to.x && from.y !== to.y) {
      assert.ok(
        lifts.some(
          (l) =>
            l.x === from.x && l.stops[0] <= Math.min(from.y, to.y) && l.stops.at(-1) >= Math.max(from.y, to.y)
        ),
        'Vertical movement outside lift'
      )
    } else {
      assert.equal(from.y, to.y, 'Diagonal movement')
      let x = Math.min(from.x, to.x)
      for (const p of platforms.filter((p) => p.y === to.y).sort((a, b) => a.x - b.x)) {
        if (p.x <= x) x = Math.max(x, p.x + p.w)
      }
      assert.ok(x >= Math.max(from.x, to.x), 'Gap in walkway')
    }
    from = to
  }
  assert.deepEqual(from, end)
}
for (const start of [...targets, { x: 582, y: 440.35 }, { x: 1531, y: 1107.7 }, { x: 928.53, y: 920 }]) {
  for (const end of targets) check(start, end)
}
assert.deepEqual(planRoute({ x: 510, y: 601 }, { x: 1310, y: 601 }).points, [{ x: 1310, y: 601 }])
assert.equal(
  planRoute({ x: 210, y: 282 }, { x: 210, y: 1239 }).points.some((p) => p.x === 1531),
  false
)
console.log(
  'Room routes OK:',
  rooms.length,
  'rooms,',
  targets.length,
  'items,',
  targets.length * (targets.length + 3),
  'paths'
)
