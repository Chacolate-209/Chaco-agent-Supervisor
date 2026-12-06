# topic-news-report 实施计划

## 当前确认

```text
ID | 结论 | 状态
C-001 | 专题由用户关注目标决定，不按国家默认聚类 | 已确认
C-002 | 新闻实时性是硬要求，需要 published_at/fetched_at/time window | 已确认
C-003 | 国际新闻要支持多语种采集和中文报告 | 已确认
C-004 | 结果先生成独立资料包，知识库按资料包解析导入 | 已确认
C-005 | worldmonitor-main 只参考思想，不照搬国家指标和代码结构 | 已确认
C-006 | 新闻向量库、资料处理和日常知识库隔离 | 已确认
C-007 | 支持按任务实体和日期查询文章 | 已确认
```

## 第一阶段：后端核心链路

```text
TASK-001：
目的：定义数据模型和运行目录。
预计文件/模块：server/app/extend_util/topic_news/models.py, data/topic_news/
依赖：无
验收标准：TopicProfile、NewsArticle、NewsEventCluster、DailyTopicReport 字段稳定。
验证方式：模型序列化单测。
状态：已完成核心（TopicProfile、NewsArticle、NewsEventCluster、DailyTopicReport、EntityDayRecord 和 TopicNewsStorage 已实现）

TASK-002：
目的：实现 profile 存储。
预计文件/模块：server/app/extend_util/topic_news/profile_store.py
依赖：TASK-001
验收标准：可增删改查专题配置；默认 AI 行业专题可用。
验证方式：临时 data 目录读写测试。
状态：已完成（TopicProfileStore 支持默认 AI 行业 profile、增删改查和 JSON 落盘）

TASK-003：
目的：实现来源连接器框架。
预计文件/模块：collectors.py, connectors/
依赖：TASK-001, TASK-002
验收标准：支持 RSS/Atom、RSSHub、GDELT/NewsAPI/Brave 可选连接器，site_scoped_search 为兜底。
验证方式：mock 搜索结果、mock RSS XML、网络失败测试。
状态：部分完成（连接器框架、RSS/Atom 解析、GDELT/NewsAPI/Brave 可选连接器和 site_scoped_search 兜底已实现；真实外部源配置和网络烟测待补）

TASK-004：
目的：实现实时过滤和标准化。
预计文件/模块：normalizer.py
依赖：TASK-003
验收标准：无时间/未来时间/过期新闻处理符合设计；URL 和标题去重稳定。
验证方式：时间边界单测。
状态：已完成核心（ArticleNormalizer 校验 title/url/published_at，支持窗口/freshness/未来时间/排除源/原始重复过滤）

TASK-005：
目的：实现事件聚合和评分。
预计文件/模块：dedupe.py, scorer.py
依赖：TASK-004
验收标准：相似报道归为一簇；source_count、importance_score、lifecycle_phase 可计算。
验证方式：重复标题、跨源、跨语言样例测试。
状态：部分完成（规则去重、同事件聚类、importance/confidence/lifecycle 计算已实现；embedding 增强待接入）

TASK-006：
目的：实现任务实体抽取和 entity-day 索引。
预计文件/模块：entity_extractor.py, entity_index.py
依赖：TASK-004, TASK-005
验收标准：可按 profile_id、entity、date 查到相关文章和事件簇。
验证方式：实体同名、跨天、无实体文章测试。
状态：部分完成（profile 驱动实体抽取和 entity-day 索引已实现；查询 API 待接入）

TASK-007：
目的：生成每日报告。
预计文件/模块：reporter.py
依赖：TASK-005, TASK-006
验收标准：输出 report.md 和 report.json；每个结论有 evidence_refs。
验证方式：固定输入快照生成报告测试。
状态：已完成核心（DailyReportGenerator 输出确定性 report.md/report.json，每个信号保留 evidence_refs；LLM 增强待后续接入）

TASK-008：
目的：生成独立知识库资料包。
预计文件/模块：exporter.py
依赖：TASK-007
验收标准：输出 report.md、articles.jsonl、clusters.json、entities.jsonl、manifest.json。
验证方式：资料包 schema 检查和重复导出测试。
状态：已完成核心（TopicNewsExporter 输出 report.md、report.json、articles.jsonl、clusters.json、entities.jsonl、manifest.json）

TASK-009：
目的：实现知识库解析桥接和关注内容查询。
预计文件/模块：kb_bridge.py, search_knowledge/topic-news 查询分支
依赖：TASK-008
验收标准：知识库可解析资料包；查询“关注内容/某实体某天新闻”可命中 topic-news 索引。
验证方式：禁用/启用 Milvus 两种路径测试。
状态：已完成（TopicNewsKBBridge 支持 export -> KB documents、独立新闻 kb_id、enqueue、同步台账；NewsFocusSearchService 支持 entity/date 精确查询和可选新闻 KB 向量补充；主管检索已并入 web_capability.collect）

TASK-010：
目的：提供后端 API。
预计文件/模块：server/app/views/topic_news.py, server/app/__init__.py
依赖：TASK-002 到 TASK-009
验收标准：可创建 profile、触发 run、查看报告、查询实体日期索引、导出资料包。
验证方式：Quart 接口烟测。
状态：已完成核心（/api/topic-news 已支持 profiles、run、runs、reports、articles、entities、search、stats、home/today、parse-kb、files/open、files/reveal）
```

## 第二阶段：调度和 UI

```text
TASK-011 | 接入定时任务 | 每日自动运行 profile 并生成报告 | 待办
TASK-012 | 前端专题新闻页 | 管理 profile、来源包选择、按天/关键词/实体检索、统计切换、资料库解析、打开/定位源文件；主页新增当日新闻面板 | 已完成核心
TASK-013 | 图谱关系增强 | 评估是否扩展 ENTITY_RELATIONS 或新增新闻专用关系 | 待办
TASK-014 | 报告图表 | 生成来源分布、主题趋势、事件热度图 | 待办
TASK-015 | UI 细化 | 增加 run 历史详情、报告全文预览、采集任务后台进度 | 待办
```

## 验证计划

```text
检查 | 命令/方式
Python 编译 | python -m compileall server/app/extend_util/topic_news server/app/views/topic_news.py
单元测试 | python -m pytest tests/unit/test_topic_news_entity_dedupe.py tests/unit/test_topic_news_collect_normalize.py tests/unit/test_topic_news_run_export.py tests/unit/test_topic_news_kb_bridge.py -q
接口烟测 | 创建 profile -> run -> report -> entity-day query -> export
数据质量 | 人工检查 AI 行业日报样例：来源、时间、去重、引用
```
## 2026-05-29 新增质量待办

```text
ID | 事项 | 状态
Q-001 | 通过真实 profile 保存接口重写 data/topic_news/profiles/ai-industry-daily.json，修复历史编码/JSON 损坏 | 已完成核心（ensure_defaults 缺失字段补齐；本地 profile 已补 source_policy）
Q-002 | 为 AI 行业默认 profile 配置官方/主流 RSS feed_urls 和 source_policy.tier_map | 已完成核心
Q-003 | 跑一次真实采集 smoke test，人工检查 google_news_rss/GDELT/site_scoped_search 的来源占比、时效和重复率 | 已完成部分（Google/RSS 已测；GDELT 当前 429；site_scoped_search 已降为无结果兜底）
Q-004 | 评估正文抓取/抽取能力，补足仅有标题摘要时的实体和检索质量 | 待办
Q-005 | 给外部连接器增加缓存、重试/backoff 和 per-source health 记录 | 待办
Q-006 | 评估 Google News RSS 中转链接解析到原始 URL 的可行性 | 待办
Q-007 | 前端 profile 编辑页增加来源包多选和自定义来源包编辑入口 | 已完成核心（/topic-news 编辑器已接入来源包多选和自定义来源包 JSON 入口）
```
