# file-manage 设计

## 分层

```text
物理文件层 | data/chaco/ 下的 library、weekly_reports（含信源周报）、notes、source_hub（旧副本）；temp/ 为交换/暂存区，不检索
交换入库层 | data/chaco/temp/exchange，各设备交付的文件在此人工确认后放入 library；不再有 delivery cache 审核层
注册索引层 | data/file_summaries.json，记录路径、摘要、预览、内容哈希、理解状态、向量状态和使用事件
检索层 | lexical 检索为基础，向量检索为增强
取材层 | 从候选文件读取受限长度的参考文本，交给 task_processor 后续阶段
```

## 元数据字段

```text
library_domain | general/task_result/topic_news/source_hub/user_import/project/system | 检索域
source_module | file-upload/agent-workbench/source-hub/delegate-agent/manual/chaco-file-manager | 来源模块
channel | topic_news/bilibili/github/skills | Source Hub 通道，仅入库副本
content_kind | report/source_material/data/code/image/news_report/news_article/manifest/other | 内容角色
tags | [] | 轻量标签
project_id | 可选 | 项目或长期任务
profile_id | 可选 | topic-news 或 agent-workbench profile
task_id | 可选 | 任务或 run id
item_id | 可选 | Source Hub 原始条目标识，用于仓库文件反查信源
report_date | 可选 | 日期型资料
archived_at | 可选 | 归档时间
indexed_at | 可选 | 索引更新时间
summary_status | pending/extracting/ready/fallback/failed | 内容理解状态；fallback 不能伪装成模型理解完成
summary_generation | model/fallback | 摘要生成方式
vector_status | pending/indexing/indexed/failed | 向量检索状态
content_sha256 | SHA-256 | 精确去重与重复内容清理
duplicate_of | 可选路径 | 重复文件指向的规范副本
usage_events | open/retrieval/citation/download/export 计数 | 清退排序和真实使用统计
retained | bool | 长期保留；清理候选必须排除
quality_status | passed/unknown/needs_review | 信源原件与派生产物的一致性状态
quality_reason | 可选 | 内容待核对原因
```

## 统一归档链路

```text
主管/子智能体/Workbench/Worker/手机 | 写入 temp/exchange 或 temp staging，由交换区门确认后入 library
SourceHub | 使用自身收集审核后直入 source_hub/，同时登记 archived 来源记录，不重复经过 temp
信源质量门槛 | B站标题/转录先做无模型轻量核对；异常原件保留但阻止自动归档，并排除出智能体检索证据
交换区门 | 交换区文件由主节点确认后放入正式资料；仓库里仍有原件时禁止回流
正式收录 | 计算 SHA-256；完全相同内容复用已有正式文件；异步生成六字段摘要并建立向量索引
删除/清退 | 先进入 _internal/trash，默认保留 30 天；恢复时重新注册摘要和索引
```

## 检索域规则

```text
默认 file_manage | 查询 general/task_result/user_import/project，不查 topic_news
明确提到专题新闻内容 | 交给 web_capability.collect（先本地专题预检）；只有用户明确要求新闻文件路径时才允许 file_manage 查询 topic_news
任务结果 | 允许进入普通文件检索，但 source_module 和 content_kind 要保留
系统内部文件 | 默认排除
```

## 查询流程

```text
1. 根据用户 query 和 task_processor 参数确定 query_mode。
2. recall 阶段召回较多候选，默认 20 个，上限 50 个。
3. select/reference 阶段按 max_files 选 3-8 个候选。
4. reference 模式读取选中文件参考片段。
5. 将选中文件路径写入 TaskOut.artifacts.file_names，供后续 agent_dispatch/delegate_agent 使用。
6. 向量检索结果必须用摘要库中的元数据补齐 domain/source/kind 后再合并排序。
```

## 手动知识库原文检索

仓库文件的定位索引与主管手动知识库是两条不同用途的索引。用户在正式资料区明确加入的文件，才会进入主管知识库；原文分块保存在 `_internal/manual_knowledge`，查询时按词项命中并可由查询计划扩展词项。分块向量写入本地 SQLite 的独立 `manual_knowledge_chunks` 命名空间，与个人记忆、仓库摘要共享检索引擎但不共享记录。

```text
加入或更新文件 | 原文分块与词项索引同步完成；分块向量排入单线程后台队列
首次查询 | 立即返回词项候选，同时后台计算查询向量；查询向量缓存后，后续查询融合词项与向量候选
旧数据补建 | 检索时发现已加入文件尚无向量索引，会排队补建，不阻塞当前检索
模型不可用 | 保留词项检索；向量化失败不影响文件登记与原文召回
移除或删除 | 同步移除该文件对应的向量记录，避免继续召回
范围 | 只检索用户明确加入的文件；不接入专题新闻的旧通用知识库路径
```

## 性能策略

```text
第一阶段 | 保持 JSON 摘要库，但减少重复读取，并允许按元数据过滤。已完成。
第二阶段 | 建立内存索引缓存，按摘要库路径和归档路径列表签名复用；注册、摘要变更、清理时主动失效。已完成。
第三阶段 | 摘要库从 JSON 升级 SQLite，支持按 domain/source/tags 查询。
第四阶段 | 大量文件下用后台重建索引、分页召回和 SQLite 查询。
```

## 压测基线

```text
脚本 | server/scripts/test_file_manage_large_library_perf.py
数据 | 临时目录生成，不写入真实 data/chaco
500 文件 | cold 约 130-170ms；warm 约 20ms
5000 文件 | cold 约 1.3-1.4s；warm 平均约 165ms
结论 | 路径列表缓存和检索文档缓存生效；warm 查询仍需在内存 docs 上做 BM25/keyword 排序
```

## 缓存规则

```text
cache 内容 | 检索文档列表：路径、文件名、摘要、预览、tokens、domain/source/kind/tags
path list | 归档路径列表短 TTL 缓存，默认 5 秒；系统内部文件变化会主动失效
doc cache 命中 | 同一摘要库路径 + 同一归档文件路径列表
cache 失效 | 归档、上传、移动、删除、自动整理、摘要刷新、删除无效摘要、清理缺失文件
usage_count | 不触发缓存失效，避免每次检索后立刻打穿缓存
usage_events | retrieval/citation/open/download/export 分开累计；清退评分按用途加权
quality gate | needs_review 文件可在仓库人工查看，但不进入 smart_find_file 候选
外部手动写入 | 若绕过系统直接放文件，最多等待 path list TTL 后被普通检索发现
```
