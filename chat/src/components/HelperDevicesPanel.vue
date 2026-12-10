<template>
  <div class="helpers-panel">
    <div class="helpers-head">
      <div>
        <div class="kicker">HELPER WORKERS</div>
        <h2>远程辅助 Worker（不含本机面板）</h2>
        <p>
          这里只绑定另一台电脑上运行的 Worker 服务。主系统的本机伴随面板不需要、也不会在此注册；子机负责那台电脑上的文件管理，可与主系统互传，并可按这里的命令在本机 CLI 上执行任务。
        </p>
      </div>
      <button class="primary-button" type="button" :disabled="busy" @click="refresh">
        {{ busy ? '刷新中...' : '刷新列表' }}
      </button>
    </div>

    <div class="add-card">
      <label>
        <span>Worker Tailscale 地址</span>
        <input v-model.trim="form.address" type="text" placeholder="100.x.x.x（默认 7100 端口）" :disabled="busy" @keyup.enter="handleSave" />
      </label>
      <label>
        <span>配对令牌</span>
        <input
          v-model.trim="form.token"
          type="password"
          placeholder="与 Worker 启动时设置的 Token 相同"
          :disabled="busy"
        />
      </label>
      <div class="add-actions">
        <button class="primary-button" type="button" :disabled="busy || !form.address || !form.token" @click="handleSave">
          {{ busy ? '连接中...' : '连接 Worker' }}
        </button>
      </div>
    </div>

    <div v-if="notice" class="notice">{{ notice }}</div>

    <div v-if="!children.length" class="empty">还没有远程辅助 Worker。启动另一台电脑的 Worker 后，在此填它的 Tailscale 地址和配对令牌。</div>

    <div v-else class="child-list">
      <article v-for="child in children" :key="child.child_id" class="child-card">
        <div class="child-main">
          <div class="title-row">
            <strong>{{ child.name || child.child_id }}</strong>
            <span class="badge" :class="{ on: child.enabled !== false }">
              {{ child.enabled !== false ? '启用' : '停用' }}
            </span>
            <span v-if="child.caps?.allow_master_cli === false" class="badge warn">主系统调用未授权</span>
          </div>
          <div class="meta">{{ child.transport?.base_url || '-' }}</div>
          <div class="caps">
            <span v-for="cli in executorIds(child)" :key="`${child.child_id}-${cli}`" class="pill">{{ cliLabel(cli) }}</span>
            <span v-if="!executorIds(child).length" class="pill soft">CLI 未探测</span>
          </div>
          <div v-if="child.last_probe" class="probe" :class="{ ok: child.last_probe.ok }">
            {{ child.last_probe.ok ? '最近探测成功' : (child.last_probe.error || '探测失败') }}
            <span v-if="child.last_probe.at"> · {{ child.last_probe.at }}</span>
          </div>
        </div>
        <div class="child-actions">
          <button class="ghost-button" type="button" :disabled="busy" @click="handleProbe(child)">探测</button>
          <button class="ghost-button" type="button" :disabled="busy" @click="toggleCommand(child)">
            {{ commandOpen[child.child_id] ? '收起命令' : '发送命令' }}
          </button>
          <button class="ghost-button" type="button" :disabled="busy" @click="handleDryRun(child)">试跑</button>
          <button class="ghost-button" type="button" :disabled="busy" @click="fillForm(child)">编辑</button>
          <button class="danger-button" type="button" :disabled="busy" @click="handleDelete(child)">删除</button>
        </div>

        <div v-if="commandOpen[child.child_id] && commandDraft[child.child_id]" class="command-card">
          <div class="command-row">
            <label class="command-field">
              <span>执行器</span>
              <p v-if="!executorIds(child).length" class="command-warn">
                该设备没有上报可用 CLI，点「探测」刷新后再试。
              </p>
              <select v-else v-model="commandDraft[child.child_id].cli" :disabled="commandBusy[child.child_id]">
                <option value="">节点默认</option>
                <option v-for="opt in executorIds(child)" :key="opt" :value="opt">{{ cliLabel(opt) }}</option>
              </select>
            </label>
            <label class="command-check">
              <input v-model="commandDraft[child.child_id].dryRun" type="checkbox" :disabled="commandBusy[child.child_id]" />
              空跑（不调用模型）
            </label>
          </div>
          <textarea
            v-model="commandDraft[child.child_id].goal"
            rows="3"
            placeholder="给这台节点下达的命令，例如：整理 work/ 里的表格，输出到 out/ 并给出结论"
            :disabled="commandBusy[child.child_id]"
            @keydown.ctrl.enter.prevent="sendCommand(child)"
          ></textarea>
          <div class="command-actions">
            <span v-if="child.caps?.allow_master_cli === false" class="command-warn">
              节点未允许主系统调用 CLI：请在节点面板 Agent 页打开「允许主系统签发的任务调用本机 CLI」。
            </span>
            <button
              class="primary-button"
              type="button"
              :disabled="commandBusy[child.child_id] || !commandDraft[child.child_id].goal.trim()"
              @click="sendCommand(child)"
            >
              {{ commandBusy[child.child_id] ? '发送中...' : '发送' }}
            </button>
          </div>

          <div v-if="jobState[child.child_id]" class="job-box">
            <div class="job-line">
              <span class="badge" :class="{ on: jobState[child.child_id].status === 'succeeded', bad: jobState[child.child_id].status === 'failed' }">
                {{ statusLabel(jobState[child.child_id].status) }}
              </span>
              <code>{{ jobState[child.child_id].jobId }}</code>
              <span v-if="jobState[child.child_id].artifacts.length">{{ jobState[child.child_id].artifacts.length }} 个产物</span>
              <button v-if="jobState[child.child_id].status === 'running' || jobState[child.child_id].status === 'queued'" class="ghost-button tiny" type="button" @click="stopPoll(child)">停止查看</button>
            </div>
            <pre v-if="jobState[child.child_id].text">{{ jobState[child.child_id].text }}</pre>
            <p v-if="jobState[child.child_id].error" class="job-error">{{ jobState[child.child_id].error }}</p>
            <div v-if="jobState[child.child_id].artifacts.length" class="job-artifacts">
              <span v-for="item in jobState[child.child_id].artifacts" :key="item.path">{{ item.path }}</span>
            </div>
          </div>
        </div>

        <div v-if="runHints[child.child_id]" class="run-hint">{{ runHints[child.child_id] }}</div>
      </article>
    </div>
  </div>
</template>

<script setup>
import { onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { message } from 'ant-design-vue'
import {
  deleteChild,
  getChildJob,
  listChildren,
  probeChild,
  runChild,
  submitChildJob,
  upsertChild
} from '@/api/children'

const CLI_LABELS = {
  deepseek_harness: 'DeepSeek Harness',
  codex: 'Codex',
  claude: 'Claude Code'
}
const STATUS_LABELS = {
  queued: '排队',
  running: '执行中',
  succeeded: '完成',
  failed: '失败',
  cancelled: '已取消'
}
const POLL_INTERVAL_MS = 2500
const POLL_LIMIT = 240

const busy = ref(false)
const notice = ref('')
const children = ref([])
const runHints = reactive({})
const commandOpen = reactive({})
const commandDraft = reactive({})
const commandBusy = reactive({})
const jobState = reactive({})
const form = reactive({
  address: '',
  token: ''
})
const pollTimers = new Map()

const cliLabel = (id) => CLI_LABELS[id] || id
const statusLabel = (status) => STATUS_LABELS[status] || (status || '未开始')
const executorIds = (child) => {
  const executors = Array.isArray(child?.caps?.executors) ? child.caps.executors : []
  const detected = Array.isArray(child?.caps?.cli) ? child.caps.cli : []
  return executors.length ? executors : detected
}

const pairingMessage = (value) => {
  const error = String(value || '')
  const messages = {
    worker_unreachable: '无法访问 Worker：检查 Tailscale 地址、7100 端口和 Worker 是否已启动。',
    worker_auth_failed: 'Worker 拒绝了令牌：请确认与 Worker 启动时设置的配对令牌一致。',
    worker_probe_rejected: 'Worker 未接受探测请求，请检查其运行状态。',
    worker_incompatible: '目标不是兼容的 Chaco Worker。',
    worker_identity_invalid: 'Worker 没有提供有效的稳定设备身份，请重启 Worker 后重试。'
  }
  return messages[error] || error
}

const refresh = async () => {
  busy.value = true
  try {
    const data = await listChildren()
    children.value = Array.isArray(data?.children) ? data.children : []
    notice.value = `已加载 ${children.value.length} 台辅助设备`
  } catch (error) {
    message.error(error?.response?.data?.error || error?.message || '加载辅助设备失败')
  } finally {
    busy.value = false
  }
}

const fillForm = (child) => {
  form.address = child.transport?.base_url || child.transport?.host || ''
  form.token = ''
}

const handleSave = async () => {
  const address = String(form.address || '').trim()
  if (!address) {
    message.warning('请填写 Worker Tailscale 地址')
    return
  }
  if (!form.token) {
    message.warning('请填写与 Worker 一致的配对令牌')
    return
  }
  busy.value = true
  try {
    const data = await upsertChild({
      address,
      token: form.token
    })
    message.success(`已连接：${data?.child?.name || data?.child?.child_id || 'Worker'}`)
    form.address = ''
    form.token = ''
    await refresh()
  } catch (error) {
    message.error(pairingMessage(error?.response?.data?.error || error?.message || '连接失败'))
  } finally {
    busy.value = false
  }
}

const handleProbe = async (child) => {
  busy.value = true
  try {
    const data = await probeChild(child.child_id)
    if (data?.success) {
      message.success(`探测成功：${data?.node_info?.display_name || child.child_id}`)
    } else {
      message.warning(data?.error || '探测失败')
    }
    await refresh()
  } catch (error) {
    message.error(error?.response?.data?.error || error?.message || '探测失败')
  } finally {
    busy.value = false
  }
}

const handleDryRun = async (child) => {
  busy.value = true
  runHints[child.child_id] = '试跑中...'
  try {
    const data = await runChild(child.child_id, {
      goal: 'helper dry-run connectivity check',
      dry_run: true,
      sync: true
    })
    const run = data?.response?.run || data?.run
    if (data?.success) {
      runHints[child.child_id] = `试跑成功：${run?.run_id || ''} ${run?.result_text || ''}`
      message.success('试跑成功')
    } else {
      runHints[child.child_id] = data?.error || data?.response?.error || '试跑失败'
      message.warning(runHints[child.child_id])
    }
  } catch (error) {
    runHints[child.child_id] = error?.response?.data?.error || error?.message || '试跑失败'
    message.error(runHints[child.child_id])
  } finally {
    busy.value = false
  }
}

const toggleCommand = (child) => {
  const id = child.child_id
  if (!commandDraft[id]) {
    const available = executorIds(child)
    commandDraft[id] = { cli: available[0] || '', goal: '', dryRun: false }
  }
  commandOpen[id] = !commandOpen[id]
}

const stopPoll = (child) => {
  const timer = pollTimers.get(child.child_id)
  if (timer) {
    clearTimeout(timer)
    pollTimers.delete(child.child_id)
  }
}

const schedulePoll = (child) => {
  stopPoll(child)
  const state = jobState[child.child_id]
  if (!state?.jobId) return
  if (!['queued', 'running'].includes(state.status)) return
  pollTimers.set(
    child.child_id,
    setTimeout(() => {
      pollTimers.delete(child.child_id)
      pollJob(child)
    }, POLL_INTERVAL_MS)
  )
}

const pollJob = async (child) => {
  const state = jobState[child.child_id]
  if (!state?.jobId) return
  try {
    const data = await getChildJob(child.child_id, state.jobId)
    const job = data?.job || {}
    state.status = String(job.status || state.status || '')
    state.text = String(job.result_text || '')
    state.error = String(job.error || '')
    state.artifacts = Array.isArray(job.artifacts) ? job.artifacts : []
    if (data?.result_signature_valid === false) {
      state.error = state.error || '结果签名校验失败'
    }
    state.polls += 1
    if (data?.success === false && !job.status) {
      state.error = state.error || data?.error || '读取任务状态失败'
    }
  } catch (error) {
    state.error = error?.response?.data?.error || error?.message || '读取任务状态失败'
  }
  if (['succeeded', 'failed', 'cancelled'].includes(state.status) || state.polls >= POLL_LIMIT) {
    if (state.status === 'succeeded') message.success(`节点任务完成：${state.jobId}`)
    if (state.status === 'failed') message.warning(`节点任务失败：${state.error || state.jobId}`)
    return
  }
  schedulePoll(child)
}

const sendCommand = async (child) => {
  const draft = commandDraft[child.child_id]
  if (!draft) return
  const goal = String(draft.goal || '').trim()
  if (!goal) {
    message.warning('请先填写命令')
    return
  }
  stopPoll(child)
  commandBusy[child.child_id] = true
  jobState[child.child_id] = { jobId: '', status: 'queued', text: '', error: '', artifacts: [], polls: 0 }
  try {
    const data = await submitChildJob(child.child_id, {
      goal,
      allow_cli: draft.cli ? [draft.cli] : [],
      dry_run: Boolean(draft.dryRun),
      sync: false
    })
    if (!data?.success) {
      const reason = data?.error || data?.response?.error || '发送失败'
      jobState[child.child_id].status = 'failed'
      jobState[child.child_id].error = reason
      message.warning(reason)
      return
    }
    const jobId = String(data?.job_id || data?.response?.job?.run_id || '')
    jobState[child.child_id].jobId = jobId
    jobState[child.child_id].status = 'queued'
    draft.goal = ''
    message.success(`已发送：${jobId}`)
    await pollJob(child)
  } catch (error) {
    const reason = error?.response?.data?.error || error?.message || '发送失败'
    jobState[child.child_id].status = 'failed'
    jobState[child.child_id].error = reason
    message.error(reason)
  } finally {
    commandBusy[child.child_id] = false
  }
}

const handleDelete = async (child) => {
  if (!window.confirm(`删除辅助设备 ${child.name || child.child_id}？`)) return
  busy.value = true
  try {
    stopPoll(child)
    await deleteChild(child.child_id)
    message.success('已删除')
    await refresh()
  } catch (error) {
    message.error(error?.response?.data?.error || error?.message || '删除失败')
  } finally {
    busy.value = false
  }
}

onMounted(refresh)
onBeforeUnmount(() => {
  pollTimers.forEach((timer) => clearTimeout(timer))
  pollTimers.clear()
})

defineExpose({ refresh })
</script>

<style scoped>
.helpers-panel {
  display: grid;
  gap: 16px;
}
.helpers-head {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  align-items: flex-start;
}
.kicker {
  font-size: 11px;
  letter-spacing: 0.08em;
  color: #7ea7d8;
}
.helpers-head h2 {
  margin: 4px 0;
  font-size: 22px;
}
.helpers-head p,
.add-card label span,
.meta,
.probe,
.empty,
.notice,
.run-hint {
  color: #9bb4d0;
  font-size: 13px;
}
.add-card {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
  padding: 14px;
  border: 1px solid rgba(120, 170, 220, 0.25);
  border-radius: 12px;
  background: rgba(8, 16, 28, 0.45);
}
.add-card label {
  display: grid;
  gap: 6px;
}
.add-card input {
  height: 34px;
  border-radius: 8px;
  border: 1px solid rgba(120, 170, 220, 0.28);
  background: rgba(0, 0, 0, 0.28);
  color: #e8f2ff;
  padding: 0 10px;
}
.add-actions {
  grid-column: 1 / -1;
  display: flex;
  justify-content: flex-end;
}
.child-list {
  display: grid;
  gap: 10px;
}
.child-card {
  display: grid;
  gap: 10px;
  padding: 12px;
  border-radius: 12px;
  border: 1px solid rgba(120, 170, 220, 0.22);
  background: rgba(10, 18, 30, 0.55);
}
.title-row {
  display: flex;
  gap: 8px;
  align-items: center;
  flex-wrap: wrap;
}
.badge {
  font-size: 11px;
  border-radius: 999px;
  padding: 2px 8px;
  border: 1px solid rgba(160, 180, 200, 0.35);
}
.badge.on {
  color: #9dffc8;
  border-color: rgba(120, 220, 170, 0.45);
}
.badge.warn {
  color: #ffd38a;
  border-color: rgba(255, 190, 90, 0.45);
}
.badge.bad {
  color: #ffb3c6;
  border-color: rgba(238, 135, 161, 0.5);
}
.caps {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.pill {
  font-size: 11px;
  padding: 2px 8px;
  border-radius: 999px;
  background: rgba(50, 110, 180, 0.28);
  color: #d7ebff;
}
.pill.soft {
  background: rgba(80, 90, 110, 0.35);
}
.child-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.probe.ok {
  color: #9dffc8;
}
.primary-button,
.ghost-button,
.danger-button {
  height: 32px;
  border-radius: 8px;
  padding: 0 12px;
  cursor: pointer;
  border: 1px solid rgba(120, 170, 220, 0.35);
  background: rgba(20, 35, 58, 0.9);
  color: #d6ebff;
}
.primary-button {
  background: linear-gradient(135deg, rgba(32, 160, 210, 0.9), rgba(40, 110, 210, 0.92));
  border-color: transparent;
}
.danger-button {
  border-color: rgba(238, 135, 161, 0.4);
  color: #ffd5e2;
}
.ghost-button.tiny {
  height: 24px;
  padding: 0 8px;
  font-size: 12px;
}
.primary-button:disabled,
.ghost-button:disabled,
.danger-button:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
.empty,
.notice {
  padding: 10px 12px;
  border-radius: 10px;
  background: rgba(0, 0, 0, 0.22);
}
.command-card {
  display: grid;
  gap: 10px;
  padding: 12px;
  border-radius: 10px;
  border: 1px dashed rgba(120, 170, 220, 0.35);
  background: rgba(6, 14, 26, 0.55);
}
.command-row {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  align-items: flex-end;
}
.command-field {
  display: grid;
  gap: 6px;
  min-width: 200px;
}
.command-field span {
  color: #9bb4d0;
  font-size: 12px;
}
.command-field select {
  height: 32px;
  border-radius: 8px;
  border: 1px solid rgba(120, 170, 220, 0.28);
  background: rgba(0, 0, 0, 0.28);
  color: #e8f2ff;
  padding: 0 8px;
}
.command-check {
  display: flex;
  gap: 6px;
  align-items: center;
  color: #9bb4d0;
  font-size: 12px;
}
.command-card textarea {
  width: 100%;
  border-radius: 8px;
  border: 1px solid rgba(120, 170, 220, 0.28);
  background: rgba(0, 0, 0, 0.28);
  color: #e8f2ff;
  padding: 8px 10px;
  font: inherit;
  resize: vertical;
}
.command-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  align-items: center;
  justify-content: flex-end;
}
.command-warn {
  margin-right: auto;
  color: #ffd38a;
  font-size: 12px;
}
.job-box {
  display: grid;
  gap: 8px;
  padding: 10px;
  border-radius: 8px;
  background: rgba(0, 0, 0, 0.26);
}
.job-line {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  align-items: center;
  color: #9bb4d0;
  font-size: 12px;
}
.job-line code {
  color: #cfe6ff;
}
.job-box pre {
  margin: 0;
  max-height: 260px;
  overflow: auto;
  white-space: pre-wrap;
  word-break: break-word;
  color: #deedff;
  font-size: 12px;
  line-height: 1.55;
}
.job-error {
  margin: 0;
  color: #ffb3c6;
  font-size: 12px;
  white-space: pre-wrap;
}
.job-artifacts {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  font-size: 12px;
  color: #9dffc8;
}
@media (max-width: 900px) {
  .add-card {
    grid-template-columns: 1fr;
  }
  .helpers-head {
    flex-direction: column;
  }
}
</style>
