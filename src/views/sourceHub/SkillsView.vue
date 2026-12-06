<template>
  <div class="sk-view">
    <header class="sk-head">
      <div class="row">
        <button type="button" class="tab" :class="{ on: feedMode === 'trending' }" @click="loadTrending">热门</button>
        <button type="button" class="tab" :class="{ on: feedMode === 'new' }" @click="loadNew">最新</button>
        <input
          v-model="manualQuery"
          type="search"
          placeholder="直接关键词搜索（可选）"
          @keyup.enter="runManualSearch"
        />
        <button type="button" class="primary" :disabled="searching" @click="runManualSearch">搜索</button>
        <button type="button" :disabled="searching" @click="refreshFeed">刷新</button>
      </div>
      <div class="hint">
        AI 只根据情景维护关键词（不执行搜索）。面板显示中文；真正请求网站时优先用对应英文词。
        你确认参考词合理后，再点「按参考词搜索」。搜索后会清空对话与面板。
      </div>
    </header>

    <div class="layout">
      <div class="left">
        <section class="col grow">
          <div class="col-h">
            推荐结果 <span>{{ results.length }}</span>
          </div>
          <div v-if="searching" class="empty">正在向 Skills 网站搜索…</div>
          <div v-else-if="!results.length" class="empty">可先看热门/最新，或在右侧确认参考词后再搜索</div>
          <div v-else class="card-scroll">
            <article v-for="item in results" :key="item.item_id" class="card">
              <a class="title" :href="item.url || '#'" target="_blank" rel="noreferrer">{{ item.title }}</a>
              <div class="meta">
                <span class="pill">{{ item.extra?.provider || item.source || 'skills' }}</span>
                <span v-if="item.extra?.installs">⬇ {{ formatNum(item.extra.installs) }}</span>
                <span v-if="item.extra?.stars">★ {{ formatNum(item.extra.stars) }}</span>
              </div>
              <p>{{ item.summary || '无描述' }}</p>
              <div class="acts">
                <button type="button" @click="save(item)">收录</button>
                <button type="button" @click="copyInstall(item)">复制安装命令</button>
              </div>
            </article>
          </div>
        </section>

        <section class="col saved">
          <div class="col-h">
            已收录 <span>{{ saved.length }}</span>
          </div>
          <div v-if="!saved.length" class="empty compact">暂无</div>
          <div v-else class="card-scroll">
            <article v-for="item in saved" :key="item.item_id" class="card">
              <a class="title" :href="item.url || '#'" target="_blank" rel="noreferrer">{{ item.title }}</a>
              <div class="meta">
                <span class="pill">{{ item.status || 'saved' }}</span>
                <span>{{ item.extra?.provider || item.source }}</span>
              </div>
              <div class="acts">
                <button type="button" @click="copyInstall(item)">复制安装命令</button>
                <button type="button" class="danger" @click="remove(item)">移除</button>
              </div>
            </article>
          </div>
        </section>
      </div>

      <aside class="right">
        <section class="col refs-panel">
          <div class="col-h">计划关键词（中文显示）</div>
          <p class="refs-hint">
            每轮 AI 会<strong>整表替换</strong>这里的列表（可增删改已有词）。网站搜索时用对应英文词。
          </p>
          <div v-if="!panelLabelsZh.length" class="empty compact">尚无关键词 · 先在下方描述情景</div>
          <div v-else class="ref-chips">
            <span v-for="(term, idx) in panelLabelsZh" :key="`${term}-${idx}`" class="ref-chip">{{ term }}</span>
          </div>
          <div v-if="searchQueries.length" class="en-line">搜索将用：{{ searchQueries.join(' · ') }}</div>
          <button
            type="button"
            class="primary block"
            :disabled="searching || dialoguing || !panelLabelsZh.length"
            @click="confirmSearch"
          >
            确认参考词并搜索
          </button>
        </section>

        <section class="col dialogue">
          <div class="col-h">情景对话</div>
          <div class="msgs">
            <div v-for="(m, idx) in dialogueMessages" :key="idx" class="msg" :class="m.role">
              <span class="who">{{ m.role === 'user' ? '你' : '助手' }}</span>
              <p>{{ m.content }}</p>
            </div>
          </div>
          <div class="composer">
            <textarea
              v-model="draft"
              rows="3"
              placeholder="描述情景，例如：我要在 Claude Code 里做周报 PPT"
              @keydown.ctrl.enter.prevent="sendTurn"
            />
            <div class="composer-acts">
              <button type="button" :disabled="dialoguing || !draft.trim()" @click="sendTurn">发送</button>
              <button type="button" :disabled="dialoguing" @click="resetDialogue">新会话</button>
            </div>
          </div>
        </section>
      </aside>
    </div>
  </div>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import { message } from 'ant-design-vue'
import { runSourceHubAction } from '@/api/sourceHub'

const CHANNEL = 'skills'
const feedMode = ref('trending')
const manualQuery = ref('')
const searching = ref(false)
const results = ref([])
const saved = ref([])

const sessionId = ref('')
const dialogueMessages = ref([])
const draft = ref('')
const dialoguing = ref(false)
const panelLabelsZh = ref([])
const searchQueries = ref([])
const keywords = ref([])

const unwrap = (res) => res?.result || res || {}

const formatNum = (n) => {
  const v = Number(n || 0)
  if (v >= 1_000_000) return `${(v / 1_000_000).toFixed(1)}M`
  if (v >= 1_000) return `${(v / 1_000).toFixed(1)}K`
  return String(v)
}

const syncDialogue = (data) => {
  sessionId.value = data?.session_id || sessionId.value
  dialogueMessages.value = Array.isArray(data?.messages) ? data.messages : dialogueMessages.value
  keywords.value = Array.isArray(data?.keywords) ? data.keywords : keywords.value
  panelLabelsZh.value = Array.isArray(data?.panel_labels_zh)
    ? data.panel_labels_zh
    : Array.isArray(data?.search_refs)
      ? data.search_refs
      : panelLabelsZh.value
  searchQueries.value = Array.isArray(data?.search_queries) ? data.search_queries : searchQueries.value
}

const resetDialogue = async () => {
  dialoguing.value = true
  try {
    const body = unwrap(await runSourceHubAction(CHANNEL, 'dialogue_start', {}))
    const data = body.data || body
    syncDialogue(data)
    panelLabelsZh.value = data.panel_labels_zh || []
    searchQueries.value = data.search_queries || []
    keywords.value = data.keywords || []
  } catch (e) {
    message.error(e?.message || '创建对话失败')
  } finally {
    dialoguing.value = false
  }
}

const sendTurn = async () => {
  const text = draft.value.trim()
  if (!text) return
  if (!sessionId.value) await resetDialogue()
  dialoguing.value = true
  try {
    const body = unwrap(
      await runSourceHubAction(CHANNEL, 'dialogue_turn', {
        session_id: sessionId.value,
        message: text
      })
    )
    const data = body.data || body
    syncDialogue(data)
    draft.value = ''
  } catch (e) {
    message.error(e?.response?.data?.error || e?.message || '对话失败')
  } finally {
    dialoguing.value = false
  }
}

const confirmSearch = async () => {
  if (!sessionId.value) {
    message.warning('请先描述情景')
    return
  }
  if (!panelLabelsZh.value.length) {
    message.warning('还没有计划关键词')
    return
  }
  searching.value = true
  feedMode.value = 'search'
  try {
    const body = unwrap(
      await runSourceHubAction(CHANNEL, 'dialogue_confirm_search', {
        session_id: sessionId.value,
        limit: 24,
        force: true
      })
    )
    const data = body.data || body
    results.value = body.items || data.items || []
    // After search: backend clears dialogue + panel
    if (data.session) syncDialogue(data.session)
    else {
      panelLabelsZh.value = []
      searchQueries.value = []
      keywords.value = []
    }
    if (!results.value.length) message.info('网站搜索暂无结果，可新开对话调整关键词')
    else message.success(`已搜索并清空对话/面板 · ${results.value.length} 条结果`)
  } catch (e) {
    message.error(e?.response?.data?.error || e?.message || '搜索失败')
  } finally {
    searching.value = false
  }
}

const loadTrending = async () => {
  feedMode.value = 'trending'
  searching.value = true
  try {
    const body = unwrap(await runSourceHubAction(CHANNEL, 'list_trending', { limit: 24 }))
    results.value = body.items || body.data?.items || []
  } catch (e) {
    message.error(e?.message || '加载热门失败')
  } finally {
    searching.value = false
  }
}

const loadNew = async () => {
  feedMode.value = 'new'
  searching.value = true
  try {
    const body = unwrap(await runSourceHubAction(CHANNEL, 'list_new', { limit: 24 }))
    results.value = body.items || body.data?.items || []
  } catch (e) {
    message.error(e?.message || '加载最新失败')
  } finally {
    searching.value = false
  }
}

const runManualSearch = async () => {
  const q = manualQuery.value.trim()
  if (!q) {
    message.warning('请输入关键词')
    return
  }
  feedMode.value = 'search'
  searching.value = true
  try {
    const body = unwrap(await runSourceHubAction(CHANNEL, 'search', { query: q, limit: 24 }))
    results.value = body.items || body.data?.items || []
  } catch (e) {
    message.error(e?.message || '搜索失败')
  } finally {
    searching.value = false
  }
}

const refreshFeed = async () => {
  if (feedMode.value === 'new') await loadNew()
  else if (feedMode.value === 'search' && manualQuery.value.trim()) await runManualSearch()
  else await loadTrending()
}

const loadSaved = async () => {
  try {
    const body = unwrap(await runSourceHubAction(CHANNEL, 'list_saved', { limit: 50 }))
    saved.value = body.items || body.data?.items || []
  } catch (e) {
    message.error(e?.message || '读取收录失败')
  }
}

const save = async (item) => {
  const hide = message.loading('正在收录到收集箱…', 0)
  try {
    const body = unwrap(
      await runSourceHubAction(CHANNEL, 'save_skill', {
        item,
        status: 'saved',
        download: false,
        publish_chaco: false
      })
    )
    const data = body.data || body
    if (data.item) {
      message.success('已收录，可在收集箱复核后入库')
    } else {
      message.error(body.error || '收录失败')
    }
    await loadSaved()
  } catch (e) {
    message.error(e?.message || '收录失败')
  } finally {
    hide()
  }
}

const remove = async (item) => {
  try {
    await runSourceHubAction(CHANNEL, 'remove_skill', { item_id: item.item_id })
    message.success('已移除')
    await loadSaved()
  } catch (e) {
    message.error(e?.message || '移除失败')
  }
}

const copyInstall = async (item) => {
  const cmd =
    item?.extra?.install_cmd ||
    item?.payload?.install_cmd ||
    (item?.extra?.source && item?.extra?.skill_id
      ? `npx skills add ${item.extra.source} --skill ${item.extra.skill_id}`
      : '')
  if (!cmd) {
    message.warning('无安装命令')
    return
  }
  try {
    await navigator.clipboard.writeText(cmd)
    message.success('已复制安装命令')
  } catch (e) {
    message.info(cmd)
  }
}

onMounted(async () => {
  await Promise.all([loadTrending(), loadSaved(), resetDialogue()])
})
</script>

<style scoped>
.sk-view {
  height: 100%;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 12px;
  box-sizing: border-box;
  color: rgba(245, 249, 255, 0.92);
  overflow: hidden;
}
.sk-head .row {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
}
.tab,
.row button,
.acts button,
.composer-acts button,
.block {
  border: 1px solid rgba(120, 180, 255, 0.28);
  background: rgba(255, 255, 255, 0.04);
  color: inherit;
  border-radius: 8px;
  padding: 6px 12px;
  font-size: 12px;
  cursor: pointer;
}
.tab.on,
.primary {
  background: linear-gradient(135deg, rgba(214, 181, 100, 0.2), rgba(59, 130, 246, 0.28));
  border-color: rgba(96, 165, 250, 0.45);
  font-weight: 600;
}
.block {
  width: 100%;
  margin-top: 10px;
}
.row input {
  color: inherit;
  border: 1px solid rgba(120, 180, 255, 0.28);
  background: rgba(12, 18, 32, 0.88);
  border-radius: 8px;
  padding: 7px 10px;
  min-width: 180px;
}
.hint {
  margin-top: 8px;
  font-size: 12px;
  color: rgba(245, 249, 255, 0.5);
  line-height: 1.45;
}
.layout {
  flex: 1;
  min-height: 0;
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(300px, 380px);
  gap: 12px;
}
.left,
.right {
  min-width: 0;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.col {
  border: 1px solid rgba(120, 180, 255, 0.14);
  border-radius: 14px;
  background: rgba(12, 18, 32, 0.88);
  padding: 12px;
  min-width: 0;
  display: flex;
  flex-direction: column;
  min-height: 0;
}
.col.grow { flex: 1; }
.col.saved { flex: 0 0 220px; }
.col.refs-panel { flex: 0 0 auto; }
.col.dialogue { flex: 1; }
.col-h {
  display: flex;
  justify-content: space-between;
  font-size: 13px;
  margin-bottom: 10px;
  color: rgba(245, 249, 255, 0.7);
  flex-shrink: 0;
}
.card-scroll,
.msgs {
  flex: 1;
  min-height: 0;
  overflow: auto;
}
.refs-hint {
  margin: 0 0 8px;
  font-size: 12px;
  color: rgba(245, 249, 255, 0.48);
  line-height: 1.4;
}
.ref-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.ref-chip {
  border-radius: 999px;
  padding: 4px 10px;
  font-size: 12px;
  border: 1px solid rgba(96, 165, 250, 0.35);
  background: rgba(40, 90, 150, 0.28);
  color: #d7ecff;
}
.en-line {
  margin-top: 8px;
  font-size: 11px;
  color: rgba(180, 210, 235, 0.55);
  line-height: 1.4;
  word-break: break-word;
}
.msg {
  border: 1px solid rgba(255, 255, 255, 0.06);
  border-radius: 10px;
  padding: 8px 10px;
  background: rgba(255, 255, 255, 0.02);
  margin-bottom: 8px;
}
.msg.user { border-color: rgba(96, 165, 250, 0.28); }
.msg .who {
  font-size: 11px;
  color: rgba(245, 249, 255, 0.45);
}
.msg p {
  margin: 4px 0 0;
  font-size: 13px;
  line-height: 1.45;
  white-space: pre-wrap;
}
.composer {
  margin-top: 8px;
  flex-shrink: 0;
}
.composer textarea {
  width: 100%;
  box-sizing: border-box;
  border-radius: 8px;
  border: 1px solid rgba(120, 180, 255, 0.28);
  background: rgba(10, 16, 28, 0.9);
  color: inherit;
  padding: 8px 10px;
  resize: vertical;
  font-size: 13px;
}
.composer-acts {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 8px;
}
.card {
  border: 1px solid rgba(255, 255, 255, 0.06);
  border-radius: 12px;
  padding: 10px 12px;
  margin-bottom: 8px;
  background: rgba(255, 255, 255, 0.02);
}
.title {
  color: #9ad0ff;
  font-weight: 600;
  font-size: 14px;
  text-decoration: none;
}
.meta {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  font-size: 11px;
  color: rgba(245, 249, 255, 0.45);
  margin: 4px 0;
}
.card p {
  margin: 0 0 8px;
  font-size: 12px;
  color: rgba(245, 249, 255, 0.65);
  line-height: 1.4;
}
.acts {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
}
.acts .danger {
  color: #ffb4b4;
  border-color: rgba(255, 120, 120, 0.3);
}
.pill {
  border: 1px solid rgba(120, 200, 150, 0.35);
  border-radius: 999px;
  padding: 0 6px;
  color: #b8f0c8;
}
.empty {
  color: rgba(245, 249, 255, 0.4);
  padding: 20px 4px;
  font-size: 13px;
}
.empty.compact { padding: 8px 4px; }
@media (max-width: 1100px) {
  .sk-view { overflow: auto; }
  .layout { grid-template-columns: 1fr; }
  .col.saved { flex-basis: auto; }
}
</style>
