# 如何完成「工作能力注册 + 选型」功能

状态：`实施路径（设计）`  
前提：管理页已有专门入口，**不优先做新管理壳**；重点是把**功能闭环**做完。

---

## 1. 现有管理面（直接复用，不另起炉灶）

| 页面/路由 | 代码 | 已覆盖 | 相对本功能的缺口 |
| --- | --- | --- | --- |
| **能力中心** `/capability-manage` | `chat/src/views/agent/CapabilityManageView.vue` | 系统能力目录；工具/Skill/MCP 列表；管家可用开关；tool profile 描述与参数 | 无「适合做什么」工作画像；无同类偏好序；未纳入 CLI agent（codex/claude） |
| **能力创建** `/capability-create` | `CapabilityCreateView.vue` | 注册 MCP、创建/导入 Skill 工作流 | 创建后未强制补全 suitable_for；未写入统一选型摘要 |
| **本机与连接** `/peer-settings` | `PeerNodeConfigView.vue` | 本机外部智能体启用/命令模板；peer 节点 | 无 skills 清单展示进画像；无工作画像/偏好 |
| **角色管理** `/agent-management` | `AgentCreateView.vue` | 专项角色授权 | 与「系统级选型画像」分开，保持现状即可 |
| API | `views/multi_agent.py`（catalog/enabled/skills）`views/mcp.py` `views/skills.py` `views/agent.py`（peer/provider） | 目录与开关 | 无 Work Profile 读写、无 Selection Brief |

结论：

- **注册 / 开关 / 连接**：管理页与 API 已有。
- **要完成的功能**：在调度侧补上「画像 + 子能力说明 + 偏好 + 选型消费」，管理页只做字段扩展与展示，不重做导航。

---

## 2. 功能完成定义（Done 标准）

下列全部满足，才算本功能完成（桌面应用不在范围内）：

```text
# | 能力 | 验收
1 | 统一可读的工作能力条目 | 至少覆盖：CLI provider、MCP server、系统 Skill（及/或 toolkit 汇总卡）
2 | 每条有工作画像 | suitable_for 必填（用户确认）；not_suitable_for/tags/risk 可选
3 | 子能力有说明 | CLI skills / MCP tools 进入 capabilities[]，无 description 不进选型摘要
4 | 同类偏好 | peer_group + preference_rank 可配置（可先 API + 管理页简单数字/上下移）
5 | 选型消费 | 调度/执行模块能拿到 Selection Brief 列表并据此选目标（非 task_processor 内硬编码）
6 | 任务书交接 | 选定后仍走 TaskIn → adapter invoke → TaskOut
7 | 管理页可维护 | 在现有能力中心/peer-settings 上能编辑画像与偏好，不必新站点
```

---

## 3. 目标架构（功能向，非页面向）

```text
┌─────────────────────────────────────────────────────────┐
│ 管理页（已有）                                            │
│  capability-manage / capability-create / peer-settings  │
└───────────────────────────┬─────────────────────────────┘
                            │ CRUD 画像 / 确认草稿 / 偏好
                            ▼
┌─────────────────────────────────────────────────────────┐
│ Work Profile Store（新建，调度侧数据）                      │
│  data/capability_registry/…                             │
│  - 引用既有 id（provider/mcp/skill/tool key）              │
│  - 用户字段：suitable_for、偏好、启用子能力说明覆盖          │
│  - 派生缓存：skills/tools 扫描草稿（可刷新）                 │
└───────────────────────────┬─────────────────────────────┘
                            │ get_selection_brief()
                            ▼
┌─────────────────────────────────────────────────────────┐
│ 调度消费方（执行模块内）                                    │
│  - 首期：delegate_agent 选型（多 CLI 时）                   │
│  - 并行：agent_dispatch 仅使用已 enable 的 tool/skill       │
│    （brief 可解释「为何带这些能力」）                        │
│  - 后期：统一 work selector                                 │
└───────────────────────────┬─────────────────────────────┘
                            │ invoke
                            ▼
              既有 adapters / MCP / toolkit 运行时
```

**task_processor**：只继续 `delegate_agent` / `agent_dispatch` 任务书入口；**不**读 skills 明细做跨 AI 选型。

---

## 4. 实施切片（按可交付增量）

### Slice 0 — 冻结契约（短，已有文档基础）

- 冻结：`source-field-mapping.md` 中的目标字段 + Selection Brief 字段。
- 决定存储根：`data/capability_registry/`（推荐）与现有 config **引用关系**（不复制 commandTemplate）。

交付物：本文件 + design/mapping（已有）签字即可进入编码。

---

### Slice 1 — Profile Store + 只读 API（功能核心起步）

**后端新建**（建议包路径，实现时再定名）：

```text
server/app/core_tool/capability_registry/
  store.py          # 读写 entries
  draft.py          # 从 provider/mcp/skills 生成草稿
  brief.py          # 生成 Selection Brief
  service.py
views: 挂在 multi_agent 或独立 blueprint /api/capability-registry
```

**Entry 最小存储：**

```text
id                  # 如 cli.claude.local / mcp.xxx / skill.xxx
kind
ref                 # { "backend": "delegate_agent", "target": "claude" } 等
enabled             # 可与底层 enabled 对齐，冲突时明确规则：底层关则强制不可选
suitable_for
not_suitable_for
tags[]
peer_group
preference_rank
risk_level
requires_confirmation
capabilities[]      # {id,name,description,source,enabled,source_ref}
draft_status        # draft|confirmed
user_edited_fields[]
updated_at
```

**API（最小）：**

```text
GET  /api/capability-registry/entries
GET  /api/capability-registry/entries/<id>
PUT  /api/capability-registry/entries/<id>     # 用户保存画像/偏好/子能力启用
POST /api/capability-registry/sync             # 重扫草稿（不覆盖 user_edited）
GET  /api/capability-registry/selection-brief  # 仅 confirmed + 门禁后的列表
```

**Sync 逻辑（直接复用现网）：**

| 源 | 复用 |
| --- | --- |
| CLI skills | `peer.build_provider_skill_profiles` |
| Providers 列表 | `external_agents` config + `build_enabled_provider_profiles` |
| MCP | `registry.json` + tools 列表（已有 MCP 服务） |
| 系统 Skill | `data/skills/*/capability.json` |
| Toolkit 工具 | `list_tool_catalog` / enabled keys |

验收：不打开 UI 也能用 curl 拉 brief；改 suitable_for 后 brief 变化。

---

### Slice 2 — 管理页接线（扩展现有页，不做新壳）

| 页面 | 改动点 |
| --- | --- |
| `CapabilityManageView` | 详情区增加：suitable_for、not_suitable_for、peer_group、preference_rank、draft_status、capabilities 列表（可勾选 enabled、改 description）；工具/skill/MCP 条目与 registry entry **按 key 关联** |
| `PeerNodeConfigView` | 每个本机 provider 旁：链到同一 entry 的画像编辑，或内嵌简表（skills 列表 + suitable_for） |
| `CapabilityCreateView` | MCP/Skill 创建成功后：自动 `sync` 出 draft entry，提示去能力中心补全 suitable_for |

验收：在能力中心改画像 → brief API 立即反映；无需新路由也能完成维护。

---

### Slice 3 — 调度侧真正「用起来」（功能闭环）

**3a. CLI 多 provider 选型（优先，价值高）**

现状：`delegate_agent` 自动选 target 偏代码规则（`choose_auto_target` / policy）。

改造：

```text
输入：TaskIn.query/goal + confirmed_task_package 摘要
     + selection-brief 中 kind=cli_agent 的条目
过程：匹配 suitable_for/capabilities/tags + preference_rank
输出：target=claude|codex|… + 选择理由（写入 TaskOut/think 可观测）
```

用户点名「用 codex」仍最高优先（现有 explicit target）。

**3b. agent_dispatch 侧（并行、轻量）**

不必先做复杂选型：继续用 enabled tools/skills；  
可选：把 brief 里 toolkit/skill 说明注入 dispatch 上下文，减少乱调工具。

**3c. 与 task_processor 边界**

```text
保持：tool = delegate_agent | agent_dispatch
禁止：在 task_processor 内展开全部 skills 做路由
```

验收：两个已确认 CLI 画像不同时，同类任务更常落到 suitable_for 匹配者；偏好在匹配接近时生效。

---

### Slice 4 — 质量与门禁

```text
规则 | 行为
draft_status != confirmed | 不进自动选型（点名可调用）
suitable_for 为空 | 不进自动选型
capability 无 description 且 enabled | 不进 brief 的 capabilities 段
底层 provider/mcp disabled | brief 标记 unavailable 或剔除
sync 发现新 skill | 追加 draft capability，不自动 confirmed
```

可观测：日志或 TaskOut 带 `selected_capability_id` + `selection_reason`。

---

## 5. 推荐编码顺序（务实）

```text
顺序 | 工作 | 依赖
1 | capability_registry store + sync + brief API | 无 UI
2 | Peer/provider + MCP + skills 草稿导入 | 1
3 | CapabilityManageView 画像字段接线 | 1
4 | PeerNodeConfigView provider 画像入口 | 1–3
5 | delegate 自动选型读 brief | 1
6 | （可选）dispatch 上下文注入 brief | 1
7 | 联调样例与文档回写 change-log | 5
```

桌面应用、复杂多能力 DAG：**不做**。

---

## 6. 与「能力中心」数据模型的关系

能力中心今天的 catalog 条目是 **运行时可调工具视图**（key、开关、profile）。

Work Profile 是 **选型说明书**，应：

- **以 ref 关联** catalog key / provider name / mcp server id  
- **不替换** tools/enabled；Skill 使用以 work_dir/skills 文件为准  
- 选型 brief = 画像 ∩ 底层仍 enabled  

避免两套 enabled 互相打架：  

```text
最终是否可选 = entry.enabled AND 底层 enabled AND draft_status=confirmed AND suitable_for 非空
```

---

## 7. 最小代码落点建议（实现时）

```text
新建
  server/app/core_tool/capability_registry/
  server/app/views/capability_registry.py  （或并入 multi_agent 路由前缀）
  data/capability_registry/entries/*.json
  data/capability_registry/preferences.json  （peer_group 序，可选独立）

改动（小）
  delegate_agent/external.py 或 choose_auto_target：接入 brief 选型
  CapabilityManageView.vue / PeerNodeConfigView.vue：画像字段
  doc/change-log.md：上线后记一笔

不改或慎改
  task_processor.py 路由主逻辑
  Source Eval
  route_guardrails（硬边界保持独立）
```

---

## 8. 联调样例（功能验收用例）

```text
用例 | 准备 | 期望
A 饮食无关 | 两 CLI 均 confirmed；claude suitable_for 偏代码审查；codex 偏实现 | 「修这个 bug」更常选匹配侧；可用偏好打平局
B skills 可见 | claude 扫到某 skill 且 description 完整 | brief 含该 skill；任务描述命中 skill 名时加分
C 未确认 | 仅 draft、suitable_for 空 | 自动选型跳过；用户点名仍可调
D MCP | 注册 MCP 并 confirmed suitable_for=日历 | 日历类任务 brief 中该 MCP 靠前（若消费方支持 MCP 选型；首期可只保证 brief 正确）
E 底层关闭 | provider.enabled=false | brief 不可选
```

首期 **强制验收 A/B/C/E**；D 的「自动调 MCP」可后置，但 brief 数据要先对。

---

## 9. 风险与对策

```text
风险 | 对策
与 catalog 双写 | entry 只存画像与偏好；invoke/开关读原配置
sync 覆盖用户文案 | user_edited_fields + 不覆盖
选型黑盒 | selection_reason 必返
管理页改不动大文件 | 先 API 可用，UI 可分 PR 只加详情区表单
```

---

## 10. 与已有设计的边界（防重复 / 防 peer 掺和）

```text
已有能力 | 继续负责 | 本功能不重复做
能力中心 catalog/enabled | 工具·Skill·MCP 安装与管家开关 | 不重做目录开关
external_agents providers | CLI 命令模板、启停、超时 | 不复制 commandTemplate
MCP registry | 服务器注册与 tools_cache | 只引用 server id + 工具说明进画像
data/skills | skill 包正文 | 只派生 suitable_for / capabilities 说明
peer-settings / peer registry | 跨主机登记、聊天、资料交换 | **整块排除，不写进 work_profiles**
agents.json 角色 | 专项角色授权 | 不合并进本注册
Source Eval | 资料源评估 | 不混选型
```

**Peer 明确不纳入本阶段**：主机交流方案未定前，store 拒绝 `peer_*` kind/backend；sync 不读 `peer_agents`；brief.policy.excludes 写明 peer。

## 11. 实现进度

```text
切片 | 状态 | 说明
Slice 1 Store+sync+brief API | 已落地（代码） | server/app/core_tool/capability_registry/ + /api/capability-registry/*
Slice 2 管理页字段 | 已落地（代码） | CapabilityManageView 工作画像面板 + CLI 画像列表；PeerNodeConfigView provider 侧画像编辑
Slice 3 delegate 读 brief 选型 | 已落地（代码） | local_external auto 读 cli_agent brief；peer 不参与；explicit target 最高优先
Slice 4 门禁可观测 | 部分落地 | brief 门禁 + TaskOut.meta/artifacts.selection_reason；sim 脚本覆盖 selection/routing
```

联调脚本：

```text
/root/anaconda3/bin/python server/scripts/scenario_capability_org_sim.py
/root/anaconda3/bin/python server/scripts/scenario_capability_org_sim.py --layer selection
/root/anaconda3/bin/python server/scripts/scenario_capability_org_sim.py --layer routing --max-cases 4
```

输出：`server/scripts/generated/capability_org_sim/`
```

Slice 3 落点：

```text
capability_registry/rank.py          # suitable_for/tags/capabilities 轻量打分
delegate_agent/local_selection.py    # resolve_local_provider_order
delegate_agent/external.py           # target_order + DEFAULT_PROVIDER_ORDER
delegate_agent/service.py            # 仅非 peer 路径拉 brief、写 selection_meta
scripts/test_delegate_local_selection.py
```

规则摘要：

```text
explicit target ≠ auto → 不读 brief 排序结果（仍可记 entry id），不跨 provider 回退
auto + 有强匹配 brief → 按 score desc / preference_rank asc 排序，再拼默认回退链
auto + 无强匹配 / brief 空 / 全 draft → 默认 codex > claude > opencode（仅 enabled）
mode=peer → 不调用 registry brief
```

API 摘要：

```text
GET  /api/capability-registry/health
GET  /api/capability-registry/entries
GET  /api/capability-registry/entries/<id>
PUT  /api/capability-registry/entries/<id>
DELETE /api/capability-registry/entries/<id>
POST /api/capability-registry/sync
GET  /api/capability-registry/selection-brief?kinds=&include_draft=&peer_groups=
```

存储：`data/capabilities/work_profiles/entries/*.json`（使用已有 `CAPABILITIES_PATH`，与 peer 数据隔离）。

## 12. 总结

1. **功能重点** = Profile Store + Sync 草稿 + Selection Brief + 后续 delegate 消费。  
2. **管理页** = 已有能力中心加字段，不新开壳。  
3. **不重复** 能力中心开关 / MCP 安装 / provider 命令。  
4. **不掺和** 跨主机 peer 交流。  
5. **主管层** 不扩技能路由。
