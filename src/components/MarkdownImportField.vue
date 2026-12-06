<template>
  <div
    class="md-import"
    :class="{ dragging }"
    @dragenter.prevent="onDragEnter"
    @dragover.prevent="onDragOver"
    @dragleave.prevent="onDragLeave"
    @drop.prevent="onDrop"
  >
    <div class="md-import-head">
      <span>{{ label }}</span>
      <div class="md-import-actions">
        <button class="text-button" type="button" @click="pick">导入 Markdown</button>
        <button v-if="modelValue" class="text-button" type="button" @click="clear">清空</button>
      </div>
    </div>
    <textarea
      :value="modelValue"
      class="field area"
      :rows="rows"
      :placeholder="placeholder"
      @input="$emit('update:modelValue', $event.target.value)"
    />
    <input
      ref="fileRef"
      class="hidden-file"
      type="file"
      :accept="accept"
      @change="onFileChange"
    />
    <small v-if="fileName" class="hint">已导入 {{ fileName }}。可继续编辑，保存后会写入工作目录「任务说明.md」。</small>
    <small v-else class="hint">{{ hint }}</small>
  </div>
</template>

<script setup>
import { ref } from 'vue'
import { message } from 'ant-design-vue'
import {
  MARKDOWN_ACCEPT,
  headingFromMarkdown,
  markdownFileFromDrop,
  pickMarkdownFromDesktop,
  readMarkdownFile
} from '@/utils/markdownImport'

defineProps({
  modelValue: { type: String, default: '' },
  fileName: { type: String, default: '' },
  label: { type: String, default: '任务说明' },
  placeholder: {
    type: String,
    default: '描述这个智能体要长期做什么、边界和交付。可直接写，或导入一份 .md'
  },
  hint: {
    type: String,
    default: '可拖入 .md，或点击导入。第一行一级标题会填到名称（若为空）。'
  },
  rows: { type: Number, default: 8 }
})

const emit = defineEmits(['update:modelValue', 'update:fileName', 'imported'])

const accept = MARKDOWN_ACCEPT
const fileRef = ref(null)
const dragging = ref(false)
let dragDepth = 0

const applyImported = (payload) => {
  const text = String(payload?.text || '')
  const name = String(payload?.name || '')
  emit('update:modelValue', text)
  emit('update:fileName', name)
  emit('imported', { text, name, heading: headingFromMarkdown(text) })
}

const pick = async () => {
  try {
    const desktop = await pickMarkdownFromDesktop()
    if (desktop?.cancelled) return
    if (desktop?.text != null) {
      applyImported(desktop)
      return
    }
  } catch (err) {
    message.error(err?.message || '读取 Markdown 失败')
    return
  }
  fileRef.value?.click()
}

const onFileChange = async (event) => {
  const file = event?.target?.files?.[0]
  if (event?.target) event.target.value = ''
  if (!file) return
  try {
    applyImported(await readMarkdownFile(file))
  } catch (err) {
    message.error(err?.message || '读取 Markdown 失败')
  }
}

const onDragEnter = () => {
  dragDepth += 1
  dragging.value = true
}

const onDragOver = (event) => {
  if (event?.dataTransfer) event.dataTransfer.dropEffect = 'copy'
  dragging.value = true
}

const onDragLeave = () => {
  dragDepth = Math.max(0, dragDepth - 1)
  if (!dragDepth) dragging.value = false
}

const onDrop = async (event) => {
  dragDepth = 0
  dragging.value = false
  const file = markdownFileFromDrop(event)
  if (!file) {
    message.error('请拖入 .md / .markdown / .txt 文件')
    return
  }
  try {
    applyImported(await readMarkdownFile(file))
  } catch (err) {
    message.error(err?.message || '读取 Markdown 失败')
  }
}

const clear = () => {
  emit('update:modelValue', '')
  emit('update:fileName', '')
}
</script>

<style scoped>
.md-import {
  display: grid;
  gap: 8px;
  width: 100%;
  border: 1px dashed transparent;
  border-radius: 14px;
  padding: 2px;
}
.md-import.dragging {
  border-color: rgba(80, 170, 255, 0.7);
  background: rgba(47, 127, 212, 0.12);
}
.md-import-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  color: rgba(198, 216, 239, 0.78);
  font-size: 12px;
}
.md-import-actions {
  display: flex;
  gap: 10px;
  align-items: center;
}
.hidden-file {
  display: none;
}
.field {
  width: 100%;
  border-radius: 12px;
  border: 1px solid rgba(147, 189, 238, 0.22);
  background: rgba(5, 14, 28, 0.9);
  color: #edf6ff;
  padding: 10px 12px;
  box-sizing: border-box;
}
.area {
  resize: vertical;
  min-height: 160px;
  font-family: inherit;
}
.text-button {
  border: none;
  background: transparent;
  color: #8ec5ff;
  padding: 0;
  cursor: pointer;
  font-weight: 700;
}
.hint {
  color: rgba(198, 216, 239, 0.62);
}
</style>
