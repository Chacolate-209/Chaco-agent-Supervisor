<template>
  <div class="token-usage-chart">
    <header class="chart-header">
      <div><h2>Token 花销</h2><p>汇总 Intact 与 Workbench 中 CLI 实际上报的 Token。</p></div>
      <a-select v-model:value="range" class="range-select">
        <a-select-option value="week">近 7 天</a-select-option>
        <a-select-option value="month">本月</a-select-option>
        <a-select-option value="year">本年</a-select-option>
      </a-select>
    </header>

    <section class="summary-row">
      <div><span>总用量</span><strong>{{ formatTokens(summary.total_tokens) }}</strong></div>
      <div><span>输入</span><strong>{{ formatTokens(summary.input_tokens) }}</strong></div>
      <div><span>输出</span><strong>{{ formatTokens(summary.output_tokens) }}</strong></div>
      <div><span>采集覆盖</span><strong>{{ coverage }}</strong><small>{{ summary.unknown_runs || 0 }} 次未上报</small></div>
    </section>

    <section class="chart-panel">
      <div v-if="loading" class="chart-state">正在读取用量…</div>
      <div v-else-if="!daily.length" class="chart-state">当前时间范围尚无 CLI Token 记录。</div>
      <div ref="chartRef" class="chart" :class="{ hidden: loading || !daily.length }"></div>
    </section>

    <section class="breakdown">
      <div class="breakdown-tabs" role="tablist" aria-label="Token 分类方式">
        <button v-for="item in breakdownOptions" :key="item.id" type="button" :class="{ active: breakdownMode === item.id }" @click="breakdownMode = item.id">{{ item.label }}</button>
      </div>
      <div class="breakdown-list">
        <article v-for="item in activeBreakdown" :key="item.name">
          <div><strong>{{ displayName(item.name) }}</strong><span>{{ formatTokens(item.tokens) }}</span></div>
          <div class="meter"><i :style="{ width: `${meterWidth(item.tokens)}%` }"></i></div>
        </article>
        <span v-if="!activeBreakdown.length" class="no-breakdown">暂无分类数据</span>
      </div>
      <p class="usage-note">这里展示用量而非货币费用；CLI 订阅与 API 价格口径不同，未配置价格表前不做金额推算。</p>
    </section>

    <section class="cli-model-panel">
      <div class="cli-model-head">
        <div><h3>按 CLI 分模型</h3><p>每个 CLI 下面列出它实际调用过的模型及其 token 用量。</p></div>
      </div>
      <div v-if="!providerModelGroups.length" class="no-breakdown">当前时间范围尚无按模型分组的用量记录。</div>
      <div v-for="group in providerModelGroups" :key="group.provider" class="cli-group">
        <div class="cli-group-head">
          <strong>{{ cliLabel(group.provider) }}</strong>
          <span>{{ formatTokens(group.total) }} · {{ group.models.length }} 个模型 · {{ group.runs }} 次</span>
        </div>
        <div class="cli-group-meter"><i :style="{ width: `${groupMeterWidth(group.total)}%` }"></i></div>
        <div class="model-row" v-for="model in group.models" :key="`${group.provider}-${model.model}`">
          <span class="model-name">{{ modelLabel(model.model) }}</span>
          <span class="model-total">{{ formatTokens(model.total) }}</span>
          <span class="model-split">入 {{ formatTokens(model.input) }} / 出 {{ formatTokens(model.output) }}</span>
        </div>
      </div>
    </section>
  </div>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import dayjs from 'dayjs'
import * as echarts from 'echarts'
import { getTokenUsageStatistics } from '@/api/agentWorkbench'
import { axisCategoryDark, axisValueDark, legendDark, tooltipDark } from './chartTheme'

const props = defineProps({ isDetailed: { type: Boolean, default: false } })
const chartRef = ref(null)
const range = ref('week')
const loading = ref(false)
const summary = ref({})
const daily = ref([])
const providers = ref([])
const models = ref([])
const sources = ref([])
const providerModels = ref([])
const breakdownMode = ref('providers')
let chart = null

const breakdownOptions = [
  { id: 'providers', label: 'CLI' },
  { id: 'models', label: '模型' },
  { id: 'sources', label: '入口' }
]
const activeBreakdown = computed(() => (
  { providers: providers.value, models: models.value, sources: sources.value }[breakdownMode.value] || []
).filter((item) => Number(item.tokens) > 0))
const maxBreakdown = computed(() => Math.max(0, ...activeBreakdown.value.map((item) => Number(item.tokens) || 0)))
const providerModelGroups = computed(() => {
  const groups = new Map()
  for (const row of providerModels.value) {
    const provider = String(row.provider || 'unknown')
    const total = Number(row.total_tokens) || 0
    if (!groups.has(provider)) {
      groups.set(provider, { provider, total: 0, runs: 0, models: [] })
    }
    const group = groups.get(provider)
    group.total += total
    group.runs += Number(row.runs) || 0
    group.models.push({
      model: String(row.model || 'unknown'),
      total,
      input: Number(row.input_tokens) || 0,
      output: Number(row.output_tokens) || 0,
      cached: Number(row.cached_input_tokens) || 0,
      runs: Number(row.runs) || 0
    })
  }
  return [...groups.values()].sort((a, b) => b.total - a.total)
})
const maxGroupTotal = computed(() => Math.max(0, ...providerModelGroups.value.map((group) => group.total)))
const coverage = computed(() => {
  const runs = Number(summary.value.runs) || 0
  const reported = Number(summary.value.reported_runs) || 0
  return runs ? `${Math.round((reported / runs) * 100)}%` : '—'
})

const formatTokens = (value) => new Intl.NumberFormat('zh-CN', { notation: Number(value) >= 10000 ? 'compact' : 'standard', maximumFractionDigits: 1 }).format(Number(value) || 0)
const displayName = (name) => ({ intact: 'Intact', workbench: 'Workbench', unknown: '未识别' }[name] || name)
const meterWidth = (tokens) => maxBreakdown.value ? Math.max(2, ((Number(tokens) || 0) / maxBreakdown.value) * 100) : 0
const groupMeterWidth = (tokens) => maxGroupTotal.value ? Math.max(2, ((Number(tokens) || 0) / maxGroupTotal.value) * 100) : 0
const modelLabel = (name) => (String(name || '') === 'unknown' ? '未指定模型' : String(name || ''))
const cliLabel = (name) => ({ codex: 'Codex', claude: 'Claude', opencode: 'OpenCode', antigravity: 'Antigravity', deepseek_harness: 'DeepSeek', qwen: 'Qwen Code', hermes: 'Hermes', github_copilot: 'GitHub Copilot', cursor_agent: 'Cursor', kiro: 'Kiro', unknown: '未识别' }[name] || name)
const dateRange = () => {
  const end = dayjs()
  const start = range.value === 'week' ? end.subtract(6, 'day') : range.value === 'year' ? end.startOf('year') : end.startOf('month')
  return { start_date: start.format('YYYY-MM-DD'), end_date: end.format('YYYY-MM-DD') }
}

const renderChart = () => {
  if (!chart || !daily.value.length) return
  chart.setOption({
    tooltip: { ...tooltipDark, trigger: 'axis' },
    legend: { ...legendDark, top: 0, data: ['输入', '输出', '缓存输入'] },
    grid: { left: 18, right: 22, top: 42, bottom: 14, containLabel: true },
    xAxis: { type: 'category', data: daily.value.map((item) => dayjs(item.date).format('MM/DD')), ...axisCategoryDark },
    yAxis: { type: 'value', ...axisValueDark },
    series: [
      { name: '输入', type: 'bar', stack: 'tokens', barMaxWidth: 26, data: daily.value.map((item) => item.input_tokens || 0), itemStyle: { color: '#628cb0' } },
      { name: '输出', type: 'bar', stack: 'tokens', barMaxWidth: 26, data: daily.value.map((item) => item.output_tokens || 0), itemStyle: { color: '#d6b564' } },
      { name: '缓存输入', type: 'line', smooth: true, symbolSize: 6, data: daily.value.map((item) => item.cached_input_tokens || 0), lineStyle: { color: '#cbd3da', width: 2 }, itemStyle: { color: '#cbd3da' } }
    ]
  }, true)
}

const loadData = async () => {
  loading.value = true
  try {
    const data = await getTokenUsageStatistics(dateRange())
    summary.value = data?.summary || {}
    daily.value = Array.isArray(data?.daily) ? data.daily : []
    providers.value = Array.isArray(data?.providers) ? data.providers : []
    models.value = Array.isArray(data?.models) ? data.models : []
    sources.value = Array.isArray(data?.sources) ? data.sources : []
    providerModels.value = Array.isArray(data?.provider_models) ? data.provider_models : []
    await nextTick()
    renderChart()
  } catch (error) {
    console.error('获取 Token 统计失败', error)
    summary.value = {}; daily.value = []; providers.value = []; models.value = []; sources.value = []; providerModels.value = []
  } finally { loading.value = false }
}

watch(range, loadData)
watch(() => props.isDetailed, () => nextTick(() => chart?.resize()))
onMounted(async () => { chart = echarts.init(chartRef.value); await loadData(); window.addEventListener('resize', chart.resize) })
onBeforeUnmount(() => { if (chart) { window.removeEventListener('resize', chart.resize); chart.dispose() } })
</script>

<style lang="less" scoped>
.token-usage-chart { height: 100%; min-height: 0; display: grid; grid-template-rows: auto auto minmax(300px, 1fr) auto; gap: 18px; color: #e8f3ff; }
.chart-header { display: flex; justify-content: space-between; gap: 18px; align-items: flex-start; }
.chart-header h2 { margin: 0 0 5px; font-size: 22px; }
.chart-header p { margin: 0; color: #91a6bd; }
.range-select { width: 118px; }
.summary-row { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px; }
.summary-row > div { padding: 12px 14px; border: 1px solid rgba(148,163,184,.14); border-radius: 12px; background: rgba(15,23,42,.58); }
.summary-row span, .summary-row small { display: block; color: #91a6bd; font-size: 12px; }
.summary-row strong { display: block; margin: 4px 0 1px; font-size: 22px; }
.chart-panel { position: relative; min-height: 300px; }
.chart { width: 100%; height: 100%; min-height: 300px; }
.chart.hidden { visibility: hidden; }
.chart-state { position: absolute; inset: 0; display: grid; place-items: center; color: #7890a8; }
.breakdown { display: grid; grid-template-columns: auto minmax(0, 1fr); gap: 10px 18px; align-items: start; padding-top: 14px; border-top: 1px solid rgba(148,163,184,.12); }
.breakdown-tabs { display: flex; padding: 3px; border-radius: 10px; background: rgba(15,23,42,.72); }
.breakdown-tabs button { padding: 7px 11px; border: 0; border-radius: 8px; color: #7890a8; background: transparent; cursor: pointer; }
.breakdown-tabs button.active { color: #e0f2fe; background: rgba(14,165,233,.18); }
.breakdown-list { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 8px; }
.breakdown-list article { padding: 8px 10px; border-radius: 9px; background: rgba(30,41,59,.44); }
.breakdown-list article > div:first-child { display: flex; justify-content: space-between; gap: 10px; font-size: 12px; }
.breakdown-list strong { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.breakdown-list span { color: #7dd3fc; }
.meter { height: 3px; margin-top: 7px; overflow: hidden; border-radius: 2px; background: rgba(148,163,184,.13); }
.meter i { display: block; height: 100%; border-radius: inherit; background: linear-gradient(90deg, #628cb0, #d6b564); }
.no-breakdown { color: #7890a8; font-size: 12px; }
.usage-note { grid-column: 2; margin: 0; color: #6f849a; font-size: 11px; }
@media (max-width: 760px) { .summary-row { grid-template-columns: repeat(2, 1fr); } .breakdown { grid-template-columns: 1fr; } .usage-note { grid-column: 1; } }

.cli-model-panel {
  margin-top: 18px;
  padding: 16px 18px;
  border: 1px solid rgba(var(--command-gold-rgb), .28);
  border-radius: 14px;
  background: rgba(255, 255, 255, .55);
}

.cli-model-head h3 {
  margin: 0;
  font-size: 15px;
  color: var(--command-ink);
}

.cli-model-head p {
  margin: 4px 0 14px;
  font-size: 12px;
  color: var(--command-ink-soft);
}

.cli-group + .cli-group {
  margin-top: 14px;
  padding-top: 14px;
  border-top: 1px dashed rgba(var(--command-gold-rgb), .22);
}

.cli-group-head {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  gap: 12px;
  color: var(--command-ink);
}

.cli-group-head span {
  font-size: 12px;
  color: var(--command-ink-soft);
}

.cli-group-meter {
  height: 6px;
  margin: 8px 0 10px;
  border-radius: 999px;
  background: rgba(var(--command-blue-rgb), .12);
  overflow: hidden;
}

.cli-group-meter i {
  display: block;
  height: 100%;
  border-radius: 999px;
  background: linear-gradient(90deg, var(--command-blue), var(--command-gold));
}

.model-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 90px minmax(0, 200px);
  gap: 10px;
  align-items: baseline;
  padding: 4px 0;
  font-size: 12px;
}

.model-name {
  color: var(--command-ink);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.model-total {
  color: var(--command-ink);
  font-weight: 600;
  text-align: right;
}

.model-split {
  color: var(--command-ink-soft);
  text-align: right;
}
</style>
