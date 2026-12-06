# topic-news-report 模块概览
//然后下一个需要注意的是agent-dispatce 内
## 模块

- 名称：`topic-news-report`
- 功能边界：专题新闻收集、实时过滤、事件聚合、独立资料包/日报生成、知识库解析桥接。
- UI 部分：主页右侧“当日收集新闻”面板和 `/topic-news` 专题新闻页。
- 状态：`开发中`
- 负责人：项目维护者
- 最后更新：2026-06-07

## 职责

- 管理用户关注目标 profile：主题、关键词、语言、来源、时间窗口。
- 收集实时新闻：优先 API/RSS/RSSHub/GDELT/Brave/NewsAPI 等连接器，`site_scoped_search` 作为兜底。
- 标准化新闻条目：标题、URL、来源、发布时间、采集时间、摘要、语言、证据。
- 聚合同一事件：跨来源、跨语言去重和聚类，计算置信度、重要性、时效性。
- 生成每日专题报告：Markdown/JSON，可供页面展示、下载或继续问答。
- 日报正文默认使用中文；英文新闻标题、来源名和专有名词可保留原文。
- 生成独立新闻资料包，供系统知识库解析导入，避免混入日常资料。
- 维护新闻专用实体/日期索引，支持按任务实体和日期查询文章。

## 非职责

- 不把国家/地区作为默认聚类主轴。
- 不替代 `web-capability` 的通用网页搜索能力。
- 不替代 `search-knowledge` 的本地历史记忆检索。
- 不负责复杂前端新闻大屏或地图展示，除非后续单独扩展 UI。
- 不直接把原始新闻写入日常知识库或日常语义记忆。

## 主要路径

```text
路径 | 用途 | 状态
server/app/extend_util/topic_news/ | 专题新闻采集、聚合、报告服务 | 已新增模型、profile 存储、连接器框架、标准化、实体抽取、去重聚类、索引、报告、异步 job runner、导出、KB 桥接和关注查询
server/app/views/topic_news.py | 后端 API | 已接入 `/api/topic-news`，采集默认异步返回 job 并可轮询状态
server/app/core_tool/core/task_processor.py | 交互检索 | 已并入 `web_capability.collect`（本地专题预检 + 按意图联网）
server/app/prompt/task_prompts.py | 主管路由提示词 | 已区分专题新闻资料检索和全网实时搜索
chat/src/views/TopicNewsView.vue | 专题新闻页面 | 由信源中心挂载；已支持 profile 管理、来源包选择、日报/事件/文章/统计切换、智能检索、异步采集状态、自动入库/正文缓存/模型日报开关、资料定位和固定内部滚动布局
chat/src/api/topicNews.js | 前端 API 封装 | 已接入
data/topic_news/profiles/ | 用户关注目标配置 | profile_store 已支持，默认 AI 行业专题可初始化
data/topic_news/runs/ | 每次采集运行、原始条目、事件簇、报告 | storage/run_service 已支持
data/topic_news/jobs/ | 异步采集 job 状态 | job_runner 已支持，页面轮询读取
data/topic_news/exports/ | 给系统知识库解析的独立资料包 | exporter 已支持
data/topic_news/indexes/ | 新闻实体、日期、文章索引和 KB 同步台账 | 已用于 KB sync state；实体日期索引由 export 文件提供查询
data/topic_news/vector/ | 新闻专用向量 collection 元数据 | 暂缓；当前通过独立 kb_id `topic_news_<profile_id>` 和 collection `kb_topic_news_<profile_id>` 隔离
data/knowledge_bases/ | 系统知识库按需解析新闻资料包 | 间接复用
data/graphbase/ | 仅在确认后同步关键实体/事实 | 间接复用
```

## 可复用能力

```text
能力 | 当前位置 | 用法
站点限定搜索 | server/app/extend_util/search/site_scoped_search_agent.py | 作为兜底新闻收集器
中文资讯 profile | data/tool_profiles/site_scoped_search/cn_news/SKILL.md | 作为中文新闻默认搜索策略
知识库写入 | knowledge_base_store.enqueue_documents | 由知识库解析新闻资料包后写入
知识库检索 | knowledge_base_store.search_across_knowledge_bases | 支持专题新闻问答
语义事实 | db_manager.upsert_semantic_fact | 写入可查询事实
实体图谱 | db_manager.upsert_memory_entity | 写入组织、产品、技术、事件实体
LLM 报告 | Chat_llm/Chat_llm_raw | 生成日报摘要和风险说明
```

## 参考项目提炼

```text
worldmonitor-main 思路 | 本模块采用方式
多源 feed 配置 | 改为用户专题 profile + source policy
严格 published_at 门槛 | 作为实时性硬要求
RSS 解析和 HTML 拦截 | 第一版保留源健康诊断和失败短缓存思想
标题去重和事件簇 | 改为主题/实体/语义聚类，不按国家聚类
来源 tier 和 corroboration | 用于置信度和重要性评分
story lifecycle | 用于 breaking/developing/sustained/fading
summary prompt 防串稿 | 报告生成要求逐事件引用来源，禁止合并无关事实
```

## 来源连接器候选

```text
来源 | 角色 | 说明
RSS/Atom | 第一优先级 | 官方源、媒体源、博客源；可拿到可靠 published_at
RSSHub | RSS 扩展 | 覆盖没有官方 RSS 的中文/社媒/新媒体站点
GDELT DOC/Cloud | 全球新闻覆盖 | 适合按主题、语言、时间窗口获取国际报道
NewsAPI | 商业新闻搜索 | 支持关键词、domain、language、from/to、publishedAt 排序
Brave News Search API | 搜索 API | 用于补充通用搜索索引结果，替代浏览器自动化
SearXNG/site_scoped_search | 本地兜底 | 结果不足或 API 不可用时使用
浏览器自动化 | 最后兜底 | 只处理必须访问网页的少量源，不作为主采集链路
```

## 链接

- 需求分析：`doc/modules/topic-news-report/requirements-analysis.md`
- 设计：`doc/modules/topic-news-report/design.md`
- 待办：`doc/modules/topic-news-report/todo.md`
- API：`doc/modules/topic-news-report/api.md`
## 2026-05-29 质量增强记录

- 采集来源新增 `google_news_rss`，作为无 API key 的实时新闻入口，默认与 RSS/GDELT/site_scoped_search 一起参与采集。
- 标准化阶段新增主题相关性过滤和基础置信度评分，低相关条目会以 `low_topic_relevance` 进入 rejected 诊断，不写入文章库。
- 关注内容检索增强为本地 entity-day、article、cluster 三层召回，并可与独立新闻 KB 向量结果混合返回。
- 已发现 `data/topic_news/profiles/ai-industry-daily.json` 存在历史编码/JSON 损坏痕迹；当前运行可由默认 profile 兜底，后续建议通过后端保存接口重写该文件。

## 2026-05-30 采集来源记录

- 默认 AI profile 已补齐官方/主流 RSS feed、Google News 窄查询、trusted_domains、source tier 和 `google_news_language=en`。
- `TopicProfileStore.ensure_defaults()` 会对历史默认 profile 做缺失字段补齐，不覆盖用户已有字段。
- `rsshub` 改为只读取 `source_policy.rsshub_feed_urls`，避免和 `rss` 共用 `feed_urls` 造成重复。
- `site_scoped_search` 只在主来源无结果时执行，默认最多 12 条，继续作为慢速兜底。

## 2026-05-31 来源包记录

- 新增 `source_packs.py`，内置 `ai-industry`、`tech-general`、`world-general`、`finance-markets` 来源包。
- profile 通过 `source_policy.enabled_source_packs` 多选来源包；手工 `feed_urls`、`rsshub_feed_urls`、`google_news_queries` 仍作为追加来源。
- 新增 `/api/topic-news/source-packs` 只读接口，供后续 UI 选择来源包。

## 2026-05-31 UI 补齐记录

- `/topic-news` profile 编辑器已接入来源包多选和 `source_policy.custom_source_packs` JSON 编辑入口。
- 页面新增“解析到资料库”按钮，可将当前关注组/日期的 export 提交给 `/parse-kb` 写入独立新闻知识库。
- 专题新闻页样式改为固定工作台外壳，关注组列表、检索/统计内容和编辑弹窗均使用内部滚动。

## 2026-05-31 事件簇优先检索记录

- export 资料包现在额外输出 `articles/<article_id>.json|md` 和 `clusters/<cluster_id>.json|md`，`articles.jsonl` 与 `clusters.json` 会记录本地 JSON/Markdown 路径。
- KB bridge 写入独立新闻知识库时，`event_cluster` 文档会携带 cluster 源文件路径、关联文章源文件路径和 source URL；`entity_day` 文档会携带对应文章路径。
- `NewsFocusSearchService` 会解析 KB `extra_tags`，把 `doc_type=event_cluster` 的向量命中加权高于 `entity_day` 和 `report_summary`，优先让模型基于事件簇证据回答。
- 实体抽取补充了复数别名归一和来源标签/泛词过滤，例如 `AI agents` 可归到 `AI agent`，`NVIDIA Blog` 这类来源标签不会作为任务实体进入索引。
- 检索结果会返回 `source_file_path(s)`、`source_markdown_path(s)`、`cluster_file_path` 和 `cluster_markdown_path`，页面或工具可用 `/api/topic-news/files/open|reveal` 打开详细资料。
- 主管走 `web_capability.collect` 时默认开启 `include_details`，会在服务端读取命中事件簇/文章的本地 Markdown/JSON 详情片段写入工具结果；UI 只提供资料定位，不在页面内预览或打开全文。

## 2026-06-02 UI 和知识库边界记录

- `/topic-news` 默认进入“日报”视图，支持“日报 / 事件 / 文章 / 统计”按钮切换，同一时间只显示一个内容区。
- 文章视图只展示摘要、来源链接、少量关联实体和“定位资料”，移除页面内打开原文按钮、英文眉标、文章语言标签和重复入库按钮。
- 专题新闻入库 collection 命名为 `kb_topic_news_<profile_id>`；`kb_id` 仍为 `topic_news_<profile_id>`。
- 入库文档 `extra_tags` 固定写入 `kb_domain=topic_news`、`kb_scope=topic_news:<profile_id>`、`owner_module=topic-news-report`，便于模型区分不同关注方向的新闻资料库。
- 主管动态上下文会列出每个关注组的 `kb_id/collection/scope`；提示词要求已收集专题新闻走 `web_capability.collect`，普通知识库问答才走 `search_knowledge`。

## 2026-06-07 采集交互和报告增强记录

- `/topic-news` 的“收集今日”默认改为异步 job，接口返回 `job_id`，页面轮询 `/api/topic-news/jobs/<job_id>` 展示 queued/running/completed/failed 状态，避免采集时间超过前端请求超时。
- 页面新增本次运行开关：自动入库、缓存正文、模型日报；同样可保存到关注组配置。
- 采集完成后可按 `auto_parse_kb` 自动调用 KB bridge，把资料包写入当前关注组的独立新闻知识库；页面保留手动“入库解析”用于补偿。
- 文章页新增“智能检索”，调用 `/api/topic-news/search`，混合 entity-day、event cluster、article 和可选向量结果；UI 只展示摘要和资料定位，不在页面内预览全文。
- 关注组支持删除；删除只移除 profile 配置，不清理已有 exports/runs/kb collection。
- `DailyReportGenerator` 支持 `source_policy.model_report_enabled=true` 时调用工具 LLM 生成中文 Markdown 日报；LLM 未配置或失败时自动回退规则日报。

## 2026-05-31 采集质量增强记录

- `GoogleNewsURLResolver` 会对 `news.google.com/rss/articles/...` 做真实媒体 URL 解包，成功后用 resolved URL 进入 normalizer/dedupe，并保留 `original_url/google_news_url/url_resolution_status`。
- Google News URL 解包结果缓存到 `data/topic_news/indexes/google_news_url_cache.json`，避免重复解析同一 Google News 链接。
- `ArticleContentFetcher` 支持可选正文抓取缓存，启用后在 normalizer 之后、聚类之前补 `full_text_excerpt/full_text_path/content_fetch_status`；缓存位于 `data/topic_news/cache/articles/`。
- 正文抓取可通过页面“缓存正文”、`source_policy.content_fetch_enabled=true` 或 run payload 开关启用；默认 AI 行业关注组开启，默认最多抓 12 篇、source tier 不高于 3 的文章。
- `NewsClusterer` 增加 cluster 级二次合并：第一轮文章聚类后，再按实体重合、标题/动作词接近和发布时间接近合并跨来源同事件，保留全部证据文章和 `merge_reasons`。

## 2026-06-07 入库和质量修正记录

- KB bridge 在知识库功能关闭时返回 `status=disabled`，并提示 `CHACO_ENABLE_KNOWLEDGE_BASE=1`，不再把配置关闭误报为建库失败。
- 专题新闻 KB 创建验证使用独立 `kb_id=topic_news_<profile_id>` 和 `collection=kb_topic_news_<profile_id_with_underscore>`；临时验证已确认可创建独立 topic_news registry 条目并把资料包文档入队。
- 修复知识库注册表内部普通 Lock 二次加锁导致的建库死锁；`KnowledgeBaseManager` 改为创建 KB 时不加载 embedding，写入/检索时再懒加载模型。
- KB sync state 入队后记录 `queued/task_id`，再次同步会跳过仍在 queued/running/completed 的任务；若后台任务状态明确 failed，可再次提交，避免失败后永久跳过。
- 实体抽取增加正文页面噪声过滤，过滤 `Posts/UTC/Image/AI. The/Capitol Hill. She` 等站点模板和断句碎片；默认 AI profile 补充 Meta、Apple、Google、Microsoft、Siri、ChatGPT 等常见实体和别名。
- 正文缓存命中和新抓取都会经过基础模板清洗，减少 The Verge 等页面的订阅提示、作者栏和时间栏进入报告/实体索引。
- 当前运行环境若缺 `sentence_transformers`，资料包可建库并入队，但后台向量写入会失败；部署/桌面运行时需确保 embedding 依赖和模型目录可用。

## 2026-05-31 AI 14 天临时测试记录

- 临时测试目录：`.codex-temp/topic-news-ai-14d-20260531`，完整质量汇总：`ai_14d_quality_report.json`。
- 测试 profile：`ai-industry-daily-temp-20260531`，启用 `ai-industry` 来源包、Google News RSS、RSS 和可选正文抓取；知识库写入用独立临时 `kb_id=topic_news_ai-industry-daily-temp-20260531` 模拟，不污染日常资料。
- 14 天均生成日报资料包，合计 1591 条 raw item、404 篇有效文章、366 个事件簇、1481 条实体日记录、1758 个待入库文档。
- 测试暴露的问题：GDELT 连续请求触发 429 导致本轮贡献为 0；Google News 新版链接需要签名式 batchexecute 解包且批量解包会触发 429；事件簇合并仍偏保守；实体候选中仍可能混入标题片段/媒体来源名。
- 已补修正：日报日期按有效文章日期/窗口开始日回填；Google News 解包增加 signed batchexecute；检索改为全日期排序后截断并降低泛 AI token 误匹配；正文抓取优先已解析原站 URL；实体抽取补充标题动作短语和来源标签过滤。

## 2026-06-09 运行隔离记录

- `/api/topic-news/profiles/<profile_id>/run` 默认异步进入 `TopicNewsJobRunner`，采集、报告和自动入库不占用请求事件循环。
- `async=false` 的采集、资料包入库、AI profile 草案生成、智能检索和列表/统计类文件扫描均通过后台线程执行。
- `/api/topic-news/search` 可包含向量检索和详情文件读取，不能在 Quart 事件循环内直接执行。
