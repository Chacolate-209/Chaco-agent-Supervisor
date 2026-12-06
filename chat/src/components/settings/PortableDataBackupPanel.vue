<template>
  <section class="backup-panel">
    <div class="backup-header">
      <div>
        <div class="backup-kicker">PORTABLE DATA BACKUP</div>
        <h3>资料备份与恢复</h3>
        <p>把本地记忆库和全部角色打包成一个文件，在另一台 Chaco 上直接恢复。</p>
      </div>
      <div class="backup-actions">
        <button type="button" class="backup-button ghost" :disabled="loading" @click="$emit('refresh')">
          {{ loading ? '读取中...' : '刷新统计' }}
        </button>
        <button type="button" class="backup-button primary" :disabled="exporting" @click="$emit('export-backup')">
          {{ exporting ? '打包中...' : '导出资料' }}
        </button>
        <button type="button" class="backup-button ghost" :disabled="importing" @click="openPicker">
          选择备份文件
        </button>
        <button
          type="button"
          class="backup-button danger"
          :disabled="!selectedFile || importing"
          @click="submitImport"
        >
          {{ importing ? '恢复中...' : '恢复资料' }}
        </button>
        <input
          ref="fileInputRef"
          class="file-input"
          type="file"
          accept=".chaco-backup,.zip,application/zip,application/octet-stream"
          @change="handleFileChange"
        />
      </div>
    </div>

    <div class="backup-stats">
      <article class="stat-card">
        <span>长期记忆</span>
        <strong>{{ formatCount(status.long_term_fact_count) }}</strong>
        <small>条事实</small>
      </article>
      <article class="stat-card">
        <span>角色</span>
        <strong>{{ formatCount(status.role_count) }}</strong>
        <small>个角色</small>
      </article>
      <article class="stat-card">
        <span>记忆主文件</span>
        <strong>{{ formatCount(status.memory_file_count) }}</strong>
        <small>{{ formatBytes(status.memory_bytes) }}</small>
      </article>
    </div>

    <div class="backup-grid">
      <div class="scope-card included">
        <div class="scope-title">会带走</div>
        <ul>
          <li v-for="item in includedItems" :key="item">{{ item }}</li>
        </ul>
      </div>
      <div class="scope-card excluded">
        <div class="scope-title">不会带走</div>
        <ul>
          <li v-for="item in excludedItems" :key="item">{{ item }}</li>
        </ul>
      </div>
    </div>

    <div class="restore-row">
      <div>
        <div class="restore-title">{{ selectedFile ? selectedFile.name : '尚未选择备份文件' }}</div>
        <div class="restore-sub">
          恢复会替换当前记忆库和角色配置；角色材料、work/results 和文件仓库不会被删除。系统会先保留一份本机回滚备份。
        </div>
      </div>
      <div v-if="selectedFile" class="file-size">{{ formatBytes(selectedFile.size) }}</div>
    </div>

    <div class="backup-note" :class="{ error: noticeType === 'error' }">
      {{ notice || '建议在换电脑、重装或大改记忆前导出一次。备份内含私人记忆，请妥善保管。' }}
    </div>
  </section>
</template>

<script setup>
import { computed, ref } from 'vue'

const props = defineProps({
  status: { type: Object, default: () => ({}) },
  loading: { type: Boolean, default: false },
  exporting: { type: Boolean, default: false },
  importing: { type: Boolean, default: false },
  notice: { type: String, default: '' },
  noticeType: { type: String, default: '' }
})

const emit = defineEmits(['refresh', 'export-backup', 'import-backup'])
const fileInputRef = ref(null)
const selectedFile = ref(null)

const includedItems = computed(() => {
  const values = Array.isArray(props.status?.includes) ? props.status.includes : []
  return values.length ? values : ['长期、情节与短期记忆', '全部角色配置、工作记录与角色 Skills']
})

const excludedItems = computed(() => {
  const values = Array.isArray(props.status?.excludes) ? props.status.excludes : []
  return values.length ? values : ['文件仓库与任务产物', '密钥、绝对路径、CLI 原生会话与向量索引']
})

const openPicker = () => fileInputRef.value?.click()

const handleFileChange = (event) => {
  selectedFile.value = event?.target?.files?.[0] || null
  if (event?.target) event.target.value = ''
}

const submitImport = () => {
  if (!selectedFile.value) return
  const confirmed = window.confirm(
    '恢复将替换当前记忆库与角色配置。系统会先生成本机回滚备份，文件仓库和角色任务产物不受影响。继续吗？'
  )
  if (confirmed) emit('import-backup', selectedFile.value)
}

const formatCount = (value) => new Intl.NumberFormat('zh-CN').format(Number(value || 0))

const formatBytes = (value) => {
  const bytes = Number(value || 0)
  if (!bytes) return '0 B'
  const units = ['B', 'KB', 'MB', 'GB']
  const index = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), units.length - 1)
  return `${(bytes / 1024 ** index).toFixed(index === 0 ? 0 : 1)} ${units[index]}`
}
</script>

<style scoped>
.backup-panel {
  border: 1px solid var(--sv-border, rgba(120, 148, 192, 0.42));
  border-radius: 24px;
  padding: 24px;
  background: linear-gradient(145deg, rgba(255, 255, 255, 0.94), rgba(239, 246, 255, 0.88));
  box-shadow: var(--sv-shadow, 0 12px 30px rgba(18, 36, 72, 0.2));
}

.backup-header,
.backup-actions,
.restore-row {
  display: flex;
  align-items: center;
}

.backup-header {
  justify-content: space-between;
  gap: 20px;
}

.backup-kicker {
  color: #3974cb;
  font-size: 11px;
  font-weight: 800;
  letter-spacing: 0.16em;
}

h3 {
  margin: 5px 0 7px;
  color: #152b4d;
  font-size: 24px;
}

p {
  margin: 0;
  color: rgba(24, 43, 78, 0.68);
  line-height: 1.6;
}

.backup-actions {
  justify-content: flex-end;
  flex-wrap: wrap;
  gap: 9px;
}

.backup-button {
  min-height: 38px;
  padding: 0 15px;
  border: 1px solid rgba(92, 124, 175, 0.34);
  border-radius: 12px;
  background: rgba(255, 255, 255, 0.82);
  color: #27476f;
  font-weight: 700;
  cursor: pointer;
}

.backup-button.primary {
  border-color: transparent;
  background: #2d6fd0;
  color: #fff;
}

.backup-button.danger {
  border-color: rgba(196, 74, 74, 0.3);
  background: rgba(255, 241, 241, 0.94);
  color: #b33e46;
}

.backup-button:disabled {
  cursor: not-allowed;
  opacity: 0.52;
}

.file-input {
  display: none;
}

.backup-stats {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
  margin-top: 22px;
}

.stat-card {
  display: grid;
  gap: 3px;
  padding: 15px 17px;
  border: 1px solid rgba(114, 144, 188, 0.28);
  border-radius: 16px;
  background: rgba(255, 255, 255, 0.68);
}

.stat-card span,
.stat-card small {
  color: rgba(24, 43, 78, 0.58);
  font-size: 12px;
}

.stat-card strong {
  color: #173765;
  font-size: 24px;
}

.backup-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px;
  margin-top: 12px;
}

.scope-card {
  padding: 16px 18px;
  border: 1px solid rgba(114, 144, 188, 0.25);
  border-radius: 16px;
  background: rgba(255, 255, 255, 0.62);
}

.scope-card.included {
  border-color: rgba(47, 151, 118, 0.25);
}

.scope-card.excluded {
  border-color: rgba(173, 126, 72, 0.24);
}

.scope-title {
  color: #203f69;
  font-weight: 800;
}

ul {
  margin: 10px 0 0;
  padding-left: 18px;
  color: rgba(24, 43, 78, 0.68);
  line-height: 1.65;
}

.restore-row {
  justify-content: space-between;
  gap: 16px;
  margin-top: 12px;
  padding: 15px 17px;
  border-radius: 16px;
  background: rgba(28, 61, 108, 0.055);
}

.restore-title {
  color: #1b3963;
  font-weight: 800;
}

.restore-sub {
  margin-top: 5px;
  color: rgba(24, 43, 78, 0.62);
  font-size: 12px;
  line-height: 1.55;
}

.file-size {
  flex: 0 0 auto;
  color: #3974cb;
  font-weight: 800;
}

.backup-note {
  margin-top: 12px;
  color: #35649b;
  font-size: 13px;
}

.backup-note.error {
  color: #b33e46;
}

@media (max-width: 980px) {
  .backup-header {
    align-items: flex-start;
    flex-direction: column;
  }

  .backup-actions {
    justify-content: flex-start;
  }
}

@media (max-width: 680px) {
  .backup-panel {
    padding: 18px;
  }

  .backup-stats,
  .backup-grid {
    grid-template-columns: 1fr;
  }
}
</style>
