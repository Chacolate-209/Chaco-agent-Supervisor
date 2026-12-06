<template>
  <div class="weekly-shell">
    <header class="weekly-head">
      <button type="button" class="back-btn" title="返回信源中心" @click="goBack">←</button>
      <div class="weekly-title">
        <strong>本周报告</strong>
        <small>从信源缓存按周汇总；勾选感兴趣的内容后推送到仓库</small>
      </div>
      <div class="weekly-tools">
        <label class="week-picker">
          <span>周</span>
          <input v-model="week" type="week" :max="currentWeek" @change="load" />
        </label>
        <label class="pending-filter">
          <input v-model="pendingOnly" type="checkbox" />
          仅待整理
        </label>
        <button type="button" class="ghost-btn" :disabled="loading" @click="load">刷新</button>
      </div>
    </header>

    <section class="weekly-banner">
      <div>
        <b>{{ week }}</b>
        <span>共 {{ total }} 条 · 已选 {{ selectedIds.length }} 条</span>
      </div>
      <button type="button" class="primary-btn" :disabled="!selectedIds.length || pushing" @click="pushSelected">
        {{ pushing ? '推送中…' : `推送至仓库 (${selectedIds.length})` }}
      </button>
    </section>

    <div v-if="loading" class="weekly-empty">读取本周资料…</div>
    <div v-else-if="!visibleGroups.length" class="weekly-empty">
      {{ pendingOnly ? '这一周没有待整理内容。' : '这一周还没有收录内容。' }}
    </div>

    <section v-for="group in visibleGroups" :key="group.channel" class="channel-block">
      <header class="channel-head">
        <div>
          <strong>{{ group.label }}</strong>
          <span>{{ group.count }} 条</span>
        </div>
        <button type="button" class="ghost-btn" @click="toggleChannel(group)">
          {{ allSelected(group) ? '取消全选' : '全选' }}
        </button>
      </header>
      <p class="channel-desc">{{ group.description }}</p>
      <article
        v-for="item in group.items"
        :key="item.item_id"
        class="weekly-item"
        :class="{ pushed: item.pushed_at }"
      >
        <label class="item-check" @click.stop>
          <input v-model="selectedIds" type="checkbox" :value="item.item_id" />
        </label>
        <div class="item-main">
          <div class="item-line">
            <a v-if="item.url" :href="item.url" target="_blank" rel="noopener">{{ item.title }}</a>
            <strong v-else>{{ item.title }}</strong>
            <span v-if="item.pushed_at" class="pushed-badge">已推送</span>
            <span class="item-date">{{ shortDate(item.created_at) }}</span>
          </div>
          <p v-if="item.summary" class="item-summary">{{ item.summary }}</p>
        </div>
      </article>
    </section>
  </div>
</template>

<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { message } from 'ant-design-vue'
import { getWeeklyReport, publishMaterialsToChaco } from '@/api/sourceHub'

const router = useRouter()
const route = useRoute()
const initialWeek = typeof route.query.week === 'string' && /^\d{4}-W(?:0[1-9]|[1-4]\d|5[0-3])$/.test(route.query.week)
  ? route.query.week
  : currentWeek()
const week = ref(initialWeek)
const pendingOnly = ref(route.query.pending === '1')
const groups = ref([])
const loading = ref(false)
const pushing = ref(false)
const selectedIds = ref([])

const visibleGroups = computed(() => {
  if (!pendingOnly.value) return groups.value
  return groups.value.map((group) => {
    const items = group.items.filter((item) => !item.pushed_at)
    return { ...group, items, count: items.length }
  }).filter((group) => group.count > 0)
})
const total = computed(() => visibleGroups.value.reduce((sum, group) => sum + group.count, 0))
watch(pendingOnly, (onlyPending) => {
  if (!onlyPending) return
  const visibleIds = new Set(visibleGroups.value.flatMap((group) => group.items.map((item) => item.item_id)))
  selectedIds.value = selectedIds.value.filter((id) => visibleIds.has(id))
})

function pad(value) {
  return String(value).padStart(2, '0')
}

function isoWeekOf(date) {
  const target = new Date(Date.UTC(date.getFullYear(), date.getMonth(), date.getDate()))
  const day = target.getUTCDay() || 7
  target.setUTCDate(target.getUTCDate() + 4 - day)
  const yearStart = new Date(Date.UTC(target.getUTCFullYear(), 0, 1))
  const weekNo = Math.ceil(((target - yearStart) / 86400000 + 1) / 7)
  return `${target.getUTCFullYear()}-W${pad(weekNo)}`
}

function currentWeek() {
  return isoWeekOf(new Date())
}

function shortDate(value) {
  return String(value || '').slice(0, 10)
}

function allSelected(group) {
  return group.items.length > 0 && group.items.every((item) => selectedIds.value.includes(item.item_id))
}

function toggleChannel(group) {
  const ids = group.items.map((item) => item.item_id)
  if (allSelected(group)) {
    selectedIds.value = selectedIds.value.filter((id) => !ids.includes(id))
  } else {
    selectedIds.value = [...new Set([...selectedIds.value, ...ids])]
  }
}

async function load() {
  loading.value = true
  try {
    const result = await getWeeklyReport({ week: week.value })
    groups.value = Array.isArray(result?.channels) ? result.channels : []
    // Default selection: everything not pushed yet, so one click is enough.
    selectedIds.value = groups.value.flatMap((group) =>
      group.items.filter((item) => !item.pushed_at).map((item) => item.item_id)
    )
    if (result?.week) week.value = result.week
  } catch (error) {
    message.error(error?.response?.data?.error || error?.message || '读取本周报告失败')
  } finally {
    loading.value = false
  }
}

async function pushSelected() {
  if (!selectedIds.value.length) return
  pushing.value = true
  try {
    const result = await publishMaterialsToChaco({
      item_ids: selectedIds.value,
      destination: 'weekly_reports/source_hub',
      as_digest: true
    })
    message.success(`已推送 ${result?.published_count || 0} 份周报到仓库`)
    selectedIds.value = []
    await load()
  } catch (error) {
    message.error(error?.response?.data?.error || error?.message || '推送失败')
  } finally {
    pushing.value = false
  }
}

const goBack = () => router.push({ name: 'source-hub' })

onMounted(load)
</script>

<style scoped>
.weekly-shell { height: 100%; overflow: auto; padding: 18px 24px 32px; background: #0b1417; color: #d7e7ea; }
.weekly-head { display: flex; align-items: center; gap: 12px; margin-bottom: 14px; }
.back-btn { border: 1px solid #2c4b52; background: transparent; color: #9fc4cb; border-radius: 8px; padding: 6px 10px; cursor: pointer; }
.weekly-title { display: flex; flex-direction: column; gap: 2px; }
.weekly-title strong { font-size: 18px; letter-spacing: 0.04em; }
.weekly-title small { color: #7fa1a7; font-size: 12px; }
.weekly-tools { margin-left: auto; display: flex; flex-wrap: wrap; align-items: center; gap: 10px; }
.week-picker { display: flex; align-items: center; gap: 6px; font-size: 12px; color: #8fb3b8; }
.pending-filter { display: inline-flex; align-items: center; gap: 5px; white-space: nowrap; font-size: 12px; color: #b2d0d4; }
.week-picker input { background: #101d21; border: 1px solid #2c4b52; color: #d7e7ea; border-radius: 6px; padding: 5px 8px; }
.ghost-btn { border: 1px solid #2c4b52; background: transparent; color: #9fc4cb; border-radius: 6px; padding: 5px 10px; cursor: pointer; }
.ghost-btn:disabled { opacity: 0.45; cursor: default; }
.primary-btn { border: 1px solid #2f8f86; background: #145d5e; color: #d9fffb; border-radius: 8px; padding: 7px 14px; cursor: pointer; }
.primary-btn:disabled { opacity: 0.45; cursor: default; }
.weekly-banner { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 12px 14px; margin-bottom: 16px; border: 1px solid #223c42; border-radius: 10px; background: #0f1b1f; }
.weekly-banner b { color: #ffd28a; margin-right: 10px; }
.weekly-banner span { color: #8fb3b8; font-size: 12px; }
.weekly-empty { padding: 48px 0; text-align: center; color: #7fa1a7; }
.channel-block { margin-bottom: 22px; }
.channel-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.channel-head strong { font-size: 15px; }
.channel-head span { margin-left: 8px; color: #7fa1a7; font-size: 12px; }
.channel-desc { margin: 6px 0 10px; color: #8fb3b8; font-size: 12px; }
.weekly-item { display: flex; gap: 10px; padding: 10px 12px; border: 1px solid #1d3339; border-radius: 8px; background: #0d181c; margin-bottom: 8px; }
.weekly-item.pushed { border-color: #2f6b52; }
.item-check input { margin-top: 2px; }
.item-main { min-width: 0; flex: 1; }
.item-line { display: flex; align-items: baseline; gap: 8px; flex-wrap: wrap; }
.item-line a, .item-line strong { color: #d7e7ea; font-size: 13px; text-decoration: none; }
.item-line a:hover { color: #8ff2e4; }
.item-date { color: #6f9298; font-size: 11px; }
.pushed-badge { color: #7ce0b0; border: 1px solid #2f6b52; border-radius: 999px; padding: 1px 7px; font-size: 11px; }
.item-summary { margin: 5px 0 0; color: #9fbcc1; font-size: 12px; line-height: 1.5; }
</style>
