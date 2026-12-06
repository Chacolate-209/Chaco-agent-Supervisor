const ANSI_RE = /\u001b\[[0-?]*[ -/]*[@-~]/g

const REPORT_LABELS = {
  completion_status: '状态',
  task_summary: '结果',
  summary: '结果',
  actions_taken: '执行',
  actions: '执行',
  outputs: '产出',
  deliverables: '交付',
  files_changed: '修改文件',
  files_created: '新建文件',
  commands_and_validation: '验证',
  commands: '验证',
  risks_or_unresolved_issues: '未解决',
  blockers: '阻塞',
  recommended_next_steps: '下一步'
}

const SKIP_KEYS = new Set([
  'usage', 'usage_metadata', 'token_usage', 'cost_usd', 'duration_ms',
  'session_id', 'sessionid', 'request_id', 'uuid', 'id', 'model',
  'permission_denials', 'num_turns', 'is_error', 'subtype', 'type', 'event', 'status'
])

const PROTOCOL_KEYS = new Set([
  ...SKIP_KEYS,
  ...Object.keys(REPORT_LABELS),
  'final_text', 'output_text', 'structured_output', 'result', 'answer', 'response',
  'message', 'content', 'delta', 'text', 'error', 'item', 'data', 'payload', 'output',
  'role', 'timestamp', 'created_at', 'updated_at', 'tool_name', 'name'
])

const NESTED_ENVELOPE_KEYS = ['item', 'part', 'data', 'payload', 'output']
const CONTENT_KEYS = new Set([
  ...Object.keys(REPORT_LABELS),
  'final_text', 'output_text', 'structured_output', 'result', 'answer', 'response',
  'message', 'content', 'delta', 'text', 'error', ...NESTED_ENVELOPE_KEYS
])

const CLI_EVENT_TYPES = new Set([
  'thread.started', 'turn.started', 'turn.completed', 'turn.failed',
  'item.started', 'item.updated', 'item.completed',
  'system', 'assistant', 'user', 'result', 'error',
  'step_start', 'step_finish', 'tool_use', 'tool_call', 'tool_result',
  'session', 'status', 'thinking', 'text', 'final', 'init', 'message',
  'rate_limit_event', 'hook_started', 'hook_progress', 'hook_response', 'prompt_suggestion'
])

const clean = (value) => String(value ?? '').replace(ANSI_RE, '').trim()

const renderList = (value) => {
  const rows = Array.isArray(value) ? value : [value]
  return rows
    .map((item) => {
      if (typeof item === 'string' || typeof item === 'number') return clean(item)
      return extractReadableText(item)
    })
    .filter(Boolean)
    .map((item) => `- ${item}`)
    .join('\n')
}

const renderReport = (value) => {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return ''
  const sections = []
  for (const [key, label] of Object.entries(REPORT_LABELS)) {
    if (!(key in value)) continue
    const field = value[key]
    const content = Array.isArray(field) ? renderList(field) : clean(field)
    if (!content) continue
    sections.push(Array.isArray(field) ? `${label}\n${content}` : `${label}：${content}`)
  }
  return sections.join('\n\n')
}

const renderContentBlocks = (blocks) => {
  if (!Array.isArray(blocks)) return ''
  const rows = []
  for (const block of blocks) {
    if (typeof block === 'string') {
      if (clean(block)) rows.push(clean(block))
      continue
    }
    if (!block || typeof block !== 'object') continue
    const type = clean(block.type).toLowerCase()
    if (type === 'text' || type === 'output_text' || type === 'input_text') {
      const text = clean(block.text || block.content || block.value)
      if (text) rows.push(text)
    } else if (type.includes('tool')) {
      const name = clean(block.name || block.tool_name)
      if (name) rows.push(`调用工具：${name}`)
    } else {
      const text = extractReadableText(block)
      if (text) rows.push(text)
    }
  }
  return rows.join('\n')
}

function extractReadableText(value, depth = 0) {
  if (depth > 5 || value === null || value === undefined) return ''
  if (typeof value === 'string' || typeof value === 'number') return clean(value)
  if (Array.isArray(value)) return renderContentBlocks(value) || renderList(value)
  if (typeof value !== 'object') return ''

  const report = renderReport(value)
  if (report) return report

  if (value.structured_output && typeof value.structured_output === 'object') {
    const text = extractReadableText(value.structured_output, depth + 1)
    if (text) return text
  }
  for (const key of ['final_text', 'output_text', 'result', 'answer', 'response']) {
    if (!(key in value)) continue
    const text = extractReadableText(value[key], depth + 1)
    if (text) return text
  }
  if (value.message) {
    const text = typeof value.message === 'object'
      ? extractReadableText(value.message.content ?? value.message, depth + 1)
      : clean(value.message)
    if (text) return text
  }
  if (value.content !== undefined) {
    const text = extractReadableText(value.content, depth + 1)
    if (text) return text
  }
  if (value.delta !== undefined) {
    const text = extractReadableText(value.delta, depth + 1)
    if (text) return text
  }
  if (value.text !== undefined) {
    const text = extractReadableText(value.text, depth + 1)
    if (text) return text
  }
  const eventType = clean(value.type || value.event).toLowerCase()
  const part = value.part && typeof value.part === 'object' ? value.part : null
  if (part) {
    const partTool = clean(part.tool || part.name || '')
    const partTitle = clean(part.state?.title || part.title || '')
    if (partTool) return `调用工具：${partTool}${partTitle ? ` · ${partTitle}` : ''}`
    if (part.text) {
      const text = extractReadableText(part.text, depth + 1)
      if (text) return text
    }
  }
  if (eventType === 'error') {
    const text = extractReadableText(value.error || value.message, depth + 1)
    if (text) return `错误：${text}`
  }
  if (eventType.includes('tool') && clean(value.name || value.tool_name)) {
    return `调用工具：${clean(value.name || value.tool_name)}`
  }
  if (value.error) {
    const text = extractReadableText(value.error, depth + 1)
    if (text) return `错误：${text}`
  }

  // Provider envelopes often place the actual event under item/data/payload.
  // Only traverse these known containers. Walking arbitrary object keys can
  // silently turn a user's legitimate JSON result into a single field.
  for (const key of NESTED_ENVELOPE_KEYS) {
    if (!(key in value)) continue
    const text = extractReadableText(value[key], depth + 1)
    if (text) return text
  }
  return ''
}

const parseJson = (text) => {
  try {
    return JSON.parse(text)
  } catch {
    return undefined
  }
}

const looksLikeCliEnvelope = (value) => {
  if (Array.isArray(value)) return value.some((item) => looksLikeCliEnvelope(item))
  if (!value || typeof value !== 'object') return false
  const eventType = clean(value.type || value.event).toLowerCase()
  if (CLI_EVENT_TYPES.has(eventType)) return true
  if (Object.keys(REPORT_LABELS).some((key) => key in value)) return true
  if ('response' in value && ('stats' in value || 'session_id' in value || 'conversation_id' in value)) return true
  if ('structured_output' in value && ('session_id' in value || 'usage' in value || 'subtype' in value)) return true
  return false
}

const hasUnrecognizedPayload = (value, depth = 0) => {
  if (depth > 5 || value === null || value === undefined) return false
  if (Array.isArray(value)) return value.some((item) => hasUnrecognizedPayload(item, depth + 1))
  if (typeof value !== 'object') return false
  for (const [key, child] of Object.entries(value)) {
    const normalizedKey = String(key).toLowerCase()
    if (!PROTOCOL_KEYS.has(normalizedKey)) return true
    if (CONTENT_KEYS.has(normalizedKey) && hasUnrecognizedPayload(child, depth + 1)) return true
  }
  return false
}

const renderParsedValue = (parsed, raw, options = {}) => {
  // A valid JSON value may be the user's requested deliverable rather than a
  // CLI protocol envelope. Unknown structures must remain lossless.
  if (!looksLikeCliEnvelope(parsed)) return options?.protocolEvent === true ? '' : raw
  const readable = extractReadableText(parsed)
  if (readable) return readable
  // Pure protocol metadata is intentionally hidden in concise mode. If a new
  // provider adds an unknown payload, keep the raw event until we understand it.
  if (options?.protocolEvent === true) return ''
  return hasUnrecognizedPayload(parsed) ? raw : ''
}

export function formatCliTerminalText(value, options = {}) {
  const raw = clean(value)
  if (!raw) return ''
  if (options?.raw === true) return raw

  const whole = parseJson(raw)
  if (whole !== undefined) return renderParsedValue(whole, raw, options)

  const rendered = []
  for (const line of raw.split(/\r?\n/)) {
    const text = clean(line)
    if (!text) continue
    const parsed = parseJson(text)
    if (parsed === undefined) {
      rendered.push(text)
      continue
    }
    const readable = renderParsedValue(parsed, text, options)
    if (readable) rendered.push(readable)
  }
  return rendered.join('\n')
}

