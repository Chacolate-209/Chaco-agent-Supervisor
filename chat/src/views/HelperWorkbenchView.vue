<template>
  <div class="wb-page">
    <header class="wb-head">
      <div>
        <PageBackLink />
        <div class="kicker">HELPER WORKBENCH</div>
        <h1>远程协作工作台</h1>
        <p>向辅助 Worker 发任务、开远程终端，并在右侧管理工作区文件。</p>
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

        <nav class="fm-breadcrumb" aria-label="当前路径">
          <button class="fm-crumb" type="button" :disabled="fmBusy" @click="fmGo('')">workspace</button>
          <template v-for="seg in fmBreadcrumb" :key="seg.path">
            <span class="fm-sep">/</span>
            <button class="fm-crumb" type="button" :disabled="fmBusy" @click="fmGo(seg.path)">{{ seg.name }}</button>
          </template>
        </nav>

        <div class="fm-toolbar">
          <button class="ghost" type="button" :disabled="fmBusy" @click="fmMkdir">新建文件夹</button>
          <button class="ghost" type="button" :disabled="fmBusy || fmSelected.length !== 1" @click="fmRename">重命名</button>
          <button class="ghost" type="button" :disabled="fmBusy || !fmSelected.length" @click="fmMove">移动</button>
          <button class="ghost" type="button" :disabled="fmBusy || !fmSelected.length" @click="fmDeleteSelected">删除</button>
          <span class="fm-toolbar-spacer"></span>
          <button class="ghost" type="button" :disabled="fmBusy || !remoteCli" title="跳到当前 CLI 的文件夹" @click="fmGo(`sessions/${remoteCli}`)">CLI 目录</button>
          <label class="fm-internal"><input v-model="fmShowInternal" type="checkbox" @change="fmRefresh" /> 内部</label>
        </div>

        <p v-if="fmNotice" class="fm-notice">{{ fmNotice }}</p>
        <div v-if="!fmEntries.length" class="empty">{{ fmBusy ? '加载中…' : (fmPath ? '这个目录是空的。' : '工作区是空的。') }}</div>
        <ul v-else class="fm-list">
          <li v-for="item in fmSortedEntries" :key="item.path" :class="{ selected: fmSelectedSet.has(item.path) }">
            <input
              class="fm-check"
              type="checkbox"
              :checked="fmSelectedSet.has(item.path)"
              :aria-label="`选择 ${item.name}`"
              @change="fmToggle(item)"
            />
            <button
              class="fm-entry"
              type="button"
              :title="item.path"
              @click="fmClick(item)"
              @dblclick="fmDblClick(item)"
            >
              <span class="fm-icon">{{ item.is_dir ? '▸' : '·' }}</span>
              <span class="fm-name">{{ item.name }}</span>
              <span class="fm-meta">{{ item.is_dir ? '目录' : formatSize(item.size) }} · {{ formatTime(item.mtime) }}</span>
            </button>
            <button class="fm-pull" type="button" :disabled="fmBusy || item.is_dir" @click.stop="fmDownload(item)">下载</button>
          </li>
        </ul>
        <p class="fm-hint">单击选中，可多选后移动/删除；双击进入目录或下载文件。拖文件进来可上传到当前目录。</p>
      </aside>
    </section>
  </div>
</template>

<script setup>
import PageBackLink from '@/components/PageBackLink.vue'
import RemoteWorkerTerminal from '@/components/RemoteWorkerTerminal.vue'
import RemoteWorkerAsk from '@/components/RemoteWorkerAsk.vue'
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { message } from 'ant-design-vue'
import { getWorkbench } from '@/api/workbench'
import {
  childWorkspaceDownloadUrl,
  createChildWorkspaceDir,
  deleteChildWorkspaceEntry,
  listChildWorkspaceBrowser,
  moveChildWorkspaceEntry,
  uploadChildWorkspaceBrowser
} from '@/api/children'

const router = useRouter()
const loading = ref(false)
const busy = ref(false)
const targets = ref([])
const selectedId = ref('')
const notice = ref('')

const isLoopbackWorker = (target) => {
  const base = String(target?.transport?.base_url || target?.base_url || '')
  const host = base.replace(/^https?:\/\//, '').split('/')[0].split(':')[0].toLowerCase()
  if (!host) return false
  return host === '127.0.0.1' || host === 'localhost' || host === '::1'
}
// The machine that runs the main system does not need a "remote" entry for
// the Worker living on the same box.
const remoteTargets = computed(() =>
  targets.value.filter((t) => t.target_kind === 'remote_worker' && !isLoopbackWorker(t))
)
const selected = computed(() => remoteTargets.value.find((t) => t.target_id === selectedId.value) || null)

const remoteCli = ref('opencode')
const remoteCliOptions = computed(() => {
  const discovered = Array.isArray(selected.value?.caps?.cli) ? selected.value.caps.cli.filter(Boolean) : []
  return discovered.length ? discovered : ['opencode', 'codex', 'claude', 'deepseek_harness']
})
const remoteTui = ref(false)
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
const goSettings = () => router.push('/remote-devices/settings')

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
  remoteTui.value = false
  fmSelected.value = []
  if (!remoteCliOptions.value.includes(remoteCli.value)) remoteCli.value = remoteCliOptions.value[0] || 'opencode'
  switchCli()
  void fmLoad('')
}

// ------------------------------------------------------------------ file manager

const fmEntries = ref([])
const fmPath = ref('')
const fmParent = ref('')
const fmBusy = ref(false)
const fmNotice = ref('')
const fmDragging = ref(false)
const fmSelected = ref([])
const fmShowInternal = ref(false)
const fmChildId = computed(() => (selected.value ? childIdOf(selected.value) : ''))
const fmSelectedSet = computed(() => new Set(fmSelected.value))
const fmSelectedItems = computed(() => fmEntries.value.filter((item) => fmSelectedSet.value.has(item.path)))
const fmSortedEntries = computed(() =>
  [...fmEntries.value].sort((a, b) => {
    const dirDiff = Number(Boolean(b.is_dir)) - Number(Boolean(a.is_dir))
    return dirDiff || String(a.name || '').localeCompare(String(b.name || ''), 'zh-CN', { numeric: true })
  })
)
const fmBreadcrumb = computed(() => {
  const parts = String(fmPath.value || '').split('/').filter(Boolean)
  const out = []
  let acc = ''
  for (const name of parts) {
    acc = acc ? `${acc}/${name}` : name
    out.push({ name, path: acc })
  }
  return out
})

const formatSize = (size) => {
  const n = Number(size || 0)
  if (n < 1024) return `${n} B`
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`
  return `${(n / (1024 * 1024)).toFixed(1)} MB`
}
const formatTime = (mtime) => {
  const n = Number(mtime || 0)
  if (!n) return '-'
  const d = new Date(n * 1000)
  const pad = (v) => String(v).padStart(2, '0')
  return `${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`
}

const fmLoad = async (path = '') => {
  if (!fmChildId.value) return
  fmBusy.value = true
  try {
    const data = await listChildWorkspaceBrowser(fmChildId.value, path, fmShowInternal.value)
    if (!data?.success) throw new Error(data?.error || '读取失败')
    fmEntries.value = Array.isArray(data.entries) ? data.entries : []
    fmPath.value = String(data.path || '')
    fmParent.value = String(data.parent ?? '')
    fmSelected.value = []
    fmNotice.value = ''
  } catch (error) {
    fmEntries.value = []
    fmNotice.value = error?.response?.data?.error || error?.message || '读取失败'
  } finally {
    fmBusy.value = false
  }
}
const fmGo = (path) => { void fmLoad(path) }
const fmRefresh = () => { void fmLoad(fmPath.value) }
const fmJoin = (base, name) => (base ? `${base}/${name}` : name)

const fmToggle = (item) => {
  const path = item?.path
  if (!path) return
  fmSelected.value = fmSelectedSet.value.has(path)
    ? fmSelected.value.filter((p) => p !== path)
    : [...fmSelected.value, path]
}
const fmClick = (item) => fmToggle(item)
const fmDblClick = (item) => {
  if (item?.is_dir) void fmLoad(item.path)
  else if (item) void fmDownload(item)
}

const fmDownload = async (item) => {
  if (!fmChildId.value || !item?.path || item.is_dir) return
  try {
    const response = await fetch(childWorkspaceDownloadUrl(fmChildId.value, item.path), { credentials: 'same-origin' })
    if (!response.ok) throw new Error(`下载失败（HTTP ${response.status}）`)
    const blob = await response.blob()
    const link = document.createElement('a')
    const objectUrl = URL.createObjectURL(blob)
    link.href = objectUrl
    link.download = item.name || 'download'
    document.body.appendChild(link)
    link.click()
    link.remove()
    window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1000)
    fmNotice.value = `已下载 ${item.name}`
  } catch (error) {
    fmNotice.value = error?.message || '下载失败'
    message.error(fmNotice.value)
  }
}

const fmUpload = async (event) => {
  const files = Array.from(event?.target?.files || [])
  if (!files.length || !fmChildId.value) return
  fmBusy.value = true
  try {
    const existing = new Set(fmEntries.value.map((item) => item.name))
    const conflicts = files.filter((file) => existing.has(file.name)).map((file) => file.name)
    let conflict = 'error'
    if (conflicts.length) {
      const overwrite = window.confirm(
        `已存在同名文件：${conflicts.join('、')}\n确定 = 覆盖同名文件，取消 = 自动改名`
      )
      conflict = overwrite ? 'overwrite' : 'rename'
    }
    const done = []
    const failed = []
    for (const file of files) {
      try {
        const data = await uploadChildWorkspaceBrowser(fmChildId.value, fmPath.value, file, conflict)
        if (!data?.success) throw new Error(data?.error || '上传失败')
        done.push(data.name || file.name)
      } catch (error) {
        failed.push(`${file.name}：${error?.response?.data?.error || error?.message || '上传失败'}`)
      }
    }
    if (failed.length) {
      fmNotice.value = `已上传 ${done.length} 个；失败 ${failed.length} 个：${failed.join('；')}`
      message.warning(fmNotice.value)
    } else {
      fmNotice.value = `已上传 ${done.length} 个文件到 ${fmPath.value || 'workspace'}`
      message.success(fmNotice.value)
    }
    await fmLoad(fmPath.value)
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

const fmMkdir = async () => {
  if (!fmChildId.value) return
  const raw = window.prompt('新建文件夹名称')
  const name = String(raw || '').trim()
  if (!name) return
  if (/[\\/]/.test(name) || name === '.' || name === '..') {
    message.warning('名称不能包含路径分隔符')
    return
  }
  fmBusy.value = true
  try {
    const data = await createChildWorkspaceDir(fmChildId.value, fmJoin(fmPath.value, name))
    if (!data?.success) throw new Error(data?.error || '创建失败')
    fmNotice.value = `已创建 ${data.path || fmJoin(fmPath.value, name)}`
    await fmLoad(fmPath.value)
  } catch (error) {
    fmNotice.value = error?.response?.data?.error || error?.message || '创建失败'
    message.error(fmNotice.value)
  } finally {
    fmBusy.value = false
  }
}

const fmRename = async () => {
  if (!fmChildId.value) return
  const item = fmSelectedItems.value[0]
  if (!item) return
  const raw = window.prompt('新名称', item.name)
  const name = String(raw || '').trim()
  if (!name || name === item.name) return
  if (/[\\/]/.test(name) || name === '.' || name === '..') {
    message.warning('名称不能包含路径分隔符')
    return
  }
  fmBusy.value = true
  try {
    const data = await moveChildWorkspaceEntry(fmChildId.value, item.path, fmJoin(fmPath.value, name))
    if (!data?.success) throw new Error(data?.error || '重命名失败')
    fmNotice.value = `已重命名为 ${name}`
    await fmLoad(fmPath.value)
  } catch (error) {
    fmNotice.value = error?.response?.data?.error || error?.message || '重命名失败'
    message.error(fmNotice.value)
  } finally {
    fmBusy.value = false
  }
}

const fmMove = async () => {
  if (!fmChildId.value) return
  const items = fmSelectedItems.value
  if (!items.length) return
  const raw = window.prompt('移动到目录（workspace 下相对路径，留空表示根目录）', '')
  if (raw === null) return
  const dir = String(raw || '').trim().replace(/\\/g, '/').replace(/^\/+|\/+$/g, '')
  if (dir === fmPath.value) {
    message.info('已经在目标目录')
    return
  }
  fmBusy.value = true
  const failed = []
  let moved = 0
  try {
    for (const item of items) {
      try {
        const data = await moveChildWorkspaceEntry(fmChildId.value, item.path, fmJoin(dir, item.name))
        if (!data?.success) throw new Error(data?.error || '移动失败')
        moved += 1
      } catch (error) {
        failed.push(`${item.name}：${error?.response?.data?.error || error?.message || '移动失败'}`)
      }
    }
    fmNotice.value = failed.length
      ? `已移动 ${moved} 项；失败 ${failed.length} 项：${failed.join('；')}`
      : `已移动 ${moved} 项到 ${dir || 'workspace'}`
    if (failed.length) message.warning(fmNotice.value)
    else message.success(fmNotice.value)
    await fmLoad(fmPath.value)
  } finally {
    fmBusy.value = false
  }
}

const fmDeleteSelected = async () => {
  if (!fmChildId.value) return
  const items = fmSelectedItems.value
  if (!items.length) return
  if (!window.confirm(`删除 ${items.length} 项（${items.map((i) => i.name).join('、')}）？此操作不可恢复。`)) return
  fmBusy.value = true
  const failed = []
  let removed = 0
  try {
    for (const item of items) {
      try {
        const data = await deleteChildWorkspaceEntry(fmChildId.value, item.path)
        if (!data?.success) throw new Error(data?.error || '删除失败')
        removed += 1
      } catch (error) {
        failed.push(`${item.name}：${error?.response?.data?.error || error?.message || '删除失败'}`)
      }
    }
    fmNotice.value = failed.length
      ? `已删除 ${removed} 项；失败 ${failed.length} 项：${failed.join('；')}`
      : `已删除 ${removed} 项`
    if (failed.length) message.warning(fmNotice.value)
    else message.success(fmNotice.value)
    await fmLoad(fmPath.value)
  } finally {
    fmBusy.value = false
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

.fm-breadcrumb { flex-wrap: wrap; gap: 2px 4px; }
.fm-crumb {
  border: none;
  background: transparent;
  color: var(--command-ink);
  font-size: 12px;
  padding: 1px 2px;
  cursor: pointer;
  max-width: 160px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.fm-crumb:hover { color: var(--command-gold); text-decoration: underline; }
.fm-crumb:disabled { opacity: .5; cursor: default; }
.fm-sep { color: var(--command-ink-faint); }
.fm-toolbar { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
.fm-toolbar .ghost { font-size: 12px; padding: 3px 8px; }
.fm-toolbar-spacer { flex: 1; min-width: 0; }
.fm-internal {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 12px;
  color: var(--command-ink-soft);
  cursor: pointer;
}
.fm-list li { align-items: center; gap: 8px; }
.fm-list li.selected { background: rgba(var(--command-blue-rgb), .14); }
.fm-check { flex: 0 0 auto; margin: 0; }
.fm-meta { flex: 0 0 auto; color: var(--command-ink-faint); font-size: 11px; white-space: nowrap; }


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
