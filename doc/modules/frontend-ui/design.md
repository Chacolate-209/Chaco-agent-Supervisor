# 前端 UI 设计

## 模块摘要

```text
目标 | 承接 Vue 页面、API 封装和 Electron 桌面壳交互
范围 | chat/src, chat/electron.js, chat/backendProcess.js, chat/preload.js
边界 | 不实现业务规则；业务状态由后端模块提供
```

## 当前入口

```text
/multi-agent | 分角色任务处理 | 角色联系人列表、任务目标选择、聊天委托、执行过程、资料导入和 results 提交
/agent-management | 角色管理 | 创建角色，维护核心目标、人设、系统提示、任务目标、外部消息入口、skills 和工具权限
/distributed-dev | 多机/多智能体开发流程 | 阶段式需求、设计、拆分、执行和汇总
/workspace | 资料库 | 管理正式资料、暂存和最近接收，提供小型上传入口
/capability-manage | 能力中心 | 管理 Skill/MCP/tool 目录、管家/主智能体可用状态和能力测试；不分配专项角色
/capability-create | 能力创建 | 已并入能力中心弹窗，路由保留兼容
/skill-import | Skill 导入 | 已并入能力中心弹窗，路由保留兼容
```

## /multi-agent 页面

```text
左侧 | 角色列表、运行状态点、角色管理入口
中间 | 任务目标选择、目标摘要、聊天记录、执行过程折叠列表、消息输入、发送
右侧 | 目录权限、目录打开、资料导入、结果文件刷新/打开/提交
响应式 | 窄屏时资料与结果面板下移，不隐藏关键操作
滚动 | 页面固定视口，只有角色列表、消息列表、资料结果面板内部滚动
```

## /agent-management 页面

```text
左侧 | 角色创建、角色列表
中间 | 名称、核心目标、人设、系统提示、角色下任务目标；每个任务目标可配置外部消息入口
右侧 | 角色目录、skills 多选、工具权限多选
滚动 | 页面固定视口，只有角色列表、主编辑卡片、skills/tools 卡片内部滚动
```

## /agent-management 外部消息入口

```text
位置 | 任务模块表单内的“外部消息入口”
作用 | 配置 Webhook 等外部事件进入哪个角色任务模块
字段 | 来源、平台、会话 ID、发送者 ID、命令前缀、关键词、忽略发送者、@要求、回复确认策略
边界 | 这里只配置路由和输出策略，不显示外部消息列表，不替代 /multi-agent 的主聊天任务界面
处理 | 外部消息在原应用内显示，Chaco 内部只创建 agent-workbench run 并生成投递结果
```

## /capability-manage 页面

```text
定位 | 系统级能力中心，服务 IntactView/管家智能体和能力目录维护
主区 | 能力列表、分类筛选、可用状态、连接/测试状态、详情预览
弹窗 | AI 创建 Skill、导入 Skill、注册 MCP 已使用弹窗表单；测试能力后续补入
管家启用 | Skill/tool/MCP 是否给管家/主智能体可用在能力中心维护
角色引用 | 可显示哪些专项角色引用了该能力，但不在此页面分配角色授权
角色分配 | 专项角色的 selected_skill_ids、allowed_tool_keys、任务模块附加能力仍在 /agent-management 配置
布局 | 页面保持单一工作台视图，复杂表单不常驻占位，避免能力列表、创建、导入和角色分配混在一屏
视觉 | 与 TopicNews/file/workbench 类页面统一使用深色固定工作台、8px 面板、青绿色强调色和局部滚动
```

## /distributed-dev 页面

```text
顶部 | 当前项目、阶段标签、刷新清单、打开项目文件夹、返回远程交流
状态概览 | 当前阶段、可分配目标、子任务完成/异常、文件数、后台任务
左侧 | 流程步骤、项目创建、项目列表
中间 | 阶段主操作、进度条、资料文件、任务草案、阶段产物、修改意见和确认
右侧 | 主机/智能体清单、工作区文件、子任务状态和分发入口
```

## 文件上传入口

```text
Home 文件面板 | 展开后在统计面板内提供“上传文件”，上传后刷新全局文件统计
/workspace | 工具栏提供小型“上传”按钮，上传后切换到“最近接收”并刷新列表
默认行为 | 上传到 library，由后端 file-manage 归档、注册、摘要刷新和检索缓存失效
```

## 结果文件交互

```text
角色目录 | 显示 workspace_root、materials_dir、work_dir、results_dir
导入资料 | 调用 /api/agent-workbench/profiles/<agent_id>/materials/import
打开目录 | 调用 /api/agent-workbench/profiles/<agent_id>/files/reveal
刷新结果 | 调用 /api/agent-workbench/profiles/<agent_id>/results
打开文件 | 调用 /api/agent-workbench/profiles/<agent_id>/results/open
提交资料库 | 调用 /api/agent-workbench/profiles/<agent_id>/results/submit
```

## 长任务交互

```text
C-001 | 页面按钮不等待模型完整执行。
C-002 | 后台任务返回 run_id 后前端轮询。
C-003 | run 结束后刷新 results 文件列表。
C-004 | 执行失败在消息流中显示错误摘要。
C-005 | agent-workbench 过程展示使用 run.execution_steps，不接入 IntactView 的 SSE 消息流。
```

## 约束

```text
C-001 | 默认团队入口不再展示旧 team workflow。
C-002 | 学习资料处理已迁出独立软件，Chaco 前端不保留 /study-docs。
C-003 | 角色任务处理固定放在 /multi-agent，角色配置固定放在 /agent-management。
C-004 | 多机开发编排放在 distributed-dev，不放进普通角色聊天自由调度。
C-005 | Electron 主进程只做窗口、IPC、进程管理，不执行长业务任务。
C-006 | distributed-dev UI 只强化阶段状态和结果可读性，不在页面上增加额外审核流程。
C-007 | 系统设置页不再内嵌角色管理，避免配置页面和任务页面职责混在一起。
C-008 | 工作台类页面优先固定外层视口，避免浏览器/桌面壳页面级滚动，长内容放入局部容器滚动。
C-009 | 外部消息配置固定在角色任务模块内，由 task-trigger 处理事件与投递。
C-010 | 能力中心只管理系统能力目录和管家/主智能体可用状态，专项角色能力授权固定在 /agent-management。
C-011 | 能力中心、Skill 创建和 Skill 导入在独立路由与设置页嵌入态保持同一套深色工作台视觉。
```

## 2026-06-09 运行隔离记录

```text
IntactView 普通聊天 | /api/chat 进入 interactive lane | 长模型调用不占用 Quart 事件循环。
IntactView 任务模式 | 写入 task_processor_dispatch_queue | TaskProcessor 按进程内状态串行执行，只影响后续任务模式请求。
SSE 消息流 | /api/chat/sse 异步推送缓存消息 | 不承载模型执行。
工作台页面 | 提交 run_id 或轮询状态 | 页面切换不等待后端长任务完成。
```
