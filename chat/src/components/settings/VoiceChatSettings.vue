<template>
  <section class="voice-settings" aria-labelledby="voice-title">
    <h2 id="voice-title">语音对话插件</h2>
    <p>在 NVIDIA GPU 上处理语音。聊天文字保存在「主页会话」。</p>
    <p role="status">{{ statusText }}</p>
    <p v-if="status?.gpu_name">{{ status.gpu_name }} · {{ (status.gpu_free_mib / 1024).toFixed(1) }} GB 空闲显存</p>
    <progress v-if="status?.installing" :value="status.downloaded_bytes" :max="status.download_bytes" />
    <p v-if="error || status?.error" role="alert">{{ error || status.error }}</p>
    <div v-if="status?.installed" class="voice-switches">
      <label v-for="item in switches" :key="item.key">
        <input type="checkbox" :checked="status[item.key]" :disabled="busy ||
          (item.key === 'enabled' ? (!status.enabled && Boolean(status.gpu_reason)) : !status.enabled)"
          @change="update(item.key, $event.target.checked)" />
        {{ item.label }}
      </label>
      <button type="button" :disabled="busy" @click="uninstall">卸载插件和模型</button>
    </div>
    <button v-else-if="status?.gpu_available && !status.installing" type="button" :disabled="busy || Boolean(status.gpu_reason)" @click="call('/install', 'POST')">
      下载 GPU 语音插件（约 {{ (status.download_bytes / 1e9).toFixed(1) }} GB）
    </button>
    <button v-if="!status?.installing" type="button" :disabled="busy" @click="call('/settings?refresh=1')">重新检测显卡</button>
    <button v-if="status?.legacy_installed && !status.installed && !status.installing" type="button" :disabled="busy" @click="uninstall">
      清理旧语音包和下载缓存
    </button>
  </section>
</template>

<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue'

const status = ref(null)
const busy = ref(false)
const error = ref('')
const switches = [
  { key: 'enabled', label: '启用插件' },
  { key: 'input_enabled', label: '语音输入' },
  { key: 'auto_read', label: '自动朗读面板发起的回复' }
]
let timer
let active = true

const statusText = computed(() => {
  const value = status.value
  if (!value) return '正在读取插件状态…'
  if (!value.supported) return '当前运行环境暂不支持。请使用 Windows x64 版 Chaco 桌面应用。'
  if (value.installing) return '正在下载语音包并验证 CUDA…'
  if (value.gpu_reason) return value.gpu_reason
  if (!value.installed) return '尚未安装'
  if (!value.gpu_verified) return '显卡或驱动已变更，启用时将重新验证。'
  return value.enabled ? '已启用 · NVIDIA CUDA' : '已安装 · 已关闭'
})

async function call(path, method = 'GET', changes) {
  if (busy.value || !active) return
  busy.value = true
  error.value = ''
  try {
    const response = await fetch(`/api/voice-chat${path}`, {
      method,
      ...(changes ? { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(changes) } : {})
    })
    const body = await response.json().catch(() => ({}))
    if (!response.ok) throw new Error(body.error || '语音插件设置暂不可用')
    status.value = body
  } catch (failure) {
    error.value = failure.message
  } finally {
    busy.value = false
    if (active && status.value?.installing) timer = window.setTimeout(() => call('/settings'), 1200)
  }
}

function update(key, value) {
  void call('/settings', 'POST', { [key]: value })
}

function uninstall() {
  if (window.confirm('卸载语音插件和模型？下次使用时需重新下载。')) void call('/install', 'DELETE')
}

onMounted(() => call('/settings'))
onUnmounted(() => {
  active = false
  window.clearTimeout(timer)
})
</script>

<style scoped>
.voice-settings { display: grid; gap: 10px; }
h2, p { margin: 0; }
.voice-switches { display: grid; gap: 10px; justify-items: start; }
label { display: flex; align-items: center; gap: 8px; }
button { justify-self: start; padding: 7px 12px; cursor: pointer; }
progress { width: min(100%, 350px); }
</style>
