<template>
  <div class="wb-page">
    <header class="wb-head">
      <div>
        <PageBackLink />
        <div class="kicker">HELPER WORKBENCH</div>
        <h1>远程协作工作台</h1>
        <p>向辅助 Worker 发任务或传输文件；接收后的文件统一在文件仓库处理。</p>
      </div>
      <div class="head-actions">
        <button class="ghost" type="button" :disabled="loading" @click="refresh">刷新目标</button>
        <button class="primary" type="button" @click="goSettings">辅助设备设置</button>
      </div>
    </header>

    <section class="wb-shell" :class="{ 'has-workspace': selected?.target_kind === 'remote_worker' }">
      <aside class="wb-side">
        <div class="side-title">目标</div>
        <div v-if="!remoteTargets.length" class="empty">还没有已绑定的 Worker。先到设置 → 远程 Worker 绑定另一台设备。</div>
        <button
          v-for="t in remoteTargets"
          :key="t.target_id"
          type="button"
          class="target"
          :class="{ active: selectedId === t.target_id, disabled: t.enabled === false }"
          :disabled="busy"
          @click="selectTarget(t)"
        >
          <div class="target-top">
            <strong>{{ t.name || t.target_id }}</strong>
            <span class="pill" :class="t.target_kind">{{ kindLabel(t.target_kind) }}</span>
          </div>
          <div class="target-sub">{{ t.summary || t.site_name || t.target_id }}</div>
        </button>
      </aside>

      <main class="wb-main">
        <div v-if="!selected" class="empty main-empty">请选择左侧目标开始交互。</div>
        <template v-else>
          <div class="main-meta">
            <div>
              <h2>{{ selected.name || selected.target_id }}</h2>
              <p>{{ kindLabel(selected.target_kind) }} · {{ selected.summary || selected.site_name || '-' }}</p>
            </div>
            <div class="meta-actions">
              <select v-model="remoteCli" class="ghost remote-cli-select" @change="switchCli">
                <option v-for="cli in remoteCliOptions" :key="cli" :value="cli">{{ cli }}</option>
              </select>
            </div>
          </div>

          <RemoteWorkerTerminal
            v-if="remoteTui"
            :key="`${selected.target_id}-${remoteTuiKey}`"
            :child-id="childIdOf(selected)"
            :cli-id="remoteCli"
            @session="onRemoteSession"
            @closed="remoteTui = false"
          />

          <div v-if="notice" class="notice">{{ notice }}</div>
        </template>
      </main>

      <aside v-if="selected" class="wb-files">
        <div class="files-head">
          <div class="side-title">会话文件</div>
          <button class="ghost" type="button" :disabled="filesBusy || !fileSessionId" @click="refreshSessionFiles">刷新</button>
        </div>
        <select v-model="fileSessionId" class="fm-select" @change="refreshSessionFiles">
          <option value="">选择会话文件夹</option>
          <option v-for="item in sessionList" :key="item.terminalId" :value="item.terminalId">
            {{ item.label || (item.cli + ' · ' + shortFolder(item.folder)) }}
          </option>
        </select>
        <label class="fm-upload">
          上传文件
          <input type="file" :disabled="filesBusy || !fileSessionId" @change="pushToSession" />
        </label>
        <div v-if="!fileSessionId" class="empty">打开会话后，这里会显示它的工作文件夹。</div>
        <div v-else-if="!fileItems.length" class="empty">{{ filesBusy ? '加载中…' : '空文件夹，双击下载，上传即推给 CLI。' }}</div>
        <ul v-else class="fm-list">
          <li v-for="item in fileItems" :key="item.path" @dblclick="downloadSessionFile(item)">
            <span class="fm-name">{{ item.path }}</span>
            <span class="fm-size">{{ formatSize(item.size) }}</span>
          </li>
        </ul>
        <p v-if="fileSessionId" class="fm-hint">双击文件下载到本机。</p>
      </aside>

    </section>

    <div v-if="sourcePickerVisible" class="source-modal-backdrop" @click.self="closeWarehouseSourcePicker">
      <section class="source-modal">
        <header class="source-modal-head">
          <div>
            <h3>从文件仓库发送</h3>
            <p>只显示允许发送给该 Worker 的临时区、资料库、笔记和信源文件。</p>
          </div>
          <button class="ghost" type="button" @click="closeWarehouseSourcePicker">关闭</button>
        </header>
        <input v-model="sourceSearch" class="source-search" type="search" placeholder="搜索文件名或路径" />
        <div class="source-list">
          <button
            v-for="source in filteredWarehouseSources"
            :key="source.source_id"
            class="source-item"
            type="button"
            :disabled="sourcePickerBusy"
            @click="sendWarehouseSource(source)"
          >
            <strong>{{ source.name }}</strong>
            <span>{{ source.scope }} · {{ source.path }} · {{ formatSize(source.size) }}</span>
          </button>
          <p v-if="!filteredWarehouseSources.length" class="empty">{{ sourcePickerBusy ? '正在读取文件仓库…' : '没有可发送的文件' }}</p>
        </div>
      </section>
    </div>
  </div>
</template>

<script setup>
import PageBackLink from '@/components/PageBackLink.vue'
import RemoteWorkerTerminal from '@/components/RemoteWorkerTerminal.vue'
import { computed, nextTick, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { message } from 'ant-design-vue'
import { getWorkbench, workbenchSend, workbenchStatus } from '@/api/workbench'
import { openLocalProviderSession, getLocalProviderSessionHistory } from '@/api/remoteDevices'
import {
  importChildArtifact,
  importChildWorkspaceFile,
  listChildTerminalFiles,
  listChildTerminalHistory,
  listChildWorkspace,
  listChildWorkspaceSources,
  probeChild,
  pushChildTerminalFile,
  sendChildWorkspaceFile
} from '@/api/children'

const router = useRouter()
const loading = ref(false)
const busy = ref(false)
const targets = ref([])
const selectedId = ref('')
const draft = ref('')
const dryRun = ref(false)
const notice = ref('')
const logs = ref([])
const localConversationId = ref('')
const fileZone = ref('storage')
const fileItems = ref([])
const filesBusy = ref(false)
const filesNotice = ref('')
const pendingArtifacts = ref([])
const sourcePickerVisible = ref(false)
const sourcePickerBusy = ref(false)
const sourceSearch = ref('')
const warehouseSources = ref([])

const remoteTargets = computed(() => targets.value.filter((t) => t.target_kind === 'remote_worker'))
const selected = computed(() => remoteTargets.value.find((t) => t.target_id === selectedId.value) || null)
const remoteCli = ref('opencode')
const remoteCliOptions = ['opencode', 'codex', 'claude', 'deepseek_harness']
const remoteTui = ref(false)
const remoteSession = ref(null)
const sessionList = ref([])
const fileSessionId = ref('')
const remoteTuiKey = ref(0)
const switchCli = () => {
  remoteTuiKey.value += 1
  remoteTui.value = true
}
const onRemoteSession = (session) => {
  remoteSession.value = session || null
  if (session) {
    const existing = sessionList.value.find((item) => item.terminalId === session.terminalId)
    if (!existing) {
      sessionList.value.unshift({ ...session, cli: remoteCli.value })
    }
    fileSessionId.value = session.terminalId
    refreshSessionFiles()
  }
}
const shortFolder = (folder) => String(folder || '').split(/[\\/]/).slice(-2).join('/')
const loadSessionHistory = async () => {
  if (!selected.value) return
  try {
    const data = await listChildTerminalHistory(childIdOf(selected.value))
    const rows = Array.isArray(data?.sessions) ? data.sessions : []
    for (const row of rows) {
      const key = String(row.cli_id || '')
      if (!key) continue
      const label = `${key} · ${String(row.updated_at || '').slice(0, 16)}`
      const existing = sessionList.value.find((item) => item.terminalId === key)
      if (existing) {
        existing.label = label
        existing.sessionId = row.session_id || ''
        continue
      }
      sessionList.value.push({
        terminalId: key,
        folder: row.folder,
        cli: key,
        label,
        sessionId: row.session_id || '',
        history: true
      })
    }
  } catch (error) { /* history is best-effort */ }
}
const downloadSessionFile = (item) => {
  if (!selected.value || !fileSessionId.value || !item?.path) return
  const url = `/api/agent/children/${encodeURIComponent(childIdOf(selected.value))}/terminal/${encodeURIComponent(fileSessionId.value)}/files/download?path=${encodeURIComponent(item.path)}`
  window.open(url, '_blank')
}
const refreshSessionFiles = async () => {
  if (!selected.value || !fileSessionId.value) return
  filesBusy.value = true
  try {
    const data = await listChildTerminalFiles(childIdOf(selected.value), fileSessionId.value)
    fileItems.value = Array.isArray(data?.files) ? data.files : []
  } catch (error) {
    fileItems.value = []
  } finally {
    filesBusy.value = false
  }
}
const pushToSession = async (event) => {
  const file = event?.target?.files?.[0]
  if (!file || !selected.value || !fileSessionId.value) return
  filesBusy.value = true
  try {
    const data = await pushChildTerminalFile(childIdOf(selected.value), fileSessionId.value, file)
    if (!data?.success) throw new Error(data?.error || '推送失败')
    filesNotice.value = `已推送 ${data.path}`
    await refreshSessionFiles()
  } catch (error) {
    filesNotice.value = error?.response?.data?.error || error?.message || '推送失败'
  } finally {
    filesBusy.value = false
    if (event?.target) event.target.value = ''
  }
}
const filteredWarehouseSources = computed(() => {
  const keyword = String(sourceSearch.value || '').trim().toLowerCase()
  if (!keyword) return warehouseSources.value
  return warehouseSources.value.filter((item) => `${item.name || ''} ${item.path || ''} ${item.scope || ''}`.toLowerCase().includes(keyword))
})
const composerPlaceholder = computed(() => {
  if (!selected.value) return ''
  if (selected.value.target_kind === 'remote_worker') {
    return dryRun.value
      ? '向辅助 Worker 发送任务（当前 dry-run，不跑真实模型）… Ctrl+Enter 发送'
      : '向辅助 Worker 发送真实任务（会跑 toolkit/CLI）… Ctrl+Enter 发送'
  }
  return '向本机 CLI 外部智能体发送提示词… Ctrl+Enter 发送'
})

const kindLabel = (kind) => {
  if (kind === 'remote_worker') return '辅助 Worker'
  if (kind === 'local_provider') return '本机 CLI'
  return kind || '目标'
}

const childIdOf = (target) => {
  if (!target) return ''
  if (target.child_id) return String(target.child_id)
  return String(target.target_id || '').replace(/^(worker|child):/, '')
}

const formatSize = (size) => {
  const n = Number(size || 0)
  if (n < 1024) return `${n} B`
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`
  return `${(n / (1024 * 1024)).toFixed(1)} MB`
}

const pushLog = (role, text) => {
  // The workbench no longer renders a log panel; keep the newest line in the
  // footer notice so probe/import feedback stays visible.
  notice.value = String(text || '')
  logs.value.push({ role, text: String(text || '') })
}

const refresh = async () => {
  loading.value = true
  try {
    const data = await getWorkbench(selectedId.value || '')
    targets.value = Array.isArray(data?.targets) ? data.targets : []
    const workers = targets.value.filter((t) => t.target_kind === 'remote_worker')
    if (!workers.some((t) => t.target_id === selectedId.value)) {
      selectedId.value = String(workers[0]?.target_id || '')
    }
    notice.value = `Worker ${workers.length}`
  } catch (error) {
    message.error(error?.response?.data?.error || error?.message || '加载目标失败')
  } finally {
    loading.value = false
  }
}

const selectTarget = (t) => {
  selectedId.value = t.target_id
  localConversationId.value = ''
  logs.value = []
  pendingArtifacts.value = []
  pushLog('system', `已选择：${t.name || t.target_id}（${kindLabel(t.target_kind)}）`)
  if (t.target_kind === 'remote_worker') {
    switchCli()
    loadSessionHistory()
  }
  // The file panel is bound to the live TUI session, not to a shared zone.
  remoteSession.value = null
  fileItems.value = []
  filesNotice.value = ''
}

const switchZone = (zone) => {
  fileZone.value = zone
  refreshFiles()
}

const refreshFiles = async () => {
  if (!selected.value || selected.value.target_kind !== 'remote_worker') return
  filesBusy.value = true
  try {
    const data = await listChildWorkspace(childIdOf(selected.value), {
      zone: fileZone.value,
      recursive: 1
    })
    fileItems.value = Array.isArray(data?.items) ? data.items.filter((item) => !item.is_dir) : []
    filesNotice.value = data?.success
      ? `${fileZone.value === 'temp' ? '临时区' : '存储区'} ${fileItems.value.length} 个文件`
      : data?.error || '读取失败'
  } catch (error) {
    fileItems.value = []
    filesNotice.value = error?.response?.data?.error || error?.message || '读取存储失败'
  } finally {
    filesBusy.value = false
  }
}

const uploadLocalFile = async (event) => {
  const input = event?.target
  const file = input?.files?.[0]
  if (!file || !selected.value || selected.value.target_kind !== 'remote_worker') return
  filesBusy.value = true
  try {
    const form = new FormData()
    form.append('zone', fileZone.value)
    form.append('path', file.name)
    form.append('file', file)
    const data = await sendChildWorkspaceFile(childIdOf(selected.value), form)
    if (data?.success) {
      message.success(`已传到 Worker ${fileZone.value === 'temp' ? '临时区' : '存储区'}`)
      await refreshFiles()
    } else {
      message.warning(data?.error || '上传失败')
    }
  } catch (error) {
    message.error(error?.response?.data?.error || error?.message || '上传失败')
  } finally {
    filesBusy.value = false
    if (input) input.value = ''
  }
}

const openWarehouseSourcePicker = async () => {
  if (!selected.value || selected.value.target_kind !== 'remote_worker') return
  sourcePickerVisible.value = true
  sourceSearch.value = ''
  sourcePickerBusy.value = true
  try {
    const data = await listChildWorkspaceSources(childIdOf(selected.value), { limit: 160 })
    warehouseSources.value = Array.isArray(data?.sources) ? data.sources : []
  } catch (error) {
    warehouseSources.value = []
    message.error(error?.response?.data?.error || error?.message || '读取文件仓库失败')
  } finally {
    sourcePickerBusy.value = false
  }
}

const closeWarehouseSourcePicker = () => {
  if (sourcePickerBusy.value) return
  sourcePickerVisible.value = false
}

const sendWarehouseSource = async (source) => {
  if (!selected.value || selected.value.target_kind !== 'remote_worker' || !source?.source_id) return
  sourcePickerBusy.value = true
  filesBusy.value = true
  try {
    const data = await sendChildWorkspaceFile(childIdOf(selected.value), {
      zone: fileZone.value,
      path: source.name,
      source_id: source.source_id,
      overwrite: true
    })
    if (!data?.success) throw new Error(data?.error || '发送失败')
    filesNotice.value = `已从文件仓库发送 ${source.name} 到 Worker ${fileZone.value === 'temp' ? '临时区' : '存储区'}`
    message.success('已发送到 Worker')
    sourcePickerVisible.value = false
    await refreshFiles()
  } catch (error) {
    message.error(error?.response?.data?.error || error?.message || '发送失败')
  } finally {
    sourcePickerBusy.value = false
    filesBusy.value = false
  }
}

const importWorkspaceFile = async (item) => {
  if (!selected.value || selected.value.target_kind !== 'remote_worker') return
  filesBusy.value = true
  try {
    const data = await importChildWorkspaceFile(childIdOf(selected.value), {
      zone: fileZone.value,
      path: item.path
    })
    if (data?.success) {
      const dest = data.host_temp_rel || data.saved_path
      filesNotice.value = `已进入主系统 Worker 收件箱：${dest}`
      pushLog('system', `已从 Worker 拉回 ${item.path} → 收件箱 ${dest}`)
      message.success('已接收到主系统收件箱')
    } else {
      message.warning(data?.error || '下载失败')
    }
  } catch (error) {
    message.error(error?.response?.data?.error || error?.message || '下载失败')
  } finally {
    filesBusy.value = false
  }
}

const importArtifact = async (item) => {
  if (!selected.value || selected.value.target_kind !== 'remote_worker' || !item?.path) return
  busy.value = true
  try {
    const runId = item.run_id
    if (runId) {
      const data = await importChildArtifact(childIdOf(selected.value), runId, item.path)
      if (data?.success) {
        pushLog('system', `产物已进入主系统 Worker 收件箱：${data.host_temp_path || data.saved_path}`)
        message.success('产物已接收到主系统收件箱')
        return
      }
    }
    const data = await importChildWorkspaceFile(childIdOf(selected.value), {
      zone: 'temp',
      path: item.workspace_path || `runs/${runId || ''}/${item.path}`.replace(/\/+/g, '/')
    })
    if (data?.success) {
      pushLog('system', `产物已进入主系统 Worker 收件箱：${data.host_temp_path || data.saved_path}`)
      message.success('产物已接收到主系统收件箱')
    } else {
      message.warning(data?.error || '拉回失败')
    }
  } catch (error) {
    message.error(error?.response?.data?.error || error?.message || '拉回失败')
  } finally {
    busy.value = false
    await refreshFiles()
  }
}

const goSettings = () => router.push('/remote-devices/settings')

const openWorkerInbox = () => {
  const workerId = childIdOf(selected.value)
  router.push({ name: 'workspace', query: { scope: 'worker_inbox', worker_id: workerId || undefined } })
}

const probeSelected = async () => {
  if (!selected.value || selected.value.target_kind !== 'remote_worker') return
  busy.value = true
  try {
    const childId = selected.value.worker_id || selected.value.child_id || String(selected.value.target_id || '').replace(/^(worker|child):/, '')
    const data = await probeChild(childId)
    if (data?.success) {
      pushLog('system', `探测成功：${JSON.stringify(data?.node_info?.caps || data?.last_probe || {}, null, 2)}`)
      message.success('探测成功')
      await refresh()
    } else {
      pushLog('system', `探测失败：${data?.error || 'unknown'}`)
      message.warning(data?.error || '探测失败')
    }
  } catch (error) {
    pushLog('system', `探测失败：${error?.message || error}`)
    message.error('探测失败')
  } finally {
    busy.value = false
  }
}

const openCliSession = async () => {
  if (!selected.value || selected.value.target_kind !== 'local_provider') return
  busy.value = true
  try {
    const data = await openLocalProviderSession({
      target_id: selected.value.target_id,
      target_kind: 'local_provider'
    })
    localConversationId.value = String(data?.conversation_id || '')
    pushLog('system', `已连接 CLI 会话：${localConversationId.value || '(none)'} strategy=${data?.session?.strategy || '-'}`)
    const msgs = Array.isArray(data?.messages) ? data.messages : []
    msgs.slice(-8).forEach((m) => pushLog(m.role || 'assistant', m.text || m.content || JSON.stringify(m)))
    message.success('CLI 会话已打开')
  } catch (error) {
    pushLog('system', `连接 CLI 失败：${error?.response?.data?.message || error?.message || error}`)
    message.error('连接 CLI 失败')
  } finally {
    busy.value = false
  }
}

const pollUntilDone = async ({ target_kind, target_id, request_id }) => {
  for (let i = 0; i < 120; i += 1) {
    await new Promise((r) => setTimeout(r, 1500))
    const st = await workbenchStatus({ target_kind, target_id, request_id })
    if (st?.done) return st
    if (i % 4 === 0) pushLog('system', `等待中… status=${st?.status || 'running'}`)
  }
  return { done: true, status: 'timeout', final_text: '轮询超时' }
}

const send = async () => {
  const text = draft.value.trim()
  if (!text || !selected.value || busy.value) return
  busy.value = true
  draft.value = ''
  pushLog('user', text)
  try {
    const payload = {
      target_id: selected.value.target_id,
      target_kind: selected.value.target_kind,
      message: text,
      dry_run: selected.value.target_kind === 'remote_worker' ? dryRun.value : false,
      sync: false
    }
    const data = await workbenchSend(payload)
    if (selected.value.target_kind === 'remote_worker') {
      const requestId = data?.request_id
      let result = data
      if (requestId && !['succeeded', 'failed', 'cancelled', 'completed'].includes(String(data?.status || ''))) {
        pushLog('system', `已提交 Worker request_id=${requestId}`)
        result = await pollUntilDone({
          target_kind: 'remote_worker',
          target_id: selected.value.target_id,
          request_id: requestId
        })
      }
      if (result?.success || result?.status === 'succeeded') {
        pushLog('assistant', result.final_text || '(empty)')
        const artifacts = Array.isArray(result.artifacts) ? result.artifacts : []
        pendingArtifacts.value = artifacts.map((item) => ({ ...item, run_id: requestId }))
        if (artifacts.length) {
          pushLog('system', `产物：${artifacts.map((a) => a.path || a.name).join(', ')}（可点下方接收到主系统收件箱）`)
        }
        message.success('Worker 执行完成')
        await refreshFiles()
      } else {
        pushLog('system', `失败：${result?.final_text || result?.message || result?.raw?.error || 'unknown'}`)
        message.warning('Worker 执行失败')
      }
    } else {
      // local CLI queued
      const requestId = data?.request_id
      pushLog('system', `已提交本机 CLI 队列 request_id=${requestId}`)
      if (data?.status === 'queued' || data?.accepted) {
        const st = await pollUntilDone({
          target_kind: 'local_provider',
          target_id: selected.value.target_id,
          request_id: requestId
        })
        pushLog('assistant', st?.final_text || JSON.stringify(st, null, 2))
        if (localConversationId.value) {
          try {
            const hist = await getLocalProviderSessionHistory({ conversation_id: localConversationId.value })
            const msgs = Array.isArray(hist?.messages) ? hist.messages : []
            if (msgs.length) {
              pushLog('system', `会话消息数：${msgs.length}`)
            }
          } catch (_) {}
        }
      } else if (data?.success) {
        pushLog('assistant', data.final_text || '(empty)')
      } else {
        pushLog('system', `失败：${data?.message || data?.final_text || 'unknown'}`)
      }
    }
  } catch (error) {
    pushLog('system', `发送失败：${error?.response?.data?.message || error?.message || error}`)
    message.error('发送失败')
  } finally {
    busy.value = false
  }
}

onMounted(async () => {
  await refresh()
  if (selected.value) selectTarget(selected.value)
})
</script>

<style lang="less" scoped>
.wb-page {
  height: calc(100vh - 24px);
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 16px;
  color: #e6f0ff;
  background: linear-gradient(180deg, #0b121c, #101a28);
}
.wb-head {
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
.wb-head h1 {
  margin: 4px 0;
  font-size: 24px;
}
.wb-head p,
.target-sub,
.notice,
.empty,
.main-meta p {
  color: #9bb4d0;
  font-size: 13px;
}
.head-actions,
.meta-actions {
  display: flex;
  gap: 8px;
  align-items: center;
  flex-wrap: wrap;
}
.wb-shell {
  flex: 1;
  min-height: 420px;
  display: grid;
  grid-template-columns: 280px minmax(0, 1fr);
  gap: 12px;
}
.wb-shell.has-workspace {
  grid-template-columns: 240px minmax(0, 1fr) 320px;
}
.wb-side,
.wb-main {
  border: 1px solid rgba(120, 170, 220, 0.22);
  border-radius: 14px;
  background: rgba(8, 14, 24, 0.72);
  min-height: 0;
}
.wb-side {
  padding: 12px;
  overflow: auto;
}
.side-title {
  font-weight: 700;
  margin-bottom: 10px;
}
.target {
  width: 100%;
  text-align: left;
  border: 1px solid transparent;
  background: rgba(255, 255, 255, 0.03);
  color: inherit;
  border-radius: 10px;
  padding: 10px;
  margin-bottom: 8px;
  cursor: pointer;
}
.target.active {
  border-color: rgba(80, 170, 255, 0.55);
  background: rgba(40, 110, 190, 0.22);
}
.target-top {
  display: flex;
  justify-content: space-between;
  gap: 8px;
  align-items: center;
}
.pill {
  font-size: 11px;
  border-radius: 999px;
  padding: 2px 8px;
  background: rgba(80, 100, 130, 0.35);
}
.pill.child {
  background: rgba(40, 150, 120, 0.35);
  color: #bfffe8;
}
.pill.local_provider {
  background: rgba(40, 120, 190, 0.35);
  color: #cfe9ff;
}
.wb-main {
  display: flex;
  flex-direction: column;
  padding: 12px;
  gap: 10px;
}
.main-meta {
  display: flex;
  justify-content: space-between;
  gap: 10px;
  align-items: flex-start;
}
.main-meta h2 {
  margin: 0;
  font-size: 18px;
}
.log-box {
  flex: 1;
  min-height: 240px;
  overflow: auto;
  border-radius: 10px;
  border: 1px solid rgba(120, 170, 220, 0.18);
  background: rgba(0, 0, 0, 0.28);
  padding: 10px;
}
.log-item {
  margin-bottom: 10px;
}
.log-role {
  font-size: 11px;
  color: #7ea7d8;
  margin-bottom: 2px;
  text-transform: uppercase;
}
.log-item pre {
  margin: 0;
  white-space: pre-wrap;
  word-break: break-word;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12.5px;
}
.log-item.user pre {
  color: #d7ecff;
}
.log-item.assistant pre {
  color: #d9ffe8;
}
.composer {
  display: grid;
  grid-template-columns: 1fr auto;
  gap: 8px;
}

.wb-main :deep(.remote-tui) {
  flex: 1;
  min-height: 320px;
}
.composer textarea {
  border-radius: 10px;
  border: 1px solid rgba(120, 170, 220, 0.28);
  background: rgba(0, 0, 0, 0.28);
  color: inherit;
  padding: 10px;
  resize: vertical;
}
.primary,
.ghost {
  height: 34px;
  border-radius: 8px;
  padding: 0 12px;
  cursor: pointer;
  border: 1px solid rgba(120, 170, 220, 0.35);
  background: rgba(20, 35, 58, 0.9);
  color: #d6ebff;
}
.primary {
  background: linear-gradient(135deg, rgba(32, 160, 210, 0.9), rgba(40, 110, 210, 0.92));
  border-color: transparent;
}
.primary:disabled,
.ghost:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
.dry {
  display: inline-flex;
  gap: 6px;
  align-items: center;
  font-size: 12px;
  color: #9bb4d0;
}
.notice,
.empty {
  padding: 10px;
  border-radius: 8px;
  background: rgba(0, 0, 0, 0.2);
}
.wb-files {
  padding: 12px;
  overflow: auto;
  border: 1px solid rgba(120, 170, 220, 0.22);
  border-radius: 14px;
  background: rgba(8, 14, 24, 0.72);
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.files-head {
  display: flex;
  justify-content: space-between;
  gap: 8px;
  align-items: flex-start;
}
.files-head-actions {
  display: flex;
  align-items: center;
  gap: 6px;
}
.zone-tabs,
.artifact-row,
.upload-row,
.send-row {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
}
.zone-tabs .ghost.active {
  border-color: rgba(80, 170, 255, 0.55);
  background: rgba(40, 110, 190, 0.22);
}
.upload-row {
  font-size: 12px;
  color: #9bb4d0;
}
.upload-row input {
  max-width: 100%;
  color: inherit;
}
.send-row {
  padding: 8px;
  border: 1px solid rgba(120, 170, 220, 0.18);
  border-radius: 10px;
  color: #9bb4d0;
  font-size: 12px;
}
.source-modal-backdrop {
  position: fixed;
  inset: 0;
  z-index: 1200;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 18px;
  background: rgba(3, 9, 17, 0.68);
  backdrop-filter: blur(4px);
}
.source-modal {
  width: min(680px, 100%);
  max-height: min(680px, calc(100vh - 36px));
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 16px;
  border: 1px solid rgba(101, 192, 242, 0.4);
  border-radius: 14px;
  background: #101d2d;
  box-shadow: 0 24px 80px rgba(0, 0, 0, 0.45);
}
.source-modal-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}
.source-modal-head h3 { margin: 0; font-size: 16px; }
.source-modal-head p { margin: 5px 0 0; color: #9bb4d0; font-size: 12px; }
.source-search {
  width: 100%;
  box-sizing: border-box;
  height: 34px;
  padding: 0 10px;
  border: 1px solid rgba(120, 170, 220, 0.3);
  border-radius: 8px;
  background: rgba(7, 14, 25, 0.8);
  color: #e6f0ff;
}
.source-list {
  min-height: 0;
  overflow: auto;
  display: grid;
  gap: 7px;
}
.source-item {
  width: 100%;
  display: grid;
  gap: 3px;
  padding: 10px;
  border: 1px solid rgba(120, 170, 220, 0.2);
  border-radius: 9px;
  background: rgba(7, 14, 25, 0.5);
  color: inherit;
  text-align: left;
  cursor: pointer;
}
.source-item:hover:not(:disabled) { border-color: rgba(93, 189, 246, 0.66); background: rgba(33, 97, 151, 0.22); }
.source-item:disabled { opacity: 0.55; cursor: wait; }
.source-item span { overflow: hidden; color: #9bb4d0; font-size: 11px; text-overflow: ellipsis; white-space: nowrap; }
.file-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  gap: 8px;
}
.file-list li {
  display: grid;
  gap: 6px;
  padding: 8px;
  border-radius: 10px;
  border: 1px solid rgba(120, 170, 220, 0.18);
  background: rgba(0, 0, 0, 0.22);
}
.file-list strong {
  display: block;
  font-size: 12px;
  word-break: break-all;
}
.file-list span {
  font-size: 11px;
  color: #9bb4d0;
}
.artifact-row {
  font-size: 12px;
  color: #9bb4d0;
}
@media (max-width: 1100px) {
  .wb-shell,
  .wb-shell.has-workspace {
    grid-template-columns: 1fr;
  }
  .wb-head,
  .main-meta {
    flex-direction: column;
  }
}
@import "../styles/command/pages/helper-workbench.less";

.wb-tabs {
  display: flex;
  gap: 6px;
  padding: 2px;
  border-radius: 10px;
  background: rgba(15, 23, 42, .06);
  align-self: flex-start;
}

.wb-tabs button {
  border: none;
  background: transparent;
  padding: 5px 16px;
  border-radius: 8px;
  font-size: 13px;
  color: var(--command-ink-soft);
  cursor: pointer;
}

.wb-tabs button.active {
  background: #fff;
  color: var(--command-ink);
  box-shadow: 0 1px 4px rgba(15, 23, 42, .12);
}

.file-manager {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 10px;
  border: 1px solid rgba(var(--command-gold-rgb), .26);
  border-radius: 12px;
  background: rgba(255, 255, 255, .55);
}

.fm-bar {
  display: flex;
  gap: 8px;
  align-items: center;
}

.fm-select {
  flex: 1;
  min-width: 0;
  padding: 6px 10px;
  border-radius: 8px;
  border: 1px solid rgba(var(--command-gold-rgb), .35);
  background: #fff;
  color: var(--command-ink);
  font-size: 12px;
}

.fm-upload {
  padding: 6px 12px;
  border-radius: 8px;
  border: 1px solid rgba(var(--command-gold-rgb), .4);
  background: #fff;
  color: var(--command-ink);
  font-size: 12px;
  cursor: pointer;
}

.fm-upload input { display: none; }

.fm-list {
  flex: 1;
  min-height: 0;
  overflow: auto;
  margin: 0;
  padding: 0;
  list-style: none;
  border-top: 1px solid rgba(15, 23, 42, .08);
}

.fm-list li {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  padding: 7px 6px;
  border-bottom: 1px solid rgba(15, 23, 42, .06);
  font-size: 13px;
  color: var(--command-ink);
  cursor: default;
  user-select: none;
}

.fm-list li:hover { background: rgba(var(--command-blue-rgb), .08); }
.fm-size { color: var(--command-ink-soft); font-size: 12px; }
.fm-hint { margin: 0; font-size: 12px; color: var(--command-ink-faint); }


.wb-files {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 12px;
  min-height: 0;
  overflow: hidden;
}

.wb-files .files-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.wb-files .fm-select {
  flex: 0 0 auto;
  width: 100%;
}

.wb-files .fm-list {
  flex: 1;
  min-height: 0;
  overflow: auto;
  border: 1px solid rgba(15, 23, 42, .08);
  border-radius: 8px;
}

</style>