export const MARKDOWN_ACCEPT = '.md,.markdown,.txt,text/markdown,text/plain'
export const MARKDOWN_FILTERS = [{ name: 'Markdown', extensions: ['md', 'markdown', 'txt'] }]
export const MAX_MARKDOWN_CHARS = 200000

export function headingFromMarkdown(text) {
  const match = String(text || '').match(/^#\s+(.+)$/m)
  return String(match?.[1] || '').trim()
}

export function isMarkdownFileName(name) {
  return /\.(md|markdown|txt)$/i.test(String(name || ''))
}

export function normalizeImportedMarkdown(text) {
  let raw = String(text || '').replace(/^\uFEFF/, '')
  if (raw.length > MAX_MARKDOWN_CHARS) {
    throw new Error(`Markdown 过长（上限 ${MAX_MARKDOWN_CHARS} 字）`)
  }
  return raw
}

export async function pickMarkdownFromDesktop() {
  const dialog = typeof window !== 'undefined' ? window.electronAPI?.dialog : null
  const fsApi = typeof window !== 'undefined' ? window.electronAPI?.fs : null
  if (!dialog?.selectFile || !fsApi?.readTextFile) return null
  const selected = await dialog.selectFile({
    title: '导入 Markdown 任务说明',
    buttonLabel: '导入',
    filters: MARKDOWN_FILTERS
  })
  if (!selected) return { cancelled: true }
  const result = await fsApi.readTextFile(selected)
  if (!result?.ok) {
    throw new Error(result?.error || '读取 Markdown 失败')
  }
  return {
    text: normalizeImportedMarkdown(result.text),
    name: result.name || String(selected).split(/[/\\]/).pop() || ''
  }
}

export async function readMarkdownFile(file) {
  if (!file) return null
  const name = String(file.name || '')
  if (name && !isMarkdownFileName(name)) {
    throw new Error('请选择 .md / .markdown / .txt 文件')
  }
  const text = await file.text()
  return { text: normalizeImportedMarkdown(text), name }
}

export function markdownFileFromDrop(event) {
  const files = Array.from(event?.dataTransfer?.files || [])
  return files.find((file) => isMarkdownFileName(file.name)) || files[0] || null
}
