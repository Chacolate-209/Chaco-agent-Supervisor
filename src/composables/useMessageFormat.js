import { ref } from 'vue'

const stickerFilesMap = ref({})
let stickerRegistryLoaded = false
let stickerRegistryPromise = null

function safeText(value) {
  if (value === null || value === undefined) {
    return ''
  }
  return String(value)
}

function escapeHtml(text) {
  return safeText(text)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;')
}

function hashSeed(value) {
  const input = safeText(value)
  let hash = 0
  for (let index = 0; index < input.length; index += 1) {
    hash = ((hash << 5) - hash) + input.charCodeAt(index)
    hash |= 0
  }
  return Math.abs(hash)
}

function pickStableStickerFile(files, seed) {
  if (!Array.isArray(files) || files.length === 0) {
    return ''
  }
  return files[hashSeed(seed) % files.length]
}

function buildStickerSrc(file) {
  const normalizedFile = safeText(file).trim()
  if (!normalizedFile) {
    return ''
  }
  return `/stickers/${normalizedFile}`
}

function pushTextSegments(segments, text, baseKey) {
  const value = safeText(text)
  if (!value) {
    return
  }

  const parts = value.split('\n')
  parts.forEach((part, index) => {
    if (part) {
      segments.push({
        type: 'text',
        key: `${baseKey}-text-${index}`,
        text: part
      })
    }

    if (index < parts.length - 1) {
      segments.push({
        type: 'newline',
        key: `${baseKey}-newline-${index}`
      })
    }
  })
}

function normalizeMarkdownForConversation(value) {
  let text = safeText(value).replace(/\r\n?/g, '\n')

  // Preserve the actual content of fenced/inline code while removing the
  // presentation markers that previously leaked into the conversation UI.
  text = text
    .replace(/^\s*```[^\n]*\n?/gm, '')
    .replace(/^\s*```\s*$/gm, '')
    .replace(/!\[([^\]]*)\]\([^)]+\)/g, '$1')
    .replace(/\[([^\]]+)\]\(([^)]+)\)/g, '$1（$2）')
    .replace(/(\*\*|__)([\s\S]*?)\1/g, '$2')
    .replace(/~~([\s\S]*?)~~/g, '$1')
    .replace(/`([^`\n]+)`/g, '$1')
    .replace(/^\s{0,3}#{1,6}\s+/gm, '')
    .replace(/^\s*>\s?/gm, '')
    .replace(/^\s*[-*+]\s+/gm, '• ')
    .replace(/^\s*(\d+)\.\s+/gm, '$1. ')
    .replace(/(^|[\s（(])([*_])([^*_\n]+)\2(?=$|[\s，。,:：；;）)])/g, '$1$3')
    .replace(/\*\*/g, '')
    .replace(/__/g, '')

  return text.trim()
}

export function getStickerRegistry() {
  return stickerFilesMap
}

export async function loadStickerRegistry() {
  if (stickerRegistryLoaded) {
    return stickerFilesMap.value
  }

  if (stickerRegistryPromise) {
    return stickerRegistryPromise
  }

  stickerRegistryPromise = fetch('/api/charts/stickers/registry')
    .then(async (response) => {
      if (!response.ok) {
        return stickerFilesMap.value
      }

      const data = await response.json()
      const categories = data.categories || data.stickers || {}
      const registry = {}

      Object.entries(categories).forEach(([key, info]) => {
        const files = Array.isArray(info?.files) ? info.files.filter(Boolean) : []
        if (files.length > 0) {
          registry[key] = files
          return
        }

        if (info?.file) {
          registry[key] = [info.file]
        }
      })

      stickerFilesMap.value = registry
      stickerRegistryLoaded = true
      return registry
    })
    .catch((error) => {
      console.warn('[sticker] failed to load registry', error)
      return stickerFilesMap.value
    })
    .finally(() => {
      stickerRegistryPromise = null
    })

  return stickerRegistryPromise
}

export function buildMessageSegments(text, options = {}) {
  const input = options.normalizeMarkdown
    ? normalizeMarkdownForConversation(text)
    : safeText(text)
  if (!input) {
    return []
  }

  const seedBase = safeText(options.seed || input)
  const enableStickers = options.enableStickers === true
  const stickerClass = safeText(options.stickerClass || 'chat-sticker').trim() || 'chat-sticker'
  const segments = []
  if (!enableStickers) {
    const cleaned = input.replace(/\[:(\w+):([^:\]]+):\]|\[:(\w+):\]/g, '')
    pushTextSegments(segments, cleaned, `${seedBase}-plain`)
    return segments
  }

  const stickerPattern = /\[:(\w+):([^:\]]+):\]|\[:(\w+):\]/g
  let lastIndex = 0
  let matchIndex = 0
  let match

  while ((match = stickerPattern.exec(input)) !== null) {
    if (match.index > lastIndex) {
      pushTextSegments(
        segments,
        input.slice(lastIndex, match.index),
        `${seedBase}-segment-${matchIndex}`
      )
    }

    const explicitKey = match[1]
    const explicitFile = match[2]
    const fallbackKey = match[3]
    const stickerKey = explicitKey || fallbackKey

    let stickerFile = explicitFile
    if (!stickerFile && fallbackKey) {
      stickerFile = pickStableStickerFile(
        stickerFilesMap.value[fallbackKey],
        `${seedBase}:${fallbackKey}:${match.index}`
      )
    }

    const stickerSrc = buildStickerSrc(stickerFile)
    if (stickerSrc) {
      segments.push({
        type: 'sticker',
        key: `${seedBase}-sticker-${match.index}-${matchIndex}`,
        src: stickerSrc,
        alt: stickerKey,
        className: stickerClass
      })
    } else {
      pushTextSegments(
        segments,
        match[0],
        `${seedBase}-fallback-${matchIndex}`
      )
    }

    lastIndex = stickerPattern.lastIndex
    matchIndex += 1
  }

  if (lastIndex < input.length) {
    pushTextSegments(
      segments,
      input.slice(lastIndex),
      `${seedBase}-tail`
    )
  }

  return segments
}

export function formatMessageText(text, options = {}) {
  return buildMessageSegments(text, options)
    .map((segment) => {
      if (segment.type === 'text') {
        return escapeHtml(segment.text)
      }
      if (segment.type === 'newline') {
        return '<br>'
      }
      return `<img src="${segment.src}" class="${escapeHtml(segment.className || 'chat-sticker')}" alt="${escapeHtml(segment.alt || '')}" loading="lazy" decoding="async">`
    })
    .join('')
}
