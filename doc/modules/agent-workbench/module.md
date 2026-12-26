# 智能体工作台模块

## 模块摘要

```text
目标 | 让一个长期角色以多个受限 CLI 为执行载体完成讨论、规划、执行和验收
入口 | /multi-agent, /agent-management, /api/agent-workbench, /api/task-triggers
边界 | 不承接旧随机群聊；不读取主管全局记忆；多机编排归 distributed-dev
```

## 核心数据

```text
角色配置 | data/agents.json
执行记录 | data/agent_workbench/runs/<run_id>/run.json
角色会话 | data/agent_workbench/conversations.json
角色目录 | data/chaco/agent/<agent_id>/
主管派活 | delegate_agent
CLI 权限 | profile.allowed_cli_providers
默认 CLI | profile.cli_provider，仅用于直接模式默认项和单一白名单回退
执行模式 | run.execution_mode = collaborative | direct
```

## 运行链

```text
collaborative | Workbench role adapter → shared delegate collaboration kernel → toolkit steward → capability survey → bounded CLI workers → validation/integration
direct        | Workbench run → selected allowed CLI → provider-native session/history
```

共享协作内核位于 `server/app/core_tool/delegate_agent/`；Workbench 适配层位于 `_collaboration.py`。协作工具只暴露三个动作：能力询价、派发有界子任务、读取子任务结果。

## 目录

```text
data/chaco/agent/<agent_id>/
  ROLE.md
  PREFERENCES.md
  WORK_LOG.jsonl
  skills/
  materials/
  work/
  results/
  .chaco/tasks/
```

同一角色的所有 CLI 共用目录但保留各自 native session。主管的所有调用统一使用 `data/chaco/supervisor/`。

## API

```text
GET/POST/PUT/DELETE /api/agent-workbench/profiles...
GET  /api/agent-workbench/cli-providers
GET  /api/agent-workbench/conversations
GET  /api/agent-workbench/runs
POST /api/agent-workbench/runs
GET  /api/agent-workbench/runs/<run_id>
GET  /api/agent-workbench/profiles/<agent_id>/results
POST /api/agent-workbench/profiles/<agent_id>/materials/import
POST /api/agent-workbench/profiles/<agent_id>/results/submit
```

POST run 的关键字段：

```json
{
  "agent_id": "role-id",
  "conversation_id": "role-conversation",
  "message": "用户本轮消息",
  "execution_mode": "collaborative",
  "cli_provider": "仅 direct 模式需要",
  "task_goal_id": "可选的本轮模块限定"
}
```

## 已删除旧设计

- 随机概率响应的角色群聊、GroupChatView、`/groups` API 和 `agent_groups/groups.json`。
- Workbench 关键词任务路由与模型二次路由矫正。
- 角色全局知识库、全局 skill_id、MCP 和主管轻量记忆注入。
- “未配置白名单等于允许所有 CLI”的兼容行为。
- `roles/groups.json` 便携备份字段；当前第一版测试数据不做旧格式兼容。
