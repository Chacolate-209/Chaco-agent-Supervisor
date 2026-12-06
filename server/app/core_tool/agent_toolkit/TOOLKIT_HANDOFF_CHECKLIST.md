# agent_toolkit 入站协议清单

目标：任意调用方（workbench act / 主流程 scheduler / CLI）进入 `agent_toolkit` 时，统一为 **TaskIn + confirmed_task_package**；工具与路径经契约 normalize；**入口守门**保证可用。

## 决策（已锁定）

| 项 | 结论 |
|----|------|
| 入站格式 | 统一 `TaskIn` + `meta.confirmed_task_package` |
| Core 工具 | **仅** `file_system---*` + `shell---execute_single` |
| 空 `allowed_tool_keys` | = 默认 core 集合 |
| 非空 keys | **union(core, explicit)**（core 始终可用） |
| 契约 | `task_io` |
| 守门 | `agent_toolkit/entry_gate.py`（独立文件），`run_task_sync` 入口调用 |

## A. 契约（task_io）

- [x] A1 `CORE_TOOL_KEYS` / `get_core_tool_keys()` 唯一定义（file + shell）
- [x] A2 `normalize_tool_key` / `normalize_allowed_tool_keys`（空→core；非空→union core）
- [x] A3 `TaskConstraints` 含 `file_system_read_paths` / `write_paths` / `fixed_paths` / `normalize_workspace_prefix`
- [x] A4 `normalize_workspace_paths(profile, …)`：按 caller_profile 填默认
- [x] A5 `ensure_task_package` / `apply_toolkit_handoff_normalize`
- [x] A6 `task_in_runtime_context` 同步 path 字段与 keys
- [x] A7 `build_task_in` 可带齐 capability/constraints/meta

## B. Core 统一

- [x] B1 `tool_manager` core 与 task_io **同源**（仅 file+shell）
- [x] B2 api fallback core 列表与上一致
- [x] B3 workbench 额外工具（py/cli/skill）走显式 keys，不进 core

## C. 入口守门（entry_gate.py）

- [x] C1 独立模块 `entry_gate.py`
- [x] C2 `gate_toolkit_invocation` → `{packet, ctx, caller_profile}`
- [x] C3 无 TaskIn 时从 context/task 构造；有则 `ensure_task_in`
- [x] C4 归一 keys / workspace / package 后写回
- [x] C5 `enforce_non_core_tool_permissions` 默认 True
- [x] C6 `run_task_sync` 入口调用 gate

## D. 调用方适配

- [x] D1 Workbench act：`_build_act_task_in` → `run_sync(..., task_input=TaskIn)`
- [x] D2 Workbench package：user 句 + goal + kb 摘要
- [x] D3 `toolkit_runner`：`normalize_allowed_tool_keys`
- [x] D4 caller_profile：`workbench_act` / `scheduler_toolkit` / `default`

## E. 测试

脚本：`server/scripts/test_toolkit_handoff_protocol.py`

- [x] E1 空 keys → 仅 core（无 py）
- [x] E2 显式 py → core ∪ py
- [x] E3 workspace 默认：workbench 三目录；default 为 `.`
- [x] E4 gate 补全 package
- [x] E5 TaskIn 路径字段 roundtrip 进 runtime
- [x] E6 workbench 构造 TaskIn 含 route/package
- [x] 回归：`test_workbench_private_kb_schedule.py` 全绿

```bash
python3 server/scripts/test_toolkit_handoff_protocol.py
python3 server/scripts/test_workbench_private_kb_schedule.py
```

## F. 重复逻辑清理（对照后）

- [x] F1 `api._normalize_tool_key` → 委托 `task_io.normalize_tool_key`
- [x] F2 `api` core helpers → 直接 `get_core_tool_keys` / `is_core_tool_key`
- [x] F3 去掉 `run_task_sync` 侧未再使用的 `build_task_in`/`ensure_task_in` import
- [x] F4 `tool_manager` core 改为 task_io re-export（无本地第二套实现）
- [x] F5 `toolkit_runner` 不再手写 `file_system---*`（core 由 normalize 并入）
- [x] F6 workbench 两处 ensure file/shell/py → `_resolve_workbench_allowed_tool_keys` + normalize
- [x] F7 `_build_act_agent_context` 精简为 gate 兜底字段（TaskIn 为主）

## 关键文件

| 文件 | 作用 |
|------|------|
| `core/task_io.py` | 契约 + normalize + core |
| `agent_toolkit/entry_gate.py` | 入口守门（独立） |
| `agent_toolkit/api.py` | `run_task_sync` → gate |
| `agent_toolkit/tools/tool_manager.py` | core re-export |
| `agent_workbench/_runs.py` | act → TaskIn + package |
| `delegate_agent/toolkit_runner.py` | extras merge + normalize |
| `scripts/test_toolkit_handoff_protocol.py` | 协议测试 |
