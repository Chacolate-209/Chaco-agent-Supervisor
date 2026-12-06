<template>
  <div class="bili-auth-view">
    <header class="auth-hero">
      <div>
        <button type="button" class="back" @click="goChannel">← 返回 B站通道</button>
        <h1>B站登录与导入</h1>
        <p>扫码或粘贴 Cookie 后，可导入历史 / 收藏夹视频到统一资料仓库。</p>
      </div>
      <div class="status-chip" :class="loggedIn ? 'ok' : 'off'">
        {{ loggedIn ? `已登录 ${userName || ''}` : '未登录' }}
      </div>
    </header>

    <section class="grid">
      <article class="card">
        <h2>① 登录</h2>
        <div class="qr-box">
          <img v-if="qrUrl" :src="qrUrl" alt="B站登录二维码" />
          <div v-else class="qr-placeholder">点击生成二维码</div>
        </div>
        <p class="hint">{{ sessionMessage }}</p>
        <div class="actions">
          <a-button type="primary" :loading="qrLoading" @click="startQr">生成/刷新二维码</a-button>
          <a-button @click="pollQr">刷新状态</a-button>
          <a-button v-if="loggedIn" danger @click="logout">退出登录</a-button>
        </div>
        <label class="field">
          <span>或粘贴浏览器 Cookie</span>
          <textarea v-model="cookieText" rows="3" placeholder="SESSDATA=...; bili_jct=...; DedeUserID=...; buvid3=..." />
        </label>
        <a-button :loading="cookieLoading" @click="saveCookie">保存 Cookie</a-button>
      </article>

      <article class="card">
        <h2>② 历史记录</h2>
        <div class="actions">
          <a-button :disabled="!loggedIn" :loading="historyLoading" @click="loadHistory">拉取历史</a-button>
          <a-button :disabled="!selectedHistory.length" type="primary" @click="importHistory">
            收入仓库 ({{ selectedHistory.length }})
          </a-button>
        </div>
        <div class="list">
          <label v-for="item in historyItems" :key="item.item_id" class="row">
            <input v-model="selectedHistory" type="checkbox" :value="item.item_id" />
            <span class="title">{{ item.title }}</span>
          </label>
          <div v-if="!historyItems.length" class="empty">登录后拉取历史</div>
        </div>
      </article>

      <article class="card wide">
        <h2>③ 收藏夹</h2>
        <div class="actions">
          <a-button :disabled="!loggedIn" :loading="folderLoading" @click="loadFolders">拉取收藏夹</a-button>
          <select v-model="activeFolder" @change="loadFolderVideos">
            <option value="">选择收藏夹</option>
            <option v-for="f in folders" :key="f.media_id" :value="String(f.media_id)">
              {{ f.title }} ({{ f.media_count || 0 }})
            </option>
          </select>
          <a-button :disabled="!selectedFavs.length" type="primary" @click="importFavs">
            收入仓库 ({{ selectedFavs.length }})
          </a-button>
        </div>
        <div class="list fav-grid">
          <label v-for="item in favItems" :key="item.item_id" class="row">
            <input v-model="selectedFavs" type="checkbox" :value="item.item_id" />
            <img v-if="item.extra?.pic" :src="item.extra.pic" class="thumb" alt="" />
            <span class="title">{{ item.title }}</span>
          </label>
          <div v-if="!favItems.length" class="empty">选择收藏夹后显示视频</div>
        </div>
      </article>
    </section>
  </div>
</template>

<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { message } from 'ant-design-vue'
import { runSourceHubAction } from '@/api/sourceHub'

const router = useRouter()
const PLUGIN = 'bilibili'

const loggedIn = ref(false)
const userName = ref('')
const sessionMessage = ref('未开始')
const qrUrl = ref('')
const qrLoading = ref(false)
const cookieLoading = ref(false)
const cookieText = ref('')
let pollTimer = null

const historyLoading = ref(false)
const historyItems = ref([])
const selectedHistory = ref([])

const folderLoading = ref(false)
const folders = ref([])
const activeFolder = ref('')
const favItems = ref([])
const selectedFavs = ref([])

const goChannel = () => {
  router.push({ name: 'source-hub-bilibili' })
}

const unwrap = (res) => res?.result || res || {}

const refreshStatus = async () => {
  try {
    const res = await runSourceHubAction(PLUGIN, 'auth_status', {})
    const body = unwrap(res)
    const data = body.data || body
    loggedIn.value = Boolean(data.logged_in)
    userName.value = data.user?.name || data.user?.uname || ''
    const session = data.session || {}
    sessionMessage.value = session.message || (loggedIn.value ? '已登录' : '未登录')
    if (session.qr_path || data.qr_path) {
      qrUrl.value = `/api/source-hub/plugins/bilibili/qrcode.png?t=${Date.now()}`
    }
  } catch (err) {
    sessionMessage.value = err?.response?.data?.error || err?.message || '状态读取失败'
  }
}

const startQr = async () => {
  qrLoading.value = true
  try {
    await runSourceHubAction(PLUGIN, 'auth_qr_start', {})
    qrUrl.value = `/api/source-hub/plugins/bilibili/qrcode.png?t=${Date.now()}`
    sessionMessage.value = '等待扫码…'
    startPolling()
  } catch (err) {
    message.error(err?.response?.data?.error || err?.message || '启动扫码失败')
  } finally {
    qrLoading.value = false
  }
}

const pollQr = async () => {
  try {
    const res = await runSourceHubAction(PLUGIN, 'auth_qr_poll', {})
    const body = unwrap(res)
    const data = body.data || body
    sessionMessage.value = data.message || data.state || ''
    if (data.state === 'done') {
      stopPolling()
      await refreshStatus()
      message.success('登录成功')
    } else if (data.state === 'timeout' || data.state === 'error') {
      stopPolling()
      message.warning(data.error || data.message || '扫码结束')
    } else {
      qrUrl.value = `/api/source-hub/plugins/bilibili/qrcode.png?t=${Date.now()}`
    }
  } catch (err) {
    message.error(err?.message || '轮询失败')
  }
}

const startPolling = () => {
  stopPolling()
  pollTimer = setInterval(pollQr, 2000)
}

const stopPolling = () => {
  if (pollTimer) {
    clearInterval(pollTimer)
    pollTimer = null
  }
}

const saveCookie = async () => {
  if (!cookieText.value.trim()) {
    message.warning('请粘贴 Cookie')
    return
  }
  cookieLoading.value = true
  try {
    await runSourceHubAction(PLUGIN, 'auth_set_cookie', { cookie: cookieText.value })
    message.success('Cookie 已保存')
    await refreshStatus()
  } catch (err) {
    message.error(err?.response?.data?.error || err?.message || '保存失败')
  } finally {
    cookieLoading.value = false
  }
}

const logout = async () => {
  await runSourceHubAction(PLUGIN, 'auth_logout', {})
  message.success('已退出')
  await refreshStatus()
}

const loadHistory = async () => {
  historyLoading.value = true
  try {
    const res = await runSourceHubAction(PLUGIN, 'list_history', { max_pages: 2 })
    const body = unwrap(res)
    historyItems.value = body.items || body.data?.items || []
    selectedHistory.value = []
    if (body.error) message.warning(body.error)
  } catch (err) {
    message.error(err?.message || '拉取历史失败')
  } finally {
    historyLoading.value = false
  }
}

const importHistory = async () => {
  const items = historyItems.value.filter((i) => selectedHistory.value.includes(i.item_id))
  await runSourceHubAction(PLUGIN, 'save_videos', { items, status: 'saved' })
  message.success(`已收入 ${items.length} 条历史`)
}

const loadFolders = async () => {
  folderLoading.value = true
  try {
    const res = await runSourceHubAction(PLUGIN, 'list_favorite_folders', {})
    const body = unwrap(res)
    const data = body.data || body
    folders.value = data.folders || []
    if (data.error) message.warning(data.error)
  } catch (err) {
    message.error(err?.message || '拉取收藏夹失败')
  } finally {
    folderLoading.value = false
  }
}

const loadFolderVideos = async () => {
  if (!activeFolder.value) return
  try {
    const res = await runSourceHubAction(PLUGIN, 'list_favorite_videos', {
      media_id: Number(activeFolder.value),
      max_pages: 3
    })
    const body = unwrap(res)
    favItems.value = body.items || body.data?.items || []
    selectedFavs.value = []
  } catch (err) {
    message.error(err?.message || '拉取夹内视频失败')
  }
}

const importFavs = async () => {
  const items = favItems.value.filter((i) => selectedFavs.value.includes(i.item_id))
  await runSourceHubAction(PLUGIN, 'save_videos', { items, status: 'saved' })
  message.success(`已收入 ${items.length} 条收藏`)
}

onMounted(refreshStatus)
onUnmounted(stopPolling)
</script>

<style scoped>
.bili-auth-view {
  padding: 20px 24px 40px;
  color: rgba(245, 249, 255, 0.92);
  max-width: 1200px;
  margin: 0 auto;
  box-sizing: border-box;
}
.auth-hero {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 16px;
}
.auth-hero h1 { margin: 8px 0; font-size: 26px; }
.auth-hero p { margin: 0; color: rgba(245, 249, 255, 0.65); }
.back {
  border: 1px solid rgba(255, 140, 180, 0.3);
  background: rgba(255,255,255,0.04);
  color: inherit;
  border-radius: 8px;
  padding: 4px 10px;
  cursor: pointer;
}
.status-chip {
  align-self: flex-start;
  padding: 6px 12px;
  border-radius: 999px;
  font-size: 12px;
  border: 1px solid rgba(255,255,255,0.15);
}
.status-chip.ok { color: #b8f0c8; border-color: rgba(120,220,150,0.35); }
.status-chip.off { color: rgba(255,255,255,0.55); }

.grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px;
}
.card {
  border: 1px solid rgba(255, 140, 180, 0.18);
  border-radius: 14px;
  padding: 14px;
  background: rgba(16, 12, 22, 0.9);
}
.card.wide { grid-column: 1 / -1; }
.card h2 { margin: 0 0 12px; font-size: 16px; }
.qr-box {
  width: 220px;
  height: 220px;
  border-radius: 12px;
  border: 1px dashed rgba(255,140,180,0.35);
  display: flex;
  align-items: center;
  justify-content: center;
  overflow: hidden;
  background: #fff;
  margin-bottom: 10px;
}
.qr-box img { width: 100%; height: 100%; object-fit: contain; }
.qr-placeholder { color: #666; font-size: 13px; padding: 12px; text-align: center; }
.hint { font-size: 12px; color: rgba(255,255,255,0.55); }
.actions { display: flex; flex-wrap: wrap; gap: 8px; margin: 10px 0; align-items: center; }
.field { display: flex; flex-direction: column; gap: 6px; margin: 10px 0; font-size: 12px; }
.field textarea {
  border-radius: 8px;
  border: 1px solid #444;
  background: #111;
  color: #eee;
  padding: 8px;
}
.list { max-height: 280px; overflow: auto; display: flex; flex-direction: column; gap: 6px; }
.fav-grid { max-height: 360px; }
.row {
  display: flex;
  gap: 8px;
  align-items: center;
  font-size: 13px;
  padding: 6px 4px;
  border-bottom: 1px solid rgba(255,255,255,0.06);
}
.title { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.thumb { width: 64px; height: 40px; object-fit: cover; border-radius: 6px; }
.empty { color: rgba(255,255,255,0.4); padding: 16px 0; font-size: 13px; }
@media (max-width: 800px) {
  .grid { grid-template-columns: 1fr; }
  .card.wide { grid-column: auto; }
}
</style>
