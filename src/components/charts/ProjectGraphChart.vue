<template>
  <div class="project-graph">
    <header class="graph-header">
      <div class="graph-heading">
        <div class="eyebrow-row">
          <span>PROJECT MEMORY</span>
          <i :class="`project-state project-state--${graph.project?.status || 'active'}`"></i>
          <small>{{ projectStatusLabel }}</small>
        </div>
        <h2>项目经验图谱</h2>
        <p>项目过程保留在图谱中；只有主动确认的经验才会进入全局偏好记忆。</p>
        <p v-if="pendingSyncCount" class="sync-warning">有 {{ pendingSyncCount }} 项任务记录等待同步，系统会自动重试。</p>
      </div>
      <div class="graph-actions">
        <label class="project-picker">
          <span>当前项目</span>
          <select v-model="projectId" :disabled="loading" @change="loadGraph({ preserveSelection: false })">
            <option v-for="project in projects" :key="project.project_id" :value="project.project_id">
              {{ project.title }} · {{ formatDate(project.updated_at) }}
            </option>
          </select>
        </label>
        <button class="icon-button" type="button" :disabled="syncing" title="从任务记录同步" @click="syncAndReload">
          <span :class="{ spinning: syncing }">↻</span>
        </button>
      </div>
    </header>

    <div v-if="projects.length" class="summary-strip" aria-label="项目图谱概览">
      <button type="button" :class="{ active: reviewFilter === 'all' }" @click="reviewFilter = 'all'">
        <strong>{{ graph.tasks?.length || 0 }}</strong><span>任务</span>
      </button>
      <button type="button" :class="{ active: reviewFilter === 'candidate' }" @click="reviewFilter = 'candidate'">
        <strong>{{ candidateCount }}</strong><span>自动记录</span>
      </button>
      <button type="button" :class="{ active: reviewFilter === 'kept' }" @click="reviewFilter = 'kept'">
        <strong>{{ keptCount }}</strong><span>可用记录</span>
      </button>
      <button type="button" :class="{ active: reviewFilter === 'memory' }" @click="reviewFilter = 'memory'">
        <strong>{{ promotedCount }}</strong><span>偏好记忆</span>
      </button>
      <div class="summary-note"><span>{{ visibleNodeCount }}/{{ graph.nodes?.length || 0 }}</span><small>当前显示</small></div>
    </div>

    <div v-if="projects.length" class="graph-layout">
      <section class="graph-stage" aria-label="项目关系图">
        <header class="stage-toolbar">
          <div class="filter-group" aria-label="节点状态筛选">
            <button v-for="filter in reviewFilters" :key="filter.value" type="button" :class="{ active: reviewFilter === filter.value }" @click="reviewFilter = filter.value">{{ filter.label }}</button>
          </div>
          <div class="stage-tools">
            <select v-model="typeFilter" aria-label="节点类型筛选">
              <option value="all">全部类型</option>
              <option v-for="(label, value) in typeLabels" :key="value" :value="value">{{ label }}</option>
            </select>
            <label class="node-search"><span>⌕</span><input v-model.trim="searchQuery" type="search" placeholder="查找节点" aria-label="查找图谱节点" /></label>
            <button class="fit-button" type="button" title="重新整理图谱" @click="resetGraph">⌖</button>
          </div>
        </header>

        <div class="canvas-wrap">
          <div ref="chartRef" class="chart"></div>
          <div v-if="loading" class="chart-mask"><span></span><p>正在整理项目关系</p></div>
          <div v-else-if="hasActiveFilter && visibleNodeCount === 0" class="chart-empty"><strong>没有符合条件的记录</strong><button type="button" @click="clearFilters">清除筛选</button></div>
          <div class="graph-legend" aria-hidden="true">
            <span v-for="item in legendItems" :key="item.label"><i :style="{ '--legend-color': item.color }"></i>{{ item.label }}</span>
          </div>
          <div class="canvas-hint">拖动节点 · 滚轮缩放 · 点击查看详情</div>
        </div>
      </section>

      <aside class="node-detail" :class="{ 'node-detail--note': selected?.kind === 'note' }">
        <template v-if="selected">
          <header class="detail-header">
            <div>
              <span class="detail-type">{{ selectedType }}</span>
              <span v-if="selected.kind === 'note'" :class="`state state--${selected.review_status}`">{{ reviewLabel(selected.review_status) }}</span>
            </div>
            <button v-if="selected.kind !== 'project'" type="button" title="返回项目概览" @click="selectProject">×</button>
          </header>

          <template v-if="selected.kind === 'note'">
            <label class="field-label" for="project-node-title">节点标题</label>
            <input id="project-node-title" v-model="draftTitle" class="title-input" maxlength="120" />
            <div class="detail-context"><span>{{ parentTaskTitle }}</span><span>{{ formatDate(selected.updated_at) }}</span></div>
            <label class="field-label" for="project-node-content">记录内容</label>
            <textarea id="project-node-content" v-model="draftContent" rows="9"></textarea>

            <details v-if="selected.evidence" class="evidence-box"><summary>查看产生依据</summary><p>{{ selected.evidence }}</p></details>

            <div class="memory-state" :class="{ active: selected.promoted_to_work, disabled: !canPromote }">
              <i></i><div><strong>{{ memoryStateTitle }}</strong><span>{{ memoryStateDescription }}</span></div>
            </div>

            <p v-if="actionMessage" class="action-message" :class="{ error: actionError }">{{ actionMessage }}</p>
            <div class="detail-buttons">
              <button type="button" :disabled="actionLoading || !hasDraftContent" @click="review('update')">保存修改</button>
              <button v-if="canPromote && !selected.promoted_to_work" type="button" class="primary" :disabled="actionLoading || !hasDraftContent" @click="review('promote')">加入偏好记忆</button>
              <button v-else-if="canPromote && selected.promoted_to_work" type="button" class="memory-remove" :disabled="actionLoading" @click="review('unpromote')">移出偏好记忆</button>
              <button type="button" class="danger" :disabled="actionLoading" @click="removeNode">删除节点</button>
            </div>
          </template>

          <template v-else-if="selected.kind === 'task'">
            <h3>{{ selected.title || '未命名任务' }}</h3>
            <p class="detail-copy">{{ selected.user_goal || '未记录任务目标' }}</p>
            <dl>
              <dt>状态</dt><dd><span :class="`task-status task-status--${selected.status}`">{{ taskStatusLabel(selected.status) }}</span></dd>
              <dt>执行智能体</dt><dd>{{ selected.agent_slot_id || '主管' }}</dd>
              <dt>经验节点</dt><dd>{{ selectedTaskNodeCount }}</dd>
              <dt>更新时间</dt><dd>{{ formatDateTime(selected.updated_at) }}</dd>
            </dl>
          </template>

          <template v-else>
            <h3>{{ graph.project?.title || '工作项目' }}</h3>
            <p class="detail-copy">{{ graph.project?.summary || '该主管会话下的任务、决策、经验和交付记录。' }}</p>
            <dl>
              <dt>任务</dt><dd>{{ graph.tasks?.length || 0 }}</dd>
              <dt>图谱节点</dt><dd>{{ graph.nodes?.length || 0 }}</dd>
              <dt>自动记录</dt><dd>{{ candidateCount }}</dd>
              <dt>更新时间</dt><dd>{{ formatDateTime(graph.project?.updated_at) }}</dd>
            </dl>
            <label class="project-status"><span>项目状态</span><select :value="graph.project?.status || 'active'" :disabled="actionLoading" @change="changeProjectStatus($event.target.value)"><option value="active">进行中</option><option value="completed">已完成</option><option value="archived">已归档</option></select></label>
          </template>
        </template>
        <div v-else class="empty-detail">点击节点查看详情</div>
      </aside>
    </div>

    <div v-else-if="!loading" class="empty">
      <span>◇</span><strong>还没有工作项目</strong><p>完成一次主管调度后，项目、任务和经验节点会自动出现在这里。</p><button type="button" :disabled="syncing" @click="syncAndReload">重新同步</button>
    </div>
  </div>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import * as echarts from 'echarts'
import { projectMemoryAPI } from '@/api/projectMemory'

const chartRef = ref(null)
const projects = ref([])
const projectId = ref('')
const graph = ref({ project: null, tasks: [], nodes: [] })
const selected = ref(null)
const draftTitle = ref('')
const draftContent = ref('')
const loading = ref(false)
const syncing = ref(false)
const pendingSyncCount = ref(0)
const actionLoading = ref(false)
const actionMessage = ref('')
const actionError = ref(false)
const reviewFilter = ref('all')
const typeFilter = ref('all')
const searchQuery = ref('')
let chart = null
let resizeObserver = null

const typeLabels = {
  decision: '关键决策', effective_practice: '已验证做法', innovation: '创新点',
  user_preference: '用户反馈', work_lesson: '工作心得', risk: '风险修正',
  followup: '后续事项', artifact: '重要交付'
}
const reviewFilters = [
  { value: 'all', label: '全部' }, { value: 'candidate', label: '自动记录' },
  { value: 'kept', label: '可用记录' }, { value: 'memory', label: '偏好记忆' }
]
const palette = { project: '#65c7f2', task: '#65e2cf', experience: '#d6b564', feedback: '#b8a4ff', risk: '#fb7185', delivery: '#91a6bd' }
const legendItems = [
  { label: '项目', color: palette.project }, { label: '任务', color: palette.task },
  { label: '经验', color: palette.experience }, { label: '反馈/创新', color: palette.feedback },
  { label: '风险', color: palette.risk }, { label: '交付/后续', color: palette.delivery }
]
const noteCategory = { decision: 2, effective_practice: 2, innovation: 3, user_preference: 3, work_lesson: 2, risk: 4, followup: 5, artifact: 5 }
const categoryColors = [palette.project, palette.task, palette.experience, palette.feedback, palette.risk, palette.delivery]

const selectedType = computed(() => {
  if (selected.value?.kind === 'project') return '项目概览'
  if (selected.value?.kind === 'task') return '任务节点'
  return typeLabels[selected.value?.node_type] || '项目记录'
})
const candidateCount = computed(() => (graph.value.nodes || []).filter((item) => item.review_status === 'candidate').length)
const keptCount = computed(() => (graph.value.nodes || []).filter((item) => item.review_status === 'kept' && !item.promoted_to_work).length)
const promotedCount = computed(() => (graph.value.nodes || []).filter((item) => item.promoted_to_work).length)
const canPromote = computed(() => ['decision', 'effective_practice', 'innovation', 'user_preference', 'work_lesson', 'risk'].includes(selected.value?.node_type))
const hasDraftContent = computed(() => Boolean(draftTitle.value.trim() && draftContent.value.trim()))
const parentTask = computed(() => (graph.value.tasks || []).find((item) => item.task_id === selected.value?.task_id))
const parentTaskTitle = computed(() => parentTask.value?.title || '未关联任务')
const selectedTaskNodeCount = computed(() => (graph.value.nodes || []).filter((item) => item.task_id === selected.value?.task_id).length)
const projectStatusLabel = computed(() => ({ active: '进行中', completed: '已完成', archived: '已归档' }[graph.value.project?.status] || '进行中'))
const memoryStateTitle = computed(() => !canPromote.value ? '仅保留在项目图谱' : selected.value?.promoted_to_work ? '已用于偏好记忆' : '尚未进入偏好记忆')
const memoryStateDescription = computed(() => !canPromote.value ? '后续事项和交付物不会作为偏好注入。' : selected.value?.promoted_to_work ? '相似任务可能会召回这条经验。' : '确认后才会影响后续相似任务。')

const reviewLabel = (status) => ({ candidate: '自动记录', kept: '可用', ignored: '已忽略' }[status] || '未标记')
const taskStatusLabel = (status) => ({ running: '执行中', completed: '已完成', failed: '失败', pending: '等待中' }[status] || status || '未知')
const formatDate = (value) => String(value || '').slice(0, 10) || '未记录日期'
const formatDateTime = (value) => {
  const raw = String(value || '').trim()
  return raw ? raw.replace('T', ' ').replace('Z', '').slice(0, 16) : '未记录'
}
const compactText = (value, limit = 14) => {
  const text = String(value || '').replace(/\s+/g, ' ').trim()
  return text.length > limit ? `${text.slice(0, limit)}…` : text
}
const escapeHtml = (value) => String(value || '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#039;')

const filteredNodes = computed(() => {
  const query = searchQuery.value.toLowerCase()
  return (graph.value.nodes || []).filter((node) => {
    if (reviewFilter.value === 'candidate' && node.review_status !== 'candidate') return false
    if (reviewFilter.value === 'kept' && (node.review_status !== 'kept' || node.promoted_to_work)) return false
    if (reviewFilter.value === 'memory' && !node.promoted_to_work) return false
    if (typeFilter.value !== 'all' && node.node_type !== typeFilter.value) return false
    if (query && !`${node.title || ''} ${node.content || ''} ${typeLabels[node.node_type] || ''}`.toLowerCase().includes(query)) return false
    return true
  })
})
const visibleNodeCount = computed(() => filteredNodes.value.length)
const hasActiveFilter = computed(() => reviewFilter.value !== 'all' || typeFilter.value !== 'all' || Boolean(searchQuery.value))
const visibleTasks = computed(() => {
  const tasks = graph.value.tasks || []
  if (!hasActiveFilter.value) return tasks
  const taskIds = new Set(filteredNodes.value.map((item) => item.task_id))
  const query = searchQuery.value.toLowerCase()
  return tasks.filter((task) => taskIds.has(task.task_id) || (query && `${task.title || ''} ${task.user_goal || ''}`.toLowerCase().includes(query)))
})

const noteStatusText = (note) => note.promoted_to_work ? '偏好记忆' : reviewLabel(note.review_status)
const nodeColor = (note) => categoryColors[noteCategory[note.node_type] ?? 5]
const noteStyle = (note) => ({
  color: echarts.color.modifyAlpha(nodeColor(note), note.review_status === 'candidate' ? 0.2 : 0.3),
  borderColor: note.promoted_to_work ? '#f6c85f' : (note.review_status === 'candidate' ? '#e6b85c' : nodeColor(note)),
  borderWidth: note.promoted_to_work ? 3 : 1.4,
  borderType: note.review_status === 'candidate' ? 'dashed' : 'solid',
  shadowBlur: note.promoted_to_work ? 16 : 7,
  shadowColor: note.promoted_to_work ? 'rgba(246,200,95,.34)' : echarts.color.modifyAlpha(nodeColor(note), 0.15)
})

const buildGraphData = () => {
  if (!graph.value.project) return { data: [], links: [] }
  const data = []
  const links = []
  const rootId = `project:${graph.value.project.project_id}`
  data.push({
    id: rootId, name: graph.value.project.title, kind: 'project', symbol: 'roundRect', symbolSize: [174, 62], category: 0,
    itemStyle: {
      color: new echarts.graphic.LinearGradient(0, 0, 1, 1, [{ offset: 0, color: 'rgba(49,128,166,.72)' }, { offset: 1, color: 'rgba(15,44,68,.92)' }]),
      borderColor: palette.project, borderWidth: 2, shadowBlur: 22, shadowColor: 'rgba(101,199,242,.24)'
    },
    labelText: `{root|${compactText(graph.value.project.title, 16)}}\n{meta|${projectStatusLabel.value} · ${graph.value.tasks?.length || 0} 项任务}`,
    raw: { ...graph.value.project, kind: 'project' }
  })
  visibleTasks.value.forEach((task) => {
    const id = `task:${task.task_id}`
    data.push({
      id, name: task.title, kind: 'task', symbol: 'roundRect', symbolSize: [146, 54], category: 1,
      itemStyle: { color: 'rgba(29,94,94,.78)', borderColor: palette.task, borderWidth: 1.5, shadowBlur: 10, shadowColor: 'rgba(101,226,207,.16)' },
      labelText: `{title|${compactText(task.title, 14)}}\n{meta|${taskStatusLabel(task.status)} · ${filteredNodes.value.filter((note) => note.task_id === task.task_id).length} 条记录}`,
      raw: { ...task, kind: 'task' }
    })
    links.push({ source: rootId, target: id, lineStyle: { width: 1.7, opacity: 0.5, color: palette.task } })
  })
  const visibleTaskIds = new Set(visibleTasks.value.map((item) => item.task_id))
  filteredNodes.value.forEach((note) => {
    if (!visibleTaskIds.has(note.task_id)) return
    const id = `note:${note.node_id}`
    data.push({
      id, name: note.title, kind: 'note', symbol: 'roundRect', symbolSize: [140, 50], category: noteCategory[note.node_type] ?? 5,
      itemStyle: noteStyle(note),
      labelText: `{title|${compactText(note.title, 15)}}\n{meta|${typeLabels[note.node_type] || '项目记录'} · ${noteStatusText(note)}}`,
      raw: { ...note, kind: 'note' }
    })
    links.push({ source: `task:${note.task_id}`, target: id, lineStyle: { width: note.promoted_to_work ? 1.8 : 1.1, opacity: note.promoted_to_work ? 0.72 : 0.34, color: nodeColor(note) } })
  })
  return { data, links }
}

const renderChart = () => {
  if (!chart || !graph.value.project) return
  const { data, links } = buildGraphData()
  chart.setOption({
    animationDuration: 520, animationDurationUpdate: 360,
    tooltip: {
      trigger: 'item', confine: true, backgroundColor: 'rgba(6,17,29,.96)', borderColor: 'rgba(101,199,242,.35)',
      textStyle: { color: '#dceeff', fontSize: 12 }, extraCssText: 'max-width:320px;box-shadow:0 14px 34px rgba(0,0,0,.34);border-radius:10px;',
      formatter: (params) => {
        if (params.dataType !== 'node') return ''
        const item = params.data.raw || {}
        const type = item.kind === 'project' ? '项目' : item.kind === 'task' ? '任务' : (typeLabels[item.node_type] || '项目记录')
        const body = item.kind === 'note' ? item.content : (item.user_goal || item.summary || '')
        return `<div class="graph-tip"><b>${escapeHtml(item.title || item.name || params.data.name)}</b><small>${escapeHtml(type)}</small><p>${escapeHtml(compactText(body, 90))}</p></div>`
      }
    },
    series: [{
      type: 'graph', layout: 'force', roam: true, draggable: true, cursor: 'pointer', focusNodeAdjacency: true,
      data, links, categories: legendItems.map((item) => ({ name: item.label, itemStyle: { color: item.color } })),
      force: { repulsion: 520, edgeLength: [105, 185], gravity: 0.06, friction: 0.68 },
      label: {
        show: true, formatter: (params) => params.data.labelText, lineHeight: 17,
        rich: {
          root: { color: '#f1fbff', fontSize: 13, fontWeight: 700, width: 148, align: 'center', overflow: 'truncate' },
          title: { color: '#e8f3ff', fontSize: 11, fontWeight: 600, width: 118, align: 'center', overflow: 'truncate' },
          meta: { color: '#8ca7b9', fontSize: 9, width: 124, align: 'center', overflow: 'truncate' }
        }
      },
      lineStyle: { color: 'source', opacity: 0.34, curveness: 0.04 },
      emphasis: { focus: 'adjacency', scale: 1.08, label: { color: '#ffffff' }, lineStyle: { opacity: 0.9, width: 2.4 } }
    }]
  }, true)
}

const setSelected = (item) => {
  selected.value = item
  draftTitle.value = item?.kind === 'note' ? (item.title || '') : ''
  draftContent.value = item?.kind === 'note' ? (item.content || '') : ''
  actionMessage.value = ''
  actionError.value = false
}
const selectProject = () => setSelected(graph.value.project ? { ...graph.value.project, kind: 'project' } : null)
const selectNode = (params) => {
  if (params.dataType !== 'node') return
  setSelected(params.data.raw)
  chart?.dispatchAction({ type: 'downplay', seriesIndex: 0 })
  chart?.dispatchAction({ type: 'highlight', seriesIndex: 0, dataIndex: params.dataIndex })
}
const restoreSelected = (previous) => {
  if (!previous || previous.kind === 'project') return selectProject()
  const collection = previous.kind === 'task' ? graph.value.tasks : graph.value.nodes
  const key = previous.kind === 'task' ? 'task_id' : 'node_id'
  const match = (collection || []).find((item) => item[key] === previous[key])
  if (match) setSelected({ ...match, kind: previous.kind })
  else selectProject()
}
const loadProjects = async () => {
  const result = await projectMemoryAPI.listProjects()
  projects.value = result?.projects || []
  if (!projects.value.some((item) => item.project_id === projectId.value)) projectId.value = projects.value[0]?.project_id || ''
}
const loadSyncStatus = async () => {
  try {
    const result = await projectMemoryAPI.syncStatus(projectId.value ? { project_id: projectId.value } : {})
    pendingSyncCount.value = Number(result?.pending_count || 0)
  } catch { pendingSyncCount.value = 0 }
}
const loadGraph = async ({ preserveSelection = true } = {}) => {
  if (!projectId.value) { graph.value = { project: null, tasks: [], nodes: [] }; setSelected(null); return }
  const previous = preserveSelection ? selected.value : null
  loading.value = true
  try {
    graph.value = await projectMemoryAPI.getGraph(projectId.value)
    await loadSyncStatus()
    restoreSelected(previous)
    await nextTick()
    renderChart()
  } finally { loading.value = false }
}
const syncAndReload = async () => {
  syncing.value = true
  try { await projectMemoryAPI.sync(); await loadProjects(); await loadSyncStatus(); await loadGraph({ preserveSelection: true }) }
  finally { syncing.value = false }
}
const review = async (action) => {
  if (!selected.value?.node_id || actionLoading.value) return
  actionLoading.value = true
  actionMessage.value = ''
  try {
    await projectMemoryAPI.reviewNode(selected.value.node_id, { action, title: draftTitle.value.trim(), content: draftContent.value.trim() })
    const successMessage = action === 'promote' ? '已加入偏好记忆' : action === 'unpromote' ? '已移出偏好记忆' : '节点已保存'
    await loadGraph({ preserveSelection: true })
    await loadProjects()
    actionMessage.value = successMessage
    actionError.value = false
  } catch (error) {
    actionMessage.value = error?.response?.data?.error || error?.message || '操作失败，请稍后重试'
    actionError.value = true
  } finally { actionLoading.value = false }
}
const removeNode = async () => {
  if (!selected.value?.node_id || actionLoading.value || !window.confirm(`删除“${selected.value.title}”？这会同时停用对应的偏好记忆。`)) return
  actionLoading.value = true
  try { await projectMemoryAPI.deleteNode(selected.value.node_id); selectProject(); await loadGraph({ preserveSelection: false }); await loadProjects() }
  finally { actionLoading.value = false }
}
const changeProjectStatus = async (status) => {
  if (!projectId.value || actionLoading.value) return
  actionLoading.value = true
  try { await projectMemoryAPI.updateProject(projectId.value, { status }); await loadGraph({ preserveSelection: true }); await loadProjects() }
  finally { actionLoading.value = false }
}
const resetGraph = () => renderChart()
const clearFilters = () => { reviewFilter.value = 'all'; typeFilter.value = 'all'; searchQuery.value = '' }
const resize = () => chart?.resize()

watch([reviewFilter, typeFilter, searchQuery], () => nextTick(renderChart))
onMounted(async () => {
  chart = echarts.init(chartRef.value)
  chart.on('click', selectNode)
  resizeObserver = new ResizeObserver(resize)
  resizeObserver.observe(chartRef.value)
  window.addEventListener('resize', resize)
  loading.value = true
  try { await loadProjects(); await loadSyncStatus(); await loadGraph({ preserveSelection: false }) }
  finally { loading.value = false }
})
onBeforeUnmount(() => { window.removeEventListener('resize', resize); resizeObserver?.disconnect(); chart?.dispose() })
</script>

<style lang="less" scoped>
.project-graph { min-height: 660px; display: grid; grid-template-rows: auto auto 1fr; gap: 14px; color: #e8f3ff; }
.graph-header { display: flex; justify-content: space-between; align-items: flex-end; gap: 22px; }
.graph-heading { min-width: 0; }
.eyebrow-row { display: flex; align-items: center; gap: 7px; color: #628cb0; font-size: 10px; letter-spacing: .16em; }
.eyebrow-row small { color: #83a2b9; font-size: 10px; letter-spacing: .05em; }
.project-state { width: 6px; height: 6px; border-radius: 50%; background: #65e2cf; box-shadow: 0 0 9px currentColor; }
.project-state--completed { background: #7dd3fc; }.project-state--archived { background: #71869c; box-shadow: none; }
.graph-header h2 { margin: 7px 0 5px; font-size: 22px; letter-spacing: .02em; }
.graph-header p { margin: 0; color: #8195aa; font-size: 12px; }
.graph-header .sync-warning { margin-top: 6px; color: #eac36c; font-size: 11px; }
.graph-actions { display: flex; align-items: flex-end; gap: 8px; }
.project-picker { display: grid; gap: 5px; color: #628cb0; font-size: 10px; letter-spacing: .08em; }
.project-picker select, .stage-tools select, .project-status select { height: 35px; border: 1px solid rgba(101,199,242,.2); border-radius: 8px; color: #d8f3ff; background: #0b1b2a; outline: none; }
.project-picker select { width: 242px; padding: 0 30px 0 10px; }
.project-picker select:focus, .stage-tools select:focus, .project-status select:focus, .node-search:focus-within { border-color: rgba(101,199,242,.58); box-shadow: 0 0 0 2px rgba(101,199,242,.08); }
.icon-button, .fit-button { width: 35px; height: 35px; display: grid; place-items: center; border: 1px solid rgba(101,199,242,.22); border-radius: 8px; color: #aeeaff; background: rgba(14,165,233,.07); cursor: pointer; }
.spinning { display: block; animation: spin .8s linear infinite; }
@keyframes spin { to { transform: rotate(360deg); } }

.summary-strip { display: grid; grid-template-columns: repeat(4, minmax(88px, 124px)) 1fr; gap: 7px; padding: 8px; border: 1px solid rgba(125,211,252,.1); border-radius: 12px; background: rgba(5,14,25,.38); }
.summary-strip button, .summary-note { min-height: 48px; display: flex; align-items: baseline; gap: 7px; padding: 8px 11px; border: 1px solid transparent; border-radius: 8px; color: #8195aa; background: transparent; }
.summary-strip button { cursor: pointer; }.summary-strip button:hover, .summary-strip button.active { border-color: rgba(101,199,242,.18); background: rgba(101,199,242,.065); }
.summary-strip strong, .summary-note > span { color: #e8f3ff; font: 600 20px/1 ui-monospace, monospace; }
.summary-strip span, .summary-note small { font-size: 11px; }
.summary-note { justify-self: end; align-self: stretch; flex-direction: column; align-items: flex-end; justify-content: center; gap: 3px; }.summary-note > span { font-size: 12px; color: #83a2b9; }

.graph-layout { min-height: 570px; display: grid; grid-template-columns: minmax(0, 1fr) 310px; gap: 12px; }
.graph-stage, .node-detail { min-width: 0; min-height: 0; border: 1px solid rgba(125,211,252,.13); border-radius: 14px; background: rgba(5,14,25,.56); overflow: hidden; }
.graph-stage { display: grid; grid-template-rows: auto 1fr; }
.stage-toolbar { min-height: 48px; display: flex; align-items: center; justify-content: space-between; gap: 10px; padding: 7px 9px; border-bottom: 1px solid rgba(125,211,252,.09); background: rgba(9,23,38,.72); }
.filter-group { display: flex; gap: 4px; }
.filter-group button { height: 30px; padding: 0 10px; border: 1px solid transparent; border-radius: 7px; color: #7892a7; background: transparent; font-size: 11px; cursor: pointer; }
.filter-group button:hover, .filter-group button.active { color: #ccefff; border-color: rgba(101,199,242,.18); background: rgba(14,165,233,.09); }
.stage-tools { display: flex; gap: 6px; }.stage-tools select { width: 104px; padding: 0 7px; font-size: 11px; }
.node-search { height: 33px; width: 128px; display: flex; align-items: center; gap: 5px; padding: 0 8px; box-sizing: border-box; border: 1px solid rgba(101,199,242,.17); border-radius: 8px; color: #628cb0; background: #091927; }
.node-search input { min-width: 0; width: 100%; border: 0; outline: 0; color: #d8f3ff; background: transparent; font-size: 11px; }.node-search input::placeholder { color: #557086; }
.fit-button { width: 33px; height: 33px; }

.canvas-wrap { position: relative; min-height: 0; overflow: hidden; background: radial-gradient(circle at 50% 44%, rgba(31,89,116,.16), transparent 52%), linear-gradient(rgba(101,199,242,.023) 1px, transparent 1px), linear-gradient(90deg, rgba(101,199,242,.023) 1px, transparent 1px); background-size: auto, 28px 28px, 28px 28px; }
.chart { width: 100%; height: 570px; }
.chart-mask, .chart-empty { position: absolute; inset: 0; display: grid; place-content: center; justify-items: center; gap: 10px; color: #7892a7; background: rgba(5,14,25,.74); z-index: 3; }
.chart-mask span { width: 22px; height: 22px; border: 2px solid rgba(101,199,242,.2); border-top-color: #65c7f2; border-radius: 50%; animation: spin .8s linear infinite; }.chart-mask p { margin: 0; font-size: 11px; }
.chart-empty strong { color: #9fb1c4; font-size: 13px; }.chart-empty button { padding: 6px 11px; border: 1px solid rgba(101,199,242,.2); border-radius: 7px; color: #aeeaff; background: rgba(14,165,233,.08); cursor: pointer; }
.graph-legend { position: absolute; left: 12px; bottom: 12px; display: flex; flex-wrap: wrap; gap: 8px 12px; max-width: calc(100% - 160px); padding: 7px 9px; border: 1px solid rgba(125,211,252,.1); border-radius: 8px; color: #71869c; background: rgba(5,14,25,.72); backdrop-filter: blur(8px); font-size: 9px; pointer-events: none; }
.graph-legend span { display: inline-flex; align-items: center; gap: 4px; }.graph-legend i { width: 6px; height: 6px; border-radius: 2px; background: var(--legend-color); box-shadow: 0 0 6px var(--legend-color); }
.canvas-hint { position: absolute; right: 12px; bottom: 15px; color: #506a80; font-size: 9px; pointer-events: none; }

.node-detail { padding: 17px; box-sizing: border-box; overflow: auto; }
.detail-header { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-bottom: 13px; }.detail-header > div { display: flex; align-items: center; flex-wrap: wrap; gap: 7px; }
.detail-header > button { width: 25px; height: 25px; border: 0; border-radius: 6px; color: #71869c; background: rgba(148,163,184,.07); cursor: pointer; }
.detail-type { color: #7dd3fc; font-size: 10px; letter-spacing: .12em; }.state { padding: 3px 7px; border-radius: 999px; color: #9fb1c4; background: rgba(148,163,184,.1); font-size: 9px; }
.state--candidate { color: #eac36c; background: rgba(234,195,108,.09); }.state--kept { color: #81e6d9; background: rgba(129,230,217,.08); }
.node-detail h3 { margin: 8px 0 13px; font-size: 17px; line-height: 1.45; }
.field-label { display: block; margin: 12px 0 6px; color: #628cb0; font-size: 10px; letter-spacing: .08em; }
.title-input, .node-detail textarea { width: 100%; box-sizing: border-box; border: 1px solid rgba(125,211,252,.16); border-radius: 8px; color: #dceeff; background: rgba(12,27,43,.78); outline: none; }
.title-input { height: 36px; padding: 0 10px; font-weight: 600; }.node-detail textarea { min-height: 150px; resize: vertical; padding: 10px; line-height: 1.6; font-family: inherit; }
.title-input:focus, .node-detail textarea:focus { border-color: rgba(101,199,242,.48); box-shadow: 0 0 0 2px rgba(101,199,242,.07); }
.detail-context { display: flex; justify-content: space-between; gap: 8px; margin-top: 7px; color: #557086; font-size: 9px; }.detail-context span:first-child { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.evidence-box { margin-top: 10px; border: 1px solid rgba(148,163,184,.1); border-radius: 8px; color: #7892a7; background: rgba(15,23,42,.3); }.evidence-box summary { padding: 8px 10px; cursor: pointer; font-size: 10px; }.evidence-box p { margin: 0; padding: 0 10px 10px; color: #8fa6ba; font-size: 10px; line-height: 1.55; }
.memory-state { display: grid; grid-template-columns: 8px 1fr; gap: 9px; margin: 12px 0; padding: 10px; border: 1px solid rgba(125,211,252,.1); border-radius: 9px; background: rgba(15,23,42,.34); }.memory-state i { width: 7px; height: 7px; margin-top: 4px; border-radius: 50%; background: #53697c; }
.memory-state strong, .memory-state span { display: block; }.memory-state strong { color: #a7bacb; font-size: 11px; }.memory-state span { margin-top: 3px; color: #617b91; font-size: 9px; line-height: 1.45; }
.memory-state.active { border-color: rgba(246,200,95,.24); background: rgba(246,200,95,.045); }.memory-state.active i { background: #f6c85f; box-shadow: 0 0 9px rgba(246,200,95,.7); }.memory-state.active strong { color: #ffe3a0; }.memory-state.disabled { opacity: .7; }
.action-message { margin: 0 0 8px; color: #81e6d9; font-size: 10px; }.action-message.error { color: #fda4af; }
.detail-buttons { display: grid; grid-template-columns: 1fr 1fr; gap: 7px; }.detail-buttons button { min-height: 34px; padding: 7px 9px; border: 1px solid rgba(125,211,252,.18); border-radius: 8px; color: #ccefff; background: rgba(14,165,233,.07); font-size: 10px; cursor: pointer; }
.detail-buttons button:disabled { opacity: .4; cursor: default; }.detail-buttons .primary { border-color: rgba(246,200,95,.4); color: #ffe3a0; background: rgba(246,200,95,.08); }.detail-buttons .memory-remove { color: #d6c49d; }.detail-buttons .danger { color: #fda4af; background: rgba(244,63,94,.035); }
.detail-copy { color: #9aafc1; font-size: 12px; line-height: 1.7; }.node-detail dl { display: grid; grid-template-columns: 76px 1fr; gap: 10px; margin-top: 18px; color: #91a6bd; font-size: 11px; }.node-detail dt { color: #55738c; }.node-detail dd { margin: 0; word-break: break-word; }
.task-status { color: #81e6d9; }.task-status--failed { color: #fb7185; }.task-status--pending { color: #eac36c; }
.project-status { display: grid; gap: 7px; margin-top: 20px; color: #628cb0; font-size: 10px; }.project-status select { padding: 0 8px; }
.empty-detail { min-height: 330px; display: grid; place-items: center; color: #71869c; }
.empty { min-height: 400px; display: grid; place-content: center; justify-items: center; gap: 8px; color: #71869c; border: 1px dashed rgba(125,211,252,.15); border-radius: 14px; background: rgba(5,14,25,.38); }.empty > span { color: #65c7f2; font-size: 34px; }.empty strong { color: #b8cad8; }.empty p { max-width: 380px; margin: 0; text-align: center; font-size: 11px; line-height: 1.6; }.empty button { margin-top: 7px; padding: 7px 12px; border: 1px solid rgba(101,199,242,.22); border-radius: 8px; color: #aeeaff; background: rgba(14,165,233,.08); cursor: pointer; }
:deep(.graph-tip) { min-width: 170px; }.graph-tip b { display: block; color: #e8f3ff; }.graph-tip small { display: block; margin-top: 3px; color: #65c7f2; }.graph-tip p { max-width: 290px; margin: 7px 0 0; color: #91a6bd; line-height: 1.5; }
@media (max-width: 1120px) { .graph-layout { grid-template-columns: 1fr; }.node-detail { min-height: 250px; }.chart { height: 520px; } }
@media (max-width: 760px) { .graph-header { align-items: stretch; flex-direction: column; }.graph-actions, .project-picker select { width: 100%; }.project-picker { flex: 1; }.summary-strip { grid-template-columns: repeat(4, 1fr); }.summary-note { display: none; }.stage-toolbar { align-items: stretch; flex-direction: column; }.stage-tools { width: 100%; }.node-search { flex: 1; }.graph-legend { max-width: calc(100% - 24px); }.canvas-hint { display: none; } }
</style>
