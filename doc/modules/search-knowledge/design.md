# search-knowledge 设计

## 目标

```text
让系统在对话和任务执行前，稳定召回用户相关的历史信息、偏好、约束、计划和关系。
记忆结果只提供必要事实，不替代文件库、专题新闻检索或外部网络搜索。
```

## 当前结构

```text
入口层 | task_processor._search_knowledge
查询层 | KnowledgeAgent
意图层 | MemoryIntentResolver
短期层 | WorkingMemoryManager
整理层 | DailyRelationExtractor
存储层 | TinyDB graphbase + SQLite chat_history + JSON working_memory
接口层 | /api/semantic-memory/facts
```

## 写入链路

```text
1. 每轮对话结束后，WorkingMemoryManager 防抖执行一次语义候选抽取；长对话可按消息量或字符量提前分段，但关键词不再触发抽取。
2. 抽取结果写入 working_memory.json，状态为 provisional。
3. 启动与日结任务都会检查昨天及更早日期的逐日处理签名；漏跑或后来追加记录的日期自动补做，再 flush 当前会话并按日期读取聊天记录和工作记忆。
4. 日结任务生成 episode、memory_facts、entities 和 relations。
5. 已整理的工作记忆标记为 finalized。
```

## 模型抽取契约

会话抽取与日结语义固化都采用一次调用输出混合类型数组，不再让模型填写存储层的三元组和生命周期字段。

```json
{
  "kind": "constraint",
  "domain": "work",
  "content": "复杂任务开始前先确认交付物",
  "evidence": "我做复杂任务时希望先确认交付物"
}
```

```text
公共字段 | kind、content；entity 以 entity 对象代替 content
条件字段 | domain 只用于 life/work 偏好类；subject 只在主体不是用户时出现；locator 只用于 resource；evidence 为可选用户原话
禁止字段 | type、memory_role、subject/predicate/value 三元组、text、status、有效时间、置信度、来源和索引字段
省略规则 | 不输出空字符串和 null 字段
程序展开 | kind 映射为内部 type/memory_role/predicate；默认主体补为“用户”；content 映射为 text/value；来源、证据等级、状态、有效时间和实体引用由程序生成
兼容边界 | 没有 kind 的内部写入仍接受完整结构，供生活事件桥接、项目审核和导入流程使用；只要存在 kind，未声明的富字段一律忽略，避免双重分类冲突
```

支持的 `kind` 为：`entity`、`fact`、`constraint`、`preference`、`routine`、`aversion`、`goal`、`plan`、`followup`、`temporary_state`、`person_context`、`resource`、`topic`。日结固化不再生成 `entity/topic`；项目经验 `practice` 仍只能由项目图谱经用户审核后写入，不能由对话模型直接抽取。

## 查询链路

```text
1. search_knowledge 从 task_processor 接收 query、conversation_id、session_id 和 anchors。
2. MemoryIntentResolver 先用显式 hint，再用规则、会话继承和模型兜底确定 intent。
3. KnowledgeAgent 根据 intent 选择查询层。
4. 查询层返回统一结构：source_layer、item_type、text、structured_data、score。
5. KnowledgeAgent 去重、排序、分区，生成 memory_packet。
```

## 对话引用展示

```text
候选边界 | search_knowledge 返回的所有结果只是候选，不直接视为本轮引用
引用边界 | 任务模式以 final_answer 实际选中的 data_block_ids 为准；普通对话以实际送入回答提示的 memory_brief 候选为准
实时链路 | 最终 message SSE 携带 memory_refs，Intact 左侧立即刷新为本轮引用
历史链路 | 每轮 memory_refs 快照写入 chat_history；恢复或切换话题时显示该话题最近一轮引用
管理入口 | 左侧不再常驻完整事实列表；“全部记忆”弹窗负责搜索、确认、忽略与修改
刷新策略 | 引用快照保证回答当时的可解释性；面板再按事实 id 获取当前状态，读取失败时仍可显示快照

回答使用边界：`retrieved_memory_ids` 属于检索候选；任务模式记录最终选中的完整检索事实，也记录实际注入执行任务和首轮规划的轻量记忆；普通对话只记录实际进入 `memory_brief` 的语义事实。显式空数组表示本轮没有使用语义事实。

## 事实安全与核心档案

- 自动抽取统一写为 `proposed`；候选事实不得替换 `confirmed`。
- 用户确认或手工编辑都写为 `confirmed` 并可完成槽位替换；旧事实标为 `expired`，通过 `expired_by_memory_id` 保留轻量替换链。
- `evidence_origin` 仅使用 `user | assistant | external | manual`。助手或外部材料产生的偏好、约束、习惯、厌恶和人物背景只能作为弱候选。
- 同一事实重复出现时保留最早 `valid_at`，并用 `last_observed_at` 记录最近一次观察。
- 虚拟核心档案不建立第二张表：普通记忆问答按当前问题做语义相关性筛选；可执行任务固定追加一个轻量上下文，最多携带少量工作偏好、相关事实和资料指针。
- 回答完成后只调度防抖后台整理，不在请求尾部同步等待抽取模型。
```

## 事实强度与模型冲突裁决

```text
强度 | strength_base 由证据等级决定；当前强度 = base × 0.5^(距上次加强天数/60)；pinned 不衰减
加强 | 重复观察刷新 last_observed_at；实际被回答引用时 +8% 基础强度（上限 1.0）
沉睡 | strength < 0.2 标 dormant：完整检索仍可见，但不进入任务包轻量注入
冲突 | 日结后每条用户原话新事实最多比对 4 条相似旧事实；模型判 contradicts、旧事实未 pinned 才置 expired
成本 | 每日最多 6 条新事实进入裁决；CHACO_MEMORY_RECONCILE_ENABLED=0 可关闭
```

## 轻量偏好与资料关联

```text
memory_domain | life / work / resource；普通事实、计划和待办留空
life | 日常生活选择、舒适度、作息、饮食、沟通和人际习惯
work | 跨任务稳定的协作、表达、交付、验证和使用 AI 的习惯
resource | 资料标题、路径、链接、主题或来源等定位指针，不保存资料正文
resource_locator | resource 的实际定位值；任务注入只接收带此字段的新资料关联，避免旧的泛主题记忆混入
状态 | proposed=候选，confirmed=已确认，ignored=已忽略，resolved=计划已完成，expired=已过期或被替代
```

- 不再建立项目、技术栈、角色等多层全局偏好树。单项目技术选择、像素调整和当前操作步骤不是全局工作偏好。
- 每轮最多抽取 3 条候选；抽取依靠整段语义，不依靠“喜欢、以后、资料”等词命中。
- `work` 自动候选只保留有限数量；高度相似候选会折叠，超过上限时只淘汰未确认候选，不自动覆盖用户确认内容。
- TaskProcessor 在每个可执行任务包中最多注入 4 条工作偏好、3 条相关记忆和 3 条资料指针。生活偏好不会混入工作执行。
- TaskProcessor 第一次选择工具前另行注入最多 3 条“工作约束 + 工作偏好”；confirmed 约束必须遵守，proposed 会明确标成候选且不能覆盖当前请求。
- 这层任务包注入使用轻量字面索引；完整资料查询使用 SQLite FTS5 与 sqlite-vec 的本地混合检索，不依赖外部服务。
- Workbench 的 `PREFERENCES.md` 只保存该角色从任务结果得到的执行经验；全局工作偏好和资料指针按本轮任务临时读取，不回写角色文件。

## 来源与证据字段

```text
source_type | user_message/user_confirmed/working_memory/daily_consolidation/episode/file/manual/assistant_summary/inferred
source_ref | conversation:<id>|episode:<id> 或文件路径等引用
evidence_text | 支持该事实的短证据，优先来自用户原话
evidence_level | confirmed/stated/inferred/weak
```

## 证据优先级

```text
confirmed | 用户明确确认，召回时加权最高
stated | 用户直接陈述，默认可信来源
inferred | 从上下文推断，召回时轻微降权
weak | 不确定信息，召回时降权，后续应尽量让用户确认或清理
```

## 自我主体规范

```text
内部主体 | 当前使用者在 working_memory、memory_facts、entity_refs 和自我实体中统一写作“用户”
别名来源 | 默认包含“我、本人、用户、当前用户、自己”，并读取聊天设置中的称呼和自我指代别名
写入策略 | 工作记忆抽取、日结语义事实、TinyDB 入库和手工编辑 patch 都做归一化兜底
查询策略 | memory_facts 通过 content_hash 缩小精确匹配候选，并校验完整 normalized_key；文本候选使用内存 bigram 倒排索引
聊天称呼 | 设置页“如何称呼我”只影响聊天提示词，不作为图谱主体名
数据策略 | 测试阶段直接采用新字段，不再读取或迁移旧 semantic_facts 表；现有测试数据由使用者统一清空
```

## 长期事实标识与去重

```text
memory_id | 对外稳定标识；新事实使用 UUID，合并和更新时保留
normalized_key | 归一化后的 subject|predicate|value，可读且用于哈希碰撞复核
content_hash | normalized_key 的 BLAKE2b-128 摘要，用于精确重复候选索引
slot_key | memory_role、主体和谓词等组成的可替换事实槽
slot_hash | slot_key 的 BLAKE2b-128 摘要，用于同槽位新旧事实折叠
写入一致性 | 进程内 RLock 包住单条和批量 upsert；批量输入先在内存中合并重复和同槽位事实
跨层去重 | working/semantic 等来源按结构化事实键合并，保留更权威元数据和 source_layers 来源列表
```

## memory_packet 分区

```text
hard_constraints | 必须遵守的限制
stable_preferences | 长期偏好
routines | 稳定习惯
current_goals | 当前目标
active_plans | 正在推进的计划
open_loops | 未闭环事项
people_context | 人物和关系背景
recent_episodes | 近期片段
resource_context | 与资料/文件相关的记忆
temporary_state | 短期状态
query_focus | 本次最相关的召回摘要
```

## 性能风险

```text
memory_facts | 查询候选已有进程内哈希、实体引用和 bigram 倒排索引；首次建索引仍需读取 TinyDB 全表。
working_memory | 当前每次从 JSON 读取后过滤，会随短期记忆增长变慢。
episodes/archive | SQLite 只取最近候选再做相关度扫描，数据大后需要 FTS 或分页候选。
entity search | 实体向量查询可能带读时写副作用，需要评估并发写入成本。
intent resolver | 规则未命中时可能调用模型，普通短问需要避免频繁兜底。
multi-process | 事实写入锁仅覆盖当前服务进程；多进程并发写或数万级规模时应迁到带 UNIQUE 约束的 SQLite 表。
```

## 优化方向

```text
第一阶段 | 增加诊断脚本，记录合成语义事实规模下的查询耗时和召回结果。
第二阶段 | 建立质量样例，覆盖低价值请求过滤、稳定偏好保留、临时状态过期、冲突事实折叠。
第三阶段 | 收紧工作记忆抽取规则，避免一次性操作请求污染记忆。
第四阶段 | 收紧日结 fallback，避免低价值工作记忆升为长期事实。
第五阶段 | 统一 run_sync/run_text_only 的低质量过滤规则。
第六阶段 | 已增加 memory_facts 进程内索引；数据规模继续增长或启用多进程后迁到 SQLite/FTS。
第七阶段 | 固定当前使用者 canonical subject，避免“我/用户/昵称”拆成多个主体。
```

## 诊断基线

```text
脚本 | server/scripts/test_memory_retrieval_perf.py
数据 | 临时 TinyDB 文件生成合成 memory_facts，结束后删除，不写入真实 graphbase
300 条 | 新索引实现查询平均约 14ms；优化前基线约 44ms
1000 条写入 | 批量 upsert 约 0.8s；同一槽位的 3000 条输入在落盘前折叠为一个有效事实
结论 | 常用查询不再逐次全表扫描；首次索引构建和 TinyDB 单文件写入仍是主要扩展边界
```

## 质量报告

```text
脚本 | server/scripts/test_memory_quality_report.py
样例 | server/scripts/memory_quality_cases.json
输出 | server/scripts/generated/memory_quality_report/report.md 和 report.json
数据 | 合成真实风格样例，不读取真实记忆库，不写入真实 graphbase
覆盖 | 工作记忆归一化、低价值过滤、长期事实提升、语义事实查询、结果过滤、memory_packet 分区
用途 | 观察抽取了什么、升长期事实了什么、召回了什么、哪些内容被过滤
当前结果 | 低价值请求样例被拒绝；“用户请求帮助”查询不再因“用户”等泛词召回无关事实
质量门禁 | cases 文件可声明 expect；任一期望失败时脚本退出非 0
扩展方式 | 在 memory_quality_cases.json 增加 case/query，不需要改脚本
对话抽取 | --include-dialogue-extraction 会调用真实工作记忆抽取器，默认不启用，避免模型波动影响常规门禁
试跑结果 | 对话样例只抽取“项目文档精简”偏好，未保存“帮我看一下页面”一次性请求
```

## 质量约束

```text
1. 记忆只保存核心事实，不保存冗长复述。
2. 用户明确确认的信息优先级高于助手推测。
3. 临时状态必须可过期，不能长期影响回答。
4. 专题新闻知识不混入普通记忆。
5. 文件路径和资料内容优先通过 file_manage/知识库检索；只有明确可定位且具有后续复用价值的线索可写为 resource 指针，不写成个人偏好，也不复制正文。
6. “帮我看一下”“处理一下”“用户请求帮助”这类一次性操作不进入长期事实。
7. 语义事实必须尽量带 evidence_text 和 evidence_level，避免后续无法判断来源可信度。
8. 当前使用者的长期事实主体统一为“用户”，聊天称呼只作为表达设置。
```
