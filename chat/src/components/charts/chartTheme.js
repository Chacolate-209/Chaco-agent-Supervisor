/** Shared silver / gold / steel-blue theme tokens for Profile ECharts panels. */

export const CHART_PALETTE = [
  '#3f6c8b',
  '#a8843f',
  '#6f9bb6',
  '#c6a45c',
  '#294f68',
  '#89959b',
  '#557f99',
  '#8a6a30',
  '#b7c0c4',
  '#365f7b'
]

export const CHART_INCOME = '#3f6c8b'
export const CHART_EXPENSE = '#a8843f'
export const CHART_ACCENT = '#3f6c8b'
export const CHART_MUTED = 'rgba(82, 96, 104, 0.62)'
export const CHART_TEXT = '#222a2e'
export const CHART_SUBTEXT = 'rgba(41, 79, 104, 0.82)'
export const CHART_GRID = 'rgba(168, 132, 63, 0.18)'
export const CHART_BG_SOFT = 'rgba(238, 241, 241, 0.72)'

export const tooltipDark = {
  backgroundColor: 'rgba(242, 245, 245, 0.96)',
  borderColor: 'rgba(168, 132, 63, 0.5)',
  borderWidth: 1,
  padding: [10, 12],
  textStyle: {
    color: CHART_TEXT,
    fontSize: 12
  },
  extraCssText: 'backdrop-filter: blur(8px); border-radius: 0; box-shadow: 0 12px 30px rgba(46,56,61,0.2);'
}

export const axisCategoryDark = {
  axisLine: { lineStyle: { color: 'rgba(148,163,184,0.35)' } },
  axisTick: { show: false },
  axisLabel: { color: CHART_SUBTEXT, fontSize: 11 },
  splitLine: { show: false }
}

export const axisValueDark = {
  axisLine: { show: false },
  axisTick: { show: false },
  axisLabel: { color: CHART_MUTED, fontSize: 11 },
  splitLine: { lineStyle: { color: CHART_GRID, type: 'dashed' } }
}

export const legendDark = {
  textStyle: { color: CHART_SUBTEXT, fontSize: 11 },
  itemWidth: 10,
  itemHeight: 10,
  icon: 'roundRect'
}

export function colorAt(index) {
  return CHART_PALETTE[index % CHART_PALETTE.length]
}

export function gradientVertical(topColor, bottomColor = 'rgba(216,223,225,0.08)') {
  return {
    type: 'linear',
    x: 0,
    y: 0,
    x2: 0,
    y2: 1,
    colorStops: [
      { offset: 0, color: topColor },
      { offset: 1, color: bottomColor }
    ]
  }
}

export function donutCenterText(lines, { left = 'center', top = 'center', fontSize = 13 } = {}) {
  const text = Array.isArray(lines) ? lines.join('\n') : String(lines || '')
  return [
    {
      type: 'text',
      left,
      top,
      style: {
        text,
        textAlign: 'center',
        fill: CHART_TEXT,
        fontSize,
        fontWeight: 650,
        lineHeight: Math.round(fontSize * 1.35)
      },
      z: 10
    }
  ]
}
