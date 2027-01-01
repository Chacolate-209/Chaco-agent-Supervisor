// The animation clock and all participants belong to the map. No extra RAF or timers.
export function roomAnimation(canvas, background, sprites) {
  const ctx = canvas.getContext('2d')
  let show
  const pi = Math.PI,
    sin = Math.sin,
    cos = Math.cos,
    clamp = (n) => Math.min(1, Math.max(0, n)),
    smooth = (n) => clamp(n) ** 2 * (3 - 2 * clamp(n))
  const tween = (t, a, b) => smooth((t - a) / (b - a)),
    arc = (t) => 4 * clamp(t) * (1 - clamp(t)),
    gait = (t) => Math.floor(t * 12) % 4
  function at(x, y, angle, draw) {
    ctx.save()
    ctx.translate(x, y)
    ctx.rotate(angle)
    draw()
    ctx.restore()
  }
  function oval(x, y, w, h, color, stroke) {
    ctx.beginPath()
    ctx.ellipse(x, y, w, h, 0, 0, 2 * pi)
    ctx.fillStyle = color
    ctx.fill()
    if (stroke) {
      ctx.lineWidth = 2
      ctx.strokeStyle = stroke
      ctx.stroke()
    }
  }
  function shape(points, c) {
    ctx.beginPath()
    for (const [x, y] of points) ctx.lineTo(x, y)
    ctx.closePath()
    ctx.fillStyle = c
    ctx.fill()
  }
  function text(x, y, str, size = 34) {
    ctx.font = '900 ' + size + 'px system-ui'
    ctx.textAlign = 'center'
    ctx.lineWidth = 6
    ctx.lineJoin = 'round'
    ctx.strokeStyle = '#512f34'
    ctx.strokeText(str, x, y)
    ctx.fillStyle = '#ffe07e'
    ctx.fillText(str, x, y)
  }
  function star(x, y, r, c = '#fff9a6') {
    const pts = Array.from({ length: 8 }, (_, i) => [
      x + cos((pi * i) / 4) * r * (i % 2 ? 0.33 : 1),
      y + sin((pi * i) / 4) * r * (i % 2 ? 0.33 : 1)
    ])
    shape(pts, c)
  }
  function burst(x, y, t, r = 100) {
    if (t < 0 || t > 1) return
    for (let i = 0; i < 10; i++)
      star(
        x + cos((i * pi) / 5) * r * t,
        y + sin((i * pi) / 5) * r * t + 56 * t * t,
        14 * (1 - t),
        i % 2 ? '#ffe270' : 'white'
      )
  }
  function pet(i, x, rise, face, frame, tilt = 0) {
    const bottom = 416
    const p = show.members[i]
    p.x = show.room.x + (show.room.w * x) / 832
    p.pose.rise = (show.room.h * rise) / 460
    p.face = face
    oval(x, bottom, 41 - rise * 0.1, 7, '#1a203b4d')
    at(x, bottom - rise - 53, tilt, () => {
      ctx.scale(face, 1)
      const [atlas, gesture] = sprites[i]
      if (frame === 'pose') {
        const width = (111 * gesture.width) / gesture.height
        ctx.drawImage(gesture, -width / 2, -55, width, 111)
      } else {
        const w = atlas.width / 4,
          h = atlas.height / 2
        ctx.drawImage(atlas, (frame % 4) * w, Math.floor(frame / 4) * h, w, h, -72, -63, 144, 124)
      }
    })
  }
  function wind(t, mode) {
    if (!mode) {
      const phase = t % 2,
        swap = tween(t, 4.1, 5.6)
      for (const [i, x] of [245, 581].entries()) {
        const jump = t < 4 ? arc(phase - i) : arc((t - 4) / 1.7)
        const after = t > 5.8
        const px = x + (i ? -1 : 1) * 336 * swap
        for (let j = 0; j < 6; j++) {
          const u = (t * 1.52 + j / 6) % 1
          star(x + 46 * sin(j + u * 3), 385 - u * 199, 8 * sin(u * pi), '#e2ffff')
        }
        pet(
          i,
          px,
          jump * (t < 4 ? 162 : i ? 86 : 224),
          i ? -1 : 1,
          after ? 'pose' : jump > 0.02 ? 5 : 6,
          sin(t * 7 + i) * jump * 0.2
        )
      }
      burst(420, 204, (t - 4.8) * 1.6)
    } else {
      for (let i = 0; i < 2; i++) {
        const u = clamp((t - i * 1.45) / 3.55),
          x = 145 + u * (i === show.winner ? 608 : 532),
          y = 295 - 139 * arc(u) - 45 * sin(4 * pi * u)
        const run = tween(u, 0.12, 0.94)
        pet(i, 107 + run * 492 + i * 121, arc((u - 0.34) * 4) * 44, 1, run >= 1 || !run ? 'pose' : gait(t))
        if (u > 0 && u < 1)
          at(x, y, 0.52 * sin(4 * pi * u) - 0.4 * cos(u * pi), () => {
            shape(
              [
                [-46, -20],
                [40, 0],
                [-46, 21],
                [-27, 1]
              ],
              i ? '#ffd26a' : '#dffaff'
            )
            shape(
              [
                [-27, 1],
                [40, 0],
                [-13, 13]
              ],
              i ? '#db7736' : '#579fdb'
            )
          })
        if (u === 1) {
          burst(x, y, (t - 3.55 - i * 1.45) * 1.3)
          if (i === show.winner && t >= 5) text(599 + i * 121, 263, '★', 46)
        }
      }
    }
  }
  function baking(t, mode) {
    if (!mode) {
      const end = tween(t, 4.6, 5.6),
        u = Math.min(4, t / 1.16),
        bounce = arc(u % 1)
      const x = 420 - 130 * cos(u * pi) * (1 - end),
        y = 316 + 38 * end - 162 * bounce
      for (let i = 0; i < 2; i++) {
        const px = i ? 616 - end * 118 : 224 + end * 118
        pet(
          i,
          px,
          arc((u % 1) * 2) * 18,
          i ? -1 : 1,
          end === 1 ? 'pose' : end ? gait(t) : bounce < 0.35 ? 6 : 5,
          (i ? 1 : -1) * bounce * 0.13
        )
      }
      const r = 21 + u * 6
      oval(x, y, r * (1.18 - 0.18 * bounce), r * (0.82 + 0.18 * bounce), '#ffe6ac', '#965832')
      for (let i = -1; i < 2; i++) oval(x + i * r * 0.45, y - 6, 3, r * 0.32, '#dca267')
      burst(420, 319, (t - 5.5) * 1.45)
    } else {
      const start = tween(t, 2.4, 4),
        home = tween(t, 5.5, 6.5),
        jump = arc((t - 1.5) * 1.4)
      pet(0, 499, jump * 80, 1, t < 1.5 ? 'pose' : jump ? 5 : t < 4.8 ? 6 : 'pose', -0.3 * jump)
      pet(1, 716 - 121 * start + 74 * home, 0, -1, start === 1 ? 'pose' : gait(t), 0.2 * sin(t * 15) * start)
      if (jump) text(527, 275 - jump * 53, '!')
      const cloud = clamp((t - 1.48) * 1.6)
      if (cloud && t < 4.95) {
        ctx.save()
        ctx.globalAlpha = (1 - tween(t, 2.2, 3) * 0.78) * (1 - tween(t, 3.9, 4.95))
        for (let j = 0; j < 37; j++)
          oval(474 + sin(j * 5) * 106 * cloud, 257 + cos(j * 7) * 74 * cloud + cloud * 79, 26, 19, '#fff9e9')
        ctx.restore()
      }
      if (t > 4) burst(537, 333, (t - 4.14) * 1.15)
    }
  }
  const print = document.createElement('canvas')
  print.width = 460
  print.height = 381
  function photo(t, mode) {
    const snap = 4.35

    for (let i = 0; i < 2; i++) {
      const u = Math.max(0, Math.min(t, snap) - i * (mode ? 0.35 : 0))
      const tilt = mode ? 0.27 * sin(u * 5) : 0.12 * (i ? -1 : 1)
      const x = i ? 525 : 374
      pet(
        i,
        x,
        mode ? 32 * arc(u % 1) : 0,
        i ? -1 : 1,
        mode ? [5, 'pose', 6, 'pose'][Math.floor(u * 2) % 4] : 'pose',
        tilt
      )
    }
    if (!mode) {
      const u = tween(t, 3.3, 4.35)
      pet(
        2,
        750 - 298 * u,
        109 * arc((Math.min(t, snap) - 3.82) / 1.07),
        -1,
        t > 3.85 ? 5 : t > 3.3 ? gait(t) : 0,
        -0.18
      )
    }
    if (t > 1.35 && t < snap) text(443, 147, Math.ceil(snap - t), 46)
    if (t >= snap) {
      print.getContext('2d').drawImage(canvas, 288 * 1.5, 173 * 1.5, 305 * 1.5, 254 * 1.5, 0, 0, 460, 381)
      ctx.fillStyle = 'rgba(255,255,255,' + (1 - clamp((t - snap) * 4)) + ')'
      ctx.fillRect(0, 0, 832, 460)
      const appear = tween(t, 4.6, 5.18)
      if (appear)
        at(682, 320 - appear * 92, 0.11, () => {
          ctx.scale(appear, appear)
          ctx.fillStyle = '#fffbee'
          ctx.fillRect(-102, -93, 204, 205)
          ctx.drawImage(print, -92, -83, 184, 151)
          star(0, 88, 13, '#dfa949')
        })
    }
  }
  function sea(t, mode) {
    const lead = mode ? 412 - 172 * cos(Math.min(5.5, t) * pi) : 173 + 418 * tween(t, 0.83, 4.9)
    const scatter = mode ? arc((t - 5.5) / 1.5) : 0
    const wave = mode ? arc(t % 1) : 0
    for (let i = 0; i < 22; i++) {
      const x = lead + ((i % 5) - 2) * 25 + 18 * sin(i + t * 4) + scatter * 168 * cos(i),
        y = 210 + sin(i * 3 + t * 2) * 48 + scatter * 44 * sin(i)
      at(x, y, 0.13 * sin(t * 7 + i), () => {
        ctx.scale(mode ? Math.sign(sin(t * pi)) || 1 : 1, 1)
        const color = i % 3 === 0 ? '#ffd276' : '#d2ffff'
        shape(
          [
            [-5, 0],
            [-14, -6],
            [-14, 6]
          ],
          color
        )
        oval(0, 0, 9, 4.5, color)
        oval(4, -1, 1.5, 1.5, '#16547c')
      })
    }
    if (mode) {
      for (let i = 0; i < 2; i++) {
        const jump = t < 5.5 ? arc(((t + i + 0.3) % 2) / 0.6) : 0
        pet(i, i ? 593 : 229, 36 * jump, i ? -1 : 1, jump ? 5 : 0)
      }
      const x = 412 - 174 * cos(t * pi),
        y = 280 - 167 * wave
      if (t < 5.5) {
        oval(x, y, 34, 34, '#9ef4ff55', '#f2fffa')
        oval(x - 12, y - 13, 8, 5, '#ffffff')
        star(x + 12, y + 10, 8)
      } else burst(412, 113, (t - 5.5) * 1.1)
    } else {
      const feed = tween(t, 1, 5)
      pet(0, 134 + feed * 409, 0, 1, feed > 0 && feed < 1 ? gait(t) : 'pose')
      pet(1, 725 - 96 * tween(t, 2, 4), Math.max(0, 15 * sin(t * 5)), -1, t < 2 ? 0 : 'pose')
      for (let i = 0; i < 16; i++) oval(lead + sin(i) * 38, 106 + ((i * 23 + t * 88) % 137), 3, 3, '#ffde80')
    }
  }

  const actions = {
    flight: wind,
    planes: wind,
    dough: baking,
    flour: baking,
    snapshot: photo,
    mirror: photo,
    feed: sea,
    bubble: sea
  }
  return function draw(current) {
    show = current
    const { room, item, t } = show
    ctx.setTransform(1.5, 0, 0, 1.5, 0, 0)
    ctx.drawImage(background, ...room.crop, 0, 0, 832, 460)
    actions[item.action](t, item === room.items[1])
  }
}
