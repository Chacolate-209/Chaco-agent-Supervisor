<template>
  <div class="distributed-dev-page">
    <header class="dd-toolbar">
      <div>
        <PageBackLink />
        <div class="dd-toolbar__eyebrow">远程开发工作台</div>
        <div class="dd-toolbar__title-row">
          <h1>{{ currentJob?.title || '多主机开发流程' }}</h1>
          <span class="stage-chip">{{ activeStage.label }}</span>
        </div>
        <p>{{ currentJob?.goal || '创建项目后，按资料、需求、设计、拆分、执行的顺序推进。' }}</p>
      </div>
      <div class="dd-toolbar__actions">
        <button class="ghost-button" type="button" :disabled="loadingInventory" @click="loadInventory">
          <ReloadOutlined />
          刷新清单
        </button>
        <button class="ghost-button" type="button" :disabled="!currentJob" @click="openPath('.')">
          <FolderOpenOutlined />
          打开项目文件夹
        </button>
        <button class="ghost-button" type="button" @click="goRemoteDevices">
          <ArrowLeftOutlined />
          返回远程交流
        </button>
      </div>
    </header>

    <section class="status-strip">
      <article>
        <span>当前阶段</span>
        <strong>{{ currentJob ? `${activeStage.index}/${stages.length} ${activeStage.label}` : '未选择项目' }}</strong>
      </article>
      <article>
        <span>可分配目标</span>
        <strong>{{ availableTargetCount }} / {{ targets.length }}</strong>
      </article>
      <article>
        <span>子任务</span>
        <strong>{{ completedSubtaskCount }} 完成 / {{ blockedSubtaskCount }} 异常</strong>
      </article>
      <article>
        <span>文件</span>
        <strong>{{ workspaceFiles.length }} 项</strong>
      </article>
      <article :class="{ active: hasActiveBackgroundTask }">
        <span>后台任务</span>
        <strong>{{ hasActiveBackgroundTask ? `${backgroundTask.kind} · ${backgroundTask.status}` : '空闲' }}</strong>
      </article>
    </section>

    <main class="workflow-layout">
      <aside class="stage-rail">
        <section class="dd-panel">
          <div class="dd-panel__head">
            <div>
              <h2>流程</h2>
              <p>{{ targetSummary }}</p>
            </div>
          </div>
          <button
            v-for="stage in stages"
            :key="stage.key"
            class="stage-step"
            :class="stageStepClass(stage.key)"
            type="button"
            :disabled="!isStageAccessible(stage.key)"
            @click="selectStage(stage.key)"
          >
            <span class="stage-step__index">{{ stage.index }}</span>
            <div>
              <strong>{{ stage.label }}</strong>
              <em>{{ stageStatusLabel(stage.key) }}</em>
            </div>
          </button>
        </section>

        <section class="dd-panel">
          <div class="dd-panel__head">
            <div>
              <h2>项目</h2>
              <p>{{ jobs.length }} 个任务</p>
            </div>
            <button class="ghost-button small icon-button" type="button" :disabled="loadingJobs" @click="loadJobs" title="刷新项目">
              <ReloadOutlined />
            </button>
          </div>
          <div class="job-create">
            <input v-model="jobForm.title" type="text" placeholder="项目标题" />
            <textarea v-model="jobForm.goal" rows="3" placeholder="开发目标"></textarea>
            <button class="primary-button" type="button" :disabled="creatingJob || !canCreateJob" @click="handleCreateJob">
              <PlusOutlined />
              {{ creatingJob ? '创建中...' : '创建项目' }}
            </button>
          </div>
          <div class="job-list">
            <button
              v-for="job in jobs"
              :key="job.job_id"
              class="job-item"
              :class="{ active: currentJob?.job_id === job.job_id }"
              type="button"
              @click="loadJob(job.job_id)"
            >
              <strong>{{ job.title }}</strong>
              <span>{{ job.status }} · {{ job.subtask_count }} 项</span>
            </button>
          </div>
        </section>
      </aside>

      <section class="stage-main">
        <section class="dd-panel stage-card">
          <div class="dd-panel__head">
            <div>
              <h2>{{ activeStage.label }}</h2>
              <p>{{ activeStage.description }}</p>
            </div>
            <button class="primary-button" type="button" :disabled="!canRunStage" @click="handleStagePrimary">
              <PlayCircleOutlined />
              {{ runningStage ? '处理中...' : primaryActionLabel }}
            </button>
          </div>

          <div v-if="!currentJob" class="empty-box">
            <p>先创建或选择一个开发项目。</p>
          </div>
          <div v-else class="stage-content">
            <div class="stage-progress">
              <div>
                <span>流程进度</span>
                <strong>{{ currentStageHint }}</strong>
              </div>
              <div class="stage-progress__bar">
                <i :style="{ width: `${stageProgressPercent}%` }"></i>
              </div>
            </div>

            <div v-if="selectedStage === 'materials'" class="materials-box">
              <p>把需求文档、代码片段、截图、日志或参考文件放入当前项目的 materials 文件夹。</p>
              <div class="stage-actions">
                <button class="ghost-button" type="button" @click="openPath('materials')">
                  <FolderOpenOutlined />
                  打开资料文件夹
                </button>
                <button class="ghost-button" type="button" @click="refreshWorkspace">
                  <ReloadOutlined />
                  刷新文件
                </button>
              </div>
              <div v-if="materialsFiles.length" class="material-file-list">
                <button v-for="file in materialsFiles" :key="file.path" type="button" @click="handleFileClick(file)">
                  <FileTextOutlined />
                  <span>{{ file.path }}</span>
                  <em>{{ fileSizeLabel(file) }}</em>
                </button>
              </div>
              <div v-else class="empty-inline">materials 目录当前没有可展示文件。</div>
            </div>

            <div v-else-if="selectedStage === 'planning'" class="planning-box">
              <div v-if="latestPlanDraft" class="draft-summary">
                <strong>{{ latestPlanDraft.summary || '任务拆分草案' }}</strong>
                <span>{{ (latestPlanDraft.subtasks || []).length }} 项</span>
              </div>
              <div v-if="latestPlanDraft" class="stage-actions draft-actions">
                <button class="ghost-button" type="button" :disabled="!canRegeneratePlanDraft" @click="handleRegeneratePlanDraft">
                  重新生成任务计划
                </button>
                <span>不应用当前草案，按已确认资料重新拆分。</span>
              </div>
              <div v-if="latestPlanDraft" class="draft-list">
                <article v-for="item in latestPlanDraft.subtasks || []" :key="item.temp_id" class="draft-item">
                  <label>
                    <input v-model="selectedDraftTempIds" type="checkbox" :value="item.temp_id" />
                    <span>{{ item.temp_id }}</span>
                  </label>
                  <div>
                    <strong>{{ item.title }}</strong>
                    <p>{{ item.objective }}</p>
                    <small>{{ item.target_id || '未分配目标' }} · {{ item.acceptance || '无验收标准' }}</small>
                    <small v-if="item.validation">验证：{{ item.validation }}</small>
                  </div>
                </article>
              </div>
            </div>

            <div v-if="artifactContent" class="artifact-shell">
              <div class="artifact-shell__head">
                <span>{{ currentArtifactPath }}</span>
                <em>{{ currentArtifactStatusLabel }}</em>
              </div>
              <pre class="artifact-preview">{{ artifactContent }}</pre>
            </div>
            <div v-else-if="selectedStage !== 'materials'" class="empty-box">
              <p>当前阶段还没有生成产物。</p>
            </div>
          </div>
        </section>

        <section class="dd-panel feedback-panel">
          <div class="dd-panel__head">
            <div>
              <h2>修改意见</h2>
              <p>提交后会重写当前阶段产物，仍停留在当前阶段等待确认。</p>
            </div>
            <button class="ghost-button" type="button" :disabled="!canReviseStage" @click="handleReviseStage">
              <FileTextOutlined />
              {{ revisingStage ? '修改中...' : '提交修改' }}
            </button>
          </div>
          <textarea v-model="revisionText" rows="3" placeholder="例如：补充接口约束；删掉暂不做的功能；按后端优先重新设计"></textarea>
          <div class="stage-bottom-actions">
            <button class="ghost-button" type="button" :disabled="!currentArtifactPath" @click="openPath(currentArtifactPath)">
              <FileTextOutlined />
              打开当前产物
            </button>
            <button class="ghost-button" type="button" :disabled="!currentArtifactPath" @click="revealPath(currentArtifactPath)">
              <FolderOpenOutlined />
              定位当前产物
            </button>
            <button class="primary-button" type="button" :disabled="!canConfirmStage" @click="handleConfirmStage">
              <CheckCircleOutlined />
              确认并进入下一阶段
            </button>
          </div>
          <p class="notice-line">{{ notice || '每个阶段确认后才进入下一阶段。' }}</p>
          <p v-if="hasActiveBackgroundTask" class="notice-line">
            后台任务：{{ backgroundTask.kind }} · {{ backgroundTask.status }}
          </p>
        </section>
      </section>

      <aside class="stage-side">
        <section class="dd-panel inventory-panel">
          <div class="dd-panel__head">
            <div>
              <h2>主机与智能体</h2>
              <p>{{ targetSummary }}</p>
            </div>
            <button class="ghost-button small icon-button" type="button" :disabled="loadingInventory" @click="loadInventory" title="刷新清单">
              <ReloadOutlined />
            </button>
          </div>
          <div class="host-list">
            <article v-for="host in hosts" :key="host.host_id" class="host-item">
              <div class="host-item__head">
                <strong>{{ host.name || host.host_id }}</strong>
                <span :class="['status-pill', host.available === false || host.enabled === false ? 'status-pill--failed' : 'status-pill--completed']">
                  {{ host.host_kind === 'local' ? '本机' : '远程' }}
                </span>
              </div>
              <p>{{ host.summary || host.site_name || '未提供摘要' }}</p>
              <div class="target-chip-list">
                <span
                  v-for="agent in host.agents || []"
                  :key="agent.target_id"
                  :class="['target-chip', targetStatusClass(agent)]"
                  :title="agent.target_id"
                >
                  {{ agent.name || agent.provider_name || agent.target_id }}
                </span>
                <span v-if="!(host.agents || []).length" class="target-chip target-chip--muted">无可用智能体</span>
              </div>
            </article>
          </div>
        </section>

        <section class="dd-panel">
          <div class="dd-panel__head">
            <div>
              <h2>文件</h2>
              <p>{{ workspaceFiles.length }} 项</p>
            </div>
            <button class="ghost-button small icon-button" type="button" :disabled="!currentJob" @click="refreshWorkspace" title="刷新文件">
              <ReloadOutlined />
            </button>
          </div>
          <div class="file-list">
            <button
              v-for="file in workspaceFiles"
              :key="file.path"
              class="file-item"
              :class="{ active: currentArtifactPath === file.path }"
              type="button"
              @click="handleFileClick(file)"
            >
              <FolderOpenOutlined v-if="file.kind === 'directory'" />
              <FileTextOutlined v-else />
              <span>{{ file.path }}</span>
              <em>{{ file.kind === 'directory' ? '目录' : fileSizeLabel(file) }}</em>
            </button>
          </div>
        </section>

        <section class="dd-panel">
          <div class="dd-panel__head">
            <div>
              <h2>执行状态</h2>
              <p>{{ subtaskSummary }}</p>
            </div>
          </div>
          <div class="task-list">
            <article v-for="task in subtasks" :key="task.subtask_id" class="task-item">
              <div class="task-item__head">
                <strong>{{ task.title }}</strong>
                <span :class="['status-pill', statusClass(task.status)]">{{ statusLabel(task.status) }}</span>
              </div>
              <p>{{ task.objective || task.acceptance || '未填写目标' }}</p>
              <span>{{ task.target_id || '未分配' }} · {{ task.provider_name || task.target_kind || '未指定类型' }}</span>
              <small v-if="task.result?.summary">{{ task.result.summary }}</small>
              <button
                v-if="selectedStage === 'execution'"
                class="ghost-button small"
                type="button"
                :disabled="dispatchingId === task.subtask_id || hasActiveBackgroundTask || !task.target_id"
                @click="handleDispatch(task)"
              >
                <SendOutlined />
                {{ dispatchingId === task.subtask_id ? '分发中' : '分发' }}
              </button>
            </article>
          </div>
        </section>
      </aside>
    </main>
  </div>
</template>

<script setup>
import PageBackLink from '@/components/PageBackLink.vue'
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import {
  ArrowLeftOutlined,
  CheckCircleOutlined,
  FileTextOutlined,
  FolderOpenOutlined,
  PlayCircleOutlined,
  PlusOutlined,
  ReloadOutlined,
  SendOutlined
} from '@ant-design/icons-vue'
import {
  applyDistributedDevPlanDraft,
  confirmDistributedDevStage,
  createDistributedDevPlanDraftAsync,
  createDistributedDevJob,
  dispatchDistributedDevSubtasksBatchAsync,
  dispatchDistributedDevSubtaskAsync,
  generateDistributedDevStageAsync,
  getDistributedDevBackgroundTask,
  getDistributedDevInventory,
  getDistributedDevJob,
  getDistributedDevWorkspace,
  listDistributedDevBackgroundTasks,
  listDistributedDevJobs,
  openDistributedDevJobPath,
  readDistributedDevJobFile,
  revealDistributedDevJobPath,
  reviseDistributedDevStageAsync
} from '@/api/distributedDev'

const router = useRouter()

const stages = [
  { index: 1, key: 'materials', label: '资料导入', primary: '资料已放好', description: '先把相关文件放入项目 materials 文件夹。' },
  { index: 2, key: 'analysis', label: '资料分析', primary: '生成资料分析', description: '读取资料目录，生成核心资料分析报告。' },
  { index: 3, key: 'requirements', label: '需求确认', primary: '生成需求文档', description: '明确目标、范围、约束和验收标准。' },
  { index: 4, key: 'design', label: '方案设计', primary: '生成设计文档', description: '确认模块、接口、数据结构和前端交互。' },
  { index: 5, key: 'planning', label: '任务拆分', primary: '生成任务计划', description: '生成任务草案，用户确认后应用为正式子任务。' },
  { index: 6, key: 'execution', label: '分发执行', primary: '刷新执行状态', description: '逐项分发子任务，回收完成情况或阻塞问题。' },
  { index: 7, key: 'summary', label: '结果汇总', primary: '汇总执行结果', description: '按汇总和最终报告的顺序收口。' }
]

const loadingInventory = ref(false)
const loadingJobs = ref(false)
const creatingJob = ref(false)
const runningStage = ref(false)
const revisingStage = ref(false)
const dispatchingId = ref('')
const notice = ref('')
const revisionText = ref('')
const artifactContent = ref('')
const selectedStage = ref('materials')
const selectedDraftTempIds = ref([])

const inventory = ref({})
const jobs = ref([])
const currentJob = ref(null)
const workspace = ref({})

const jobForm = reactive({
  title: '',
  goal: ''
})

const hosts = computed(() => Array.isArray(inventory.value?.hosts) ? inventory.value.hosts : [])
const targets = computed(() => Array.isArray(inventory.value?.targets) ? inventory.value.targets : [])
const workspaceFiles = computed(() => Array.isArray(workspace.value?.files) ? workspace.value.files : [])
const subtasks = computed(() => Array.isArray(currentJob.value?.subtasks) ? currentJob.value.subtasks : [])
const planDrafts = computed(() => Array.isArray(currentJob.value?.plan_drafts) ? currentJob.value.plan_drafts : [])
const latestPlanDraft = computed(() => {
  const latestId = String(currentJob.value?.latest_plan_draft_id || '')
  return planDrafts.value.find((item) => item?.draft_id === latestId) || planDrafts.value[planDrafts.value.length - 1] || null
})
const materialsFiles = computed(() => workspaceFiles.value.filter((item) => String(item?.path || '').startsWith('materials/') && item.kind !== 'directory'))

const backgroundTask = ref(null)
const backgroundTaskTimer = ref(null)

const activeStage = computed(() => stages.find((item) => item.key === selectedStage.value) || stages[0])
const stageArtifacts = computed(() => currentJob.value?.stage_artifacts || {})
const currentArtifact = computed(() => stageArtifacts.value?.[selectedStage.value] || {})
const currentArtifactPath = computed(() => String(currentArtifact.value?.path || ''))
const currentWorkflowStage = computed(() => String(currentJob.value?.workflow_stage || 'materials'))
const currentWorkflowIndex = computed(() => {
  const index = stageIndex(currentWorkflowStage.value)
  return index >= 0 ? index : 0
})
const stageProgressPercent = computed(() => {
  if (!currentJob.value) return 0
  return Math.round(((currentWorkflowIndex.value + 1) / stages.length) * 100)
})
const currentStageHint = computed(() => {
  if (!currentJob.value) return '选择项目后开始'
  if (hasPendingArtifact.value) return '产物待确认'
  if (hasActiveBackgroundTask.value) return '后台处理中'
  if (selectedStage.value === currentWorkflowStage.value) return '等待当前阶段操作'
  return '查看历史阶段'
})

const targetSummary = computed(() => {
  return `${hosts.value.length} 台主机 / ${availableTargetCount.value} 个可分配目标`
})
const availableTargetCount = computed(() => targets.value.filter((item) => item?.enabled !== false && item?.available !== false).length)
const completedSubtaskCount = computed(() => subtasks.value.filter((item) => item.status === 'completed').length)
const blockedSubtaskCount = computed(() => subtasks.value.filter((item) => item.status === 'blocked' || item.status === 'failed').length)

const subtaskSummary = computed(() => {
  return `${subtasks.value.length} 项，完成 ${completedSubtaskCount.value}，需处理 ${blockedSubtaskCount.value}`
})

const canCreateJob = computed(() => Boolean(jobForm.title.trim() && jobForm.goal.trim()))
const isCurrentStage = computed(() => Boolean(currentJob.value && selectedStage.value === currentWorkflowStage.value))
const hasPendingArtifact = computed(() => String(currentArtifact.value?.status || '') === 'pending_confirm')
const allSubtasksReturned = computed(() => subtasks.value.length > 0 && subtasks.value.every((item) => ['completed', 'blocked', 'failed'].includes(String(item.status || ''))))
const hasActiveBackgroundTask = computed(() => ['queued', 'running'].includes(String(backgroundTask.value?.status || '')))
const hasPendingDispatchableSubtasks = computed(() => subtasks.value.some((item) => item.status === 'pending' && item.target_id))
const hasResultAggregation = computed(() => Boolean(currentJob.value?.result_aggregation?.generated_at))
const primaryActionLabel = computed(() => {
  if (hasActiveBackgroundTask.value) return '处理中...'
  if (selectedStage.value === 'planning' && latestPlanDraft.value && selectedDraftTempIds.value.length) return '应用任务计划'
  if (selectedStage.value === 'execution') {
    if (hasPendingArtifact.value) return '执行结果待确认'
    if (allSubtasksReturned.value) return '整理执行结果'
    if (hasPendingDispatchableSubtasks.value) return '批量分发可执行子任务'
    return '刷新执行状态'
  }
  if (selectedStage.value === 'summary') {
    if (hasPendingArtifact.value) return '最终报告待确认'
    if (!hasResultAggregation.value) return '汇总执行结果'
    return '生成最终报告'
  }
  return activeStage.value.primary
})
const canRunStage = computed(() => {
  if (!currentJob.value || runningStage.value || hasActiveBackgroundTask.value || !isCurrentStage.value) return false
  if (selectedStage.value === 'planning' && latestPlanDraft.value) {
    const draftItems = Array.isArray(latestPlanDraft.value.subtasks) ? latestPlanDraft.value.subtasks : []
    return draftItems.length === 0 || selectedDraftTempIds.value.length > 0
  }
  if (selectedStage.value === 'execution' && hasPendingArtifact.value) return false
  if (selectedStage.value === 'summary' && hasPendingArtifact.value) return false
  return true
})
const canRegeneratePlanDraft = computed(() => Boolean(
  currentJob.value &&
  selectedStage.value === 'planning' &&
  isCurrentStage.value &&
  !runningStage.value &&
  !hasActiveBackgroundTask.value
))
const canReviseStage = computed(() => Boolean(
  currentJob.value &&
  isCurrentStage.value &&
  revisionText.value.trim() &&
  !revisingStage.value &&
  !hasActiveBackgroundTask.value &&
  !['materials', 'execution', 'summary'].includes(selectedStage.value)
))
const canConfirmStage = computed(() => {
  if (!currentJob.value || hasActiveBackgroundTask.value || !isCurrentStage.value) return false
  if (selectedStage.value === 'materials') return true
  if (selectedStage.value === 'planning') return false
  if (selectedStage.value === 'execution') return allSubtasksReturned.value && hasPendingArtifact.value
  return hasPendingArtifact.value
})

const stageIndex = (stage) => stages.findIndex((item) => item.key === stage)

const isStageAccessible = (stage) => {
  if (!currentJob.value) return stage === 'materials'
  return stageIndex(stage) <= stageIndex(currentWorkflowStage.value)
}

const stageStepClass = (stage) => {
  const artifact = stageArtifacts.value?.[stage] || {}
  return {
    active: selectedStage.value === stage,
    locked: !isStageAccessible(stage),
    confirmed: String(artifact.status || '') === 'confirmed',
    pending: String(artifact.status || '') === 'pending_confirm',
    generating: String(artifact.status || '') === 'generating',
    current: currentWorkflowStage.value === stage
  }
}

const stageStatusLabel = (stage) => {
  const artifact = stageArtifacts.value?.[stage] || {}
  const map = {
    not_started: '未开始',
    pending_confirm: '待确认',
    confirmed: '已确认',
    generating: '生成中',
    aggregation_ready: '已汇总',
    review_ready: '已汇总'
  }
  return map[String(artifact.status || '')] || (stage === currentJob.value?.workflow_stage ? '当前' : '未开始')
}

const currentArtifactStatusLabel = computed(() => stageStatusLabel(selectedStage.value))

const statusLabel = (status) => {
  const map = {
    pending: '待分发',
    dispatching: '分发中',
    completed: '已完成',
    blocked: '阻塞',
    failed: '失败'
  }
  return map[String(status || '').trim()] || String(status || '未知')
}

const statusClass = (status) => {
  const value = String(status || '').trim()
  if (value === 'completed') return 'status-pill--completed'
  if (value === 'blocked' || value === 'failed') return 'status-pill--failed'
  if (value === 'dispatching') return 'status-pill--running'
  return 'status-pill--pending'
}

const targetStatusClass = (target) => {
  if (!target || target.enabled === false) return 'target-chip--muted'
  if (target.available === false) return 'target-chip--configured'
  return 'target-chip--available'
}

const fileSizeLabel = (file) => {
  const size = Number(file?.size || 0)
  if (!Number.isFinite(size) || size <= 0) return '0 B'
  if (size < 1024) return `${size} B`
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`
  return `${(size / 1024 / 1024).toFixed(1)} MB`
}

const selectStage = async (stage) => {
  selectedStage.value = stage
  revisionText.value = ''
  await loadCurrentArtifact()
}

const applyJobToState = async (job) => {
  currentJob.value = job || null
  selectedStage.value = currentWorkflowStage.value
  const drafts = Array.isArray(job?.plan_drafts) ? job.plan_drafts : []
  const latest = drafts.find((item) => item?.draft_id === job?.latest_plan_draft_id) || drafts[drafts.length - 1]
  selectedDraftTempIds.value = (latest?.subtasks || []).map((item) => String(item.temp_id || '')).filter(Boolean)
  await refreshWorkspace()
  await loadCurrentArtifact()
  await resumeActiveBackgroundTask()
}

const loadInventory = async () => {
  loadingInventory.value = true
  try {
    inventory.value = await getDistributedDevInventory()
  } catch (error) {
    console.error('load distributed dev inventory failed', error)
    notice.value = '读取主机和智能体清单失败'
  } finally {
    loadingInventory.value = false
  }
}

const loadJobs = async () => {
  loadingJobs.value = true
  try {
    const data = await listDistributedDevJobs()
    jobs.value = Array.isArray(data?.jobs) ? data.jobs : []
  } catch (error) {
    console.error('load distributed dev jobs failed', error)
    notice.value = '读取调度任务失败'
  } finally {
    loadingJobs.value = false
  }
}

const loadJob = async (jobId) => {
  if (!jobId) return
  try {
    const data = await getDistributedDevJob(jobId)
    await applyJobToState(data?.job || null)
  } catch (error) {
    console.error('load distributed dev job failed', error)
    notice.value = '读取任务详情失败'
  }
}

const refreshWorkspace = async () => {
  if (!currentJob.value?.job_id) {
    workspace.value = {}
    return
  }
  try {
    workspace.value = await getDistributedDevWorkspace(currentJob.value.job_id)
  } catch (error) {
    console.error('load distributed dev workspace failed', error)
  }
}

const loadCurrentArtifact = async () => {
  artifactContent.value = ''
  if (!currentJob.value?.job_id || !currentArtifactPath.value || selectedStage.value === 'materials') return
  try {
    const data = await readDistributedDevJobFile(currentJob.value.job_id, { path: currentArtifactPath.value })
    artifactContent.value = String(data?.content || '')
  } catch (error) {
    artifactContent.value = ''
  }
}

const resumeActiveBackgroundTask = async () => {
  if (!currentJob.value?.job_id || hasActiveBackgroundTask.value) return
  try {
    const data = await listDistributedDevBackgroundTasks(currentJob.value.job_id)
    const tasks = Array.isArray(data?.tasks) ? data.tasks : []
    const active = tasks.find((item) => ['queued', 'running'].includes(String(item?.status || '')))
    if (active?.task_id) {
      backgroundTask.value = active
      notice.value = '已恢复后台任务轮询'
      pollBackgroundTask(active.task_id, {
        successMessage: '后台任务已完成'
      })
    }
  } catch (error) {
    console.error('resume distributed dev background task failed', error)
  }
}

const clearBackgroundTaskTimer = () => {
  if (backgroundTaskTimer.value) {
    clearTimeout(backgroundTaskTimer.value)
    backgroundTaskTimer.value = null
  }
}

const applyBackgroundTaskResult = async (task) => {
  const result = task?.result || {}
  if (result?.job) {
    currentJob.value = result.job
    selectedStage.value = currentWorkflowStage.value
    const drafts = Array.isArray(result.job?.plan_drafts) ? result.job.plan_drafts : []
    const latest = drafts.find((item) => item?.draft_id === result.job?.latest_plan_draft_id) || drafts[drafts.length - 1]
    if (latest?.subtasks) {
      selectedDraftTempIds.value = latest.subtasks.map((item) => String(item.temp_id || '')).filter(Boolean)
    }
    await refreshWorkspace()
    await loadCurrentArtifact()
  } else if (currentJob.value?.job_id) {
    await loadJob(currentJob.value.job_id)
  }
  await loadJobs()
}

const pollBackgroundTask = async (taskId, options = {}) => {
  clearBackgroundTaskTimer()
  try {
    const data = await getDistributedDevBackgroundTask(taskId)
    const task = data?.task || null
    backgroundTask.value = task
    const status = String(task?.status || '')
    if (status === 'completed') {
      await applyBackgroundTaskResult(task)
      backgroundTask.value = null
      dispatchingId.value = ''
      if (options.clearRevision) revisionText.value = ''
      notice.value = options.successMessage || '后台任务已完成'
      return
    }
    if (status === 'failed') {
      backgroundTask.value = null
      dispatchingId.value = ''
      notice.value = String(task?.error || '').trim() || '后台任务失败'
      if (options.onFailed) options.onFailed()
      return
    }
    backgroundTaskTimer.value = setTimeout(() => {
      pollBackgroundTask(taskId, options)
    }, 2000)
  } catch (error) {
    backgroundTask.value = null
    dispatchingId.value = ''
    notice.value = String(error?.response?.data?.message || '').trim() || '读取后台任务状态失败'
    if (options.onFailed) options.onFailed()
  }
}

const startBackgroundTask = async (startRequest, options = {}) => {
  const data = await startRequest()
  const task = data?.task
  if (!task?.task_id) throw new Error('missing background task id')
  backgroundTask.value = task
  notice.value = options.startMessage || '后台任务已开始'
  pollBackgroundTask(task.task_id, options)
  return task
}

const handleCreateJob = async () => {
  if (!canCreateJob.value) return
  creatingJob.value = true
  try {
    const data = await createDistributedDevJob({
      title: jobForm.title.trim(),
      goal: jobForm.goal.trim()
    })
    await applyJobToState(data?.job || null)
    await loadJobs()
    notice.value = '项目已创建，请先放入资料'
  } catch (error) {
    console.error('create distributed dev job failed', error)
    notice.value = '创建项目失败'
  } finally {
    creatingJob.value = false
  }
}

const handleStagePrimary = async () => {
  if (!currentJob.value) return
  if (selectedStage.value === 'materials') {
    await handleConfirmStage()
    return
  }
  if (selectedStage.value === 'execution') {
    if (!allSubtasksReturned.value) {
      if (hasPendingDispatchableSubtasks.value) {
        runningStage.value = true
        try {
          const jobId = currentJob.value.job_id
          await startBackgroundTask(() => dispatchDistributedDevSubtasksBatchAsync(jobId, {}), {
            startMessage: '可执行子任务已进入后台批量分发',
            successMessage: '批量分发已完成，请查看子任务状态'
          })
        } catch (error) {
          console.error('batch dispatch distributed dev subtasks failed', error)
          notice.value = String(error?.response?.data?.message || '').trim() || '批量分发子任务失败'
          backgroundTask.value = null
        } finally {
          runningStage.value = false
        }
        return
      }
      await loadJob(currentJob.value.job_id)
      notice.value = '执行状态已刷新'
      return
    }
  }
  if (selectedStage.value === 'planning' && latestPlanDraft.value && selectedDraftTempIds.value.length) {
    await handleApplyPlanDraft()
    return
  }
  runningStage.value = true
  try {
    const jobId = currentJob.value.job_id
    const stage = selectedStage.value
    const startRequest = stage === 'planning'
      ? () => createDistributedDevPlanDraftAsync(jobId, {})
      : () => generateDistributedDevStageAsync(jobId, stage, {})
    await startBackgroundTask(startRequest, {
      startMessage: '后台处理中，可稍后查看结果',
      successMessage: stage === 'summary'
        ? '结果阶段产物已更新，请按流程继续下一步'
        : '阶段产物已生成，请确认或提交修改意见'
    })
  } catch (error) {
    console.error('generate distributed dev stage failed', error)
    notice.value = String(error?.response?.data?.message || '').trim() || '阶段处理失败'
    backgroundTask.value = null
  } finally {
    runningStage.value = false
  }
}

const handleRegeneratePlanDraft = async () => {
  if (!canRegeneratePlanDraft.value) return
  runningStage.value = true
  try {
    const jobId = currentJob.value.job_id
    await startBackgroundTask(() => createDistributedDevPlanDraftAsync(jobId, {
      instruction: '用户要求重新生成任务拆分草案。请基于已确认阶段产物重新拆分，不要复用旧草案结论。'
    }), {
      startMessage: '后台重新生成任务计划',
      successMessage: '任务计划已重新生成，请确认后应用'
    })
  } catch (error) {
    console.error('regenerate distributed dev plan draft failed', error)
    notice.value = String(error?.response?.data?.message || '').trim() || '重新生成任务计划失败'
    backgroundTask.value = null
  } finally {
    runningStage.value = false
  }
}

const handleReviseStage = async () => {
  if (!canReviseStage.value) return
  revisingStage.value = true
  try {
    const jobId = currentJob.value.job_id
    const stage = selectedStage.value
    const instruction = revisionText.value.trim()
    await startBackgroundTask(() => reviseDistributedDevStageAsync(jobId, stage, {
      instruction
    }), {
      startMessage: '后台重写当前阶段产物',
      successMessage: '当前阶段已按修改意见重写',
      clearRevision: true
    })
  } catch (error) {
    console.error('revise distributed dev stage failed', error)
    notice.value = String(error?.response?.data?.message || '').trim() || '提交修改失败'
    backgroundTask.value = null
  } finally {
    revisingStage.value = false
  }
}

const handleConfirmStage = async () => {
  if (!currentJob.value) return
  try {
    const data = await confirmDistributedDevStage(currentJob.value.job_id, selectedStage.value)
    await applyJobToState(data?.job || currentJob.value)
    await loadJobs()
    notice.value = '阶段已确认'
  } catch (error) {
    console.error('confirm distributed dev stage failed', error)
    notice.value = String(error?.response?.data?.message || '').trim() || '确认阶段失败'
  }
}

const handleApplyPlanDraft = async () => {
  if (!currentJob.value || !latestPlanDraft.value) return
  runningStage.value = true
  try {
    const data = await applyDistributedDevPlanDraft(currentJob.value.job_id, latestPlanDraft.value.draft_id, {
      selected_temp_ids: selectedDraftTempIds.value
    })
    await applyJobToState(data?.job || currentJob.value)
    await loadJobs()
    notice.value = `已应用 ${Array.isArray(data?.subtasks) ? data.subtasks.length : 0} 个子任务`
  } catch (error) {
    console.error('apply distributed dev plan draft failed', error)
    notice.value = String(error?.response?.data?.message || '').trim() || '应用任务计划失败'
  } finally {
    runningStage.value = false
  }
}

const handleDispatch = async (task) => {
  if (!currentJob.value || !task?.subtask_id || hasActiveBackgroundTask.value) return
  dispatchingId.value = task.subtask_id
  try {
    const jobId = currentJob.value.job_id
    const subtaskId = task.subtask_id
    await startBackgroundTask(() => dispatchDistributedDevSubtaskAsync(jobId, subtaskId), {
      startMessage: '子任务已进入后台分发',
      successMessage: '子任务已返回，请查看结果',
      onFailed: () => {
        dispatchingId.value = ''
      }
    })
  } catch (error) {
    console.error('dispatch distributed dev subtask failed', error)
    notice.value = String(error?.response?.data?.message || '').trim() || '分发子任务失败'
    backgroundTask.value = null
    dispatchingId.value = ''
  } finally {
    if (!hasActiveBackgroundTask.value) dispatchingId.value = ''
  }
}

const handleFileClick = async (file) => {
  if (file?.kind === 'directory') {
    await openPath(file.path)
    return
  }
  if (!currentJob.value?.job_id || !file?.path) return
  try {
    const data = await readDistributedDevJobFile(currentJob.value.job_id, { path: file.path })
    artifactContent.value = String(data?.content || '')
  } catch (error) {
    await openPath(file.path)
  }
}

const openPath = async (path) => {
  if (!currentJob.value?.job_id) return
  try {
    await openDistributedDevJobPath(currentJob.value.job_id, { path })
  } catch (error) {
    notice.value = '打开路径失败'
  }
}

const revealPath = async (path) => {
  if (!currentJob.value?.job_id) return
  try {
    await revealDistributedDevJobPath(currentJob.value.job_id, { path })
  } catch (error) {
    notice.value = '定位路径失败'
  }
}

const goRemoteDevices = () => {
  router.push('/remote-devices')
}

watch(currentArtifactPath, () => {
  loadCurrentArtifact()
})

onMounted(async () => {
  await Promise.all([loadInventory(), loadJobs()])
})

onBeforeUnmount(() => {
  clearBackgroundTaskTimer()
})
</script>

<style lang="less" scoped>
.distributed-dev-page {
  min-height: 100vh;
  padding: 20px;
  box-sizing: border-box;
  color: var(--tech-text);
  background: var(--tech-app-bg);
}

.dd-toolbar,
.dd-panel {
  border: 1px solid rgba(var(--tech-silver-rgb), 0.16);
  border-radius: 8px;
  background: rgba(10, 18, 30, 0.78);
  box-shadow: 0 16px 36px rgba(0, 0, 0, 0.22);
}

.dd-toolbar {
  display: flex;
  justify-content: space-between;
  gap: 16px;
  padding: 18px;
}

.status-strip {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 10px;
  margin-top: 12px;
}

.status-strip article {
  min-width: 0;
  border: 1px solid rgba(var(--tech-silver-rgb), 0.14);
  border-radius: 8px;
  padding: 10px 12px;
  background: rgba(10, 18, 30, 0.66);
}

.status-strip article.active {
  border-color: rgba(var(--tech-cyan-rgb), 0.44);
  background: rgba(var(--tech-cyan-rgb), 0.1);
}

.status-strip span,
.stage-progress span,
.artifact-shell__head em {
  display: block;
  color: var(--tech-text-muted);
  font-size: 12px;
}

.status-strip strong,
.stage-progress strong {
  display: block;
  margin-top: 4px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 14px;
}

.dd-toolbar__eyebrow,
.dd-panel__head p,
.notice-line,
.stage-step em,
.job-item span,
.file-item em,
.task-item span,
.task-item small,
.draft-item small {
  color: var(--tech-text-muted);
  font-size: 13px;
}

.dd-toolbar__title-row {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}

.dd-toolbar h1,
.dd-panel h2 {
  margin: 4px 0;
  font-size: 22px;
  letter-spacing: 0;
}

.dd-toolbar p {
  margin: 0;
  color: var(--tech-text-muted);
}

.stage-chip {
  display: inline-flex;
  align-items: center;
  min-height: 24px;
  padding: 0 9px;
  border-radius: 6px;
  background: rgba(var(--tech-blue-rgb), 0.18);
}

.dd-toolbar__actions,
.dd-panel__head,
.stage-actions,
.stage-bottom-actions {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.dd-toolbar__actions {
  flex-wrap: wrap;
  justify-content: flex-end;
}

.workflow-layout {
  display: grid;
  grid-template-columns: 292px minmax(0, 1fr) 340px;
  gap: 16px;
  margin-top: 16px;
}

.stage-rail,
.stage-main,
.stage-side {
  display: flex;
  flex-direction: column;
  gap: 16px;
  min-width: 0;
}

.dd-panel {
  padding: 16px;
}

.stage-step,
.job-item,
.file-item {
  width: 100%;
  border: 1px solid rgba(var(--tech-silver-rgb), 0.12);
  border-radius: 6px;
  color: var(--tech-text);
  background: rgba(255, 255, 255, 0.04);
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px;
  cursor: pointer;
  text-align: left;
}

.file-item {
  display: grid;
  grid-template-columns: 18px minmax(0, 1fr) auto;
}

.stage-step {
  margin-top: 8px;
}

.stage-step.active,
.job-item.active,
.file-item.active {
  border-color: rgba(var(--tech-cyan-rgb), 0.42);
  background: rgba(var(--tech-cyan-rgb), 0.1);
}

.stage-step.confirmed {
  border-color: rgba(78, 201, 132, 0.28);
}

.stage-step.pending {
  border-color: rgba(241, 190, 80, 0.36);
}

.stage-step.current .stage-step__index {
  background: rgba(var(--tech-cyan-rgb), 0.2);
}

.stage-step.locked {
  opacity: 0.55;
  cursor: not-allowed;
}

.stage-step__index {
  width: 26px;
  height: 26px;
  flex: 0 0 26px;
  border-radius: 50%;
  display: grid;
  place-items: center;
  background: rgba(var(--tech-cyan-rgb), 0.14);
}

.stage-step div,
.job-item,
.file-item {
  min-width: 0;
}

.stage-step strong,
.stage-step em,
.job-item strong,
.job-item span,
.file-item span,
.file-item em {
  display: block;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.job-create,
.job-list,
.file-list,
.task-list,
.draft-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
  margin-top: 12px;
}

input,
textarea {
  width: 100%;
  min-height: 38px;
  border: 1px solid rgba(var(--tech-silver-rgb), 0.16);
  border-radius: 6px;
  padding: 9px 10px;
  box-sizing: border-box;
  color: var(--tech-text);
  background: rgba(4, 10, 18, 0.78);
  outline: none;
}

textarea {
  resize: vertical;
  line-height: 1.5;
}

.stage-card {
  min-height: 520px;
}

.stage-progress {
  display: grid;
  grid-template-columns: minmax(0, 210px) minmax(0, 1fr);
  align-items: end;
  gap: 14px;
  margin-bottom: 12px;
  border: 1px solid rgba(var(--tech-silver-rgb), 0.12);
  border-radius: 8px;
  padding: 12px;
  background: rgba(255, 255, 255, 0.03);
}

.stage-progress__bar {
  height: 9px;
  overflow: hidden;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.08);
}

.stage-progress__bar i {
  display: block;
  height: 100%;
  border-radius: inherit;
  background: linear-gradient(90deg, rgba(var(--tech-cyan-rgb), 0.48), rgba(78, 201, 132, 0.7));
}

.empty-box {
  margin-top: 12px;
  min-height: 96px;
  border: 1px dashed rgba(var(--tech-silver-rgb), 0.16);
  border-radius: 8px;
  display: grid;
  place-items: center;
  text-align: center;
  color: var(--tech-text-muted);
}

.stage-content {
  margin-top: 12px;
}

.materials-box {
  border: 1px solid rgba(var(--tech-silver-rgb), 0.12);
  border-radius: 8px;
  padding: 14px;
  background: rgba(255, 255, 255, 0.03);
}

.materials-box p {
  margin: 0 0 12px;
  color: var(--tech-text-muted);
}

.material-file-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-top: 12px;
}

.material-file-list button {
  display: grid;
  grid-template-columns: 18px minmax(0, 1fr) auto;
  align-items: center;
  gap: 8px;
  min-height: 34px;
  border: 1px solid rgba(var(--tech-silver-rgb), 0.12);
  border-radius: 6px;
  padding: 0 10px;
  color: var(--tech-text);
  background: rgba(4, 10, 18, 0.52);
  cursor: pointer;
  text-align: left;
}

.material-file-list span {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.material-file-list em {
  color: var(--tech-text-muted);
  font-style: normal;
  font-size: 12px;
}

.empty-inline {
  margin-top: 12px;
  border: 1px dashed rgba(var(--tech-silver-rgb), 0.12);
  border-radius: 6px;
  padding: 10px;
  color: var(--tech-text-muted);
  font-size: 13px;
  text-align: center;
}

.artifact-shell {
  margin: 12px 0 0;
  border: 1px solid rgba(var(--tech-silver-rgb), 0.12);
  border-radius: 8px;
  overflow: hidden;
  background: rgba(4, 10, 18, 0.72);
}

.artifact-shell__head {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  border-bottom: 1px solid rgba(var(--tech-silver-rgb), 0.1);
  padding: 10px 12px;
}

.artifact-shell__head span {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.artifact-preview {
  margin: 0;
  min-height: 360px;
  max-height: 620px;
  overflow: auto;
  white-space: pre-wrap;
  word-break: break-word;
  padding: 14px;
  line-height: 1.6;
  color: var(--tech-text);
  background: transparent;
}

.draft-summary,
.task-item,
.draft-item {
  border: 1px solid rgba(var(--tech-silver-rgb), 0.12);
  border-radius: 8px;
  padding: 12px;
  background: rgba(255, 255, 255, 0.03);
}

.draft-summary {
  display: flex;
  justify-content: space-between;
  gap: 10px;
}

.draft-actions {
  justify-content: flex-start;
  margin-top: 10px;
  color: var(--tech-text-muted);
  font-size: 13px;
}

.draft-item {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr);
  gap: 10px;
}

.draft-item label {
  display: flex;
  align-items: center;
  gap: 6px;
}

.draft-item input {
  width: 16px;
  min-height: 16px;
}

.draft-item p,
.task-item p,
.task-item span,
.task-item small {
  margin: 6px 0;
  color: var(--tech-text-muted);
  line-height: 1.5;
}

.task-item__head,
.host-item__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.task-item__head strong,
.host-item__head strong,
.task-item p,
.task-item span,
.task-item small {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
}

.task-item__head strong,
.host-item__head strong {
  white-space: nowrap;
}

.task-item small {
  display: block;
  font-size: 12px;
}

.host-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
  margin-top: 12px;
}

.host-item {
  border: 1px solid rgba(var(--tech-silver-rgb), 0.12);
  border-radius: 8px;
  padding: 12px;
  background: rgba(255, 255, 255, 0.03);
}

.host-item p {
  margin: 8px 0;
  color: var(--tech-text-muted);
  font-size: 13px;
  line-height: 1.45;
}

.target-chip-list {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.target-chip,
.status-pill {
  display: inline-flex;
  align-items: center;
  min-height: 22px;
  max-width: 100%;
  border-radius: 999px;
  padding: 0 8px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 12px;
}

.target-chip--available,
.status-pill--completed {
  color: #a7f0c0;
  background: rgba(78, 201, 132, 0.14);
}

.target-chip--configured,
.status-pill--running {
  color: #f7d58a;
  background: rgba(241, 190, 80, 0.14);
}

.target-chip--muted,
.status-pill--pending {
  color: var(--tech-text-muted);
  background: rgba(255, 255, 255, 0.07);
}

.status-pill--failed {
  color: #ffaaa5;
  background: rgba(255, 99, 99, 0.14);
}

.feedback-panel textarea {
  margin-top: 12px;
}

.stage-bottom-actions {
  justify-content: flex-start;
  margin-top: 12px;
  flex-wrap: wrap;
}

.notice-line {
  margin: 12px 0 0;
}

.ghost-button,
.primary-button {
  min-height: 38px;
  border: 1px solid rgba(var(--tech-silver-rgb), 0.18);
  border-radius: 6px;
  padding: 0 14px;
  color: var(--tech-text);
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 7px;
  white-space: nowrap;
}

.ghost-button {
  background: rgba(255, 255, 255, 0.05);
}

.primary-button {
  border-color: rgba(var(--tech-cyan-rgb), 0.34);
  background: rgba(var(--tech-cyan-rgb), 0.16);
}

.ghost-button.small {
  min-height: 30px;
  padding: 0 10px;
  font-size: 12px;
}

.icon-button {
  width: 32px;
  padding: 0;
}

.ghost-button:disabled,
.primary-button:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

@media (max-width: 1180px) {
  .status-strip {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }

  .workflow-layout {
    grid-template-columns: 280px minmax(0, 1fr);
  }

  .stage-side {
    grid-column: 1 / -1;
  }
}

@media (max-width: 820px) {
  .distributed-dev-page {
    padding: 12px;
  }

  .dd-toolbar {
    flex-direction: column;
  }

  .status-strip {
    grid-template-columns: 1fr 1fr;
  }

  .workflow-layout {
    display: flex;
    flex-direction: column;
  }

  .stage-progress {
    grid-template-columns: 1fr;
  }
}

@media (max-width: 520px) {
  .status-strip {
    grid-template-columns: 1fr;
  }

  .dd-toolbar__actions,
  .stage-actions,
  .stage-bottom-actions {
    align-items: stretch;
    flex-direction: column;
  }

  .dd-toolbar__actions .ghost-button,
  .stage-actions .ghost-button,
  .stage-bottom-actions .ghost-button,
  .stage-bottom-actions .primary-button {
    width: 100%;
  }
}
</style>
