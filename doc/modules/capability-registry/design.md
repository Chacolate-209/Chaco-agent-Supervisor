# capability-registry 方案设计

## 设计摘要

- 目标：在**调度/执行模块**内建立「注册工作能力」体系；每项能力由用户参与维护**工作画像**（适合做什么、有哪些功能、约束与偏好），供模型在任务书就绪后正确选型。
- 关键取舍：**不是**在 `task_processor` 层直接对接各 AI；**不是**只暴露「能调用的名字」。
- **配置时定责，调用时选型**：各 AI 应用（本机 CLI 等）在配置页填写「主要负责哪些任务」并展示绑定 skills；auto 委托**只读**这些画像做匹配/排名，**不在代码里写死** codex/claude 偏好。
- 现状关系：`delegate_agent` 已覆盖本机 CLI / peer 等部分执行；能力注册 + selection-brief 把 invoke 升级为「画像 + 能力清单 + 用户偏好序」。
- 文档位置：统一在 `doc/modules/capability-registry/`。

## 分层边界（必须遵守）

```text
层 | 做什么 | 不做什么
task-router / task_processor | 澄清需求、资料路由、写任务书、硬边界、汇总 final_answer | 不维护各 AI 功能目录；不按 skills 明细做跨 CLI 选型
Source Eval | 资料源软推荐 | 不选执行 AI
capability-registry（本设计） | 注册项、工作画像、子能力说明、同类偏好 | 不自己执行任务
调度/执行模块（agent-dispatch / delegate 重构后） | 读注册摘要 + 任务书 → 选型 → invoke → TaskOut | 不代替用户把需求聊明白
```

```text
用户需求澄清
    │
    ▼
task-router
  · 资料工具 → 可直接 final_answer
  · 干活 → delegate_agent（统一调度器）
         TaskIn / confirmed_task_package
                    │
                    ▼
         调度模块（delegate 升级，见 delegate-agent/unified-scheduler.md）
           ├─ 读取 capability-registry brief
           ├─ 选型：toolkit.local | cli.* | peer
           ├─ 调用对应 executor
           └─ 统一 TaskOut（toolkit 须平替原 agent_dispatch 回传）
    ◄───────────────────────────────────────────────
final_answer / 进度展示
```

Skills：配置处维护说明与启停；**不**依赖对话面板预选带入；执行 agent 自选。

## 核心概念：工作画像，不是调用清单

注册项的一等公民是 **Work Profile（工作画像）**，invoke 只是画像下的 `how_to_run`。

模型选型依赖的是：

1. **适合什么工作**（用户参与编写/确认）
2. **已有哪些功能**（skills、tools、应用能力说明）
3. **不适合什么 / 风险与约束**
4. **同类中的用户偏好序**

仅有 `enabled: true` 的 provider 名，不足以支撑「做一个事应该找哪个 AI」。

## 注册项建议结构（schema 草案）

实现阶段可 JSON/YAML 落盘；以下为逻辑字段。

### 1. 身份与接入

```text
字段 | 说明 | 示例
id | 稳定 ID | cli.claude.local
kind | 类型 | cli_agent | mcp_server | toolkit_skill | browser_app | peer_node | …
title | 展示名 | Claude CLI
enabled | 是否参与选型 | true
invoke | 如何调用（调度内部用） | backend=delegate_agent, target=claude
```

### 2. 工作画像（用户参与，选型主输入）

```text
字段 | 说明 | 谁维护
suitable_for | 适合的任务类型/场景描述（自然语言，给模型读） | 用户为主；可自动草稿
not_suitable_for | 明确不接的任务 | 用户
strengths | 优势摘要 | 用户 / 半自动
limits | 边界与弱项 | 用户
input_expectations | 期望输入（仓库路径、任务书字段等） | 用户 / 模板
output_expectations | 期望产出（patch、报告、文件） | 用户 / 模板
risk_level | 风险 | read / workspace_write / network / account
requires_confirmation | 执行前是否需用户确认 | 用户
tags | 粗分类标签 | coding, writing, search, ops…
```

### 3. 功能清单（至少要有说明）

目标：让模型知道「这个入口**已经具备**什么能力」，而不是只有一个名字。

```text
来源 | 内容 | 同步方式（建议）
CLI 已配置 skills | skill_id、名称、一句话描述、来源路径 | 扫描草稿 + 用户确认/裁剪
MCP tools | tool 名与描述摘要 | 从 MCP 列表派生 + 用户可隐藏
agent_toolkit 工具/skill | 系统内已启用项 | 与现有 skills/MCP 配置关联
网页/其他应用 | 功能说明列表（无标准 API 时） | 用户手写为主
peer 节点 | 对端声明的 provider/能力摘要 | 探测摘要 + 用户备注
```

建议结构：

```text
capabilities[]:
  id | 子能力 ID
  name | 名称
  description | 给模型看的说明（必填，可短）
  source | skill | mcp_tool | manual | toolkit | …
  enabled | 是否计入选型
```

**原则**：自动发现只产生草稿；**用户确认或编辑后的说明**才是选型可信来源。  
没有 description 的子能力，默认不进入模型选型摘要（或仅极低权展示）。

### 4. 同类与偏好排序

```text
字段 | 说明
peer_group | 同类组 ID，如 coding_agents / web_searchers
preference_rank | 组内用户偏好序（数字越小越优先，或显式有序列表）
preference_weight | 可选加权
notes | 用户备注（如「日常改前端用这个」）
```

选型时建议分数（逻辑，非实现）：

```text
score =
  match(suitable_for + capabilities, task)   # 语义/标签匹配
  + preference_bonus(peer_group 内用户序)     # 用户偏好
  - risk_penalty                             # 风险与任务不匹配
  - disabled/missing_capability 惩罚
```

**用户偏好在匹配接近时打破平局**；不能让偏好把「完全不会的能力」硬抬成第一（硬约束：任务所需能力标签与画像 capabilities 无交集时，不得仅因偏好入选）。

### 5. 给模型的「选型摘要」视图

调度侧不应把完整 invoke 密钥、命令模板塞进 prompt。  
对外（给选型模型）只渲染 **Selection Brief**：

```text
- id / title / kind
- suitable_for / not_suitable_for
- capabilities 摘要（名称 + 一句话，限条数）
- peer_group 与相对偏好（如「同类 coding 中用户第 1 偏好」）
- risk / requires_confirmation
```

完整 `invoke` 仅调度器内部使用。

## 用户参与流程（产品形态）

```text
步骤 | 动作 | 结果
1 接入 | 添加 CLI/MCP/… 或从现有 config 导入 | 生成注册项骨架
2 发现 | 扫描 skills / tools（若可） | capabilities 草稿
3 画像 | 用户编辑 suitable_for、limits、确认子能力说明 | 工作画像就绪
4 归类 | 用户指定 peer_group 与组内排序 | 偏好生效
5 启用 | enabled=true | 进入调度选型池
6 校准 | 用错后用户改画像或调序 | 持续改进
```

没有完成「画像最低字段」的注册项：可保留配置，但 **不参与自动选型**（或仅在用户点名时可用）。

最低字段建议：

- `title`
- `suitable_for`（非空）
- 至少 1 条带 `description` 的 capability，**或**明确 `suitable_for` 已足够自包含
- `kind` + 合法 `invoke`（用户点名强制调用时）

## 与现有实现的映射（重构方向，非立即改码）

```text
现有 | 映射到注册项 | 缺口
delegate_agent providers (codex/claude/opencode) | kind=cli_agent + invoke | 缺工作画像、skills 清单进选型、组内偏好
delegate peer registry | kind=peer_node | 缺用户画像与能力说明
agent_toolkit skills | capabilities 或独立 skill 注册 | 需标明挂在哪个执行面
MCP registry | kind=mcp_server + tools[] | 描述与用户裁剪
agent_dispatch 工具开关 | toolkit 能力子集 | 与「管家可用工具」关系需厘清，避免三套真相
```

推荐演进（慢节奏）：

1. **文档与 schema 冻结**（当前阶段）
2. **存储设计**：单一注册表 + 从 skills/MCP/provider **派生**子能力草稿
3. **delegate_agent 结构调整**：provider 配置从属于注册项，而不是反过来
4. **调度内选型器**：只读 Selection Brief + 任务书
5. **UI**：注册项编辑、skills 勾选说明、组内拖拽排序
6. **延后**：browser_app 深化、desktop 自动化

## 与 delegate_agent 的关系

```text
决策 | 说明
不废弃现有 CLI 调用 | adapters/config 仍是 invoke 后端
不把 registry 做成 task_processor 插件 | 避免主管层膨胀
需要结构调整 | 「能调」提升为「有画像的工作能力」；选型与编排在调度侧
命名可二期统一 | 对外模块名 capability-registry；代码可先落在 core_tool 调度相关包内重构
```

## 明确不做（本阶段）

- 桌面应用深度 UI 自动化
- 主管内按全文 skills 列表做路由
- 无用户确认的全自动画像覆盖
- Source Eval 与能力选型合并

## 决策记录

```text
编号 | 决策 | 原因
CR-001 | 注册项以工作画像为中心，invoke 为附属 | 选型需要「适合做什么」，不是「能不能启动」
CR-002 | 子能力（含 CLI skills）必须有说明才进入选型摘要 | 否则模型无法区分同类 AI
CR-003 | 同类偏好由用户设置，仅作匹配接近时的排序加权 | 避免偏好覆盖能力事实
CR-004 | 实现归属调度/执行侧重构，不进 task_processor | 与项目分层一致
CR-005 | 自动扫描仅草稿，用户参与确认为准 | 降低幻觉与过时配置风险
CR-006 | 桌面等难题延后 | 投入产出与稳定性
CR-007 | 文档统一在 doc/modules/capability-registry | 项目文档规范
```

## 开放问题（实现前再定）

```text
问题 | 选项 | 备注
注册数据落盘位置 | data/capability_registry vs 扩展 external_agents | 需避免与 MCP/skills 双写
选型由谁算 | 规则+嵌入 vs 调度侧小模型 | 第一版可用规则+标签+偏好
与 agent-workbench 角色配置关系 | 合并 UI vs 独立设置页 | 产品体验问题
peer_group 预置列表 | 固定枚举 vs 用户自定义 | 建议预置+可扩
```

## 相关文档

- 字段级导入对照：`source-field-mapping.md`（CLI skills 扫描、capability.json、MCP、toolkit、peer → 草稿）
- 功能完成路径：`implementation-plan.md`（复用能力中心/peer 管理页；Store → Brief → 调度消费）
