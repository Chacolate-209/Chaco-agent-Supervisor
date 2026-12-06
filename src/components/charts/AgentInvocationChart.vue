<template>
  <div class="agent-usage-chart">
    <header class="chart-header">
      <div><h2>角色调用</h2><p>按角色查看调用次数、完成情况和使用的 CLI。</p></div>
      <button type="button" class="refresh-button" :disabled="loading" @click="loadData">{{ loading ? '加载中…' : '刷新' }}</button>
    </header>
    <div class="summary-row">
      <div><span>总调用</span><strong>{{ summary.total_runs || 0 }}</strong></div>
      <div><span>有记录角色</span><strong>{{ summary.role_count || 0 }}</strong></div>
      <div><span>已完成</span><strong>{{ summary.completed || 0 }}</strong></div>
      <div><span>失败</span><strong class="danger">{{ summary.failed || 0 }}</strong></div>
    </div>
    <div ref="chartRef" class="chart"></div>
    <div class="role-list">
      <article v-for="role in roles" :key="role.agent_id" class="role-row">
        <div><strong>{{ role.agent_name }}</strong><small>{{ providerText(role.providers) }}</small></div>
        <span>{{ role.total }} 次</span>
      </article>
      <div v-if="!loading && !roles.length" class="empty">尚无角色调用记录。</div>
    </div>
  </div>
</template>

<script setup>
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import * as echarts from 'echarts'
import { getRoleInvocationStatistics } from '@/api/agentWorkbench'
import { axisCategoryDark, axisValueDark, tooltipDark } from './chartTheme'

const props = defineProps({ isDetailed: { type: Boolean, default: false } })
const chartRef = ref(null)
const loading = ref(false)
const roles = ref([])
const summary = ref({})
let chart = null

const providerText = (providers = {}) => Object.entries(providers).sort((a, b) => b[1] - a[1]).map(([name, count]) => `${name} ${count}`).join(' · ') || '暂无 CLI 记录'
const renderChart = () => {
  if (!chart) return
  const rows = roles.value.slice(0, 12).reverse()
  chart.setOption({
    tooltip: { ...tooltipDark, trigger: 'axis', axisPointer: { type: 'shadow' } },
    grid: { left: 16, right: 30, top: 12, bottom: 12, containLabel: true },
    xAxis: { type: 'value', minInterval: 1, ...axisValueDark },
    yAxis: { type: 'category', data: rows.map((item) => item.agent_name), ...axisCategoryDark },
    series: [
      { name: '完成', type: 'bar', stack: 'runs', barWidth: 18, data: rows.map((item) => item.completed || 0), itemStyle: { color: '#628cb0', borderRadius: [5, 0, 0, 5] } },
      { name: '失败', type: 'bar', stack: 'runs', barWidth: 18, data: rows.map((item) => item.failed || 0), itemStyle: { color: '#d6b564', borderRadius: [0, 5, 5, 0] } }
    ]
  }, true)
}
const loadData = async () => {
  loading.value = true
  try {
    const data = await getRoleInvocationStatistics()
    roles.value = Array.isArray(data?.roles) ? data.roles : []
    summary.value = data?.summary || {}
    await nextTick()
    renderChart()
  } catch (error) {
    console.error('获取角色调用统计失败', error)
    roles.value = []
    summary.value = {}
    renderChart()
  } finally { loading.value = false }
}
watch(() => props.isDetailed, () => nextTick(() => chart?.resize()))
onMounted(async () => { chart = echarts.init(chartRef.value); await loadData(); window.addEventListener('resize', chart.resize) })
onBeforeUnmount(() => { if (chart) { window.removeEventListener('resize', chart.resize); chart.dispose() } })
</script>

<style lang="less" scoped>
.agent-usage-chart { height: 100%; min-height: 0; display: grid; grid-template-rows: auto auto minmax(260px, 1fr) auto; gap: 18px; color: #e8f3ff; }
.chart-header { display: flex; justify-content: space-between; gap: 16px; align-items: flex-start; }
.chart-header h2 { margin: 0 0 5px; font-size: 22px; }
.chart-header p { margin: 0; color: #91a6bd; }
.refresh-button { border: 1px solid rgba(56,189,248,.28); border-radius: 10px; padding: 8px 14px; color: #c9efff; background: rgba(14,165,233,.1); cursor: pointer; }
.summary-row { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px; }
.summary-row div { padding: 12px 14px; border-radius: 12px; background: rgba(15,23,42,.58); border: 1px solid rgba(148,163,184,.14); }
.summary-row span { display: block; color: #91a6bd; font-size: 12px; }
.summary-row strong { display: block; margin-top: 4px; font-size: 22px; }
.summary-row .danger { color: #d6b564; }
.chart { width: 100%; min-height: 280px; }
.role-list { display: flex; gap: 8px; overflow-x: auto; padding-bottom: 4px; }
.role-row { flex: 0 0 190px; display: flex; justify-content: space-between; gap: 10px; padding: 10px 12px; border-radius: 10px; background: rgba(30,41,59,.46); }
.role-row div { min-width: 0; }
.role-row strong, .role-row small { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.role-row small { margin-top: 4px; color: #7f96ad; font-size: 11px; }
.role-row > span { color: #7dd3fc; white-space: nowrap; }
.empty { color: #7f96ad; padding: 16px; }
@media (max-width: 760px) { .summary-row { grid-template-columns: repeat(2, 1fr); } }
</style>
