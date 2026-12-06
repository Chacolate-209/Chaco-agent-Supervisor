const text = (value) => (value === null || value === undefined ? '' : String(value))

const INTERNAL_PROGRESS_TYPES = new Set([
  'think',
  'thinking',
  'tool',
  'tool_result',
  'progress',
  'planning'
])

export const isHiddenInternalModuleEvent = (payload = {}) => {
  const eventType = text(payload?.type || 'message').trim().toLowerCase()
  const moduleName = text(
    payload?.module_name || payload?.moduleName || payload?.tool_name || payload?.toolName
  ).trim().toLowerCase()
  return moduleName === 'final_answer' && INTERNAL_PROGRESS_TYPES.has(eventType)
}
