# 统一执行调度器设计（delegate_agent 升级）

状态：`已由 2026-09-24 策略模型取代；本文保留旧设计背景`
最后更新：2026-09-24

> 当前执行主路径不再让 toolkit、CLI 与 peer 并列初选：`native_direct` 默认由 toolkit 直办；`collaborative` 才由 toolkit 主持受控 CLI 子任务并验收。普通请求不再启动 DAG，peer 也不再是 delegate 调度通道。实施细节见 [`doc/structure-adjustments-2026-09-24.md`](../../structure-adjustments-2026-09-24.md)。

关联：`capability-registry/`（工作画像与 selection-brief）、`agent-dispatch/`（toolkit 执行内核）、`task-router/`（组织层）。  
会话与任务包索引：见同目录 `conversation-agent-threads.md`（系统会话 × 固定智能体线程 × CLI native session 跟踪）。

---

## 1. 目标与非目标

### 目标

```text
1. 回答以外的「干活」统一由调度器完成；组织层不再并列 agent_dispatch 与 delegate_agent 两个执行入口。
2. 调度器对外入口 = 升级后的 delegate_agent（可保留 tool 名，语义改为 schedule）。
3. agent_toolkit（原 agent_dispatch 内核）= 调度器内一个可调度 agent（默认可选），与 CLI / peer 并列。
4. 资料工具留在组织层，方便「采料 → 直接 final_answer」。
5. 组织层与调度器之间用 TaskIn + confirmed_task_package 通信（既有契约）。
6. 取消对话面板「预选 skills 带入本轮」；执行 agent 自行选 skill/tool。
7. 调度走 toolkit 时必须平替原 agent_dispatch 的回传与组织层衔接逻辑。
8. 必须覆盖原 delegate_agent：local_external、auto/显式 target、peer、任务包、选型可观测等。
```

### 非目标（本设计不做）

```text
- 不把 CLI 塞进 toolkit 当普通 tool_key。
- 不把 peer / distributed-dev 固定编排塞进「默认本机处理器」。
- 不删除 agent_toolkit 实现；只改「谁调用它」。
- 不让调度器替代 Source Eval / 记忆 / 归档检索。
- 不强制第一期改 workbench 角色授权模型（可第二期对齐「自选 skills」）。
```

---

## 2. 分层架构

```text
task_processor（组织层）
  ├── final_answer
  ├── 资料工具：search_knowledge / web_capability / file_manage / check / …
  ├── schedule（预定日程 reminder / 触发任务 task）
  └── delegate_agent  ──►  统一执行调度器
                              │
                              │ 输入：TaskIn + confirmed_task_package + context
                              ▼
                    ┌─────────────────────────┐
                    │  schedule / select      │
                    │  · 读 capability brief  │
                    │  · 显式 target 优先     │
                    │  · 默认常落 toolkit     │
                    └───────────┬─────────────┘
              ┌─────────────────┼─────────────────┐
              ▼                 ▼                 ▼
        toolkit.local     cli.* (codex…)      peer / peer_provider
        (agent_toolkit)   (adapters)          (既有 peer 路径)
```

### 职责一句话

| 组件 | 职责 |
|------|------|
| 组织层 | 澄清需求、采资料、组任务包、直接回答、系统动作 |
| 调度器 | 选型 + 调用某一 agent + 统一结果形状 |
| toolkit agent | 本机读写、skills、MCP、工作区产物（**自选** tools/skills） |
| CLI agent | 外调本机 CLI，任务包 + workspace |
| peer agent | 跨机委托（原 mode=peer） |
| capability-registry | 配置时定责（画像 + skills 说明），调用时 brief |

---

## 3. 配置模型（调度器内 agent 槽）

不在代码写死「codex 偏修 bug」；用户在配置页写画像。

```text
槽位 id                 kind            invoke
toolkit.local           toolkit         agent_toolkit_service.run_sync
cli.codex.local         cli_agent       run_local_external target=codex
cli.claude.local        cli_agent       run_local_external target=claude
cli.opencode.local      cli_agent       run_local_external target=opencode
peer.<id>               peer            run_peer_request（显式/策略）
```

每个槽位挂工作画像（与 capability-registry entry 对齐或同一存储）：

```text
suitable_for / not_suitable_for / tags / preference_rank
capabilities[]   # skills 或工具族说明，供 brief 匹配
draft_status     # confirmed 才进 auto 选型
enabled          # 与底层 enabled 对齐
```

**toolkit.local 建议默认画像（用户可改）：**

```text
suitable_for: 本机工作区读写、整理文档、调用已启用 skills/MCP、生成 workspace 交付物
not_suitable_for: 纯闲聊；用户点名外部 CLI；需跨机 peer 的任务
preference_rank: 可作为「无强匹配时的默认」
```

---

## 4. 选型规则（调度器内部）

```text
优先级（高 → 低）
1. 用户显式 target（codex/claude/peer-xxx）→ 该 agent（仍受 enabled / 前置资料等约束）
2. mode=peer → peer 路径（保持原语义）
3. confirmed 画像 brief 对任务书强匹配 → 最高分 agent（含 toolkit）
4. 弱匹配 / 无画像 → 默认 toolkit.local（本机执行默认处理器）
5. 仅当任务明确要求外部 CLI 且 toolkit 不适用时，再回退默认 CLI 序（codex>claude>… 仅作无画像时的技术回退，不替代用户画像）
```

组织层 **不再** 负责 code→CLI / workspace→dispatch 的二次路由（硬边界只留安全、缺料、收口）。

---

## 5. 任务包契约（组织层 ↔ 调度器）

### 输入（调度器只读）

```text
TaskIn.query / goal
meta.confirmed_task_package   # 目标、背景、范围、资料、交付、验收、约束
context blocks / file_names   # 组织层已采资料
constraints / runtime_context # 权限、目录、网络等
```

模型可见任务包 **不写** executor 细节；选型结果进 meta / artifacts。

### 输出（对组织层统一）

无论内部是 toolkit 还是 CLI，调度器对外尽量统一为组织层已认识的形态：

```text
success / message / content
result.data_block_ids
result.file_names
result.execution_history | steps
TaskOut（若走 task_io）：
  artifacts.file_names
  next_context.append_block_ids / append_file_names
  meta.selection_reason / selected_capability_id / executor
```

---

## 6. Skills 策略

```text
配置时
  · 能力中心 / Peer 本机 provider：安装、启停、画像、skills 列表与说明
  · 管家可用目录仍表示「系统里有什么」

调用时
  · 调度器 brief 用 skills 描述做 agent 级匹配
  · 不把「用户本轮勾选的 skill 列表」作为必填输入
  · toolkit / CLI 执行环内自行选择 skill 与 tool

可删除（管家主对话线）
  · 面板「选择 skills 带入本轮」交互
  · 组织层依赖 current_selected_skill_ids 做路由/强制带入

注意
  · workbench 角色授权可第二期再对齐，避免一次改两条产品线
  · 删除的是「预选带入」，不是 skill 系统本身
```

---

## 7. 平替验收：原 agent_dispatch 回传逻辑

调度器内 `executor=toolkit` 必须通过下列项（相对今日 `_agent_dispatch` → `agent_toolkit_service.run_sync`）：

```text
ID | 能力 | 验收
P-01 | success 语义 | 失败中断组织循环；成功可继续 final
P-02 | message/content | 有可读摘要，可进 think/最终答复材料
P-03 | data_block_ids | 产物块进入 data_manager / context
P-04 | file_names | 工作区新文件路径返回；文件卡片可弹出
P-05 | execution_history | 进度/tool 历史可展示
P-06 | TaskOut.next_context | append 块与文件与今日 dispatch 一致
P-07 | confirmed_task_package | 任务包进入 toolkit runtime，不丢契约
P-08 | allowed_tool_keys | 仍尊重管家 enabled 工具目录（非面板 skills）
P-09 | enable_file_tools / 工作区写 | 默认可写 workspace 的路径策略与今日一致
P-10 | conversation history + stable task package | 跟进「继续刚才」由主管识别目标任务包并绑定 package_id
P-11 | 长任务/进度 | 若有异步策略，需等价或文档声明同步语义
```

### 平替验收：原 delegate_agent

```text
ID | 能力 | 验收
D-01 | mode=local_external + target=auto | 画像选型 + 默认回退
D-02 | target 显式 CLI | 不跨 provider 乱回退
D-03 | mode=peer | 原 peer 转发与任务包
D-04 | 稳定任务包 | TASK.md / CURRENT_TURN.md / turns/<turn_id>/
D-05 | selection_reason | TaskOut 可观测
D-06 | orchestrated | 既有编排路径不回归（若仍启用）
```

---

## 8. 主管 tool 迁移表

```text
现状 tool              | 迁移后
final_answer           | 保留
search_knowledge       | 保留（组织层资料）
web_capability         | 保留
file_manage            | 保留
check                  | 保留
base_tools             | 改为 schedule（kind=reminder|task）；旧名转发
agent_dispatch         | 逻辑并入调度器 executor=toolkit；tool 名可先兼容转发再删除
delegate_agent         | 升级为唯一执行调度入口（推荐保留名或改 agent_schedule）
```

### 兼容策略（推荐分三期）

```text
Phase A — 内核并入（无破坏）
  · delegate_agent 支持 executor=toolkit | cli | peer（或 target 扩展）
  · toolkit 路径复用 _agent_dispatch 的 TaskIn 构造与回传
  · 组织层 agent_dispatch 仍可用，内部可改为调用同一 schedule API

Phase B — 组织层收敛
  · 提示词：执行任务统一 delegate_agent
  · agent_dispatch 标废弃或自动改写为 schedule+toolkit
  · 去掉面板 skills 预选对主对话的影响

Phase C — 清理
  · 删除并列 tool 文档与死代码路径
  · 配置 UI 统一「可调度 agent 槽 + 画像」
```

---

## 9. 与既有模块关系

```text
模块 | 关系
task-router | 资料 + final；执行只调调度器
capability-registry | 槽位画像与 brief；toolkit 也有 entry
agent-dispatch / agent_toolkit | 执行内核，被调度器调用，不再是主管并列工具的终态
file-manage | 组织层归档检索；不并入调度器第一期
distributed-dev | 仍通过 delegate 分发子任务；不改为自由多机编排
agent-workbench | 可继续调调度器；角色 skills 第二期
```

---

## 10. 风险

```text
风险 | 缓解
回传形状不一致 | 统一 adapter 层；P-01～P-11 强制验收
默认总进 toolkit 导致代码任务变差 | 显式 CLI + 强画像匹配优先；弱匹配才默认 toolkit
技能预选删除后模型不会用 skill | 配置说明完整 + toolkit 系统提示强调可用目录自选
双入口并存期混乱 | Phase B 提示词与 guardrail 同步改
```

---

## 11. 建议编码顺序

```text
1. schedule 内核：resolve_executor(task, brief) → toolkit | cli | peer
2. toolkit 后端：抽 _agent_dispatch 构造逻辑为可复用函数，供调度器调用
3. 统一 result 适配 + selection_meta
4. 单测：toolkit 平替 P-0x；CLI/peer 回归 D-0x
5. 组织层兼容转发 agent_dispatch → schedule(toolkit)
6. 提示词与 UI：单执行入口；去掉主对话 skills 预选
7. 文档与 change-log
```

---

## 12. 总结

```text
资料在组织层，方便直接答。
干活只进调度器（delegate_agent 升级）。
任务包通信不变。
toolkit = 调度器内默认 agent，须平替原 dispatch 回传。
CLI/peer = 并列 agent，须覆盖原 delegate。
Skills：配置可见、执行自选；面板预选可删。
```
