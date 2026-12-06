<template>
  <section class="migration-panel">
    <div class="migration-header">
      <div>
        <div class="migration-kicker">DESKTOP MIGRATION</div>
        <h3>桌面迁移与自检</h3>
        <p>导出当前设置，导入到新电脑，并检查桌面运行时、前端资源和 Docker 本地依赖是否齐全。</p>
      </div>

      <div class="migration-actions">
        <button type="button" class="migration-button ghost" :disabled="loading" @click="$emit('refresh')">
          {{ loading ? '检查中...' : '刷新自检' }}
        </button>
        <button
          type="button"
          class="migration-button primary"
          :disabled="exporting || loading"
          @click="$emit('export-config')"
        >
          {{ exporting ? '导出中...' : '导出配置' }}
        </button>
        <button
          type="button"
          class="migration-button ghost"
          :disabled="importing"
          @click="openImportPicker"
        >
          选择配置文件
        </button>
        <button
          type="button"
          class="migration-button primary"
          :disabled="!parsedImportPayload || importing"
          @click="submitImport"
        >
          {{ importing ? '导入中...' : '导入配置' }}
        </button>
        <input
          ref="fileInputRef"
          class="migration-file-input"
          type="file"
          accept=".json,application/json"
          @change="handleFileChange"
        />
      </div>
    </div>

    <div class="migration-note">
      {{ effectiveNotice }}
    </div>

    <div class="migration-overview">
      <article class="overview-card">
        <div class="overview-label">运行模式</div>
        <div class="overview-value">{{ readiness.desktop_mode ? 'Desktop' : 'Server' }}</div>
      </article>
      <article class="overview-card">
        <div class="overview-label">问题数</div>
        <div class="overview-value">{{ issues.length }}</div>
      </article>
      <article class="overview-card">
        <div class="overview-label">警告数</div>
        <div class="overview-value">{{ warnings.length }}</div>
      </article>
      <article class="overview-card">
        <div class="overview-label">Docker 状态</div>
        <div class="overview-value">{{ dockerReadyText }}</div>
      </article>
    </div>

    <div class="migration-grid">
      <section class="migration-card">
        <div class="card-head">
          <div class="card-title">路径状态</div>
          <div class="card-sub">当前选中的桌面运行时会写入这些目录</div>
        </div>

        <div v-if="paths.length === 0" class="card-empty">暂无诊断数据</div>

        <div v-for="item in paths" :key="item.key" class="path-item">
          <div class="path-meta">
            <div class="path-label">{{ item.label }}</div>
            <div class="path-value">{{ item.path || '(missing)' }}</div>
          </div>
          <div class="path-state" :class="statusClass(item)">
            {{ statusText(item) }}
          </div>
        </div>
      </section>

      <section class="migration-card">
        <div class="card-head">
          <div class="card-title">Python Runtime</div>
          <div class="card-sub">检查当前后端到底是不是跑在打包运行时中</div>
        </div>

        <div class="kv-list">
          <div class="kv-row">
            <span>Executable</span>
            <span>{{ pythonInfo.executable || '(unknown)' }}</span>
          </div>
          <div class="kv-row">
            <span>Runtime Root</span>
            <span>{{ pythonInfo.runtime_root || '(unknown)' }}</span>
          </div>
          <div class="kv-row">
            <span>Manifest</span>
            <span>{{ pythonInfo.manifest_exists ? '已找到' : '缺失' }}</span>
          </div>
          <div class="kv-row">
            <span>Validation</span>
            <span>{{ pythonInfo.validation_exists ? '已找到' : '缺失' }}</span>
          </div>
          <div class="kv-row">
            <span>Python Version</span>
            <span>{{ pythonInfo.manifest?.python_version || readiness.platform?.python_version || '(unknown)' }}</span>
          </div>
          <div class="kv-row">
            <span>缺失必需包</span>
            <span>{{ formatList(pythonInfo.validation?.missing_required) }}</span>
          </div>
          <div class="kv-row">
            <span>缺失可选包</span>
            <span>{{ formatList(pythonInfo.validation?.missing_optional) }}</span>
          </div>
          <div class="kv-row">
            <span>自动补装记录</span>
            <span>{{ formatList(pythonInfo.validation?.installed) }}</span>
          </div>
        </div>
      </section>

      <section class="migration-card">
        <div class="card-head">
          <div class="card-title">Docker 本地状态</div>
          <div class="card-sub">这里只做检测，不会主动拉起 Docker</div>
        </div>

        <div class="kv-list">
          <div class="kv-row">
            <span>配置路径</span>
            <span>{{ dockerInfo.configured_path || '(empty)' }}</span>
          </div>
          <div class="kv-row">
            <span>默认路径</span>
            <span>{{ dockerInfo.default_cli_path || '(not found)' }}</span>
          </div>
          <div class="kv-row">
            <span>PATH 检测</span>
            <span>{{ dockerInfo.path_cli || '(not found)' }}</span>
          </div>
          <div class="kv-row">
            <span>实际 CLI</span>
            <span>{{ dockerInfo.resolved_cli_path || '(not found)' }}</span>
          </div>
          <div class="kv-row">
            <span>Launcher</span>
            <span>{{ dockerInfo.launcher_path || '(not found)' }}</span>
          </div>
          <div class="kv-row">
            <span>CLI 是否存在</span>
            <span>{{ dockerInfo.cli_exists ? '是' : '否' }}</span>
          </div>
          <div class="kv-row">
            <span>Daemon 是否可达</span>
            <span>{{ dockerInfo.daemon_reachable ? '是' : '否' }}</span>
          </div>
        </div>

        <div v-if="dockerInfo.detail" class="detail-box">
          {{ dockerInfo.detail }}
        </div>
      </section>

      <section class="migration-card">
        <div class="card-head">
          <div class="card-title">问题与警告</div>
          <div class="card-sub">导入文件：{{ selectedFileName || '未选择' }}</div>
        </div>

        <div class="issue-group">
          <div class="issue-title danger">问题</div>
          <div v-if="issues.length === 0" class="issue-empty">没有阻断问题</div>
          <div v-for="(item, index) in issues" :key="`issue-${index}`" class="issue-item danger">
            {{ item }}
          </div>
        </div>

        <div class="issue-group">
          <div class="issue-title warn">警告</div>
          <div v-if="warnings.length === 0" class="issue-empty">没有额外警告</div>
          <div v-for="(item, index) in warnings" :key="`warn-${index}`" class="issue-item warn">
            {{ item }}
          </div>
        </div>
      </section>
    </div>
  </section>
</template>

<script setup>
import { computed, ref } from 'vue'

const props = defineProps({
  diagnostics: {
    type: Object,
    default: () => ({})
  },
  loading: {
    type: Boolean,
    default: false
  },
  exporting: {
    type: Boolean,
    default: false
  },
  importing: {
    type: Boolean,
    default: false
  },
  notice: {
    type: String,
    default: ''
  }
})

const emit = defineEmits(['refresh', 'export-config', 'import-config'])

const fileInputRef = ref(null)
const parsedImportPayload = ref(null)
const selectedFileName = ref('')
const localMessage = ref('')

const readiness = computed(() => props.diagnostics || {})
const paths = computed(() => (Array.isArray(readiness.value.paths) ? readiness.value.paths : []))
const issues = computed(() => (Array.isArray(readiness.value.issues) ? readiness.value.issues : []))
const warnings = computed(() => (Array.isArray(readiness.value.warnings) ? readiness.value.warnings : []))
const pythonInfo = computed(() => readiness.value.python || {})
const dockerInfo = computed(() => readiness.value.docker || {})

const dockerReadyText = computed(() => {
  if (!dockerInfo.value.cli_exists) return 'CLI 缺失'
  return dockerInfo.value.daemon_reachable ? 'Daemon 正常' : 'Daemon 未就绪'
})

const effectiveNotice = computed(() => {
  return (
    localMessage.value ||
    props.notice ||
    '建议先导出当前配置，再在新电脑导入；导入后重新刷新自检，确认路径、Python runtime 和 Docker 状态。'
  )
})

const openImportPicker = () => {
  fileInputRef.value?.click()
}

const handleFileChange = async (event) => {
  const file = event?.target?.files?.[0]
  if (!file) {
    return
  }

  try {
    const content = await file.text()
    parsedImportPayload.value = JSON.parse(content)
    selectedFileName.value = file.name
    localMessage.value = `已加载配置文件：${file.name}`
  } catch (error) {
    parsedImportPayload.value = null
    selectedFileName.value = file.name || ''
    localMessage.value = '配置文件解析失败，请确认内容为合法 JSON'
  } finally {
    if (event?.target) {
      event.target.value = ''
    }
  }
}

const submitImport = () => {
  if (!parsedImportPayload.value) {
    return
  }
  emit('import-config', parsedImportPayload.value)
}

const statusClass = (item) => {
  if (item?.ready) return 'ready'
  if (item?.creatable) return 'creatable'
  return 'broken'
}

const statusText = (item) => {
  if (item?.ready && item?.exists) return item?.writable === false ? '只读可用' : '已就绪'
  if (item?.ready && item?.creatable) return '可创建'
  if (item?.exists) return '存在但不可用'
  return '缺失'
}

const formatList = (items) => {
  if (!Array.isArray(items) || items.length === 0) {
    return '(none)'
  }
  return items.join(', ')
}
</script>

<style scoped>
.migration-panel {
  display: flex;
  flex-direction: column;
  flex: 1 1 auto;
  gap: 12px;
  min-height: 0;
  overflow: auto;
  padding: 12px;
  border-radius: 12px;
  border: 1px solid var(--sv-border-soft);
  background: var(--sv-surface-card);
}

.migration-header {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  align-items: flex-start;
}

.migration-kicker {
  font-size: 10px;
  letter-spacing: 0.14em;
  color: rgba(147, 203, 241, 0.72);
}

.migration-header h3 {
  margin: 6px 0 0;
  font-size: 18px;
  color: var(--sv-text);
}

.migration-header p {
  margin: 6px 0 0;
  max-width: 720px;
  color: var(--sv-subtext);
  font-size: 12px;
  line-height: 1.5;
}

.migration-actions {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: 8px;
}

.migration-button {
  height: 32px;
  padding: 0 12px;
  border-radius: 8px;
  border: 1px solid var(--sv-border-soft);
  background: var(--sv-surface-soft);
  color: var(--sv-text);
  cursor: pointer;
  transition: all 0.2s ease;
}

.migration-button.primary {
  background: var(--sv-accent-grad);
  color: #072132;
  border-color: rgba(124, 233, 246, 0.34);
}

.migration-button:disabled {
  opacity: 0.56;
  cursor: not-allowed;
}

.migration-file-input {
  display: none;
}

.migration-note {
  padding: 10px 12px;
  border-radius: 10px;
  background: rgba(8, 20, 39, 0.72);
  color: rgba(176, 210, 235, 0.82);
  font-size: 12px;
  line-height: 1.5;
}

.migration-overview {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px;
}

.overview-card {
  padding: 12px;
  border-radius: 10px;
  border: 1px solid var(--sv-border-soft);
  background: rgba(8, 20, 39, 0.74);
}

.overview-label {
  font-size: 11px;
  color: rgba(171, 204, 233, 0.72);
}

.overview-value {
  margin-top: 6px;
  font-size: 18px;
  color: #9ce6ff;
}

.migration-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}

.migration-card {
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-height: 0;
  padding: 12px;
  border-radius: 10px;
  border: 1px solid var(--sv-border-soft);
  background: rgba(8, 20, 39, 0.68);
}

.card-head {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.card-title {
  font-size: 14px;
  color: var(--sv-text);
}

.card-sub {
  font-size: 11px;
  color: rgba(173, 209, 238, 0.74);
}

.card-empty,
.issue-empty {
  color: rgba(165, 202, 233, 0.62);
  font-size: 12px;
}

.path-item {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 12px;
  align-items: center;
  padding: 10px;
  border-radius: 8px;
  background: rgba(6, 16, 32, 0.72);
  border: 1px solid rgba(103, 164, 224, 0.22);
}

.path-label {
  font-size: 12px;
  color: var(--sv-text);
}

.path-value {
  margin-top: 4px;
  font-size: 11px;
  color: rgba(176, 210, 235, 0.72);
  word-break: break-all;
}

.path-state {
  padding: 4px 10px;
  border-radius: 999px;
  font-size: 11px;
  white-space: nowrap;
}

.path-state.ready {
  background: rgba(52, 177, 122, 0.18);
  color: #8df2c1;
}

.path-state.creatable {
  background: rgba(212, 168, 76, 0.18);
  color: #ffd28a;
}

.path-state.broken {
  background: rgba(176, 64, 90, 0.2);
  color: #ffb9c8;
}

.kv-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.kv-row {
  display: grid;
  grid-template-columns: 120px minmax(0, 1fr);
  gap: 10px;
  padding: 8px 10px;
  border-radius: 8px;
  background: rgba(6, 16, 32, 0.72);
  border: 1px solid rgba(103, 164, 224, 0.2);
  color: rgba(182, 216, 242, 0.86);
  font-size: 12px;
}

.kv-row span:last-child {
  word-break: break-all;
}

.detail-box {
  padding: 10px;
  border-radius: 8px;
  background: rgba(5, 12, 24, 0.84);
  border: 1px solid rgba(103, 164, 224, 0.2);
  color: rgba(176, 210, 235, 0.72);
  font-size: 11px;
  line-height: 1.5;
  white-space: pre-wrap;
  word-break: break-word;
}

.issue-group {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.issue-title {
  font-size: 12px;
}

.issue-title.danger {
  color: #ffb9c8;
}

.issue-title.warn {
  color: #ffd28a;
}

.issue-item {
  padding: 8px 10px;
  border-radius: 8px;
  font-size: 12px;
  line-height: 1.5;
}

.issue-item.danger {
  background: rgba(176, 64, 90, 0.16);
  color: #ffd4de;
}

.issue-item.warn {
  background: rgba(212, 168, 76, 0.14);
  color: #ffe0a8;
}

@media (max-width: 1280px) {
  .migration-overview,
  .migration-grid {
    grid-template-columns: 1fr 1fr;
  }
}

@media (max-width: 980px) {
  .migration-header {
    flex-direction: column;
  }

  .migration-actions {
    justify-content: flex-start;
  }

  .migration-overview,
  .migration-grid {
    grid-template-columns: 1fr;
  }

  .path-item,
  .kv-row {
    grid-template-columns: 1fr;
  }
}
</style>
