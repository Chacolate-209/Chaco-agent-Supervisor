import assert from 'node:assert/strict'
import { createPlayground } from '../src/views/agent/base/playground.mjs'
import { volley, sprint } from '../desktop-pets/play.mjs'
import { rooms } from '../src/views/agent/base/layout.mjs'

function resident(i) {
  return {
    role: { id: String(i) },
    x: 750 + i * 110,
    y: 920,
    face: i % 2 ? -1 : 1,
    route: [],
    path: [{ x: i % 2 ? 340 : 1490, y: 920 }],
    action: '',
    task: { action: 'visit' }
  }
}
function walk(p) {
  Object.assign(p, p.path.shift())
  return !p.path.length
}
const tick = (play, pets, auto = true) => play.tick(0.04, 0, pets, walk, auto)
for (const [i, kind] of ['hello', 'five', 'bump', 'chase'].entries()) {
  const rng = [0, 0, (i + 0.5) / 4]
  const play = createPlayground(() => rng.shift() ?? 0)
  const pets = [resident(0), resident(1)]
  tick(play, pets)
  assert.equal(play.social.kind, kind)
  const cues = new Set()
  for (let t = 0; t < 60; t++) {
    tick(play, pets)
    pets.forEach((p) => cues.add(p.pose?.cue))
  }
  assert(cues.has(['heart', 'slap', 'dizzy', 'shock'][i]))
  assert.equal(play.social, null)
  assert.equal(pets[0].path.at(-1).x, 1490)
  assert.equal(pets[1].path.at(-1).x, 340)
  assert(pets.every((p) => !p.pose))
}
for (const kind of ['race', 'balloon']) {
  const pets = Array.from({ length: 8 }, (_, i) => resident(i))
  const play = createPlayground(() => 0.63)
  pets[0].busy = true
  pets[1].route = ['花园']
  pets[2].reserved = true
  pets[3].action = 'sleep'
  assert.equal(play.start(kind, pets.slice(0, 5)), false)
  assert(play.start(kind, pets))
  assert(!play.start(kind, pets))
  assert(pets.slice(0, 4).every((p) => !p.pose))
  let won = false
  for (let t = 0; t < 720 && play.match; t++) {
    tick(play, pets)
    if (play.match?.winner) {
      won = true
      assert.equal(play.match.winner.pose.cue, 'crown')
    }
  }
  assert(won)
  assert.equal(play.match, null)
  assert(pets.every((p) => !p.pose && p.path.length && p.task.action === 'visit'))
  assert(play.start(kind, pets))
  const spectator = play.match.members.at(-1)
  play.interrupt(spectator)
  assert(play.match && !spectator.pose)
  play.match.players[0].busy = true
  tick(play, pets)
  assert(!play.match && pets.every((p) => !p.pose))
  pets.forEach((p) => (p.busy = false))
  assert(play.start(kind, pets))
  const removed = play.match.players[1]
  tick(
    play,
    pets.filter((p) => p !== removed)
  )
  assert(!play.match && pets.every((p) => !p.pose))
}

const studios = rooms.filter((room) => room.studio)
assert.equal(studios.length, 4)
for (const room of studios) {
  for (const item of room.items) {
    const play = createPlayground(() => 0.4)
    const pets = Array.from({ length: 7 }, (_, i) => resident(i))
    pets[0].reserved = true
    pets[1].busy = true
    pets[2].route = ['讨论室']
    pets[3].action = 'sleep'
    assert(!play.startShow(room, item, pets.slice(0, 5)))
    assert(play.startShow(room, item, pets))
    assert.equal(play.show.members.length, item.places.length)
    assert(pets.slice(0, 4).every((p) => !p.pose))
    for (let i = 0; i < 20 && play.show.phase === 'gather'; i++) tick(play, pets, false)
    assert.equal(play.show.phase, 'play')
    play.show.members.forEach((p, i) => {
      assert.equal(p.y, room.y)
      assert.equal(p.x, room.x + (room.w * item.places[i]) / 832)
    })
    for (let i = 0; i < 180; i++) tick(play, pets, false)
    assert(!play.show)
    assert(pets.every((p) => !p.pose && p.path.length && p.task.action === 'visit'))
    assert(play.startShow(room, item, pets))
    play.show.members[0].busy = true
    tick(play, pets, false)
    assert(!play.show)
    assert(pets.every((p) => !p.pose))
  }
}
const solo = createPlayground(() => 0)
const group = [resident(0), resident(1)]
for (let t = 0; t < 600; t++) tick(solo, group, false)
assert(!solo.social && !solo.match)
for (let t = 0; t < 600 && !solo.match; t++) tick(solo, group)
assert(solo.match)
let seed = 77
const random = () => (seed = (seed * 16807) % 2147483647) / 2147483647
for (let i = 0; i < 100; i++) {
  const game = volley(705, 1407, random)
  const run = sprint(4, 705, 1407, random)
  let winner, first
  for (let j = 0; j < 1900; j++) {
    if (i % 2 && j % 38 === 0) game.tap()
    if (winner === undefined) winner = game.step(1 / 90)
    if (first === undefined) first = run.step(1 / 90)
    assert(game.ball.h < 175 && game.ball.x >= 705 && game.ball.x <= 1407)
    if (first !== undefined && winner !== undefined) break
  }
  assert([0, 1].includes(winner))
  assert(run.runners[first]?.x >= 1407)
  if (!(i % 2)) assert(game.hits >= 3)
}
console.log('PASS: all encounters, automatic games, interruptions, recovery and 200 simulated matches')
