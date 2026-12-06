<template>
  <div class="home-daily-report-panel">
    <div class="report-tabs">
      <button
        v-for="tab in reportTabs"
        :key="tab.key"
        class="report-tab"
        :class="{ active: activeTab === tab.key }"
        @click="switchTab(tab.key)"
      >{{ tab.label }}</button>
    </div>

    <template v-if="activeTab === 'daily'">
      <div class="panel-toolbar">
        <label class="date-filter">
          <span>报告日期</span>
          <input v-model="selectedDate" type="date" @change="fetchDailyReport" />
        </label>
        <a-button size="small" type="text" :loading="loading" @click="fetchDailyReport">刷新</a-button>
      </div>
      <div class="panel-hint daily-hint">所选日期是出报日，日报正文默认汇总前一日资料。</div>
      <div class="report-list">
        <div v-if="loading" class="report-loading">日报加载中...</div>
        <template v-else-if="reportItems.length > 0">
          <article v-for="item in reportItems" :key="item.key" class="report-item">
            <div class="report-date">{{ item.reportDate }}</div>
            <div class="report-meta">{{ item.sourceLabel }}</div>
            <div class="report-content">
              <template v-for="segment in item.segments" :key="segment.key">
                <span v-if="segment.type === 'text'" class="report-text">{{ segment.text }}</span>
                <br v-else-if="segment.type === 'newline'">
                <img
                  v-else-if="segment.type === 'sticker'"
                  :src="segment.src"
                  :alt="segment.alt"
                  class="report-sticker"
                  loading="lazy"
                  decoding="async"
                >
              </template>
            </div>
          </article>
        </template>
        <div v-else class="empty-state">{{ selectedDate }} 暂无日报数据</div>
      </div>
    </template>

    <template v-else>
      <div class="panel-toolbar">
        <span class="panel-hint">{{ activeTab === 'weekly' ? '周报列表' : '月报列表' }}</span>
        <div class="panel-toolbar-actions">
          <a-button size="small" type="text" :loading="periodicGenerating" @click="generatePeriodicReport">
            生成{{ activeTab === 'weekly' ? '周报' : '月报' }}
          </a-button>
          <a-button size="small" type="text" :loading="periodicLoading" @click="fetchPeriodicReports">刷新</a-button>
        </div>
      </div>
      <div class="report-list">
        <div v-if="periodicLoading" class="report-loading">加载中...</div>
        <template v-else-if="periodicReports.length > 0">
          <article v-for="item in periodicReports" :key="item.key" class="report-item">
            <div class="report-date">{{ item.period }}</div>
            <div class="report-meta">生成日期：{{ item.reportDate }}</div>
            <div class="report-content">
              <template v-for="segment in item.segments" :key="segment.key">
                <span v-if="segment.type === 'text'" class="report-text">{{ segment.text }}</span>
                <br v-else-if="segment.type === 'newline'">
                <img
                  v-else-if="segment.type === 'sticker'"
                  :src="segment.src"
                  :alt="segment.alt"
                  class="report-sticker"
                  loading="lazy"
                  decoding="async"
                >
              </template>
            </div>
          </article>
        </template>
        <div v-else class="empty-state">暂无{{ activeTab === 'weekly' ? '周报' : '月报' }}数据，点击“生成”创建</div>
      </div>
    </template>
  </div>
</template>

<script setup>
import { onMounted, ref, watch } from 'vue'
import { message } from 'ant-design-vue'
import api from '@/api'
import { buildMessageSegments } from '@/composables/useMessageFormat'

const props = defineProps({
  expanded: { type: Boolean, default: false }
})

const activeTab = ref('daily')
const reportTabs = [
  { key: 'daily', label: '日报' },
  { key: 'weekly', label: '周报' },
  { key: 'monthly', label: '月报' }
]

const selectedDate = ref('')
const loading = ref(false)
const reportItems = ref([])

const periodicReports = ref([])
const periodicLoading = ref(false)
const periodicGenerating = ref(false)
const buildReportSegments = (text, seed) =>
  buildMessageSegments(text, { seed })

const formatToday = () => {
  const now = new Date()
  const year = now.getFullYear()
  const month = String(now.getMonth() + 1).padStart(2, '0')
  const day = String(now.getDate()).padStart(2, '0')
  return `${year}-${month}-${day}`
}

const normalizeDailyReports = (records, fallbackDate) => {
  if (!Array.isArray(records)) return []

  return records
    .map((item, index) => {
      const reportDate = String(item?.report_date || item?.date || fallbackDate || '').trim()
      const sourceDate = String(item?.source_date || item?.materials?.source_date || '').trim()
      const content = String(item?.content || item?.data || '').trim()

      if (!content) {
        return null
      }

      let sourceLabel = '资料归属：旧记录未标注'
      if (sourceDate) {
        sourceLabel = `资料归属：${sourceDate}`
      } else if (item?.report_date) {
        sourceLabel = '资料归属：未标注'
      }

      const key = String(item?.generated_at || item?.id || `${reportDate}-${sourceDate || 'legacy'}-${index}`)

      return {
        key,
        reportDate: reportDate || fallbackDate || '未标注日期',
        sourceLabel,
        content,
        segments: buildReportSegments(content, `daily:${key}`)
      }
    })
    .filter(Boolean)
}

const normalizePeriodicReports = (records) => {
  if (!Array.isArray(records)) return []

  return records
    .map((item, index) => {
      const content = String(item?.content || item?.data || '').trim()
      if (!content) {
        return null
      }

      const period = String(
        item?.period ||
          [item?.start_date, item?.end_date].filter(Boolean).join(' ~ ') ||
          item?.report_date ||
          ''
      ).trim()

      const key = String(item?.generated_at || item?.id || `${period || 'periodic'}-${index}`)

      return {
        key,
        period: period || '未标注区间',
        reportDate: String(item?.report_date || item?.date || '未标注').trim() || '未标注',
        content,
        segments: buildReportSegments(content, `periodic:${key}`)
      }
    })
    .filter(Boolean)
}

const switchTab = (key) => {
  activeTab.value = key
  if (key === 'daily') {
    fetchDailyReport()
    return
  }
  fetchPeriodicReports()
}

const fetchDailyReport = async () => {
  if (!selectedDate.value) {
    selectedDate.value = formatToday()
  }

  try {
    loading.value = true
    const result = await api.get('/connect/getDailyReport', {
      params: { date: selectedDate.value }
    })
    const records = Array.isArray(result?.data)
      ? result.data
      : Array.isArray(result)
        ? result
        : []
    reportItems.value = normalizeDailyReports(records, selectedDate.value)
  } catch (error) {
    reportItems.value = []
    message.error('获取每日日报失败')
  } finally {
    loading.value = false
  }
}

const fetchPeriodicReports = async () => {
  try {
    periodicLoading.value = true
    const result = await api.get('/charts/periodic-reports', {
      params: { type: activeTab.value, limit: 10 }
    })
    const records = Array.isArray(result?.data)
      ? result.data
      : Array.isArray(result)
        ? result
        : []
    periodicReports.value = normalizePeriodicReports(records)
  } catch (error) {
    periodicReports.value = []
    message.error('获取报告失败')
  } finally {
    periodicLoading.value = false
  }
}

const generatePeriodicReport = async () => {
  try {
    periodicGenerating.value = true
    await api.post('/charts/periodic-reports/generate', { type: activeTab.value })
    message.success('报告已生成')
    await fetchPeriodicReports()
  } catch (error) {
    message.error('生成失败，请稍后重试')
  } finally {
    periodicGenerating.value = false
  }
}

watch(
  () => props.expanded,
  (value) => {
    if (!value) {
      return
    }

    if (activeTab.value === 'daily') {
      fetchDailyReport()
      return
    }

    fetchPeriodicReports()
  }
)

onMounted(() => {
  selectedDate.value = formatToday()
  fetchDailyReport()
})
</script>

<style scoped>
.home-daily-report-panel {
  height: 100%;
  display: flex;
  flex-direction: column;
  --panel-silver: rgba(230, 238, 248, 0.9);
  --panel-silver-soft: rgba(200, 210, 220, 0.6);
}

.report-tabs {
  display: flex;
  gap: 4px;
  margin-bottom: 8px;
}

.report-tab {
  flex: 1;
  padding: 5px 0;
  border: 1px solid rgba(215, 225, 235, 0.25);
  border-radius: 8px;
  background: rgba(255, 255, 255, 0.05);
  color: rgba(230, 238, 248, 0.7);
  font-size: 12px;
  cursor: pointer;
  transition: all 0.15s;
}

.report-tab:hover {
  background: rgba(255, 255, 255, 0.1);
  color: rgba(245, 250, 255, 0.9);
}

.report-tab.active {
  background: rgba(79, 195, 247, 0.2);
  border-color: rgba(79, 195, 247, 0.5);
  color: rgba(180, 230, 255, 0.95);
}

.panel-toolbar-actions {
  display: flex;
  gap: 4px;
}

.panel-hint {
  color: rgba(230, 238, 248, 0.75);
  font-size: 12px;
}

.daily-hint {
  margin-bottom: 8px;
  line-height: 1.5;
}

.panel-toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 8px;
  color: rgba(230, 238, 248, 0.78);
  font-size: 12px;
}

.panel-toolbar :deep(.ant-btn) {
  color: rgba(230, 238, 248, 0.78);
}

.panel-toolbar :deep(.ant-btn:hover) {
  color: rgba(255, 245, 210, 0.95);
  background: rgba(255, 235, 175, 0.14);
}

.date-filter {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  color: rgba(230, 238, 248, 0.76);
}

.date-filter input {
  border: 1px solid rgba(210, 222, 238, 0.34);
  border-radius: 10px;
  padding: 3px 8px;
  background: rgba(255, 255, 255, 0.08);
  color: rgba(245, 250, 255, 0.95);
  outline: none;
}

.date-filter input:focus {
  border-color: rgba(140, 198, 255, 0.75);
  box-shadow: 0 0 0 2px rgba(120, 185, 255, 0.2);
}

.report-list {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 10px;
  overflow: auto;
  padding-right: 4px;
}

.report-loading,
.empty-state {
  padding: 16px 12px;
  text-align: center;
  color: rgba(230, 238, 248, 0.72);
  background: linear-gradient(160deg, rgba(255, 255, 255, 0.08), rgba(255, 255, 255, 0.02));
  border: 1px dashed rgba(215, 225, 235, 0.4);
  border-radius: 12px;
}

.report-item {
  border-radius: 12px;
  border: 1px solid rgba(215, 225, 235, 0.28);
  background: var(--tech-metal-brush),
    radial-gradient(640px 180px at 10% 0%, rgba(135, 178, 236, 0.22), transparent 62%),
    rgba(255, 255, 255, 0.03);
  padding: 10px 12px;
  box-shadow: 0 12px 24px rgba(0, 0, 0, 0.28);
}

.report-date {
  font-size: 12px;
  color: rgba(225, 236, 250, 0.84);
  margin-bottom: 4px;
}

.report-meta {
  font-size: 12px;
  color: rgba(180, 214, 245, 0.72);
  margin-bottom: 8px;
}

.report-content {
  display: flow-root;
  font-size: 13px;
  line-height: 1.62;
  color: rgba(245, 250, 255, 0.92);
  white-space: normal;
  word-break: break-word;
}

.report-text {
  white-space: pre-wrap;
}

.report-sticker {
  float: right;
  display: block;
  width: clamp(46px, 7vw, 58px);
  height: clamp(46px, 7vw, 58px);
  margin: 0.1em 0 0.45em 0.9em;
  border-radius: 12px;
  object-fit: contain;
  pointer-events: none;
  clear: none;
  shape-outside: inset(0 round 12px);
  shape-margin: 0.45rem;
  filter: drop-shadow(0 6px 12px rgba(0, 0, 0, 0.18));
  opacity: 0.96;
}
</style>
