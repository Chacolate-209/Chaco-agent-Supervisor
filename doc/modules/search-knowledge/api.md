# search-knowledge API

## 知识库列表

```text
GET /api/kb/
GET /api/kb/list
```

返回知识库条目继续保留原字段，并新增可选 `metadata`：

```json
{
  "kb_id": "topic_news_ai-daily",
  "kb_name": "ai-daily",
  "kb_description": "专题新闻独立知识库",
  "collection_name": "kb_topic_news_ai-daily",
  "category": "topic_news",
  "weight": 1.0,
  "status": "active",
  "metadata": {
    "schema": "kb_collection_boundary",
    "version": "2026-06-02",
    "domain": "topic_news",
    "owner_module": "topic-news-report",
    "scope": "topic_news:ai-daily",
    "content_type": "daily_reports,event_clusters,entity_day_records,article_evidence",
    "isolation_key": "ai-daily",
    "routing_tags": ["web_capability", "daily_report", "event_cluster", "entity_day"]
  }
}
```

## 创建知识库

```text
knowledge_base_store.create_knowledge_base(
  kb_name,
  kb_description,
  category,
  collection_name,
  metadata=None
)
```

- `metadata` 可省略；省略时注册表按分类和 `kb_id` 补默认 `general_kb` 或 `topic_news` 边界。
- 外部 `/api/kb/` 创建接口当前不要求传 metadata，仍按普通知识库处理。

## 专题新闻 KB

```text
kb_id: topic_news_<profile_id>
collection_name: kb_topic_news_<profile_id>
category: topic_news
```

专题新闻资料包解析接口：

```text
POST /api/topic-news/exports/<profile_id>/<date>/parse-kb
```

入库文档 `extra_tags` 至少保留：

```text
owner_module=topic-news-report
kb_domain=topic_news
kb_scope=topic_news:<profile_id>
profile_id=<profile_id>
date=<report_date>
doc_type=report_summary|event_cluster|entity_day
```
