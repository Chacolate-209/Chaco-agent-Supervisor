# delegate-agent 模块概览

## 2026-06-03 模块状态补充

```text
能力 | 状态 | 核心文件
入站来源严格校验 | 可配置 | peer.node.requireRegisteredPeer
资源共享白名单 | 已实现 | peer.node.resourceSharing.allowedRoots
资源票据来源绑定 | 已实现 | data/peer_agents/resource_cache.json
远程调用日志 | 已实现 | data/peer_agents/call_log.json
本机 provider 队列 | 已实现 | local_provider_queue.py, message_cache
```

## 模块

- 名称：`delegate-agent`
- 功能边界：远程主机协作、本机外部智能体调用、跨主机资料交换。
- UI 部分：`独立模块`
- 状态：`活跃`
- 负责人：项目维护者
- 最后更新：2026-05-26

## 2026-11-01 多实例调度与项目级咨询

主管调度使用稳定任务包：一个 `package_id` 保存围绕明确成果的协作目标，每次执行新增 `turn_id`。一个包可由不同 CLI/智能体接续推进，包目录是共享事实源，执行器实例通过 `agent_slot_id / thread_id / native_session_id` 单独管理。能力咨询按主管会话隔离，只读接收当前任务简报；不带入其他项目的咨询历史。咨询行为由 `chaco-capability-consultant` Skill 维护。

## 2026-11-02 CLI 定位与并发上限

- 同一主管会话内，同一个 CLI provider 最多同时运行 3 个任务；新实例和旧任务包续接共用该上限。
- 不同 provider、不同主管会话分别计数。
- Provider 配置支持最多 6 个 `roleTags`。标签描述当前实际接入模型的定位，而不是 CLI 品牌，供主管提示词和项目级能力咨询目录读取。
- 简单、低风险且容易验收的阶段优先交给标有“简单任务 / 快速 / 低成本”的执行者；深度推理和主力执行者保留给困难阶段。

## 职责

- 管理远程主机登记、发现、探测和认证。
- 支持与远程主机直接聊天和人工协作。
- 支持跨主机资料、文件和数据查询交换。
- 支持调用本机外部智能体：`codex`、`claude`、`opencode`。
- 为独立的多机器开发编排提供远程节点和本机执行器能力。

## 非职责

- 不由普通主管模型临时自由编排多机器开发流程。
- 不直接承担复杂开发任务的拆分、分发、合并和验收。
- 不替代 `file-manage` 的本地归档检索。
- 不替代组织层资料工具（记忆/联网/归档）的直接回答路径。
- 本机 workspace 执行统一由调度器内 `toolkit.local` 承担；旧 `agent_dispatch` 不再作为并列入口。
- 工作画像存储与 brief 规范见 `doc/modules/capability-registry/`；调度器负责消费 brief 选型。

## UI 说明

```text
界面/路由 | 对应功能 | 前端路径 | 后端接口 | 说明
/peer-settings | 节点、Provider、远程连接配置 | chat/src/views/PeerNodeConfigView.vue | /api/agent/peer/config, /api/agent/peer-registry | 配置管理
/peer-nodes | 远程工作台、直接聊天、资源查询入口按钮 | chat/src/views/PeerNodeSetupView.vue | /api/agent/peer/workbench, /api/agent/peer/chat/* | 保留原交流界面
/peer-resources | 远程资源查询、导入、导入记录 | chat/src/views/PeerResourceView.vue | /api/agent/peer/resource/* | 新页面，不替换 /peer-nodes
```

## 代码路径

```text
路径 | 用途 | 说明
server/app/core_tool/delegate_agent/service.py | 委托服务 | 调度选型、稳定任务包 turn、固定 CLI thread 与结果落盘
server/app/core_tool/delegate_agent/task_packages.py | 稳定任务包 | TASK.md、CURRENT_TURN.md、turn 审计和并发保护
server/app/core_tool/delegate_agent/interactive_terminal.py | 原生终端 | 白名单命令、PTY、同 session TUI 恢复
server/app/core_tool/delegate_agent/peer.py | peer 协议 | 注册表、发现、探测、认证、远程 chat/delegate
server/app/core_tool/delegate_agent/peer_resource.py | 资源交换 | peer 资源查询、票据、下载、导入
server/app/core_tool/delegate_agent/config.py | 配置 | Provider 和 peer 本机节点配置
server/app/core_tool/delegate_agent/external.py | 本机 Provider 调用 | 自动选择并调用本机外部智能体
server/app/core_tool/delegate_agent/local_provider_queue.py | 本机 Provider 队列 | chat_mode=1 时异步执行并写入 message_cache
server/app/core_tool/delegate_agent/local_provider_session.py | 本机会话 | 本机 provider 的持续会话记录
server/app/core_tool/delegate_agent/adapters/ | CLI 适配 | codex、claude、opencode 命令适配
server/app/views/agent.py | API | agent、peer、provider、入站接口集中处
chat/src/api/peer.js | 前端 API | 远程配置和工作台请求封装
chat/src/views/PeerResourceView.vue | 资源页面 | 远程资源查询和导入
```

## 依赖

```text
依赖 | 方向 | 用途 | 说明
task-router | 被使用 | 内部工具调用入口 | 当前 `delegate_agent` 由 task_processor 调度
file-manage | 使用 | 本地资料索引和归档能力 | 后续资源查询结果可交给它继续检索
agent-toolkit | 使用 | 本机 workspace 执行 | 作为调度器内 toolkit.local 执行器
frontend-ui | 被使用 | 远程配置和工作台 UI | UI 独立记录
```

## 数据

```text
路径/Schema | 用途 | 来源 | 说明
data/external_agents/config.json | Provider 和 peer 本机配置 | DelegateAgentConfigStore | 已存在
data/external_agents/sessions/ | 本机 Provider 会话 | LocalProviderSessionStore | 已存在
message_cache: peer_<request_id> | 本机 Provider 队列状态 | local_provider_queue | 进程内临时状态
data/peer_agents/registry.json | 远程节点注册表 | PeerRegistryStore | 已存在
data/workspace/peer_imports/ | 远程导入资料 | peer-resource | 已实现
data/peer_agents/resource_cache.json | 资源票据、远程查询和导入记录 | peer-resource | 可清理缓存
data/chaco/supervisor/_tasks/<package_id>/ | 稳定任务包 | StableTaskPackageStore | 完整合同、当前增量和逐轮审计
```

## 2026-10-29 任务包状态

```text
项目 | 当前实现
任务包目录 | data/chaco/supervisor/_tasks/<package_id>/
完整任务 | TASK.md（同包后续轮次不重写）
当前增量 | CURRENT_TURN.md（每轮原子替换）
逐轮审计 | turns/<turn_id>/{request.json,result.json,artifacts.json}
可复用记录 | work_notes.md
参考资料 | materials/
资料块正文 | materials/context/<turn_id>/block-<id>.md
资料块清单 | materials/context/<turn_id>/manifest.json
消费回执 | materials/context/<turn_id>/usage.json（只记录实际采用的 block ID）
强制协议 | workspace/skills/chaco-delegation-protocol/SKILL.md
```

约束：

```text
1 | 新任务用 package 创建稳定合同；继续任务只传 package_id 与本轮 query。
2 | 同一 package 同时只允许一个 running turn；同一 agent slot 同时只允许一个后台任务或 TUI。
3 | CLI 最终答复保持自然语言，机器状态与产物由服务写入当前 turn 文件。
4 | 原生 session 只有在 provider 明确报告无效时才废止；网络超时不触发静默新会话。
5 | toolkit 与外部 CLI 读取同一份 material 文件；未读取正文的块不得写入 usage.json，也不得被记为 consumed/derived。
```

当前 CLI 模板：

```text
codex | codex exec --approve-for-me --add-dir {WORKSPACE_DIR} {PROMPT_STDIN}
codex resume | codex exec --json resume {SESSION_ID} - {PROMPT_STDIN}
claude | claude -p {PROMPT_STDIN} --output-format json --json-schema {SCHEMA} --permission-mode acceptEdits --add-dir {WORKSPACE_DIR}
claude resume | claude -r {SESSION_ID} -p {PROMPT_STDIN} --output-format json --permission-mode acceptEdits --add-dir {WORKSPACE_DIR}
```

编码约定：

```text
外部 CLI 子进程默认注入 PYTHONUTF8=1、PYTHONIOENCODING=utf-8、LANG/LC_* 为 C.UTF-8。
Windows 下读取或修改 data/external_agents/config.json 时必须按 UTF-8 处理，避免中文配置乱码。
```

## 脚本

```text
脚本 | 用途 | 命令 | 是否修改状态
无 | 无 | 无 | 否
```

## 链接

- 需求分析：`doc/modules/delegate-agent/requirements-analysis.md`
- 设计：`doc/modules/delegate-agent/design.md`
- 待办：`doc/modules/delegate-agent/todo.md`
- API：`doc/modules/delegate-agent/api.md`
- 修改日志：`doc/change-log.md`

## 待决问题

```text
ID | 问题 | 阻塞内容 | 默认处理
Q-001 | 远程资源下载保存到 workspace 还是归档库 | 资源导入实现 | 默认保存到 data/workspace/peer_imports/
Q-002 | 多机器开发编排是否复用 teamwork 存储结构 | distributed-dev 设计 | 默认新建独立编排状态，借鉴 teamwork
Q-003 | 远程主机是否允许主动推送文件 | 文件交换安全模型 | 默认只允许本机拉取，不接受未请求推送
Q-004 | 资源查询页面路由名是否使用 `/peer-resources` | 前端路由命名 | 默认使用 `/peer-resources`
```
