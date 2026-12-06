<template>
  <div class="message-box" :class="message.type">
    <div class="message-header">
      <span v-if="bubbleStep !== null" class="step-badge">S{{ bubbleStep }}</span>
      <div class="avatar">
        {{ isSent ? '我' : '主' }}
      </div>
      <div class="role">
        {{ isSent ? '你' : '主管' }}
      </div>
    </div>

    <div class="message-surface">
      <img
        v-if="message.filetype === 'image' && message.url"
        :src="message.url"
        class="message-image"
        alt=""
      >

      <div v-if="displayBlocks.length" class="message-body">
        <div
          v-for="block in displayBlocks"
          :key="block.key"
          class="message-block"
          :class="[
            block.kind,
            {
              'message-block--step': isStepBlock(block),
              'message-block--step-head': isStepHeader(block),
              'message-block--step-collapsed': isStepHeader(block) && isStepCollapsed(block.step)
            }
          ]"
          v-show="shouldShowBlock(block)"
        >
          <button
            v-if="isStepHeader(block)"
            type="button"
            class="process-node"
            :class="{ 'is-collapsed': isStepCollapsed(block.step) }"
            :aria-label="isStepCollapsed(block.step) ? `展开${processStepTitle(block.step)}` : `折叠${processStepTitle(block.step)}`"
            :aria-expanded="isStepCollapsed(block.step) ? 'false' : 'true'"
            @click="toggleStep(block.step)"
          >
            <span></span>
          </button>
          <div v-if="isStepHeader(block) && isStepCollapsed(block.step)" class="process-step-summary">
            <span class="process-step-index">S{{ block.step }}</span>
            <span>{{ processStepTitle(block.step) }}</span>
          </div>
          <template v-else>
            <span v-if="block.label && block.kind !== 'cli_terminal'" class="block-label">{{ block.label }}</span>
            <CliTerminalMessage
              v-if="block.kind === 'cli_terminal'"
              :run-id="block.cliRunId"
              :provider="block.cliProvider"
              :initial-text="block.terminalText"
            />
            <div v-else-if="block.kind === 'file_cards'" class="file-card-panel">
              <div class="file-card-summary">
                <template v-for="segment in block.segments" :key="segment.key">
                  <span v-if="segment.type === 'text'" class="segment-text">{{ segment.text }}</span>
                  <br v-else-if="segment.type === 'newline'">
                </template>
              </div>
              <div class="file-card-list">
                <article
                  v-for="card in block.cards"
                  :key="card.key"
                  class="file-card"
                >
                  <div class="file-card-main">
                    <div class="file-card-title" :title="card.title">{{ card.title }}</div>
                    <div class="file-card-meta">
                      <span v-if="card.category" class="file-card-pill">{{ card.category }}</span>
                      <span v-if="card.fileType" class="file-card-pill">{{ card.fileType }}</span>
                      <span v-if="card.sourceLabel" class="file-card-pill">{{ card.sourceLabel }}</span>
                      <span v-if="card.confidenceLabel" class="file-card-pill">匹配 {{ card.confidenceLabel }}</span>
                    </div>
                    <div class="file-card-path" :title="card.copyPath || card.path">{{ card.displayPath || '未提供路径' }}</div>
                    <p v-if="card.description" class="file-card-desc">{{ card.description }}</p>
                  </div>
                  <div class="file-card-actions">
                    <button type="button" :disabled="!card.canOpen" @click.stop="openFileCard(card)">打开</button>
                    <button type="button" :disabled="!card.canReveal" @click.stop="revealFileCard(card)">定位</button>
                    <button type="button" :disabled="!card.canCopy" @click.stop="copyFileCardPath(card)">复制路径</button>
                  </div>
                </article>
              </div>
            </div>
            <div v-else class="block-content">
              <template v-for="segment in block.segments" :key="segment.key">
                <span v-if="segment.type === 'text'" class="segment-text">{{ segment.text }}</span>
                <br v-else-if="segment.type === 'newline'">
                <img
                  v-else-if="segment.type === 'sticker'"
                  :src="segment.src"
                  :alt="segment.alt"
                  class="message-sticker"
                  loading="lazy"
                  decoding="async"
                >
              </template>
            </div>
            <details v-if="block.kind !== 'file_cards' && block.hasDetails" class="block-details" :class="`block-details--${block.kind}`">
              <summary>{{ block.detailsLabel }}</summary>
              <div v-if="block.detailSegments.length" class="block-detail-content">
                <template v-for="segment in block.detailSegments" :key="segment.key">
                  <span v-if="segment.type === 'text'" class="segment-text">{{ segment.text }}</span>
                  <br v-else-if="segment.type === 'newline'">
                  <img
                    v-else-if="segment.type === 'sticker'"
                    :src="segment.src"
                    :alt="segment.alt"
                    class="message-sticker"
                    loading="lazy"
                    decoding="async"
                  >
                </template>
              </div>
              <ul v-if="block.history.length" class="block-detail-history">
                <li v-for="item in block.history" :key="item.index">
                  <strong>{{ item.title }}</strong>
                  <span v-if="item.detail"> - {{ item.detail }}</span>
                </li>
              </ul>
            </details>
          </template>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, ref } from 'vue'
import { message } from 'ant-design-vue'
import { buildMessageSegments } from '@/composables/useMessageFormat'
import { openWorkspaceFile, revealWorkspaceFile } from '@/api/workspace'
import CliTerminalMessage from './CliTerminalMessage.vue'

const props = defineProps({
  message: {
    type: Object,
    required: true
  }
})

const safeText = (value) => (value === null || value === undefined ? '' : String(value))

const normalizeStep = (value) => {
  const number = Number(value)
  return Number.isFinite(number) ? Math.trunc(number) : null
}

const clampText = (value, limit = 180) => {
  const text = safeText(value).trim()
  if (text.length <= limit) {
    return text
  }
  return `${text.slice(0, limit).trim()}...`
}

const formatConfidence = (value) => {
  const number = Number(value)
  if (!Number.isFinite(number) || number <= 0) {
    return ''
  }
  return `${Math.round(Math.min(1, number) * 100)}%`
}

const formatSourceLabel = (value) => {
  const parts = safeText(value)
    .split('+')
    .map((part) => part.trim())
    .filter(Boolean)
  if (!parts.length) {
    return ''
  }
  const labelMap = {
    exact_name: '文件名',
    anchor: '文件名',
    extension: '类型',
    topic: '主题',
    keyword: '关键词',
    bm25: '内容',
    semantic: '语义',
    context: '上下文'
  }
  const labels = [...new Set(parts.map((part) => labelMap[part] || part))]
  return `方式 ${labels.slice(0, 2).join('/')}`
}

const actionAllowed = (actions, ...keys) => keys.every((key) => actions[key] !== false)

const fallbackContentByType = {
  agent: 'Agent update',
  think: 'Thinking...',
  tool: 'Tool updated',
  system: 'System update',
  error: 'Error'
}

const isSent = computed(() => props.message.type === 'sent')

const normalizeBlockContent = (component) => {
  let content = ''
  if (component?.type === 'tool') {
    content = safeText(component.result || component.content)
  } else {
    content = safeText(component?.content)
  }

  if (content.trim()) {
    return content
  }

  if (Array.isArray(component?.history) && component.history.length > 0) {
    return fallbackContentByType[component.type] || 'Update'
  }

  if (component?.agentName) {
    return fallbackContentByType.agent
  }

  return fallbackContentByType[component?.type] || ''
}

const normalizeFileCards = (cards = []) => {
  if (!Array.isArray(cards)) {
    return []
  }
  return cards
    .map((card, index) => {
      const path = safeText(
        card?.file_path
        || card?.path
        || card?.download_path
        || card?.relative_path
        || card?.relativePath
      ).replace(/\\/g, '/')
      const copyPath = safeText(card?.absolute_path || card?.absolutePath || path).replace(/\\/g, '/')
      const displayPath = path || copyPath
      const title = safeText(card?.title || card?.file_name || card?.name || displayPath.split('/').pop() || '未命名文件')
      const actions = card?.actions && typeof card.actions === 'object' ? card.actions : {}
      const description = clampText(card?.summary || card?.use_case || card?.description)
      const actionablePath = path || copyPath
      return {
        ...card,
        key: `${displayPath || title}-${index}`,
        path: actionablePath,
        title,
        copyPath,
        displayPath,
        description,
        category: safeText(card?.category),
        fileType: safeText(card?.file_type || card?.fileType),
        sourceLabel: formatSourceLabel(card?.source),
        confidenceLabel: formatConfidence(card?.confidence),
        canOpen: Boolean(actionablePath) && actionAllowed(actions, 'open'),
        canReveal: Boolean(actionablePath) && actionAllowed(actions, 'reveal'),
        canCopy: Boolean(copyPath || actionablePath) && actionAllowed(actions, 'copy_path', 'copyPath')
      }
    })
    .filter((card) => card.path || card.title)
}

const resolveCardPath = (card) => safeText(
  card?.path
  || card?.file_path
  || card?.download_path
  || card?.relative_path
  || card?.relativePath
  || card?.absolute_path
  || card?.absolutePath
).trim()

const openFileCard = async (card) => {
  const path = resolveCardPath(card)
  if (!path) {
    return
  }
  try {
    await openWorkspaceFile({ path })
    message.success('已请求打开文件')
  } catch (error) {
    console.error('打开文件失败:', error)
    message.error('打开文件失败')
  }
}

const revealFileCard = async (card) => {
  const path = resolveCardPath(card)
  if (!path) {
    return
  }
  try {
    await revealWorkspaceFile({ path })
    message.success('已请求定位文件')
  } catch (error) {
    console.error('定位文件失败:', error)
    message.error('定位文件失败')
  }
}

const copyTextToClipboard = async (text) => {
  if (navigator.clipboard?.writeText) {
    await navigator.clipboard.writeText(text)
    return
  }

  const textarea = document.createElement('textarea')
  textarea.value = text
  textarea.setAttribute('readonly', 'readonly')
  textarea.style.position = 'fixed'
  textarea.style.left = '-9999px'
  document.body.appendChild(textarea)
  textarea.select()
  try {
    document.execCommand('copy')
  } finally {
    document.body.removeChild(textarea)
  }
}

const copyFileCardPath = async (card) => {
  const path = safeText(card?.copyPath || resolveCardPath(card)).trim()
  if (!path) {
    return
  }
  try {
    await copyTextToClipboard(path)
    message.success('路径已复制')
  } catch (error) {
    console.error('复制路径失败:', error)
    message.error('复制路径失败')
  }
}

// Stickers are parked; `useMessageFormat` strips any leftover marker text.
const shouldRenderStickersForKind = () => false

const buildSegmentsForKind = (text, seed, kind) => buildMessageSegments(text, {
  seed,
  enableStickers: shouldRenderStickersForKind(kind),
  normalizeMarkdown: kind !== 'cli_terminal'
})

const createBlock = (component, index) => {
  if (!component || component.type === 'step') {
    return null
  }

  const kind = component.type || 'message'
  const internalModuleName = safeText(component.moduleName || component.module_name).trim().toLowerCase()
  if (internalModuleName === 'final_answer' && kind !== 'message') {
    return null
  }
  if (kind === 'cli_terminal') {
    const terminalText = safeText(component.content)
    const cliRunId = safeText(component.cliRunId || component.cli_run_id)
    if (!cliRunId && !terminalText.trim()) return null
    return {
      key: cliRunId || component.id || `${kind}-${index}`,
      kind,
      step: normalizeStep(component.step),
      status: safeText(component.status),
      toolName: safeText(component.toolName),
      moduleName: safeText(component.moduleName),
      operationName: safeText(component.operationName),
      label: safeText(component.cliProvider) ? `${component.cliProvider} · 终端输出` : 'CLI 终端输出',
      cliRunId,
      cliProvider: safeText(component.cliProvider || component.cli_provider),
      terminalText
    }
  }
  if (kind === 'file_cards') {
    const cards = normalizeFileCards(component.cards)
    if (!cards.length) {
      return null
    }
    const content = normalizeBlockContent(component) || `已找到 ${cards.length} 个相关文件`
    return {
      key: component.id || `${kind}-${index}`,
      kind,
      step: normalizeStep(component.step),
      status: safeText(component.status),
      toolName: safeText(component.toolName),
      moduleName: safeText(component.moduleName),
      operationName: safeText(component.operationName),
      label: '',
      history: [],
      hasDetails: false,
      detailsLabel: '',
      detailSegments: [],
      cards,
      segments: buildSegmentsForKind(
        content,
        `${props.message.id || props.message.type || 'message'}:${component.id || index}`,
        kind
      )
    }
  }

  const content = normalizeBlockContent(component)
  const detail = safeText(component?.detail)
  const label = component.type === 'agent' && component.agentName
    ? component.agentName
    : (component.type === 'tool' && component.toolName ? component.toolName : '')
  const history = component.type === 'tool' && Array.isArray(component.history)
    ? component.history
    : []
  const detailSegments = detail.trim()
    ? buildSegmentsForKind(
      detail,
      `${props.message.id || props.message.type || 'message'}:${component.id || index}:detail`,
      'detail'
    )
    : []

  if (!content && !detailSegments.length && !history.length && !label) {
    return null
  }

  return {
    key: component.id || `${kind}-${index}`,
    kind,
    step: normalizeStep(component.step),
    status: safeText(component.status),
    toolName: safeText(component.toolName),
    moduleName: safeText(component.moduleName),
    operationName: safeText(component.operationName),
    label,
    history,
    hasDetails: detailSegments.length > 0 || history.length > 0,
    detailsLabel: kind === 'tool' ? '执行细节' : '详细内容',
    detailSegments,
    segments: buildSegmentsForKind(
      content,
      `${props.message.id || props.message.type || 'message'}:${component.id || index}`,
      kind
    )
  }
}

const displayBlocks = computed(() => {
  const blocks = []
  const components = Array.isArray(props.message.messageComponents)
    ? props.message.messageComponents
    : []

  components.forEach((component, index) => {
    const block = createBlock(component, index)
    if (block) {
      blocks.push(block)
    }
  })

  if (!blocks.length && props.message.text) {
    blocks.push({
      key: `${props.message.id || props.message.type || 'message'}-text`,
      kind: 'message',
      label: '',
      history: [],
      segments: buildSegmentsForKind(
        safeText(props.message.text),
        `${props.message.id || props.message.type || 'message'}:text`,
        'message'
      )
    })
  }

  if (!blocks.length && props.message.content) {
    blocks.push({
      key: `${props.message.id || props.message.type || 'message'}-content`,
      kind: 'message',
      label: '',
      history: [],
      segments: buildSegmentsForKind(
        safeText(props.message.content),
        `${props.message.id || props.message.type || 'message'}:content`,
        'message'
      )
    })
  }

  return blocks
})

const stepExpansionOverrides = ref({})
const intermediateKinds = new Set(['think', 'tool', 'agent', 'system', 'file_cards', 'error'])

const isStepBlock = (block) => (
  normalizeStep(block?.step) !== null && intermediateKinds.has(block?.kind)
)

const blocksForStep = (step) => {
  const normalized = normalizeStep(step)
  return displayBlocks.value.filter(
    (block) => isStepBlock(block) && normalizeStep(block.step) === normalized
  )
}

const isStepHeader = (block) => {
  if (!isStepBlock(block)) return false
  return blocksForStep(block.step)[0]?.key === block.key
}

const isStepComplete = (step) => blocksForStep(step).some((block) => {
  const status = safeText(block.status).toLowerCase()
  return ['success', 'error', 'failed', 'completed', 'done'].includes(status)
    || ['tool', 'file_cards', 'error'].includes(block.kind)
})

const isStepCollapsed = (step) => {
  const key = String(normalizeStep(step))
  if (Object.prototype.hasOwnProperty.call(stepExpansionOverrides.value, key)) {
    return !stepExpansionOverrides.value[key]
  }
  return props.message.status === 'final' || isStepComplete(step)
}

const toggleStep = (step) => {
  const key = String(normalizeStep(step))
  stepExpansionOverrides.value = {
    ...stepExpansionOverrides.value,
    [key]: isStepCollapsed(step)
  }
}

const shouldShowBlock = (block) => {
  if (!isStepBlock(block)) return true
  return isStepHeader(block) || !isStepCollapsed(block.step)
}

const processStepTitle = (step) => {
  const blocks = blocksForStep(step)
  const toolName = blocks
    .map((block) => safeText(block.toolName || block.label || block.moduleName))
    .find(Boolean)
  const operationName = blocks
    .map((block) => safeText(block.operationName))
    .find(Boolean)
  if (toolName && operationName && !toolName.includes(operationName)) {
    return `${toolName} · ${operationName}`
  }
  return toolName || operationName || `处理步骤 ${normalizeStep(step)}`
}

const bubbleStep = computed(() => {
  const components = Array.isArray(props.message.messageComponents)
    ? props.message.messageComponents
    : []
  const stepNumbers = components
    .map((component) => {
      const value = Number(component?.step)
      return Number.isFinite(value) ? Math.trunc(value) : null
    })
    .filter((value) => value !== null)

  if (!stepNumbers.length) {
    return null
  }

  return Math.min(...stepNumbers)
})
</script>

<style scoped lang="less">
.message-box {
  width: fit-content;
  padding: 0.95rem 1.15rem 1.1rem;
  border-radius: 16px;
  margin: 0.2rem 0;
  font-size: 14px;
  line-height: 1.6;
  box-shadow: 0 12px 28px rgba(0, 0, 0, 0.32);
  max-width: 86%;
  position: relative;
  display: flex;
  flex-direction: column;
  gap: 0.6rem;
  border: 1px solid rgba(255, 255, 255, 0.08);
  backdrop-filter: blur(14px);
}

.message-box.sent {
  color: #edf4ff;
  background: linear-gradient(165deg, rgba(24, 34, 54, 0.96), rgba(12, 20, 35, 0.96));
  align-self: flex-end;
  margin-left: auto;
  border-color: rgba(105, 132, 178, 0.34);
  box-shadow: 0 14px 30px rgba(6, 10, 20, 0.42);
  overflow: hidden;
}

.message-box.received {
  color: #e4ebf5;
  background: linear-gradient(165deg, rgba(11, 18, 31, 0.97), rgba(6, 11, 21, 0.96));
  align-self: flex-start;
  margin-right: auto;
  border-color: rgba(66, 94, 131, 0.3);
  text-align: left;
  overflow: hidden;
}

.message-box.sent .message-header {
  color: rgba(222, 232, 247, 0.78);
}

.message-box.received .message-header {
  color: rgba(198, 210, 227, 0.76);
}

.message-header,
.message-body {
  position: relative;
  z-index: 1;
}

.message-header {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  font-size: 0.85rem;
  color: rgba(255, 255, 255, 0.75);
}

.message-header .avatar {
  font-size: 0.9rem;
  line-height: 1;
  width: 22px;
  height: 22px;
  border-radius: 999px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border: 1px solid rgba(255, 255, 255, 0.08);
}

.message-box.sent .message-header .avatar {
  background: rgba(112, 138, 181, 0.18);
  color: #dbe8fb;
}

.message-box.received .message-header .avatar {
  background: rgba(84, 95, 114, 0.22);
  color: #dde6f2;
}

.message-header .role {
  font-weight: 600;
  letter-spacing: 0.2px;
}

.step-badge {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 26px;
  height: 20px;
  padding: 0 6px;
  border-radius: 999px;
  font-size: 0.72rem;
  font-weight: 600;
  color: rgba(231, 238, 247, 0.9);
  background: rgba(57, 74, 104, 0.42);
  border: 1px solid rgba(112, 137, 176, 0.32);
  box-shadow: none;
}

.message-body {
  display: flex;
  flex-direction: column;
  gap: 0.45rem;
  word-break: break-word;
  --accent-message: #7ecbff;
  --accent-agent: #67f0dc;
  --accent-think: #8ea2ff;
  --accent-tool: #7dffb2;
  --accent-system: #ffd36f;
  --accent-error: #ff7f8d;
}

.message-block {
  line-height: 1.6;
  position: relative;
  padding-left: 12px;
  --block-accent: var(--accent-message);
}

.message-block::before {
  content: '';
  position: absolute;
  left: 0;
  top: 0.2rem;
  bottom: 0.2rem;
  width: 3px;
  border-radius: 999px;
  background: var(--block-accent);
  box-shadow: 0 0 10px var(--block-accent);
  opacity: 0.96;
}

.message-block.agent {
  --block-accent: var(--accent-agent);
}

.message-block.think {
  --block-accent: var(--accent-think);
}

.message-block.tool {
  --block-accent: var(--accent-tool);
}

.message-block.file_cards {
  --block-accent: #62d7ff;
}

.message-block.cli_terminal {
  --block-accent: #8ca3bd;
  padding: 0;
  border: 0;
  background: transparent;
  box-shadow: none;
}

.message-block.cli_terminal::before {
  display: none;
}

.message-block.system {
  --block-accent: var(--accent-system);
}

.message-block.error {
  --block-accent: var(--accent-error);
}

.block-label {
  margin-right: 6px;
  font-size: 0.82em;
  color: rgba(214, 223, 235, 0.68);
}

.message-block--step-head::after {
  display: none;
}

.process-node {
  position: absolute;
  z-index: 3;
  top: 0.5em;
  left: -4px;
  width: 17px;
  height: 17px;
  padding: 0;
  border: 1px solid rgba(24, 31, 35, 0.78);
  border-radius: 50%;
  color: var(--command-ink);
  background: rgba(247, 249, 249, 0.96);
  box-shadow: 0 0 0 3px rgba(255, 255, 255, 0.72);
  cursor: pointer;
  transition: transform 0.16s ease, background 0.16s ease;
}

.process-node span {
  position: absolute;
  inset: 4px;
  border-radius: 50%;
  background: currentColor;
}

.process-node:hover,
.process-node:focus-visible {
  transform: scale(1.12);
  outline: none;
}

.process-node.is-collapsed span {
  inset: 5px;
}

.process-step-summary {
  display: inline-flex;
  align-items: center;
  min-height: 24px;
  gap: 8px;
  color: var(--command-ink-soft);
  font-size: 12px;
  font-weight: 650;
  letter-spacing: 0.035em;
}

.process-step-index {
  color: var(--command-ink-faint);
  font-size: 9px;
  font-weight: 700;
  letter-spacing: 0.08em;
}

.message-block--step-collapsed {
  min-height: 24px;
}

.block-content {
  display: block;
  white-space: normal;
}

.file-card-panel {
  display: flex;
  flex-direction: column;
  gap: 0.75rem;
  width: min(620px, 100%);
  min-width: 0;
}

.file-card-summary {
  color: rgba(228, 236, 245, 0.86);
}

.file-card-list {
  display: flex;
  flex-direction: column;
  gap: 0.65rem;
}

.file-card {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 0.75rem;
  padding: 0.78rem 0.85rem;
  border-radius: 14px;
  background: linear-gradient(150deg, rgba(18, 27, 43, 0.94), rgba(9, 15, 26, 0.94));
  border: 1px solid rgba(93, 123, 159, 0.24);
  max-width: 100%;
}

.file-card-main {
  min-width: 0;
}

.file-card-title {
  font-weight: 700;
  color: #eaf2fd;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.file-card-path {
  margin-top: 0.18rem;
  font-size: 0.82rem;
  color: rgba(182, 198, 220, 0.66);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.file-card-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 0.32rem;
  margin-top: 0.28rem;
}

.file-card-pill {
  display: inline-flex;
  align-items: center;
  max-width: 160px;
  padding: 0.08rem 0.42rem;
  border-radius: 999px;
  color: rgba(207, 222, 240, 0.82);
  background: rgba(54, 71, 97, 0.42);
  border: 1px solid rgba(91, 113, 146, 0.2);
  font-size: 0.72rem;
  line-height: 1.45;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.file-card-desc {
  margin: 0.35rem 0 0;
  color: rgba(219, 227, 238, 0.76);
  font-size: 0.9rem;
  line-height: 1.45;
  display: -webkit-box;
  -webkit-line-clamp: 3;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.file-card-actions {
  display: flex;
  align-items: center;
  gap: 0.4rem;
  flex-wrap: wrap;
  justify-content: flex-end;
}

.file-card-actions button {
  border: 1px solid rgba(91, 113, 146, 0.3);
  border-radius: 999px;
  padding: 0.28rem 0.62rem;
  color: #dfe9f7;
  background: rgba(26, 38, 59, 0.9);
  cursor: pointer;
  white-space: nowrap;
  transition: background 0.18s ease, border-color 0.18s ease;
}

.file-card-actions button:not(:disabled):hover {
  background: rgba(38, 53, 78, 0.96);
  border-color: rgba(112, 137, 176, 0.42);
}

.file-card-actions button:disabled {
  cursor: not-allowed;
  opacity: 0.45;
}

.segment-text {
  white-space: pre-wrap;
}

.message-sticker {
  display: inline-block;
  width: 72px;
  height: 72px;
  margin: 0 0.38rem 0.2rem 0;
  border-radius: 10px;
  object-fit: contain;
  vertical-align: text-bottom;
  pointer-events: none;
}

.block-details {
  margin-top: 0.4rem;
  padding: 0.4rem 0.6rem;
  border-radius: 8px;
  background: rgba(5, 10, 18, 0.5);
  border: 1px solid rgba(89, 107, 138, 0.18);
  color: rgba(225, 232, 241, 0.84);
  font-size: 0.85em;
}

.block-details summary {
  cursor: pointer;
  font-weight: 600;
  color: rgba(220, 228, 240, 0.86);
}

.block-detail-content {
  margin-top: 0.4rem;
  white-space: normal;
}

.block-detail-history {
  margin: 0.4rem 0 0;
  padding-left: 1.1rem;
}

.block-detail-history li {
  margin: 0.2rem 0;
}

.message-image {
  max-width: min(360px, 100%);
  border-radius: 12px;
  box-shadow: 0 10px 18px rgba(0, 0, 0, 0.42);
}

@media (max-width: 768px) {
  .message-box {
    max-width: 100%;
    padding: 0.85rem 0.95rem 1rem;
  }

  .message-sticker {
    width: 56px;
    height: 56px;
  }

  .file-card-panel {
    min-width: 0;
  }

  .file-card {
    grid-template-columns: 1fr;
  }

  .file-card-actions {
    justify-content: flex-start;
  }
}

@import "../styles/command/components/chat-message.less";
</style>
