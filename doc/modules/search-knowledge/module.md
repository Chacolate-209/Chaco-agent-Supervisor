# search-knowledge 模块概览

## 模块

- 名称：`search-knowledge`
- 功能边界：本地记忆、知识库、向量检索、文件摘要向量、实体向量和图谱资料的查询边界。
- 状态：`开发中`
- 最后更新：2026-06-13

## 职责

- 作为 `search_knowledge` 工具的统一入口，为模型提供本地记忆、历史对话、语义事实和普通知识库检索结果。
- 管理知识库注册表 `data/kb_registry.json`。
- 为知识库记录 `kb_id`、`collection_name`、分类、权重和集合边界 metadata。
- 区分普通知识库、专题新闻知识库、文件摘要向量、实体名向量和图谱资料。
- 为交互模型提供可理解的 KB 归属、查询用途和隔离范围。
- 统一当前使用者在记忆库中的主体名，避免“我/用户/昵称”形成多个图谱主体。

## 记忆层边界

| 层 | 数据位置 | 写入来源 | 查询用途 |
| --- | --- | --- | --- |
| 工作记忆 | `data/memory/working_memory.json` | 当前会话抽取 | 临时状态、当前计划、短期追问 |
| 语义事实 | `data/graphbase/knowledge_base.json:semantic_facts` | 日结整理、手工修正 | 长期偏好、约束、习惯、稳定事实 |
| 实体关系 | `data/graphbase/knowledge_base.json` | 实体提升、关系抽取 | 人物、组织、物品、地点和关系查询 |
| 记忆片段 | `data/chat_history.db:memory_episodes` | 日结整理 | 历史事件、阶段性上下文 |
| 历史对话 | `data/chat_history.db:chat_history` | 聊天记录 | 兜底回忆、最近对话定位 |

## 检索流程

```text
1. task_processor 识别需要本地记忆时调用 search_knowledge。
2. KnowledgeAgent 读取显式 hint、上下文锚点和用户问题。
3. MemoryIntentResolver 判断意图：偏好、关系、时间线、最近回忆、计划追问或普通聊天。
4. 按意图选择工作记忆、语义事实、记忆片段、历史对话，以及日程/手机时间线等生活记录。
5. 各层结果按相关度、时间、稳定性和锚点加权。
6. 去重后组装 memory_packet，交给后续回答或任务分发使用。
```

## 记忆与文件库边界

```text
记忆库 | 用户偏好、历史对话、习惯、长期约束、人物关系、当前计划。
文件库 | 生成文件、上传资料、整理后的文档、任务结果、专题新闻文件。
知识库 | 文档块和外部资料内容检索，按 collection/domain 隔离。
专题新闻 | 新闻知识优先 web_capability.collect，不直接混入普通 search_knowledge。
```

## 向量集合边界

| domain | collection/范围 | owner_module | 用途 | 查询入口 |
| --- | --- | --- | --- | --- |
| `general_kb` | 普通知识库 collection | `knowledge-base` | 用户日常上传、手工创建的知识库文档块 | `search_knowledge` |
| `topic_news` | `kb_topic_news_<profile_id>` | `topic-news-report` | 专题新闻日报、事件簇、实体日索引和文章证据 | `web_capability.collect` |
| `file_summary` | `file_summaries` | `file-manage` | 文件摘要向量，不等同于知识库正文块 | `file_manage` |
| `entity_names` | `entity_names` | `search-knowledge` | 实体名和属性向量，用于实体对齐/相似实体 | 内部实体工具 |
| `graphbase` | `data/graphbase/` | `search-knowledge` | 关系图谱和待审核实体关系；默认不是 Milvus 文档集合 | 语义记忆/图谱接口 |

## 边界 metadata

| 字段 | 说明 |
| --- | --- |
| `metadata.schema` | 固定为 `kb_collection_boundary` |
| `metadata.version` | 当前为 `2026-06-02` |
| `metadata.domain` | 集合归属域，例如 `topic_news` |
| `metadata.owner_module` | 创建和维护该集合的模块 |
| `metadata.scope` | 查询隔离范围，例如 `topic_news:ai-daily` |
| `metadata.content_type` | 文档类型范围 |
| `metadata.isolation_key` | 独立集合或方向的稳定 key |
| `metadata.query_hint` | 给模型/路由使用的简短查询提示 |
| `metadata.routing_tags` | 推荐查询入口或召回类型 |

## 主要路径

```text
server/app/core_tool/core/Chaco_Kbase/kb_scope.py | KB 边界命名和 metadata 工具
server/app/core_tool/core/Chaco_Kbase/kb_registry.py | 注册表读写和 metadata 返回
server/app/core_tool/core/Chaco_Kbase/kb_manager.py | 知识库创建/更新 metadata 透传
server/app/core_tool/core/main_manager/vector_store.py | Lazy knowledge_base_store 对外入口
server/app/extend_util/topic_news/kb_bridge.py | 专题新闻独立 KB 和文档 tags
```

## 约束

- 不自动迁移或重命名旧 collection。
- 新建专题新闻 KB 使用 `kb_topic_news_<profile_id>` collection。
- 已存在同 `kb_id` 的专题新闻 KB 保持原 collection，避免破坏索引。
- 模型检索专题新闻时优先走 `web_capability.collect`，不要混进普通 `search_knowledge`。

## UI 策略

- 当前不保留独立知识库管理页面。
- `metadata.scope/query_hint` 保留给后端和模型路由使用，不直接作为默认 UI 展示。
- 专题新闻资料查看、定位和入库动作集中在 `/topic-news`；主管交互检索走 `web_capability.collect`。
