# delegate-agent 方案设计

## 2026-06-03 安全边界补充

```text
项目 | 当前设计 | 说明
默认共享目录 | data/chaco/current_work | 未配置 allowedRoots 时不再暴露整个 data/chaco
共享目录配置 | peer.node.resourceSharing.allowedRoots | 显式白名单优先，路径不存在不参与搜索
下载大小上限 | peer.node.resourceSharing.maxDownloadBytes | 同时限制入站提供下载和本机导入远端文件的接收上限
资源票据 | 绑定 request_id 和 source_peer | 下载方必须延续查询时的来源身份
入站来源校验 | peer.node.requireRegisteredPeer | 默认关闭；开启后 chat/delegate/resource 查询必须来自已启用 registry peer
调用记录 | data/peer_agents/call_log.json | 记录 chat/delegate/resource query/import/download 的核心状态
失败结构 | status/failure_kind/failure_summary | 资源交换失败按认证、网络、超限、远端拒绝分类
```

```text
新增决策 | 原因
DEC-008 默认资源共享只开放 current_work | 避免远程查询扫到 data/chaco 下的非工作资料
DEC-009 入站已登记来源校验做成开关 | 兼容单向登记场景，同时支持严格环境
DEC-010 远程调用日志只存核心字段 | 为二次调度提供依据，避免保存完整敏感响应
DEC-012 本机导入远端文件也执行 maxDownloadBytes | 避免只约束远端共享、不约束本机接收
DEC-013 资源交换失败返回结构化字段 | 方便后续多机调度判断是否重试、换节点或提示用户
```

## 2026-06-03 本机 provider 队列补充

```text
项目 | 当前设计 | 说明
同步聊天 | target_kind=local_provider, chat_mode=0 | 直接调用 run_local_external，返回 completed 和 final_text
异步任务 | target_kind=local_provider, chat_mode=1 | 提交 local_provider_dispatch_queue，返回 queued 和 request_id
状态查询 | /api/agent/peer/chat/status | 通过 message_cache 的 peer_<request_id> 读取 queued/running/completed/failed 和 final_text
前端轮询 | PeerNodeSetupView.vue | queued/task_queued 都进入轮询，local_provider 不再提前按同步结果结束
状态持久性 | 进程内临时缓存 | 适合短任务轮询，不保证后端重启后恢复
```

## 2026-06-04 事件循环阻塞治理

```text
项目 | 当前设计 | 说明
peer 探测/快速添加 | control lane | 网络探测和远端回登不占用后端事件循环
远程聊天/状态拉取 | control lane | requests 和本机 provider 同步调用放入受限后台队列
入站聊天/委托 | control lane | 远端调用本机智能体时不阻塞其他页面接口
资源查询/导入 | control lane | 本机查远端、远端查本机、远端文件导入均受队列保护
队列拒绝 | 503 server_busy | 队列满时返回结构化忙碌信息，前端可提示稍后重试
```

## 设计摘要

- 目标：重构远程协作职责边界，支持跨主机资料交换，并为独立多机开发编排提供基础能力。
- 主要方案：将现有能力拆成 `local-provider`、`peer-registry`、`peer-resource`、`peer-chat`，另设 `distributed-dev` 编排边界。
- 关键取舍：普通主管模型只调用资料交换和本机 provider；多机开发采用固定流程。
- 功能边界：远程协调基础层，不是多机开发总调度器。
- UI 部分：`独立模块`

### 2026-07-16 统一执行调度器（设计确认）

```text
方向 | 组织层「干活」统一走升级后的 delegate_agent 调度器；agent_toolkit 作为调度器内可调度 agent（默认），与 CLI/peer 并列
资料 | 仍留在组织层（search_knowledge / web / file_manage），方便直接 final_answer
任务包 | 继续用 confirmed_task_package + TaskIn 与调度器通信
Skills | 配置可见、执行自选；主对话面板预选 skills 带入可删
平替 | toolkit 路径必须平替原 agent_dispatch 回传；并覆盖原 delegate 全部能力
详设 | doc/modules/delegate-agent/unified-scheduler.md
```

## 目标结构

```text
功能模块 | 职责 | 主要代码位置 | 说明
local-provider | 调用本机 codex/claude/opencode | delegate_agent/external.py, adapters/, local_provider_session.py | 保留现有能力
peer-registry | 远程节点登记、发现、探测、认证 | delegate_agent/peer.py, views/agent.py | 复用现有基础
peer-chat | 用户直接与远程主机交流 | views/agent.py, PeerNodeSetupView.vue | 保留现有工作台
peer-resource | 跨主机文件/摘要/文本资料查询与导入 | delegate_agent/peer_resource.py | 已实现第一阶段
distributed-dev | 多机器开发固定编排 | 后续独立模块/服务 | 不放入普通 delegate_agent 工具自由决策
```

## 连接登记流程

```text
场景 | 动作 | 结果 | 说明
A 快速添加 B | A 探测 B /peer/node-info 并写入 A 的 registry | 单向登记 | 默认行为，B 不会自动登记 A
A 勾选请求双向登记 | A 导入 B 后调用 B /peer/inbound/register | 条件性双向登记 | B 必须启用 peer、允许入站、通过鉴权且开启 allowAutoRegisterInbound
B 拒绝自动登记 | B 返回 auto_register_disabled | A 仍保留 B | 双向登记失败不回滚本机导入
测试连通 | A 调用 B /peer/node-info | 更新 A 中 B 的 metadata.last_probe | 成功时同步节点摘要和 provider 摘要
```

## 流程

```text
步骤 | 来源 | 动作 | 目标 | 说明
1 | 主管智能体或用户 | 发起资源查询 | peer-resource | 查询远程是否有文件/资料/数据
2 | peer-resource | 选择 peer | peer-registry | 可单节点或多节点
3 | peer-resource | 发送 resource/query | 远程 peer | 返回命中列表和资源票据
4 | 用户或系统 | 选择导入 | peer-resource | 拉取文件或文本资料
5 | peer-resource | 保存导入结果 | workspace/peer_imports | 记录来源和元数据
6 | 后续模块 | 使用导入资料 | file-manage 或 agent-dispatch | 继续本机处理
```

## 软件开发协调流程

```text
步骤 | 来源 | 动作 | 目标 | 说明
1 | 用户 | 提交开发任务 | distributed-dev | 独立入口，不走普通 delegate_agent 自动调度
2 | distributed-dev | 整理本机资料 | file-manage / agent-dispatch | 形成任务上下文
3 | distributed-dev | 拆分子任务 | 固定编排逻辑 | 生成子任务和验收标准
4 | distributed-dev | 分发给多 peer/provider | peer task API / local-provider | 多主机执行
5 | distributed-dev | 回收结果 | 任务状态表 | 收集报告、文件、patch
6 | distributed-dev | 汇总和验证 | 本机 workspace | 生成最终结论
```

## 委托任务包

```text
字段 | 说明
task_dir | data/chaco/supervisor/_tasks/<package_id>/
task_path | 稳定完整任务 `TASK.md`
current_turn_path | 本轮增量 `CURRENT_TURN.md`
request_json_path | `turns/<turn_id>/request.json`
result_path | `turns/<turn_id>/result.json`
workspace_dir | 主管统一工作目录
```

执行规则：

```text
1 | 新目标创建任务包；继续目标只新增 turn，不重复完整任务。
2 | local_provider 模式通过 CLI 模板变量传入 workspace 和 package 文件路径。
3 | peer 模式把任务包来源写入 delegate_origin；远端收到后会在自己的节点重新生成本地任务包。
4 | distributed-dev 子任务统一复用该任务包机制，不再直接调用本机 provider 或 peer 请求。
5 | peer_provider 分发时通过 task_input.meta.target_provider 指定远端本机 provider。
```

当前支持的 peer delegate reason：

```text
coding_task
user_explicit
delegated_task
distributed_dev_subtask
```

## 接口使用

```text
接口 | 方向 | 归属 | 说明
/api/agent/peer/config | 输入/输出 | peer-registry | 保留
/api/agent/peer-registry | 输入/输出 | peer-registry | 保留
/api/agent/peer/inbound/register | 输入 | peer-registry | 远端请求本机登记其节点信息
/api/agent/peer/chat/send | 输入 | peer-chat | 保留
/api/agent/peer/resource/query | 输入 | peer-resource | 已实现
/api/agent/peer/inbound/resource/query | 输入 | peer-resource | 已实现
/api/agent/peer/inbound/resource/download/<resource_id> | 输出 | peer-resource | 已实现
/api/agent/peer/resource/import | 输入 | peer-resource | 已实现
/api/agent/distributed-dev/* | 输入/输出 | distributed-dev | 后续独立设计
```

## UI 设计

```text
界面/路由 | 交互目标 | 状态来源 | 调用接口 | 说明
/peer-settings | 配置本机节点、provider、远程节点 | config.json, registry.json | /peer/config, /peer-registry | 保留并补能力字段
/peer-nodes | 直接聊天、选择远程目标、进入资源页 | peer workbench state | /peer/workbench, /peer/chat/* | 保留原交流界面，只增加跳转按钮
/peer-resources | 资源查询、命中结果、导入记录 | peer workbench state, resource cache | /peer/resource/* | 新增页面，不替换 /peer-nodes
后续 distributed-dev 页面 | 多机开发任务计划、分发、状态和汇总 | distributed-dev job store | /distributed-dev/* | 单独区域
```

## 状态与数据

```text
状态/数据 | 归属 | 生命周期 | 说明
data/external_agents/config.json | local-provider / peer-registry | 长期 | Provider 和本机节点配置
data/peer_agents/registry.json | peer-registry | 长期 | 远程节点列表
data/external_agents/sessions/ | local-provider | 长期/可清理 | 本机 provider 会话
message_cache: peer_<request_id> | local-provider | 临时/可清理 | 本机 provider 异步队列状态和最终回复
data/workspace/peer_imports/ | peer-resource | 用户管理 | 远程导入文件
data/peer_agents/resource_cache.json | peer-resource | 可清理 | 资源票据、远程查询和导入记录
data/distributed_dev/jobs/ | distributed-dev | 项目过程数据 | 后续：多机开发任务状态
```

## 决策

```text
ID | 决策 | 原因 | 日期
DEC-001 | 普通 delegate_agent 不做多机开发自由编排 | 模型临时调度不稳定 | 2026-05-26
DEC-002 | 资源交换使用独立 peer-resource 协议 | 文件/数据交换需要结构化结果和传输控制 | 2026-05-26
DEC-003 | 多机器开发另设 distributed-dev 编排 | 需要固定任务生命周期和 UI 状态 | 2026-05-26
DEC-004 | 第一版远程文件传输采用本机拉取 | 降低安全风险，避免未请求推送 | 2026-05-26
DEC-005 | 资源查询新建页面，远程工作台只加入口按钮 | 保留现有主机交流体验，避免把聊天页改成复杂工具页 | 2026-05-26
DEC-006 | 快速添加默认只做单向登记 | 避免连接一台设备时隐式修改对方注册表 | 2026-06-02
DEC-007 | 自动回登需要目标机显式开启 allowAutoRegisterInbound | 入站调用权限和注册表写权限分离 | 2026-06-02
DEC-011 | 本机 provider 异步模式必须走本机队列 | 保持 chat_mode=1 与远端任务一致，便于前端按 request_id 轮询 | 2026-06-03
DEC-012 | 本机导入远端文件执行本机 maxDownloadBytes | 接收端应能按自身策略拒绝过大远程资源 | 2026-06-03
DEC-013 | 资源交换失败结果结构化 | 为二次调度提供可机器判断的失败原因 | 2026-06-03
DEC-014 | peer 网络和资源交换同步慢调用必须进入 control lane | 避免远程连接或文件交换卡住后端事件循环和页面切换 | 2026-06-04
DEC-015 | delegate-agent 为外部 CLI 调用生成标准任务包 | 本系统负责资料和计划，外部智能体负责执行 | 2026-06-09
DEC-016 | distributed-dev 子任务分发复用 delegate-agent 任务包 | 避免多套调度协议和产物目录 | 2026-06-09
DEC-017 | 外部 CLI 只开放任务 workspace 写入权限 | 降低误写项目根目录风险，产物更易汇总 | 2026-06-09
```

## 约束

```text
ID | 约束 | 影响
C-001 | 保持现有 provider 配置和 peer chat 兼容 | 不能破坏现有 UI/API
C-002 | 资源下载必须限制目录、大小和有效期 | 需要资源票据或临时 ID
C-003 | 多机器开发不进入 task-router 普通工具自由选择 | 需要独立入口和状态机
C-004 | UI 需要区分聊天、资源查询、多机开发 | 聊天保留在 /peer-nodes，资源查询进入 /peer-resources，多机开发后续单独页面
C-005 | 远端自动登记只使用本机配置的共享 token 环境变量 | 不信任远端传入的 token_env
```

## 风险

```text
ID | 风险 | 缓解方式 | 状态
R-001 | 资源协议设计过大导致第一版难落地 | 第一版只做文件/摘要/文本资料 | 打开
R-002 | 远程下载安全边界不清 | 使用资源票据、过期、目录白名单 | 打开
R-003 | 现有 service.py 职责继续膨胀 | 新增 peer-resource 服务并逐步拆分 | 打开
R-004 | distributed-dev 与 teamwork 重复 | 借鉴执行记录，不直接混用 | 打开
```

## 验证说明

- 第一轮已实现 resource/query、inbound resource/query、inbound resource/download 和 resource/import。
- 已补快速添加的可选双向登记和连接状态刷新。
- 已新增双节点回归脚本 `server/scripts/test_peer_registration_dual_node.py`，覆盖单向登记、双向拒绝、双向成功、远程聊天、入站委托、文件查询导入和掉线 probe。
- 多机开发编排先做设计，不与资源交换同批实现。
