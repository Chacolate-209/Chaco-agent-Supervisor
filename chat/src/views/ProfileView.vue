<template>
  <div class="profile-page">
    <aside class="profile-nav">
      <div class="profile-heading">
        <PageBackLink />
        <span>PROFILE</span><h1>数据概览</h1><p>生活、角色、用量与工作项目纵向排列。</p>
      </div>
      <nav aria-label="Profile 数据目录">
        <button v-for="view in views" :key="view.id" type="button" :class="{ active: activeSection === view.id }" @click="selectSection(view.id)">
          <span class="nav-index">{{ view.index }}</span>
          <span><strong>{{ view.label }}</strong><small>{{ view.description }}</small></span>
        </button>
      </nav>
      <div class="data-note"><span>统计口径</span><p>Token 仅采用 CLI 返回的真实用量；未上报的运行会单独标记。</p></div>
    </aside>
    <main class="profile-report">
      <header class="report-header">
        <div><span>PROFILE REPORT</span><h2>个人数据报告</h2><p>用左侧目录切换：每次只展示当前这一部分的数据与图表。</p></div>
        <button type="button" title="刷新全部数据" @click="refreshAll"><ReloadOutlined /><span>全部刷新</span></button>
      </header>
      <div class="report-stack">
        <section
          v-if="activeView"
          :id="`profile-${activeView.id}`"
          :key="activeView.id"
          class="report-section"
          :class="`report-section--${activeView.id}`"
          :data-section="activeView.id"
        >
          <div class="section-marker"><strong>{{ activeView.index }}</strong><span>{{ activeView.eyebrow }}</span></div>
          <div class="section-body">
            <component :is="activeView.component" :key="`${activeView.id}-${viewKeys[activeView.id]}`" :isDetailed="true" />
          </div>
        </section>
      </div>
    </main>
  </div>
</template>

<script setup>
import PageBackLink from '@/components/PageBackLink.vue'
import { computed, defineAsyncComponent, reactive, ref } from 'vue'
import { ReloadOutlined } from '@ant-design/icons-vue'
const AccountStatsChart = defineAsyncComponent(() => import('@/components/charts/AccountStatsChart.vue'))
const AgentInvocationChart = defineAsyncComponent(() => import('@/components/charts/AgentInvocationChart.vue'))
const TokenUsageChart = defineAsyncComponent(() => import('@/components/charts/TokenUsageChart.vue'))
const ProjectGraphChart = defineAsyncComponent(() => import('@/components/charts/ProjectGraphChart.vue'))
const views = [
  { id: 'life', index: '01', label: '生活数据', description: '账目趋势与餐食节点', eyebrow: 'LIFE DATA', component: AccountStatsChart },
  { id: 'roles', index: '02', label: '角色调用', description: '角色、状态与 CLI 分布', eyebrow: 'AGENT ACTIVITY', component: AgentInvocationChart },
  { id: 'tokens', index: '03', label: 'Token 花销', description: '按 CLI 与模型汇总用量', eyebrow: 'TOKEN USAGE', component: TokenUsageChart },
  { id: 'projects', index: '04', label: '工作项目', description: '任务图谱与经验审核', eyebrow: 'PROJECT MEMORY', component: ProjectGraphChart }
]
const activeSection = ref('life')
const activeView = computed(() => views.find((view) => view.id === activeSection.value) || views[0])
const viewKeys = reactive({ life: 1, roles: 1, tokens: 1, projects: 1 })

const selectSection = (id) => {
  // One section at a time: the nav is a real filter, not a scroll anchor.
  activeSection.value = id
}
const refreshAll = () => {
  viewKeys[activeSection.value] += 1
}
</script>

<style lang="less" scoped>
.profile-page { min-height: 100vh; display: grid; grid-template-columns: 270px minmax(0, 1fr); gap: 22px; padding: 24px; box-sizing: border-box; color: #e8f3ff; background: radial-gradient(circle at 78% 5%, rgba(var(--tech-blue-rgb), .18), transparent 36%), var(--tech-app-bg); }
.profile-nav, .profile-report { border: 1px solid rgba(125,211,252,.12); background: rgba(7,16,28,.76); box-shadow: 0 18px 50px rgba(0,0,0,.22); }
.profile-nav { position: sticky; top: 24px; height: calc(100vh - 48px); display: flex; flex-direction: column; padding: 24px 16px; border-radius: 18px; box-sizing: border-box; }
.profile-heading { padding: 0 8px 22px; }
.profile-heading > span, .report-header > div > span, .data-note > span { color: #628cb0; font-size: 11px; letter-spacing: .18em; }
.profile-heading h1 { margin: 7px 0 8px; font-size: 25px; }
.profile-heading p, .data-note p, .report-header p { margin: 0; color: #8195aa; font-size: 12px; line-height: 1.6; }
.profile-heading p { padding-left: 40px; }
.profile-nav nav { display: grid; gap: 8px; }
.profile-nav nav button { display: grid; grid-template-columns: 34px 1fr; gap: 10px; align-items: center; width: 100%; padding: 13px; border: 1px solid transparent; border-radius: 12px; color: #9fb1c4; text-align: left; background: transparent; cursor: pointer; }
.profile-nav nav button:hover { background: rgba(56,189,248,.06); }
.profile-nav nav button.active { color: #f0f9ff; border-color: rgba(56,189,248,.25); background: linear-gradient(90deg, rgba(14,165,233,.16), rgba(14,165,233,.03)); }
.profile-nav nav strong, .profile-nav nav small { display: block; }
.profile-nav nav small { margin-top: 3px; color: #71869c; font-size: 11px; }
.nav-index { color: #628cb0; font-family: ui-monospace, monospace; }
.data-note { margin-top: auto; padding: 14px; border-radius: 12px; border: 1px dashed rgba(148,163,184,.2); background: rgba(15,23,42,.38); }
.data-note p { margin-top: 6px; }
.profile-report { min-width: 0; border-radius: 18px; overflow: hidden; }
.report-header { display: flex; justify-content: space-between; align-items: center; gap: 22px; padding: 24px 28px; border-bottom: 1px solid rgba(148,163,184,.12); background: linear-gradient(100deg, rgba(14,165,233,.08), transparent 52%); }
.report-header h2 { margin: 5px 0 4px; font-size: 24px; }
.report-header button { display: inline-flex; align-items: center; gap: 8px; padding: 9px 13px; border: 1px solid rgba(56,189,248,.2); border-radius: 10px; color: #bcecff; background: rgba(14,165,233,.08); cursor: pointer; }
.report-stack { display: grid; gap: 22px; padding: 22px; }
.report-section { scroll-margin-top: 24px; display: grid; grid-template-columns: 66px minmax(0, 1fr); min-width: 0; border: 1px solid rgba(125,211,252,.11); border-radius: 16px; background: linear-gradient(145deg, rgba(12,26,43,.84), rgba(8,17,30,.72)); overflow: hidden; }
.report-section--life .section-body { min-height: 620px; }
.report-section--roles .section-body { min-height: 560px; }
.report-section--tokens .section-body { min-height: 620px; }
.report-section--projects .section-body { min-height: 680px; }
.section-marker { display: flex; flex-direction: column; align-items: center; gap: 14px; padding: 24px 10px; border-right: 1px solid rgba(125,211,252,.1); background: rgba(14,165,233,.035); }
.section-marker strong { color: #7dd3fc; font: 600 14px/1 ui-monospace, monospace; }
.section-marker span { color: #55738c; font-size: 9px; letter-spacing: .16em; writing-mode: vertical-rl; }
.section-body { min-width: 0; padding: 24px; box-sizing: border-box; }
@media (max-width: 850px) { .profile-page { grid-template-columns: 1fr; } .profile-nav { position: static; height: auto; min-height: auto; } .profile-nav nav { grid-template-columns: repeat(2, 1fr); } .data-note { margin-top: 16px; } }
@media (max-width: 620px) { .profile-nav nav { grid-template-columns: 1fr; } }
@media (max-width: 560px) { .report-header { align-items: flex-start; padding: 20px; } .report-header button span { display: none; } .report-stack { padding: 12px; } .report-section { grid-template-columns: 1fr; } .section-marker { flex-direction: row; justify-content: space-between; padding: 12px 16px; border-right: 0; border-bottom: 1px solid rgba(125,211,252,.1); } .section-marker span { writing-mode: horizontal-tb; } .section-body { padding: 16px; } }

</style>

<style lang="less">
/* The app theme is light metal, but the chart components still carry their
   original dark-theme palette.  Keep their layout and repaint the text so the
   report stays readable inside the light panel. */
#app .report-section .section-body {
  color: var(--command-ink);

  h2,
  h3,
  .graph-title,
  .stat-value,
  .summary-row strong,
  .breakdown-tab.active {
    color: var(--command-ink);
  }

  p,
  small,
  .stat-title,
  .summary-row span,
  .chart-header p,
  .chart-state,
  .eyebrow-row,
  .eyebrow-row small {
    color: var(--command-ink-soft);
  }

  .stat-card,
  .summary-row > div,
  .summary-row div {
    background: rgba(255, 255, 255, .55);
    border-color: rgba(var(--command-gold-rgb), .22);
  }
}
</style>
