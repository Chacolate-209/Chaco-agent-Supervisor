# 功能清单：系统会话 × 调度智能体 × 任务包（验收表）

状态：实现中  
最后更新：2026-07-19  
详设：`conversation-agent-threads.md`

## 产品补充（2026-07-19）

1. **悬浮板 UI**：现有 `SemanticMemoryWindow` 已有「长期记忆」。在**同一悬浮窗上方**增加切换（记忆 | 调度），不是另起一块板、也不替换记忆。
2. **任务包日志归属**：任务包（含 brief、包内日志）**完全给被调度智能体看**；约束与进度写在智能体可读路径中。组织层/前端用索引找回工作，但不把任务包当主管私有笔记。

---

## 完整功能列表（验收用）

### A. 数据与规则

| ID | 功能 | 验收标准 |
|----|------|----------|
| A1 | 实例线程主键 | 同 `conversation_id` × 同 `agent_slot` 只有一条 AgentThread；同 provider 可有多个 slot |
| A2 | 每次调度必有任务包记录 | 每次 `delegate_agent` 执行产生可查 TaskPackageRecord + 会话 index |
| A3 | 废弃 soft-match 默认 | 调度路径不再用任务指纹决定是否新建线程 |
| A4 | conversation_id 贯通 | 组织层注入；线程/任务包按会话分区 |
| A5 | 双 ID | `thread_id` 产品主键；`native_session_id` 仅 CLI 句柄挂在 thread |
| A6 | 任务包给智能体看 | `TASK.md` / `CURRENT_TURN.md` / 协议 Skill 可读，thread 只维持会话绑定 |

### B. 调度后端

| ID | 功能 | 验收标准 |
|----|------|----------|
| B1 | 实例分配与续接 | 新 package 可创建同 provider 新 slot；继续 package 精确复用绑定 slot |
| B2 | 落盘 TaskPackageRecord | 含 confirmed 快照、disk 路径、slot、thread_id、log_slice |
| B3 | 写智能体消息日志 | user/assistant 带 `turn_id` |
| B4 | CLI native 捕获/续跑 | 有 id 则 resume；首次或清空后新建并写回 |
| B5 | 统一返回字段 | `scheduled_agent` / `package_id` / `turn_id` / `thread_id` 在 result 中 |
| B6 | toolkit 也占 slot | `toolkit.local` 进入同一套索引（可调度对象完整） |

### C. API

| ID | 功能 | 验收标准 |
|----|------|----------|
| C1 | GET scheduled-agents | 按 conversation 列出已调度对象 |
| C2 | GET agent thread | 返回 messages + meta（无强制暴露 native id 给 UI 决策） |
| C3 | POST agent chat | 单独跟进，写入同一 thread |
| C4 | GET task-packages | 本会话任务包列表 |
| C5 | GET task-package detail | 单包详情 + 路径 + log 信息 |

### D. 前端 IntactView 悬浮板

| ID | 功能 | 验收标准 |
|----|------|----------|
| D1 | 顶栏切换 记忆 \| 调度 | 不替换原记忆面板，上方切换 |
| D2 | 调度列表 | 展示本 conversation 已调度智能体 |
| D3 | 随会话切换刷新 | conversationId 变化时重拉列表 |
| D4 | 点进智能体 | 加载 thread 消息 |
| D5 | 单独跟进输入 | 发送走 chat API |
| D6 | 任务包入口 | 可看本会话任务包列表/要点（至少列表） |

### E. 明确不做（本期）

| ID | 项 |
|----|-----|
| E1 | 组织层决策/解析 session 做路由 |
| E2 | 指纹 soft-match 新建线程 |
| E3 | 每个任务默认新开产品线程 |

---

## 核对栏（完成后勾选）

实现后在此更新：`[ ]` → `[x]`（2026-07-19 本轮）

### A
- [x] A1 固定线程 — `agent_threads.get_or_create_thread(conversation_id, slot)`
- [x] A2 任务包记录 — `create_task_package_record` + index.jsonl
- [x] A3 无 soft-match 默认 — 调度 CLI 改走 fixed thread，不再 resolve_cli_session 指纹匹配
- [x] A4 conversation 贯通 — task_processor 注入 context/meta.conversation_id
- [x] A5 双 ID — thread_id 产品主键；native_session_id 挂 thread
- [x] A6 任务包给智能体 — `_agent_facing_task_prompt` 仅指向协议 Skill、`TASK.md` 与 `CURRENT_TURN.md`

### B
- [x] B1 get_or_create
- [x] B2 TaskPackageRecord
- [x] B3 消息日志 — messages.jsonl + turn_id
- [x] B4 CLI native — 从 thread 读 native 续跑，返回 id 写回（依赖 adapter 返回）
- [x] B5 统一返回 — scheduled_agent / package_id / turn_id / thread_id
- [x] B6 toolkit slot — toolkit.local 同样 open_thread_and_package

### C
- [x] C1 GET scheduled-agents
- [x] C2 GET thread
- [x] C3 POST chat
- [x] C4 GET task-packages
- [x] C5 GET task-package detail

### D
- [x] D1 顶栏 记忆|调度
- [x] D2 调度列表
- [x] D3 conversationId 切换刷新
- [x] D4 点进加载 thread
- [x] D5 单独跟进发送
- [x] D6 任务包列表

### 已知限制（下轮）
- Codex 仍可能无稳定 native resume（adapter 能力）；已改为 CLI 自报 `native_session.json`，mtime 仅兜底
- toolkit/peer 直连 chat 目前以记消息为主（CLI 才真调外部并解析原生历史）
- 未做端到端真实 CLI 联调；调度面板已轮询原生历史，需在真实机器上打开 `~/.codex` / `~/.claude` 验证

---

*本表为实施与验收唯一前列清单；详设见 conversation-agent-threads.md。*
