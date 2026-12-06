# file-manage 接口

## task_processor 工具参数

```text
tool | file_manage
mode/query_mode | file_name/reference/recall
query | 检索目标
max_files | 选入后续阶段的文件数，默认 5
recall_limit | 候选召回数量，默认 20，上限 50
include_domains | 可选，限定检索域
exclude_domains | 可选，排除检索域，默认排除 topic_news
```

## 结果结构

```text
file_items/candidates | 候选文件，含 file_name/file_path/file_type/summary/domain/source/content_kind/confidence
references | reference 模式下选中文件的参考文本
file_names | 选入后续上下文的文件名或路径
search_method | exact_name/hybrid/lexical/semantic
```

## 内部行为

```text
ordinary search | 默认 exclude_domains=topic_news,system
topic news | 需要新闻资料时优先走 web_capability.collect，不新增主管侧新闻工具
vector merge | 向量结果按 file_path 对齐摘要库元数据，再执行 domain 过滤
cache | clear_search_doc_cache 仅内部使用，归档/上传/移动/删除/摘要变更/清理时触发
path ttl | 连续检索复用归档路径列表；绕过系统手动放文件时最多延迟 5 秒可见
```

## Workspace 上传接口

```text
POST /api/workspace/files/upload | multipart/form-data
files | 一个或多个同名文件字段
destination | library/temp；桌面直接导入可进 library，远程设备上传强制进入 temp 审核缓存
library 行为 | 计算内容哈希，重复内容复用已有正式文件；新文件写入资料库并异步生成摘要/索引
temp 行为 | 写入 temp 下的来源目录并登记统一待审核交付记录
返回 | success/uploaded_count/failed_count/results[].path/results[].organized
远程约束 | /api/workspace/mobile/upload 无论旧客户端传何 destination 都强制待审核
```

## Workspace 审核、清退与回收站

```text
POST /api/workspace/files/archive | path 或 paths；批量审核通过并归档，完全重复内容复用已有文件
POST /api/workspace/files/reject | path 或 paths + reason；驳回交付并移入回收站，原因写回交付记录
GET /api/workspace/cleanup/candidates | 仅正式归档区；按使用、重复、时间、体积排序，排除长期保留
POST /api/workspace/cleanup/delete | paths；批量移入回收站，不立即永久删除
GET /api/workspace/trash | 查看回收站和 purge_after
POST /api/workspace/trash/restore | trash_id；恢复原路径（冲突时自动改名）并重新建立摘要/索引
POST /api/workspace/trash/purge | trash_ids 或 expired_only；永久清除
```

## 测试脚本

```text
server/scripts/test_file_manage_large_library_perf.py | 临时构造大文件库，验证 cold/warm/clear-cache 查询耗时和缓存调用计数
server/scripts/test_warehouse_lifecycle.py | 临时目录验证摘要状态、分用途计数、SourceHub 交付去重和可恢复回收站
server/scripts/rebuild_warehouse_metadata.py | 不兼容旧测试格式，按磁盘文件重建六字段摘要、哈希、状态与 SourceHub 来源记录
```
