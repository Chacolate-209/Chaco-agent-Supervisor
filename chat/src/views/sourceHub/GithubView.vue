<template>
  <div class="gh-view">
    <header class="gh-head">
      <div class="row">
        <input v-model="query" type="search" placeholder="覆盖查询（可选）" @keyup.enter="runSearch" />
        <input v-model="language" type="text" placeholder="语言" class="sm" />
        <input v-model.number="minStars" type="number" min="0" class="sm" placeholder="★" />
        <input v-model.number="limit" type="number" min="5" max="50" class="sm" />
        <button type="button" class="primary" :loading="searching" @click="runSearch">搜索</button>
        <button type="button" @click="loadSaved">刷新收录</button>
      </div>
      <div class="profile-line">{{ profileLine }}</div>
    </header>

    <div class="cols">
      <section class="col">
        <div class="col-h">结果 <span>{{ results.length }}</span></div>
        <div v-if="searching" class="empty">搜索中…</div>
        <div v-else-if="!results.length" class="empty">按画像或关键词搜索</div>
        <article v-for="item in results" :key="item.item_id" class="card">
          <a class="title" :href="item.url || '#'" target="_blank" rel="noreferrer">{{ item.title }}</a>
          <div class="meta">
            <span v-if="item.match_score != null">匹配 {{ Number(item.match_score).toFixed(2) }}</span>
            <span>★ {{ item.extra?.stars ?? 0 }}</span>
            <span v-if="item.extra?.language">{{ item.extra.language }}</span>
          </div>
          <p>{{ item.summary || '无描述' }}</p>
          <div class="acts">
            <button type="button" @click="save(item, 'saved')">收录</button>
            <button type="button" @click="save(item, '', 'bookmark')">关注</button>
          </div>
        </article>
      </section>
      <section class="col">
        <div class="col-h">已收录 <span>{{ saved.length }}</span></div>
        <div v-if="!saved.length" class="empty">暂无</div>
        <article v-for="item in saved" :key="item.item_id" class="card">
          <a class="title" :href="item.url || '#'" target="_blank" rel="noreferrer">{{ item.title }}</a>
          <div class="meta">
            <span class="pill">{{ item.status }}</span>
            <span v-if="item.latest_note">{{ item.latest_note }}</span>
          </div>
          <div class="acts">
            <button type="button" @click="addNote(item)">笔记</button>
            <button type="button" class="danger" @click="remove(item)">移除</button>
          </div>
        </article>
      </section>
    </div>
  </div>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import { message } from 'ant-design-vue'
import { runSourceHubAction } from '@/api/sourceHub'

const CHANNEL = 'github'
const query = ref('')
const language = ref('')
const minStars = ref(0)
const limit = ref(15)
const searching = ref(false)
const results = ref([])
const saved = ref([])
const profileLine = ref('')

const unwrap = (res) => res?.result || res || {}

const loadProfile = async () => {
  try {
    const body = unwrap(await runSourceHubAction(CHANNEL, 'resolve_profile', {}))
    const data = body.data || body
    const resolved = data.resolved || data
    const interests = (resolved.interests || []).slice(0, 5).join(' / ')
    const queries = (resolved.search_queries || []).slice(0, 4).join(' · ')
    profileLine.value = [interests, queries].filter(Boolean).join(' · ') || '未设置画像'
    if ((resolved.languages || [])[0] && !language.value) language.value = resolved.languages[0]
  } catch (e) {
    profileLine.value = e?.message || '画像加载失败'
  }
}

const runSearch = async () => {
  searching.value = true
  try {
    const body = unwrap(
      await runSourceHubAction(CHANNEL, 'search', {
        query: query.value.trim(),
        language: language.value.trim(),
        min_stars: Number(minStars.value || 0),
        limit: Number(limit.value || 15)
      })
    )
    results.value = body.items || body.data?.items || []
    if (body.ok === false && body.error) message.error(body.error)
  } catch (e) {
    message.error(e?.response?.data?.error || e?.message || '搜索失败')
  } finally {
    searching.value = false
  }
}

const loadSaved = async () => {
  try {
    const body = unwrap(await runSourceHubAction(CHANNEL, 'list_saved', { limit: 50 }))
    saved.value = body.items || body.data?.items || []
  } catch (e) {
    message.error(e?.message || '读取失败')
  }
}

const save = async (item, status = 'saved', action = '') => {
  try {
    await runSourceHubAction(CHANNEL, 'save_repo', { item, status, action })
    message.success(action === 'bookmark' ? '已关注' : '已收录')
    await loadSaved()
  } catch (e) {
    message.error(e?.message || '失败')
  }
}

const addNote = async (item) => {
  const content = window.prompt('笔记')
  if (!content) return
  await runSourceHubAction(CHANNEL, 'add_note', { item_id: item.item_id, content })
  message.success('已保存')
  await loadSaved()
}

const remove = async (item) => {
  await runSourceHubAction(CHANNEL, 'remove_repo', { item_id: item.item_id })
  message.success('已移除')
  await loadSaved()
}

onMounted(async () => {
  await loadProfile()
  await loadSaved()
})
</script>

<style scoped>
.gh-view { padding: 14px 16px 24px; color: rgba(245,249,255,0.92); min-height: 100%; box-sizing: border-box; }
.gh-head { margin-bottom: 12px; }
.row { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
.row input {
  border: 1px solid rgba(120,180,255,0.22);
  background: rgba(0,0,0,0.25);
  color: inherit;
  border-radius: 8px;
  padding: 7px 10px;
  min-width: 160px;
}
.row input.sm { min-width: 72px; width: 88px; }
.row button, .acts button {
  border: 1px solid rgba(120,180,255,0.28);
  background: rgba(255,255,255,0.04);
  color: inherit;
  border-radius: 8px;
  padding: 6px 12px;
  font-size: 12px;
  cursor: pointer;
}
.row button.primary {
  background: linear-gradient(135deg, rgba(214,181,100,0.2), rgba(59,130,246,0.28));
  border-color: rgba(96,165,250,0.45);
  font-weight: 600;
}
.profile-line { margin-top: 8px; font-size: 12px; color: rgba(245,249,255,0.5); }
.cols { display: grid; grid-template-columns: 1.2fr 1fr; gap: 12px; }
.col {
  border: 1px solid rgba(120,180,255,0.14);
  border-radius: 14px;
  background: rgba(12,18,32,0.88);
  padding: 12px;
  min-height: 360px;
}
.col-h { display: flex; justify-content: space-between; font-size: 13px; margin-bottom: 10px; color: rgba(245,249,255,0.7); }
.card {
  border: 1px solid rgba(255,255,255,0.06);
  border-radius: 12px;
  padding: 10px 12px;
  margin-bottom: 8px;
  background: rgba(255,255,255,0.02);
}
.title { color: #9ad0ff; font-weight: 600; font-size: 14px; text-decoration: none; }
.meta { display: flex; flex-wrap: wrap; gap: 8px; font-size: 11px; color: rgba(245,249,255,0.45); margin: 4px 0; }
.card p { margin: 0 0 8px; font-size: 12px; color: rgba(245,249,255,0.65); line-height: 1.4; }
.acts { display: flex; gap: 6px; flex-wrap: wrap; }
.acts .danger { color: #ffb4b4; border-color: rgba(255,120,120,0.3); }
.pill {
  border: 1px solid rgba(120,200,150,0.35);
  border-radius: 999px;
  padding: 0 6px;
  color: #b8f0c8;
}
.empty { color: rgba(245,249,255,0.4); padding: 20px 4px; font-size: 13px; }
@media (max-width: 900px) { .cols { grid-template-columns: 1fr; } }
</style>
