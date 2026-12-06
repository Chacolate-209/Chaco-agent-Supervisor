# agent-dispatch 方案设计

## 当前状态（2026-09）

```text
执行入口 | 主管用 delegate_agent（统一调度）；旧工具名 agent_dispatch 仅兼容改写
Workbench | 路由只留 direct_reply / act；不接 MCP；skills 拷进工作区文件，不绑全局 skill_id
管家 Skills | enable_skill_tools=False；全局 available_skill_ids 退役；导入 work_dir/skills
MCP | /api/mcp 未注册；本路径 agent_toolkit MCP 配置恒为空（其他 CLI 的 MCP 不在此文档范围）
能力中心 | 管管家非核心工具启停 + CLI 工作画像；Skill 条目只作遗留目录展示
活跃提示词 | server/app/prompt/task_prompts.py（main_prompt.task_processing_prompt 已废弃）
```

以下各节为历史设计记录，若与「当前状态」冲突，以当前状态为准。

## 设计摘要

```text
目标 | 管理本机工作区执行、技能/MCP/工具调用和智能体委托能力
入口 | /api/workspace, /api/skills, /api/mcp, /api/multi-agent
边界 | 负责本机执行与工具配置；多机开发固定编排归 distributed-dev
```

## 2026-06-04 阻塞治理

```text
项目 | 当前设计 | 说明
team active work | 提交 control lane 后立即返回 202 | 不在请求内等待完整团队工作执行
team work run | 后台执行并写入 run 记录 | 页面通过刷新或后续轮询查看状态
manager ops | LLM proposal/precheck/apply 进入 control lane | 不在 team_lock 内等待模型调用
team_lock | 只保护短事务和状态写入 | 长任务、网络、模型调用不持锁等待
队列拒绝 | 标记 run failed 并返回 503 | 避免 run 长期停留 running
```

## 2026-06-05 团队工作流降级

```text
项目 | 当前设计 | 说明
默认入口 | /multi-agent 转为 agent-workbench | 不再进入旧团队编排看板
旧团队接口 | /api/multi-agent/teams 等返回 410 | 默认路径不再加载旧 workflow 实现
新执行入口 | /api/agent-workbench 调用 agent_toolkit | 单智能体任务、skills 和工具权限直接执行
```

## 2026-06-05 单智能体委托权限

```text
项目 | 当前设计 | 说明
委托模型 | 每条消息一个后台 run | run API 兼容保留，语义改为聊天回合
目标注入 | core_goal 进入 system_prompt | 不作为默认任务正文，不覆盖用户最新消息
工具授权 | allowed_tool_keys 是唯一显式授权来源 | 工作台不额外传 enable_* 扩成通配权限
文件产物 | 不规定固定输出文件名 | 提示智能体新增文件名末尾追加本轮时间标记
```

## 2026-06-05 学习 work 迁出

```text
项目 | 当前设计 | 说明
学习资料处理 | 已迁出 Chaco | 独立软件承接，agent-dispatch 不保留学习 work
旧 TeamManage work | 已移除默认入口 | 不再作为资料处理和学习讲解入口
/api/multi-agent | 仅保留 tools/skills 配置接口 | 旧团队路由返回 410
```

## 2026-06-15 能力管理边界

```text
能力中心定位 | 系统级能力目录和管家/主智能体可用状态 | 不作为专项角色的授权页面
后端入口 | /api/skills、/api/multi-agent/tools* | 负责 Skill 包的创建/导入与非核心工具启停
管家 Skills | 从文件仓导入 work_dir/skills | 不再维护全局 skill_id/available 状态
专项角色授权 | agent-workbench 从能力目录中选择已安装/可用项 | 角色自己的 selected_skill_ids、allowed_tool_keys、任务模块附加能力保存在 data/agents.json
Skill 导入 | upload/install 只保存 Skill 包 | 实际使用时导入角色或当前工作区
Skill 创建 | Skill Builder commit 保存 Skill 包 | 不再提供全局“给管家启用”开关
MCP 使用 | MCP registry 提供服务器和工具目录，agent_toolkit 通过 mcp_proxy---execute 执行 | 角色是否能使用某个 MCP 由 /agent-management 的角色授权决定
页面边界 | 能力中心可显示角色引用情况 | 不在能力中心直接分配给专项角色
```

## 2026-06-19 文件读取分级

```text
文本读取 | file_system---read_file | 代码、纯文本、需要行号定位、局部上下文和修改前确认
资料抽取 | file_system---extract_file_text | PDF、Office、图片和普通读取乱码/空内容的资料文件
支持范围 | 文本、PDF、Word、Excel、PowerPoint、常见图片 | 扫描 PDF/图片依赖 OCR 或视觉模型配置
兜底策略 | py---run | 专用解析失败且角色/任务已授权 py---run 时，可写临时 Python 脚本处理
权限边界 | extract_file_text 是只读文件工具 | 继承 file_system_read_paths，不扩大角色可读目录
```

## 2026-06-21 执行交接任务包

```text
系统定位 | agent-dispatch 是执行器，不负责猜测未确认需求 | 主流程先澄清、组织、准备资料
执行确认 | 用户仍在讨论方案或确认边界时，不进入 agent_dispatch | 由 task-router 返回 final_answer
任务包 | task_input.meta.confirmed_task_package + context item | 只包含需求、资料、范围、交付、验收和约束
内部字段 | executor、execution_plan、result_policy 不放入模型可见任务包 | 执行目标和权限由 TaskIn capability/constraints/runtime_context 承担
兜底 | 未显式提供任务包时由 task_processor 从 query/think/文件名生成最小包 | 避免执行器只看到一句短命令
```

## 2026-06-24 执行期上下文与跟进

```text
上下文边界 | agent_toolkit 不管理长期记忆和用户偏好 | 这些内容由 task-router 写入本轮任务包
不可压缩层 | invariant、task_contract、权限、目录范围、skills/MCP/tool 授权 | 执行器压缩消息时不得丢失
任务包透传 | TaskIn.meta.confirmed_task_package 会进入 runtime_context.confirmed_task_package | 供执行期状态层和压缩恢复附件读取
可压缩层 | 旧工具调用、旧对话、失败尝试、文件大段内容 | 保留摘要、路径、证据和最近读写文件
压缩恢复 | 自动压缩后追加 task_contract、recent_files、evidence_cache、runtime_context 附件 | 保留目标、交付、验收、权限和关键证据
跟进来源 | conversation history、Blocks 与 stable task package | 主管判断是否续接任务包；执行器接收当前任务包及其轮次上下文
续跑规则 | 已完成任务的修改走新 TaskIn；未完成/中断任务才 resume 原 task_id | 避免旧执行上下文污染新修改
```

## 约束

```text
ID | 约束 | 说明
C-001 | 旧团队页面不替代 distributed-dev | 旧团队 workflow 已从默认实现删除
C-002 | 长任务必须异步化或进入受限队列 | 避免一个团队任务卡住整个后端服务
C-003 | run 状态要可恢复判断 | 服务重启后 running 但无活跃任务的 run 标记为 failed
C-004 | 旧团队 workflow 不作为默认产品形态继续扩展 | 资料解析归 study-workbench，多机 demo 归 distributed-dev
C-005 | agent-workbench 不扩大用户选择的工具权限 | 能力管理里未选的工具不能由工作台隐式启用
C-006 | 学习资料处理不归旧团队 workflow 或 agent-dispatch 扩展 | 独立学习软件承接，agent-dispatch 不保留旧学习 work
C-007 | agent_toolkit 外层异步调用走 local_toolkit lane | local_toolkit 是本地工具执行队列，不是外部智能体代理
C-008 | MCP 子 agent、agent skill 子 agent 和 split 子任务走 local_toolkit 子队列 | 避免工具内部长任务牵制 control lane 或 workbench lane
C-009 | 能力中心服务管家/主智能体能力管理 | 专项角色能力分配固定在 /agent-management，避免全局启用被误解为角色授权
C-010 | 多格式资料解析不混入 read_file 行号逻辑 | read_file 保持文本/代码工具，资料文件用 extract_file_text
C-011 | 执行模型只接收模型可理解的任务包字段 | executor、result_policy 等调度字段留在 TaskIn 系统层
```
