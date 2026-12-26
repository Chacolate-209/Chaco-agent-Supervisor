# 系统会话 × 智能体实例 × 任务包日志

状态：`设计草案`  
最后更新：2026-07-19  
关联：`unified-scheduler.md`（统一调度）、`capability-registry`（画像选型）、前端 IntactView 悬浮面板（待实现）

---

## 1. 产品目标

| 目标 | 说明 |
|------|------|
| 调度对象集合 | IntactView 输入并触发调度后，悬浮面板展示**本系统会话**内所有已调度智能体 |
| 会话绑定 | 集合跟随**系统会话**切换；换管家对话则换集合 |
| 点进智能体 | 点击对象 → 加载该智能体上下文 → 可单独跟进会话 |
| 可找回 | 每次调度落**任务包记录**；可找回 brief / 日志切片 / 工作区产物 |
| 多实例线程 | 一个系统会话内，同一 provider 可有多条独立产品线程，例如 Codex 1、Codex 2 |
| 话题切换 | **不靠**「猜是不是原 session」；靠任务包内（及挂接）日志 |
| 悬浮板 UI | 复用现有 `SemanticMemoryWindow`：**上方切换「记忆 \| 调度」**，不替换记忆区 |
| 任务包读者 | 任务包（brief、路径、日志约束）**完全给被调度智能体看**；系统侧只做索引与找回 |

### 1.1 废弃

```text
- 按任务指纹 soft-match / match_recent 决定是否新建 CLI session
- 组织层 task_processor 解析 / 决策 session
- 为「话题变了」自动新建智能体线程（默认）
```

### 1.2 分层

```text
组织层（task_processor）
  · 注入 conversation_id
  · 组 confirmed_task_package 并移交
  · 消费 delegate 统一返回（不决策 session）

delegate_agent（调度 + 线程 + 任务包）
  · 选型 → provider；新任务分配 agent instance
  · 任务包绑定具体 AgentThread，续接时严格复用
  · 落盘 TaskPackageRecord
  · 调 CLI / toolkit / peer，绑定 native 句柄
  · 写智能体日志 + 任务包索引

前端 IntactView
  · 悬浮面板：scheduled agents
  · 点进 thread 视图 + 单独跟进 API
  · 任务包列表 / 打开历史工作
```

---

## 2. 数据模型

### 2.1 三维关系

```text
SystemConversation (conversation_id)
    │
    ├── AgentThread  (实例：conversation_id × agent_slot)
    │      thread_id
    │      agent_slot_id     # toolkit.local | cli.codex.<instance> | cli.claude.<instance>
    │      kind              # toolkit | cli | peer
    │      provider_name     # codex / claude / …
    │      native_session_id # CLI 原生会话句柄（见 §4）
    │      messages[]        # 产品层上下文（含 turn_id 标记）
    │      created_at / updated_at
    │
    └── StableTaskPackage[]  (同一目标一个 package，多轮增量)
           package_id / turn_id
           agent_slot_id + thread_id
           confirmed_task_package 快照
           disk: TASK.md, CURRENT_TURN.md, turns/<turn_id>/
           log_slice: from_msg_id / to_msg_id 或 偏移
           status, selection 摘要, artifacts
           created_at / updated_at
```

### 2.2 主键规则

```text
AgentThread 唯一键：
  (conversation_id, agent_slot_id)

agent_slot_id 建议：
  toolkit.local
  cli.codex.<instance_id>
  cli.claude.<instance_id>
  cli.opencode.<instance_id>
  peer.<peer_id>
```

**同一系统会话 + 同一实例槽 → 永远同一产品线程**。同一 provider 可以有多个实例槽；任务包按轮记录执行器，包目录可由不同实例接续推进。普通实例不得跨主管会话共享原生 session。内部只读咨询线程也按主管会话隔离，不进入普通调度对象列表。

并发规则：同一 `conversation_id + provider_name` 最多有 3 个 `running` CLI 实例。第 4 个请求在启动进程前失败；旧任务包续接也占用同一并发槽。不同 provider 和不同主管会话互不占用额度。

### 2.3 存储布局（建议）

```text
data/conversations/<conversation_id>/
  agents/
    cli.codex.a31f92c0/
      thread.json           # 元数据 + native_session_id
      messages.jsonl        # 智能体侧对话流
    cli.claude/
      ...
    toolkit.local/
      ...
  task_packages/
    index.jsonl             # 悬浮面板 / 列表索引（追加）
    <turn_id>.json          # 当轮运行记录
```

### 2.4 消息与任务包日志

```text
messages.jsonl 每行示例：
{
  "id": "msg-...",
  "role": "user" | "assistant" | "system",
  "text": "...",
  "turn_id": "turn-... | null",
  "source": "scheduler" | "consultation",
  "timestamp": "ISO-8601"
}

TaskPackageRecord.log_slice:
  { "from_msg_id": "...", "to_msg_id": "..." }
  或 { "start_offset": N, "end_offset": M }
```

同一目标继续 = **同一 package 新增 turn**；目标实质变化才新建 package。两者都不更换 AgentThread。

---

## 3. 运行时流程

### 3.1 调度（主管 → delegate_agent）

```text
1. 组织层注入 conversation_id 到 TaskIn.runtime_context / meta
2. resolve_executor → agent_slot + selection_meta
3. get_or_create_thread(conversation_id, agent_slot)
4. 创建或加载稳定 package，写入新的 `CURRENT_TURN.md` 与 turn 审计目录
5. append user 侧本轮摘要到 thread.messages（turn_id=本轮）
6. 调用执行器（§4 CLI 跟踪 native session）
7. append assistant 结果到 thread.messages；更新 log_slice / artifacts
8. 更新 index.jsonl（last_active、title）
9. 统一返回：
     success, message, files/blocks,
     scheduled_agent: { agent_slot_id, kind, display_name },
     package_id, turn_id,
     thread_id
     # native_session_id 可放 result 调试字段，非组织层决策输入
```

### 3.2 单独跟进（原生 TUI）

```text
浏览器通过受控 WebSocket 创建 PTY
  · 后端按白名单 provider 生成 `cli resume <native_session_id>`
  · 后台调度运行时禁止 TUI 输入
  · 后台完成后重新进入同一原生会话
  · 不再保留网页直聊 API，也不把 JSON/JSONL 解析成第二套聊天界面
```

### 3.3 系统会话切换（前端）

```text
切换 conversation_id
  → GET scheduled-agents(conversation_id)
  → 重绘悬浮面板
  → 若侧栏已打开某 agent，重载该 thread 或关闭
```

---

## 4. 跟踪「CLI 新建的对话」（被调度会话）— 实现要点

本节回答：**如何跟踪每个外部智能体通过 CLI 新建/续跑的那次会话上下文。**

### 4.1 两个 ID 必须分开

| ID | 层级 | 作用 |
|----|------|------|
| **thread_id**（产品） | Chaco | 前端切换、列表、加载上下文、任务包挂接 |
| **native_session_id**（CLI 原生） | codex/claude/opencode 进程侧 | 真正「接着 CLI 里那次对话」续跑 |

产品「会话」= **AgentThread**。  
CLI「会话」= **native_session_id**，挂在 thread 上作为句柄。

```text
AgentThread
  thread_id = "thr-conv123-cli.codex"
  native_session_id = "claude-sess-xxx" | "opencode-sess-yyy" | ""
```

**跟踪 = 在第一次调度时创建/捕获 native_session_id，并持久化到该 thread；之后同一 (conversation, slot) 一律带该 id 调用 resume。**

### 4.2 何时「新建」、何时「续」

在**新模型**下（固定线程）：

```text
get_or_create_thread(conversation_id, agent_slot):
  if thread 不存在:
    创建 thread（产品层新建）
    native_session_id = ""   # 尚无 CLI 会话
  else:
    复用 thread + 已有 native_session_id

调 CLI 时:
  if native_session_id 非空 且 adapter 支持 resume:
    用 resume 命令模板 + {SESSION_ID}
  else:
    用「新建会话」命令模板（首次或 CLI 不支持 resume）
  跑完后:
    若返回/检测到新的 native id → 写回 thread.native_session_id
```

**不再**根据任务文本猜「要不要新 session」。  
「新建 CLI 对话」仅发生在：**该 slot 在本系统会话下第一次跑**，或 **用户显式重置 thread**，或 **native id 失效后的失败恢复（可清 id 重开）**。

### 4.3 各 CLI 如何拿到 / 续上 native session

当前仓库能力与目标实现对齐方式：

#### Claude（已有 resume 模板）

```text
配置（config.py 已有）:
  commandTemplate:        claude -p …          # 新建
  resumeCommandTemplate:  claude -r {SESSION_ID} -p …  # 续跑

adapter（claude_cli.py）:
  · session_state.native_session_id 有值 → 走 resume 模板
  · 无值 → 走新建模板

待加强（跟踪刚需）:
  · 解析 stdout/json 中的 session_id（若 CLI 返回）
  · 首次新建成功后必须写回 thread.native_session_id
  · 若当前 JSON 输出不含 session id：查 claude 文档/本地 session 目录，
    或增加「list recent sessions」探测（类似 opencode）
```

#### OpenCode（已有 list + resume）

```text
配置已有:
  resumeCommandTemplate
  sessionListCommandTemplate: opencode session list …

adapter:
  · 有 native_session_id → resume
  · 成功且仍无 id → _detect_latest_opencode_session 探测

跟踪策略:
  · 探测到的 id 写回 thread（绑定 conversation×slot，勿用全局「最新」误绑其他会话）
  · 列表探测仅在「本 thread 尚无 native id」时使用，并记录探测时间与命令
```

#### Codex

```text
现状:
  · 首轮使用 `codex exec --json` 并解析原生 session id
  · 后续使用 `codex exec --json resume <session_id> -`
  · 用户进入页面时使用 `codex resume <session_id>` 打开原生 TUI
  · 成功执行但拿不到可恢复 session id 时明确失败，不静默新建会话
```

### 4.4 调度时「绑定 CLI 会话」的推荐算法

```text
function run_cli_for_thread(thread, prompt, provider_cfg):
  state = {
    thread_id: thread.thread_id,
    native_session_id: thread.native_session_id or "",
    conversation_id: thread.conversation_id,
    agent_slot_id: thread.agent_slot_id,
  }

  result = adapter.run(prompt=prompt, provider_cfg=cfg, session_state=state)

  new_native = extract_native_session_id(result, provider=thread.provider_name)
  if new_native and new_native != thread.native_session_id:
    thread.native_session_id = new_native
    persist(thread)

  append_messages(thread, user=prompt_summary, assistant=result.message,
                  turn_id=current_turn_id)
  return result
```

`extract_native_session_id` 优先级：

```text
1. CLI 自报文件（首选）
     THREAD_DIR/native_session.json
     WORKSPACE_DIR/.chaco/system/native_session.json
     由执行提示词要求 CLI 在首次工作开始时写入，不是 skill
2. result.result.session_id / sessionId（adapter 显式返回 / stdout JSON）
3. provider 专用解析（JSON 字段、stdout 标记）
4. provider 专用探测（mtime 窗口 / session list / 本地 db）——仅作兜底
5. 否则将本轮标记为 session_binding_failed，不静默降级
```

### 4.5 与任务包的关系（找回「调度时用的那个会话」）

前端/后端要回答：「那次调度用的是哪个会话上下文？」

```text
TaskPackageRecord
  → thread_id          # 产品线程（一定有）
  → agent_slot_id
  → log_slice          # 本任务在 messages 中的区间
  → native_session_id_at_run  # 可选快照：当时 CLI 句柄
  → task_dir / files
```

因此：

- **加载智能体上下文** = 进入原生 TUI；产品消息只作状态和审计索引
- **证明是调度产生的那段** = `turn_id` + `log_slice`
- **继续 CLI 进程态** = 用 thread 上当前 `native_session_id`（或包内快照做审计，续跑仍以 thread 最新为准）

### 4.6 失效与重置

```text
resume 失败且判定 session 过期:
  · 清 thread.native_session_id
  · 同 thread 用「新建」模板再跑一轮（产品线程不拆）
  · 任务包记 status / note: native_session_reset
  · 消息日志连续，不新建 AgentThread

用户「重置该智能体在本会话的线程」:
  · 归档旧 thread 或标记 closed
  · 新建 thread_id，native 清空
  · 任务包索引仍保留历史
```

### 4.7 不要做什么

```text
- 不要在 task_processor 里判断 native session
- 不要用全局「最近一个 codex session」绑定到任意系统会话
- 不要用任务文本相似度决定 thread_id
- 不要把 native_session_id 当作悬浮面板的主键（面板用 agent_slot + thread_id）
```

---

## 5. API 草案（前端依赖）

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/api/.../conversations/{id}/scheduled-agents` | 悬浮面板列表 |
| GET | `/api/.../conversations/{id}/agents/{slot}/thread` | 加载上下文（messages + meta） |
| WS | `/api/.../conversations/{id}/agents/{slot}/terminal` | 受控 PTY / 原生 TUI |
| GET | `/api/.../conversations/{id}/task-packages` | 任务包列表 |
| GET | `/api/.../task-packages/{id}` | 包详情 + log_slice + 文件 |
| POST | `/api/.../conversations/{id}/agents/{slot}/reset` | 可选：重置产品线程 |

列表项字段建议：`agent_slot_id, display_name, kind, thread_id, last_active_at, last_task_title, message_count`。  
**不强制**向前端暴露 `native_session_id`（调试接口可开）。

---

## 6. 前端 IntactView（摘要）

```text
主对话 = 系统会话
悬浮面板 = GET scheduled-agents(conversation_id)
点击 agent = 打开侧栏 thread 视图
输入跟进 = POST agents/{slot}/chat
任务包入口 = 列表 → 打开包 → 定位 log_slice + workspace 文件
```

---

## 7. 分阶段落地

| 阶段 | 内容 |
|------|------|
| P0 | conversation_id 注入；`(conv, slot)` 固定 thread；砍 soft-match；每次调度写 TaskPackageRecord + index |
| P1 | CLI：native_session_id 首次捕获与 resume 写回（claude/opencode 优先，codex 评估） |
| P2 | scheduled-agents / thread / task-packages API |
| P3 | IntactView 悬浮面板 + 点进 + 单独跟进 |
| P4 | toolkit/peer 同一 AgentThread 模型 |

---

## 8. 与现有代码落点（对照）

| 现有 | 目标 |
|------|------|
| `local_provider_session.py` 全局 sessions + soft-match | 改为 per-conversation thread 存储；删除默认 soft-match |
| `service._run_cli_with_sessions` | 改为 get_or_create_thread + native 句柄续跑 |
| `adapters/*` session_state | 保留；强化首次 id 提取与写回 |
| `delegate_tasks/<task_id>/` | 保留磁盘包；增加 conversation 索引与 TaskPackageRecord |
| task_processor | 只注入 conversation_id；不碰 session 决策 |

---

## 9. 一句话

**产品会话**按「系统会话 × 智能体实例槽」跟踪；**CLI 会话**用 `native_session_id` 挂在实例线程上，首次调度捕获、之后 resume；**任务包**绑定具体实例并记录每轮增量。新独立任务可以创建同 provider 的新实例，继续任务包则回到原实例。
```
