<template>
  <div class="bili-view">
    <header class="head">
      <div class="tabs">
        <button type="button" :class="{ on: tab === 'discover' }" @click="tab = 'discover'">发现</button>
        <button type="button" :class="{ on: tab === 'library' }" @click="openLibrary">资源库</button>
        <button type="button" :class="{ on: tab === 'study' }" @click="openStudyTab">学习工作台</button>
      </div>
      <div class="row">
        <button type="button" @click="goAuth">登录/导入</button>
        <button v-if="tab === 'discover'" type="button" class="primary" :disabled="busy" @click="runRecommend">推荐</button>
      </div>
    </header>

    <section v-show="tab === 'discover'" class="panel">
      <div class="row">
        <input v-model="q" type="search" placeholder="搜索视频" @keyup.enter="runSearch" />
        <button type="button" @click="runSearch">搜索</button>
      </div>
      <div class="hint">{{ profileLine }}</div>
      <div class="grid">
        <article v-for="item in discover" :key="item.item_id" class="vcard">
          <img v-if="coverOf(item)" :src="coverOf(item)" class="cover" alt="" />
          <div class="body">
            <h3>{{ item.title }}</h3>
            <div class="meta"><span>{{ item.extra?.owner_name }}</span><span>▶ {{ item.extra?.view || 0 }}</span></div>
            <div class="acts"><button type="button" @click="save([item])">收录</button><a v-if="item.url" :href="item.url" target="_blank" rel="noreferrer">打开</a></div>
          </div>
        </article>
        <div v-if="!discover.length" class="empty">推荐或搜索后，收录要学习的视频。</div>
      </div>
    </section>

    <section v-show="tab === 'library'" class="panel">
      <div class="row">
        <input v-model="libQ" type="search" placeholder="筛选已收录视频" @keyup.enter="loadLibrary" />
        <button type="button" @click="loadLibrary">刷新</button>
        <button type="button" class="primary" :disabled="!selected.length" @click="batchTranscribe">转录选中</button>
        <button type="button" :disabled="!selected.length" @click="batchNotes">生成笔记</button>
      </div>
      <div class="grid">
        <article v-for="item in library" :key="item.item_id" class="vcard">
          <label class="chk"><input v-model="selected" type="checkbox" :value="bvidOf(item)" /></label>
          <img v-if="coverOf(item)" :src="coverOf(item)" class="cover" alt="" />
          <div class="body">
            <h3>{{ item.title }}</h3>
            <div class="meta"><span class="pill">{{ statusOf(item) || '已收录' }}</span><span>{{ (item.tags || []).slice(0, 3).join(' ') }}</span></div>
            <div class="acts"><button type="button" class="primary" @click="openStudy(bvidOf(item))">学习</button><button type="button" @click="transcribe(bvidOf(item))">转录</button><button type="button" class="danger" @click="remove(item)">移除</button></div>
          </div>
        </article>
        <div v-if="!library.length" class="empty">资源库为空。</div>
      </div>
    </section>

    <section v-show="tab === 'study'" class="study-panel">
      <aside class="study-list">
        <div class="list-head"><strong>已收录</strong><button type="button" @click="loadLibrary">刷新</button></div>
        <button v-for="item in library" :key="`study-${item.item_id}`" type="button" class="study-item" :class="{ on: activeBvid === bvidOf(item) }" @click="openStudy(bvidOf(item))">
          <strong>{{ item.title }}</strong><span>{{ studyState(item) }}</span>
        </button>
        <div v-if="!library.length" class="empty">无视频</div>
      </aside>
      <main class="study-main">
        <div v-if="studyError" class="study-error">{{ studyError }}</div>
        <div v-else-if="!activeStudy" class="empty">从资源库选择一个视频开始学习。</div>
        <template v-else>
          <div class="study-head">
            <img v-if="coverOf(activeStudy.item)" :src="coverOf(activeStudy.item)" class="study-cover" alt="" />
            <div class="study-title"><h2>{{ activeStudy.item?.title || activeBvid }}</h2><div class="meta">{{ activeBvid }} · {{ activeStudy.item?.extra?.owner_name || 'B站视频' }} · <a v-if="activeStudy.item?.url" :href="activeStudy.item.url" target="_blank" rel="noreferrer">打开原视频</a></div><div class="states"><span :class="{ ready: activeStudy.artifacts?.audio?.available }">{{ activeStudy.artifacts?.audio?.available ? '音频已下载' : '转录时下载音频' }}</span><span :class="{ ready: activeStudy.transcript?.available }">{{ activeStudy.transcript?.available ? '原始转录已保留' : '未转录' }}</span><span :class="{ ready: activeStudy.notes?.length }">{{ activeStudy.notes?.length ? `${activeStudy.notes.length} 份笔记` : '未生成笔记' }}</span></div></div>
          </div>
          <div class="detail-tabs"><button type="button" :class="{ on: detailTab === 'overview' }" @click="detailTab = 'overview'">开始</button><button type="button" :class="{ on: detailTab === 'outline' }" :disabled="!activeStudy.transcript?.available" @click="detailTab = 'outline'">视频导览</button><button type="button" :class="{ on: detailTab === 'transcript' }" :disabled="!activeStudy.transcript?.available" @click="detailTab = 'transcript'">原始转录</button><button type="button" :class="{ on: detailTab === 'records' }" :disabled="!activeStudy.transcript?.available" @click="detailTab = 'records'">我的记录</button><button type="button" :class="{ on: detailTab === 'notes' }" @click="detailTab = 'notes'">视频总结</button><button type="button" :class="{ on: detailTab === 'qa' }" :disabled="!activeStudy.transcript?.available" @click="detailTab = 'qa'">问视频</button></div>

          <div v-if="detailTab === 'overview'" class="detail-body"><div class="row"><button type="button" class="primary" :disabled="busy" @click="transcribe(activeBvid)">{{ activeStudy.transcript?.available ? '重新转录' : '开始转录' }}</button><button type="button" :disabled="busy || !activeStudy.transcript?.available" @click="generateOutline(activeBvid)">生成视频导览</button><button type="button" :disabled="busy || !activeStudy.transcript?.available" @click="generateReview(activeBvid)">整理我的复习记录</button></div><p class="hint">先用“视频导览”判断每段在做什么；在原始转录中选段、写下你的理解或疑问，再把这些交流整理成复习笔记。视频总结会保留，但不替代你的学习记录。</p></div>

          <div v-else-if="detailTab === 'outline'" class="detail-body"><div class="row"><button type="button" class="primary" :disabled="busy" @click="generateOutline(activeBvid)">{{ activeStudy.outline?.sections?.length ? '重新生成导览' : '生成视频导览' }}</button></div><p class="outline-summary">{{ activeStudy.outline?.overall_summary || '尚未生成导览。它只说明每一段在做什么，帮助你决定从哪里开始看。' }}</p><article v-for="section in activeStudy.outline?.sections || []" :key="section.id" class="outline-section"><button type="button" class="time" :disabled="section.start == null || section.start === ''" @click="openAt(section.start)">{{ section.start_label }}–{{ section.end_label }}</button><div><strong>{{ section.summary }}</strong><span>{{ (section.source_refs || []).join(' · ') }}</span></div></article></div>

          <div v-else-if="detailTab === 'transcript'" class="detail-body"><div class="row"><a class="button-link" :href="transcriptDownloadUrl" target="_blank">下载原始转录</a><button type="button" @click="copyTranscript">复制</button><button type="button" :disabled="busy" @click="generateOutline(activeBvid)">更新导览</button></div><div class="transcript-meta">{{ activeStudy.transcript?.source || '转录' }} · {{ activeStudy.transcript?.engine || '未知引擎' }} · 版本 {{ activeStudy.transcript?.version }}</div><div class="transcript"><div v-for="segment in activeStudy.transcript?.segments || []" :key="segment.ref" :ref="(el) => setSegmentRef(segment.ref, el)" class="segment" :class="{ focused: focusedSegment === segment.ref, selected: selectedSegmentRefs.includes(segment.ref) }"><button type="button" class="time" :disabled="segment.start == null || segment.start === ''" @click="openAt(segment.start)">{{ segment.label }}</button><span>{{ segment.text }}</span><button type="button" class="pick-segment" @click="toggleSegment(segment.ref)">{{ selectedSegmentRefs.includes(segment.ref) ? '已选' : '选取' }}</button></div></div><div class="feedback-box"><div class="hint">已选 {{ selectedSegmentRefs.length }} 段。记录你自己的理解、疑问或提醒；它们会成为复习笔记的主体。</div><textarea v-model="feedbackText" placeholder="例如：这里的前提是什么？我还没理解为什么要这样做。"></textarea><div class="row"><button type="button" :disabled="!feedbackText.trim() || busy" class="primary" @click="saveFeedback">保存学习记录</button><button type="button" :disabled="!selectedSegmentRefs.length" @click="selectedSegmentRefs = []">清空选段</button></div></div></div>

          <div v-else-if="detailTab === 'records'" class="detail-body records-body"><div class="row"><select v-model="selectedReviewId"><option v-for="note in activeStudy.review_notes || []" :key="note.note_id" :value="note.note_id">复习笔记 · {{ shortDate(note.created_at) }}</option></select><button type="button" class="primary" :disabled="busy" @click="generateReview(activeBvid)">按交流整理复习笔记</button></div><pre class="md">{{ selectedReview?.content || '（还没有复习笔记。先在原始转录中选段、记录你的理解，或向视频提问。）' }}</pre><div class="record-list"><strong>已保存的学习记录</strong><article v-for="record in activeStudy.learning_records || []" :key="record.record_id" class="record"><div>{{ record.content }}</div><button v-for="source in record.sources || []" :key="source.ref" type="button" @click="showSegment(source.ref)">{{ source.label }} · {{ source.ref }}</button></article></div></div>

          <div v-else-if="detailTab === 'notes'" class="detail-body notes-body"><div class="row"><select v-model="selectedNoteId"><option v-for="note in activeStudy.notes || []" :key="note.note_id" :value="note.note_id">{{ note.style || '结构化' }} · {{ shortDate(note.created_at) }}</option></select><button type="button" class="primary" :disabled="busy || !activeStudy.transcript?.available" @click="genNote(activeBvid)">从当前转录重新生成</button></div><pre class="md">{{ selectedNote?.content || '（还没有笔记。先完成转录后即可生成。）' }}</pre></div>

          <div v-else class="detail-body qa-body"><div v-if="!activeStudy.qa_history?.length" class="hint">提问会只检索这份原始转录，并返回依据片段；画面、图表或动作问题需要另行截帧分析。</div><article v-for="(record, index) in activeStudy.qa_history || []" :key="`${record.created_at}-${index}`" class="qa-record"><div class="question">{{ record.question }}</div><div class="answer">{{ record.answer }}</div><div class="sources"><button v-for="source in record.sources || []" :key="source.ref" type="button" @click="showSegment(source.ref)">{{ source.label }} · {{ source.ref }}</button></div></article><div class="ask-line"><input v-model="videoQuestion" type="text" placeholder="针对这段视频提问…" :disabled="busy" @keyup.enter="askVideo" /><button type="button" class="primary" :disabled="busy || !videoQuestion.trim()" @click="askVideo">提问</button></div></div>
        </template>
      </main>
    </section>
  </div>
</template>

<script setup>
import { computed, nextTick, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { message } from 'ant-design-vue'
import { runSourceHubAction } from '@/api/sourceHub'

const router = useRouter()
const route = useRoute()
const CHANNEL = 'bilibili'
const tab = ref('discover')
const detailTab = ref('overview')
const busy = ref(false)
const q = ref('')
const libQ = ref('')
const profileLine = ref('')
const discover = ref([])
const library = ref([])
const selected = ref([])
const activeBvid = ref('')
const activeStudy = ref(null)
const studyError = ref('')
const selectedNoteId = ref('')
const selectedReviewId = ref('')
const videoQuestion = ref('')
const feedbackText = ref('')
const selectedSegmentRefs = ref([])
const focusedSegment = ref('')
const segmentRefs = new Map()

const unwrap = (res) => res?.result || res || {}
const actionData = (res) => {
  const body = unwrap(res)
  if (body.ok === false) throw new Error(body.error || '操作失败')
  return body.data || body
}
const bvidOf = (item) => item?.extra?.bvid || item?.payload?.bvid || String(item?.item_id || '').replace(/^bilibili:/, '')
const coverOf = (item) => item?.extra?.pic || item?.payload?.pic || ''
const statusOf = (item) => item?.payload?.pipeline_status || item?.status || ''
const transcriptDownloadUrl = computed(() => activeBvid.value ? `/api/source-hub/plugins/bilibili/transcripts/${encodeURIComponent(activeBvid.value)}.txt` : '#')
const selectedNote = computed(() => (activeStudy.value?.notes || []).find((note) => note.note_id === selectedNoteId.value) || activeStudy.value?.notes?.[0] || null)
const selectedReview = computed(() => (activeStudy.value?.review_notes || []).find((note) => note.note_id === selectedReviewId.value) || activeStudy.value?.review_notes?.[0] || null)

const goAuth = () => router.push({ name: 'bilibili-auth' })
const shortDate = (value) => String(value || '').replace('T', ' ').slice(0, 16) || '当前版本'
const studyState = (item) => statusOf(item) === 'noted' ? '已生成笔记' : statusOf(item) === 'transcribed' ? '已转录' : '待转录'
const setSegmentRef = (key, element) => { if (element) segmentRefs.set(key, element); else segmentRefs.delete(key) }

const loadProfile = async () => {
  try {
    const data = actionData(await runSourceHubAction(CHANNEL, 'resolve_profile', {}))
    profileLine.value = Object.keys(data.tags || {}).slice(0, 5).join(' / ') || (data.keywords || []).slice(0, 4).join(' · ') || '未设置画像'
  } catch (error) { profileLine.value = error?.message || '' }
}

const runRecommend = async () => {
  busy.value = true
  try {
    const data = actionData(await runSourceHubAction(CHANNEL, 'recommend', { top_k: 15 }))
    discover.value = data.items || []
    message.success(`${discover.value.length} 条`)
  } catch (error) { message.error(error?.response?.data?.error || error?.message || '推荐失败') } finally { busy.value = false }
}

const runSearch = async () => {
  if (!q.value.trim()) return message.warning('输入关键词')
  try { discover.value = (actionData(await runSourceHubAction(CHANNEL, 'search', { query: q.value.trim() })).items || []) } catch (error) { message.error(error?.message || '搜索失败') }
}

const save = async (items) => {
  try { await runSourceHubAction(CHANNEL, 'save_videos', { items, status: 'saved' }); message.success('已收录'); await loadLibrary() } catch (error) { message.error(error?.message || '收录失败') }
}

const loadLibrary = async () => {
  try { library.value = actionData(await runSourceHubAction(CHANNEL, 'list_library', { q: libQ.value, limit: 100 })).items || [] } catch (error) { message.error(error?.message || '加载失败') }
}

const openLibrary = async () => { tab.value = 'library'; await loadLibrary() }
const openStudyTab = async () => { tab.value = 'study'; await loadLibrary(); if (!activeBvid.value && library.value[0]) await openStudy(bvidOf(library.value[0])) }

const openStudy = async (bvid) => {
  if (!bvid) return
  tab.value = 'study'
  busy.value = true
  studyError.value = ''
  try {
    const data = actionData(await runSourceHubAction(CHANNEL, 'get_study', { bvid }))
    activeBvid.value = bvid
    activeStudy.value = data
    selectedNoteId.value = data.notes?.[0]?.note_id || ''
    selectedReviewId.value = data.review_notes?.[0]?.note_id || ''
    detailTab.value = data.transcript?.available ? (data.outline?.sections?.length ? 'outline' : 'overview') : 'overview'
    focusedSegment.value = ''
    selectedSegmentRefs.value = []
    feedbackText.value = ''
  } catch (error) {
    studyError.value = error?.response?.data?.error || error?.message || '加载视频资料失败'
    message.error(studyError.value)
  } finally { busy.value = false }
}

const transcribe = async (bvid) => {
  if (!bvid) return
  busy.value = true
  try { await runSourceHubAction(CHANNEL, 'transcribe', { bvid }); message.success('转录完成'); await loadLibrary(); await openStudy(bvid) } catch (error) { message.error(error?.response?.data?.error || error?.message || '转录失败') } finally { busy.value = false }
}

const genNote = async (bvid) => {
  if (!bvid) return
  busy.value = true
  try { await runSourceHubAction(CHANNEL, 'generate_note', { bvid }); message.success('笔记已生成'); await loadLibrary(); await openStudy(bvid); detailTab.value = 'notes' } catch (error) { message.error(error?.message || '笔记失败') } finally { busy.value = false }
}

const generateOutline = async (bvid) => {
  if (!bvid) return
  busy.value = true
  try { await runSourceHubAction(CHANNEL, 'generate_outline', { bvid }); message.success('视频导览已生成'); await openStudy(bvid); detailTab.value = 'outline' } catch (error) { message.error(error?.response?.data?.error || error?.message || '生成导览失败') } finally { busy.value = false }
}

const generateReview = async (bvid) => {
  if (!bvid) return
  busy.value = true
  try { await runSourceHubAction(CHANNEL, 'generate_review_note', { bvid }); message.success('复习笔记已整理'); await openStudy(bvid); detailTab.value = 'records' } catch (error) { message.error(error?.response?.data?.error || error?.message || '整理复习笔记失败') } finally { busy.value = false }
}

const toggleSegment = (refKey) => {
  selectedSegmentRefs.value = selectedSegmentRefs.value.includes(refKey)
    ? selectedSegmentRefs.value.filter((item) => item !== refKey)
    : [...selectedSegmentRefs.value, refKey]
}

const saveFeedback = async () => {
  if (!activeBvid.value || !feedbackText.value.trim()) return
  busy.value = true
  try {
    await runSourceHubAction(CHANNEL, 'save_learning_feedback', { bvid: activeBvid.value, content: feedbackText.value.trim(), source_refs: selectedSegmentRefs.value })
    message.success('学习记录已保存')
    feedbackText.value = ''
    selectedSegmentRefs.value = []
    await openStudy(activeBvid.value)
    detailTab.value = 'transcript'
  } catch (error) { message.error(error?.response?.data?.error || error?.message || '保存学习记录失败') } finally { busy.value = false }
}

const batchTranscribe = async () => {
  const bvids = selected.value.filter(Boolean)
  if (!bvids.length) return
  busy.value = true
  try { await runSourceHubAction(CHANNEL, 'batch_transcribe', { bvids }); message.success('批量转录结束'); await loadLibrary() } catch (error) { message.error(error?.message || '批量转录失败') } finally { busy.value = false }
}

const batchNotes = async () => {
  const bvids = selected.value.filter(Boolean)
  if (!bvids.length) return
  busy.value = true
  try { await runSourceHubAction(CHANNEL, 'batch_notes', { bvids }); message.success('批量笔记结束'); await loadLibrary() } catch (error) { message.error(error?.message || '批量笔记失败') } finally { busy.value = false }
}

const remove = async (item) => {
  try { await runSourceHubAction(CHANNEL, 'remove_item', { item_id: item.item_id }); message.success('已移除'); if (activeBvid.value === bvidOf(item)) { activeBvid.value = ''; activeStudy.value = null }; await loadLibrary() } catch (error) { message.error(error?.message || '移除失败') }
}

const copyTranscript = async () => {
  const text = activeStudy.value?.transcript?.text || ''
  if (!text) return
  try { await navigator.clipboard.writeText(text); message.success('已复制原始转录') } catch { message.warning('复制失败，请使用下载原文') }
}

const openAt = (seconds) => {
  const url = activeStudy.value?.item?.url
  const raw = String(seconds ?? '')
  const value = raw.includes(':')
    ? raw.split(':').reduce((total, part) => total * 60 + Number(part || 0), 0)
    : Number(raw)
  if (url && Number.isFinite(value)) window.open(`${url}${url.includes('?') ? '&' : '?'}t=${Math.floor(value)}`, '_blank', 'noopener')
}

const showSegment = async (refKey) => {
  detailTab.value = 'transcript'
  focusedSegment.value = refKey
  await nextTick()
  segmentRefs.get(refKey)?.scrollIntoView({ behavior: 'smooth', block: 'center' })
}

const askVideo = async () => {
  const question = videoQuestion.value.trim()
  if (!question || !activeBvid.value) return
  busy.value = true
  try {
    const record = actionData(await runSourceHubAction(CHANNEL, 'ask_video', { bvid: activeBvid.value, question }))
    activeStudy.value.qa_history = [record, ...(activeStudy.value.qa_history || [])]
    videoQuestion.value = ''
  } catch (error) { message.error(error?.response?.data?.error || error?.message || '视频问答失败') } finally { busy.value = false }
}

onMounted(async () => {
  await Promise.all([loadProfile(), loadLibrary()])
  if (String(route.query.tab || '') === 'study') {
    const bvid = String(route.query.bvid || '').trim()
    await openStudy(bvid || bvidOf(library.value[0]))
  }
})
</script>

<style scoped>
.bili-view { padding: 12px 14px 24px; color: rgba(245,249,255,.92); min-height: 100%; box-sizing: border-box; }
.head, .row, .acts, .tabs, .detail-tabs, .states { display:flex; flex-wrap:wrap; gap:8px; align-items:center; }
.head { justify-content:space-between; margin-bottom:12px; }
button, .button-link, .tabs button, .detail-tabs button { border:1px solid rgba(255,120,160,.28); background:rgba(255,255,255,.04); color:inherit; border-radius:8px; padding:6px 12px; font-size:12px; cursor:pointer; text-decoration:none; }
button:disabled { opacity:.45; cursor:not-allowed; }
.tabs button.on, .detail-tabs button.on, button.primary, .button-link.primary { background:linear-gradient(135deg,rgba(255,102,153,.35),rgba(255,60,100,.25)); border-color:rgba(255,120,160,.5); font-weight:600; }
.row input, .ask-line input, select { border:1px solid rgba(255,120,160,.22); background:rgba(0,0,0,.25); color:inherit; border-radius:8px; padding:7px 10px; min-width:160px; }
.hint, .meta, .transcript-meta { font-size:12px; color:rgba(245,249,255,.52); margin:8px 0; }
.grid { display:grid; grid-template-columns:repeat(auto-fill,minmax(240px,1fr)); gap:10px; }
.vcard { position:relative; border:1px solid rgba(255,140,180,.16); border-radius:14px; overflow:hidden; background:rgba(14,12,22,.9); display:flex; flex-direction:column; }
.chk { position:absolute; top:8px; left:8px; z-index:2; background:rgba(0,0,0,.4); border-radius:6px; padding:2px; }
.cover { width:100%; aspect-ratio:16/10; object-fit:cover; background:#1a1020; }
.body { padding:10px; display:flex; flex-direction:column; gap:6px; flex:1; } h3, h2 { margin:0; } h3 { font-size:13px; line-height:1.35; } h2 { font-size:18px; }
.meta { display:flex; flex-wrap:wrap; gap:6px; margin:0; font-size:11px; }.pill { border:1px solid rgba(255,140,180,.35); border-radius:999px; padding:0 6px; color:#ffc1d4; }.danger { color:#ffb4b4; }.empty { color:rgba(245,249,255,.4); padding:16px 4px; font-size:13px; }
.study-panel { display:grid; grid-template-columns:250px minmax(0,1fr); gap:12px; min-height:520px; }.study-list, .study-main { border:1px solid rgba(255,140,180,.14); border-radius:12px; background:rgba(10,12,20,.85); padding:10px; }.list-head { display:flex; justify-content:space-between; align-items:center; margin-bottom:7px; }.study-item { width:100%; text-align:left; display:flex; flex-direction:column; gap:3px; margin-bottom:6px; }.study-item.on { border-color:rgba(255,140,180,.65); background:rgba(255,102,153,.14); }.study-item span { font-size:11px; color:rgba(245,249,255,.45); }
.study-head { display:flex; gap:12px; align-items:flex-start; margin-bottom:13px; }.study-cover { width:136px; aspect-ratio:16/10; object-fit:cover; border-radius:9px; background:#1a1020; }.study-title { min-width:0; }.study-title a { color:#ffc1d4; }.states span { font-size:11px; color:rgba(245,249,255,.48); border:1px solid rgba(255,140,180,.16); border-radius:999px; padding:3px 7px; }.states span.ready { color:#ffd0e0; border-color:rgba(255,140,180,.42); }.detail-tabs { border-bottom:1px solid rgba(255,140,180,.16); margin-bottom:12px; }.detail-tabs button { border:0; border-radius:0; background:transparent; }.detail-tabs button.on { border-bottom:2px solid #ff79a9; }.detail-body { min-height:310px; }.outline-summary { padding:10px 12px; border-left:3px solid #ff79a9; background:rgba(255,102,153,.08); line-height:1.6; }.outline-section { display:grid; grid-template-columns:120px minmax(0,1fr); gap:10px; padding:12px 4px; border-bottom:1px solid rgba(255,255,255,.07); line-height:1.55; }.outline-section span { display:block; margin-top:4px; color:rgba(245,249,255,.42); font-size:11px; }.transcript { max-height:490px; overflow:auto; background:rgba(0,0,0,.22); border-radius:9px; padding:10px; }.segment { display:grid; grid-template-columns:58px minmax(0,1fr) auto; gap:9px; padding:8px 4px; border-bottom:1px solid rgba(255,255,255,.06); white-space:pre-wrap; line-height:1.6; font-size:13px; }.segment.focused, .segment.selected { background:rgba(255,102,153,.14); }.time { padding:0; border:0; background:transparent; color:#ff9ec0; text-align:left; }.time:disabled { opacity:1; cursor:default; }.pick-segment { padding:2px 7px; height:min-content; color:#ffc1d4; }.feedback-box { margin-top:12px; padding:10px; border:1px solid rgba(255,140,180,.2); border-radius:9px; background:rgba(255,102,153,.05); }.feedback-box textarea { width:100%; min-height:82px; margin:6px 0 8px; box-sizing:border-box; border:1px solid rgba(255,140,180,.22); border-radius:8px; background:rgba(0,0,0,.22); color:inherit; padding:8px; resize:vertical; }.md { white-space:pre-wrap; max-height:510px; overflow:auto; background:rgba(0,0,0,.25); border-radius:8px; padding:12px; font-size:12px; line-height:1.6; }.record-list { margin-top:16px; }.record { margin-top:7px; padding:9px; border-radius:8px; background:rgba(255,255,255,.04); font-size:13px; line-height:1.55; }.record button { margin:6px 5px 0 0; padding:2px 6px; color:#ffc1d4; }.qa-record { margin-bottom:10px; }.question, .answer { padding:10px 12px; border-radius:10px; white-space:pre-wrap; line-height:1.55; font-size:13px; }.question { background:rgba(255,102,153,.16); }.answer { margin-top:5px; background:rgba(0,0,0,.24); }.sources { display:flex; flex-wrap:wrap; gap:5px; margin:5px 0 0; }.sources button { padding:3px 7px; color:#ffc1d4; }.ask-line { display:flex; gap:8px; margin-top:12px; }.ask-line input { flex:1; min-width:0; }.study-error { margin:4px; padding:12px; border:1px solid rgba(255,132,160,.38); border-radius:9px; background:rgba(133,31,55,.16); color:#ffd1de; font-size:13px; line-height:1.6; white-space:pre-wrap; }
@media (max-width:900px) { .study-panel { grid-template-columns:1fr; }.study-list { max-height:180px; overflow:auto; }.study-head { flex-direction:column; }.study-cover { width:200px; } }
</style>
