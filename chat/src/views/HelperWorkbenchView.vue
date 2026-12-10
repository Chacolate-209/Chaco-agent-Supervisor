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
                <option v-for="cli in remoteCliOptions" :key="cli" :value="cli">{{ cliLabel(cli) }}</option>
              </select>
            </div>
          </div>

          <RemoteWorkerTerminal
            v-if="remoteTui && remoteCliIsTerminal"
            :key="`${selected.target_id}-${remoteTuiKey}`"
            :child-id="childIdOf(selected)"
            :cli-id="remoteCli"
            @session="onRemoteSession"
            @closed="remoteTui = false"
          />

          <RemoteWorkerAsk
            v-else-if="selected && !remoteCliIsTerminal"
            :key="`${selected.target_id}-${remoteCli}-ask`"
            :child-id="childIdOf(selected)"
            :cli-id="remoteCli"
            :cli-label="remoteCli"
          />

          <div v-if="notice" class="notice">{{ notice }}</div>
        </template>
      </main>

      <aside
        v-if="selected"
        class="wb-files"
        :class="{ dragging: fmDragging }"
        @dragover.prevent="fmDragging = true"
        @dragleave="fmDragging = false"
        @drop.prevent="fmDrop"
      >
        <div class="files-head">
          <div class="side-title">Worker 工作区</div>
          <div class="files-head-actions">
            <label class="ghost fm-upload-inline" :class="{ disabled: fmBusy }">
              上传
              <input type="file" multiple :disabled="fmBusy" @change="fmUpload" />
            </label>
            <button class="ghost" type="button" :disabled="fmBusy" @click="fmRefresh">刷新</button>
          </div>
        </div>
        <nav class="fm-breadcrumb">
          <button type="button" class="fm-up" :disabled="fmBusy || !fmPath" @click="fmUp">↑ 上一级</button>
          <span class="fm-path">{{ fmPath || 'workspace' }}</span>
        </nav>
        <p v-if="fmNotice" class="fm-notice">{{ fmNotice }}</p>
        <div v-if="!fmEntries.length" class="empty">{{ fmBusy ? '加载中…' : '这个目录是空的。' }}</div>
        <ul v-else class="fm-list">
          <li v-for="item in fmEntries" :key="item.path">
            <button class="fm-entry" type="button" @click="item.is_dir ? fmEnter(item) : fmDownload(item)">
              <span class="fm-icon">{{ item.is_dir ? '▸' : '·' }}</span>
              <span class="fm-name" :title="item.name">{{ item.name }}</span>
              <span class="fm-size">{{ item.is_dir ? '' : formatSize(item.size) }}</span>
            </button>
            <button class="fm-pull" type="button" :disabled="fmBusy" @click.stop="item.is_dir ? fmConfirmDelete(item) : fmDownload(item)">
              {{ item.is_dir ? '删除' : '拉取' }}
            </button>
            <button v-if="!item.is_dir" class="fm-del" type="button" :disabled="fmBusy" @click.stop="fmConfirmDelete(item)">删</button>
          </li>
        </ul>
        <p class="fm-hint">点目录进入；拉取落到主系统 Worker 收件箱。</p>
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
                <option v-for="cli in remoteCliOptions" :key="cli" :value="cli">{{ cliLabel(cli) }}</option>
              </select>
            </div>
          </div>

          <RemoteWorkerTerminal
            v-if="remoteTui && remoteCliIsTerminal"
            :key="`${selected.target_id}-${remoteTuiKey}`"
            :child-id="childIdOf(selected)"
            :cli-id="remoteCli"
            @session="onRemoteSession"
            @closed="remoteTui = false"
          />

          <RemoteWorkerAsk
            v-else-if="selected && !remoteCliIsTerminal"
            :key="`${selected.target_id}-${remoteCli}-ask`"
            :child-id="childIdOf(selected)"
            :cli-id="remoteCli"
            :cli-label="remoteCli"
          />

          <div v-if="notice" class="notice">{{ notice }}</div>
        </template>
      </main>

      <aside
        v-if="selected"
        class="wb-files"
        :class="{ dragging: sessionDragging }"
        @dragover.prevent="sessionDragging = true"
        @dragleave="sessionDragging = false"
        @drop.prevent="dropToSession"
      >
        <div class="files-head">
          <div class="side-title">CLI 工作区</div>
          <div class="files-head-actions">
            <button class="ghost" type="button" :disabled="filesBusy || !fileSessionId" @click="openWarehouseSourcePicker">从仓库发送</button>
            <button class="ghost" type="button" :disabled="filesBusy || !fileSessionId" @click="refreshSessionFiles">刷新</button>
          </div>
        </div>
        <select v-model="fileSessionId" class="fm-select" @change="refreshSessionFiles">
          <option value="">选择会话文件夹</option>
          <option v-for="item in sessionList" :key="item.terminalId" :value="item.terminalId">
            {{ item.label || (item.cli + ' · ' + shortFolder(item.folder)) }}
          </option>
        </select>
        <label class="fm-upload">
          从本机发送
          <input type="file" multiple :disabled="filesBusy || !fileSessionId" @change="pushToSession" />
        </label>
        <div v-if="fileSessionId" class="fm-drop-hint">拖文件到这里，发送给当前 CLI</div>
        <p v-if="filesNotice" class="fm-notice">{{ filesNotice }}</p>
        <div v-if="!fileSessionId" class="empty">打开会话后，这里会显示它的工作文件夹。</div>
        <div v-else-if="!fileItems.length" class="empty">{{ filesBusy ? '加载中…' : '当前 CLI 工作区为空，可从本机或仓库发送文件。' }}</div>
        <ul v-else class="fm-list">
          <li v-for="item in fileItems" :key="item.path" @dblclick="pullSessionFile(item)">
            <span class="fm-name">{{ item.path }}</span>
            <span class="fm-size">{{ formatSize(item.size) }}</span>
            <button class="fm-pull" type="button" :disabled="filesBusy" @click.stop="pullSessionFile(item)">拉取</button>
          </li>
        </ul>
        <p v-if="fileSessionId" class="fm-hint">拉取后进入主系统 Worker 收件箱，等待仓库审核。</p>
      </aside>

    </section>

    <div v-if="sourcePickerVisible" class="source-modal-backdrop" @click.self="closeWarehouseSourcePicker">
      <section class="source-modal">
        <header class="source-modal-head">
          <div>
            <h3>从文件仓库发送</h3>
            <p>只显示允许发送的仓库文件；选择后会进入当前 CLI 的工作区。</p>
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
import RemoteWorkerAsk from '@/components/RemoteWorkerAsk.vue'
import { computed, nextTick, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { message } from 'ant-design-vue'
import { getWorkbench, workbenchSend, workbenchStatus } from '@/api/workbench'
import { openLocalProviderSession, getLocalProviderSessionHistory } from '@/api/remoteDevices'
import {
  childWorkspaceDownloadUrl,
  deleteChildWorkspaceEntry,
  importChildArtifact,
  importChildWorkspaceFile,
  listChildTerminalFiles,
  listChildTerminalHistory,
  listChildWorkspaceBrowser,
  listChildWorkspaceSources,
  probeChild,
  sendChildWorkspaceFile,
  uploadChildWorkspaceBrowser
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
const fileItems = ref([])
const filesBusy = ref(false)
const filesNotice = ref('')
const sessionDragging = ref(false)
const pendingArtifacts = ref([])
const sourcePickerVisible = ref(false)
const sourcePickerBusy = ref(false)
const sourceSearch = ref('')
const warehouseSources = ref([])

const remoteTargets = computed(() => targets.value.filter((t) => t.target_kind === 'remote_worker'))
const selected = computed(() => remoteTargets.value.find((t) => t.target_id === selectedId.value) || null)
const remoteCli = ref('opencode')
const remoteCliOptions = computed(() => {
  const discovered = Array.isArray(selected.value?.caps?.cli) ? selected.value.caps.cli.filter(Boolean) : []
  return discovered.length ? discovered : ['opencode', 'codex', 'claude', 'deepseek_harness']
})
const remoteTui = ref(false)
const remoteSession = ref(null)
const sessionList = ref([])
const fileSessionId = ref('')
const activeFileSession = computed(() => sessionList.value.find((item) => item.terminalId === fileSessionId.value) || null)
const activeFileCli = computed(() => String(activeFileSession.value?.cli || remoteCli.value || '').trim())
const remoteTuiKey = ref(0)
const cliDetails = computed(() => {
  const rows = selected.value?.caps?.cli_details
  return Array.isArray(rows) ? rows : []
})
const remoteCliIsTerminal = computed(() => {
  const row = cliDetails.value.find((item) => String(item?.id || '') === remoteCli.value)
  return row ? row.terminal !== false : true
})
const cliLabel = (cli) => {
  const row = cliDetails.value.find((item) => String(item?.id || '') === cli)
  return row && row.terminal === false ? `${cli} · 问答` : cli
}
const switchCli = () => {
  remoteTuiKey.value += 1
  remoteTui.value = remoteCliIsTerminal.value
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
const fmEntries = ref([])
const fmPath = ref('')
const fmParent = ref('')
const fmBusy = ref(false)
const fmNotice = ref('')
const fmDragging = ref(false)
const fmChildId = computed(() => (selected.value ? childIdOf(selected.value) : ''))
const fmLoad = async (path = '') => {
  if (!fmChildId.value) return
  fmBusy.value = true
  try {
    const data = await listChildWorkspaceBrowser(fmChildId.value, path)
    if (!data?.success) throw new Error(data?.error || '读取失败')
    fmEntries.value = Array.isArray(data.entries) ? data.entries : []
    fmPath.value = String(data.path || '')
    fmParent.value = String(data.parent ?? '')
    fmNotice.value = ''
  } catch (error) {
    fmEntries.value = []
    fmNotice.value = error?.response?.data?.error || error?.message || '读取失败'
  } finally {
    fmBusy.value = false
  }
}
const fmEnter = (item) => { if (item?.is_dir) void fmLoad(item.path) }
const fmUp = () => { void fmLoad(fmParent.value) }
const fmRefresh = () => { void fmLoad(fmPath.value) }
const fmDownload = (item) => {
  if (!fmChildId.value || !item?.path) return
  window.open(childWorkspaceDownloadUrl(fmChildId.value, item.path), '_blank')
}
const fmUpload = async (event) => {
  const files = Array.from(event?.target?.files || [])
  if (!files.length || !fmChildId.value) return
  fmBusy.value = true
  try {
    for (const file of files) {
      const data = await uploadChildWorkspaceBrowser(fmChildId.value, fmPath.value, file)
      if (!data?.success) throw new Error(data?.error || `上传 ${file.name} 失败`)
    }
    fmNotice.value = `已上传 ${files.length} 个文件到 ${fmPath.value || 'workspace'}`
    message.success(fmNotice.value)
    await fmLoad(fmPath.value)
  } catch (error) {
    fmNotice.value = error?.response?.data?.error || error?.message || '上传失败'
    message.error(fmNotice.value)
  } finally {
    fmBusy.value = false
    if (event?.target) event.target.value = ''
  }
}
const fmDrop = (event) => {
  fmDragging.value = false
  const files = event?.dataTransfer?.files
  if (files && files.length) void fmUpload({ target: { files, value: '' } })
}
const fmConfirmDelete = async (item) => {
  if (!fmChildId.value || !item?.path) return
  const verb = item.is_dir ? '目录（含其中全部文件）' : '文件'
  if (!window.confirm(`删除${verb} ${item.path}？此操作不可恢复。`)) return
  fmBusy.value = true
  try {
    const data = await deleteChildWorkspaceEntry(fmChildId.value, item.path)
    if (!data?.success) throw new Error(data?.error || '删除失败')
    fmNotice.value = `已删除 ${item.path}`
    await fmLoad(fmPath.value)
  } catch (error) {
    fmNotice.value = error?.response?.data?.error || error?.message || '删除失败'
    message.error(fmNotice.value)
  } finally {
    fmBusy.value = false
  }
}

const pullSessionFile = async (item) => {
  if (!selected.value || !fileSessionId.value || !activeFileCli.value || !item?.path) return
  filesBusy.value = true
  try {
    const data = await importChildWorkspaceFile(childIdOf(selected.value), {
      zone: 'temp',
      path: `cli/${activeFileCli.value}/${item.path}`.replace(/\/+/g, '/')
    })
    if (!data?.success) throw new Error(data?.error || '拉取失败')
    filesNotice.value = `已进入主系统 Worker 收件箱：${data.host_temp_rel || data.saved_path || item.path}`
    notice.value = filesNotice.value
    message.success('已拉取到仓库待审核区')
  } catch (error) {
    filesNotice.value = error?.response?.data?.error || error?.message || '拉取失败'
    message.error(filesNotice.value)
  } finally {
    filesBusy.value = false
  }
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
const sendFilesToSession = async (files) => {
  const rows = Array.from(files || []).filter(Boolean)
  if (!rows.length || !selected.value || !fileSessionId.value || !activeFileCli.value) return
  filesBusy.value = true
  try {
    for (const file of rows) {
      const form = new FormData()
      form.append('zone', 'temp')
      form.append('path', `cli/${activeFileCli.value}/${file.name}`)
      form.append('file', file)
      const data = await sendChildWorkspaceFile(childIdOf(selected.value), form)
      if (!data?.success) throw new Error(data?.error || `发送 ${file.name} 失败`)
    }
    filesNotice.value = `已发送 ${rows.length} 个文件到 ${activeFileCli.value} 工作区`
    message.success(filesNotice.value)
    await refreshSessionFiles()
  } catch (error) {
    filesNotice.value = error?.response?.data?.error || error?.message || '推送失败'
    message.error(filesNotice.value)
  } finally {
    filesBusy.value = false
  }
}
const pushToSession = async (event) => {
  await sendFilesToSession(event?.target?.files)
  if (event?.target) event.target.value = ''
}
const dropToSession = async (event) => {
  sessionDragging.value = false
  await sendFilesToSession(event?.dataTransfer?.files)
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
  remoteSession.value = null
  sessionList.value = []
  fileSessionId.value = ''
  fileItems.value = []
  filesNotice.value = ''
  pushLog('system', `已选择：${t.name || t.target_id}（${kindLabel(t.target_kind)}）`)
  if (t.target_kind === 'remote_worker') {
    if (!remoteCliOptions.value.includes(remoteCli.value)) remoteCli.value = remoteCliOptions.value[0] || 'codex'
    switchCli()
    loadSessionHistory()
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
  if (!selected.value || selected.value.target_kind !== 'remote_worker' || !source?.source_id || !activeFileCli.value) return
  sourcePickerBusy.value = true
  filesBusy.value = true
  try {
    const data = await sendChildWorkspaceFile(childIdOf(selected.value), {
      zone: 'temp',
      path: `cli/${activeFileCli.value}/${source.name}`,
      source_id: source.source_id,
      overwrite: true
    })
    if (!data?.success) throw new Error(data?.error || '发送失败')
    filesNotice.value = `已从文件仓库发送 ${source.name} 到 ${activeFileCli.value} 工作区`
    message.success('已发送到当前 CLI 工作区')
    sourcePickerVisible.value = false
    await refreshSessionFiles()
  } catch (error) {
    message.error(error?.response?.data?.error || error?.message || '发送失败')
  } finally {
    sourcePickerBusy.value = false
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
    if (fileSessionId.value) await refreshSessionFiles()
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
        if (fileSessionId.value) await refreshSessionFiles()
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
.wb-files.dragging {
  border-color: rgba(var(--command-gold-rgb), .9);
  box-shadow: inset 0 0 0 2px rgba(var(--command-gold-rgb), .18), 0 0 24px rgba(var(--command-gold-rgb), .12);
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
.fm-drop-hint {
  padding: 8px;
  border: 1px dashed rgba(var(--command-gold-rgb), .34);
  border-radius: 8px;
  color: var(--command-ink-faint);
  font-size: 12px;
  text-align: center;
}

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
.fm-name { flex: 1; min-width: 0; overflow-wrap: anywhere; }
.fm-size { color: var(--command-ink-soft); font-size: 12px; }
.fm-pull {
  flex: 0 0 auto;
  border: 1px solid rgba(var(--command-gold-rgb), .35);
  border-radius: 6px;
  background: rgba(255, 255, 255, .72);
  color: var(--command-ink);
  padding: 2px 7px;
  font-size: 11px;
  cursor: pointer;
}
.fm-breadcrumb {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
  color: var(--command-ink-soft);
}
.fm-breadcrumb .fm-up {
  border: 1px solid rgba(var(--command-gold-rgb), .35);
  border-radius: 6px;
  background: rgba(255, 255, 255, .72);
  color: var(--command-ink);
  padding: 2px 8px;
  font-size: 11px;
  cursor: pointer;
}
.fm-breadcrumb .fm-up:disabled { opacity: .45; cursor: default; }
.fm-path { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.fm-entry {
  flex: 1;
  min-width: 0;
  display: flex;
  align-items: center;
  gap: 8px;
  border: none;
  background: transparent;
  color: var(--command-ink);
  font-size: 13px;
  text-align: left;
  cursor: pointer;
  padding: 0;
}
.fm-icon { flex: 0 0 auto; color: var(--command-gold); }
.fm-del {
  flex: 0 0 auto;
  border: 1px solid rgba(190, 60, 60, .35);
  border-radius: 6px;
  background: rgba(255, 255, 255, .72);
  color: rgb(170, 45, 45);
  padding: 2px 7px;
  font-size: 11px;
  cursor: pointer;
}
.fm-upload-inline { position: relative; overflow: hidden; }
.fm-upload-inline input { position: absolute; inset: 0; opacity: 0; cursor: pointer; }
.fm-upload-inline.disabled { opacity: .5; pointer-events: none; }
.fm-hint { margin: 0; font-size: 12px; color: var(--command-ink-faint); }
.fm-notice { margin: 0; font-size: 12px; color: var(--command-ink-soft); overflow-wrap: anywhere; }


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
