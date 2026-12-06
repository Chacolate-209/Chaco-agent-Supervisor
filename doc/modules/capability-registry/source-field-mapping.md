# 现有配置 → 工作画像草稿：字段对照

状态：`设计文档`（不实现代码）  
目的：说明如何从**已有** CLI provider、skills、MCP、toolkit 等生成 **Work Profile 草稿**，再由用户确认后进入选型。

相关：`design.md`（schema）、`requirements-analysis.md`（需求）

## 1. 原则

```text
原则 | 说明
单一真相源 | invoke 配置继续来自现有 external_agents / MCP registry / skills 目录；画像层存「用户确认的说明与偏好」
草稿 ≠ 定稿 | 扫描/派生只写 draft；用户确认后 status=confirmed 才进 Selection Brief
无说明不进选型 | capabilities[].description 为空时，不进入模型选型摘要（可仍显示在管理 UI）
不进 task_processor | 本对照仅服务调度侧 registry 与草稿生成器
可追溯 | 每条派生字段带 source_ref（路径或 config 键），便于重扫与 diff
```

建议草稿元数据：

```text
字段 | 说明
draft_status | draft | confirmed | rejected
draft_origin | auto_scan | import | manual
source_ref | 来源定位，如 external_agents.providers.claude / data/skills/xxx
last_scanned_at | 上次自动扫描时间
user_edited_fields | 用户改过的字段列表（重扫时不覆盖）
```

---

## 2. 目标卡片字段（回顾）

与 `design.md` 一致，草稿至少尽量填满：

```text
分区 | 字段
身份 | id, kind, title, enabled
接入 | invoke.*
画像 | suitable_for, not_suitable_for, strengths, limits, tags, risk_level, requires_confirmation
功能 | capabilities[]: id, name, description, source, enabled
同类 | peer_group, preference_rank
```

---

## 3. 来源 A：delegate CLI Provider

### 3.1 配置位置

| 项 | 路径/键 |
| --- | --- |
| 默认模板 | `server/app/core_tool/delegate_agent/config.py` → `DEFAULT_CONFIG.providers.*` |
| 运行配置 | `data/external_agents/config.json` → `providers.<name>` |
| Skills 扫描实现 | `delegate_agent/peer.py` → `build_provider_skill_profiles` / `_read_skill_brief` |

### 3.2 Provider → 注册项（卡片外壳）

| 现有字段 | 目标字段 | 映射规则 | 用户是否必改 |
| --- | --- | --- | --- |
| 配置键名 `codex` / `claude` / `opencode` | `id` | `cli.<name>.local` | 可改展示，id 宜稳定 |
| 同上 | `kind` | 固定 `cli_agent` | 否 |
| 键名或 displayName（若后续加） | `title` | 首字母大写或配置 displayName | 建议确认 |
| `enabled` | `enabled` | 原样；`false` 不参与自动选型 | 可选 |
| `commandTemplate` / `resumeCommandTemplate` | `invoke.command_*` | 仅内部 invoke，**不进** Selection Brief | 否 |
| `timeoutSec` | `invoke.timeout_sec` | 内部 | 否 |
| `workdir` | `invoke.workdir` | 内部 | 否 |
| `envFrom` / `requiredEnv` | `invoke.env` | 内部；可推导 `risk_level` 含 network/account | 否 |
| `sessionStrategy` | `invoke.session_strategy` | 内部 | 否 |
| `output` | `invoke.output` | 内部 | 否 |
| （无） | `suitable_for` | **模板草稿**见下表 3.4，须用户确认 | **是** |
| （无） | `peer_group` | 默认 `coding_agents`（CLI 编码类） | 建议确认 |
| （无） | `preference_rank` | 默认按配置顺序或 100/200/300 | **用户排序** |

`invoke` 示例（逻辑，非最终存储）：

```text
invoke.backend = delegate_agent
invoke.target  = claude   # provider 键
invoke.mode    = local_external
```

### 3.3 Provider Skills → `capabilities[]`

扫描开关与路径（已有）：

| 配置键 | 含义 |
| --- | --- |
| `skillsScanEnabled` | 是否扫磁盘 skills |
| `skillsIncludeSystem` | 是否包含点开头目录 |
| `maxSkills` | 上限 |
| `skillsPath` / `skillsRoots` | 扫描根；缺省走 provider 默认根 |
| `skillProfiles` / `manualSkills` / `skills` | 手写 skill 列表（优先于扫描合并） |

`build_provider_skill_profiles` 产出（现有 brief）：

| 扫描字段 | 目标 `capabilities[]` | 规则 |
| --- | --- | --- |
| `id`（目录名） | `id` | `skill:<id>` 或原样 |
| `name` | `name` | 来自 SKILL.md frontmatter `name:` 或一级标题 |
| `summary` | `description` | 来自 `description:` 或首段正文；**空则 draft 标记 description_missing** |
| `source` = filesystem / config | `source` | 映射 `cli_skill_fs` / `cli_skill_config` |
| （无） | `enabled` | 默认 true；用户可关 |
| 目录路径 | `source_ref` | 绝对/相对路径，供重扫 |

SKILL.md 解析（与现网 `_read_skill_brief` 一致）：

```text
优先级 | name | description
1 | frontmatter name: | frontmatter description:
2 | 首个 # 标题 | 首个非标题正文行
3 | 目录名 | （空 → 不进选型摘要）
```

合并顺序（现网）：**manual 列表在前，扫描在后**，同 id 去重，截断至 `maxSkills`。

### 3.4 CLI 画像模板草稿（suitable_for 初始值）

自动生成仅作占位，**必须用户编辑确认**：

| provider | suitable_for 草稿（示例） | not_suitable_for 草稿 | tags 草稿 | risk 草稿 |
| --- | --- | --- | --- | --- |
| codex | 本机代码修改、仓库内实现与调试、需要 workspace 写权限的编程任务 | 纯闲聊；无代码上下文的生活建议 | coding, shell, repo | workspace_write |
| claude | 本机编程与代码审查、带 skills 的专项流程、需要会话续跑的开发任务 | 未授权的系统级破坏操作 | coding, review, skills | workspace_write |
| opencode | 本机 opencode 会话型编码任务 | 未启用时不参与选型 | coding | workspace_write |

`strengths` 草稿可拼：`已挂 skills：` + `summarize_skill_profiles` 风格名称列表（现网已有 `summarize_skill_profiles`）。

---

## 4. 来源 B：Chaco 系统 Skills（agent_toolkit / data/skills）

### 4.1 位置

| 项 | 路径 |
| --- | --- |
| 用户/项目 skills | `data/skills/<skill_id>/` |
| 包内文件 | `capability.json`, `SKILL.md`, `skill_index.json` |
| 加载/列表 | `agent_toolkit/skill/`, `capability_skill/manager.py` |

### 4.2 `capability.json` → 画像 / 子能力

以现网字段为准（示例见 `data/skills/skill-team-text-core/capability.json`）：

| capability.json | 目标字段 | 规则 |
| --- | --- | --- |
| `skill_id` | 注册 `id` 或 capability `id` | 若作为**独立注册项**：`skill.<skill_id>`；若挂在某执行面下：仅 `capabilities[].id` |
| `name` | `title` / `capabilities[].name` | 原样 |
| `description` | `suitable_for` 首段 **或** `capabilities[].description` | 短描述直接作 description；长文可拆 |
| `when_to_use[]` | `suitable_for`（拼接） | 多条用分号/换行合并进草稿 |
| `when_not_to_use[]` | `not_suitable_for` | 同上 |
| `triggers.positive/negative` | 可选 `tags` 或扩展 `examples` | 选型二期可用；首版可只存 meta |
| `run_type` | `invoke.run_type` / tags | instruction_only → 偏 inline；有脚本 → fork |
| `io_contract` | `input_expectations` / `output_expectations` | 草稿文本化 |
| `safety` | `limits` / `risk_level` | 如 no_fabrication → limits 文案 |
| `impl.kind` / `entry` | `invoke` | 有 native executor 时映射 toolkit 调用 |
| `metadata` | `source_ref` / owner | 追溯 |

**两种挂载方式（设计选择，实现前二选一或并存）：**

```text
方式 | 含义 | 适用
A. Skill 作为执行面子能力 | 挂在 agent_dispatch 或某 cli_agent 的 capabilities[] | 多数「被主 agent 调用」的 skill
B. Skill 作为独立注册项 | kind=toolkit_skill，自己有 suitable_for | 用户常单独点名的重流程 skill
```

推荐默认 **A**；用户可把重要 skill **提升为 B**。

---

## 5. 来源 C：MCP Registry

### 5.1 位置

| 项 | 路径 |
| --- | --- |
| 注册表 | `data/mcp/registry.json`（`servers[]`） |
| 服务代码 | `agent_toolkit/mcp/registry_service.py` |

当前样例可为 `servers: []`；字段以 registry 规范化结果为准。

### 5.2 Server → 注册项

| MCP 侧（逻辑字段） | 目标字段 | 规则 |
| --- | --- | --- |
| server id / name | `id` / `title` | `mcp.<server_id>` |
| description | `suitable_for` 草稿 | 无则标题占位，标记待填 |
| transport / command / url | `invoke.*` | 仅内部 |
| enabled | `enabled` | 原样 |
| （无） | `kind` | `mcp_server` |
| （无） | `peer_group` | 按工具类型猜：`web_searchers` / `data_tools` / `unknown_mcp` | 用户改 |
| tools[] name+description | `capabilities[]` | 见下 |

### 5.3 Tool → `capabilities[]`

| MCP tool | capabilities[] | 规则 |
| --- | --- | --- |
| tool.name | `id` / `name` | `mcp_tool:<name>` |
| tool.description | `description` | **必填级**；空则 description_missing |
| server_id | `source_ref` | `mcp:<server>/<tool>` |
| — | `source` | `mcp_tool` |
| — | `enabled` | 默认 true；用户可隐藏噪音 tool |

选型摘要：每个 server 最多 N 条 tool 描述（如 15），优先用户 `enabled` 且有 description 的。

---

## 6. 来源 D：agent_toolkit 工具与 tool profiles

| 现有 | 目标 | 规则 |
| --- | --- | --- |
| 工具键如 `paper_search---run` | `capabilities[].id` | 挂在 `kind=toolkit_runtime` 的系统卡片下，或 `agent_dispatch` 默认面 |
| 工具说明 / profile `SKILL.md` frontmatter | `name` / `description` | `tool_profile_store` 解析 title/description/defaults |
| 全局开关（非 core 工具启用） | `enabled` | 与现网「管家可用工具」一致，避免双真相：registry 只**引用**开关状态 |

建议：**一张** `toolkit.default` 注册项表示「Chaco workspace 执行面」，其 capabilities 派生自当前启用工具 + skills，而不是每个小工具一张顶层卡（避免选型爆炸）。用户可将某个重工具「提升」为独立注册项。

---

## 7. 来源 E：Peer 节点

| 现有 | 目标 | 规则 |
| --- | --- | --- |
| `data/peer_agents/registry.json` peers[] | `kind=peer_node`，`id=peer.<nodeId>` | |
| displayName / description / purpose / tags | `title` / `suitable_for` 草稿 / `tags` | 探测摘要可刷新草稿中非 user_edited 字段 |
| 对端 provider 摘要 | `capabilities[]` 或嵌套 `linked_providers` | 说明「该节点上有哪些 CLI」 |
| 用户备注 | `suitable_for` / `limits` | 用户维护 |

Peer 默认 `requires_confirmation=true`，`risk_level` 偏高。

---

## 8. 来源 F：agent-workbench / agents.json（可选关联）

`data/agents.json` 中角色含 `skills[]`、`capabilities[]`、persona 等，属于**工作台角色**，不是外部 CLI 注册。

```text
建议 | 说明
不自动合并为 CLI 卡片 | 避免和 external_agents 混淆
可选「角色 → 偏好执行面」 | 角色配置里引用 capability-registry id，作为该角色默认 peer_group 偏好
```

---

## 9. 草稿生成流水线（逻辑）

```text
步骤 | 输入 | 输出
1 枚举源 | providers / mcp servers / skills 目录 / toolkit 开关 | 候选注册骨架
2 扫子能力 | build_provider_skill_profiles、MCP tools list、capability.json | capabilities 草稿
3 填模板 | 3.4 类 suitable_for 模板 | 画像草稿
4 标记质量 | description 是否空、是否用户未确认 | draft_status=draft
5 用户确认 UI（未来） | 编辑画像、裁剪 capabilities、设 peer_group 序 | draft_status=confirmed
6 导出 Selection Brief | 仅 confirmed + 有说明的子能力 | 给调度选型模型
```

重扫策略：

```text
情况 | 行为
user_edited_fields 含 suitable_for | 不覆盖 suitable_for
新出现的 skill/tool | 追加为 draft capability，enabled 默认 true 或 false（可配置）
消失的 skill/tool | 标记 stale，不立刻删除（用户确认后删）
```

---

## 10. Selection Brief 渲染字段（给模型）

从**已确认**卡片渲染，禁止包含 commandTemplate / env 密钥：

```text
- id, title, kind
- suitable_for, not_suitable_for
- capabilities: name + description（最多 N 条）
- peer_group + preference_rank（或「同类第 k 偏好」）
- risk_level, requires_confirmation
- tags
```

对应来源质量门：

| 门禁 | 失败则 |
| --- | --- |
| `suitable_for` 非空 | 不参与自动选型（用户点名仍可） |
| 至少 1 条 capability 有 description，或 suitable_for 足够长 | 同上 |
| `enabled=true` | 排除 |
| `draft_status=confirmed` | 排除（点名可放宽到 draft） |

---

## 11. 同类组与默认偏好（导入时）

| peer_group | 默认成员来源 | preference_rank 初值 |
| --- | --- | --- |
| `coding_agents` | codex / claude / opencode | 按 providers 配置顺序 10,20,30… |
| `workspace_runtime` | toolkit.default | 10 |
| `mcp_search` | 描述含 search/web 的 MCP | 扫描序 |
| `mcp_other` | 其余 MCP | 扫描序 |
| `peer_nodes` | peer registry | 扫描序 |

用户之后在 UI 拖拽即写回 `preference_rank`。

---

## 12. 与现有代码的复用点（实现时）

```text
能力 | 现成函数/位置 | 用途
CLI skill 扫描 | peer.build_provider_skill_profiles | 直接复用 brief 结构
Skill 名称摘要 | peer.summarize_skill_profiles | strengths 草稿
Provider 列表 | peer.build_enabled_provider_profiles | 骨架枚举
系统 skill 包 | data/skills + capability.json | 富画像草稿（when_to_use 等）
MCP 列表 | mcp/registry_service | server 骨架
Tool profile | tool_profile_store | toolkit 子能力说明
```

**不要**在 `task_processor` 调用上述扫描做路由；只在调度侧 registry 构建/刷新时使用。

---

## 13. 示例：从 claude provider 生成草稿（示意）

输入：`providers.claude.enabled=true`，扫描到 skills `feishu-doc`, `code-review`。

输出草稿（逻辑 JSON）：

```json
{
  "id": "cli.claude.local",
  "kind": "cli_agent",
  "title": "Claude CLI",
  "enabled": true,
  "draft_status": "draft",
  "suitable_for": "本机编程与代码审查、带 skills 的专项流程（草稿，请用户修改）",
  "not_suitable_for": "未授权的系统级破坏操作",
  "tags": ["coding", "review", "skills"],
  "peer_group": "coding_agents",
  "preference_rank": 20,
  "risk_level": "workspace_write",
  "capabilities": [
    {
      "id": "feishu-doc",
      "name": "Feishu Doc",
      "description": "从 SKILL.md 解析的摘要…",
      "source": "cli_skill_fs",
      "enabled": true,
      "source_ref": "…/feishu-doc"
    }
  ],
  "invoke": {
    "backend": "delegate_agent",
    "target": "claude"
  },
  "user_edited_fields": []
}
```

用户补全 `suitable_for` 并确认后 → `draft_status=confirmed` → 进入选型池。

---

## 14. 开放实现细节（仍属设计）

```text
问题 | 建议默认
画像存哪 | data/capability_registry/entries/*.json；invoke 仍指向 external_agents/mcp
与 skill 双写 | capabilities 只存引用 + 用户覆盖 description，正文仍在 skill 包
MCP tools 何时拉 | 登记时与定时刷新；失败保留上次草稿
Brief 长度 | suitable_for ≤ 500 字；capabilities ≤ 15 条 × 160 字
```
