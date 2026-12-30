# 项目索引

## 项目

- 名称：Chaco-Supervisor（主管人格：Chaco）
- 目的：个人 AI 助理项目，包含 Python 后端服务、Vue/Electron 前端、多工具调度、知识记忆、工作区执行、外部代理和任务结果管理能力。
- 当前状态：已建立 `delegate-agent` 资料交换模块文档，并完成 `distributed-dev` 阶段式远程开发工作台第一版；旧位置/地图/疲劳功能已从默认运行路径移除；`multi-agent` 主入口已迁移为单智能体任务处理页，角色配置独立到 `/agent-management`；旧团队 workflow 实现已从默认代码中删除，旧 teams 接口返回 410；学习资料处理已迁出为独立软件。

## 模块划分原则

- 后端功能模块以 `server/app/core_tool/core/task_processor.py` 的工具名为主边界。
- `check` 和 `final_answer` 是调度控制节点，不登记为独立业务模块。
- 学习资料处理已迁出，`study-migration` 只记录迁出结果和边界。
- 前端 UI 独立登记，负责承接所有功能模块的页面、路由和交互。
- 后续修改某个功能模块时，优先更新 `doc/modules/<module-name>/` 下的模块文档。

## 目录说明

| 路径 | 用途 | 说明 |
| --- | --- | --- |
| `server/` | 后端服务 | Quart 应用、API 蓝图、调度器、核心工具和扩展能力 |
| `chat/` | 前端应用 | Vue 3、Vite、Electron、页面、组件和 API 封装 |
| `data/` | 项目数据 | 运行数据、模型、知识库、工作区、技能、代理配置 |
| `scripts/windows/` | Windows 开发脚本 | 后端、前端、完整 Web 栈和构建脚本 |
| `guidance-standard/` | 开发辅助规范 | 流程规范和文档规范，不属于项目业务文档 |
| `doc/` | 项目文档 | 项目索引、模块文档和修改日志 |

## 调度控制层

主管暴露 `memory_search`、`memory_timeline`、`file`、`meeting`、`check`、`delegate_agent`、`role_builder`、`schedule`、`final_answer` 九个工具；`library` 只在主页会话（`single_user_main`）出现。`file` 是程序内部的受限文件命令，不是 Linux/bash 环境，可操作 work/（当前会话主管工作目录，可写）、diary/（全局私用，可写）、library/（正式文件库，只读）、materials/（只读）；主页会话另有只读的 exchange/ 交换区和 `library` 文件库管理工具。工具名与字段白名单由 `server/app/prompt/supervisor_prompt_v2.py` 的 `TOOL_CONTRACTS` 单一真源派生，提示词文案也集中在该文件与 `final_answer_prompt.py`。

| 区域 | 职责 | 主要路径 | 后续文档 |
| --- | --- | --- | --- |
| `task-router` | 解析用户请求、维护上下文、澄清需求、选择工具、生成执行任务包、汇总工具结果 | `server/app/core_tool/core/task_processor.py`, `server/app/prompt/supervisor_prompt_v2.py` | `doc/modules/task-router/` |
| `route-guardrails` | 确定性前置校验：缺具体时刻的日程、无目录范围的主机文件查找、成功后重复执行 | `server/app/core_tool/core/route_guardrails.py` | 随 `task-router` 记录 |
| `check` | 读取已选资料全文；仅展开已有数据块，不负责检索 | `server/app/core_tool/core/task_processor.py` | 不单独建文档，随 `task-router` 记录 |
| `final_answer` | 两段式收口：主管完成情况摘要 → 结合执行结果、资料池与角色上下文生成唯一回复并结束循环 | `server/app/core_tool/core/task_processor.py`, `server/app/prompt/final_answer_prompt.py` | 不单独建文档，随 `task-router` 记录 |

## 功能模块登记

| 模块 | 对应工具/区域 | 核心职责 | 主要代码路径 | 后续文档 |
| --- | --- | --- | --- | --- |
| `memory-search` | 主管侧 `memory_search` | 只查长期事实、偏好、实体关系；时间/会话记录走 `memory_timeline` | `server/app/core_tool/knowledge_agent/`, `server/app/core_tool/core/main_manager/`, `server/app/views/semantic_memory.py`, `server/app/views/kb.py`, `server/app/views/kb_manage.py` | `doc/modules/search-knowledge/` |
| `project-memory` | 主管任务包 / Profile 项目图谱 | 把主管会话、任务包和复盘节点组织为项目图谱；经用户审核后把少量经验投影到全局 work 记忆 | `server/app/core_tool/project_memory/`, `server/app/views/project_memory.py`, `chat/src/components/charts/ProjectGraphChart.vue` | `doc/modules/project-memory/` |
| `file-manage` | 主管侧经 `delegate_agent` 进入（`file_manage` 已不是主管工具） | 归档资料库/全局资料库检索、文件定位、参考文本提取；不负责生成或修改工作区产物 | `server/app/core_tool/file/`, `server/app/core_tool/file/file_agent/`, `server/app/views/workspace.py` | `doc/modules/file-manage/` |
| `agent-toolkit` | `delegate_agent` 的内置执行器 | 由 toolkit 主持 workspace 内文件读写、分析和交付物生成；纯文件操作直接完成，实质创作可把专项部分交给本机 CLI，随后统一验收和汇报 | `server/app/core_tool/agent_toolkit/`, `server/app/core_tool/delegate_agent/toolkit_runner.py`, `server/app/views/workspace.py`, `server/app/views/skills.py` | `doc/modules/agent-dispatch/`（历史设计）与 `doc/modules/delegate-agent/` |
| `agent-workbench` | 单智能体委托工作台 | `/agent-management` 管理角色配置和任务模块外部消息入口；`/multi-agent` 负责角色选择、聊天委托、资料导入、结果提交；`task-trigger` 负责手动/Webhook 标准事件进入角色 run | `server/app/core_tool/agent_workbench/`, `server/app/views/agent_workbench.py`, `server/app/extend_util/task_trigger/`, `server/app/views/task_trigger.py`, `integrations/astrbot/astrbot_plugin_chaco_task_trigger/`, `chat/src/views/agent/AgentCreateView.vue`, `chat/src/views/agent/TeamWorkspace.vue`, `chat/src/api/agentWorkbench.js` | `doc/modules/agent-workbench/` |
| `role-builder` | `role_builder` | 主管主动访谈用户的角色需求、职责、交付和人设，按会话保存草稿；信息完整后直接创建可用的 Workbench 固定角色 | `server/app/core_tool/core/role_builder_tool.py`, `server/app/core_tool/core/task_processor.py`, `server/app/core_tool/agent_workbench/service.py` | 随 `task-router` 与 `agent-workbench` 记录 |
| `delegate-agent` | `delegate_agent` | 主管唯一执行调度入口；由本机 toolkit 主持 native/collaborative 两种执行策略，可调用本机 CLI 协作并负责验收汇报；peer 不参与此链路，多机开发另设独立流程 | `server/app/core_tool/delegate_agent/`, `server/app/views/agent.py` | `doc/modules/delegate-agent/` |
| `capability-registry` | 调度侧能力注册（设计中） | 为 CLI/MCP/等注册项维护用户参与的工作画像、子能力说明（含 skills）与同类偏好排序，供调度选型；不进 task_processor | 待实现（贴近调度/delegate 重构，非 `task_processor`） | `doc/modules/capability-registry/` |
| `distributed-dev` | 独立多机开发调度 | 清点本机/远程主机及其智能体，按阶段识别产品意图、拆分功能模块、建立软件 demo，分发子任务，汇总成果并生成最终报告 | `server/app/core_tool/distributed_dev/`, `server/app/views/distributed_dev.py`, `chat/src/views/DistributedDevView.vue`, `chat/src/api/distributedDev.js` | `doc/modules/distributed-dev/` |
| `topic-news-report` | 专题新闻日报 | 按用户关注目标实时收集全网专题新闻，跨来源/多语种聚合成独立每日资料包和报告，并供知识库解析问答 | `server/app/extend_util/topic_news/`, `server/app/views/topic_news.py`, `data/topic_news/` | `doc/modules/topic-news-report/` |
| `schedule` | `schedule` | 主管日程工具：新建时 `kind=schedule` 到点推送、`kind=wake` 到点唤醒主管再判断；调整/取消引用今日简表的 S-编号，无编号时按时间+事项确定性匹配，多解/无解一律反问，绝不落成新建。独立 `schedule_scheduler` 负责每日分析、到点触发、执行后四判断与启动补偿；进程崩溃遗留的 running 由每 tick 租约检查收敛且不自动重跑 | `server/app/core_tool/core/schedule_intent.py`, `server/app/core_tool/core/schedule_tool.py`, `server/app/core_tool/core/main_manager/schedule_manager.py`, `server/app/core_tool/core/main_manager/schedule_scheduler.py` | `doc/change-log.md` |
| `study-migration` | 学习工作台迁出 | 记录学习模块已迁出为独立软件、agent_toolkit 副本方案、Chaco 主程序清理点和文件仓库调整点 | `doc/modules/study-migration/` | `doc/modules/study-migration/` |
| `frontend-ui` | 前端 UI | 聊天、首页、工作区、专题新闻、智能体/远程主机、设置、桌面壳交互 | `chat/src/router/index.js`, `chat/src/views/`, `chat/src/components/`, `chat/src/api/`, `chat/electron.js`, `chat/backendProcess.js`, `chat/preload.js` | `doc/modules/frontend-ui/` |

## 记忆系统

跨模块的记忆设计总览见 `doc/memory-system.md`：写入（会话抽取 → 日结 → 项目审核投影 → 模型冲突裁决）、检索（意图选层 → 打分融合 → memory_packet）、事实强度与软遗忘、本轮引用回显、作用域与策略、性能基线与已知局限。模块细节仍以 `search-knowledge`、`project-memory`、`memory-scope-policy` 为准。

## 主要接口区域

| 模块 | API 前缀 | 后端文件 | 说明 |
| --- | --- | --- | --- |
| `search-knowledge` | `/api/semantic-memory` | `server/app/views/semantic_memory.py` | 语义记忆事实读取和更新 |
| `project-memory` | `/api/project-memory` | `server/app/views/project_memory.py` | 项目列表、任务图谱、节点审核和工作记忆投影 |
| `search-knowledge` | `/api/kb`, `/api/knowledge/pending` | `server/app/views/kb.py`, `server/app/views/kb_manage.py` | 后端知识库、分类、上传、待审核实体关系；当前不保留独立知识库管理页面 |
| `web-capability` | `/api/browser` | `server/app/views/browser.py` | 浏览器任务、站点配置、状态查询；默认不注册，需 `CHACO_ENABLE_BROWSER_AUTOMATION=true` |
| `file-manage` | `/api/workspace/files`, `/api/workspace/files/archive` | `server/app/views/workspace.py` | 工作区/归档文件列表、归档、打开、定位 |
| `agent-dispatch` | `/api/workspace`, `/api/skills`, `/api/mcp`, `/api/multi-agent` | `server/app/views/workspace.py`, `server/app/views/skills.py`, `server/app/views/mcp.py`, `server/app/views/multi_agent.py` | 工作区执行、技能、MCP、tools/skills 配置；旧 teams 路由返回 410 |
| `agent-workbench` | `/api/agent-workbench`, `/api/task-triggers` | `server/app/views/agent_workbench.py`, `server/app/views/task_trigger.py` | 单智能体配置、聊天委托提交、run 状态、执行记录和内部外部消息入口 |
| `delegate-agent` | `/api/agent` | `server/app/views/agent.py` | 外部代理、对等节点、本地代理会话和委托入口 |
| `distributed-dev` | `/api/distributed-dev` | `server/app/views/distributed_dev.py` | 多主机开发调度任务、阶段产物、工作区文件、主机/智能体清单、单项/批量子任务分发、结果回收、汇总和最终报告 |
| `topic-news-report` | `/api/topic-news` | `server/app/views/topic_news.py` | 专题新闻 profile、采集运行、日报读取、实体日期查询、统计、文件打开/定位和知识库资料包解析 |
| `base-tools` | `/api/connect/schedules` 等 | `server/app/views/connect.py` | 日程、移动端同步、系统辅助数据 |
| `frontend-ui` | 无单独后端前缀 | `chat/src/api/` | 前端按功能模块调用后端接口 |

## 运行入口

| 类型 | 命令/文件 | 用途 |
| --- | --- | --- |
| 后端开发启动 | `run_server.bat` | 启动 `server/main.py` |
| 前端开发启动 | `run_frontend.bat` | 启动 Vite 前端，默认访问 `localhost:5090` |
| 完整 Web 栈 | `run_web_all.bat` | 启动后端和前端 |
| 后端健康检查 | `GET /api/system/health` | 检查后端运行状态 |
| 前端开发命令 | `cd chat && npm run dev` | 启动 Vite |
| 前端构建 | `cd chat && npm run build` | 构建前端静态资源 |
| 桌面开发 | `cd chat && npm run electron-dev` | 启动 Electron 开发模式 |
| 桌面打包 | `cd chat && npm run dist` | 准备 Python 运行时并打包 Electron |

## 数据位置

| 路径 | 归属模块 | 说明 |
| --- | --- | --- |
| `data/chat_history.db` | `search-knowledge` / `task-router` | 主管对话历史（SQLite）；按日 JSON 遗留目录已移除 |
| `data/conversations/` | `delegate-agent` | 系统会话绑定的调度智能体线程与任务包索引 |
| `data/project_memory/` | `project-memory` | 项目、任务、复盘节点和工作记忆投影状态（SQLite） |
| `data/memory/`, `data/graphbase/` | `search-knowledge` | 语义记忆、关系、待审核知识数据 |
| `data/model_embedding/`, `data/search/chaco_search.db` | `search-knowledge` | 嵌入模型；可从记忆和文件摘要重建的 FTS5/sqlite-vec 派生索引 |
| `data/file_summaries.json`, `data/chaco/` | `file-manage` | 文件摘要和归档资料 |
| `data/workspace/` | `agent-dispatch` | 工作区文件、交付状态和运行产物 |
| `data/skills/`, `data/tool_profiles/`, `data/agent_toolkit/`, `data/mcp/` | `agent-dispatch` | 技能、工具配置、MCP 和执行配置 |
| `data/agent_workbench/`, `data/agents.json`, `data/task_trigger/` | `agent-workbench` | 单智能体配置扩展字段、任务模块外部消息入口、工作台执行记录、手动/Webhook 事件和输出投递 |
| `data/external_agents/`, `data/peer_agents/`, `data/agents.json` | `delegate-agent` | 外部代理、对等节点、资源票据和远程调用记录 |
| `data/distributed_dev/jobs/` | `distributed-dev` | 多主机开发调度任务、materials/ 资料、outputs/ 阶段产物、子任务状态和回收结果 |
| `data/skills/development-standards/` | `distributed-dev` | 调度智能体可读取的开发流程规范和文档规范副本 |
| `data/topic_news/` | `topic-news-report` | 专题新闻 profile、采集 run、标准化文章、事件簇、实体日期索引、独立资料包、日报产物和 KB 同步台账 |
| `data/schedules.json`, `data/schedules_history.json`, `data/temp/` | `base-tools` | 日程数据和截图临时文件 |

## 共享脚本

| 脚本 | 用途 | 归属 |
| --- | --- | --- |
| `run_server.bat` | 启动后端 | `task-router` |
| `run_frontend.bat` | 启动前端 | `frontend-ui` |
| `run_web_all.bat` | 启动完整 Web 开发栈 | `task-router`, `frontend-ui` |
| `scripts/windows/run_server.ps1` | 准备 Python 环境并运行后端 | `task-router` |
| `scripts/windows/run_frontend.ps1` | 安装依赖并运行前端 | `frontend-ui` |
| `scripts/windows/run_web_all.ps1` | 启动后端、前端 | `task-router`, `frontend-ui` |
| `chat/scripts/prepare-python-env.js` | 准备桌面 Python 运行时 | `frontend-ui` |
| `chat/scripts/verify-desktop-runtime.js` | 验证桌面运行时 | `frontend-ui` |

## 当前约束

| ID | 约束 | 影响 |
| --- | --- | --- |
| C-001 | `doc/` 存项目文档，`guidance-standard/` 存开发规范 | 不把流程/规范技能混入项目业务文档 |
| C-002 | 模块边界优先按 `task_processor.py` 工具名划分 | 后续设计、计划、API 文档按功能模块归档 |
| C-003 | `check`、`final_answer` 是调度控制节点 | 不作为业务模块堆积文档 |
| C-004 | `file-manage` 只负责归档/全局资料检索和取材 | 工作区生成、编辑、下载产物归 `agent-dispatch` |
| C-005 | 学习资料处理不属于 Chaco 主程序 | 独立学习软件位于 `../StudyWorkbenchApp` |
| C-006 | `guidance-standard/` 是开发辅助规范 | `doc/` 只保存项目文档 |
| C-007 | `delegate-agent` 内部调用主要用于资料交换和本机 Provider | 多机器开发调度由独立编排能力处理 |
| C-008 | `distributed-dev` 分配前必须读取主机和智能体清单 | 子任务目标必须来自 inventory 或明确标记为不可用 |
| C-009 | `distributed-dev` 子任务必须返回完成状态、成果或问题 | 主机据此决定是否二次调度 |
| C-010 | `distributed-dev` 阶段产物必须经用户确认后推进 | 资料分析、需求、设计、拆分、执行、汇总按流程生成和确认 |
| C-011 | `distributed-dev` 拆分优先按产品功能模块和 demo 能力划分 | 不按目录或技术层机械拆分子任务 |
| C-012 | `distributed-dev` prompt 要提示智能体使用开发规范 skills | 找不到内置 skill 时读取 `data/skills/development-standards/` |
| C-013 | 浏览器自动化默认隔离 | 只有设置 `CHACO_ENABLE_BROWSER_AUTOMATION=true` 时才注册 `/api/browser` 和 browser_use 工具 |
| C-014 | `distributed-dev` 汇总阶段按汇总、最终报告推进 | demo 阶段不内置审核流程，只在最终报告记录已知不足、验证缺口和后续事项 |
| C-015 | `distributed-dev` 批量分发先按依赖串行执行 | 优先保证状态一致和可恢复，真正并行后续再做 |
| C-016 | `topic-news-report` 聚类由用户关注目标和事件语义驱动 | 不把国家/地区作为默认聚类指标；国际新闻保留来源和发布时间证据 |
| C-017 | `topic-news-report` 新闻资料独立于日常知识库 | 系统知识库解析独立资料包，不直接混写原始新闻 |
| C-018 | 知识库 collection 通过 metadata 标注 domain/scope/owner | 模型和检索路由按 `general_kb`、`topic_news`、`file_summary`、`entity_names`、`graphbase` 区分资料边界 |
| C-019 | `agent-workbench` 是单智能体聊天委托入口 | 不再把默认团队页面设计成经理/成员/QA/交付工作流 |
| C-020 | 学习资料处理由独立学习软件承接 | Chaco 主程序不再注册 `/api/study-docs` 或展示 `/study-docs` |
| C-021 | 角色管理独立在 `/agent-management` | `/multi-agent` 不内联编辑角色配置，系统设置页不嵌入角色管理 |
| C-022 | `distributed-dev` 子任务分发统一复用 `delegate-agent` 任务包 | 本系统负责资料和计划，外部智能体负责执行，产物默认进入 delegate workspace |
| C-023 | 主流程和 agent-workbench 均需区分讨论阶段与执行阶段 | 未明确授权执行时只回复/澄清，复杂执行需先交接精简任务包 |
| C-023 | 外部 CLI 调用必须按 UTF-8 和 workspace 权限执行 | 避免中文乱码和无权限写入 delegate workspace |
| C-024 | `file-manage` 默认不把专题新闻作为普通文件库结果 | 新闻文件可追溯落盘到 `source_hub/`，任务查询优先走 `web_capability.collect`（先本地专题预检，再按意图决定是否联网） |
| C-025 | 能力中心服务管家/主智能体能力管理 | 专项角色的 skills/tools/MCP 授权固定在 `/agent-management`，不在全局能力中心直接分配 |

## 当前风险

| ID | 风险 | 影响 | 下一步 |
| --- | --- | --- | --- |
| R-001 | 调度器和提示词共同决定模块边界 | 修改路由规则时容易影响多个功能模块 | 改动 `task_processor.py` 或 `task_prompts.py` 时创建 `task-router` 模块文档 |
| R-002 | `workspace.py` 同时承接文件展示和工作区执行接口 | `file-manage` 与 `agent-dispatch` 容易混淆 | 修改相关接口时先明确归属模块 |
| R-003 | 学习软件复制了一份 `agent_toolkit` | 两份实现后续可能分叉 | 如需共享能力，后续再抽公共包或记录同步策略 |
| R-004 | `data/` 内含模型、数据库和运行时产物 | 误删或误提交风险高 | 数据结构变更前补模块文档和备份说明 |
| R-005 | 专题新闻要求强实时性但外部来源时间质量不稳定 | 日报可能混入旧闻或转载再索引内容 | 采集阶段强制 published_at/fetched_at 和时间窗口诊断 |
