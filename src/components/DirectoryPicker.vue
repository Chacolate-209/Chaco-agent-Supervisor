<template>
  <Teleport to="body">
  <div v-if="open" class="dir-picker-backdrop" @click.self="close">
    <section class="dir-picker">
      <header>
        <div>
          <h3>选择目录</h3>
          <p>只选文件夹；取消则继续使用系统分配的目录。</p>
        </div>
        <button class="ghost" type="button" @click="close">关闭</button>
      </header>
      <div class="dir-path">
        <button class="ghost" type="button" :disabled="!parent" @click="go(parent)">上一级</button>
        <input v-model="draftPath" type="text" @keydown.enter="go(draftPath)" />
        <button class="ghost" type="button" @click="go(draftPath)">前往</button>
      </div>
      <div v-if="error" class="dir-error">{{ error }}</div>
      <div class="dir-list">
        <div v-if="loading" class="dir-empty">加载中…</div>
        <div v-else-if="!directories.length" class="dir-empty">这里没有子文件夹</div>
        <button
          v-for="item in directories"
          :key="item.path"
          class="dir-item"
          type="button"
          @click="go(item.path)"
        >
          {{ item.name }}
        </button>
      </div>
      <footer>
        <span class="dir-current">{{ path || '未选择' }}</span>
        <div>
          <button class="ghost" type="button" @click="useDefault">恢复系统分配</button>
          <button class="primary" type="button" :disabled="!path" @click="confirm">使用此目录</button>
        </div>
      </footer>
    </section>
  </div>
  </Teleport>
</template>

<script setup>
import { ref, watch } from 'vue'
import api from '@/api/index'

const props = defineProps({
  open: { type: Boolean, default: false },
  initial: { type: String, default: '' }
})
const emit = defineEmits(['update:open', 'select'])

const path = ref('')
const parent = ref('')
const draftPath = ref('')
const directories = ref([])
const loading = ref(false)
const error = ref('')

const close = () => emit('update:open', false)

const go = async (target) => {
  loading.value = true
  error.value = ''
  try {
    const data = await api.get('/system/directories', { params: target ? { path: target } : {} })
    if (!data?.success) throw new Error(data?.error || '读取失败')
    path.value = data.path || ''
    parent.value = data.parent || ''
    draftPath.value = path.value
    directories.value = Array.isArray(data.directories) ? data.directories : []
  } catch (err) {
    error.value = err?.response?.data?.error || err?.message || '读取失败'
    directories.value = []
  } finally {
    loading.value = false
  }
}

const confirm = () => {
  if (!path.value) return
  emit('select', path.value)
  close()
}

const useDefault = () => {
  emit('select', '')
  close()
}

watch(() => props.open, (value) => {
  if (value) go(props.initial || '')
}, { immediate: true })
</script>

<style scoped>
.dir-picker-backdrop {
  position: fixed;
  inset: 0;
  z-index: 4000;
  display: grid;
  place-items: center;
  background: rgba(15, 23, 42, .45);
}

.dir-picker {
  width: min(640px, 92vw);
  max-height: 78vh;
  display: flex;
  flex-direction: column;
  border-radius: 14px;
  border: 1px solid rgba(var(--command-gold-rgb), .35);
  background: #fbfcfc;
  box-shadow: 0 24px 60px rgba(15, 23, 42, .25);
  overflow: hidden;
}

.dir-picker header,
.dir-picker footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 12px 16px;
  border-bottom: 1px solid rgba(148, 163, 184, .25);
}

.dir-picker footer {
  border-top: 1px solid rgba(148, 163, 184, .25);
  border-bottom: none;
}

.dir-picker h3 {
  margin: 0;
  font-size: 15px;
  color: var(--command-ink);
}

.dir-picker p {
  margin: 2px 0 0;
  font-size: 12px;
  color: var(--command-ink-soft);
}

.dir-path {
  display: grid;
  grid-template-columns: auto 1fr auto;
  gap: 8px;
  padding: 10px 16px;
}

.dir-path input {
  border: 1px solid rgba(148, 163, 184, .4);
  border-radius: 8px;
  padding: 6px 10px;
  font-size: 12px;
}

.dir-list {
  flex: 1;
  min-height: 180px;
  overflow: auto;
  padding: 4px 10px 10px;
}

.dir-item {
  display: block;
  width: 100%;
  text-align: left;
  padding: 7px 10px;
  border: none;
  border-radius: 8px;
  background: transparent;
  color: var(--command-ink);
  font-size: 13px;
  cursor: pointer;
}

.dir-item:hover {
  background: rgba(var(--command-blue-rgb), .1);
}

.dir-empty,
.dir-error {
  padding: 12px;
  font-size: 12px;
  color: var(--command-ink-soft);
}

.dir-error {
  color: #b45309;
}

.dir-current {
  font-size: 12px;
  color: var(--command-ink-soft);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 45%;
}

.dir-picker footer div {
  display: flex;
  gap: 8px;
}
</style>
