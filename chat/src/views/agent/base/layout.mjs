// All coordinates are in map units. A room's y is the walking surface, not the top.
export const width = 2860
export const height = 1650
const blue = [10, 20, 406, 267]
const pink = [429, 20, 334, 267]
// Hotspots are percentages within each crop. The first one is the room's default action.
const item = (name, x, y, w, h, action, activity) => ({ name, x, y, w, h, action, activity })
// Stage positions use the same 832 × 460 coordinate space as the animation.
const show = (name, x, y, w, h, action, title, places, activity) => ({
  ...item(name, x, y, w, h, action, activity),
  title,
  places
})
function bedroom(name, number, y, crop, tint) {
  const left = crop === blue
  return {
    name,
    number,
    x: 70,
    y,
    w: 374,
    h: 231,
    crop,
    tint,
    items: [
      item('床铺', 52, 74, 53, 38, 'sleep', '睡觉'),
      item('床头灯', left ? 11 : 19, 55, 17, 33, 'lamp'),
      item('书架', left ? 87 : 12, left ? 69 : 20, 19, 35, 'book', '读书')
    ]
  }
}
export const rooms = [
  bedroom('蓝房', '01', 282, blue, 0),
  bedroom('粉房', '02', 601, pink, 0),
  bedroom('月白房', '03', 920, blue, 'saturate(.48) brightness(1.07) hue-rotate(-10deg)'),
  bedroom('暖橙房', '04', 1239, pink, 'sepia(.35) saturate(1.45) hue-rotate(14deg)'),
  {
    name: '花园',
    x: 866,
    y: 282,
    w: 711,
    h: 239,
    crop: [882, 20, 779, 267],
    items: [
      item('秋千', 51, 54, 18, 54, 'swing', '荡秋千'),
      item('望远镜', 87, 62, 16, 60, 'telescope'),
      item('花坛', 29, 71, 25, 39, 'water', '浇花')
    ]
  },
  {
    name: '讨论室',
    x: 747,
    y: 601,
    w: 627,
    h: 235,
    crop: [10, 316, 751, 269],
    items: [
      item('全息投影', 55, 41, 45, 53, '讨论室', '查看投影'),
      item('圆桌', 54, 79, 57, 22, 'gather', '围坐讨论')
    ]
  },
  {
    name: '留言板',
    x: 1800,
    y: 601,
    w: 398,
    h: 249,
    crop: [884, 316, 445, 268],
    items: [item('公告栏', 68, 35, 57, 51, '留言板', '看留言'), item('邮件台', 22, 64, 28, 42, '信箱')]
  },
  {
    name: '信箱',
    x: 2345,
    y: 601,
    w: 239,
    h: 218,
    crop: [1337, 317, 322, 267],
    items: [
      item('信件柜', 49, 44, 92, 46, '信箱', '查收信件'),
      item('包裹车', 80, 80, 31, 34, 'delivery', '送信')
    ]
  },
  {
    name: '咖啡吧',
    x: 1694,
    y: 920,
    w: 450,
    h: 274,
    crop: [884, 616, 474, 302],
    items: [
      item('咖啡机', 23, 47, 28, 29, 'coffee', '喝咖啡'),
      item('甜点柜', 50, 55, 20, 27, 'cake', '吃蛋糕'),
      item('双人座', 81, 74, 29, 31, 'pair', '下午茶')
    ]
  },
  {
    name: '维修间',
    x: 2440,
    y: 1239,
    w: 284,
    h: 284,
    crop: [1373, 616, 288, 302],
    items: [item('机械臂', 73, 44, 43, 53, 'robot', '组装机器人'), item('工具架', 25, 38, 37, 49, 'lights')]
  },
  {
    name: '游乐厅',
    x: 747,
    y: 1239,
    w: 656,
    h: 271,
    crop: [10, 616, 749, 302],
    items: [
      item('抓娃娃机', 22, 51, 27, 84, '游乐厅', '抓玩偶'),
      item('街机', 56, 59, 33, 53, 'arcade'),
      item('跳舞机', 82, 52, 18, 64, 'dance', '跳舞')
    ]
  },
  {
    name: '风洞室',
    x: 1792,
    y: 282,
    w: 490,
    h: 239,
    crop: [0, 10, 832, 460],
    studio: true,
    items: [
      show('风力平台', 30, 76, 32, 33, 'flight', '接力飞行', [245, 581], '体验气流'),
      show('风向标', 82, 46, 26, 60, 'planes', '纸飞机赛', [107, 228], '折纸飞机')
    ]
  },
  {
    name: '烘焙房',
    x: 2260,
    y: 920,
    w: 531,
    h: 258,
    crop: [839, 10, 832, 460],
    studio: true,
    items: [
      show('烤炉', 18, 61, 30, 54, 'dough', '面团接力', [224, 616], '烤面包'),
      show('搅拌机', 53, 60, 28, 44, 'flour', '面粉突袭', [499, 716], '搅拌面糊')
    ]
  },
  {
    name: '照相馆',
    x: 1715,
    y: 1239,
    w: 510,
    h: 250,
    crop: [0, 474, 832, 460],
    studio: true,
    items: [
      show('相机', 20, 55, 29, 59, 'snapshot', '合照抢镜', [374, 525, 750], '拍照'),
      show('星光幕布', 54, 45, 29, 48, 'mirror', '模仿秀', [374, 525], '练习摆姿势')
    ]
  },
  {
    name: '海洋馆',
    x: 770,
    y: 1580,
    w: 640,
    h: 280,
    crop: [839, 474, 832, 460],
    studio: true,
    items: [
      show('投喂器', 11, 65, 17, 42, 'feed', '喂鱼', [134, 725], '观察鱼群'),
      show('气泡窗', 68, 46, 43, 54, 'bubble', '气泡接力', [229, 593], '看气泡')
    ]
  }
]
export const byName = Object.fromEntries(rooms.map((r) => [r.name, r]))
export const lifts = [
  { id: 'A', x: 582, stops: [282, 601, 920, 1239, 1580] },
  { id: 'B', x: 1531, stops: [601, 920, 1239, 1580] }
]
// The main transfer bridges include a through route in front of the meeting room
// and arcade. The rooms on spurs are never used as shortcuts to another storey.
const floors = [
  [282, 70, 2282],
  [601, 70, 2584],
  [920, 70, 2791],
  [1239, 70, 2724],
  [1580, 582, 1531]
]
export function floorBounds(y) {
  const floor = floors.find((row) => row[0] === y)
  return floor && { left: floor[1], right: floor[2] }
}
export const corridors = []
const nodes = []
const edges = new Map()
function point(x, y) {
  const p = { x, y }
  nodes.push(p)
  edges.set(p, [])
  return p
}
function link(a, b) {
  edges.get(a).push(b)
  edges.get(b).push(a)
}
for (const [y, start, end] of floors) {
  const row = rooms.filter((r) => r.y === y)
  const points = [
    ...new Set([
      start,
      end,
      ...row.flatMap((r) => [r.x, r.x + r.w]),
      ...lifts.filter((l) => l.stops.includes(y)).map((l) => l.x)
    ])
  ].sort((a, b) => a - b)
  const stops = points.map((x) => point(x, y))
  for (let i = 1; i < stops.length; i++) {
    const a = stops[i - 1],
      b = stops[i]
    link(a, b)
    if (!row.some((r) => r.x <= a.x && r.x + r.w >= b.x)) corridors.push({ x: a.x, y, w: b.x - a.x })
  }
}
for (const lift of lifts) {
  const stops = nodes.filter((p) => p.x === lift.x && lift.stops.includes(p.y))
  for (let i = 1; i < stops.length; i++) link(stops[i - 1], stops[i])
}
export function distance(a, b) {
  return Math.abs(a.x - b.x) + Math.abs(a.y - b.y)
}
// A moving resident can change destination halfway down a corridor or lift.
function reachable(a, b) {
  if (a.y === b.y)
    return floors.some(
      ([y, start, end]) => a.y === y && Math.min(a.x, b.x) >= start && Math.max(a.x, b.x) <= end
    )
  return (
    a.x === b.x &&
    lifts.some((l) => l.x === a.x && Math.min(a.y, b.y) >= l.stops[0] && Math.max(a.y, b.y) <= l.stops.at(-1))
  )
}
const cost = (a, b) => (a.y === b.y ? distance(a, b) : distance(a, b) * 0.64)
export function planRoute(from, to) {
  if (reachable(from, to)) return { points: [to], cost: cost(from, to) }
  const open = new Set([...nodes, to])
  const dist = new Map(),
    prev = new Map()
  for (const p of nodes) if (reachable(from, p)) dist.set(p, cost(from, p))
  while (open.size) {
    let next,
      best = Infinity
    for (const p of open)
      if (dist.get(p) < best) {
        next = p
        best = dist.get(p)
      }
    if (!next) throw new Error('基地路线不连通')
    if (next === to) {
      const points = []
      for (let p = to; p; p = prev.get(p)) points.unshift(p)
      return { points, cost: best }
    }
    open.delete(next)
    const neighbors = edges.get(next)
    for (const p of reachable(next, to) ? [...neighbors, to] : neighbors) {
      const d = best + cost(next, p)
      if (d < (dist.get(p) ?? Infinity)) {
        dist.set(p, d)
        prev.set(p, next)
      }
    }
  }
}
export function destination(room, item = room.items[0], offset = 0) {
  return {
    x: Math.round(room.x + Math.max(47, Math.min(room.w - 47, (room.w * item.x) / 100 + offset))),
    y: room.y
  }
}
