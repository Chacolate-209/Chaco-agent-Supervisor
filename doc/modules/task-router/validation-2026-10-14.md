# TaskProcessor 全链路核验（2026-10-14）

> 历史验证说明：本文记录 2026-10-14 当时的迁移与生产数据回填结果。自 2026-10-21 起，测试阶段已取消旧 `semantic_facts` 表兼容和启动迁移，运行时只使用带稳定标识与哈希索引的 `memory_facts`；当前设计以 `doc/modules/search-knowledge/design.md` 为准。

## 结论

当前主流程已经基本符合目标：主管先判断缺什么资料，优先从记忆、归档文件、专题/外网中补齐；资料足够后再直接回答或把完整任务包交给 toolkit。代码、PPT、图表、视觉/多媒体和其他实质创作会进入 `collaborative`，纯文件/资料操作才走 `native_direct`；peer 不再参与这条调度链。

本轮不是只验证路由 JSON。文件检索、真实联网、日程边界、toolkit 文件读写/图表产物、生命记录桥接、真实 Milvus 向量写入与排序都进行了实际运行。发现并修复了以下会影响正式使用的问题：

1. 缺少具体时刻的提醒，模型可能先调用日程工具再追问。现在提示词、路由 guardrail、底层时间解析形成三层保护，必须先补齐时刻。
2. 旧安装的 34 条事实位于 TinyDB `semantic_facts`，新运行时只读 `memory_facts`。现在启动时幂等迁移缺失记录，保留旧表和原 doc id，并已把生产事实回填到 Milvus。
3. 首次记忆查询需要同步加载嵌入模型。现在服务启动时由守护线程预热模型和 `memory_facts` collection，启动钩子立即返回，预热状态可从 `/api/system/health` 查看。
4. 大批事实原本逐条触发 TinyDB JSON 重写。现在无重复、无冲突的事实会一次性落盘；重复键和冲突槽仍回退到原严格合并路径。
5. 澄清回复原本只有自然语言。现在 `final_answer` 同时返回兼容文本和 `response_state=needs_user_input`，普通完成回复为 `completed`。

## 目标流程核对

```text
用户请求
  -> Source Eval 判断可能需要的资料类型（只作软建议）
  -> 主管判断是否缺资料
     -> 记忆/生活记录：search_knowledge
     -> 归档文件：file_manage
     -> 专题资料/外网：web_capability.collect
     -> 已选数据块需全文：check
  -> 资料是否足够
     -> 口头问题：final_answer
     -> 需要产物/修改：delegate_agent + confirmed_task_package
        -> 纯文件资料操作：native_direct
        -> 实质创作/专项工作：collaborative，由 toolkit 主持、协作、验收、汇报
  -> 只有系统无法自取且用户必须决定/提供的信息才追问
```

该流程与目标一致。执行智能体不应在运行中反复向用户补需求；主管应在发包前把目标、材料、边界、交付和验收标准整理进 `confirmed_task_package`。

## 模块核验矩阵

| 区域 | 场景 | 验证层级 | 结果 |
| --- | --- | --- | --- |
| Source Eval | memory/files/materials/execution 关联；专题、Bilibili 与普通归档隔离 | 34 项边界测试 + 本地 embedding | 通过 |
| `check` | 空资料不允许盲目注入；已有证据在 check/final/delegate 间保留来源 | 状态机/证据链测试 | 通过 |
| `search_knowledge` | 记忆意图、生活数据、时间线、关系抽取、知识库隔离 | 生成数据 + 实际 TinyDB/Milvus | 通过 |
| `file_manage` | 文件名定位、扩展名意图、多候选排序、正文取材、可见卡片与静默取材分离、路径范围保护 | 生成文件样例 + 服务级调用 | 通过 |
| `web_capability` | 专题资料先本地预检、必要时联网；状态恢复；SearXNG 实际检索 | 单元/状态测试 + 真实网络请求 | 通过 |
| `schedule` | reminder/task 区分、重复规则、时间线桥接、缺时间先追问 | 确定性解析 + 临时数据写入 + 真实模型路由 | 通过 |
| `delegate_agent` | toolkit 始终主持；native/collaborative 分流；显式 CLI 偏好；peer 拒绝 | 调度单测 + 真实 toolkit 任务 | 通过 |
| `final_answer` | 资料不足时继续收集；系统无法获得路径/时间时合并追问；成功执行后不重复调度 | guardrail + 真实模型案例 | 通过 |
| 记忆存储 | 事实抽取、证据等级、冲突槽、忽略/删除、旧表迁移、批量导入、向量排序 | 隔离质量集 + 生产 34 条事实回填 + 1000 条批量写入 | 通过 |

## 实际场景结果

### 主管路由

- “修复项目里的 Python 脚本”但不给路径：真实模型直接询问项目目录/脚本路径，并明确不进行全盘扫描。
- “明天提醒我交周报”但不给时刻：修复前模型判断出缺时间却仍先选 `schedule`；修复后真实调用链为 `final_answer`，回复要求补充具体时刻，未触发写入。
- 已知项目路径的代码修复：进入 `delegate_agent`，toolkit 为主持者，`execution_strategy=collaborative`。
- 文件、专题/外网、记忆的路由边界测试均通过；Source Eval 只提供证据，不替代主管成为第二个硬路由器。

### 文件与 toolkit

真实 toolkit 测试生成并验收了以下三类结果：

- 根据 JSON 生成 PNG 图表和说明 Markdown。
- 搜索多个本地文件、读取片段并生成引用报告。
- 读取、定位、替换并追加本地 Markdown 内容。

运行记录位于 `server/scripts/agent_toolkit_real_task_runs/20261014-190355/`。这证明工具提示不仅能被模型理解，而且能完成实际文件操作并留下执行历史。

### 联网与基础服务

- SearXNG `healthz`：HTTP 200。
- 真实查询 `OpenAI official latest` 返回官网、OpenAI News、官方 release notes 等结果。
- Milvus `healthz`：HTTP 200；MinIO、etcd、Milvus 容器健康。
- localhost gRPC/HTTP 已绕过系统代理，业务连接正常。
- 当前 Milvus collection 中不存在测试遗留的 `diag_memory_*` 集合。

### 记忆质量与性能

- 质量报告：11 项期望，0 失败；5 条语义事实均保留证据，1 条弱/推断事实被正确标记。
- 隔离向量测试：语义正确的事实排第一；向量置信度约 0.7546；忽略/删除后不再命中。
- 生产事实：旧表 34 条已迁移并回填 34 条向量；“桌面端运行时数据目录在哪里”首条命中 `%APPDATA%/chat-vue/runtime/data`。
- 未预热时生产冷查询约 10.49 秒，主要是首次加载本地 BGE；同一进程热查询 5 次平均约 104 毫秒。
- 启动预热调用约 1–2 毫秒返回，后台约 17–20 秒完成本机 BGE、首轮编码与 Milvus collection 加载，状态为 `ready`；预热后的首次真实查询约 122 毫秒，随后约 101–104 毫秒，页面和请求线程不等待预热。
- 300 条隔离数据顺序写入优化后约 3.32 秒，文本查询平均约 28.9 毫秒。
- 1000 条无冲突事实通过新批量入口约 0.09–0.14 秒写入；重复事实的证据合并与冲突替换仍走严格路径。
- 5000 条批量预置后的文本查询约 0.56 秒；规模继续增大时应考虑 SQLite/专用事实表，而不是无限扩展 TinyDB JSON。

## 本轮关键修正

- `route_guardrails.py`：增加日程具体时刻写入保护；缺时刻直接追问。
- `task_prompts.py`：补充“不要先调用 schedule 再追问”的反例和规则。
- `tinydb_util.py`：旧 `semantic_facts` 到 `memory_facts` 的幂等迁移；冲突索引、批量向量同步和查询优化。
- `vector_store.py`：事实批量编码、批量删除。
- `memory_vector_warmup.py` / `resource_manager.py`：非阻塞记忆向量预热与可观测状态。
- `task_processor.py` / `task_io.py` / `IntactView.vue`：澄清回复结构化为 `needs_user_input`，SSE 与前端消息组保留该状态，同时兼容原文本协议。
- `memory_identity.py`：用户别名缓存与显式失效。
- `resource_manager.py` / `kb_manager.py`：本地 Milvus 连接绕过系统代理。
- Milvus Compose：改用可拉取的 `milvusdb/minio` 镜像。

## 仍需保留的限制

1. `server/scripts/test_task_memory_vector.py` 指向已经退役的 workbench task-memory 路径，不属于当前主管记忆链；应单独删除或归档，不能拿它代表当前记忆失败。
2. TinyDB 的批量写入已解决迁移速度，但它仍是单 JSON 文件；事实规模长期达到数万条时，应迁到 SQLite/专用事实表。

## 最终判断

当前版本已经满足“先尽量收齐资料，再回答或委派；只有不可自取的关键缺口才问用户”的核心设计。主要模块均有可运行证据，不只是静态阅读。冷启动、批量迁移与澄清状态也已补齐；记忆库在完成旧表迁移和生产向量回填后，已进入可实际验证状态。

