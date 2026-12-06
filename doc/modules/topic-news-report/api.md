# topic-news-report API

## 后端接口

```text
接口 | 方法 | 说明
/api/topic-news/profiles | GET | 列出关注目标组；会初始化默认 AI 行业 profile
/api/topic-news/profiles | POST | 创建关注目标组
/api/topic-news/profiles/<profile_id> | GET | 查看关注目标组
/api/topic-news/profiles/<profile_id> | PUT | 更新关注目标组
/api/topic-news/profiles/<profile_id> | DELETE | 删除关注目标组
/api/topic-news/profiles/<profile_id>/run | POST | 手动触发采集、聚合、报告和独立资料包导出
/api/topic-news/source-packs | GET | 列出可选新闻来源包，供 profile 创建/编辑页面选择
/api/topic-news/runs | GET | 按 profile_id 可选过滤运行记录
/api/topic-news/runs/<run_id> | GET | 查看运行摘要
/api/topic-news/reports | GET | 按 profile_id/date 列出报告和 export 路径
/api/topic-news/articles | GET | 按 profile_id/date/q/entity 查询摘要文章
/api/topic-news/entities | GET | 按 profile_id/date 查询实体统计
/api/topic-news/search | GET | 专题新闻资料检索，支持 entity/date 精确查询和可选独立新闻 KB 向量补充
/api/topic-news/stats | GET | 来源、实体、事件和按日统计
/api/topic-news/home/today | GET | 主页当日新闻面板数据
/api/topic-news/exports/<profile_id>/<date>/parse-kb | POST | 将独立资料包解析写入独立新闻知识库
/api/topic-news/files/open | POST | 打开 data/topic_news 内的源文件
/api/topic-news/files/reveal | POST | 在系统文件管理器定位 data/topic_news 内的源文件
```

## 报告语言

```text
字段 | 说明
report.output_language | 固定为 zh-CN
report.language_instruction | 日报正文使用中文；新闻标题、来源名称和专有名词可保留原文
report.md | 顶部写入同样的语言要求，供后续人工阅读或 LLM 二次加工沿用
```

## 关键请求

```json
{
  "profile_id": "ai-industry-daily",
  "name": "AI 行业日报",
  "description": "每日跟踪全球 AI 行业新信息",
  "target_topics": ["AI 大模型", "AI 产品发布", "AI 监管"],
  "keywords": ["OpenAI", "Anthropic", "large language model"],
  "entities": [{"name": "OpenAI", "type": "organization"}],
  "languages": ["zh-CN", "en"],
  "freshness_hours": 24,
  "max_items": 80,
  "kb_export_enabled": true,
  "source_policy": {
    "enabled_source_packs": ["ai-industry"],
    "custom_source_packs": {}
  },
  "graph_sync_enabled": false
}
```

```text
GET /api/topic-news/articles?profile_id=ai-industry-daily&date=2026-05-29&q=OpenAI&entity=OpenAI
GET /api/topic-news/search?profile_id=ai-industry-daily&date=2026-05-29&q=OpenAI&limit=8
POST /api/topic-news/files/reveal {"path":"data/topic_news/exports/ai-industry-daily/2026-05-29/report.md"}
```

## 前端入口

```text
入口 | 文件 | 说明
专题新闻页 | chat/src/views/TopicNewsView.vue | 由信源中心挂载；profile 管理、来源包选择、收集触发、日报/事件/文章/统计切换、资料库解析、资料定位
API 封装 | chat/src/api/topicNews.js | 对应 /api/topic-news
路由 | chat/src/router/index.js | /source-hub/topic-news
导航 | chat/src/App.vue | “信源中心”导航项
```

## 交互检索工具

```text
工具 | web_capability.collect（主管侧已取消独立 topic_news_search）
位置 | server/app/core_tool/core/task_processor.py
用途 | 已收集专题新闻先本地预检；需要时效时再补外部网页
动态上下文 | 当前 prompt 会列出可检索关注组和最近导出日期
路由规则 | “已收集/关注组/专题新闻/当日收集新闻/按实体日期查新闻”走 web_capability.collect 本地专题；“网上最新新闻”同样走 collect，匹配关注组时先预检再联网
结果 | 写入 DataManager 的 web_collect 块，并加入最近工作上下文
```

## 错误约定

```text
状态 | 场景
400 | profile 字段非法、文件路径越界或缺少路径
404 | profile/run/export 不存在
500 | 采集运行、文件打开或知识库解析失败
```
## 2026-05-29 检索与采集质量补充

```text
配置字段 | 说明
connector_policy.google_news_rss | 是否启用 Google News RSS 无密钥实时新闻来源，默认 AI profile 已启用
source_policy.enabled_source_packs | 启用的来源包 ID 列表；默认 AI profile 为 ["ai-industry"]
source_policy.custom_source_packs | profile 内自定义来源包，结构与内置包一致
source_policy.min_relevance | 标准化阶段最低主题相关性阈值，默认 0.08；低于阈值的条目 rejected:low_topic_relevance
source_policy.tier_map | source/host -> tier，影响 article.confidence 和事件簇主标题选择
source_policy.feed_urls | 官方/主流 RSS/Atom feed；由 rss 连接器读取
source_policy.rsshub_feed_urls | RSSHub 专用 feed；由 rsshub 连接器读取，避免和 feed_urls 重复
source_policy.google_news_queries | Google News RSS 专用查询，自动追加 when/after/before 时间约束
source_policy.google_news_language | Google News locale，默认 AI profile 为 en
source_policy.trusted_domains | 用于生成 site:domain 的 Google News 窄查询
source_policy.content_fetch_enabled | 是否启用原文正文抓取缓存，默认 false
source_policy.content_fetch_max_articles | 单次运行最多补抓正文的文章数，默认 12
source_policy.content_fetch_max_source_tier | 允许补抓正文的最高 source tier，默认 3
connector_configs.content_fetch.skip_google_news_urls | 正文抓取是否跳过未解包的 news.google.com 占位链接，默认 true
```

```text
GET /api/topic-news/source-packs 返回字段
pack_id | 来源包 ID，例如 ai-industry、tech-general、world-general、finance-markets
name | 展示名称
description | 包用途说明
feed_count/rsshub_feed_count/google_query_count/trusted_domain_count | 包含的来源数量摘要
```

```text
/topic-news 页面交互
来源包多选 | 写入 source_policy.enabled_source_packs
自定义来源包 | 写入 source_policy.custom_source_packs，结构与内置来源包一致
解析到资料库 | 调用 /api/topic-news/exports/<profile_id>/<date>/parse-kb，写入独立新闻知识库
页面滚动 | 页面外壳固定，关注组列表、结果区域和编辑弹窗内部滚动
视图切换 | 日报 / 事件 / 文章 / 统计，一次只显示一个内容区
资料动作 | UI 只定位资料文件或报告文件，不在页面内打开/预览全文
```

```text
/api/topic-news/search 返回 source_layer
topic_news_entity_day | 按实体和日期聚合的结构化结果
topic_news_article | 本地 export 中的文章级关键词/实体命中
topic_news_cluster | 本地 export 中的事件簇级关键词/实体命中
topic_news_kb | 独立新闻 KB 的向量语义命中
```

```text
/api/topic-news/search 新增返回字段
doc_type | KB 向量命中文档类型，event_cluster/entity_day/report_summary
article_ids | 命中的文章 ID 列表
cluster_id | 命中的事件簇 ID
source_urls | 证据来源 URL
source_file_path | 单篇文章或单个事件簇 JSON 文件路径
source_markdown_path | 单篇文章或单个事件簇 Markdown 文件路径
source_file_paths | 事件簇或实体日记录关联的文章 JSON 文件路径列表
source_markdown_paths | 事件簇或实体日记录关联的文章 Markdown 文件路径列表
cluster_file_path | 事件簇 JSON 文件路径
cluster_markdown_path | 事件簇 Markdown 文件路径
detail_files/detail_text | 仅内部工具开启 include_details 时返回，读取本地 Markdown/JSON 详情片段供模型使用
```

```text
/api/topic-news/articles 文件字段
source_file | 默认指向文章 Markdown 详情文件；没有详情文件时退回 articles.jsonl
source_file_path | 文章 JSON 详情文件路径
source_markdown_path | 文章 Markdown 详情文件路径
source_index_file | 当日 export 的 articles.jsonl 索引文件
```

## 2026-06-02 知识库边界

```text
kb_id | topic_news_<profile_id>
collection_name | kb_topic_news_<profile_id>
category | topic_news
metadata.domain | topic_news
metadata.owner_module | topic-news-report
metadata.scope | topic_news:<profile_id>
metadata.routing_tags | web_capability, daily_report, event_cluster, entity_day
```

```text
入库文档 extra_tags 保留字段
owner_module | topic-news-report
kb_domain | topic_news
kb_scope | topic_news:<profile_id>
profile_id | 关注目标组 ID
date | 日报日期或实体日日期
doc_type | report_summary/event_cluster/entity_day
```

## 2026-06-08 AI profile 草稿生成

```text
接口 | POST /api/topic-news/profiles/generate
用途 | 根据关注目标生成 TopicProfile 草稿；不自动保存，前端只回填创建/编辑表单
输入 | topic/name/description/target_topics/keywords/languages/enabled_source_packs/source_policy/use_model
输出 | success, profile, method(model|fallback), guidance, warnings, source_packs
保存 | 用户点击保存后才调用 POST /profiles 或 PUT /profiles/<profile_id>
降级 | LLM 不可用、空响应或非 JSON 时返回规则 fallback 草稿
```

```text
生成规则
1. keywords 用于采集查询，entities 用于索引和检索，不混用职责。
2. entities 只放组织、产品、模型、政策、人物、技术或明确事件；排除 AI/news/article/source/posts/image/UTC 等泛词和页面噪声。
3. alias_map 用别名 -> 规范名，例如 DeepMind -> Google DeepMind；entity_type_hints 用规范名 -> 类型。
4. source_policy.enabled_source_packs 默认按主题选择来源包；自定义来源包只来自用户输入。
5. 每个 profile 对应独立 topic_news_<profile_id> KB scope，避免不同新闻方向混库。
6. 日报正文要求中文，新闻标题、来源名、专有名词可保留原文。
```
