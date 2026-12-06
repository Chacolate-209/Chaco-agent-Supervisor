<template>
  <div class="warehouse-shell">
    <header class="topbar">
      <div class="brand">
        <button type="button" class="back-btn" @click="goBack" title="返回信源中心">←</button>
        <div class="logo">仓</div>
        <div>
          <p class="workspace-id">信源档案台</p>
          <p class="workspace-hint">ARCHIVE · 入库文件浏览</p>
        </div>
      </div>

      <div class="top-actions">
        <label class="field-inline">
          <span>记录</span>
          <select
            class="record-select"
            :disabled="loadingRecords || !records.length"
            :value="activeRecordKey"
            @change="onRecordSelectChange"
          >
            <option v-if="!records.length" value="">暂无入库记录</option>
            <option
              v-for="row in records"
              :key="recordKey(row)"
              :value="recordKey(row)"
            >
              {{ recordOptionLabel(row) }}
            </option>
          </select>
        </label>
        <select v-model.number="days" class="tool-select" @change="reloadRecords">
          <option :value="7">近 7 天</option>
          <option :value="14">近 14 天</option>
          <option :value="30">近 30 天</option>
        </select>
        <select v-model="channelFilter" class="tool-select" @change="reloadRecords">
          <option value="">全部通道</option>
          <option value="topic_news">专题新闻</option>
          <option value="github">GitHub</option>
          <option value="bilibili">B站</option>
        </select>
        <button type="button" class="icon-btn" :disabled="loadingRecords" @click="reloadRecords">刷新</button>
      </div>
    </header>

    <section class="warehouse-grid">
      <!-- Left: file tree -->
      <aside class="tree-panel">
        <div class="lane-head">
          <h2>文件树</h2>
          <span class="count-pill">{{ leafCount }}</span>
        </div>
        <div class="tree-scroll">
          <div v-if="loadingTree" class="empty">加载目录…</div>
          <div v-else-if="!treeData.length" class="empty">请先在上方选择入库记录</div>
          <a-tree
            v-else
            :tree-data="treeData"
            :selected-keys="selectedKeys"
            :expanded-keys="expandedKeys"
            :show-line="{ showLeafIcon: false }"
            @select="onTreeSelect"
            @expand="onTreeExpand"
          />
        </div>
      </aside>

      <!-- Center: preview (main reading area) -->
      <main class="preview-panel">
        <div class="files-head">
          <div class="files-title">{{ selectedFile?.name || '文件预览' }}</div>
          <div v-if="selectedFile?.path" class="path-hint" :title="selectedFile.path">
            {{ selectedFile.path }}
          </div>
        </div>
        <div class="preview-scroll">
          <div v-if="loadingFile" class="empty">读取中…</div>
          <div v-else-if="!selectedFile" class="empty center">点击左侧文件树中的文件进行预览</div>
          <div v-else-if="filePreview && !filePreview.previewable" class="empty center">
            该文件暂不支持文本预览
            <div class="empty-sub">{{ filePreview.suffix || 'binary' }} · {{ formatSize(filePreview.size) }}</div>
          </div>
          <pre v-else class="preview-body">{{ filePreview?.content || '' }}</pre>
        </div>
      </main>

      <!-- Right: publish meta -->
      <aside class="meta-panel">
        <div class="lane-head">
          <h2>入库信息</h2>
        </div>
        <div class="meta-scroll">
          <div v-if="loadingItem" class="empty">加载中…</div>
          <div v-else-if="!itemMeta" class="empty">选择记录后显示入库信息</div>
          <template v-else>
            <div class="meta-card">
              <div class="meta-title">{{ itemMeta.title || '—' }}</div>
              <div class="meta-chips">
                <span class="chip">{{ itemMeta.channel_label || itemMeta.channel || '—' }}</span>
                <span v-if="itemMeta.media_type" class="chip soft">{{ itemMeta.media_type }}</span>
                <span v-if="itemMeta.status" class="chip soft">{{ itemMeta.status }}</span>
              </div>
            </div>

            <div class="summary-grid">
              <div class="summary-card">
                <strong>{{ itemMeta.file_count ?? 0 }}</strong>
                <span>文件数</span>
              </div>
              <div class="summary-card">
                <strong>{{ formatTimeShort(itemMeta.imported_at) || '—' }}</strong>
                <span>入库时间</span>
              </div>
            </div>

            <dl class="meta-dl">
              <div>
                <dt>item_id</dt>
                <dd class="mono">{{ itemMeta.item_id || '—' }}</dd>
              </div>
              <div>
                <dt>目录</dt>
                <dd class="mono">{{ itemMeta.root_dir || '—' }}</dd>
              </div>
              <div v-if="itemMeta.url">
                <dt>链接</dt>
                <dd><a :href="itemMeta.url" target="_blank" rel="noopener">打开原文</a></dd>
              </div>
              <div v-if="(itemMeta.tags || []).length">
                <dt>标签</dt>
                <dd>{{ (itemMeta.tags || []).join(' · ') }}</dd>
              </div>
            </dl>

            <div v-if="itemMeta.summary" class="block">
              <div class="block-label">摘要</div>
              <p>{{ itemMeta.summary }}</p>
            </div>

            <div v-if="selectedFile" class="block">
              <div class="block-label">当前文件</div>
              <dl class="meta-dl">
                <div>
                  <dt>名称</dt>
                  <dd>{{ selectedFile.name }}</dd>
                </div>
                <div>
                  <dt>大小</dt>
                  <dd>{{ formatSize(selectedFile.size ?? filePreview?.size) }}</dd>
                </div>
                <div>
                  <dt>路径</dt>
                  <dd class="mono">{{ selectedFile.path }}</dd>
                </div>
              </dl>
            </div>
          </template>
        </div>
      </aside>
    </section>
  </div>
</template>

<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { message } from 'ant-design-vue'
import {
  getWarehouseFile,
  getWarehouseItem,
  getWarehouseTree,
  listWarehouseRecent
} from '@/api/sourceHub'

const route = useRoute()
const router = useRouter()

const days = ref(14)
const channelFilter = ref('')
const loadingRecords = ref(false)
const records = ref([])

const activeItemId = ref('')
const activePath = ref('')
const activeChannel = ref('')
const activeRecordKey = ref('')

const loadingTree = ref(false)
const treeData = ref([])
const expandedKeys = ref([])
const selectedKeys = ref([])

const loadingItem = ref(false)
const itemMeta = ref(null)

const loadingFile = ref(false)
const selectedFile = ref(null)
const filePreview = ref(null)

const leafCount = computed(() => {
  let n = 0
  const walk = (nodes) => {
    for (const node of nodes || []) {
      if (node.isLeaf) n += 1
      else walk(node.children || [])
    }
  }
  walk(treeData.value)
  return n
})

const goBack = () => router.push({ name: 'source-hub' })

const recordKey = (row) => `${row.item_id || ''}|${row.path || ''}|${row.imported_at || ''}`

const recordOptionLabel = (row) => {
  const ch = row.channel_label || row.channel || ''
  const title = String(row.title || row.name || '未命名').replace(/\s+/g, ' ').trim()
  const short = title.length > 42 ? `${title.slice(0, 42)}…` : title
  const time = formatTimeShort(row.imported_at)
  return [ch, short, time].filter(Boolean).join(' · ')
}

const formatTime = (value) => {
  if (!value) return ''
  const d = new Date(value)
  if (Number.isNaN(d.getTime())) return String(value)
  const pad = (n) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`
}

const formatTimeShort = (value) => {
  if (!value) return ''
  const d = new Date(value)
  if (Number.isNaN(d.getTime())) return String(value).slice(0, 16)
  const pad = (n) => String(n).padStart(2, '0')
  return `${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`
}

const formatSize = (n) => {
  const num = Number(n || 0)
  if (!num) return '—'
  if (num < 1024) return `${num} B`
  if (num < 1024 * 1024) return `${(num / 1024).toFixed(1)} KB`
  return `${(num / (1024 * 1024)).toFixed(1)} MB`
}

const toAntTree = (node) => {
  if (!node) return []
  const mapNode = (n) => ({
    key: n.key || n.path,
    title: n.title || n.name || n.path,
    path: n.path,
    isLeaf: Boolean(n.isLeaf) || !n.is_dir,
    is_dir: Boolean(n.is_dir),
    size: n.size,
    children: Array.isArray(n.children) ? n.children.map(mapNode) : undefined
  })
  return [mapNode(node)]
}

const collectExpandKeys = (nodes, depth = 0, acc = []) => {
  for (const n of nodes || []) {
    if (!n.isLeaf && depth < 2) {
      acc.push(n.key)
      collectExpandKeys(n.children || [], depth + 1, acc)
    }
  }
  return acc
}

const firstLeaf = (nodes) => {
  for (const n of nodes || []) {
    if (n.isLeaf) return n
    const child = firstLeaf(n.children || [])
    if (child) return child
  }
  return null
}

const findLeafByPath = (nodes, path) => {
  for (const n of nodes || []) {
    if (n.path === path && n.isLeaf) return n
    const hit = findLeafByPath(n.children || [], path)
    if (hit) return hit
  }
  return null
}

const syncQuery = (row) => {
  const query = { view: 'published' }
  if (row?.item_id) query.item_id = row.item_id
  if (row?.path) query.path = row.path
  if (row?.channel) query.channel = row.channel
  router.replace({ name: 'source-hub-warehouse', query }).catch(() => {})
}

const loadItemAndTree = async ({ item_id = '', path = '', channel = '', preferFile = '' } = {}) => {
  activeItemId.value = item_id || ''
  activePath.value = path || ''
  activeChannel.value = channel || ''
  selectedFile.value = null
  filePreview.value = null
  selectedKeys.value = []

  loadingItem.value = true
  loadingTree.value = true
  try {
    const [itemRes, treeRes] = await Promise.all([
      getWarehouseItem({ item_id, path, channel }),
      getWarehouseTree({ item_id, path, channel })
    ])
    itemMeta.value = itemRes || null
    const tree = toAntTree(treeRes?.tree)
    treeData.value = tree
    expandedKeys.value = collectExpandKeys(tree)
    const want = preferFile || path || ''
    let leaf = want ? findLeafByPath(tree, want) : null
    if (!leaf) leaf = firstLeaf(tree)
    if (leaf) await openFile(leaf)
  } catch (err) {
    itemMeta.value = null
    treeData.value = []
    message.error(err?.response?.data?.error || err?.message || '加载仓库条目失败')
  } finally {
    loadingItem.value = false
    loadingTree.value = false
  }
}

const selectRecord = async (row) => {
  if (!row) return
  activeRecordKey.value = recordKey(row)
  syncQuery(row)
  await loadItemAndTree({
    item_id: row.item_id || '',
    path: row.path || '',
    channel: row.channel || '',
    preferFile: row.path || ''
  })
}

const onRecordSelectChange = async (event) => {
  const key = String(event?.target?.value || '')
  const row = records.value.find((r) => recordKey(r) === key)
  if (row) await selectRecord(row)
}

const openFile = async (node) => {
  if (!node?.path || node.is_dir) return
  selectedFile.value = {
    name: node.title,
    path: node.path,
    size: node.size
  }
  selectedKeys.value = [node.key || node.path]
  loadingFile.value = true
  try {
    filePreview.value = await getWarehouseFile({ path: node.path })
  } catch (err) {
    filePreview.value = null
    message.error(err?.response?.data?.error || err?.message || '读取文件失败')
  } finally {
    loadingFile.value = false
  }
}

const onTreeSelect = (_keys, { node }) => {
  const data = node?.dataRef || node
  if (!data) return
  if (data.isLeaf || data.is_dir === false) openFile(data)
}

const onTreeExpand = (keys) => {
  expandedKeys.value = keys
}

const reloadRecords = async ({ autoSelect = true } = {}) => {
  loadingRecords.value = true
  try {
    const result = await listWarehouseRecent({
      days: days.value,
      limit: 60,
      channel: channelFilter.value || undefined
    })
    records.value = Array.isArray(result?.records) ? result.records : []
    if (!autoSelect) return

    const qItem = String(route.query.item_id || '')
    const qPath = String(route.query.path || '')
    const qChannel = String(route.query.channel || channelFilter.value || '')
    let target = null
    if (qItem || qPath) {
      target =
        records.value.find((r) => qItem && r.item_id === qItem) ||
        records.value.find((r) => qPath && (r.path === qPath || (r.files || []).includes(qPath))) ||
        null
    }
    if (!target && records.value.length) target = records.value[0]

    if (target) {
      await selectRecord({
        ...target,
        path: qPath || target.path,
        channel: target.channel || qChannel
      })
    } else if (qItem || qPath) {
      activeRecordKey.value = ''
      await loadItemAndTree({ item_id: qItem, path: qPath, channel: qChannel, preferFile: qPath })
    } else {
      activeRecordKey.value = ''
      itemMeta.value = null
      treeData.value = []
    }
  } catch (err) {
    records.value = []
    message.error(err?.response?.data?.error || err?.message || '读取入库记录失败')
  } finally {
    loadingRecords.value = false
  }
}

watch(
  () => [route.query.item_id, route.query.path, route.query.channel],
  async ([itemId, path, channel], prev) => {
    if (!prev) return
    const same =
      String(itemId || '') === String(prev[0] || '') &&
      String(path || '') === String(prev[1] || '') &&
      String(channel || '') === String(prev[2] || '')
    if (same) return
    if (String(channel || '') && String(channel) !== channelFilter.value) {
      channelFilter.value = String(channel)
    }
    await reloadRecords({ autoSelect: true })
  }
)

onMounted(() => {
  if (route.query.channel) channelFilter.value = String(route.query.channel)
  reloadRecords({ autoSelect: true })
})
</script>

<style lang="less" scoped>
.warehouse-shell {
  --bg-main: #0b1118;
  --bg-panel: #111b28;
  --bg-soft: #182535;
  --line: rgba(126, 149, 181, 0.28);
  --line-strong: rgba(72, 190, 213, 0.48);
  --text-main: #e0ebf7;
  --text-soft: #b7c7d9;
  --text-dim: #8195ad;
  --accent: #38c7d7;
  height: 100%;
  min-height: 0;
  display: flex;
  flex-direction: column;
  min-width: 0;
  box-sizing: border-box;
  color: var(--text-main);
  background: linear-gradient(180deg, #0b1118, #101824);
  border: 1px solid var(--line);
  overflow: hidden;
}

.topbar {
  flex: 0 0 auto;
  min-height: 72px;
  border-bottom: 1px solid var(--line);
  background: rgba(18, 28, 41, 0.86);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 12px 16px;
}

.brand {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}

.back-btn {
  width: 32px;
  height: 32px;
  border-radius: 8px;
  border: 1px solid var(--line);
  background: rgba(14, 26, 44, 0.9);
  color: var(--text-main);
  cursor: pointer;
  font-size: 16px;
  line-height: 1;
}

.logo {
  width: 34px;
  height: 34px;
  border-radius: 8px;
  display: grid;
  place-items: center;
  font-weight: 700;
  font-size: 16px;
  color: #d9f4ff;
  background: linear-gradient(140deg, rgba(37, 156, 178, 0.96), rgba(65, 196, 143, 0.86));
  flex-shrink: 0;
}

.workspace-id {
  margin: 0;
  font-size: 13px;
  letter-spacing: 0.04em;
}

.workspace-hint {
  margin: 2px 0 0;
  font-size: 11px;
  color: var(--text-dim);
}

.top-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
  justify-content: flex-end;
  min-width: 0;
}

.view-switch {
  display: inline-flex;
  padding: 3px;
  gap: 2px;
  border: 1px solid var(--line);
  border-radius: 10px;
  background: rgba(10, 21, 38, 0.62);
}

.view-switch button {
  height: 28px;
  border: 0;
  padding: 0 10px;
  border-radius: 7px;
  color: var(--text-dim);
  background: transparent;
  font-size: 12px;
  cursor: pointer;
}

.view-switch button.active {
  color: #e9fcff;
  background: rgba(41, 148, 165, 0.48);
}

.field-inline {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}

.field-inline > span {
  font-size: 12px;
  color: var(--text-dim);
  flex-shrink: 0;
}

.record-select {
  width: min(420px, 42vw);
  max-width: 100%;
}

.tool-select,
.record-select,
.icon-btn {
  height: 34px;
  border-radius: 9px;
  border: 1px solid var(--line);
  background: rgba(10, 21, 38, 0.88);
  color: var(--text-main);
  padding: 0 10px;
  font-size: 13px;
}

.icon-btn {
  cursor: pointer;
  padding: 0 12px;
  background: rgba(14, 26, 44, 0.9);
}

.icon-btn:disabled,
.record-select:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.warehouse-grid {
  flex: 1;
  min-height: 0;
  display: grid;
  /* tree | preview (wide) | meta */
  grid-template-columns: minmax(220px, 260px) minmax(0, 1fr) minmax(240px, 300px);
  overflow: hidden;
}

.tree-panel,
.meta-panel {
  min-height: 0;
  display: flex;
  flex-direction: column;
  background: linear-gradient(180deg, #0d1622, #101a27);
}

.tree-panel {
  border-right: 1px solid var(--line);
}

.meta-panel {
  border-left: 1px solid var(--line);
}

.lane-head {
  height: 52px;
  padding: 0 14px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  border-bottom: 1px solid var(--line);
  flex-shrink: 0;
}

.lane-head h2 {
  margin: 0;
  font-size: 15px;
  font-weight: 600;
  letter-spacing: 0.04em;
  color: #55d7e5;
}

.count-pill {
  min-width: 28px;
  height: 22px;
  padding: 0 8px;
  border-radius: 999px;
  border: 1px solid rgba(118, 163, 221, 0.28);
  background: rgba(15, 29, 49, 0.84);
  color: var(--text-soft);
  font-size: 12px;
  display: inline-grid;
  place-items: center;
}

.tree-scroll,
.meta-scroll,
.preview-scroll {
  flex: 1;
  min-height: 0;
  overflow: auto;
}

.tree-scroll {
  padding: 10px 8px 14px;
}

.tree-scroll :deep(.ant-tree) {
  background: transparent;
  color: var(--text-main);
}

.tree-scroll :deep(.ant-tree-node-content-wrapper) {
  color: var(--text-soft);
  border-radius: 6px;
}

.tree-scroll :deep(.ant-tree-node-content-wrapper:hover) {
  background: rgba(56, 199, 215, 0.1);
}

.tree-scroll :deep(.ant-tree .ant-tree-node-selected .ant-tree-node-content-wrapper),
.tree-scroll :deep(.ant-tree-node-content-wrapper.ant-tree-node-selected) {
  background: rgba(56, 199, 215, 0.2) !important;
  color: #e8fbff;
}

.preview-panel {
  min-width: 0;
  min-height: 0;
  display: flex;
  flex-direction: column;
  background: rgba(12, 20, 32, 0.92);
}

.files-head {
  flex-shrink: 0;
  min-height: 52px;
  padding: 10px 18px;
  border-bottom: 1px solid var(--line);
  display: flex;
  flex-direction: column;
  justify-content: center;
  gap: 2px;
}

.files-title {
  font-size: 15px;
  font-weight: 650;
  color: #f0f8ff;
}

.path-hint {
  font-size: 11px;
  color: var(--text-dim);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.preview-scroll {
  padding: 16px 20px 24px;
}

.preview-body {
  margin: 0;
  max-width: 920px;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  word-break: break-word;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, 'Courier New', monospace;
  font-size: 13.5px;
  line-height: 1.7;
  color: rgba(232, 242, 255, 0.92);
}

.empty {
  padding: 18px 12px;
  font-size: 13px;
  color: var(--text-dim);
}

.empty.center {
  text-align: center;
  padding-top: 64px;
}

.empty-sub {
  margin-top: 8px;
  font-size: 12px;
}

.meta-scroll {
  padding: 12px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.meta-card {
  border: 1px solid rgba(118, 163, 221, 0.24);
  border-radius: 8px;
  background: rgba(21, 35, 58, 0.84);
  padding: 12px;
}

.meta-title {
  font-size: 14px;
  font-weight: 650;
  line-height: 1.45;
  color: #f0f8ff;
}

.meta-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 10px;
}

.chip {
  border-radius: 999px;
  padding: 2px 8px;
  font-size: 11px;
  border: 1px solid rgba(102, 207, 251, 0.45);
  background: rgba(20, 47, 76, 0.92);
  color: #c9f3ff;
}

.chip.soft {
  border-color: rgba(118, 163, 221, 0.28);
  background: rgba(15, 29, 49, 0.84);
  color: var(--text-soft);
}

.summary-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px;
}

.summary-card {
  border: 1px solid rgba(118, 163, 221, 0.2);
  border-radius: 8px;
  background: rgba(15, 29, 49, 0.84);
  padding: 10px;
  display: grid;
  gap: 4px;
}

.summary-card strong {
  font-size: 14px;
  color: #f0f8ff;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.summary-card span {
  font-size: 11px;
  color: var(--text-dim);
}

.meta-dl {
  margin: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.meta-dl > div {
  display: grid;
  grid-template-columns: 64px minmax(0, 1fr);
  gap: 8px;
  font-size: 12px;
}

.meta-dl dt {
  margin: 0;
  color: var(--text-dim);
}

.meta-dl dd {
  margin: 0;
  color: var(--text-soft);
  overflow-wrap: anywhere;
}

.meta-dl a {
  color: #7dd8ff;
}

.mono {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 11px;
}

.block {
  border-top: 1px solid rgba(118, 163, 221, 0.16);
  padding-top: 10px;
}

.block-label {
  font-size: 11px;
  color: var(--text-dim);
  margin-bottom: 6px;
}

.block p {
  margin: 0;
  font-size: 12px;
  line-height: 1.55;
  color: var(--text-soft);
}

@media (max-width: 1100px) {
  .warehouse-grid {
    grid-template-columns: minmax(200px, 240px) minmax(0, 1fr);
  }
  .meta-panel {
    display: none;
  }
  .record-select {
    width: min(320px, 48vw);
  }
}

@media (max-width: 760px) {
  .topbar {
    flex-direction: column;
    align-items: stretch;
  }
  .top-actions {
    justify-content: flex-start;
  }
  .record-select {
    width: min(100%, 70vw);
  }
  .warehouse-grid {
    grid-template-columns: 1fr;
    grid-template-rows: minmax(160px, 32%) minmax(0, 1fr);
  }
  .tree-panel {
    border-right: 0;
    border-bottom: 1px solid var(--line);
  }
}

@import "../../styles/command/pages/warehouse.less";
</style>
