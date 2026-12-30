# Chaco 记忆系统设计（汇总）

> 本文把分散在 `search-knowledge`、`project-memory`、`memory-scope-policy`、`agent-workbench`、`task-router` 里的记忆设计合并成一张全图，并按 2026-11-13 的实际代码核对过关键路径与阈值。
> 2026-11-14 域调整：`life` 改为 `event`（事件），`work` 改为 `preference`（偏好）；项目收录由会话的 `project_capture_enabled` 开关控制，项目图谱投影为一条 `event` 事实（“执行了项目 X”），经验卡只作为该事实的属性。旧域值只作为读取别名。
> 本文是索引式总览，不替代各模块文档；模块细节、变更原因和验证记录仍以 `doc/modules/<module>/` 为准。

## 1. 目标与边界

```text
目标 | 在对话和任务执行前，稳定召回用户的历史信息、偏好、约束、计划和关系
原则 | 只保存核心事实；用户确认高于自动推断；临时状态必须可过期；回答可解释
边界 | 记忆只提供事实，不替代文件库、知识库、专题新闻或外网检索
```

三类数据经常被混淆，系统按下面的边界处理：

| 数据 | 内容 | 归属 |
| --- | --- | --- |
| 记忆库 | 偏好、长期约束、习惯、人物关系、当前计划、历史片段 | 本文 |
| 文件库 / 知识库 | 生成文件、上传资料、整理后的文档、文档块向量 | `file-manage` / `search-knowledge` 的 KB 部分 |
| 专题新闻 | 日报、事件簇、实体日索引 | `topic-news-report`，使用独立专题资料目录 |

## 2. 全景

```text
                         ┌──────────────── 写入 ────────────────┐
用户对话 ──► 事实型工作记忆 provisional ──► 日结整理 ──► 语义事实 proposed / confirmed（带强度）
              (事实 + 实体提及)             │           (TinyDB + SQLite 派生索引，唯一真源)
                                             ├──► 记忆片段 episode（SQLite）
                                             └──异步► 实体 / 开放关系 / 属性投影（可重建）

任务执行 ──► 默认可用复盘节点 ──► 功能经验卡 / 相似任务召回
              (项目图谱)       └─用户纠错或显式加入偏好记忆──► preference confirmed

                         ┌──────────────── 读取 ────────────────┐
memory_search(query)
  → 0-4 个子问题（domain/subcategory 只作排序提示，不作硬过滤）
  → 只召回 memory_facts
  → 事实命中后扩展实体图
  → 去重 + LLM summary/selection
  → memory block → 回答或任务包

memory_timeline(query, range?)
  → 内部规划日期范围、时间具体程度、关键词、时刻和记录类型
  → 账目 / 日程 / 饮食 / 位置 + 对话原话
  → 按时间返回记录，不做语义排序
```

关键取舍：**不把所有记忆压进一张表**。用户语义事实、项目图谱、任务包、角色工作区、执行运行态和审计归档生命周期不同，用 `scope` 显式区分归属与晋升路径（见第 9 节），`memory_domain` 只描述内容领域，不是权限模型。

## 3. 分层与载体

| 层 | 载体 | 写入者 | 读取用途 | 生命周期 |
| --- | --- | --- | --- | --- |
| 工作记忆 | `data/memory/working_memory.json` | 会话抽取器 | 临时状态、当前计划、短期追问 | 抽取后 `provisional`，日结后 `finalized` |
| 语义事实 | `data/graphbase/knowledge_base.json:memory_facts` + `data/search/chaco_search.db` | 日结、项目审核、手工编辑 | 长期偏好、约束、习惯、稳定事实 | 长期，按强度软遗忘（不删除）；SQLite 索引可重建 |
| 记忆片段 | `data/chat_history.db:memory_episodes` | 日结整理 | 历史事件、阶段性上下文 | 长期，按时间与相关度取 |
| 历史对话 | `data/chat_history.db:chat_history` | 聊天记录 | 兜底回忆、最近对话定位 | 按会话与日期 |
| 实体图谱投影 | `knowledge_base.json:entities / fact_entity_links / relationships / attributes` | 事实提交后的异步投影器 | 实体描述、一跳关系与属性扩展 | 随支持事实重建；无有效事实即删除 |
| 项目图谱 | `data/project_memory/project_memory.db` | 项目记忆服务 | 决策、做法、风险、交付找回 | 项目归档 |
| 角色经验 | `data/chaco/agent/<id>/` 的 `ROLE.md`、`PREFERENCES.md`、`WORK_LOG.jsonl` | 角色上下文服务 | 角色自己的执行经验 | 角色生命周期，**不得**进入用户记忆 |
| 运行态 / 审计 | toolkit 运行态、`turns/<turn_id>/` | 执行器、系统追加 | 恢复执行、审计 | 运行或归档策略 |

## 4. 数据模型

### 4.1 语义事实

```text
memory_id | 对外稳定标识；新建用 UUID，合并/更新保留
normalized_key | 归一化后的 subject|predicate|value，可读、用于哈希碰撞复核
content_hash | normalized_key 的 BLAKE2b-128，精确重复候选索引
slot_key / slot_hash | 可替换事实槽（角色 + 主体 + 谓词），同槽位新旧事实折叠
status | proposed / confirmed / ignored / resolved / expired
memory_role | fact / constraint / preference / routine / aversion / goal / plan / practice / followup / temporary_state / person_context / resource / entity
memory_domain | event / preference / resource；事实的一级内容域，不是权限
source_type | user_message / user_confirmed / working_memory / daily_consolidation / episode / file / manual / assistant_summary / inferred / project_review
source_ref | conversation:<id> / episode:<id> / project_node:<id> / 文件路径
evidence_text / evidence_level | 支持事实的短证据 + confirmed / stated / inferred / weak
evidence_origin | user / assistant / external / manual
entity_mentions | 与事实同时抽取的实体 `{name, description, role}`；不含业务 ID 或固定类别
entity_refs / source_episode_ids | 由提及名称生成的检索引用与来源片段，跨层合并时保留
valid_at / last_observed_at / invalid_at | 生效、最近观察、失效时间
expired_by_memory_id | 被哪条新事实替代，保留轻量替换链
strength_base / strength | 写入时的基础强度与按半衰期计算的当前强度
reinforcement_count / last_reinforced_at | 实际被回答引用时加强；重复观察也会刷新衰减锚点
pinned | 固定不衰减（默认 false）
```

### 4.2 状态机

```text
自动抽取 ──► proposed ──用户确认 / 手工编辑──► confirmed
                │                                 │
                ├── 用户忽略 ──► ignored           ├── 同槽位被新事实替代 ──► expired
                └── 计划完成 ──► resolved          └── 用户删除 / 移除节点 ──► expired
```

- 自动抽取一律写 `proposed`，**候选不得覆盖 `confirmed`**；同一事实再次出现时保持 `confirmed`，只更新观察时间。
- 手工编辑文本视为用户确认，直接写 `confirmed` 并补 `evidence_origin=manual`、`source_type=user_confirmed`。
- `resolved` 只对 `fact_type=plan` 生效；其它类型写成 `resolved` 会被折回 `proposed`，避免把一次性完成状态当长期事实。
- `ignored` / `expired` 会移出槽位索引和向量集合，检索与面板默认都不再返回（面板可显式 `include_expired`）。
- 用户语言纠错（“记错了 / 别再记 / 确实如此”）走 `fact_user_feedback`，只对近似度最高的单条事实生效；若前两名分数接近（差 <0.15）则不改动，留给管理面板消歧。
- **事实强度**：默认半衰期 60 天，`strength = strength_base × 0.5^(距上次加强天数/60)`；重复观察刷新 `last_observed_at`，实际被回答引用时调用 `reinforce_memory_facts` 提高基础强度。`pinned` 不衰减；低于 0.2 只标记 `dormant`（不注入任务包），不删除、不改状态。
- **模型冲突裁决**：日结后对每条用户原话的新事实，检索最多 4 条相似旧事实，由模型判断 `contradicts / refines / unrelated`。只有新事实证据来自用户、旧事实未 pinned、且模型判 `contradicts` 时，旧事实才置 `expired` 并写 `expired_by_memory_id`；助手推测和资料推断不能推翻旧事实。

### 4.3 实体图谱是事实的派生投影

```text
memory_fact ──► fact_entity_links ──► entity(name, description, aliases)
      │                                  │
      ├──► attribute(name, value, source_fact_id)
      └──► relationship(source, target, open_relation, source_fact_ids)
```

- 模型注册实体时只提供 `name + description`；TinyDB `doc_id` 只作内部引用，不是模型或业务生成的 ID。
- 实体解析先做名称/别名归一，再用事实描述区分同名对象；上下文不一致时宁可保留两个实体，不用单一向量阈值强行合并。
- 关系是开放短语，经过轻量别名规范化；属性是由事实直接支持的实体知识总结。两者都保存来源事实，不能脱离事实独立存活。
- 事实写入是主事务，图谱解析在后台执行；解析失败不阻塞、不回滚事实。任一事实可单独重新投影。
- `ignored / expired / resolved`、到期或强度低于休眠阈值的事实不再支持图谱。实体没有任何有效事实链接时，实体、关系和属性一并清理。

### 4.4 去重与一致性

```text
精确重复 | content_hash 缩候选 + 校验完整 normalized_key
同槽替换 | slot_hash 折叠，旧事实标 expired 并写 expired_by_memory_id
跨层合并 | working / semantic / episode 等来源按结构化事实键合并，保留 source_layers 来源列表与更权威元数据
写入并发 | 进程内 RLock 包住单条与批量 upsert；批量输入先在内存合并重复和同槽位再落盘
```

## 5. 写入链路

### 5.1 每轮会话抽取

入口：`WorkingMemoryManager`（`server/app/core_tool/core/main_manager/session_entity_extractor.py`）。

```text
触发 | 累计 4 条消息或 220 字符触发一次抽取；回答结束后另有 0.35s 防抖 flush，不在请求尾部同步等模型
输入 | 当前会话片段；用户消息为主证据，助手消息压缩到 120 字以内只作上下文
输出 | 最多 12 条独立事实，写 working_memory.json，status=provisional
```

模型只填 `domain / text / evidence / valid_at / entities`。其中每个实体只含 `name / description / role`；不再让模型先从十余种 `kind`、六种 `category` 和固定关系枚举中选择。程序侧再生成内部事实字段、来源、证据等级和索引键，减少因类型不匹配造成的语义漏抽。

硬性收窄（代码里强制，不靠提示词自觉）：

- 直接会话抽取**不能创建 `practice`**（工作经验只从项目图谱审核来）。
- `memory_domain=preference` 的候选必须 `evidence_origin ∈ {user, manual}` 且 `evidence_level ∈ {stated, confirmed}`。
- 低价值内容（“好的”“继续”“帮我看一下”“用户请求帮助”等）在归一化阶段丢弃。

### 5.2 日结整理

入口：`DailyRelationExtractor`（`server/app/core_tool/core/main_manager/daily_relation_extractor.py`）。

```text
1. 应用启动与每日刷新都会独立检查所有过去日期（<= 昨天），按“逐日处理签名”判断是否需要补做
2. 先 flush 所有待整理会话，再按日期读取 chat_history 与 provisional 工作记忆
3. 按会话分桶：抽 episode → 固化 memory_facts；事实提交后异步投影实体、开放关系和属性
4. 已处理的工作记忆标 finalized；签名只在整理成功后提交，中断后同日仍可重跑
```

- episode 字段：`topic / summary_text / tags / salience / start_record_id / end_record_id / status / source`，模型判断“不值得长期保留”时置空主题与摘要、salience 为 0。
- 日结仍使用相同的事实型契约，不再进行第二套 `kind/category` 分类；`practice` 仍只能由项目审核产生。
- 生活事件桥接：`server/app/core_tool/services/life_events/memory_bridge.py` 把每日生活结构结果映射为 `life_capture` 会话的 provisional 工作记忆，再走同一套实体/事实/episode 提升；原始事件仍留在 `data/life/events`，不复制进记忆库。

### 5.3 项目图谱 → 工作记忆

入口：`server/app/core_tool/project_memory/`。

```text
主管会话 = 项目；确认后的任务包 = 任务；执行轮次产生默认可用复盘节点
节点来源优先级 | turns/<turn_id>/node_review.json → 结构化执行报告 → work_notes.md → 轻量补抽取（失败记 supplement_failed，不阻断交付）
节点类型 | decision / effective_practice / innovation / user_preference / work_lesson / risk / followup / artifact
数量上限 | 每类最多 2 条，单轮总数最多 8 条；允许“已检查但无候选”
使用 | 未删除、未忽略的节点默认参与经验卡；用户只在发现问题时修改、忽略或删除
晋升 | “加入偏好记忆”才投影为 memory_domain=preference、status=confirmed 的语义事实
投影角色 | 用户反馈 → preference；风险 → constraint；决策/做法/创新/心得 → practice
不投影 | followup 与 artifact 只用于项目管理和成果找回
撤回 | 从工作记忆移除或删除节点时，对应事实置 expired
```

投影时谓词会拼上 `project_node:<node_id>`，避免与既有同文本事实合并、撤回时误伤。

### 5.4 人工纠正与管理

- 面板 PATCH 文本即确认；PATCH 状态可确认、忽略、完成计划。
- 对话中的明确肯定/否定走 `fact_user_feedback`，只对高相似单条生效。
- 面板没有物理删除：忽略写 `ignored`，清理写 `expired`；替换链保留可追溯性。

### 5.5 明确禁止的写入

角色工作日志、协作日志、站点访问记录、文件索引都属于操作性缓存或检索元数据，**不因被召回就写入用户语义记忆**；角色经验也不允许变成用户偏好（对应 `POL-004`、`POL-006`）。

## 6. 检索链路

入口：主管工具 `memory_search` → `KnowledgeAgent`（`server/app/core_tool/knowledge_agent/`）；`memory_timeline` 是独立时间查询。`memory_search` 不按时间过滤事实；`memory_timeline` 由内部判断时间强弱：明确时间段查全部会话，模糊时间默认当前会话。

### 6.1 意图与选层

主管在每轮开始先生成一份 `Query Profile`：原问题、意图、时间范围、实体/主题锚点、项目会话和当前用途。Scout 与完整检索复用这份对象，避免两处各自猜意图。优先级固定为：显式 hint → 当前 retrieval query 重判 → 同一 query 的 Scout Profile；没有 Scout Profile 的独立调用仍按 显式 hint → 规则 → 会话状态继承 → 模型兜底 的顺序解析（`MemoryIntentResolver`，4 类）：

| 意图 | 目标层 |
| --- | --- |
| `fact_recall` | semantic → working → episode |
| `episode_recall` | working → episode → archive → semantic |
| `state_followup` | structured → working → semantic |
| `life_data_lookup` | structured → semantic → episode → archive |

旧的 7 类意图仍可传入，会按兼容表归并：`preference_recall / relationship_lookup / general_chat → fact_recall`，`recent_recall / timeline_lookup → episode_recall`，`plan_followup → state_followup`。意图同时决定谓词过滤、时间范围（今天/昨天/上周/上个月）和是否读取日程、账目等生活结构化数据。只有规则与会话继承都没命中时才调用分类模型。

### 6.2 打分与融合

```text
候选规模 | 语义事实词项+向量候选最多 24 条，实体扩展另生成候选；再统一做时间过滤和槽位折叠
问题覆盖 | 原问题可拆为最多 3 个互补子问题；原问题与子问题分别召回后合并
统一量纲 | 每个来源先归一到 0..1；语义事实以词项/向量混合相关度为主，再加确认状态与证据等级
工作记忆 | 文本重合×0.65 + salience×0.10 + confidence×0.10 + 时效×0.10 + 有界证据加成
实体扩展 | 事实命中/实体锚点 → 实体描述、属性与一跳关系 → 邻居实体名再次查事实；图谱只生成候选，最终证据仍回到有效事实
通用加成 | 锚点命中（实体、必须词、主题）后仍封顶 1.0
融合去重 | 键 = 类型|主体|谓词|值，退化时用 类型|文本
          同键保留高分文本，元数据按 语义 > 实体图谱 > 结构化 > 片段 > 工作 > 归档 的权威序合并，并汇总 source_layers
诊断输出 | 每个来源给 best_score / runner_up_score / candidate_count / confidence，不额外泄露正文
最终去噪 | 先以相关度阈值粗排，再由 KnowledgeAgent 重排序并写资料摘要；资料块正文不携带被淘汰的原始候选
```

### 6.3 过滤

- 空文本、低信息量结果直接丢弃。
- 工作记忆中的 `temporary_state` 超过 3 天不再进入上下文。
- 归档层得分低于 0.08 丢弃，避免弱命中挤占候选。
- 过期、忽略的候选不参与召回；`proposed` 可召回但按证据等级降权，助手/外部材料产生的偏好类只能作为弱候选。
- `strength < 0.2` 的事实标记 `dormant`：完整检索仍可见，但不进入任务包轻量注入。

### 6.4 打包

`memory_packet` 固定 11 个内容分区，每区最多 4 条，另加 `query_focus`：

```text
structured_context | hard_constraints | stable_preferences | routines
current_goals | active_plans | open_loops | people_context
recent_episodes | resource_context | temporary_state
query_focus | 本次最相关的 2 条摘要
```

`memory_brief` 是给回答提示的紧凑版，合并为 6 组：结构化资料、硬约束、偏好/惯例、目标/计划、人物/片段、临时/资料上下文。

## 7. 统一 Scout 与任务执行上下文

每个主管轮次只运行一次 `context_scout.py`，用于判断“是否值得完整读取”，不把个人记忆正文直接塞入提示词：

```text
语义记忆 | 词项 Top 6 + 向量 Top 6；合并同一事实，只返回来源信号、最高/次高分、命中数和置信度
当前项目 | 只读取本项目有效 decision / risk，最多 3 条，可作为项目护栏
跨项目经验 | Scout 轻量扫描有效经验索引，不依赖工作类型关键词，达到相关度门槛时只提示卡片数量与用途域；开包后按最终 functional_scope 和成果目标扩大召回，正文只作建议
全局偏好约束 | 仅用户确认或手工录入的 confirmed preference constraint；project_review 不得自动全局化
会话续接 | 使用当前 conversation history，不再维护关键词 RecentWorkContext 副本
```

Scout 推荐个人记忆时，主管调用 `memory_search`；它只查事实和实体图，历史性的 domain/subcategory 只是排序提示。历史会话和结构化时间记录由 `memory_timeline` 按日期查询；working 不再混入事实检索。主管私用笔记在 `diary/`（全局私用目录，旧 `session_memory` 的根目录），由 `file` 工具按需读写，不再自动带入上下文；`work/` 是当前会话的主管工作目录。较早对话仍由独立压缩层按轮次折叠并保存摘要（状态为摘要 + 折叠游标），但不再自动注入，只在主管主动调用 `memory_timeline` 时作为附加资料块返回。主管最近对话和 `final_answer` 历史共用 `CHACO_HISTORY_TURNS`（默认 12）与 `CHACO_HISTORY_BUDGET_CHARS`（默认 12000）；压缩触发阈值默认比窗口多 6 轮。唤醒推送另存为内部 `wake_pushes.json`，不自动注入主管上下文。`context scout` 保留为记忆查询提醒。执行器收到的是已确认任务包约束、当前项目护栏和全局工作约束；未删除、未忽略的经验节点默认可参与经验卡召回。

## 8. 引用与可解释性

```text
候选 ≠ 引用 | search_knowledge 返回的所有结果只是候选
回答引用 | 以 final_answer 实际选中的 data_block_ids 为准，并记录实际注入执行任务/首轮规划的轻量记忆
实时 | 最终 message SSE 携带 memory_refs
历史 | 每轮 memory_refs 快照写入 chat_history.memory_refs_json；恢复或切换话题显示该话题最近一轮引用
界面 | Intact 左侧只显示本轮引用；“全部记忆”弹窗负责搜索、确认、忽略、修改；快照保证回答当时的可解释性，事实卡用一枚 chip 显示强度与有效期，证据短句和来源详情仍待补
```

## 9. 作用域与策略

作用域定义在 `server/app/core_tool/core/policy_manifest.py`，与执行点绑定，不是可被模型改写的文本。

| Scope | 载体 | 可见范围 | 晋升路径 |
| --- | --- | --- | --- |
| `user_global` | 语义事实 | 主管按检索读取 | 无 |
| `project` | 项目图谱 | 当前项目主管；其他任务只检索已保留经验 | 用户审核后投影工作记忆 |
| `task` | 稳定任务包 | 主管 + 绑定执行器 | 项目节点候选 |
| `role` | ROLE / PREFERENCES / WORK_LOG | 所属角色 | 禁止进入用户记忆 |
| `execution_run` | toolkit 运行态 | 当前执行器 | 任务结果或项目节点候选 |
| `archive` | 轮次结果 / 产物 / 历史 | 审计或显式检索 | 仅显式检索，不自动注入 |
| `collaboration` | 协作能力与结果日志 | 所属协作工作区 | 禁止 |
| `site` | 站点导航与访问记录 | 浏览器自动化 | 禁止 |
| `file_index` | 文件摘要、标签、分类 | 文件检索 | 仅用户或任务显式引用 |

策略清单（`POL-001` ~ `POL-006`）：

```text
POL-001 | 已确认任务边界不可被模型输入覆盖，续接校验 package_id + conversation_id
POL-002 | 工具与文件最小权限，运行态恢复时重新生成，不继承持久化状态
POL-003 | 项目节点进入全局偏好记忆必须经用户审核
POL-004 | 角色记忆不是用户记忆
POL-005 | 长期事实必须有证据与来源
POL-006 | 协作日志、站点记录、文件索引等操作缓存不得自动升为语义记忆
```

冲突裁决：用户新要求若改变已确认的权限、目录、材料、交付或验收边界，必须更新/新建任务包，而不是让执行器突破旧契约。

## 10. 质量与安全

```text
1. 只存核心事实，不存冗长复述和对话流水
2. 用户明确确认 > 用户直接陈述 > 上下文推断 > 不确定信息
3. 临时状态必须可过期；一次性操作请求（“帮我看一下”）不进长期事实
4. 专题新闻、文件正文、站点记录不混入普通记忆
5. 主体统一为“用户”：我 / 本人 / 昵称 / 配置别名都归一化，避免拆成多个图谱主体
6. 聊天称呼只影响表达，不作为图谱主体名
7. 助手推测、外部材料只能产生弱候选，不能自动成为确认事实
8. 测试阶段直接使用新字段，不保留旧 semantic_facts 表兼容，测试数据由使用者统一清空
```

## 11. 性能与运维

```text
预热 | 启动守护线程加载嵌入模型与 memory_facts collection；状态可从系统健康接口查看；可用 CHACO_MEMORY_VECTOR_WARMUP 关闭
遗忘 | 事实强度按读时衰减，半衰期默认 60 天（`CHACO_MEMORY_FACT_HALF_LIFE_DAYS`）；只降权不删除；进入最终回答所选上下文块时 +8% 基础强度（上限 1.0）
冲突 | 日结后最多 6 条新事实进入模型裁决（`CHACO_MEMORY_RECONCILE_MAX_FACTS`），可用 `CHACO_MEMORY_RECONCILE_ENABLED=0` 关闭
索引 | memory_facts 有进程内哈希索引、实体引用索引和文本 bigram 倒排；首次构建仍读 TinyDB 全表
批量 | 无冲突大批事实一次落盘；1000 条批量写入约 0.8s；3000 条同槽位输入在落盘前折叠为一条
查询 | 300 条合成事实平均约 14ms（优化前约 44ms）；预热后首查约 122ms；启动预热约 17–20s
```

已知瓶颈：

- `working_memory.json` 每次整文件读取后过滤，短期记忆增长会变慢。
- TinyDB 是单文件 + 进程内锁，多进程写入或数万级规模需要迁到带唯一约束的 SQLite/FTS。
- episode 与历史对话目前只取最近候选再扫描，数据大后需要 FTS 或分页候选。
- 意图规则未命中会调用模型，短问频繁兜底会增加延迟。
- 实体向量查询可能带读时写副作用，并发成本尚未压测。

## 12. 已知局限与演进方向

```text
跨进程 | 事实写入锁只覆盖当前服务进程；多进程调度需文件锁或数据库约束
检索规模 | memory_facts 数据继续增长后迁 SQLite/FTS；episode 增加分页候选
质量校准 | 语义阈值与抽取规则仍缺真实对话样本校准；现有质量报告以合成样例为主
界面 | 事实卡已显示证据等级、memory_role、强度与有效期，但 evidence_text、source_type 详情和面板统计仍待补
冲突裁决 | 只覆盖日结后的新事实，每日最多 6 条；只做“失效旧事实”不做合并，同日多条互相矛盾的候选仍可能并存
任务草稿 | 普通执行任务的多轮需求草案仍无独立缓存，只有角色创建按会话持久化
项目经验 | 跨项目召回目前靠词面重合，尚未接入向量
```

## 13. 代码与文档地图

| 关注点 | 代码 | 文档 |
| --- | --- | --- |
| 抽取、整理、存储 | `server/app/core_tool/core/main_manager/`（`session_entity_extractor.py`、`daily_relation_extractor.py`、`fact_reconciler.py`、`history_manager.py`、`memory_identity.py`、`memory_vector_warmup.py`）、`server/app/core_tool/core/tinydb_util.py` | `doc/modules/search-knowledge/` |
| 意图与检索 | `server/app/core_tool/knowledge_agent/`（`agent.py`、`intent_resolver.py`、`lightweight_context.py`、`life_data.py`） | `doc/modules/search-knowledge/` |
| 任务期注入 | `server/app/core_tool/core/task_processor.py`、`server/app/core_tool/knowledge_agent/lightweight_context.py` | `doc/modules/task-router/` |
| 项目图谱 | `server/app/core_tool/project_memory/`（`service.py`、`node_review.py`） | `doc/modules/project-memory/` |
| 作用域与策略 | `server/app/core_tool/core/policy_manifest.py` | `doc/modules/memory-scope-policy/` |
| 角色经验 | `server/app/core_tool/agent_workbench/`、`data/chaco/agent/<id>/` | `doc/modules/agent-workbench/` |
| 接口 | `server/app/views/semantic_memory.py`、`server/app/views/project_memory.py` | `doc/modules/search-knowledge/api.md` |
| 界面 | `chat/src/components/SemanticMemoryWindow.vue`、`SemanticMemoryFactCard.vue`、`chat/src/views/IntactView.vue` | `doc/modules/frontend-ui/` |
| 质量与性能脚本 | `server/scripts/test_memory_quality_report.py`、`test_memory_retrieval_perf.py`、`test_memory_fact_strength.py`、`memory_quality_cases.json` | `doc/modules/search-knowledge/design.md` |

## 14. 关键数字速查

| 项 | 值 |
| --- | --- |
| 记忆意图 | 4 类（fact / episode / state / life） |
| 事实强度半衰期 | 60 天（可配） |
| 强度沉睡阈值 | 0.2（不注入任务包） |
| 引用加强 | 每次 +8% 基础强度，上限 1.0 |
| 冲突裁决 | 每日最多 6 条新事实、4 条候选/条 |
| 工作记忆抽取触发 | 4 条消息或 220 字符 |
| 回答后防抖 | 0.35s |
| 单段候选上限 | 3 条 |
| 规划前注入 | ≤3 条偏好约束/偏好 |
| 执行前注入 | 4 偏好 + 3 经验 + 3 相关记忆 + 3 资料指针 |
| 项目经验检索 | ≤3 条（上限 5） |
| 项目节点 | 每类 ≤2，单轮 ≤8 |
| memory_packet | 11 分区，每区 ≤4 条 |
| 事实列表接口 | 默认 120 条，最大 500 |
| 临时状态过期 | 3 天（检索侧） |
| 归档层最低分 | 0.08 |
