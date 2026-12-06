# delegate-agent 实施计划

## 2026-10-29 稳定任务包与 CLI 原生续接（当前环境验收完成）

完整改造表与逐项验收标准见：`task-package-continuation-plan.md`。

已完成稳定 package/turn、协议 Skill、精简 JSON、原生 resume、session 失效分类、并发互斥、包列表聚合、项目图谱去重与 Intact 原生 TUI 接入。Codex、Claude 已完成真实双轮；桌面版 DeepSeek Harness 已识别并验证 headless session 新建/续接，当前仅因缺少 `DEEPSEEK_API_KEY` 未完成模型回答，且其桌面包没有可嵌入的独立 TUI profile。Intact 已人工核对输入锁定、完成自动接入、退出重连、进程树清理和 1100×720/1920×1080 显示；OpenCode、Antigravity 待本机安装后补真实烟测。

---

## 2026-07-16 统一执行调度器（待实施）

详设：`unified-scheduler.md`

```text
TASK-US-01 | schedule 内核：resolve_executor → toolkit | cli | peer | 依赖画像 brief | 未开始
TASK-US-02 | 抽取 task_processor._agent_dispatch 的 TaskIn 构造为可复用函数，供调度器调 toolkit | 未开始
TASK-US-03 | toolkit 路径结果适配：data_block/file_names/history/TaskOut 与 dispatch 平替（P-01～P-11） | 未开始
TASK-US-04 | CLI/peer 回归：覆盖 D-01～D-06，selection_reason 保留 | 未开始
TASK-US-05 | 组织层兼容：agent_dispatch 转发 schedule(toolkit) 或双写入口 | 未开始
TASK-US-06 | 提示词收敛：执行统一 delegate_agent；弱化双入口 | 未开始
TASK-US-07 | 主对话去掉 skills 预选带入（配置目录保留，执行自选） | 未开始
TASK-US-08 | toolkit.local 工作画像 entry + 配置 UI | 未开始
```

验收：workspace 写作任务经调度器 toolkit 路径与今日 agent_dispatch 用户可见结果等价；显式 codex/peer 不回归。

---

## 2026-06-03 安全增强任务

```text
TASK-014：目的：收紧文件交换和远程调用安全边界。
预计文件/模块：peer_resource.py, peer.py, views/agent.py, config.py
验收标准：默认资源共享只搜索 current_work；资源 ticket 绑定来源；可配置 requireRegisteredPeer；远程调用写入 call_log。
验证方式：compileall；server/scripts/test_peer_registration_dual_node.py。
状态：已完成

TASK-015：目的：修复本机 provider 异步队列路径。
预计文件/模块：views/agent.py, local_provider_queue.py, PeerNodeSetupView.vue, test_delegate_agent_peer.py
验收标准：target_kind=local_provider 且 chat_mode=1 时返回 queued 和 request_id；/peer/chat/status 能轮询到 completed/failed 和 final_text；前端对 queued/task_queued 统一进入轮询。
验证方式：compileall；server/scripts/test_delegate_agent_peer.py。
状态：已完成

TASK-016：目的：让本机导入远端文件时执行本机下载大小上限。
预计文件/模块：peer_resource.py, views/agent.py, test_peer_registration_dual_node.py
验收标准：本机 resourceSharing.maxDownloadBytes 低于远端文件大小时，resource/import 拒绝导入；恢复上限后可正常导入。
验证方式：compileall；server/scripts/test_peer_registration_dual_node.py。
状态：已完成

TASK-017：目的：补资源交换异常场景和失败结构。
预计文件/模块：peer_resource.py, test_peer_registration_dual_node.py
验收标准：无命中返回成功空结果；目标 peer 不存在返回失败空结果；认证失败暴露 status_code=401 和 failure_kind=auth_failed；下载超限暴露 failure_kind=download_too_large。
验证方式：compileall；server/scripts/test_peer_registration_dual_node.py。
状态：已完成

TASK-018：目的：补资源交换票据和目录边界回归。
预计文件/模块：test_peer_registration_dual_node.py
验收标准：allowedRoots 能隐藏白名单外文件；singleUseTickets 开启后同一票据第二次导入失败；重复导入不同票据时不覆盖已有文件。
验证方式：compileall；server/scripts/test_peer_registration_dual_node.py。
状态：已完成

TASK-019：目的：治理远程连接和资源交换导致的后端事件循环阻塞。
预计文件/模块：views/agent.py, execution_lanes.py
验收标准：peer 探测、快速添加回登、远程聊天、入站委托、资源查询和导入等慢调用进入 control lane；队列满时返回 503 server_busy。
验证方式：compileall；前端远程连接/资源查询手工回归。
状态：已完成

TASK-020：目的：让外部 CLI 委托任务拥有标准任务包和可写 workspace。
预计文件/模块：delegate_agent/service.py, adapters/common.py, adapters/*.py, config.py, data/external_agents/config.json
验收标准：同一目标生成稳定 `TASK.md`，每轮原子更新 `CURRENT_TURN.md` 并归档到 `turns/<turn_id>/`；CLI 模板可使用 `{WORKSPACE_DIR}`；原生 session 可续接；partial/blocked/failed 不误判为完整成功。
验证方式：compileall；本机 Claude CLI 写入 workspace 烟测。
状态：已完成

TASK-021：目的：支持 distributed-dev 通过 peer_provider 指定远端 provider。
预计文件/模块：distributed_dev/service.py, delegate_agent/peer.py, views/agent.py
验收标准：peer 入站接受 distributed_dev_subtask reason；远端入站从 task_input.meta.target_provider 读取目标 provider。
验证方式：compileall；本机结构检查；远程双节点回归后续补。
状态：已完成
```

## 当前确认

```text
ID | 结论 | 状态
C-001 | delegate-agent 保留资料交换、本机 provider、直接 peer 聊天 | 已确认
C-002 | 多机开发编排另设 distributed-dev，不走普通 delegate_agent 自由调度 | 已确认
C-003 | 资源交换第一版只做文件/摘要/文本资料，数据库查询后置 | 已确认
C-004 | 文件传输采用本机拉取，不接受未请求远程推送 | 已确认
C-005 | /peer-nodes 保留原交流界面，只新增按钮跳转资源页 | 已确认
C-006 | 两台机器连接后默认只在发起方登记；双向登记需要发起方勾选且目标机允许自动登记 | 已确认
```

## 第一阶段：peer-resource

```text
TASK-001：
目的：定义资源查询协议和本地服务边界。
预计文件/模块：server/app/core_tool/delegate_agent/peer_resource.py
依赖：无
验收标准：定义 query、match、ticket、download、import 的核心字段；不改现有 peer chat。
验证方式：代码评审和单元/接口测试计划。
状态：已完成

TASK-002：
目的：实现本机发起资源查询。
预计文件/模块：server/app/views/agent.py, server/app/core_tool/delegate_agent/peer.py, peer_resource.py
依赖：TASK-001
验收标准：POST /api/agent/peer/resource/query 可向单个 peer 或 all 查询，返回命中/未命中和错误状态。
验证方式：接口测试：命中、无命中、peer 不可用、认证失败。
状态：已完成

TASK-003：
目的：实现远程入站资源查询。
预计文件/模块：server/app/views/agent.py, peer_resource.py
依赖：TASK-001
验收标准：POST /api/agent/peer/inbound/resource/query 可在允许范围内查询文件/摘要/文本资料。
验证方式：接口测试：关键词、文件名、空 query、超限请求。
状态：已完成

TASK-004：
目的：实现资源票据和本机拉取导入。
预计文件/模块：peer_resource.py, data/workspace/peer_imports/, data/peer_agents/resource_cache.json
依赖：TASK-002, TASK-003
验收标准：可通过 resource_id/ticket 拉取文件到本机导入目录，并写入 metadata。
验证方式：接口测试：下载成功、过期票据、越权路径、重复文件名、大小限制。
状态：已完成

TASK-005：
目的：扩展前端 API 封装。
预计文件/模块：chat/src/api/peer.js
依赖：TASK-002, TASK-004
验收标准：提供 queryPeerResources、importPeerResource 等方法。
验证方式：前端调用检查。
状态：已完成

TASK-006：
目的：新增资源查询页面。
预计文件/模块：chat/src/views/PeerResourceView.vue, chat/src/router/index.js
依赖：TASK-005
验收标准：页面支持选择 peer、输入 query、查看命中、导入资源、查看导入结果。
验证方式：手工 UI 检查和构建检查。
状态：已完成

TASK-007：
目的：保留远程工作台原界面并增加入口按钮。
预计文件/模块：chat/src/views/PeerNodeSetupView.vue
依赖：TASK-006
验收标准：/peer-nodes 原聊天流程不变；新增按钮跳转 /peer-resources，并可携带当前 peer。
验证方式：手工 UI 回归：发送聊天、查看状态、跳转资源页。
状态：已完成

TASK-008：
目的：调整 task-router 对 delegate_agent 的职责边界。
预计文件/模块：server/app/core_tool/core/task_processor.py, server/app/prompt/task_prompts.py
依赖：TASK-001
验收标准：普通 delegate_agent 不做多机开发拆分、分发、合并；资源交换和本机 provider 语义清楚。
验证方式：路由用例检查。
状态：已完成
```

## 第二阶段：distributed-dev 设计

```text
TASK-009：
目的：创建 distributed-dev 独立模块设计。
预计文件/模块：doc/modules/distributed-dev/
依赖：第一阶段协议稳定
验收标准：定义任务生命周期、子任务、远程分发、结果回收、汇总和 UI 状态。
验证方式：设计评审。
状态：待处理

TASK-010：
目的：确认 distributed-dev 不复用旧 teamwork 实现。
预计文件/模块：server/app/views/multi_agent.py, server/app/core_tool/distributed_dev/
依赖：TASK-009
验收标准：旧 teamwork 实现不作为 delegate-agent 或 distributed-dev 的依赖。
验证方式：设计评审。
状态：已关闭
```

## 连接登记增强

```text
TASK-011：
目的：明确并实现两台主机的登记关系。
预计文件/模块：server/app/views/agent.py, chat/src/views/PeerNodeConfigView.vue
依赖：peer-registry
验收标准：quick-add 默认单向登记；勾选双向登记时请求远端 /peer/inbound/register；远端必须显式开启 allowAutoRegisterInbound 才写注册表。
验证方式：后端编译、前端构建、接口结构检查。
状态：已完成

TASK-012：
目的：保存远程主机连接状态。
预计文件/模块：server/app/views/agent.py, data/peer_agents/registry.json
依赖：peer-registry
验收标准：probe 接口写入 metadata.last_probe；成功探测时刷新节点摘要和 provider 摘要。
验证方式：后端编译、前端构建、接口结构检查。
状态：已完成

TASK-013：
目的：补充双节点连接回归测试。
预计文件/模块：server/scripts/test_peer_registration_dual_node.py
依赖：TASK-011, TASK-012
验收标准：两个临时节点使用独立数据目录和端口，覆盖单向 quick-add、双向登记拒绝、双向登记成功、远程聊天、入站委托、文件查询导入、probe 成功/失败状态刷新。
验证方式：chat/.desktop/python-env/python.exe server/scripts/test_peer_registration_dual_node.py
状态：已完成
```

## 验证计划

```text
检查项 | 方法 | 说明
现有聊天回归 | 手工/API | /peer-nodes、/peer/chat/send、/peer/chat/status 不退化
本机 provider 回归 | 手工/API | codex/claude/opencode 配置、会话、调用仍可用
本机 provider 队列回归 | 接口测试 | chat_mode=1 返回 queued；状态接口按 request_id 返回最终结果
主机登记 | 接口测试 | quick-add 单向导入、双向登记成功、目标机拒绝自动登记
连接状态 | 接口测试 | probe 成功/失败均写入 last_probe
资源查询 | 接口测试 | 双节点脚本覆盖文件名命中、ticket 返回、无命中、错误 peer、认证失败
资源导入 | 接口测试 | 双节点脚本覆盖文件保存、元数据、内容一致、本机下载大小上限、下载超限失败结构、单次票据、重复导入不覆盖；仍需补票据过期
目录白名单 | 接口测试 | 双节点脚本覆盖 allowedRoots 隐藏白名单外文件
UI 入口 | 手工 UI | /peer-nodes 只新增入口按钮，/peer-resources 承接资源功能
路由边界 | 代码检查 | 复杂多机开发不由普通 delegate_agent 自由执行
```

## 阻塞项

```text
ID | 内容 | 影响 | 默认处理
B-001 | 允许查询的远程目录范围未配置 | 影响入站查询安全 | 第一版只查明确白名单或摘要索引
B-002 | 导入文件是否进入归档库 | 影响 file-manage 集成 | 第一版只保存到 data/workspace/peer_imports/
B-003 | distributed-dev API 和页面命名未最终确认 | 影响第二阶段 | 默认使用 distributed-dev
```
