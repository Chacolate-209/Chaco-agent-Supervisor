> **已废弃（2026-11-30）**：AstrBot 接入已整体移除，`/api/task-triggers/events/astrbot`、AstrBot 插件令牌与 `astrbot_private` 相关逻辑均已删除。本文仅作历史设计记录，当前实现只保留手动 / webhook / schedule 入口。

# 任务触发器重构设计

## 目标

```text
目标 | 用新的 task-trigger 层替换 agent_workbench_ext
原因 | QQ/微信/飞书等平台连接交给 Docker 中运行的 AstrBot，Chaco 只负责任务触发、角色匹配、run 创建和输出记录
保留 | core_tool/agent_workbench 继续作为角色任务执行核心
删除 | 旧扩展层、旧工作分配 API 和旧页面已整体删除
```

## 新边界

```text
AstrBot | 平台连接、登录、收消息、发消息、平台适配器和 Chaco 插件
Chaco task-trigger | 接收标准事件、读取角色任务模块外部入口、创建 agent_workbench run、同步 run 状态、记录输出投递
Chaco agent-workbench | 执行角色任务、选择任务模块、本地工具执行、外部委托、materials/work/results、结果提交资料库
```

## 调用链

```text
QQ/微信/飞书消息
-> AstrBot Docker
-> AstrBot Chaco 插件标准化事件
-> POST Chaco task-trigger 事件入口
-> task-trigger 匹配角色任务模块 trigger_bindings
-> agent_workbench_service.start_run
-> agent-workbench 执行角色任务
-> task-trigger 同步 run 状态
-> 生成 OutputDelivery
-> AstrBot 插件拉取或接收输出
-> AstrBot 回复原平台
```

## 新模块路径

```text
server/app/extend_util/task_trigger/
  models.py
  service.py
  store.py
  __init__.py

server/app/views/task_trigger.py
chat/src/views/agent/AgentCreateView.vue
```

## 数据位置

```text
data/agents.json 的 task_goals[].trigger_bindings
data/task_trigger/triggers.json  # 旧兼容
data/task_trigger/events.json
data/task_trigger/deliveries.json
data/task_trigger/scheduler_state.json
```

旧数据不做复杂迁移：

```text
旧工作分配测试数据 | 首版测试数据，不迁移，已删除
```

## 角色任务模块外部入口

```text
位置 | data/agents.json -> task_goals[].trigger_bindings
入口 | /agent-management 的任务模块表单
作用 | 决定某类外部消息进入哪个角色和哪个任务模块
source_type | astrbot / manual / webhook
platform | qq / wechat / feishu / custom
match_rules | 会话、发送者、前缀、关键词、@要求等匹配规则
run_policy | 自动运行、人工确认、去重窗口
output_policy | 是否回复来源、保存 results、提交资料库、是否需要确认
兼容 | task_trigger 服务会动态转换为内部 TaskTrigger；triggers.json 保留旧配置兼容
```

`match_rules` 建议字段：

```text
conversation_ids | 群/频道/私聊会话 ID 白名单
sender_ids | 发送者白名单
command_prefixes | /ask、/task 等命令前缀
keywords | 关键词触发
mention_required | 群聊是否必须 @机器人
ignore_sender_ids | 忽略发送者
```

`run_policy` 建议字段：

```text
auto_run | true 时直接创建 run
manual_confirm | true 时只记录事件，等待用户确认
dedupe_window_seconds | 同平台 message_id 或短时间重复文本去重
max_concurrent | 同触发器最大并发；超出容量时事件进入 pending_capacity，容量释放后继续派发
```

`output_policy` 建议字段：

```text
reply_source | 生成可由 AstrBot 回复原会话的输出
save_results | 保留角色 results 文件
submit_knowledge | 是否自动提交资料库；默认 false
require_review | 回复前是否需要人工确认；astrbot_private 默认 false，其他来源默认 true
```

## 标准事件模型

AstrBot 插件发给 Chaco 的事件统一为：

```json
{
  "source_type": "astrbot",
  "platform": "qq",
  "bot_id": "default",
  "conversation_type": "group",
  "conversation_id": "123456",
  "sender_id": "9988",
  "sender_name": "用户A",
  "message_id": "msg-xxx",
  "text": "帮我查一下资料",
  "attachments": [],
  "raw": {}
}
```

Chaco 保存为 `TaskEvent`：

```text
id
trigger_id
source_type
platform
source_event_id
conversation_id
sender_id
sender_name
text
attachments
raw_payload
status | received / ignored / pending_confirm / queued / running / completed / failed
run_id
delivery_ids
error
created_at / updated_at
```

## OutputDelivery 模型

```text
id
event_id
trigger_id
run_id
target | reply_source / results / knowledge_base
status | planned / ready / sent / failed / cancelled
message | 可回复文本摘要
payload | 平台回复所需上下文，如 platform/conversation_id/message_id
created_at / updated_at
```

第一版只生成 `planned/ready`，不在 Chaco 内直接调用 QQ/微信/飞书 SDK。`planned` 可由 Chaco 调用 mark-ready 放行，AstrBot 插件只自动发送 `ready` 的 reply_source。

## API 草案

```text
GET    /api/task-triggers/triggers
POST   /api/task-triggers/triggers
PUT    /api/task-triggers/triggers/<trigger_id>
DELETE /api/task-triggers/triggers/<trigger_id>

POST   /api/task-triggers/events/astrbot
POST   /api/task-triggers/events/webhook
GET    /api/task-triggers/events
POST   /api/task-triggers/events/<event_id>/confirm

GET    /api/task-triggers/deliveries
POST   /api/task-triggers/deliveries/<delivery_id>/mark-sent
POST   /api/task-triggers/deliveries/<delivery_id>/mark-ready

POST   /api/task-triggers/manual/trigger
POST   /api/task-triggers/schedule/tick
GET    /api/task-triggers/schedule/status
```

附件策略：

```text
传输 | /api/task-triggers/events/astrbot 支持 JSON 和 multipart/form-data；multipart 中 payload 为事件 JSON，files 为附件文件
落盘 | 命中角色后，外部附件统一保存到 data/chaco/agent/<agent_id>/materials/inbox/ 作为 7 天原件备份
提示 | task-trigger 会把 materials/inbox/... 路径写入 workbench 消息，让智能体按任务提示词读取和处理
边界 | 不为“接收文件”任务写代码层特殊适配；是否复制到 results、归档、摘要或回复由角色任务提示词和智能体执行
交付 | 用户意图是接收、转交、归档或提交文件时，智能体保留 materials/inbox 原件，并在 results/ 写入交付副本、整理后文件或交付清单
清理 | 后台清理器默认每 6 小时检查一次，只删除超过 7 天的 materials/inbox 文件，不触碰普通 materials、work、results
容错 | 如果插件只能拿到文件名/URL 而拿不到本地可读文件，Chaco 只记录附件元数据，不假装文件已可读
```

兼容策略：

```text
/api/task-triggers/* | 唯一外部事件、定时与投递入口
```

## AstrBot 插件职责

```text
1. 监听 AstrBot 平台事件。
2. 将 QQ/微信/飞书等消息转换为 Chaco 标准事件。
3. 有本地附件路径时用 multipart POST 到 /api/task-triggers/events/astrbot；否则用 JSON POST 元数据。
4. 立即向平台确认已接收，避免平台超时。
5. 轮询 /api/task-triggers/deliveries 或接收后续 webhook。
6. 对 ready 的 reply_source delivery 调用 AstrBot 平台回复 API。
7. 回写 mark-sent。
```

## 前端调整

```text
旧工作分配页 | 已删除
新配置 | /agent-management 的任务模块“外部消息入口”
入口 | 智能体页面不新增外部消息处理入口；普通任务仍从 /multi-agent 聊天处理
页面内容 | 来源类型、平台、会话/发送者白名单、命令前缀、关键词、@要求和回复确认策略
不做 | 不在 Chaco UI 内配置 AstrBot 登录、QQ/微信账号、平台 SDK 参数
不做 | 不新增外部消息列表处理页，外部消息仍在 QQ/微信/飞书原应用中显示
```

## 迁移步骤

```text
1. 新增 task-trigger 文档和接口草案。
2. 新建 task_trigger 模块，先实现 store/models/service 的最小闭环。
3. 新增 /api/task-triggers，支持 triggers CRUD、astrbot event、events、deliveries。
4. 用脚本模拟 AstrBot 事件，验证创建 agent_workbench run 和 delivery。
5. 前端在角色任务模块中新增“外部消息入口”，不新增 /task-triggers 处理页面。
6. 删除旧扩展层、飞书专用 connector、local-webhook 旧接口和旧工作分配页。
8. 接 AstrBot Docker 插件，完成 QQ/微信真实事件试跑。
```

## 风险和约束

```text
C-001 | Chaco 不直接连接 QQ/微信/飞书平台 SDK。
C-002 | AstrBot 只作为平台适配和消息收发层，不替代 Chaco 的角色、任务和资料管理。
C-003 | 第一版默认不自动提交资料库，避免外部消息污染资料库。
C-004 | 群聊默认需要 mention 或命令前缀，避免刷屏。
C-005 | 去重优先使用 platform + message_id；没有 message_id 时使用短窗口文本哈希。
C-006 | astrbot_private 私聊默认允许自动回复；群聊、webhook、manual 默认需要 require_review，确认后再通过 mark-ready 放行。
C-007 | 附件第一版只落到角色 materials/inbox 作为 7 天原件备份，复杂解析和 results 交付由 agent-workbench 智能体处理。
C-008 | 长任务继续走 workbench lane，不占用控制队列。
```
