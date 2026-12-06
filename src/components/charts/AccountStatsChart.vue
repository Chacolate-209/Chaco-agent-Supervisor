<template>
  <div class="account-stats-chart">
    <div class="chart-header">
      <h3>账目与餐食</h3>
      <a-select v-model:value="range" style="width: 120px">
        <a-select-option value="week">本周</a-select-option>
        <a-select-option value="month">本月</a-select-option>
        <a-select-option value="year">本年</a-select-option>
      </a-select>
    </div>
    <div class="summary-cards">
      <div class="stat-card">
        <div class="stat-title">总收入</div>
        <div class="stat-value">¥{{ totalIncome }}</div>
      </div>
      <div class="stat-card">
        <div class="stat-title">总支出</div>
        <div class="stat-value">¥{{ totalExpense }}</div>
      </div>
      <div class="stat-card">
        <div class="stat-title">净收入</div>
        <div class="stat-value" :class="{ positive: netIncome >= 0, negative: netIncome < 0 }">
          ¥{{ netIncome }}
        </div>
      </div>
      <div class="stat-card meal-stat-card">
        <div class="stat-title">餐食记录</div>
        <div class="stat-value">{{ mealTotal }} 条</div>
      </div>
    </div>
    <div ref="chartRef" class="chart-container"></div>
    <div v-if="mealDays.length" class="meal-timeline" aria-label="餐食记录">
      <div v-for="day in mealDays" :key="day.date" class="meal-day">
        <span class="meal-day__date">{{ formatDay(day.date) }}</span>
        <span v-for="meal in day.items" :key="meal.id" class="meal-chip">
          {{ meal.note && meal.note !== 'unknown' ? `${meal.note} · ` : '' }}{{ meal.title }}
        </span>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, ref, onMounted, nextTick, watch } from 'vue'
import * as echarts from 'echarts'
import axios from 'axios'
import dayjs from 'dayjs'
import {
  CHART_EXPENSE,
  CHART_INCOME,
  axisCategoryDark,
  axisValueDark,
  gradientVertical,
  legendDark,
  tooltipDark
} from './chartTheme'

const props = defineProps({
  isDetailed: {
    type: Boolean,
    default: false
  }
})

const chartRef = ref(null)
const range = ref('week')
const totalIncome = ref(0)
const totalExpense = ref(0)
const netIncome = ref(0)
const mealByDate = ref({})
const mealTotal = ref(0)
let chart = null

const mealDays = computed(() => Object.entries(mealByDate.value)
  .map(([date, items]) => ({ date, items }))
  .sort((a, b) => b.date.localeCompare(a.date)))

const formatDay = (date) => dayjs(date).format('MM/DD')

const applyAccountStatsData = (dailyData) => {
  totalIncome.value = dailyData.reduce((sum, item) => sum + (item.income || 0), 0)
  totalExpense.value = dailyData.reduce((sum, item) => sum + (item.expense || 0), 0)
  netIncome.value = totalIncome.value - totalExpense.value
  updateChart(dailyData, mealByDate.value)
}

const buildDateRange = (timeRange) => {
  const endDate = dayjs()
  let startDate = endDate

  if (timeRange === 'week') {
    startDate = endDate.subtract(6, 'day')
  } else if (timeRange === 'month') {
    startDate = endDate.startOf('month')
  } else if (timeRange === 'year') {
    startDate = endDate.startOf('year')
  }

  return {
    startDate: startDate.format('YYYY-MM-DD'),
    endDate: endDate.format('YYYY-MM-DD')
  }
}

const fetchAccountStats = async (timeRange) => {
  const { startDate, endDate } = buildDateRange(timeRange)
  try {
    const [accountResponse, lifeResponse] = await Promise.all([
      axios.get('/charts/account/statistics', {
        params: { start_date: startDate, end_date: endDate }
      }),
      axios.get('/life/records', {
        params: { start_date: startDate, end_date: endDate, type: 'all', limit: 500 }
      })
    ])
    const data = accountResponse.data || {}
    const meals = (lifeResponse.data?.records || []).filter((item) => item.type === 'meal')
    mealByDate.value = meals.reduce((groups, item) => {
      const day = item.date || ''
      if (!day) return groups
      ;(groups[day] ||= []).push(item)
      return groups
    }, {})
    mealTotal.value = meals.length
    const dailyData = data.daily_data || []
    if (dailyData.length > 0) return applyAccountStatsData(dailyData)
    applyAccountStatsData([])
  } catch (error) {
    console.error('获取账目与餐食记录失败:', error)
    mealByDate.value = {}
    mealTotal.value = 0
    applyAccountStatsData([])
  }
}

const updateChart = (data, mealsForDate = {}) => {
  if (!chart || !chartRef.value) return

  const dates = data.map((item) => item.date)
  const incomeData = data.map((item) => item.income)
  const expenseData = data.map((item) => item.expense)

  const option = {
    tooltip: {
      ...tooltipDark,
      trigger: 'axis',
      axisPointer: {
        type: 'line',
        lineStyle: { color: 'rgba(56,189,248,0.35)' }
      },
      formatter: (params) => {
        const date = params?.[0]?.axisValue
        const meals = mealsForDate[date] || []
        const lines = params.map((item) => `${item.marker}${item.seriesName}：¥${item.value || 0}`)
        if (meals.length) {
          lines.push(`🍽 餐食：${meals.map((item) => item.title).join('、')}`)
        }
        return [date, ...lines].join('<br/>')
      }
    },
    legend: {
      ...legendDark,
      data: ['收入', '支出'],
      top: 0
    },
    grid: {
      left: '2%',
      right: '3%',
      top: 42,
      bottom: 26,
      containLabel: true
    },
    xAxis: {
      type: 'category',
      boundaryGap: false,
      data: dates,
      ...axisCategoryDark,
      axisLabel: {
        ...axisCategoryDark.axisLabel,
        formatter: (value) => `${dayjs(value).format('MM/DD')}${mealsForDate[value]?.length ? `\n🍽${mealsForDate[value].length}` : ''}`
      }
    },
    yAxis: {
      type: 'value',
      ...axisValueDark
    },
    series: [
      {
        name: '收入',
        type: 'line',
        smooth: true,
        symbol: 'circle',
        symbolSize: 7,
        data: incomeData,
        itemStyle: { color: CHART_INCOME },
        lineStyle: { width: 2.5, color: CHART_INCOME },
        areaStyle: { color: gradientVertical('rgba(98,140,176,0.35)', 'rgba(98,140,176,0.02)') }
      },
      {
        name: '支出',
        type: 'line',
        smooth: true,
        symbol: 'circle',
        symbolSize: 7,
        data: expenseData,
        itemStyle: { color: CHART_EXPENSE },
        lineStyle: { width: 2.5, color: CHART_EXPENSE },
        areaStyle: { color: gradientVertical('rgba(214,181,100,0.32)', 'rgba(214,181,100,0.02)') }
      }
    ]
  }

  chart.setOption(option)
}

/*
 * Meal records deliberately remain annotations rather than a third numeric line:
 * amounts and meals do not share a meaningful unit. The date label, tooltip and
 * compact list below provide one time-aligned view without inventing a scale.
 */
const initChart = () => {
  if (!chartRef.value) return

  chart = echarts.init(chartRef.value)
  fetchAccountStats(range.value)
}

watch(() => props.isDetailed, () => {
  nextTick(() => {
    chart?.resize()
  })
})

watch(range, (newRange) => {
  fetchAccountStats(newRange)
})

onMounted(() => {
  nextTick(() => {
    initChart()
  })
})
</script>

<style lang="less" scoped>
.account-stats-chart {
  width: 100%;
  height: 100%;
  min-height: 600px;
  max-height: 600px;
  display: flex;
  flex-direction: column;
  padding: 1rem;
  background: rgba(255, 255, 255, 0.02);
  border-radius: 8px;
  color: #fff;

  .chart-header {
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-bottom: 1rem;

    h3 {
      margin: 0;
      color: #ffffff;
      font-size: 1.2rem;
    }
  }

  .summary-cards {
    display: grid;
    grid-template-columns: repeat(4, 1fr);
    gap: 0.75rem;
    margin-bottom: 1rem;

    .stat-card {
      padding: 0.85rem 0.7rem;
      background: linear-gradient(180deg, rgba(30, 41, 59, 0.65), rgba(15, 23, 42, 0.45));
      border: 1px solid rgba(148, 163, 184, 0.16);
      border-radius: 12px;
      text-align: center;

      .stat-title {
        font-size: 0.78rem;
        color: rgba(148, 163, 184, 0.9);
        margin-bottom: 0.3rem;
      }

      .stat-value {
        font-size: 1.15rem;
        font-weight: 700;
        color: #e2e8f0;

        &.positive {
          color: #628cb0;
        }

        &.negative {
          color: #d6b564;
        }
      }
    }
  }

  .chart-container {
    flex: 1;
    min-height: 280px;
    width: 100%;
  }

  .meal-timeline {
    display: flex;
    gap: 0.5rem;
    max-height: 104px;
    overflow: auto;
    padding-top: 0.65rem;
    border-top: 1px solid rgba(148, 163, 184, 0.14);
  }

  .meal-day {
    flex: 0 0 160px;
    display: flex;
    flex-wrap: wrap;
    align-content: flex-start;
    gap: 0.35rem;
    padding: 0.55rem;
    border-radius: 10px;
    background: rgba(30, 41, 59, 0.38);
  }

  .meal-day__date {
    width: 100%;
    color: #7dd3fc;
    font-size: 0.76rem;
    font-weight: 700;
  }

  .meal-chip {
    max-width: 100%;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    padding: 0.18rem 0.38rem;
    border-radius: 999px;
    color: #dbeafe;
    font-size: 0.72rem;
    background: rgba(14, 165, 233, 0.14);
  }
}
</style>
