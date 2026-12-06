# topic-news-report 设计

## 数据流

```text
1. Profile
   用户关注目标：主题、关键词、语言、来源、时间窗口、报告模板
2. Collect
   site_scoped_search + RSS/Atom + 官方源，记录 fetched_at 和源健康
3. Normalize
   标准化 NewsArticle，严格校验 published_at、url、source
4. Cluster
   标题/摘要/实体/向量相似度去重，生成 NewsEventCluster
5. Score
   结合 source tier、corroboration、recency、topic match、用户权重评分
6. Entity Index
   提取任务相关实体，维护 entity -> date -> article/cluster 索引
7. Report
   生成独立 Markdown/JSON/JSONL 资料包和每日报告，所有结论保留 evidence_refs
8. Export
   run 产物落 data/topic_news/runs/；知识库只解析 data/topic_news/exports/ 的独立资料包
```

## 核心 Schema

```text
TopicProfile
- profile_id, name, description
- target_topics[], keywords[], entities[], languages[]
- include_sources[], exclude_sources[], source_policy, connector_policy
- freshness_hours, max_items, report_time, kb_export_enabled, graph_sync_enabled

NewsArticle
- article_id, title, url, source, source_tier
- published_at, fetched_at, language
- snippet, content_excerpt, authors[]
- topic_tags[], entity_mentions[], raw_collector
- freshness_state, confidence, evidence_hash

NewsEventCluster
- cluster_id, profile_id, primary_title, summary
- article_ids[], sources[], source_count
- first_published_at, last_published_at, first_seen_at, last_seen_at
- lifecycle_phase, importance_score, confidence_score
- topic_tags[], entity_mentions[], evidence_refs[]

DailyTopicReport
- report_id, profile_id, report_date, generated_at
- window_start_at, window_end_at
- headline_summary, key_signals[], clusters[], risks[], followups[]
- markdown_path, json_path, export_path, kb_parse_status, graph_sync_status

EntityDayIndex
- profile_id, entity_name, entity_type, date
- article_ids[], cluster_ids[], first_seen_at, last_seen_at
- mention_count, source_count, confidence_score
```

## 独立数据边界

```text
数据 | 位置 | 规则
原始采集 | data/topic_news/runs/<run_id>/raw/ | 不进入日常知识库
标准文章 | data/topic_news/runs/<run_id>/articles.jsonl | 独立保存，可重跑去重
事件簇 | data/topic_news/runs/<run_id>/clusters.json | 独立保存
日报 | data/topic_news/runs/<run_id>/report.md/json | 独立报告文件
知识库资料包 | data/topic_news/exports/<profile_id>/<date>/ | 系统知识库只解析这里
新闻向量索引 | 独立 Milvus collection 或独立 kb_id | 不混用日常知识库 collection
实体日期索引 | data/topic_news/indexes/entity_day.jsonl | 支持实体 + 日期查询
```

## 聚合策略

```text
层级 | 策略 | 说明
硬去重 | URL 规范化、标题规范化、source 后缀剥离 | 避免同源重复
近似去重 | 标题 token/Jaccard、摘要 overlap | 复用 worldmonitor-main 的轻量思想
语义聚类 | 复用本地 embedding 能力 | 国际新闻跨语言时使用
实体辅助 | 组织、产品、模型、技术词、事件名 | 不以国家作为默认聚类键
实体日期索引 | 任务目标实体 + 发布日期 | 支持“某实体某天有哪些文章/事件”
人工可解释 | 每个簇保留来源和匹配原因 | 便于报告审查
```

## 来源策略

```text
优先级 | 连接器 | 用途 | 备注
1 | RSS/Atom 官方源 | 高质量、可定时、时间可靠 | 优先保存源发布时间
2 | RSSHub | 扩展中文站点、新媒体、社媒源 | 可自建实例，避免不稳定公共实例
3 | GDELT DOC/Cloud | 国际新闻、跨语言、全球覆盖 | 可按主题和时间窗口拉取
4 | NewsAPI/Brave News Search | 搜索型补采 | 需要 API key 时做可选配置
5 | SearXNG/site_scoped_search | 本地搜索兜底 | 不作为主链路
6 | 浏览器自动化 | 兜底单源抓取 | 低优先级，避免成本和稳定性问题
```

## 实时性规则

```text
规则 | 处理
无 published_at | 默认不进入日报，可进入失败诊断
未来时间 > 1h | 视为异常时间，剔除
超过 freshness_hours | 非持续事件剔除；持续事件降权
Google News when 查询 | 只作为入口，仍以源发布时间或可解析发布时间为准
同一 URL 重复采集 | 更新 last_seen_at，不重复入库
```

## 知识库和图谱同步

```text
目标 | 方式 | 第一版处理
日报问答 | report.md 写入 exports/ | 系统知识库解析资料包后导入
事件问答 | cluster 摘要写入 exports/events.jsonl | 每个 cluster 一段可检索文本
实体检索 | 组织/产品/技术写入独立 entity_day 索引 | 支持实体 + 日期查询
关注内容查询 | 主管走 web_capability.collect | 查询 topic-news 索引、资料包和可选独立新闻 KB，必要时再联网
事实检索 | 关键事实可写独立新闻 semantic_facts | subject=实体或主题，predicate=reported/announced/affected
关系图谱 | 关系边扩展 | 先不扩展 ENTITY_RELATIONS，避免污染既有 schema
```

## UI 和交互检索

```text
入口 | 行为
主页右侧面板 | 新增“当日收集新闻”，按日期显示每个关注目标组的文章/事件/实体统计和摘要
/topic-news | 管理关注目标组，按天、关键词、关联实体检索新闻摘要，统计/检索视图按钮切换
源文件动作 | UI 只展示摘要；打开/定位按钮指向 data/topic_news/exports/ 下的源文件
交互问答 | 主管提示词动态列出可检索关注组和最近导出日期；“已收集/关注组/专题新闻”走 web_capability.collect
全网新鲜信息 | 用户要求网上最新新闻且未指向已收集资料时仍走 web_capability
```

## 降级和风险

```text
风险 | 处理
搜索服务不可用 | 保存失败状态，允许 RSS/已配置源继续跑
LLM 不可用 | 输出结构化事实报告，不生成长摘要
来源时间不可靠 | 降权并在报告风险中标注
跨语言误聚类 | 需要 evidence_refs 和人工可读匹配原因
知识库未启用 | run 产物仍落盘，KB bridge 返回 status=disabled 并提示 CHACO_ENABLE_KNOWLEDGE_BASE=1
知识库服务不可用 | run 产物仍落盘，记录 kb_sync_status=failed；后续可手动重试入库解析
向量写入后台失败 | sync state 保留 queued/task_id；如果后台 task 状态明确 failed，下一次 sync_export 可重新提交
```

## 第一版取舍

```text
采用 | 原因
后端服务优先 | 先打通采集、报告、沉淀链路
profile 驱动 | 让用户关注目标决定新闻范围
独立资料包 | 避免污染日常知识库和向量库
知识库解析桥接 | 保留后续问答能力
保留结构化 run | 便于重跑、审计和 UI 后续接入

暂缓 | 原因
复杂前端大屏 | 先验证数据质量
国家风险指数 | 与本需求不匹配
自动关系抽取入图 | 当前图谱关系 schema 较窄，先写 semantic_facts
```
## 2026-05-29 质量增强设计补充

```text
环节 | 当前策略
新闻来源 | 新增 google_news_rss，无密钥按 profile 关键词/主题生成 Google News RSS 查询；API key 来源仍保留 NewsAPI/Brave；site_scoped_search 只作兜底。
标准化 | 在 title/url/published_at/time window 之后执行 topic relevance 过滤；低于 source_policy.min_relevance 的条目进入 rejected，不写 articles.jsonl。
评分 | article.confidence 结合 source_tier、collector 类型、topic relevance 和来源完整度生成，供事件簇 confidence 继承。
本地检索 | /api/topic-news/search 与 web_capability.collect 的本地预检先查 export 中的 entity-day、article、cluster，再混合独立新闻 KB 向量命中。
混合召回 | 当 query + KB 同时可用时保留结构化 entity-day 命中和至少一个 topic_news_kb 语义命中，避免单一排序挤掉补充结果。
```

## 2026-05-30 采集来源优化补充

```text
来源 | 当前状态 | 策略
RSS/Atom | 无 key；真实 smoke 可用，个别源会连接重置或空 feed | 默认 AI profile 内置主流 feed；解析前拒绝 HTML/验证码页；跨 feed 取样后按 published_at 排序
RSSHub | 无 key；依赖实例和路由质量 | 只读取 source_policy.rsshub_feed_urls，避免和官方 RSS feed_urls 重复
Google News RSS | 无 key；news.google.com:443 本机连通，真实 smoke 可返回当日英文/中文国际新闻 | 默认使用 google_news_language=en；支持 google_news_queries/trusted_domains；拆分标题中的真实来源
GDELT DOC | 无 key；适合国际覆盖但公共端点可能 429 | 默认注入 freshness 时间窗；作为补充源，429 记录 warning，不阻塞其他来源
NewsAPI | 需要 NEWSAPI_KEY/NEWS_API_KEY | 可选商业源，适合 publishedAt 排序、language 和 domain 过滤
Brave News Search | 需要 BRAVE_SEARCH_API_KEY/BRAVE_API_KEY | 可选搜索 API，适合补 Google/RSS 覆盖盲区
site_scoped_search | 无 key 但依赖本地 SearXNG/搜索配置，真实测试较慢 | 只有主来源无结果时执行；默认最多 12 条
浏览器自动化 | 不作为当前主链路 | 仅保留单站点特殊抓取的后续扩展空间
```

```text
参考 worldmonitor-main 采集思想 | 本模块落地
精选 feed 包 | source_policy.feed_urls/google_news_queries/trusted_domains
Google News RSS gn(q) | GoogleNewsRSSConnector + freshness clause
RSS body sniff | looks_like_rss_xml 拦截 HTML/interstitial
per-feed 失败不中断 | ConnectorResult.warnings 记录，其他 feed 继续
严格日期门槛 | ArticleNormalizer 剔除无日期、未来、过期新闻
站点搜索降级 | searxng_fallback 延后执行，避免拖慢日报主链路
```

## 2026-05-31 来源包结构

```text
目标 | 说明
可选来源包 | RSS/Google News/trusted_domains/tier_map 不直接绑定某个 profile；profile 通过 source_policy.enabled_source_packs 选择包。
默认包 | ai-industry 用于当前 AI 行业日报测试；另预置 tech-general、world-general、finance-markets 作为后续扩展模板。
手工追加 | source_policy.feed_urls/rsshub_feed_urls/google_news_queries 仍保留，作为 profile 的额外来源或覆盖。
自定义包 | source_policy.custom_source_packs 可随 profile 保存自定义包，结构与内置包一致。
采集展开 | resolve_source_policy(source_policy) 将启用包和手工字段合并后供 rss/google/rsshub/normalizer 使用。
UI 扩展 | /api/topic-news/source-packs 返回可选包清单，后续页面可做多选控件。
```

```json
{
  "source_policy": {
    "enabled_source_packs": ["ai-industry"],
    "feed_urls": ["https://custom.example/rss"],
    "rsshub_feed_urls": [],
    "google_news_queries": ["custom query"],
    "custom_source_packs": {
      "local-pack": {
        "feed_urls": ["https://local.example/rss"],
        "google_news_queries": ["local topic"],
        "tier_map": {"local.example": 2}
      }
    }
  }
}
```
