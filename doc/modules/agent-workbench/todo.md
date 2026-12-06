# 智能体工作台待办

```text
[x] 建立单角色聊天式工作台。
[x] 支持角色 core_goal/persona/system_prompt/skills/tools 配置。
[x] 每条用户消息生成后台 run 并轮询展示。
[x] 为每个角色自动建立 materials/work/results 目录。
[x] 提示词明确过程文件和最终结果目录规则。
[x] 后端支持列出 results 文件。
[x] 后端支持复制 results 文件提交到资料库。
[x] 前端支持刷新结果、打开目录、打开结果文件、提交资料库。
[x] 增加 materials 导入入口。
[x] 将文件工具固定路径策略升级为目录前缀白名单。
[x] 将角色管理独立为 /agent-management 页面。
[x] /multi-agent 移除内联角色配置，重排为角色列表、聊天委托、资料与结果。
[x] 系统设置页移除内嵌角色管理入口。
[x] 任务消息展示 agent_toolkit 工具调用/返回过程。
[x] 支持角色下配置多个任务模块。
[x] /multi-agent 支持临时限定任务模块并注入本轮 run。
[x] 扩展层支持事件状态同步和输出路由计划。
[x] 扩展层支持内部 dry-run 事件模拟。
[x] 扩展层收敛为触发器层，移除项目维护和软件适配执行占位。
[x] 扩展层支持 schedule 触发入口并复用事件链路。
[x] 扩展层支持轻量 scheduler 后台扫描、状态查询和手动 tick。
[x] 扩展层支持 connector 标准事件入口和本地 webhook/mock 入口。
[x] 新增本机真实场景脚本，隔离临时数据后验证工作分配到真实 agent_workbench/file_system 工具链。
[x] 新增 connector 场景脚本，验证外部消息标准化、去重、run 触发和输出路由。
[x] 新增 agent_workbench 内部路由层，支持 direct_reply/local/task_goal/delegate/prepare_then_delegate。
[x] 调度层收敛为 direct_reply/act/kb/delegate；旧 local/task_goal/prepare_then_delegate 映射或内化为 prepare 标志；kb 在调度层外查。
[x] 非同步提交阶段不等待模型路由，后台 workbench lane 内完成路由判别。
[x] route_decision 写入 run，并在 execution_steps 中展示路由摘要。
[x] execution_target_id 支持 auto、local-*、peer-*，后端转换为 delegate_agent mode/target。
[x] 将任务目标语义调整为任务模块/工具包，支持模型自主选择多个模块并合并能力。
[x] 智能体聊天页运行中文案按直接回复、本地模块、外部委托、准备后委托显示。
[x] 输入区模块控件改为范围限定，默认自动，不要求用户先选择任务。
[x] 新增多模块路由场景脚本，验证模型一次选择多个模块并合并能力。
[x] ~~明确 agent_workbench_ext 后续替换为 task-trigger，QQ/微信/飞书平台连接交给 AstrBot Docker 插件。~~（AstrBot 已移除）
[x] 新建 server/app/extend_util/task_trigger，替代旧 agent_workbench_ext 的触发器职责。
[x] 新建 /api/task-triggers，提供 triggers、events、deliveries、manual、schedule 和 webhook 标准事件入口。
[x] ~~新建 AstrBot 标准事件模拟脚本，验证事件匹配、run 创建、状态同步和 reply_source delivery。~~（AstrBot 已移除）
[x] 明确不新增 /task-triggers 前端处理页，外部消息入口配置并入 /agent-management 的任务模块。
[x] 新增角色任务模块 trigger_bindings，并让 task-trigger 动态读取该配置触发对应角色 run。
[x] ~~新建 profile binding 场景脚本，验证 QQ/AstrBot 消息按任务模块外部入口路由。~~（AstrBot 已移除）
[x] ~~通过 AstrBot 插件完成 QQ/微信私聊入口…~~（AstrBot 已移除）
[x] 删除已被 task-trigger 替代的 agent_workbench_ext、旧 API、旧页面和测试数据。
[x] ~~编写 AstrBot Chaco 插件协议说明和最小插件示例。~~（AstrBot 已移除）
[ ] 增加 results 已提交历史和重复提交提示。
[ ] 将长历史 run 从轻量 JSON 迁到可检索会话存储。
[ ] 评估任务模块自动匹配和任务型 skill 包导出。
[x] 接入第一个真实外部消息 connector：飞书文本消息事件入口。（legacy，后续不继续强化）
[x] 设计外部消息 connector 的事件标准化、回执确认和失败重试策略第一版边界：先生成 delivery 计划，不自动回复。（legacy，后续迁移到 task-trigger）
[ ] 通过 webhook 完成更多平台的统一标准事件入口。
[ ] 将长期项目维护作为角色任务模块或 skill/MCP 能力单独设计。
[ ] 评估 schedule 是否需要更完整的 cron 表达式或节假日策略。
```
