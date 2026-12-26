> **2026-11-24 起**：角色工作区改为创建时自选，角色长期材料放在 `<workspace>/.chaco/`
> （`persona.md`、`rules.md`、`files/`、`session.json`），CLI 的 cwd 是工作区根目录。
> 下文的 `data/chaco/agent/<role_id>` 只是旧默认布局，仅对未迁移的历史角色有效。

# 主管与角色工作目录规范

## 结论

系统只保留两类本地执行工作区：主管工作区和角色工作区。

| 模式 | 固定根目录 | 共享范围 |
| --- | --- | --- |
| 主管 | `data/chaco/supervisor` | Intact 主管调用的 Toolkit、全部本机 CLI、讨论组、直接追问和原生终端共用 |
| 角色 | `data/chaco/agent/<role_id>` | 同一角色的全部任务、对话和获准 CLI 共用；切换 CLI 不换目录 |

主管根目录包含 `materials/`、`work/`、`results/`。每次调度的任务说明、请求快照和报告模板放在 `.chaco/tasks/<task_id>/`；它是任务记录目录，不是新的执行工作区。

每个角色根目录包含 `materials/`、`work/`、`results/`、`skills/`、`ROLE.md`、`PREFERENCES.md` 和 `WORK_LOG.jsonl`。任务模块只描述任务，不保存或切换工作目录。

历史 CLI 会话可能记录了旧当前目录。若旧目录和统一目录不同，后台调度不会直接恢复该原生会话，而会在统一目录创建一次新会话并更新绑定，避免 DeepSeek Harness 等 CLI 因 cwd 不一致卡住。

## 不是执行工作区的目录

- `data/conversations/<conversation_id>/agents`：主管子 CLI 的线程消息和绑定元数据。
- `data/conversations/<conversation_id>/task_packages`：任务包索引与历史快照。
- `data/agent_workbench/runs`：角色运行记录。
- `data/workspace/delivery_state.json`：文件仓库投递状态。
- `data/chaco/temp`：文件仓库临时区与旧兼容默认值，不再作为主管调度 cwd。
- `data/worker/workspace`：远程/桌面 Worker 自己的受控工作区，设备边界不同，刻意不与主管合并。
- 分布式开发任务自己的 job 目录：属于远程设备作业沙箱，不属于主管或角色的本机 CLI 工作区。

## 已清理的旧工作区设计

- 已删除 `data/chaco/temp/delegate_tasks` 的测试任务和旧的每任务 workspace。
- 已删除角色 `task_site`、`.chaco_agent_<id>`、Skills 镜像与跨目录 materials 同步实现。
- 已从角色配置、前端编辑器、便携备份和现有测试数据中移除 `task_goals[].workspace`。
- 已删除 Workbench 的 `default_work_dir` 与 `_resolve_work_dir` 兼容入口。

下列内容不是旧工作区实现，因此没有随本次清理删除：

- `data/external_agents/config.json` 的 provider 默认 `workdir`：主管和角色调用时会覆盖，独立调用仍可能使用。
