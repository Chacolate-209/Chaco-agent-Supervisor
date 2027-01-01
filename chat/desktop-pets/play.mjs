// Scene-independent motion. Horizontal positions are world coordinates, jumps
// are measured upwards from the floor. Only the host moves the actual pets.
const clamp = (n, lo, hi) => Math.max(lo, Math.min(n, hi))
const unit = (n) => clamp(n, 0, 1)
const arc = (t) => 4 * unit(t) * (1 - unit(t))
const stride = (t) => Math.floor(t * 14) % 4
const pose = (frame, rise = 0, tilt = 0, cue = '') => ({ frame, rise, tilt, cue })

export function encounter(kind, t, gap, direction = 1, distance = 220) {
  const pair = [1, -1].map((face, i) => {
    const beat = t - i * 0.34
    let p,
      offset = 0
    if (kind === 'hello') {
      const wave = beat > 0 && beat < 1
      p = pose(
        wave ? 'gesture' : 0,
        12 * arc(beat / 0.55),
        wave ? face * 10 * Math.sin(beat * 10) : 0,
        wave ? 'heart' : ''
      )
    } else if (kind === 'five') {
      const jump = arc((t - 0.23) / 0.8)
      offset = face * (gap / 2 - 32) * jump
      p = pose(
        t < 0.23 || (t > 1 && t < 1.18) ? 6 : jump ? 5 : 'gesture',
        48 * jump,
        face * 12 * jump,
        t > 0.5 && t < 0.87 ? 'slap' : ''
      )
    } else if (kind === 'bump') {
      const hit = t >= 0.25
      const rebound = arc((t - 0.25) / 0.57)
      offset = face * ((gap / 2 - 22) * arc(t / 0.5) - 18 * rebound)
      p = pose(
        !hit ? stride(t) : t < 1.42 ? 6 : 0,
        rebound * 29,
        -face * 42 * (rebound || arc((t - 0.82) / 0.6)),
        hit && t < 1.4 ? 'dizzy' : ''
      )
    } else {
      const prankster = face === -direction
      const run = unit((t - (prankster ? 0.84 : 1.03)) / 1.25)
      const jump = arc((t - (prankster ? 0.16 : 0.47)) / 0.58)
      offset = run * direction * distance + (prankster ? -direction * 20 * jump : 0)
      p = pose(
        run ? stride(t) : jump ? 5 : 0,
        jump * (prankster ? 16 : 56),
        run ? direction * 14 : -direction * jump * 18,
        run ? 'dash' : jump && !prankster ? 'shock' : ''
      )
      if (run) face = direction
      else if (!prankster && t < 0.46) face = -direction
    }
    return { ...p, face, offset }
  })
  return { pair, done: t >= (kind === 'chase' ? 2.32 : 1.65) }
}

export function cheer(t, winner = false) {
  const hop = arc((t * 1.8) % 1)
  return pose(
    winner ? 5 : 'gesture',
    hop * (winner ? 35 : 12),
    Math.sin(t * 11) * 9,
    winner ? 'crown' : 'spark'
  )
}

// A moving obstacle approaches the runners. A mistimed jump costs a little time.
export function sprint(count, start, finish, random = Math.random) {
  const runners = Array.from({ length: count }, () => ({
    x: start,
    pace: 0.12 + random() * 0.03,
    surge: 1 + random() * 3.5,
    jumpAt: random() < 0.18 ? 18 : 65 + random() * 24,
    air: 0,
    stumble: 0,
    passed: false
  }))
  const span = finish - start
  return {
    runners,
    cart: finish,
    time: 0,
    step(dt) {
      this.time += dt
      this.cart = finish - this.time * span * 0.11
      for (const r of runners) {
        const gap = this.cart - r.x
        if (!r.passed && gap < r.jumpAt) {
          r.passed = true
          r.air = 0.78
        }
        r.air = Math.max(0, r.air - dt)
        r.stumble = Math.max(0, r.stumble - dt)
        const jump = arc(1 - r.air / 0.78)
        if (gap > 0 && gap < 21 && jump < 0.45 && !r.tripped) {
          r.tripped = true
          r.stumble = 0.58
          r.air = 0
        }
        const boost = arc((this.time - r.surge) / 1.8)
        const speed = span * (r.pace + boost * 0.105 + Math.sin(this.time * 4 + r.surge) * 0.013)
        r.x += (r.stumble ? 0 : speed) * dt
        r.pose = r.stumble
          ? pose(6, 0, -34, 'dizzy')
          : pose(jump ? 5 : stride(this.time + r.surge), jump * 85, 10 + boost * 9, boost > 0.1 ? 'dash' : '')
      }
      const leader = runners.reduce((a, b) => (a.x > b.x ? a : b))
      if (leader.x >= finish) return runners.indexOf(leader)
    }
  }
}

// The ball and players share the same clock. A tap volleys it back into play.
export function volley(left, right, random = Math.random) {
  const mid = (left + right) / 2
  const ball = { x: mid, h: 153, vx: -195, vy: 114 }
  const players = [{ x: mid - 190 }, { x: mid + 190 }]
  let gravity = 480,
    target,
    elapsed = 0,
    lastTap = -1
  function aim(error) {
    const fallTime = (ball.vy + Math.sqrt(ball.vy ** 2 + 2 * gravity * Math.max(0, ball.h - 111))) / gravity
    target = ball.x + ball.vx * fallTime + error
  }
  aim(0)
  return {
    ball,
    players,
    hits: 0,
    flash: 0,
    tap() {
      if (elapsed - lastTap < 0.25 || elapsed > 17) return
      lastTap = elapsed
      ball.vy = Math.min(245, Math.sqrt(2 * gravity * Math.max(0, 172 - ball.h)))
      ball.vx = (ball.x < mid ? 1 : -1) * 260
      this.flash = 0.22
      aim(0)
    },
    step(dt) {
      elapsed += dt
      this.flash = Math.max(0, this.flash - dt)
      ball.vy -= gravity * dt
      ball.h += ball.vy * dt
      ball.x += ball.vx * dt
      if (ball.x < left || ball.x > right) {
        ball.x = clamp(ball.x, left, right)
        ball.vx *= -0.87
        aim(0)
      }
      const receiving = ball.x < mid ? 0 : 1
      if (ball.h <= 22) return 1 - receiving
      for (const [i, p] of players.entries()) {
        const sign = i ? 1 : -1
        const active = sign * ball.vx > 0 || (receiving === i && ball.vy < 0)
        const goal = active ? clamp(target, i ? mid + 55 : left, i ? right : mid - 55) : mid + sign * 190
        const dx = goal - p.x
        p.x += clamp(dx, -218 * dt, 218 * dt)
        const ready = receiving === i && ball.vy < 0 && ball.h < 168 && elapsed < 18
        const jump = ready ? arc((168 - ball.h) / 115) : 0
        p.pose = pose(jump ? 5 : Math.abs(dx) > 6 ? stride(elapsed) : 0, jump * 26, -sign * jump * 13)
        if (ready && ball.h <= 113 && ball.h >= 87 && Math.abs(ball.x - p.x) < 46) {
          this.hits++
          this.flash = 0.18
          gravity = 480 + Math.min(300, this.hits * 32)
          ball.vy = 245
          ball.h = 113
          const landing = mid - sign * (125 + random() * 192)
          ball.vx = ((landing - ball.x) * gravity) / (2 * ball.vy)
          aim(this.hits < 3 ? 0 : (random() - 0.5) * Math.min(158, 22 * this.hits))
          break
        }
      }
    }
  }
}
