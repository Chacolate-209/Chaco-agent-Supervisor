<template>
  <div class="skill-workbench" :class="{ embedded }">
    <header class="workbench-header">
      <div class="header-left">
        <PageBackLink v-if="!embedded" />
        <h2>能力创建工作台</h2>
        <p>Skill 用对话生成草稿。保存后可从文件仓导入角色或当前工作区。</p>
      </div>
      <div class="header-actions">
        <button class="outline-button" type="button" :disabled="busy" @click="newSession">新建草稿</button>
        <button
          class="primary-button"
          type="button"
          :disabled="busy || !sessionId"
          @click="commitSession"
        >
          保存 Skill 包
        </button>
        <button v-if="!embedded" class="outline-button" type="button" @click="goToCapabilityManage">能力管理</button>
        <button class="outline-button" type="button" @click="embedded ? emit('close') : goBack()">返回</button>
      </div>
    </header>

    <section class="workbench-body">
      <div class="panel workspace-panel">
        <div class="panel-head">
          <div class="panel-title">临时文件预览</div>
          <div class="panel-meta">
            <span class="badge">session: {{ sessionId || "-" }}</span>
            <span class="badge">rev: {{ revision }}</span>
          </div>
        </div>

        <div class="workspace-content">
          <aside class="bookmark-list">
            <button
              v-for="file in files"
              :key="file.path"
              class="bookmark-item"
              :class="{ active: file.path === activeFilePath }"
              type="button"
              @click="activeFilePath = file.path"
            >
              <span class="bookmark-name">{{ file.path }}</span>
              <span v-if="file.binary" class="bookmark-tag">binary</span>
              <span v-else-if="file.truncated" class="bookmark-tag">truncated</span>
            </button>
            <div v-if="files.length === 0" class="empty-hint">暂无文件</div>
          </aside>

          <main class="file-view">
            <div class="file-head">
              <strong>{{ activeFile.path || "未选择文件" }}</strong>
              <span class="muted">size: {{ activeFile.size || 0 }}</span>
            </div>

            <div v-if="!activeFile.path" class="file-empty">等待生成方案并应用。</div>
            <div v-else-if="activeFile.binary" class="file-empty">二进制文件不展示内容。</div>
            <pre v-else class="file-text">{{ activeFile.content || "(empty)" }}</pre>
          </main>
        </div>
      </div>

      <div class="right-panels">
        <div class="panel interaction-panel">
          <div class="panel-head">
            <div class="panel-title">需求与历史</div>
          </div>

          <div ref="historyBox" class="history-list">
            <div
              v-for="(msg, idx) in demandHistory"
              :key="`m-${idx}`"
              class="history-item outgoing"
            >
              {{ msg.content }}
            </div>
            <div v-if="demandHistory.length === 0" class="history-loading">暂无需求历史</div>
            <div v-if="busy" class="history-loading">处理中...</div>
          </div>

          <div class="interaction-input">
            <textarea
              v-model="chatInput"
              rows="3"
              placeholder="输入本次真实需求（目标、触发边界、输出要求）。"
              :disabled="busy || !sessionId"
              />
            <button class="primary-button" type="button" :disabled="busy || !sessionId || !chatInput.trim()" @click="submitChatInput">
              生成方案
            </button>
          </div>
        </div>

        <div class="panel proposal-panel">
          <div class="panel-head">
            <div class="panel-title">方案与修改</div>
            <span class="badge">stage: {{ proposal.stage || "clarify" }}</span>
          </div>

          <div class="proposal-summary muted">
            仅展示结构化方案字段；修改后需点击“应用到左侧文件”才会写入临时文件。
          </div>

          <div class="proposal-section">
            <div class="section-title">关键问题</div>
            <ul class="simple-list">
              <li v-for="(q, idx) in proposal.questions" :key="`q-${idx}`">{{ q }}</li>
              <li v-if="!proposal.questions.length" class="muted">暂无</li>
            </ul>
          </div>

          <div class="proposal-section">
            <div class="section-title">文件方案</div>
            <ul class="simple-list">
              <li v-for="(f, idx) in proposal.file_plan" :key="`f-${idx}`">
                <code>{{ f.path }}</code> - {{ f.reason }}
              </li>
              <li v-if="!proposal.file_plan.length" class="muted">暂无</li>
            </ul>
          </div>

          <div class="proposal-section">
            <div class="section-title">差异预览（file_edits）</div>
            <div class="diff-list">
              <div v-for="(edit, idx) in proposal.file_edits" :key="`d-${idx}`" class="diff-card">
                <div class="diff-head">
                  <code>{{ edit.path }}</code>
                  <span class="diff-op" :class="`op-${edit.op}`">{{ edit.op }}</span>
                </div>
                <pre class="diff-text">{{ edit.diff || "(无文本差异)" }}</pre>
                <div v-if="edit.truncated" class="muted">diff 已截断</div>
              </div>
              <div v-if="!proposal.file_edits.length" class="muted">暂无差异</div>
            </div>
          </div>

          <div class="proposal-section">
            <div class="section-title">将修改字段</div>
            <div class="change-tags">
              <span v-for="(key, idx) in proposal.change_summary" :key="`c-${idx}`" class="change-tag">{{ key }}</span>
              <span v-if="!proposal.change_summary.length" class="muted">暂无</span>
            </div>
          </div>

          <div class="proposal-section">
            <div class="section-title">修改建议（不会立即改文件）</div>
            <textarea
              v-model="modifyInput"
              rows="3"
              placeholder="输入本轮修改要求（会先生成差异预览，再由你决定是否应用）。"
              :disabled="busy || !sessionId"
            />
          </div>

          <div class="proposal-actions">
            <button class="outline-button" type="button" :disabled="busy || !sessionId || !modifyInput.trim()" @click="submitModifyInput">
              生成修改方案
            </button>
            <button class="primary-button" type="button" :disabled="busy || !sessionId" @click="applyProposal">
              应用到左侧文件
            </button>
          </div>

          <div class="lint-preview">
            <div class="section-title">Lint</div>
            <div v-if="lint.errors.length === 0 && lint.warnings.length === 0" class="muted">暂无问题</div>
            <div v-for="(it, idx) in lint.errors" :key="`le-${idx}`" class="lint-item error">{{ it.code }}: {{ it.message }}</div>
            <div v-for="(it, idx) in lint.warnings" :key="`lw-${idx}`" class="lint-item warn">{{ it.code }}: {{ it.message }}</div>
          </div>
        </div>
      </div>
    </section>

    <div v-if="statusText" class="status-bar">{{ statusText }}</div>
  </div>
</template>

<script setup>
import PageBackLink from '@/components/PageBackLink.vue'
import { computed, nextTick, onMounted, onUnmounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'

const props = defineProps({
  embedded: { type: Boolean, default: false },
  initialMode: { type: String, default: 'skill' }
})
const emit = defineEmits(['close', 'saved'])
const router = useRouter()
const busy = ref(false)
const statusText = ref('')
const embedded = computed(() => props.embedded)

const sessionId = ref('')
const revision = ref(0)
const files = ref([])
const activeFilePath = ref('')
const historyMessages = ref([])

const currentSpec = ref({})
const proposal = reactive({
  assistant_message: '',
  stage: 'clarify',
  questions: [],
  file_plan: [],
  change_summary: [],
  file_edits: []
})
const lint = reactive({ errors: [], warnings: [] })

const chatInput = ref('')
const modifyInput = ref('')
const historyBox = ref(null)

const activeFile = computed(() => {
  const hit = files.value.find((item) => item.path === activeFilePath.value)
  return hit || {}
})

const demandHistory = computed(() =>
  (historyMessages.value || []).filter((msg) => msg && msg.role === 'user' && String(msg.content || '').trim())
)

const goBack = () => router.go(-1)
const goToCapabilityManage = () => router.push('/capability-manage')

const scrollHistoryBottom = async () => {
  await nextTick()
  if (historyBox.value) {
    historyBox.value.scrollTop = historyBox.value.scrollHeight
  }
}

const syncFromSession = (session) => {
  if (!session || typeof session !== 'object') return
  sessionId.value = String(session.session_id || '')
  revision.value = Number(session.revision || 0)
  historyMessages.value = Array.isArray(session.messages) ? session.messages : []
  currentSpec.value = session.current_spec && typeof session.current_spec === 'object' ? session.current_spec : {}

  const proposalPayload = session.proposal && typeof session.proposal === 'object' ? session.proposal : {}
  proposal.assistant_message = String(proposalPayload.assistant_message || '')
  proposal.stage = String(proposalPayload.stage || 'clarify')
  proposal.questions = Array.isArray(proposalPayload.questions) ? proposalPayload.questions : []
  proposal.file_plan = Array.isArray(proposalPayload.file_plan) ? proposalPayload.file_plan : []
  proposal.change_summary = Array.isArray(proposalPayload.change_summary) ? proposalPayload.change_summary : []
  proposal.file_edits = Array.isArray(proposalPayload.file_edits) ? proposalPayload.file_edits : []

  files.value = Array.isArray(session.files) ? session.files : []
  if (!files.value.find((item) => item.path === activeFilePath.value)) {
    const prefer = files.value.find((item) => item.path === 'SKILL.md')
    activeFilePath.value = (prefer && prefer.path) || (files.value[0] && files.value[0].path) || ''
  }

  lint.errors = Array.isArray(session.lint?.errors) ? session.lint.errors : []
  lint.warnings = Array.isArray(session.lint?.warnings) ? session.lint.warnings : []
}

const createSession = async () => {
  busy.value = true
  statusText.value = ''
  try {
    const response = await fetch('/api/skills/builder/session', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({})
    })
    const data = await response.json().catch(() => ({}))
    if (!response.ok) {
      statusText.value = data?.error || '创建草稿失败'
      return
    }
    syncFromSession(data.session || {})
    await scrollHistoryBottom()
    statusText.value = '草稿会话已创建'
  } catch (err) {
    console.error('create session failed', err)
    statusText.value = '创建草稿失败'
  } finally {
    busy.value = false
  }
}

const loadSession = async (sid) => {
  if (!sid) return
  busy.value = true
  try {
    const response = await fetch(`/api/skills/builder/session/${encodeURIComponent(sid)}`)
    const data = await response.json().catch(() => ({}))
    if (!response.ok) {
      statusText.value = data?.error || '加载草稿失败'
      return
    }
    syncFromSession(data.session || {})
    await scrollHistoryBottom()
  } catch (err) {
    console.error('load session failed', err)
    statusText.value = '加载草稿失败'
  } finally {
    busy.value = false
  }
}

const propose = async (inputText) => {
  const text = String(inputText || '').trim()
  if (!text || !sessionId.value) return
  busy.value = true
  statusText.value = ''
  try {
    const response = await fetch(`/api/skills/builder/session/${encodeURIComponent(sessionId.value)}/propose`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        user_input: text,
        current_spec: currentSpec.value
      })
    })
    const data = await response.json().catch(() => ({}))
    if (!response.ok) {
      statusText.value = data?.error || '生成方案失败'
      return
    }
    syncFromSession(data.session || {})
    await scrollHistoryBottom()
    statusText.value = '方案已更新（尚未应用到文件）'
  } catch (err) {
    console.error('propose failed', err)
    statusText.value = '生成方案失败'
  } finally {
    busy.value = false
  }
}

const submitChatInput = async () => {
  const text = chatInput.value.trim()
  if (!text) return
  chatInput.value = ''
  await propose(text)
}

const submitModifyInput = async () => {
  const text = modifyInput.value.trim()
  if (!text) return
  modifyInput.value = ''
  await propose(`修改建议：${text}`)
}

const applyProposal = async () => {
  if (!sessionId.value) return
  busy.value = true
  statusText.value = ''
  try {
    const response = await fetch(`/api/skills/builder/session/${encodeURIComponent(sessionId.value)}/apply`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({})
    })
    const data = await response.json().catch(() => ({}))
    if (!response.ok) {
      statusText.value = data?.error || '应用失败'
      return
    }
    syncFromSession(data.session || {})
    statusText.value = '已应用到左侧临时文件'
  } catch (err) {
    console.error('apply proposal failed', err)
    statusText.value = '应用失败'
  } finally {
    busy.value = false
  }
}

const commitSession = async () => {
  if (!sessionId.value) return
  busy.value = true
  statusText.value = ''
  try {
    const response = await fetch(`/api/skills/builder/session/${encodeURIComponent(sessionId.value)}/commit`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({})
    })
    const data = await response.json().catch(() => ({}))
    if (!response.ok) {
      statusText.value = data?.error || '保存失败'
      return
    }
    if (data.session) {
      syncFromSession(data.session)
    }
    const sid = data?.skill?.skill_id || ''
    statusText.value = sid
      ? `已保存 skill: ${sid}`
      : '保存成功'
    emit('saved', data)
  } catch (err) {
    console.error('commit session failed', err)
    statusText.value = '保存失败'
  } finally {
    busy.value = false
  }
}

const newSession = async () => {
  if (sessionId.value) {
    try {
      await fetch(`/api/skills/builder/session/${encodeURIComponent(sessionId.value)}`, { method: 'DELETE' })
    } catch (err) {
      // ignore cleanup failure
      console.warn('cleanup old session failed', err)
    }
  }
  await createSession()
}

onMounted(async () => {
  await createSession()
})

onUnmounted(async () => {
  const sid = sessionId.value
  if (!sid) return
  try {
    await fetch(`/api/skills/builder/session/${encodeURIComponent(sid)}`, { method: 'DELETE' })
  } catch (err) {
    console.warn('delete session on unmount failed', err)
  }
})
</script>

<style scoped>
.skill-workbench {
  --bg-main: #0b1118;
  --bg-panel: #111b28;
  --bg-soft: #182535;
  --line: rgba(126, 149, 181, 0.28);
  --line-strong: rgba(72, 190, 213, 0.48);
  --text-main: #e0ebf7;
  --text-soft: #b7c7d9;
  --text-dim: #8195ad;
  --accent: #38c7d7;
  --accent-2: #58d39a;
  height: 100vh;
  min-height: 0;
  box-sizing: border-box;
  padding: 14px;
  background: linear-gradient(180deg, #0b1118, #101824);
  color: var(--text-main);
  font-family: "Noto Sans SC", "Microsoft YaHei", system-ui, sans-serif;
  display: flex;
  flex-direction: column;
  gap: 12px;
  overflow: hidden;
}

.skill-workbench.embedded {
  height: 100%;
  padding: 14px;
  background: transparent;
}

.workbench-header {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 12px;
  padding: 14px 16px;
  border-radius: 8px;
  border: 1px solid var(--line);
  border-bottom-color: var(--line-strong);
  background: rgba(17, 27, 40, 0.9);
}

.workbench-header h2 {
  margin: 0 0 6px;
  color: #eef7ff;
  font-size: 22px;
  line-height: 1.2;
}

.workbench-header p {
  margin: 0;
  color: var(--text-dim);
  font-size: 12px;
  line-height: 1.5;
}

.header-actions {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  justify-content: flex-end;
}

.outline-button,
.primary-button,
.ghost-button {
  min-height: 32px;
  border-radius: 8px;
  padding: 8px 12px;
  cursor: pointer;
  font-size: 0.82rem;
}

.outline-button {
  border: 1px solid var(--line);
  background: rgba(14, 26, 44, 0.9);
  color: #d7ecff;
}

.primary-button {
  border: 1px solid rgba(72, 190, 213, 0.34);
  background: linear-gradient(140deg, rgba(37, 156, 178, 0.96), rgba(65, 196, 143, 0.86));
  color: #06202b;
  font-weight: 600;
}

.ghost-button {
  border: 1px solid var(--line);
  background: rgba(14, 26, 44, 0.74);
  color: #d7ecff;
}

.outline-button:hover:not(:disabled),
.ghost-button:hover:not(:disabled) {
  border-color: var(--line-strong);
  background: rgba(22, 54, 86, 0.9);
}

.outline-button:disabled,
.primary-button:disabled,
.ghost-button:disabled {
  cursor: not-allowed;
  opacity: 0.55;
}

.workbench-body {
  display: grid;
  grid-template-columns: 1.15fr 0.85fr;
  gap: 12px;
  flex: 1;
  min-height: 0;
  overflow: hidden;
}

.panel {
  border-radius: 8px;
  border: 1px solid var(--line);
  background: rgba(17, 27, 40, 0.9);
  padding: 12px;
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-height: 0;
  min-width: 0;
}

.panel-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
}

.panel-title {
  font-size: 0.84rem;
  text-transform: uppercase;
  letter-spacing: 0;
  color: var(--text-soft);
}

.panel-meta {
  display: flex;
  gap: 8px;
}

.badge {
  font-size: 0.72rem;
  padding: 3px 8px;
  border-radius: 8px;
  border: 1px solid var(--line);
  color: #8fdcff;
  background: rgba(24, 37, 53, 0.74);
}

.workspace-content {
  display: grid;
  grid-template-columns: 220px 1fr;
  gap: 12px;
  min-height: 0;
  height: 100%;
  flex: 1;
  overflow: hidden;
}

.bookmark-list {
  overflow: auto;
  display: grid;
  gap: 8px;
  align-content: flex-start;
  padding-right: 4px;
}

.bookmark-item {
  text-align: left;
  border: 1px solid var(--line);
  border-left: 4px solid rgba(126, 149, 181, 0.42);
  border-radius: 8px;
  background: rgba(21, 35, 58, 0.84);
  color: var(--text-main);
  padding: 8px 10px;
  cursor: pointer;
  display: grid;
  gap: 4px;
}

.bookmark-item.active {
  border-color: rgba(102, 207, 251, 0.82);
  border-left-color: var(--accent);
  background: rgba(20, 47, 76, 0.92);
  box-shadow: inset 0 0 0 1px rgba(84, 199, 247, 0.16);
}

.bookmark-name {
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, "Liberation Mono", "Courier New", monospace;
  font-size: 0.75rem;
  line-height: 1.35;
  overflow-wrap: anywhere;
}

.bookmark-tag {
  font-size: 0.7rem;
  color: #f2b84b;
}

.file-view {
  border: 1px solid var(--line);
  border-radius: 8px;
  background: rgba(8, 16, 28, 0.74);
  min-height: 0;
  height: 100%;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.file-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  border-bottom: 1px solid var(--line);
  padding: 10px 12px;
  font-size: 0.8rem;
}

.file-text {
  margin: 0;
  padding: 12px;
  overflow: auto;
  white-space: pre-wrap;
  line-height: 1.5;
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, "Liberation Mono", "Courier New", monospace;
  font-size: 12px;
  flex: 1;
  min-height: 0;
}

.file-empty {
  padding: 16px;
  color: var(--text-dim);
  font-size: 0.82rem;
}

.empty-hint {
  color: var(--text-dim);
  font-size: 0.8rem;
}

.right-panels {
  display: grid;
  grid-template-rows: 360px minmax(0, 1fr);
  gap: 12px;
  min-height: 0;
  overflow: hidden;
}

.workspace-panel,
.interaction-panel {
  overflow: hidden;
}

.proposal-panel {
  overflow: auto;
}

.history-list {
  flex: 0 0 250px;
  min-height: 250px;
  max-height: 250px;
  overflow: auto;
  display: grid;
  gap: 8px;
  padding-right: 4px;
}

.history-item {
  border-radius: 8px;
  border: 1px solid var(--line);
  padding: 8px 10px;
  white-space: pre-wrap;
  line-height: 1.5;
  font-size: 0.82rem;
}

.history-item.outgoing {
  justify-self: end;
  max-width: 90%;
  background: rgba(20, 47, 76, 0.92);
}

.history-item.incoming {
  justify-self: start;
  max-width: 92%;
  background: rgba(21, 35, 58, 0.84);
}

.history-loading {
  font-size: 0.78rem;
  color: var(--text-dim);
}

.interaction-input {
  display: grid;
  gap: 8px;
}

textarea {
  width: 100%;
  resize: none;
  border-radius: 8px;
  border: 1px solid var(--line);
  background: rgba(8, 16, 28, 0.88);
  color: var(--text-main);
  padding: 10px 12px;
  font-family: inherit;
  line-height: 1.45;
}

textarea:focus {
  border-color: var(--line-strong);
  outline: none;
}

.proposal-summary {
  border: 1px solid var(--line);
  border-radius: 8px;
  background: rgba(24, 37, 53, 0.74);
  padding: 10px 12px;
  font-size: 0.82rem;
  line-height: 1.5;
}

.proposal-section {
  display: grid;
  gap: 6px;
}

.section-title {
  font-size: 0.76rem;
  color: var(--text-soft);
  letter-spacing: 0;
  text-transform: uppercase;
}

.simple-list {
  margin: 0;
  padding-left: 18px;
  display: grid;
  gap: 4px;
  font-size: 0.81rem;
}

.diff-list {
  display: grid;
  gap: 8px;
  max-height: 220px;
  overflow: auto;
  padding-right: 2px;
}

.diff-card {
  border: 1px solid var(--line);
  border-radius: 8px;
  background: rgba(21, 35, 58, 0.84);
  padding: 8px;
  display: grid;
  gap: 6px;
}

.diff-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  font-size: 0.76rem;
}

.diff-op {
  border-radius: 8px;
  padding: 2px 7px;
  font-size: 0.7rem;
  border: 1px solid var(--line);
}

.diff-op.op-create {
  color: rgba(140, 240, 170, 0.95);
  border-color: rgba(80, 220, 130, 0.55);
}

.diff-op.op-update {
  color: rgba(150, 210, 255, 0.95);
}

.diff-op.op-delete {
  color: rgba(255, 160, 160, 0.95);
  border-color: rgba(255, 120, 120, 0.5);
}

.diff-text {
  margin: 0;
  border-radius: 8px;
  border: 1px solid var(--line);
  background: rgba(8, 16, 28, 0.88);
  padding: 8px;
  max-height: 140px;
  overflow: auto;
  white-space: pre-wrap;
  line-height: 1.4;
  font-size: 11px;
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, "Liberation Mono", "Courier New", monospace;
}

.change-tags {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
}

.change-tag {
  border: 1px solid var(--line);
  border-radius: 8px;
  padding: 3px 8px;
  font-size: 0.72rem;
  background: rgba(24, 37, 53, 0.74);
}

.proposal-actions {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}

.lint-preview {
  border-top: 1px solid var(--line);
  padding-top: 8px;
  display: grid;
  gap: 6px;
}

.lint-item {
  border-radius: 8px;
  padding: 7px 9px;
  font-size: 0.78rem;
  line-height: 1.4;
}

.lint-item.error {
  border: 1px solid rgba(255, 120, 120, 0.38);
  background: rgba(255, 120, 120, 0.08);
}

.lint-item.warn {
  border: 1px solid rgba(255, 200, 120, 0.32);
  background: rgba(255, 200, 120, 0.06);
}

.muted {
  color: var(--text-dim);
  font-size: 0.78rem;
}

.status-bar {
  border-radius: 8px;
  border: 1px solid var(--line);
  background: rgba(24, 37, 53, 0.74);
  padding: 8px 12px;
  font-size: 0.8rem;
}

.error-banner {
  margin-top: 8px;
  padding: 9px 10px;
  border-radius: 8px;
  border: 1px solid rgba(255, 120, 120, 0.35);
  background: rgba(255, 120, 120, 0.08);
  color: rgba(255, 185, 185, 0.95);
}

.field {
  display: grid;
  gap: 5px;
}

.field-span2 {
  grid-column: 1 / -1;
}

.field-label {
  font-size: 0.76rem;
  color: var(--text-soft);
}

.field-input {
  border-radius: 8px;
  border: 1px solid var(--line);
  background: rgba(8, 16, 28, 0.88);
  color: var(--text-main);
  padding: 8px 10px;
}

.field-input:focus {
  border-color: var(--line-strong);
  outline: none;
}

@media (max-width: 1200px) {
  .workbench-body {
    grid-template-columns: 1fr;
  }

  .right-panels {
    grid-template-rows: 340px minmax(0, 1fr);
  }

  .workspace-content {
    grid-template-columns: 1fr;
  }

  .bookmark-list {
    grid-template-columns: repeat(auto-fill, minmax(180px, 1fr));
    display: grid;
  }

  .history-list {
    flex-basis: 220px;
    min-height: 220px;
    max-height: 220px;
  }
}
</style>
