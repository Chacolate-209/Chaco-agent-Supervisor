# file-manage 模块概览

## 模块摘要

```text
目标 | 管理 Chaco 归档文件库，支持文件归档、注册、检索、候选选择和参考文本提取
边界 | 只负责已有资料文件的定位和取材，不负责工作区生成、编辑、下载或长流程执行
入口 | task_processor 工具名 file_manage；workspace 文件接口
状态 | 元数据、候选召回和检索文档缓存已完成
```

## 职责

```text
1. 将 temp 审核缓存中确认需要沉淀的文件归档到 Chaco 文件库。
2. 为归档文件建立可检索摘要和最小元数据。
3. 在用户任务需要历史资料时召回相关文件候选。
4. 从候选文件中选择部分文件，读取参考片段交给后续阶段。
5. 将专题新闻、任务结果、用户上传等来源用元数据区分，避免互相污染检索结果。
```

## 非职责

```text
1. 不在工作区生成或修改产物。
2. 不执行下载、浏览器自动化或外部工具调用。
3. 不替代 search-knowledge 的用户记忆和长期知识检索。
4. 不替代 web_capability.collect 对专题新闻/已收集资料的查询。
```

## 当前实现

```text
归档 | chaco_file_manager.archive_current_work_files
摘要库 | data/file_summaries.json
检索 | smart_find_file: exact_name + BM25 + keyword + optional vector
缓存 | smart_find_file 内存缓存检索文档；文件注册、摘要变更和清理时主动失效
引用 | FileAgent reference 模式读取候选文件片段
向量 | file_vector_store，缺失时降级为本地 lexical 检索
任务结果 | agent-workbench results/ 提交后以 library_domain=task_result 注册
统一审核 | delivery_cache 保存任务名、来源、文件哈希和 pending_review/archived/rejected 状态
去重 | 正式归档和直接上传按 content_sha256 复用已存在内容
清退 | 使用时长、分用途使用次数、重复内容、体积和存放时间综合排序；retained 文件排除
回收站 | 删除和批量清退先进入可恢复回收站，默认 30 天后才永久清除
质量审计 | Source Hub 产物保留 item_id 与质量状态；待核对文件不进入智能体证据集
```

## 当前风险

```text
R-001 | 归档路径列表已短 TTL 缓存，但超大文件库下仍需压测确认目录扫描和排序成本。
R-002 | 摘要库仍使用单 JSON，全量写入在大量文件下有成本。
R-003 | 新文件优先使用六字段模型摘要；模型不可用时保留 fallback 状态和规则分类，需后续重新分析。
R-004 | 专题新闻默认已从普通文件检索排除；source_hub 路径会在摘要加载时回填 domain/channel。
R-005 | 已有 recall 候选模式，但 UI 还未展示检索候选筛选过程。
R-006 | JSON 摘要库虽已使用锁和 Windows 原子替换，超大规模仍应升级 SQLite。
R-007 | 当前自动质量门槛先覆盖 B站标题/转录错配；新闻事实质量与 GitHub/Skill 内容安全仍需各通道自己的校验器。
```
