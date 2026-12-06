<template>
  <div class="topic-news-view">
    <header class="tn-page-header">
      <PageBackLink inline />
      <div class="tn-brand">
        <span class="tn-sigil">讯</span>
        <span class="tn-brand-copy">
          <b>专题新闻</b>
          <small>TOPIC NEWS</small>
        </span>
      </div>
      <span v-if="selectedProfile" class="tn-header-profile">{{ selectedProfile.name || selectedProfile.profile_id }}</span>
    </header>
    <!-- Top: profile switcher (not a second sidebar) -->
    <header class="tn-chrome">
      <div class="profile-rail">
        <button
          v-for="profile in profiles"
          :key="profile.profile_id"
          type="button"
          class="profile-chip"
          :class="{ active: selectedProfileId === profile.profile_id }"
          @click="selectProfile(profile.profile_id)"
        >
          <span class="chip-name">{{ profile.name || profile.profile_id }}</span>
          <span v-if="profileSourcePackLabel(profile)" class="chip-pack">{{ profileSourcePackLabel(profile) }}</span>
        </button>
        <button type="button" class="profile-chip add" title="新建" @click="openConfig('create')">+</button>
        <div v-if="!loadingProfiles && profiles.length === 0" class="rail-empty">无目标</div>
      </div>
      <div class="chrome-actions">
        <a-button size="small" :disabled="!selectedProfileId" @click="openConfig('edit')">关注配置</a-button>
        <a-button size="small" type="text" :disabled="!selectedProfileId" @click="showRunOptions = !showRunOptions">选项</a-button>
      </div>
    </header>

    <div v-if="showRunOptions" class="run-option-band">
      <label class="toggle-row inline">
        <input v-model="runOptions.auto_parse_kb" type="checkbox" />
        <span>自动入库</span>
      </label>
      <label class="toggle-row inline">
        <input v-model="runOptions.content_fetch_enabled" type="checkbox" />
        <span>缓存正文</span>
      </label>
      <a-button
        size="small"
        type="text"
        :disabled="!canParseSelectedExport"
        :loading="parsingKb"
        @click="parseSelectedExportToKb"
      >
        入库解析
      </a-button>
      <div v-if="runJob" class="run-status-line" :class="`status-${runJob.status || 'idle'}`">
        {{ runStatusLabel(runJob) }}
      </div>
    </div>

    <section class="tn-hero" v-if="selectedProfile">
      <div class="hero-text">
        <h1>{{ selectedProfile.name || selectedProfile.profile_id }}</h1>
        <p v-if="selectedProfile.description">{{ selectedProfile.description }}</p>
        <div class="meta-row">
          <span v-if="profileTopicMeta.domain" class="meta-badge">{{ domainLabel(profileTopicMeta.domain) }}</span>
          <span v-if="profileTopicMeta.topic_zh" class="meta-line">{{ profileTopicMeta.topic_zh }}</span>
          <span v-if="profileTopicMeta.topic_en" class="meta-line en">{{ profileTopicMeta.topic_en }}</span>
        </div>
      </div>
      <div v-if="runJob && !showRunOptions" class="hero-status" :class="`status-${runJob.status || 'idle'}`">
        {{ runStatusLabel(runJob) }}
      </div>
    </section>

    <nav class="main-tabs">
      <button
        v-for="tab in mainTabs"
        :key="tab.id"
        type="button"
        class="main-tab"
        :class="{ active: tab.id === 'research' ? isResearchView : activeView === tab.id }"
        @click="setMainTab(tab.id)"
      >
        {{ tab.label }}
      </button>
      <div class="tab-tools">
        <label v-if="activeView === 'recommend' || activeView === 'collect' || isResearchView" class="date-inline">
          <span>日期</span>
          <input v-model="filters.date" type="date" @change="refreshData" />
        </label>
        <template v-if="isResearchView">
          <input
            v-model="filters.q"
            type="search"
            class="research-search"
            placeholder="搜索"
            @keyup.enter="refreshData"
          />
          <select v-model="filters.entity" class="research-select" @change="refreshData">
            <option value="">实体</option>
            <option v-for="entity in entities" :key="entity.entity_name" :value="entity.entity_name">
              {{ entity.entity_name }}
            </option>
          </select>
          <a-button size="small" :loading="loadingArticles" @click="refreshData">搜索</a-button>
          <a-button size="small" :disabled="!filters.q && !filters.entity" :loading="searching" @click="runSmartSearch">智能</a-button>
        </template>
      </div>
    </nav>

    <!-- Recommend: compact list, click for full detail -->
    <section v-if="activeView === 'recommend'" class="content-area recommend-area">
      <div class="result-head">
        <span>{{ recommendItems.length }} 条</span>
        <div class="result-actions">
          <a-button size="small" type="text" :loading="loadingRecommend" @click="loadRecommend">刷新</a-button>
        </div>
      </div>
      <div class="collect-bar">
        <div class="collect-copy">
          <strong>采集</strong>
          <span v-if="hasActiveRunJob">正在采集，完成后推荐会自动更新…</span>
          <span v-else-if="latestRun">上次：{{ latestRun.status || '—' }} · {{ latestRun.article_count || 0 }} 篇 / {{ latestRun.cluster_count || 0 }} 事件</span>
          <span v-else>按当前主题和日期抓取新内容，采集后这里会出现新的推荐。</span>
        </div>
        <a-button
          type="primary"
          size="small"
          :disabled="!selectedProfileId || hasActiveRunJob"
          :loading="running"
          @click="runSelectedProfile"
        >
          {{ hasActiveRunJob ? '采集中…' : '开始采集' }}
        </a-button>
      </div>
      <div v-if="recommendIntent.goal || (recommendIntent.interests || []).length" class="intent-band">
        <span v-if="recommendIntent.goal" class="intent-chip goal">{{ recommendIntent.goal }}</span>
        <span
          v-for="interest in (recommendIntent.interests || []).slice(0, 6)"
          :key="interest"
          class="intent-chip"
        >{{ interest }}</span>
      </div>
      <div v-if="loadingRecommend" class="loading-block">加载中…</div>
      <div v-else-if="recommendItems.length === 0" class="empty-block">
        <div class="empty-title">暂无内容</div>
        <a-button
          type="primary"
          size="small"
          :disabled="!selectedProfileId || hasActiveRunJob"
          :loading="running"
          @click="runSelectedProfile"
        >
          收集
        </a-button>
      </div>
      <div v-else class="recommend-list">
        <article
          v-for="(item, idx) in recommendItems"
          :key="item.cluster_id || `${item.title}-${idx}`"
          class="recommend-card"
          :class="{ open: expandedRecommendId === recommendItemKey(item, idx) }"
          @click="toggleRecommendDetail(item, idx)"
        >
          <div class="recommend-rank">{{ idx + 1 }}</div>
          <div class="recommend-body">
            <h3>{{ decodeEntities(item.title) || '未命名事件' }}</h3>
            <p v-if="item.summary" class="rec-summary">{{ truncateText(item.summary, 120) }}</p>
            <div class="signal-meta">
              <span class="score-pill">{{ formatScore(item.personalization_score, true) }}</span>
              <span>{{ formatScore(item.importance_score) }}</span>
              <span>{{ item.article_count || 0 }} 篇</span>
              <span>{{ item.source_count || (item.sources || []).length || 0 }} 源</span>
              <span v-if="item.last_published_at || item.first_published_at">
                {{ formatTime(item.last_published_at || item.first_published_at) }}
              </span>
            </div>
            <div v-if="(item.sources || []).length" class="source-row">
              <span
                v-for="src in (item.sources || []).slice(0, 4)"
                :key="`${item.cluster_id}-src-${src}`"
                class="source-tag"
              >{{ src }}</span>
              <span v-if="(item.sources || []).length > 4" class="more-tag">+{{ item.sources.length - 4 }}</span>
            </div>
            <div v-if="(item.topic_tags || []).length || profileTopicMeta.domain" class="topic-row">
              <span v-if="profileTopicMeta.domain" class="topic-tag domain">{{ domainLabel(profileTopicMeta.domain) }}</span>
              <span
                v-for="tag in (item.topic_tags || []).slice(0, 4)"
                :key="`${item.cluster_id}-tag-${tag}`"
                class="topic-tag"
              >{{ tag }}</span>
            </div>
            <div v-if="(item.reasons || []).length" class="reason-row">
              <span v-for="reason in (item.reasons || []).slice(0, 3)" :key="reason" class="reason-tag">{{ reason }}</span>
              <span v-if="(item.reasons || []).length > 3" class="more-tag">+{{ item.reasons.length - 3 }}</span>
            </div>
          </div>
        </article>
      </div>
      <div v-if="(recommendWarnings || []).length" class="warn-line">
        {{ recommendWarnings.slice(0, 3).join(' · ') }}
      </div>
    </section>

    <!-- Recommend detail drawer -->
    <div v-if="recommendDetail" class="drawer-mask" @click.self="recommendDetail = null">
      <aside class="detail-drawer">
        <div class="drawer-head">
          <div>
            <h2>{{ decodeEntities(recommendDetail.title) || '详情' }}</h2>
            <p>
              {{ formatScore(recommendDetail.personalization_score, true) }}
              · {{ recommendDetail.article_count || 0 }} 篇
              · {{ recommendDetail.source_count || 0 }} 源
            </p>
          </div>
          <button type="button" class="icon-button" @click="recommendDetail = null">×</button>
        </div>
        <div class="drawer-body detail-body">
          <div v-if="recommendDetail.summary" class="detail-block">
            <h4>摘要</h4>
            <p>{{ decodeEntities(recommendDetail.summary) }}</p>
          </div>
          <div class="detail-block">
            <h4>理由</h4>
            <div v-if="!(recommendDetail.reasons || []).length" class="empty-block compact">—</div>
            <div v-else class="reason-row">
              <span v-for="reason in recommendDetail.reasons" :key="reason" class="reason-tag">{{ reason }}</span>
            </div>
          </div>
          <div class="detail-block">
            <h4>来源</h4>
            <div class="source-row wrap">
              <span v-for="src in (recommendDetail.sources || [])" :key="`d-src-${src}`" class="source-tag">{{ src }}</span>
              <span v-if="!(recommendDetail.sources || []).length">—</span>
            </div>
          </div>
          <div class="detail-block">
            <h4>实体</h4>
            <div class="topic-row wrap">
              <span v-if="profileTopicMeta.domain" class="topic-tag domain">{{ domainLabel(profileTopicMeta.domain) }}</span>
              <span v-for="tag in (recommendDetail.topic_tags || [])" :key="`d-tag-${tag}`" class="topic-tag">{{ tag }}</span>
              <span v-for="ent in (recommendDetail.entities || [])" :key="`d-ent-${ent}`" class="topic-tag soft">{{ ent }}</span>
            </div>
          </div>
          <div class="detail-block">
            <h4>文章</h4>
            <div v-if="!(recommendDetail.articles || []).length" class="empty-block compact">—</div>
            <div v-else class="detail-article-list">
              <article v-for="art in recommendDetail.articles" :key="art.article_id || art.url || art.title" class="detail-article">
                <h5>{{ decodeEntities(art.title) || '未命名' }}</h5>
                <div class="signal-meta">
                  <span>{{ art.source || '—' }}</span>
                  <span>{{ formatTime(art.published_at) }}</span>
                </div>
                <p v-if="art.snippet">{{ art.snippet }}</p>
                <a v-if="art.url" class="source-link" :href="art.url" target="_blank" rel="noreferrer" @click.stop>原文</a>
              </article>
            </div>
          </div>
          <div class="detail-block meta-times">
            <span>{{ formatTime(recommendDetail.first_published_at) || '—' }}</span>
            <span>{{ formatTime(recommendDetail.last_published_at) || '—' }}</span>
          </div>
        </div>
        <div class="drawer-foot">
          <a-button type="text" @click="setKeywordFilter(recommendDetail.title); recommendDetail = null">相关文章</a-button>
          <span class="foot-spacer"></span>
          <a-button type="default" :loading="collectingRecommend" @click="collectRecommendDetail">收集到资料箱</a-button>
          <a-button type="primary" @click="openSourceHubInbox">查看收集箱</a-button>
          <a-button type="primary" @click="recommendDetail = null">关闭</a-button>
        </div>
      </aside>
    </div>

    <section v-else-if="activeView === 'sources'" class="content-area sources-area">
      <div class="result-head">
        <span>信源</span>
        <div class="result-actions">
          <a-button size="small" type="text" @click="openConfig('edit')">更多设置</a-button>
          <a-button size="small" type="primary" :loading="savingProfile" @click="saveSources">保存信源</a-button>
        </div>
      </div>
      <div class="sources-copy">勾选要采集的来源；新增 RSS 会作为当前主题的自定义来源保存。</div>
      <div class="add-source-row sources-add-row">
        <input v-model="newSourceName" placeholder="名称（可空）" />
        <input v-model="newSourceUrl" placeholder="RSS 链接" @keyup.enter.prevent="addCustomSource" />
        <button type="button" class="add-source-btn" @click="addCustomSource">添加</button>
      </div>
      <div v-if="loadingSourcePacks" class="loading-block">加载中…</div>
      <div v-else class="source-pack-list sources-page-list">
        <label
          v-for="pack in sourcePackOptions"
          :key="pack.pack_id"
          class="source-pack-option"
          :class="{ selected: profileForm.enabled_source_packs.includes(pack.pack_id) }"
        >
          <input v-model="profileForm.enabled_source_packs" type="checkbox" :value="pack.pack_id" />
          <span class="source-pack-copy">
            <strong>{{ pack.name || pack.pack_id }}</strong>
            <em>{{ sourcePackMetrics(pack) }}</em>
          </span>
        </label>
      </div>
    </section>

    <!-- Research: stats -->
    <section v-else-if="activeView === 'stats'" class="content-area stats-area">
      <div class="stats-note">数据日期：{{ stats.data_date || filters.date }}</div>
      <div class="stats-grid">
        <div class="stat-tile"><span>文章</span><strong>{{ stats.article_count || 0 }}</strong></div>
        <div class="stat-tile"><span>事件</span><strong>{{ stats.cluster_count || 0 }}</strong></div>
        <div class="stat-tile"><span>实体</span><strong>{{ stats.entity_count || 0 }}</strong></div>
      </div>
      <div class="charts-grid">
        <div class="chart-panel wide">
          <h3>每日文章</h3>
          <div v-if="!(stats.daily || []).length" class="empty-block">—</div>
          <div v-else ref="dailyChartRef" class="chart-canvas"></div>
        </div>
        <div class="chart-panel">
          <h3>来源分布</h3>
          <div v-if="!(stats.sources || []).length" class="empty-block">—</div>
          <div v-else ref="sourceChartRef" class="chart-canvas"></div>
        </div>
        <div class="chart-panel">
          <h3>高频实体</h3>
          <div v-if="(stats.entities || []).length === 0" class="empty-block">—</div>
          <div v-else class="entity-stat-list">
            <button
              v-for="entity in (stats.entities || []).slice(0, 12)"
              :key="entity.entity_name"
              type="button"
              @click="setEntityFilter(entity.entity_name)"
            >
              <span>{{ entity.entity_name }}</span>
              <b>{{ entity.mention_count }}</b>
            </button>
          </div>
        </div>
      </div>
    </section>

    <!-- Config drawer (stepped) -->
    <div v-if="profileEditor.visible" class="drawer-mask" @click.self="closeProfileEditor">
      <form class="config-drawer" @submit.prevent="saveProfile">
        <div class="drawer-head">
          <div>
            <h2>{{ profileEditor.mode === 'create' ? '新建' : '配置' }}</h2>
          </div>
          <button type="button" class="icon-button" @click="closeProfileEditor">×</button>
        </div>
        <div v-if="profileEditor.mode === 'edit'" class="step-tabs">
          <button type="button" :class="{ on: configStep === 1 }" @click="configStep = 1">关注</button>
          <button type="button" :class="{ on: configStep === 2 }" @click="configStep = 2">信源</button>
          <button type="button" :class="{ on: configStep === 3 }" @click="configStep = 3">高级</button>
        </div>
        <div class="drawer-body">
          <section v-if="profileEditor.mode === 'create'" class="create-simple">
            <div class="profile-ai-draft">
              <div class="section-title-row">
                <span>一句话描述</span>
                <a-button size="small" type="primary" html-type="button" :loading="generatingProfile" @click="generateProfileDraft">生成</a-button>
              </div>
              <textarea
                v-model="profileGeneratePrompt"
                rows="2"
                placeholder="例如：跟踪 AI 模型发布、产品与监管"
              ></textarea>
              <div v-if="profileGenerationStatus" class="profile-ai-status">{{ profileGenerationStatus }}</div>
            </div>
            <label><span>专题名称</span><input v-model="profileForm.name" required placeholder="生成后可修改" /></label>

            <div class="section-title-row">
              <span>信源</span>
              <small>已选 {{ profileForm.enabled_source_packs.length }}</small>
            </div>
            <div v-if="loadingSourcePacks" class="source-pack-loading">加载中…</div>
            <div v-else class="source-pack-list">
              <label
                v-for="pack in sourcePackOptions"
                :key="pack.pack_id"
                class="source-pack-option"
                :class="{ selected: profileForm.enabled_source_packs.includes(pack.pack_id) }"
              >
                <input v-model="profileForm.enabled_source_packs" type="checkbox" :value="pack.pack_id" />
                <span class="source-pack-copy">
                  <strong>{{ pack.name || pack.pack_id }}</strong>
                  <em>{{ sourcePackMetrics(pack) }}</em>
                </span>
              </label>
            </div>
            <div class="add-source-row">
              <input v-model="newSourceName" placeholder="名称（可空）" />
              <input v-model="newSourceUrl" placeholder="RSS 链接" @keyup.enter.prevent="addCustomSource" />
              <button type="button" class="add-source-btn" @click="addCustomSource">添加</button>
            </div>

            <details class="create-advanced">
              <summary>高级设置</summary>
              <label><span>说明</span><textarea v-model="profileForm.description" rows="2"></textarea></label>
              <div class="global-interest-card">
                <div class="section-title-row"><span>全局关注</span></div>
                <label><span>目标</span><input v-model="profileForm.global_goal" placeholder="可选" /></label>
                <label><span>兴趣</span><input v-model="profileForm.global_interests_text" placeholder="逗号分隔" /></label>
                <label><span>排除</span><input v-model="profileForm.global_exclude_text" placeholder="逗号分隔" /></label>
              </div>
              <div class="bilingual-card">
                <div class="section-title-row"><span>中 / 英</span></div>
                <label><span>中文</span><input v-model="profileForm.topic_zh" placeholder="中文" /></label>
                <label><span>English</span><input v-model="profileForm.topic_en" placeholder="English" /></label>
              </div>
            </details>
          </section>

          <template v-else>
          <section v-show="configStep === 1" class="step-panel">
            <div class="profile-ai-draft">
              <div class="section-title-row">
                <span>关注配置</span>
                <a-button size="small" type="primary" html-type="button" :loading="generatingProfile" @click="generateProfileDraft">生成</a-button>
              </div>
              <textarea
                v-model="profileGeneratePrompt"
                rows="2"
                placeholder="例如：跟踪 AI 产业、模型发布和监管进展"
              ></textarea>
              <div v-if="profileGenerationStatus" class="profile-ai-status">{{ profileGenerationStatus }}</div>
            </div>
            <label><span>专题名称</span><input v-model="profileForm.name" required /></label>
            <label><span>说明</span><textarea v-model="profileForm.description" rows="2"></textarea></label>
            <div class="global-interest-card">
              <div class="section-title-row"><span>全局关注</span><small>推荐排序与新专题共用</small></div>
              <label><span>目标</span><input v-model="profileForm.global_goal" placeholder="可选" /></label>
              <label><span>兴趣</span><input v-model="profileForm.global_interests_text" placeholder="逗号分隔" /></label>
              <label><span>排除</span><input v-model="profileForm.global_exclude_text" placeholder="逗号分隔" /></label>
            </div>
            <div class="bilingual-card">
              <div class="section-title-row"><span>中 / 英</span></div>
              <label><span>中文</span><input v-model="profileForm.topic_zh" placeholder="中文" /></label>
              <label><span>English</span><input v-model="profileForm.topic_en" placeholder="English" /></label>
            </div>
            <div class="direction-editor">
              <div class="section-title-row">
                <span>关注方向</span>
                <a-button size="small" html-type="button" @click="addWatchDirection">添加方向</a-button>
              </div>
              <p class="direction-hint">每个方向分别检索，再汇入本专题的同一份资料库。当天内容优先，默认回看近 72 小时。</p>
              <article v-for="(direction, index) in profileForm.watch_directions" :key="direction.local_id" class="direction-card">
                <div class="direction-card-head">
                  <input v-model="direction.name" placeholder="方向名称" />
                  <label class="toggle-row inline"><input v-model="direction.enabled" type="checkbox" /><span>启用</span></label>
                  <button type="button" class="text-danger" :disabled="profileForm.watch_directions.length <= 1" @click="removeWatchDirection(index)">移除</button>
                </div>
                <label><span>主题</span><textarea v-model="direction.topics_text" rows="2" placeholder="每行一个主题"></textarea></label>
                <label><span>关键词</span><textarea v-model="direction.keywords_text" rows="2" placeholder="每行一个关键词"></textarea></label>
              </article>
            </div>
          </section>

          <section v-show="configStep === 2" class="step-panel">
            <div class="source-pack-generate-row">
              <a-button size="small" type="primary" ghost html-type="button" :loading="generatingSourcePack" @click="generateSourcePackDraft">
                生成信源
              </a-button>
              <label class="toggle-row inline">
                <input v-model="persistGeneratedPack" type="checkbox" />
                <span>入库</span>
              </label>
            </div>
            <div v-if="sourcePackStatus" class="profile-ai-status">{{ sourcePackStatus }}</div>
            <label class="ratio-field">
              <span>国内 {{ Math.round((profileForm.domestic_ratio || 0.5) * 100) }}%</span>
              <input v-model.number="profileForm.domestic_ratio" type="range" min="0.3" max="0.7" step="0.05" />
            </label>
            <div class="section-title-row">
              <span>来源</span>
              <small>{{ profileForm.enabled_source_packs.length }}</small>
            </div>
            <div v-if="loadingSourcePacks" class="source-pack-loading">加载中…</div>
            <div v-else class="source-pack-list">
              <label
                v-for="pack in sourcePackOptions"
                :key="pack.pack_id"
                class="source-pack-option"
                :class="{ selected: profileForm.enabled_source_packs.includes(pack.pack_id) }"
              >
                <input v-model="profileForm.enabled_source_packs" type="checkbox" :value="pack.pack_id" />
                <span class="source-pack-copy">
                  <strong>
                    {{ pack.name || pack.pack_id }}
                    <em v-if="pack.generated || pack.source === 'library'" class="pack-badge">自定义</em>
                  </strong>
                  <em>{{ sourcePackMetrics(pack) }}</em>
                </span>
              </label>
            </div>
            <details class="advanced-source-editor">
              <summary>JSON</summary>
              <textarea v-model="profileForm.custom_source_packs_text" rows="5" spellcheck="false"></textarea>
            </details>
          </section>

          <section v-show="configStep === 3" class="step-panel">
            <label><span>实体</span><textarea v-model="profileForm.entities_text" rows="3" placeholder="名称 | 类型 | 别名"></textarea></label>
            <div class="modal-grid">
              <label><span>语言</span><input v-model="profileForm.languages_text" placeholder="zh-CN, en" /></label>
              <label><span>条数</span><input v-model.number="profileForm.max_items" type="number" min="1" max="500" /></label>
              <label><span>回看小时</span><input v-model.number="profileForm.freshness_hours" type="number" min="1" max="720" /></label>
            </div>
            <label class="toggle-row"><input v-model="profileForm.kb_export_enabled" type="checkbox" /><span>资料包</span></label>
            <label class="toggle-row"><input v-model="profileForm.auto_parse_kb" type="checkbox" /><span>自动入库</span></label>
            <label class="toggle-row"><input v-model="profileForm.content_fetch_enabled" type="checkbox" /><span>正文</span></label>
            <details class="advanced-source-editor">
              <summary>规则</summary>
              <label><span>别名 JSON</span><textarea v-model="profileForm.alias_map_text" rows="3"></textarea></label>
              <label><span>类型 JSON</span><textarea v-model="profileForm.entity_type_hints_text" rows="3"></textarea></label>
              <label><span>排除</span><textarea v-model="profileForm.excluded_terms_text" rows="2"></textarea></label>
            </details>
          </section>
          </template>
        </div>
        <div class="drawer-foot">
          <template v-if="profileEditor.mode === 'edit'">
            <a-button v-if="configStep > 1" type="text" html-type="button" @click="configStep -= 1">上一步</a-button>
            <a-button v-if="configStep < 3" type="default" html-type="button" @click="configStep += 1">下一步</a-button>
          </template>
          <span class="foot-spacer"></span>
          <a-button type="text" html-type="button" @click="closeProfileEditor">取消</a-button>
          <a-button html-type="submit" type="primary" :loading="savingProfile">保存</a-button>
        </div>
      </form>
    </div>

  </div>
</template>

<script setup>
import { computed, nextTick, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import PageBackLink from '@/components/PageBackLink.vue'
import * as echarts from 'echarts'
import { useRoute, useRouter } from 'vue-router'
import { message } from 'ant-design-vue'
import {
  createTopicNewsProfile,
  deleteTopicNewsProfile,
  generateTopicNewsProfile,
  generateTopicNewsSourcePack,
  getTopicNewsRecommendToday,
  getTopicNewsStats,
  getTopicNewsJob,
  listTopicNewsArticles,
  listTopicNewsEntities,
  listTopicNewsJobs,
  listTopicNewsProfiles,
  listTopicNewsReports,
  listTopicNewsRuns,
  listTopicNewsSourcePacks,
  parseTopicNewsExportToKb,
  revealTopicNewsFile,
  runTopicNewsProfile,
  searchTopicNews,
  updateTopicNewsProfile
} from '@/api/topicNews'
import { getSourceHubProfile, saveMaterial, saveSourceHubProfile } from '@/api/sourceHub'

const route = useRoute()
const router = useRouter()

const profiles = ref([])
const selectedProfileId = ref('')
const articles = ref([])
const searchResults = ref([])
const entities = ref([])
const reports = ref([])
const stats = ref({})
const dailyChartRef = ref(null)
const sourceChartRef = ref(null)
let dailyChart = null
let sourceChart = null
const sourcePacks = ref([])
const activeView = ref('recommend')
const researchSub = ref('articles') // events | articles | stats
const showRunOptions = ref(false)
const configStep = ref(1) // 1 topic 2 sources 3 advanced
const loadingProfiles = ref(false)
const loadingArticles = ref(false)
const loadingReports = ref(false)
const loadingStats = ref(false)
const loadingRecommend = ref(false)
const recommendItems = ref([])
const recommendIntent = ref({})
const recommendWarnings = ref([])
const recommendDetail = ref(null)
const expandedRecommendId = ref('')
const collectingRecommend = ref(false)
const loadingCollect = ref(false)
const collectJobs = ref([])
const collectRuns = ref([])
const expandedRunId = ref('')
const loadingSourcePacks = ref(false)
const searching = ref(false)
const running = ref(false)
const savingProfile = ref(false)
const generatingProfile = ref(false)
const generatingSourcePack = ref(false)
const persistGeneratedPack = ref(false)
const newSourceName = ref('')
const newSourceUrl = ref('')
const parsingKb = ref(false)
const runJob = ref(null)
const pollTimer = ref(null)
const profileGeneratePrompt = ref('')
const profileGenerationStatus = ref('')
const sourcePackStatus = ref('')

const filters = reactive({
  date: '',
  q: '',
  entity: ''
})

const profileEditor = reactive({
  visible: false,
  mode: 'create'
})

const profileForm = reactive({
  profile_id: '',
  name: '',
  description: '',
  watch_directions: [],
  global_goal: '',
  global_interests_text: '',
  global_exclude_text: '',
  entities_text: '',
  alias_map_text: '',
  entity_type_hints_text: '',
  excluded_terms_text: '',
  languages_text: 'zh-CN\nen',
  freshness_hours: 72,
  max_items: 80,
  kb_export_enabled: true,
  auto_parse_kb: true,
  content_fetch_enabled: true,
  model_report_enabled: false,
  enabled_source_packs: ['ai-industry'],
  custom_source_packs_text: '',
  domestic_ratio: 0.5,
  topic_zh: '',
  topic_en: ''
})

const runOptions = reactive({
  auto_parse_kb: true,
  content_fetch_enabled: true,
  model_report_enabled: false
})

const selectedProfile = computed(() =>
  profiles.value.find((item) => item.profile_id === selectedProfileId.value) || null
)

const profileTopicMeta = computed(() => {
  const p = selectedProfile.value
  const policy = p?.source_policy || {}
  const customs = policy.custom_source_packs || {}
  const generatedId = policy.generated_topic_pack_id
  const genPack = (generatedId && customs[generatedId]) || Object.values(customs).find((x) => x && x.generated) || {}
  return {
    domain: policy.generated_domain || genPack.domain || '',
    topic_zh: policy.topic_zh || genPack.topic_zh || '',
    topic_en: policy.topic_en || genPack.topic_en || '',
    domain_reason: policy.generated_domain_reason || genPack.domain_reason || '',
    domestic_ratio: policy.domestic_ratio ?? 0.5,
    packs: getEnabledSourcePacks(p)
  }
})

const mainTabs = [
  { id: 'recommend', label: '推荐' },
  { id: 'research', label: '研究' },
  { id: 'sources', label: '信源' }
]

const latestRun = computed(() => collectRuns.value[0] || null)
const collectRegion = computed(() => latestRun.value?.region_stats || {})
const activeJobCount = computed(
  () => collectJobs.value.filter((j) => ['queued', 'running'].includes(String(j?.status || ''))).length
)

const isResearchView = computed(() => activeView.value === 'stats')

const setMainTab = (id) => {
  activeView.value = id === 'research' ? 'stats' : id
  if (id === 'sources') loadSourcesForm()
}

const setResearchSub = (id) => {
  researchSub.value = id
  activeView.value = id
}

const openConfig = async (mode = 'edit') => {
  if (mode === 'create') startCreateProfile()
  else editSelectedProfile()
  await loadGlobalInterestIntoForm()
  configStep.value = 1
}

const currentReportRecord = computed(() => reports.value[0] || null)

const currentReport = computed(() => currentReportRecord.value?.report || null)

const latestReportFile = computed(() => {
  if (currentReportRecord.value?.source_file) return currentReportRecord.value.source_file
  const path = stats.value?.latest_export_path
  return path ? `${path}/report.md` : ''
})

const sourcePackOptions = computed(() => sourcePacks.value)

const canParseSelectedExport = computed(() =>
  Boolean(selectedProfileId.value && filters.date && latestReportFile.value)
)

const maxSourceCount = computed(() => {
  const counts = (stats.value?.sources || []).map((item) => Number(item.count) || 0)
  return Math.max(1, ...counts)
})

const topClusters = computed(() => Array.isArray(stats.value?.top_clusters) ? stats.value.top_clusters : [])

const hasActiveRunJob = computed(() =>
  ['queued', 'running'].includes(String(runJob.value?.status || ''))
)

const reportSignals = computed(() => {
  const signals = currentReport.value?.key_signals
  return Array.isArray(signals) ? signals.slice(0, 10) : []
})

const reportRisks = computed(() => {
  const risks = currentReport.value?.risks
  return Array.isArray(risks) ? risks.filter(Boolean) : []
})

const reportFollowups = computed(() => {
  const followups = currentReport.value?.followups
  return Array.isArray(followups) ? followups.filter(Boolean) : []
})

const today = () => {
  const now = new Date()
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`
}

const dayWindow = (dateText) => {
  const date = String(dateText || '').trim() || today()
  return {
    window_start_at: `${date}T00:00:00+00:00`,
    window_end_at: `${date}T23:59:59+00:00`
  }
}

const lines = (text) => String(text || '').split(/\n|,/).map((item) => item.trim()).filter(Boolean)

const entityLines = (text) => String(text || '').split(/\n/).map((item) => item.trim()).filter(Boolean)

const parseJsonObject = (text) => {
  const raw = String(text || '').trim()
  if (!raw) return {}
  const parsed = JSON.parse(raw)
  if (!parsed || Array.isArray(parsed) || typeof parsed !== 'object') {
    throw new Error('custom_source_packs must be an object')
  }
  return parsed
}

const parseLooseJsonObject = (text, label) => {
  try {
    return parseJsonObject(text)
  } catch (error) {
    throw new Error(`${label} JSON 格式不正确`)
  }
}

const parseEntityLine = (line) => {
  const parts = String(line || '').split('|').map((item) => item.trim())
  const name = parts[0] || ''
  if (!name) return null
  const type = parts[1] || 'unknown'
  const aliases = String(parts[2] || '')
    .split(/[,，、]/)
    .map((item) => item.trim())
    .filter(Boolean)
  return aliases.length ? { name, type, aliases } : { name, type }
}

const entitiesToText = (items) => (Array.isArray(items) ? items : [])
  .map((item) => {
    if (typeof item === 'string') return item
    const name = item?.name || item?.canonical_name || ''
    if (!name) return ''
    const type = item?.type || item?.entity_type || 'unknown'
    const aliases = Array.isArray(item?.aliases) ? item.aliases.filter(Boolean).join(', ') : ''
    return aliases ? `${name} | ${type} | ${aliases}` : `${name} | ${type}`
  })
  .filter(Boolean)
  .join('\n')

const jsonText = (value) => JSON.stringify(value || {}, null, 2)

let nextWatchDirectionId = 1
const newWatchDirection = (raw = {}) => ({
  local_id: `direction-local-${nextWatchDirectionId++}`,
  direction_id: String(raw.direction_id || raw.id || '').trim(),
  name: String(raw.name || raw.label || '').trim(),
  topics_text: (raw.target_topics || raw.topics || []).join('\n'),
  keywords_text: (raw.keywords || []).join('\n'),
  enabled: raw.enabled !== false
})

const watchDirectionsFromProfile = (profile) => {
  const saved = Array.isArray(profile?.watch_directions) ? profile.watch_directions : []
  if (saved.length) return saved.map((item) => newWatchDirection(item || {}))
  return [newWatchDirection({
    direction_id: 'legacy-default',
    name: profile?.name || '默认方向',
    target_topics: profile?.target_topics || [],
    keywords: profile?.keywords || []
  })]
}

const watchDirectionTerms = (field) => [...new Set(
  profileForm.watch_directions.flatMap((direction) => lines(direction[field]))
)]

const addWatchDirection = () => {
  profileForm.watch_directions.push(newWatchDirection())
}

const removeWatchDirection = (index) => {
  if (profileForm.watch_directions.length <= 1) return
  profileForm.watch_directions.splice(index, 1)
}

const loadGlobalInterestIntoForm = async () => {
  try {
    const res = await getSourceHubProfile()
    const profile = res?.profile || res || {}
    profileForm.global_goal = profile.goal || ''
    profileForm.global_interests_text = (profile.interests || profile.core_interests || []).join(', ')
    profileForm.global_exclude_text = (profile.exclude_topics || []).join(', ')
  } catch (error) {
    message.warning('未能读取全局关注配置')
  }
}

const normalizeProfiles = (payload) => {
  if (Array.isArray(payload?.profiles)) return payload.profiles
  if (Array.isArray(payload)) return payload
  return []
}

const normalizeSourcePacks = (payload) => {
  if (Array.isArray(payload?.source_packs)) return payload.source_packs
  if (Array.isArray(payload)) return payload
  return []
}

const getEnabledSourcePacks = (profile) => {
  const raw = profile?.source_policy?.enabled_source_packs || profile?.source_policy?.source_packs || []
  return Array.isArray(raw) ? raw.map((item) => String(item || '').trim()).filter(Boolean) : []
}

const profileSourcePackLabel = (profile) => {
  const policy = profile?.source_policy || {}
  const domain = policy.generated_domain || ''
  if (domain) return domainLabel(domain)
  const ids = getEnabledSourcePacks(profile)
  if (!ids.length) return ''
  return ids.length > 1 ? `${ids.length} 源` : (sourcePacks.value.find((p) => p.pack_id === ids[0])?.name || ids[0])
}

const sourcePackMetrics = (pack) => {
  const rss = Number(pack?.feed_count || 0)
  const google = Number(pack?.google_query_count || 0)
  return `${rss} feed · ${google} q`
}

const sourcePolicyBool = (profile, key, fallback = false) => {
  const value = profile?.source_policy?.[key]
  if (typeof value === 'boolean') return value
  if (value === undefined || value === null || value === '') return fallback
  return ['1', 'true', 'yes', 'y', 'on'].includes(String(value).trim().toLowerCase())
}

const syncRunOptionsFromProfile = () => {
  const profile = selectedProfile.value
  runOptions.auto_parse_kb = profile?.auto_parse_kb !== false
  runOptions.content_fetch_enabled = sourcePolicyBool(profile, 'content_fetch_enabled', true)
  runOptions.model_report_enabled = sourcePolicyBool(profile, 'model_report_enabled', false)
}

const loadProfiles = async () => {
  loadingProfiles.value = true
  try {
    const result = await listTopicNewsProfiles()
    profiles.value = normalizeProfiles(result)
    const queryProfile = String(route.query.profile_id || '')
    const hasQueryProfile = profiles.value.some((item) => item.profile_id === queryProfile)
    const hasCurrentProfile = profiles.value.some((item) => item.profile_id === selectedProfileId.value)
    selectedProfileId.value = (hasQueryProfile ? queryProfile : '') || (hasCurrentProfile ? selectedProfileId.value : '') || profiles.value[0]?.profile_id || ''
    syncRunOptionsFromProfile()
  } catch (error) {
    profiles.value = []
    message.error('加载失败')
  } finally {
    loadingProfiles.value = false
  }
}

const loadSourcePacks = async () => {
  loadingSourcePacks.value = true
  try {
    const result = await listTopicNewsSourcePacks()
    sourcePacks.value = normalizeSourcePacks(result)
  } catch (error) {
    sourcePacks.value = []
    message.error('读取来源包失败')
  } finally {
    loadingSourcePacks.value = false
  }
}

const refreshData = async () => {
  if (!selectedProfileId.value) {
    articles.value = []
    entities.value = []
    stats.value = {}
    searchResults.value = []
    recommendItems.value = []
    collectJobs.value = []
    collectRuns.value = []
    recommendDetail.value = null
    return
  }
  searchResults.value = []
  await Promise.all([
    loadArticles(),
    loadEntities(),
    loadStats(),
    loadRecommend(),
    loadCollectStats()
  ])
  router.replace({
    path: route.path,
    query: {
      profile_id: selectedProfileId.value,
      date: filters.date,
      q: filters.q || undefined,
      entity: filters.entity || undefined
    }
  })
}

const loadRecommend = async () => {
  loadingRecommend.value = true
  try {
    const result = await getTopicNewsRecommendToday({
      profile_id: selectedProfileId.value,
      date: filters.date,
      limit: 20,
      all_profiles: false
    })
    recommendItems.value = Array.isArray(result?.items) ? result.items : []
    recommendIntent.value = result?.intent || {}
    recommendWarnings.value = Array.isArray(result?.warnings) ? result.warnings : []
  } catch (error) {
    recommendItems.value = []
    recommendIntent.value = {}
    recommendWarnings.value = []
  } finally {
    loadingRecommend.value = false
  }
}

const recommendItemKey = (item, idx = 0) =>
  String(item?.cluster_id || item?.title || idx)

const toggleRecommendDetail = (item, idx = 0) => {
  const key = recommendItemKey(item, idx)
  expandedRecommendId.value = key
  recommendDetail.value = item
}

const openSourceHubInbox = () => {
  router.push({ name: 'source-hub-weekly' })
}

const collectRecommendDetail = async () => {
  const item = recommendDetail.value
  if (!item) return
  const firstArticle = Array.isArray(item.articles) ? item.articles[0] || {} : {}
  const seed = String(item.cluster_id || firstArticle.article_id || item.title || Date.now())
    .replace(/[^A-Za-z0-9_.-]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 100) || 'item'
  collectingRecommend.value = true
  try {
    await saveMaterial({
      item_id: `topic_news:${item.profile_id || selectedProfileId.value}:${seed}`,
      channel: 'topic_news',
      media_type: 'article',
      title: item.title || firstArticle.title || '专题新闻',
      url: firstArticle.url || '',
      summary: item.summary || firstArticle.snippet || '',
      source: (item.sources || []).join(' · ') || firstArticle.source || 'topic_news',
      status: 'saved',
      tags: [...new Set([...(item.topic_tags || []), '专题新闻'])],
      payload: {
        kind: 'topic_news_cluster',
        profile_id: item.profile_id || selectedProfileId.value,
        report_date: item.date || filters.date || '',
        cluster_id: item.cluster_id || '',
        article_count: item.article_count || 0,
        source_count: item.source_count || 0,
        sources: item.sources || [],
        articles: item.articles || [],
        first_published_at: item.first_published_at || '',
        last_published_at: item.last_published_at || ''
      }
    })
    message.success('已放入统一收集箱')
  } catch (error) {
    message.error(error?.message || '收集失败')
  } finally {
    collectingRecommend.value = false
  }
}

const decodeEntities = (value) => {
  return String(value ?? '')
    .replace(/&nbsp;/g, ' ')
    .replace(/&amp;/g, '&')
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/&quot;/g, '"')
    .replace(/&#39;/g, "'")
    .replace(/\s+/g, ' ')
    .trim()
}

const truncateText = (text, max = 100) => {
  const raw = decodeEntities(text)
  if (!raw) return ''
  return raw.length > max ? `${raw.slice(0, max)}…` : raw
}

const prettyJson = (value) => {
  try {
    return JSON.stringify(value || {}, null, 2)
  } catch (e) {
    return String(value || '')
  }
}

const loadCollectStats = async () => {
  if (!selectedProfileId.value) {
    collectJobs.value = []
    collectRuns.value = []
    return
  }
  loadingCollect.value = true
  try {
    const [jobsRes, runsRes] = await Promise.all([
      listTopicNewsJobs({ profile_id: selectedProfileId.value, limit: 12 }),
      listTopicNewsRuns({ profile_id: selectedProfileId.value })
    ])
    collectJobs.value = Array.isArray(jobsRes?.jobs) ? jobsRes.jobs : Array.isArray(jobsRes) ? jobsRes : []
    const runs = Array.isArray(runsRes?.runs) ? runsRes.runs : Array.isArray(runsRes) ? runsRes : []
    collectRuns.value = runs.slice(0, 12)
  } catch (error) {
    collectJobs.value = []
    collectRuns.value = []
  } finally {
    loadingCollect.value = false
  }
}

const toggleRunDetail = (run) => {
  if (!run?.run_id) return
  expandedRunId.value = expandedRunId.value === run.run_id ? '' : run.run_id
}

const loadReports = async () => {
  loadingReports.value = true
  try {
    const result = await listTopicNewsReports({
      profile_id: selectedProfileId.value,
      date: filters.date
    })
    reports.value = Array.isArray(result?.reports) ? result.reports : []
  } catch (error) {
    reports.value = []
  } finally {
    loadingReports.value = false
  }
}

const loadArticles = async () => {
  loadingArticles.value = true
  try {
    const result = await listTopicNewsArticles({
      profile_id: selectedProfileId.value,
      date: filters.date,
      q: filters.q,
      entity: filters.entity,
      limit: 120
    })
    articles.value = Array.isArray(result?.articles) ? result.articles : []
  } catch (error) {
    articles.value = []
    message.error('读取新闻失败')
  } finally {
    loadingArticles.value = false
  }
}

const runSmartSearch = async () => {
  if (!selectedProfileId.value || (!filters.q && !filters.entity)) return
  searching.value = true
  try {
    const result = await searchTopicNews({
      profile_id: selectedProfileId.value,
      date: filters.date,
      q: filters.q || filters.entity,
      entity: filters.entity,
      limit: 12,
      include_vector: true,
      include_details: false
    })
    searchResults.value = Array.isArray(result?.results) ? result.results : []
    researchSub.value = 'articles'
    activeView.value = 'articles'
    if (searchResults.value.length === 0) {
      message.info('没有找到智能检索结果')
    }
  } catch (error) {
    searchResults.value = []
    message.error('智能检索失败')
  } finally {
    searching.value = false
  }
}

const loadEntities = async () => {
  try {
    const result = await listTopicNewsEntities({
      profile_id: selectedProfileId.value,
      date: filters.date
    })
    entities.value = Array.isArray(result?.entities) ? result.entities : []
  } catch (error) {
    entities.value = []
  }
}

const loadStats = async () => {
  loadingStats.value = true
  try {
    const result = await getTopicNewsStats({
      profile_id: selectedProfileId.value,
      date: filters.date
    })
    stats.value = result?.stats || {}
  } catch (error) {
    stats.value = {}
  } finally {
    loadingStats.value = false
  }
}

const selectProfile = async (profileId) => {
  selectedProfileId.value = profileId
  filters.entity = ''
  syncRunOptionsFromProfile()
  await refreshData()
}

const runSelectedProfile = async () => {
  if (!selectedProfileId.value) return
  try {
    running.value = true
    const windowPayload = dayWindow(filters.date)
    const result = await runTopicNewsProfile(selectedProfileId.value, {
      async: true,
      ...windowPayload,
      auto_parse_kb: runOptions.auto_parse_kb,
      content_fetch_enabled: runOptions.content_fetch_enabled,
      model_report_enabled: runOptions.model_report_enabled
    })
    runJob.value = result?.job || null
    if (runJob.value?.job_id) {
      message.success('已开始')
      pollRunJob(runJob.value.job_id)
    } else {
      await refreshData()
      message.success('完成')
    }
  } catch (error) {
    message.error('收集失败')
  } finally {
    running.value = false
  }
}

const pollRunJob = async (jobId) => {
  clearPollTimer()
  if (!jobId) return
  const tick = async () => {
    try {
      const result = await getTopicNewsJob(jobId)
      runJob.value = result?.job || runJob.value
      const status = String(runJob.value?.status || '')
      if (['completed', 'failed', 'rejected'].includes(status)) {
        clearPollTimer()
        if (status === 'completed') {
          message.success('完成')
          await refreshData()
          await loadCollectStats()
        } else {
          message.error(runJob.value?.error || '失败')
        }
        return
      }
    } catch (error) {
      clearPollTimer()
      message.error('读取采集状态失败')
      return
    }
    pollTimer.value = window.setTimeout(tick, 2500)
  }
  await tick()
}

const clearPollTimer = () => {
  if (pollTimer.value) {
    window.clearTimeout(pollTimer.value)
    pollTimer.value = null
  }
}

const parseSelectedExportToKb = async () => {
  if (!canParseSelectedExport.value) return
  try {
    parsingKb.value = true
    const result = await parseTopicNewsExportToKb(selectedProfileId.value, filters.date)
    const sync = result?.sync || {}
    if (sync.status === 'skipped') {
      message.info(`资料库已存在，跳过 ${sync.skipped_count || 0} 条`)
    } else {
      message.success(`已提交资料库解析 ${sync.submitted_count || 0} 条`)
    }
  } catch (error) {
    message.error('解析到资料库失败')
  } finally {
    parsingKb.value = false
  }
}

const deleteSelectedProfile = async () => {
  if (!selectedProfile.value) return
  const ok = window.confirm(`删除「${selectedProfile.value.name || selectedProfile.value.profile_id}」？`)
  if (!ok) return
  try {
    await deleteTopicNewsProfile(selectedProfileId.value)
    message.success('已删除')
    selectedProfileId.value = ''
    await loadProfiles()
    await refreshData()
  } catch (error) {
    message.error('删除失败')
  }
}


const startCreateProfile = () => {
  profileEditor.mode = 'create'
  Object.assign(profileForm, {
    profile_id: '',
    name: '',
    description: '',
    watch_directions: [newWatchDirection()],
    global_goal: '',
    global_interests_text: '',
    global_exclude_text: '',
    entities_text: '',
    alias_map_text: '',
    entity_type_hints_text: '',
    excluded_terms_text: '',
    languages_text: 'zh-CN\nen',
    freshness_hours: 72,
    max_items: 80,
    kb_export_enabled: true,
    auto_parse_kb: true,
    content_fetch_enabled: true,
    model_report_enabled: false,
    enabled_source_packs: ['ai-industry'],
    custom_source_packs_text: '',
    domestic_ratio: 0.5,
    topic_zh: '',
    topic_en: ''
  })
  profileGeneratePrompt.value = ''
  profileGenerationStatus.value = ''
  sourcePackStatus.value = ''
  configStep.value = 1
  if (open) profileEditor.visible = true
}

const editSelectedProfile = ({ open = true } = {}) => {
  const profile = selectedProfile.value
  if (!profile) return
  profileEditor.mode = 'edit'
  const sourcePolicy = profile.source_policy || {}
  const genId = sourcePolicy.generated_topic_pack_id
  const genPack = (genId && sourcePolicy.custom_source_packs && sourcePolicy.custom_source_packs[genId]) || {}
  Object.assign(profileForm, {
    profile_id: profile.profile_id,
    name: profile.name || '',
    description: profile.description || '',
    watch_directions: watchDirectionsFromProfile(profile),
    entities_text: entitiesToText(profile.entities || []),
    alias_map_text: jsonText(profile.alias_map || {}),
    entity_type_hints_text: jsonText(profile.entity_type_hints || {}),
    excluded_terms_text: (profile.excluded_terms || []).join('\n'),
    languages_text: (profile.languages || []).join('\n'),
    freshness_hours: Number(profile.freshness_hours || 72) || 72,
    max_items: profile.max_items || 80,
    kb_export_enabled: profile.kb_export_enabled !== false,
    auto_parse_kb: profile.auto_parse_kb !== false,
    content_fetch_enabled: sourcePolicyBool(profile, 'content_fetch_enabled', true),
    model_report_enabled: sourcePolicyBool(profile, 'model_report_enabled', false),
    enabled_source_packs: getEnabledSourcePacks(profile),
    custom_source_packs_text: jsonText(sourcePolicy.custom_source_packs || {}),
    domestic_ratio: Number(sourcePolicy.domestic_ratio ?? 0.5) || 0.5,
    topic_zh: sourcePolicy.topic_zh || genPack.topic_zh || '',
    topic_en: sourcePolicy.topic_en || genPack.topic_en || ''
  })
  syncCustomSourcePacks()
  profileGeneratePrompt.value = profile.name || ''
  profileGenerationStatus.value = ''
  sourcePackStatus.value = ''
  configStep.value = 1
  profileEditor.visible = true
}

const closeProfileEditor = () => {
  profileEditor.visible = false
}

const applyGeneratedProfile = (profile) => {
  if (!profile || typeof profile !== 'object') return
  const sourcePolicy = profile.source_policy || {}
  const genId = sourcePolicy.generated_topic_pack_id
  const genPack = (genId && sourcePolicy.custom_source_packs && sourcePolicy.custom_source_packs[genId]) || {}
  Object.assign(profileForm, {
    profile_id: profile.profile_id || profileForm.profile_id,
    name: profile.name || profileForm.name,
    description: profile.description || profileForm.description,
    watch_directions: watchDirectionsFromProfile(profile),
    entities_text: entitiesToText(profile.entities || []),
    alias_map_text: jsonText(profile.alias_map || {}),
    entity_type_hints_text: jsonText(profile.entity_type_hints || {}),
    excluded_terms_text: (profile.excluded_terms || []).join('\n'),
    languages_text: (profile.languages || []).join('\n') || profileForm.languages_text,
    freshness_hours: Number(profile.freshness_hours || profileForm.freshness_hours || 72) || 72,
    max_items: profile.max_items || profileForm.max_items,
    kb_export_enabled: profile.kb_export_enabled !== false,
    auto_parse_kb: profile.auto_parse_kb !== false,
    content_fetch_enabled: sourcePolicyBool(profile, 'content_fetch_enabled', true),
    model_report_enabled: sourcePolicyBool(profile, 'model_report_enabled', false),
    enabled_source_packs: getEnabledSourcePacks(profile),
    custom_source_packs_text: jsonText(sourcePolicy.custom_source_packs || {}),
    domestic_ratio: Number(sourcePolicy.domestic_ratio ?? profileForm.domestic_ratio ?? 0.5) || 0.5,
    topic_zh: sourcePolicy.topic_zh || genPack.topic_zh || profileForm.topic_zh || '',
    topic_en: sourcePolicy.topic_en || genPack.topic_en || profileForm.topic_en || ''
  })
  syncCustomSourcePacks()
}

const generateProfileDraft = async () => {
  // Empty topic is OK: backend seeds from Source Hub global interest portrait.
  const topic = String(profileGeneratePrompt.value || profileForm.name || profileForm.description || '').trim()
  try {
    generatingProfile.value = true
    profileGenerationStatus.value = ''
    const result = await generateTopicNewsProfile({
      topic: topic || undefined,
      name: profileForm.name || topic || undefined,
      description: profileForm.description || undefined,
      target_topics: watchDirectionTerms('topics_text'),
      keywords: watchDirectionTerms('keywords_text'),
      languages: lines(profileForm.languages_text),
      enabled_source_packs: [...profileForm.enabled_source_packs],
      auto_source_pack: true,
      persist_source_pack: persistGeneratedPack.value,
      source_policy: {
        enabled_source_packs: [...profileForm.enabled_source_packs],
        custom_source_packs: parseJsonObject(profileForm.custom_source_packs_text)
      }
    })
    applyGeneratedProfile(result?.profile)
    if (result?.source_pack?.pack_id) {
      applyGeneratedSourcePack(result.source_pack, result.source_pack_assembly || {})
      sourcePackStatus.value = result.source_pack.pack_id
    }
    const method = result?.method === 'model' ? '模型生成' : '规则生成'
    const seeded = Array.isArray(result?.warnings) && result.warnings.includes('seeded_from_global_interest_profile')
    profileGenerationStatus.value = method
    message.success('已生成')
    await loadSourcePacks()
  } catch (error) {
    message.error(error?.message || '生成失败')
  } finally {
    generatingProfile.value = false
  }
}

const generateSourcePackDraft = async () => {
  const topic = String(
    profileGeneratePrompt.value || profileForm.name || watchDirectionTerms('topics_text').join(' ') || profileForm.description || ''
  ).trim()
  if (!topic) {
    message.warning('请填写主题')
    return
  }
  try {
    generatingSourcePack.value = true
    sourcePackStatus.value = '生成中…'
    const result = await generateTopicNewsSourcePack({
      topic,
      name: profileForm.name || topic,
      description: profileForm.description || '',
      keywords: watchDirectionTerms('keywords_text'),
      languages: lines(profileForm.languages_text),
      use_model: true,
      persist: persistGeneratedPack.value,
      include_base_packs: true,
      domestic_ratio: 0.5
    })
    if (!result?.ok && result?.success === false) {
      throw new Error(result?.error || '生成失败')
    }
    const pack = result?.pack || {}
    const assembly = result?.assembly || {}
    applyGeneratedSourcePack(pack, assembly)
    sourcePackStatus.value = pack.pack_id || '已生成'
    message.success('已生成')
    await loadSourcePacks()
  } catch (error) {
    sourcePackStatus.value = ''
    message.error(error?.message || '生成失败')
  } finally {
    generatingSourcePack.value = false
  }
}

const applyGeneratedSourcePack = (pack, assembly = {}) => {
  if (!pack || !pack.pack_id) return
  // Merge custom packs JSON
  let customs = {}
  try {
    customs = parseJsonObject(profileForm.custom_source_packs_text)
  } catch (error) {
    customs = {}
  }
  const fromAssembly = assembly.custom_source_packs || { [pack.pack_id]: pack }
  customs = { ...customs, ...fromAssembly }
  profileForm.custom_source_packs_text = JSON.stringify(customs, null, 2)

  const enabled = Array.isArray(assembly.enabled_source_packs)
    ? [...assembly.enabled_source_packs]
    : [...profileForm.enabled_source_packs]
  if (!enabled.includes(pack.pack_id)) enabled.push(pack.pack_id)
  profileForm.enabled_source_packs = enabled
  if (pack.topic_zh) profileForm.topic_zh = pack.topic_zh
  if (pack.topic_en) profileForm.topic_en = pack.topic_en
  if (assembly.domestic_ratio != null) profileForm.domestic_ratio = Number(assembly.domestic_ratio) || 0.5

  // Surface pack in selector even before reload.
  if (!sourcePacks.value.some((item) => item.pack_id === pack.pack_id)) {
    sourcePacks.value = [
      {
        pack_id: pack.pack_id,
        name: pack.name || pack.pack_id,
        description: pack.description || '',
        region: pack.region || 'mixed',
        domain: pack.domain || '',
        generated: true,
        source: 'custom',
        feed_count: (pack.feed_urls || []).length,
        google_query_count: (pack.google_news_queries || []).length,
        trusted_domain_count: (pack.trusted_domains || []).length,
        rsshub_feed_count: 0
      },
      ...sourcePacks.value
    ]
  }
}

const loadSourcesForm = async () => {
  if (!selectedProfile.value) return
  editSelectedProfile({ open: false })
  try {
    await loadGlobalInterestIntoForm()
  } catch (error) {
    // Keeping source fields is still useful when the global portrait is unavailable.
  }
  profileEditor.visible = false
}

const saveSources = async () => {
  if (!profileForm.enabled_source_packs.length) {
    message.warning('至少选择一个信源')
    return
  }
  await saveProfile()
}

const syncCustomSourcePacks = () => {
  let custom = {}
  try {
    custom = parseJsonObject(profileForm.custom_source_packs_text)
  } catch {
    return
  }
  const known = new Set(sourcePacks.value.map((pack) => String(pack.pack_id || '')))
  const extra = []
  for (const [packId, pack] of Object.entries(custom || {})) {
    if (known.has(packId) || !pack || typeof pack !== 'object') continue
    extra.push({
      pack_id: packId,
      name: pack.name || packId,
      description: pack.description || '自定义来源',
      feed_count: (pack.feed_urls || []).length,
      rsshub_feed_count: (pack.rsshub_feed_urls || []).length,
      google_query_count: (pack.google_news_queries || []).length,
      trusted_domain_count: (pack.trusted_domains || []).length,
      generated: true,
      source: 'custom'
    })
  }
  if (extra.length) sourcePacks.value = [...sourcePacks.value, ...extra]
}

const addCustomSource = () => {
  const url = String(newSourceUrl.value || '').trim()
  if (!url) {
    message.warning('请输入 RSS 链接')
    return
  }
  let host = ''
  try {
    host = new URL(url).hostname.replace(/^www\./, '')
  } catch {
    message.warning('链接格式不正确')
    return
  }
  const name = String(newSourceName.value || '').trim() || host
  const packId = `custom-${Date.now()}`
  sourcePacks.value = [
    ...sourcePacks.value,
    {
      pack_id: packId,
      name,
      description: `自定义 RSS · ${host}`,
      feed_count: 1,
      rsshub_feed_count: 0,
      google_query_count: 0,
      trusted_domain_count: 0,
      generated: true,
      source: 'custom'
    }
  ]
  if (!profileForm.enabled_source_packs.includes(packId)) {
    profileForm.enabled_source_packs = [...profileForm.enabled_source_packs, packId]
  }
  let custom = {}
  try {
    custom = parseJsonObject(profileForm.custom_source_packs_text)
  } catch {
    custom = {}
  }
  custom[packId] = { name, feed_urls: [url], source: 'custom' }
  profileForm.custom_source_packs_text = JSON.stringify(custom, null, 2)
  newSourceName.value = ''
  newSourceUrl.value = ''
  message.success('已添加信源')
}

const saveProfile = async () => {
  let customSourcePacks = {}
  let aliasMap = {}
  let entityTypeHints = {}
  try {
    customSourcePacks = parseJsonObject(profileForm.custom_source_packs_text)
    aliasMap = parseLooseJsonObject(profileForm.alias_map_text, '别名映射')
    entityTypeHints = parseLooseJsonObject(profileForm.entity_type_hints_text, '类型提示')
  } catch (error) {
    message.error('自定义来源包 JSON 格式不正确')
    return
  }
  const enabledSourcePacks = [...profileForm.enabled_source_packs]
  if (enabledSourcePacks.length === 0 && Object.keys(customSourcePacks).length === 0) {
    message.warning('请选择来源')
    return
  }
  const existingSourcePolicy = profileEditor.mode === 'edit'
    ? { ...(selectedProfile.value?.source_policy || {}) }
    : {}
  const payload = {
    profile_id: profileForm.profile_id,
    name: profileForm.name,
    description: profileForm.description,
    // Keep flattened fields for older services and existing topic recognition.
    // New collection uses watch_directions as independent search passes.
    target_topics: watchDirectionTerms('topics_text'),
    keywords: watchDirectionTerms('keywords_text'),
    watch_directions: profileForm.watch_directions.map((direction, index) => ({
      direction_id: direction.direction_id || `direction-${index + 1}`,
      name: String(direction.name || '').trim() || `方向 ${index + 1}`,
      target_topics: lines(direction.topics_text),
      keywords: lines(direction.keywords_text),
      enabled: direction.enabled !== false
    })).filter((direction) => direction.target_topics.length || direction.keywords.length),
    entities: entityLines(profileForm.entities_text).map(parseEntityLine).filter(Boolean),
    alias_map: aliasMap,
    entity_type_hints: entityTypeHints,
    excluded_terms: lines(profileForm.excluded_terms_text),
    languages: lines(profileForm.languages_text),
    freshness_hours: Number(profileForm.freshness_hours || 72) || 72,
    max_items: profileForm.max_items || 80,
    kb_export_enabled: profileForm.kb_export_enabled,
    auto_parse_kb: profileForm.auto_parse_kb,
    source_policy: {
      ...existingSourcePolicy,
      enabled_source_packs: enabledSourcePacks,
      custom_source_packs: customSourcePacks,
      auto_parse_kb: profileForm.auto_parse_kb,
      content_fetch_enabled: profileForm.content_fetch_enabled,
      model_report_enabled: profileForm.model_report_enabled,
      region_balance: true,
      domestic_ratio: Number(profileForm.domestic_ratio) || 0.5,
      topic_zh: profileForm.topic_zh || existingSourcePolicy.topic_zh || '',
      topic_en: profileForm.topic_en || existingSourcePolicy.topic_en || '',
      google_news_locales: ['zh-CN', 'en']
    }
  }
  try {
    savingProfile.value = true
    const result = profileEditor.mode === 'create'
      ? await createTopicNewsProfile(payload)
      : await updateTopicNewsProfile(profileForm.profile_id, payload)
    await saveSourceHubProfile({
      goal: profileForm.global_goal,
      interests: splitCsv(profileForm.global_interests_text),
      core_interests: splitCsv(profileForm.global_interests_text),
      exclude_topics: splitCsv(profileForm.global_exclude_text)
    })
    selectedProfileId.value = result?.profile?.profile_id || selectedProfileId.value
    closeProfileEditor()
    await loadProfiles()
    await refreshData()
    message.success('已保存')
  } catch (error) {
    message.error('保存失败')
  } finally {
    savingProfile.value = false
  }
}

const articleEntities = (article) => {
  const blocked = new Set([
    String(article?.source || '').trim().toLowerCase(),
    'ai',
    'news',
    'article',
    'rss'
  ].filter(Boolean))
  const names = (article?.entity_mentions || [])
    .map((item) => item?.canonical_name || item?.entity_name || '')
    .map((item) => String(item || '').trim())
    .filter((item) => item && !blocked.has(item.toLowerCase()) && item.length <= 48)
  return [...new Set(names)].slice(0, 5)
}

const setEntityFilter = async (entityName) => {
  filters.entity = entityName || ''
  activeView.value = 'articles'; researchSub.value = 'articles'
  await refreshData()
}

const setKeywordFilter = async (keyword) => {
  filters.q = keyword || ''
  activeView.value = 'articles'; researchSub.value = 'articles'
  await refreshData()
}

const sourceLayerLabel = (layer) => {
  const map = {
    topic_news_entity_day: '实体日期',
    topic_news_cluster: '事件簇',
    topic_news_article: '文章',
    topic_news_kb: '资料库'
  }
  return map[String(layer || '')] || '结果'
}

const searchResultKey = (item) =>
  [
    item?.source_layer || 'result',
    item?.cluster_id || '',
    item?.article_id || '',
    item?.entity || '',
    item?.date || '',
    item?.source || ''
  ].join(':')

const smartResultText = (item) => {
  const text = String(item?.text || '').trim()
  if (text) return text.length > 360 ? `${text.slice(0, 360)}...` : text
  const articleTitles = (item?.articles || [])
    .map((article) => article?.title || '')
    .filter(Boolean)
    .slice(0, 3)
    .join('；')
  return articleTitles || item?.source || ''
}

const smartResultEntities = (item) => {
  const direct = Array.isArray(item?.entities) ? item.entities : []
  const articleEntities = (item?.articles || [])
    .flatMap((article) => article?.entity_mentions || [])
    .map((mention) => mention?.canonical_name || mention?.entity_name || '')
  return [...new Set([...direct, ...articleEntities].map((value) => String(value || '').trim()).filter(Boolean))].slice(0, 6)
}

const smartResultFile = (item) => {
  if (item?.source_markdown_path) return item.source_markdown_path
  if (item?.source_file_path) return item.source_file_path
  if (Array.isArray(item?.source_markdown_paths) && item.source_markdown_paths[0]) return item.source_markdown_paths[0]
  if (Array.isArray(item?.source_file_paths) && item.source_file_paths[0]) return item.source_file_paths[0]
  return ''
}

const runStatusLabel = (job) => {
  const status = String(job?.status || '')
  const phase = String(job?.phase || '')
  const messageText = String(job?.message || '')
  if (status === 'queued') return messageText || '已排队'
  if (status === 'running') return messageText || `处理中：${phase || 'running'}`
  if (status === 'completed') {
    const run = job?.run || {}
    return `完成：${run.article_count || 0} 篇，${run.cluster_count || 0} 个事件`
  }
  if (status === 'failed') return job?.error || messageText || '采集失败'
  return messageText || status || ''
}

const revealFile = async (path) => {
  if (!path) return
  try {
    await revealTopicNewsFile({ path })
    message.success('已请求定位文件')
  } catch (error) {
    message.error('定位文件失败')
  }
}

const formatTime = (value) => {
  if (!value) return '未标注时间'
  const raw = String(value).trim()
  const parsed = new Date(raw)
  if (Number.isNaN(parsed.getTime())) {
    return raw.replace('T', ' ').replace(/(\+\d{2}:\d{2}|Z)$/, '')
  }
  const pad = (n) => String(n).padStart(2, '0')
  return `${parsed.getFullYear()}-${pad(parsed.getMonth() + 1)}-${pad(parsed.getDate())} ${pad(parsed.getHours())}:${pad(parsed.getMinutes())}`
}

const formatWindow = (start, end) => {
  const left = start ? formatTime(start) : '未标注开始'
  const right = end ? formatTime(end) : '未标注结束'
  return `窗口：${left} 至 ${right}`
}

const formatScore = (value, asRatio = false) => {
  const number = Number(value)
  if (!Number.isFinite(number)) return asRatio ? '0%' : '0.00'
  if (asRatio) {
    // personalization_score is 0..1
    const pct = number <= 1.5 ? number * 100 : number
    return `${Math.round(Math.max(0, Math.min(100, pct)))}%`
  }
  return number.toFixed(2)
}

const barWidth = (count, max) => `${Math.max(6, Math.round((Number(count) || 0) / Math.max(1, Number(max) || 1) * 100))}%`


const splitCsv = (text) =>
  String(text || '')
    .split(/[,，\n]/)
    .map((p) => p.trim())
    .filter(Boolean)

const domainLabel = (domain) => {
  const map = {
    ai: '人工智能',
    tech: '科技',
    finance: '财经',
    energy: '能源',
    science: '科学',
    sports: '体育',
    policy: '政策',
    world: '国际',
    general: '综合'
  }
  return map[String(domain || '')] || domain || ''
}


const renderResearchCharts = async () => {
  if (activeView.value !== 'stats') return
  await nextTick()
  const dailyRows = Array.isArray(stats.value?.daily) ? stats.value.daily : []
  const sourceRows = Array.isArray(stats.value?.sources) ? stats.value.sources.slice(0, 12) : []
  if (dailyChartRef.value && dailyRows.length) {
    dailyChart = dailyChart || echarts.init(dailyChartRef.value)
    dailyChart.setOption({
      grid: { left: 36, right: 14, top: 18, bottom: 28 },
      tooltip: { trigger: 'axis' },
      xAxis: { type: 'category', data: dailyRows.map((row) => row.date), axisLabel: { color: '#5d6b74', fontSize: 10 } },
      yAxis: { type: 'value', axisLabel: { color: '#5d6b74', fontSize: 10 }, splitLine: { lineStyle: { color: 'rgba(70,81,89,.12)' } } },
      series: [{ type: 'line', smooth: true, symbolSize: 6, data: dailyRows.map((row) => row.count), lineStyle: { color: '#3f6c8b', width: 2 }, itemStyle: { color: '#a8843f' }, areaStyle: { color: 'rgba(63,108,139,.12)' } }]
    }, true)
  }
  if (sourceChartRef.value && sourceRows.length) {
    sourceChart = sourceChart || echarts.init(sourceChartRef.value)
    const rows = [...sourceRows].reverse()
    sourceChart.setOption({
      grid: { left: 104, right: 18, top: 10, bottom: 16 },
      tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
      xAxis: { type: 'value', axisLabel: { color: '#5d6b74', fontSize: 10 }, splitLine: { lineStyle: { color: 'rgba(70,81,89,.12)' } } },
      yAxis: { type: 'category', data: rows.map((row) => row.name), axisLabel: { color: '#5d6b74', fontSize: 10 } },
      series: [{ type: 'bar', data: rows.map((row) => row.count), itemStyle: { color: '#a8843f', borderRadius: [0, 2, 2, 0] }, barMaxWidth: 14 }]
    }, true)
  }
}

watch([() => stats.value, () => activeView.value], renderResearchCharts, { deep: true })
const resizeCharts = () => { dailyChart?.resize(); sourceChart?.resize() }
if (typeof window !== 'undefined') window.addEventListener('resize', resizeCharts)

onMounted(async () => {
  filters.date = String(route.query.date || '') || today()
  filters.q = String(route.query.q || '')
  filters.entity = String(route.query.entity || '')
  await Promise.all([loadSourcePacks(), loadProfiles()])
  await refreshData()
})

onUnmounted(() => {
  if (typeof window !== 'undefined') window.removeEventListener('resize', resizeCharts)
  dailyChart?.dispose(); sourceChart?.dispose(); dailyChart = null; sourceChart = null
  clearPollTimer()
})
</script>

<style scoped>
.topic-news-view {
  --bg-main: #0b1118;
  --bg-panel: #111b28;
  --line: rgba(126, 149, 181, 0.28);
  --line-strong: rgba(72, 190, 213, 0.48);
  --text-main: #e0ebf7;
  --text-soft: #b7c7d9;
  --text-dim: #8195ad;
  --accent: #38c7d7;
  display: flex;
  flex-direction: column;
  /* The page owns its own scroll: stay inside one viewport instead of letting
     the document grow longer than the window. */
  height: calc(100vh - 24px);
  max-height: calc(100vh - 24px);
  min-height: 0;
  color: var(--text-main);
  background: linear-gradient(180deg, #0b1118, #101824);
  overflow: hidden;
}

.tn-chrome {
  flex: 0 0 auto;
  display: flex;
  align-items: flex-start;
  gap: 12px;
  padding: 10px 14px 8px;
  border-bottom: 1px solid var(--line);
  background: rgba(12, 20, 32, 0.94);
}

.profile-rail {
  flex: 1 1 auto;
  min-width: 0;
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
}

.profile-chip {
  max-width: 220px;
  border: 1px solid rgba(118, 163, 221, 0.28);
  border-radius: 999px;
  background: rgba(21, 35, 58, 0.75);
  color: var(--text-soft);
  padding: 6px 12px;
  text-align: left;
  cursor: pointer;
  display: inline-flex;
  flex-direction: column;
  gap: 1px;
}

.profile-chip:hover,
.profile-chip.active {
  border-color: rgba(102, 207, 251, 0.85);
  background: rgba(24, 56, 86, 0.95);
  color: #eef7ff;
}

.profile-chip.add {
  width: 36px;
  height: 36px;
  padding: 0;
  align-items: center;
  justify-content: center;
  font-size: 20px;
  border-radius: 10px;
}

.chip-name {
  font-size: 13px;
  font-weight: 700;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.chip-pack {
  font-size: 10px;
  color: #8fdcff;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.global-interest-card,
.direction-editor {
  display: flex;
  flex-direction: column;
  gap: 9px;
  padding: 10px;
  border: 1px solid rgba(102, 207, 251, 0.22);
  border-radius: 10px;
  background: rgba(15, 33, 51, 0.46);
}

.global-interest-card label,
.direction-card label {
  margin: 0;
}

.direction-hint {
  margin: -2px 0 2px;
  color: var(--text-dim);
  font-size: 12px;
  line-height: 1.55;
}

.direction-card {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 10px;
  border: 1px solid rgba(126, 149, 181, 0.28);
  border-radius: 8px;
  background: rgba(10, 20, 32, 0.48);
}

.direction-card-head {
  display: flex;
  align-items: center;
  gap: 8px;
}

.direction-card-head > input {
  min-width: 0;
  flex: 1;
}

.text-danger {
  border: 0;
  padding: 2px 0;
  color: #ff9a9a;
  background: transparent;
  cursor: pointer;
}

.text-danger:disabled {
  cursor: not-allowed;
  color: var(--text-dim);
}

.rail-empty {
  color: var(--text-dim);
  font-size: 12px;
}

.chrome-actions {
  flex: 0 0 auto;
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  justify-content: flex-end;
}

.run-option-band {
  flex: 0 0 auto;
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  align-items: center;
  padding: 8px 14px;
  border-bottom: 1px solid var(--line);
  background: rgba(14, 24, 36, 0.9);
}

.tn-hero {
  flex: 0 0 auto;
  display: flex;
  justify-content: space-between;
  gap: 12px;
  padding: 14px 16px 10px;
}

.tn-hero h1 {
  margin: 4px 0 0;
  font-size: 22px;
  color: #eef7ff;
}

.tn-hero p {
  margin: 6px 0 0;
  color: var(--text-dim);
  font-size: 13px;
  max-width: 720px;
}

.eyebrow {
  color: var(--accent);
  font-size: 12px;
  font-weight: 800;
}

.meta-row {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 10px;
  align-items: center;
}

.meta-badge {
  padding: 2px 8px;
  border-radius: 999px;
  background: linear-gradient(135deg, #48bed5, #7ee0a8);
  color: #0b1118;
  font-size: 11px;
  font-weight: 700;
}

.meta-line {
  font-size: 12px;
  color: var(--text-soft);
  padding: 2px 8px;
  border-radius: 6px;
  background: rgba(56, 199, 215, 0.08);
  border: 1px solid rgba(56, 199, 215, 0.18);
}

.meta-line.en {
  opacity: 0.9;
}

.empty-title {
  margin-bottom: 12px;
  color: var(--text-dim);
}

.hero-status {
  align-self: flex-start;
  font-size: 12px;
  color: #9fe8f2;
  max-width: 280px;
}

.main-tabs {
  flex: 0 0 auto;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  padding: 0 14px 10px;
  border-bottom: 1px solid var(--line);
}

.main-tab {
  border: 1px solid transparent;
  background: transparent;
  color: var(--text-dim);
  padding: 7px 14px;
  border-radius: 8px;
  cursor: pointer;
  font-weight: 700;
}

.main-tab.active {
  color: #eef7ff;
  border-color: rgba(72, 190, 213, 0.45);
  background: rgba(24, 48, 68, 0.9);
}

.tab-tools {
  margin-left: auto;
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
}

.date-inline {
  display: inline-flex;
  gap: 6px;
  align-items: center;
  color: var(--text-dim);
  font-size: 12px;
}

.date-inline input,
.research-search,
.research-select {
  background: rgba(12, 22, 34, 0.95);
  border: 1px solid var(--line);
  border-radius: 8px;
  color: var(--text-main);
  padding: 4px 8px;
  font-size: 12px;
}

.research-search {
  width: 160px;
}

.research-subtabs {
  flex: 0 0 auto;
  display: flex;
  gap: 6px;
  padding: 8px 14px;
  border-bottom: 1px solid rgba(126, 149, 181, 0.16);
  background: rgba(10, 16, 24, 0.55);
}

.subtab {
  border: none;
  background: transparent;
  color: var(--text-dim);
  padding: 4px 10px;
  border-radius: 6px;
  cursor: pointer;
  font-size: 12px;
}

.subtab.active {
  color: #9fe8f2;
  background: rgba(56, 199, 215, 0.12);
}

.research-extra {
  margin-left: auto;
}

.content-area {
  flex: 1 1 auto;
  min-height: 0;
  overflow: auto;
  padding: 12px 16px 20px;
}

.result-head,
.result-actions,
.section-heading,
.signal-meta,
.article-top,
.article-actions,
.article-meta {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.result-head {
  margin-bottom: 10px;
  color: var(--text-soft);
  font-size: 13px;
}

.intent-band {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 12px;
  align-items: center;
}

.intent-chip {
  padding: 4px 10px;
  border-radius: 999px;
  border: 1px solid rgba(72, 190, 213, 0.28);
  background: rgba(24, 42, 58, 0.9);
  color: var(--text-soft);
  font-size: 12px;
}

.intent-chip.goal {
  border-color: rgba(255, 196, 96, 0.4);
  color: #ffd28a;
}

.intent-edit {
  border: none;
  background: transparent;
  color: #7cd8ff;
  font-size: 12px;
  cursor: pointer;
  text-decoration: underline;
}

.recommend-list,
.event-list,
.article-list,
.signal-list,
.smart-result-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.recommend-card,
.event-item,
.article-card,
.signal-item,
.smart-result-card,
.report-summary-panel,
.report-section,
.stat-tile,
.chart-panel {
  border: 1px solid rgba(118, 163, 221, 0.24);
  border-radius: 10px;
  background: rgba(21, 32, 47, 0.88);
  padding: 14px;
}

.recommend-card {
  display: grid;
  grid-template-columns: 36px minmax(0, 1fr);
  gap: 12px;
  align-items: start;
  cursor: pointer;
  transition: border-color 0.15s ease, background 0.15s ease;
}

.recommend-card:hover,
.recommend-card.open,
.job-card.clickable:hover,
.job-card.open {
  border-color: rgba(102, 207, 251, 0.75);
  background: rgba(24, 42, 62, 0.95);
}

.rec-summary {
  margin: 0 0 8px;
  color: #c5d5e8;
  font-size: 13px;
  line-height: 1.5;
}

.score-pill {
  color: #9fe8f2 !important;
  font-weight: 700;
}

.row-label {
  font-size: 11px;
  color: var(--text-dim);
  margin-right: 2px;
}

.source-row,
.topic-row {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  align-items: center;
  margin-top: 8px;
}

.source-row.wrap,
.topic-row.wrap {
  margin-top: 6px;
}

.source-tag,
.topic-tag,
.more-tag {
  display: inline-flex;
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 11px;
  border: 1px solid rgba(118, 163, 221, 0.28);
  background: rgba(16, 28, 42, 0.9);
  color: var(--text-soft);
}

.topic-tag.domain {
  border: none;
  color: #0b1118;
  background: linear-gradient(135deg, #48bed5, #7ee0a8);
  font-weight: 700;
}

.topic-tag.soft {
  color: #b7d9f0;
  border-color: rgba(143, 220, 255, 0.25);
}

.more-tag {
  color: var(--text-dim);
}

.card-hint {
  margin-top: 8px;
  font-size: 11px;
  color: var(--text-dim);
}

.detail-drawer {
  width: min(560px, 100vw);
  height: 100%;
  background: #0f1824;
  border-left: 1px solid var(--line);
  display: flex;
  flex-direction: column;
  box-shadow: -12px 0 40px rgba(0, 0, 0, 0.35);
}

.detail-body {
  gap: 14px;
}

.detail-block h4 {
  margin: 0 0 8px;
  color: #eef7ff;
  font-size: 13px;
}

.detail-block p {
  margin: 0;
  color: #d5e3f2;
  font-size: 13px;
  line-height: 1.6;
}

.detail-article-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.detail-article {
  border: 1px solid rgba(118, 163, 221, 0.2);
  border-radius: 8px;
  padding: 10px;
  background: rgba(12, 22, 34, 0.75);
}

.detail-article h5 {
  margin: 0 0 6px;
  color: #eef7ff;
  font-size: 13px;
  line-height: 1.4;
}

.detail-article p {
  margin: 6px 0;
  font-size: 12px;
  color: var(--text-soft);
}

.meta-times {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  color: var(--text-dim);
  font-size: 12px;
}

.collect-layout {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.collect-summary {
  display: grid;
  grid-template-columns: repeat(4, minmax(120px, 1fr));
  gap: 10px;
}

.collect-summary .stat-tile em {
  display: block;
  margin-top: 4px;
  color: var(--text-dim);
  font-size: 11px;
  font-style: normal;
}

.collect-panels {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px;
}

.collect-panel {
  border: 1px solid rgba(118, 163, 221, 0.22);
  border-radius: 10px;
  background: rgba(16, 26, 38, 0.75);
  padding: 12px;
  min-height: 200px;
}

.collect-panel h3 {
  margin: 0 0 10px;
  font-size: 14px;
  color: #eef7ff;
}

.job-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  max-height: 520px;
  overflow: auto;
}

.job-card {
  border: 1px solid rgba(118, 163, 221, 0.2);
  border-radius: 8px;
  background: rgba(12, 22, 34, 0.8);
  padding: 10px;
}

.job-card.clickable {
  cursor: pointer;
}

.job-top {
  display: flex;
  justify-content: space-between;
  gap: 8px;
  align-items: center;
}

.job-top strong {
  color: #eef7ff;
  font-size: 12px;
  word-break: break-all;
}

.job-card p {
  margin: 6px 0;
  color: var(--text-soft);
  font-size: 12px;
}

.job-status {
  flex: 0 0 auto;
  font-size: 11px;
  padding: 2px 8px;
  border-radius: 999px;
  border: 1px solid rgba(118, 163, 221, 0.28);
  color: var(--text-soft);
  text-transform: lowercase;
}

.job-status.status-completed {
  color: #7ee0a8;
  border-color: rgba(126, 224, 168, 0.4);
}

.job-status.status-running,
.job-status.status-queued {
  color: #7cd8ff;
  border-color: rgba(124, 216, 255, 0.4);
}

.job-status.status-failed {
  color: #ff9b9b;
  border-color: rgba(255, 155, 155, 0.4);
}

.run-detail {
  margin-top: 8px;
  padding-top: 8px;
  border-top: 1px dashed rgba(118, 163, 221, 0.22);
}

.mini-json {
  margin: 0;
  padding: 8px;
  border-radius: 8px;
  background: rgba(6, 12, 20, 0.85);
  color: #b7d0e8;
  font-size: 11px;
  overflow: auto;
  max-height: 180px;
}

@media (max-width: 900px) {
  .collect-summary,
  .collect-panels {
    grid-template-columns: 1fr;
  }
}

.recommend-rank {
  width: 28px;
  height: 28px;
  border-radius: 8px;
  display: grid;
  place-items: center;
  font-weight: 700;
  font-size: 13px;
  color: #0b1118;
  background: linear-gradient(135deg, #48bed5, #7ee0a8);
}

.recommend-body h3,
.event-item h3,
.article-card h3,
.smart-result-card h3 {
  margin: 0 0 8px;
  color: #f0f7ff;
  font-size: 15px;
  line-height: 1.4;
}

.signal-meta,
.article-meta {
  justify-content: flex-start;
  flex-wrap: wrap;
  color: var(--text-dim);
  font-size: 12px;
}

.reason-row,
.entity-row {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 8px;
}

.reason-tag {
  padding: 2px 8px;
  border-radius: 6px;
  background: rgba(56, 199, 215, 0.12);
  border: 1px solid rgba(56, 199, 215, 0.28);
  color: #9fe8f2;
  font-size: 11px;
}

.entity-row button {
  border: 1px solid rgba(118, 163, 221, 0.28);
  background: rgba(16, 28, 42, 0.9);
  color: var(--text-soft);
  border-radius: 999px;
  padding: 2px 8px;
  font-size: 11px;
  cursor: pointer;
}

.entity-row.compact {
  margin-top: 6px;
}

.warn-line,
.window-line,
.hint {
  margin-top: 10px;
  color: #c9a46a;
  font-size: 12px;
}

.hint {
  color: var(--text-dim);
  margin: 0 0 12px;
}

.loading-block,
.empty-block {
  padding: 28px 12px;
  color: var(--text-dim);
  text-align: center;
}

.empty-block.compact {
  padding: 12px 4px;
  text-align: left;
}

.report-layout {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.report-columns {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px;
}

.section-heading h3,
.report-summary-panel h3,
.chart-panel h3 {
  margin: 0;
  color: #f0f7ff;
  font-size: 15px;
}

.report-summary-panel p,
.article-summary,
.smart-result-card p {
  margin: 8px 0 0;
  color: #d5e3f2;
  font-size: 13px;
  line-height: 1.6;
}

.plain-list {
  margin: 8px 0 0;
  padding-left: 18px;
  color: var(--text-soft);
}

.source-link {
  color: #7cd8ff;
  font-size: 12px;
}

.stats-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(100px, 1fr));
  gap: 10px;
  margin-bottom: 12px;
}

.stat-tile span {
  color: var(--text-dim);
  font-size: 12px;
}

.stat-tile strong {
  display: block;
  margin-top: 6px;
  font-size: 22px;
  color: #eef7ff;
}

.chart-canvas { width: 100%; height: 250px; }
.chart-panel.wide { grid-column: 1 / -1; }
.charts-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px;
}

.bar-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-top: 10px;
}

.bar-row {
  display: grid;
  grid-template-columns: 90px 1fr 36px;
  gap: 8px;
  align-items: center;
  font-size: 12px;
  color: var(--text-soft);
}

.bar-track {
  height: 8px;
  border-radius: 99px;
  background: rgba(255, 255, 255, 0.06);
  overflow: hidden;
}

.bar-track i {
  display: block;
  height: 100%;
  background: linear-gradient(90deg, #38c7d7, #58d39a);
}

.entity-stat-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin-top: 10px;
}

.entity-stat-list button {
  display: flex;
  justify-content: space-between;
  border: 1px solid rgba(118, 163, 221, 0.2);
  background: rgba(12, 22, 34, 0.7);
  color: var(--text-soft);
  border-radius: 8px;
  padding: 8px 10px;
  cursor: pointer;
}

.toggle-row {
  display: flex;
  align-items: center;
  gap: 8px;
  color: var(--text-soft);
  font-size: 13px;
}

.toggle-row.inline {
  margin: 0;
}

.run-status-line {
  font-size: 12px;
  color: #9fe8f2;
}

/* Drawer / modals */
.drawer-mask {
  position: fixed;
  inset: 0;
  z-index: 40;
  background: rgba(4, 8, 14, 0.62);
  display: flex;
  justify-content: flex-end;
}

.config-drawer,
.portrait-modal {
  width: min(520px, 100vw);
  height: 100%;
  background: #0f1824;
  border-left: 1px solid var(--line);
  display: flex;
  flex-direction: column;
  box-shadow: -12px 0 40px rgba(0, 0, 0, 0.35);
}

.portrait-modal {
  width: min(440px, 100vw);
}

.drawer-head {
  flex: 0 0 auto;
  display: flex;
  justify-content: space-between;
  gap: 12px;
  padding: 16px 16px 10px;
  border-bottom: 1px solid var(--line);
}

.drawer-head h2 {
  margin: 0;
  font-size: 18px;
  color: #eef7ff;
}

.drawer-head p {
  margin: 4px 0 0;
  color: var(--text-dim);
  font-size: 12px;
}

.icon-button {
  width: 32px;
  height: 32px;
  border: 1px solid var(--line);
  border-radius: 8px;
  background: rgba(14, 26, 44, 0.9);
  color: #d7ecff;
  cursor: pointer;
  font-size: 18px;
}

.step-tabs {
  flex: 0 0 auto;
  display: flex;
  gap: 6px;
  padding: 10px 14px;
  border-bottom: 1px solid rgba(126, 149, 181, 0.16);
}

.step-tabs button {
  flex: 1;
  border: 1px solid transparent;
  background: rgba(16, 28, 42, 0.7);
  color: var(--text-dim);
  border-radius: 8px;
  padding: 8px;
  cursor: pointer;
  font-size: 12px;
  font-weight: 700;
}

.step-tabs button.on {
  color: #eef7ff;
  border-color: rgba(72, 190, 213, 0.45);
  background: rgba(24, 48, 68, 0.95);
}

.drawer-body {
  flex: 1 1 auto;
  min-height: 0;
  overflow: auto;
  padding: 14px 16px 20px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.step-panel {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.drawer-body label,
.step-panel label {
  display: flex;
  flex-direction: column;
  gap: 6px;
  color: var(--text-dim);
  font-size: 12px;
}

.drawer-body input,
.drawer-body textarea,
.step-panel input,
.step-panel textarea {
  border: 1px solid var(--line);
  border-radius: 8px;
  background: rgba(10, 18, 28, 0.95);
  color: var(--text-main);
  padding: 8px 10px;
  font-size: 13px;
}

.drawer-foot {
  flex: 0 0 auto;
  display: flex;
  gap: 8px;
  align-items: center;
  padding: 12px 16px;
  border-top: 1px solid var(--line);
  background: rgba(12, 20, 30, 0.95);
}

.foot-spacer {
  flex: 1;
}

.profile-ai-draft,
.bilingual-card {
  border: 1px solid rgba(118, 163, 221, 0.22);
  border-radius: 10px;
  padding: 12px;
  background: rgba(16, 28, 42, 0.7);
}

.section-title-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
  color: var(--text-soft);
  font-size: 13px;
  font-weight: 700;
}

.profile-ai-status {
  margin-top: 8px;
  color: #9fe8f2;
  font-size: 12px;
}

.source-pack-generate-row {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  align-items: center;
}

.source-pack-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  max-height: 280px;
  overflow: auto;
}

.source-pack-option {
  display: grid;
  grid-template-columns: 18px 1fr;
  gap: 8px;
  padding: 10px;
  border-radius: 8px;
  border: 1px solid rgba(118, 163, 221, 0.2);
  background: rgba(12, 22, 34, 0.75);
  cursor: pointer;
}

.source-pack-option.selected {
  border-color: rgba(72, 190, 213, 0.55);
}

.source-pack-copy {
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
}

.source-pack-copy strong {
  color: #eef7ff;
  font-size: 13px;
}

.source-pack-copy span,
.source-pack-copy em {
  color: var(--text-dim);
  font-size: 11px;
  font-style: normal;
}

.pack-badge {
  display: inline-block;
  margin-left: 6px;
  padding: 0 6px;
  border-radius: 999px;
  font-size: 10px;
  font-style: normal;
  color: #0b1118;
  background: linear-gradient(135deg, #48bed5, #7ee0a8);
}

.advanced-source-editor summary {
  cursor: pointer;
  color: #8fdcff;
  font-size: 12px;
  margin-bottom: 8px;
}

.modal-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
}

.ratio-field input[type='range'] {
  width: 100%;
}

.source-pack-loading {
  color: var(--text-dim);
  font-size: 12px;
}

.smart-result-head {
  display: flex;
  justify-content: space-between;
  color: var(--text-dim);
  font-size: 12px;
  margin-bottom: 6px;
}

@media (max-width: 900px) {
  .report-columns,
  .charts-grid {
    grid-template-columns: 1fr;
  }
  .tn-chrome {
    flex-direction: column;
  }
  .chrome-actions {
    width: 100%;
  }
  .config-drawer,
  .portrait-modal {
    width: 100vw;
  }
}


/* Left theme rail + right content. The old header becomes layout-only. */
.topic-news-view {
  display: grid;
  grid-template-columns: 280px minmax(0, 1fr);
  gap: 0 18px;
  align-items: start;
}
.tn-chrome { display: contents; }
.profile-rail {
  grid-column: 1;
  grid-row: 1 / span 40;
  position: sticky;
  top: 12px;
  align-self: start;
  display: flex;
  flex-direction: column;
  align-items: stretch;
  gap: 10px;
  padding: 12px;
  border: 1px solid rgba(var(--command-gold-rgb), 0.28);
  border-radius: 4px;
  background: rgba(255, 255, 255, 0.55);
}
.profile-chip {
  width: 100%;
  max-width: none;
  border-radius: 4px;
  padding: 12px 13px;
  align-items: flex-start;
}
.profile-chip .chip-name { font-size: 14px; font-weight: 700; }
.profile-chip .chip-pack { font-size: 11px; opacity: 0.8; }
.profile-chip.add { align-items: center; justify-content: center; min-height: 42px; }
.chrome-actions {
  grid-column: 2;
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  padding: 2px 0 8px;
}
.topic-news-view > :not(.profile-rail):not(.tn-chrome):not(.tn-page-header) { grid-column: 2; }
@media (max-width: 980px) {
  .topic-news-view { grid-template-columns: 1fr; }
  .profile-rail { grid-column: 1; grid-row: auto; position: static; flex-direction: row; flex-wrap: wrap; }
  .profile-chip { width: auto; min-width: 150px; }
  .chrome-actions, .topic-news-view > :not(.profile-rail):not(.tn-chrome) { grid-column: 1; }
}


/* Research dashboard follows the silver theme instead of the old navy tiles. */
.stats-area .stat-tile,
.stats-area .chart-panel {
  background: rgba(255, 255, 255, 0.62);
  border-color: rgba(var(--command-gold-rgb), 0.28);
  color: var(--command-ink);
}
.stats-area .chart-panel h3 { color: var(--command-ink); }
.stats-area .stat-tile span { color: var(--command-ink-soft); }
.stats-area .stat-tile strong { color: var(--command-ink); }


.stats-area .entity-stat-list button {
  background: rgba(255, 255, 255, 0.62);
  border-color: rgba(var(--command-gold-rgb), 0.24);
  color: var(--command-ink);
}
.stats-area .entity-stat-list button b { color: #8a6a2e; }


.stats-note { margin: 0 0 8px; font-size: 11px; color: var(--command-ink-soft); }


.topic-news-view > .tn-page-header {
  grid-column: 1 / -1;
  display: flex;
  align-items: center;
  gap: 12px;
  min-height: 62px;
  padding: 10px 14px;
  margin-bottom: 8px;
  border-bottom: 1px solid rgba(var(--command-gold-rgb), 0.26);
  background: linear-gradient(180deg, rgba(255, 255, 255, 0.62), rgba(255, 255, 255, 0.34));
}
.tn-brand { display: flex; align-items: center; gap: 10px; }
.tn-sigil {
  width: 32px; height: 32px; display: grid; place-items: center;
  border-radius: 3px; border: 1px solid rgba(var(--command-gold-rgb), 0.5);
  color: #765318; background: rgba(255, 255, 255, 0.65); font-weight: 800;
}
.tn-brand-copy { display: flex; flex-direction: column; line-height: 1.15; }
.tn-brand-copy b { font-size: 14px; color: var(--command-ink); }
.tn-brand-copy small { font-size: 9px; letter-spacing: 0.12em; color: var(--command-ink-soft); }
.tn-header-profile { margin-left: auto; font-size: 12px; color: var(--command-ink-soft); }
.profile-rail { grid-row: 2 / span 40; }


/* New-topic drawer: silver material instead of the old navy panel. */
.config-drawer,
.portrait-modal {
  background: linear-gradient(180deg, #f7f9f9, #e8ecec);
  border-left: 1px solid rgba(var(--command-gold-rgb), 0.42);
  color: var(--command-ink);
  box-shadow: -12px 0 36px rgba(45, 55, 60, 0.18);
}
.drawer-head { border-bottom-color: rgba(var(--command-gold-rgb), 0.24); }
.drawer-head h2 { color: var(--command-ink); }
.drawer-head p { color: var(--command-ink-soft); }
.icon-button {
  background: rgba(255, 255, 255, 0.7);
  color: var(--command-ink);
  border-color: rgba(var(--command-gold-rgb), 0.3);
}
.step-tabs { border-bottom-color: rgba(var(--command-gold-rgb), 0.22); }
.step-tabs button {
  background: rgba(255, 255, 255, 0.5);
  color: var(--command-ink-soft);
  border-color: rgba(var(--command-gold-rgb), 0.2);
}
.step-tabs button.on {
  color: var(--command-ink);
  border-color: rgba(var(--command-blue-rgb), 0.5);
  background: rgba(var(--command-blue-rgb), 0.12);
}
.drawer-body label,
.step-panel label,
.toggle-row { color: var(--command-ink-soft); }
.drawer-body input,
.drawer-body textarea,
.drawer-body select,
.step-panel input,
.step-panel textarea,
.step-panel select {
  background: #ffffff;
  color: #24313c;
  border-color: rgba(70, 81, 89, 0.28);
}
.drawer-body input::placeholder,
.drawer-body textarea::placeholder { color: #8b969c; }
.profile-ai-draft,
.bilingual-card,
.global-interest-card,
.direction-editor,
.source-pack-option,
.advanced-source-editor {
  background: rgba(255, 255, 255, 0.58);
  border-color: rgba(var(--command-gold-rgb), 0.24);
  color: var(--command-ink);
}
.source-pack-option.selected {
  border-color: rgba(var(--command-blue-rgb), 0.55);
  background: rgba(var(--command-blue-rgb), 0.08);
}
.source-pack-copy em,
.source-pack-loading,
.profile-ai-status { color: var(--command-ink-soft); }
.drawer-foot {
  background: rgba(240, 243, 243, 0.95);
  border-top-color: rgba(var(--command-gold-rgb), 0.24);
}


.create-simple { display: flex; flex-direction: column; gap: 12px; }
.add-source-row { display: grid; grid-template-columns: 120px minmax(0, 1fr) auto; gap: 6px; align-items: center; }
.add-source-row input { min-width: 0; }
.add-source-btn {
  border: 1px solid rgba(var(--command-gold-rgb), 0.4);
  border-radius: 6px; padding: 8px 12px; cursor: pointer;
  color: var(--command-ink); background: rgba(255, 255, 255, 0.7);
}
.create-advanced summary,
.advanced-source-editor summary { color: var(--command-ink); cursor: pointer; font-size: 12px; }
.source-pack-option strong { color: var(--command-ink); }
.source-pack-option em { color: var(--command-ink-soft); }
.profile-ai-status, .source-pack-loading { color: var(--command-ink-soft); }


.drawer-body label > span,
.step-panel label > span,
.drawer-body .section-title-row > span { color: var(--command-ink); font-weight: 600; }
.drawer-body .section-title-row small { color: var(--command-ink-soft); }


.collect-bar {
  display: flex; align-items: center; justify-content: space-between; gap: 12px;
  padding: 9px 11px; margin: 0 0 10px;
  border: 1px solid rgba(var(--command-gold-rgb), 0.26);
  border-radius: 4px; background: rgba(255, 255, 255, 0.55);
}
.collect-copy { display: flex; flex-direction: column; gap: 2px; font-size: 12px; color: var(--command-ink-soft); }
.collect-copy strong { font-size: 13px; color: var(--command-ink); }
.sources-copy { margin: 0 0 10px; font-size: 12px; color: var(--command-ink-soft); }
.sources-page-list { max-height: none; }


.profile-ai-draft textarea {
  display: block;
  width: 100%;
  min-height: 72px;
  box-sizing: border-box;
  resize: vertical;
}


.sources-area .result-head > span { color: var(--command-ink); }


/* Keep the page readable on wide screens and size the drawer from the viewport. */
.topic-news-view { width: 100%; max-width: 1500px; margin: 0 auto; }
.config-drawer { width: clamp(360px, 38vw, 560px); max-width: 92vw; }

</style>

<style lang="less">
/* Source hub still carries its original dark palette.  Repaint the news page
   with the app's light command theme so it stops looking like a different
   product; layout and data density stay unchanged. */
#app .topic-news-view {
  background: var(--tech-app-bg);
  color: var(--command-ink);
}

#app .topic-news-view .tn-chrome {
  background: rgba(255, 255, 255, 0.62);
  border-color: rgba(var(--command-gold-rgb), 0.3);
  color: var(--command-ink);
}

#app .topic-news-view .tn-chrome * {
  color: var(--command-ink);
}

#app .topic-news-view .tn-chrome button,
#app .topic-news-view .tn-chrome .ant-btn {
  background: rgba(255, 255, 255, 0.7);
  border-color: rgba(var(--command-gold-rgb), 0.3);
  color: var(--command-ink);
}

#app .topic-news-view h1,
#app .topic-news-view h2,
#app .topic-news-view h3,
#app .topic-news-view h4,
#app .topic-news-view h5,
#app .topic-news-view .recommend-card h3 {
  color: var(--command-ink);
}

#app .topic-news-view p,
#app .topic-news-view small,
#app .topic-news-view .rec-summary,
#app .topic-news-view .signal-meta span {
  color: var(--command-ink-soft);
}

#app .topic-news-view .recommend-card,
#app .topic-news-view .news-card,
#app .topic-news-view .cluster-card,
#app .topic-news-view .panel {
  background: rgba(255, 255, 255, 0.62);
  border-color: rgba(var(--command-gold-rgb), 0.26);
}

#app .topic-news-view .source-tag,
#app .topic-news-view .more-tag,
#app .topic-news-view .score-pill {
  color: var(--command-ink-soft);
  background: rgba(255, 255, 255, 0.55);
  border-color: rgba(var(--command-gold-rgb), 0.22);
}
</style>
