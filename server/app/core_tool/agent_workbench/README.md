# agent_workbench

角色工作台。角色是持续存在的职责、目标、Skills、工作目录和经验；CLI 只是角色在某一阶段临时使用的执行载体。

## 当前执行模型

- 默认模式是 `collaborative`：角色协调器先判断是在讨论还是执行；需要执行且有多个可用 CLI 时，先做一次任务相关的能力询价，再按质量、成本、Skill、工具和历史效果拆分有限子任务。
- 可选模式是 `direct`：用户明确选择一个角色白名单内的 CLI，页面直接绑定该 CLI 的终端和原生会话。
- `allowed_cli_providers` 是强制白名单。未配置白名单时只允许角色默认 `cli_provider`，不会自动放开所有 CLI。
- 未手动选任务模块时不做关键词路由；协调器会收到角色的全部任务模块并自行判断。手动选择只限定本轮。
- 角色不读取主管的全局记忆或全局工具注册表。可用上下文仅来自 `ROLE.md`、角色 Skills、`PREFERENCES.md`、`WORK_LOG.jsonl`、`materials/` 和本轮交接。
- 主管与角色复用同一个协作内核，但使用不同上下文适配器：主管拥有资料库；角色只拥有用户分配的 Skills、功能包工具和确定性工作经验。

## 工作目录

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

同一角色的协调器和所有下游 CLI 共用这一个目录。主管模式的协调器和所有下游 CLI 则统一使用 `data/chaco/supervisor/`。

## 主要文件

| 文件 | 职责 |
|---|---|
| `service.py` | Mixin 组装入口 |
| `_runs.py` | run 创建、状态、协作/直接模式执行 |
| `_collaboration.py` | 角色上下文适配到共享协作内核 |
| `_routing.py` | 只处理显式任务模块选择，不做关键词纠正 |
| `_workspace.py` | 角色目录和文件权限 |
| `_role_context.py` | 角色上下文、工作记录、偏好收敛 |
| `_cli.py` | 直接 CLI 模式、会话和历史 |
| `_profiles.py` | 角色配置与 CLI 白名单 |

旧的随机响应式角色群聊已经删除。未来的“团队流水线”应建立在显式节点、连线、输入/交付契约和验收之上，不复用旧群聊数据结构。
