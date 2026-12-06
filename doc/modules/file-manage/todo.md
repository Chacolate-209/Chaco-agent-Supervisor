# file-manage 待办

## 当前计划

```text
[x] 梳理现有归档、摘要、检索和 topic-news 边界。
[x] 扩展 file_summary 元数据字段，保持兼容旧数据。
[x] 归档、上传等入口写入默认元数据。
[x] smart_find_file 支持 recall_limit、result_limit、include/exclude domain。
[x] FileAgent 增加 recall 模式，reference 模式复用候选召回结果。
[x] task_processor 向 file_manage 传递 recall_limit/max_files 等参数。
[x] 补充单测或脚本测试：元数据迁移、普通检索排除 topic_news、recall 候选返回。
[x] source_hub 入库副本回填 library_domain/source_module/channel，主管新闻查询走 web_capability.collect。
[x] 建立文件检索文档缓存，并在文件注册/摘要变更/清理时主动失效。
[x] 建立归档路径列表短 TTL 缓存，减少连续检索的目录枚举。
[x] 增加大文件量压测脚本，覆盖 cold/warm/cache clear 查询。
[x] 更新变更日志。
```

## 后续优化

```text
[ ] 摘要库改为 SQLite，支持按 domain/source/tags 查询。
[x] agent-workbench 结果提交入口补充 task_result 元数据。
[ ] 文件仓库 UI 展示 domain/source/content_kind。
[ ] 大文件库 warm 查询进一步优化，减少每次 BM25/keyword 全量扫描。
```
