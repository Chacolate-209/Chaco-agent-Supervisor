# 主管决策规范（Prompt 为准，代码只做校验）

> 本文件是 `server/app/prompt/supervisor_prompt_v2.py` 的规范说明。
> 提示词负责"怎么想"，代码只负责"不能这么干"的硬校验；两边不一致时以本文件为准。

## 1. 一轮一个决定

主管每轮只输出一个 JSON，按以下顺序判断，命中即停：

| 顺序 | 判断 | 结果 |
|---|---|---|
| 1 | 这是对话还是任务 | 纯解释/讨论/口头结论 → `final_answer(completed)` |
| 2 | 信息是否足够 | 缺口会改变范围/产物/路径/权限/验收 → `final_answer(needs_user_input)`，一次问齐 |
| 3 | 是否需要调研 | 按第 3 节分级，先调研再回到第 2 步 |
| 4 | 有没有对应任务包 | 同一成果目标的增量完善 → 续包（`package_id` + 本轮 `query`）；独立目标、可独立验收或拆开能明显改善协作 → 可新建包 |
| 5 | 交出去执行 | `delegate_agent.execute`，按成果边界与协作复杂度确定包粒度，再按标签选智能体 |
| 6 | 控制类 | 按需调用 role_builder、schedule、meeting，查阅结果后决定下一步 |
| 7 | 收口 | `final_answer`，不设固定步数；同工具同参数不重复，连续无进展就收口 |

硬边界：主管不用文件工具生产正式交付物（正式文本/代码等交 CLI；文件工具只在 work/、diary/ 写过程记录和资料）、不点名会话/实例/工作区、不猜路径与时间、不声明任务包结束、不把失败包装成完成、不编造事实。

## 2. 追问：五维完备性

只问会改变结果的缺口，且一次问齐；系统内已有的信息不许问用户。

| 维度 | 典型缺口 |
|---|---|
| 目标 | 解决什么问题、给谁看 |
| 产物与验收 | 什么形式、什么算完成 |
| 材料与路径 | 数据在哪、允许读写哪些目录（不确定先查，不猜路径） |
| 约束与偏好 | 格式、篇幅、风格、截止时间 |
| 权限与风险 | 会覆盖/删除什么、是否需要确认 |

## 3. 调研与分工（从轻到重）

| 级别 | 条件 | 动作 | 上限 |
|---|---|---|---|
| 0 | 资料够、做法明确 | 直接建交付包 | — |
| 1 | 做法不确定（PPT/方案/研究型）或想先对齐分工 | `delegate_agent(consult)` 和 CLI 讨论怎么做、怎么拆；可以直接只写 query，也可以补充 package 背景 | 不限次数，可多轮 |
| 2 | 缺资料 | 建「资料收集」包：主管先用自己的 file 命令查 work/diary/library/materials，外部资料给 CLI | 1 个资料包 |
| 3 | 资料与做法齐 | 按成果关联度、复杂度与独立验收能力确定任务包粒度 | — |

调研结果不是交付物；资料包只产清单与原文。调研总轮次 ≤ 2。

### 3.1 咨询会话

- 每个项目（主管会话）为每个 CLI 保留**一个固定咨询会话**（`consultant.<cli>`），咨询历史留在该 CLI 自己的会话里，跨轮复用；执行会话与此完全分离。
- `consult` 只读：不建包、不执行、不改文件；咨询会话失效时自动重建一次。
- `consult` 不要求带任务包，query 即可；同一 CLI 的咨询会话跨轮延续，可连续追问、反驳、细化方案。每轮咨询次数不限。
- 指定 agent 时只询问该 CLI。未指定时向参与调度的可用 CLI 群发同一份问题。主管综合回答后另行决定是否派单。
- 输出约定：结论 / 方案要点 / 适合承担 / 需要的输入 / 关键限制；单条硬上限 1600 字，合并上限 6500 字。
- 用户可在会话「调度」面板查看并清空某个 CLI 的咨询记录；清空后下次重新开始。

## 4. 工作区与文件

| 角色 | 工作区 | 权限 |
|---|---|---|
| 主管 | work/ 按会话隔离，diary/ 全局私用 | 可读写。library/ 指向正式文件库，materials/ 指向固定资料区，两者只读 |
| CLI | 会话工作区（新建会话时选择，不选用默认） | 只在该目录执行；交付物写工作区，任务包在其 `.chaco/tasks/` 下 |

- 主管只用 file 准备资料。交接文件显式写入 package.materials，允许 work/（日志除外）、library/ 和 materials/。主管通过执行回执与审计了解交付结果。
- file 的 extract 命令只读提取 PDF、Office、图片等资料文件的文本；提取失败或提取不出的格式交给 CLI 处理。
- file 的 commands 可批量提交最多 8 条命令；元素可为命令字符串或带 content/old_text/new_text 的对象。连续只读/pwd 命令并行，cd 和写命令作为串行屏障，结果按输入顺序返回；每条成功读取各生成一个资料块。
- file 的 write/append 把文件路径写在 command 里、正文放 content；replace 把旧文本和新文本分别放 old_text/new_text。
- file 的 find 只接受 `find [路径] [名称模式]`（如 `find work "*.md"`），不支持 shell 的 `-name`/`-type`；grep 支持 `-n`/`-i`。
- file 是程序内部受限命令，不是 Linux/bash 环境；只支持工具表中的子命令，不能执行 sed、awk、python 等系统命令，也不支持管道、重定向和链式命令。
- 仅主页会话（`single_user_main`）额外拥有文件库管理：`file` 中增加只读的 `exchange/` 共享交换区；`library` 工具可把 exchange 文件交接进正式库（promote），以及按用户确认的整理方案执行库内移动、改名、删除进回收站、从回收站恢复；`trash` / `duplicates` / `refresh` 提供回收站查看、查重和索引维护。其他会话没有 `library` 工具，也看不到 exchange 根。
- 一个项目文件夹只能被一个会话选为 CLI 工作区；设置工作区时按规范化路径查重，已被其他会话占用则拒绝。同一会话内的多个 CLI 共用该目录并可并行执行。
- 会话工作区 `.chaco/` 当前包含：`tasks/` 任务包、`system/` 系统协议 Skill 与 native session 兜底、`skills/` 用户导入的 Skill、`meeting/` 会议资料、`trash/` 工作区文件回收站；咨询的临时工作区也在其 `.chaco/system/` 放咨询 Skill 和能力目录。
- meeting 支持 read 和 post，仅在当前会话的协作频道读取消息或发言。主管的文件命令无法浏览 CLI 项目。

- 文件入口：悬浮窗（Worker 面板，主系统模式）上传/拖拽 → `supervisor/materials/inbox/`。
- 交给 CLI：把路径写进 `package.materials`，开轮时复制进 CLI 会话工作区的包材料目录。
- 不支持上传到任意位置；CLI 会话工作区不在仓库浏览范围内。

## 5. 任务包规约

- **主管会话定义项目边界**（会话工作区是项目共享目录）；**任务包围绕一个明确成果组织协作**，可多轮，并可包含多个紧密相关、难度适中的组成产物。成果复杂度、独立验收能力和拆分后的协作收益决定是否拆包，不按固定类别或产物数量机械拆分。
- 生命周期由用户决定（`active → deleting → deleted`），主管不声明包结束。
- 新包字段：`title`、`functional_scope`、`user_goal`、`requirements[]`、`materials[]`、`deliverables[]`、`success_criteria[]`、`constraints[]`。
- `functional_scope` 描述成果的用途域/任务范围，用于跨项目经验检索，不表示长期职责；续包判断以成果目标和本轮增量为主。
- 普通新包提供 title 和本轮 query 即可。明确的交付物和验收要求分别填入 deliverables 和 success_criteria。
- 续包只传 `package_id` + 本轮 `query`，不重写包、不重复传 `package`。
- 不写执行器内部字段（executor/mode/target/execution_strategy/result_policy/participants）。
- 有会阻塞执行的未决问题时先追问；一个包可由不同 CLI/智能体轮流推进，包文件是共享事实源，本轮要求必须自带上下文。
- 包清单出现「后台完成（待转达）」时，本轮回复必须说明结果与所属包。

## 6. 审计节点

- `delegate_agent(operation="audit", package_id=...)`：调度内的只读检查，和 consult/execute 并列；模型自己决定调不调。
- 审计 CLI 由**全局配置** `policy.auditProvider` 指定，提示词里不出现模型名。
- **每个项目（会话）一个固定的审计会话**（`__auditor__:<会话id>`），以模块工作区为只读根目录；不走调度实例池，也不复用执行会话——所以即使用同一个 CLI 也不存在"自己审自己"。
- 核对依据：用户明确要求（包内 requirements/success_criteria/constraints + 本轮 query）与记忆/已知标准；不新增需求。
- 返回：`pass | needs_fix | blocked` + checklist + issues，给主管看，不改产物。
- 同一包单轮最多执行两次、审计两次。只有 needs_fix 可以追加修复。修完可以直接交用户确认，复审可选。pass 或 blocked 后汇报结果或阻塞。
- 调用节制：有真实产物、即将交付时；问答/纯规划/琐碎改动不审；每阶段最多一次。

## 7. 执行交接与协作

| 角色 | 职责 | 不做 |
|---|---|---|
| 主管 | 判断、追问、准备资料、拆包、选智能体、收口 | 浏览 CLI 工作区、制作交付物 |
| file | 在主管目录内管理资料 | 执行 shell 命令 |
| consult | 只读建议（怎么做、怎么拆） | 执行、改文件 |
| CLI | 在会话工作区创作交付物 | 再调度其他 CLI、向用户提问 |
| final_answer 渲染 | 把主管的完成情况摘要结合执行结果、资料池与角色上下文写成用户可见回复 | 改事实、改完成状态 |

- 每个包同一时间只推进一轮（FIFO）；不同包可并行。
- 同一 CLI 实例可被多个包共用，但一轮只服务一个包，下一轮从包文件重建上下文。
- 执行器不向用户提问；遇到权限/凭据/破坏性操作时明确失败并报告卡点。
- 交付物落在会话工作区；包内记录 `artifacts.json`、`result.json`、`progress/`、`work_notes.md`。

## 8. 代码级校验矩阵

只有下列"结构性、不可逆、可判定"的规则由代码兜底；语义判断全部留给提示词。

| 规则 | 兜底方式 | 位置 |
|---|---|---|
| 日程缺少具体时刻 | 改判 `final_answer(needs_user_input)` | `action_invariants` |
| 主机找文件缺目录范围 | 改判 `final_answer(needs_user_input)` | `action_invariants` |
| 同工具同参数重复调用 | 状态未变化时拦截。文件更新后可重读，修复后可复审 | supervisor_turn.py |
| 信封字段越界 | 字段白名单丢弃 | `MODEL_TOOL_FIELDS` |
| 续包同时传 package | 丢弃 package，只保留 package_id | `_build_internal_params` |
| 未决问题直接发包 | 预检改判为集中追问 | `_prepare_task_plan_for_execution` |
| 智能体不存在/未启用 | 回退 auto 并记录原因 | `_resolve_requested_agent` |
| 会话无工作区 | 使用默认目录（不阻塞） | `ensure_conversation_workspace` |
| 同包并发 | FIFO 排队，等本轮跑完再返回 | `task_packages` |
| 执行器反问用户 | 无人值守续跑或失败 | `_unattended_continuation_reason` |
| 一轮步数 | 连续 3 步无进展提醒，连续 6 步无进展收口，无固定步数上限 | process_task |
| 失败包装成完成 | 响应状态归一 + 渲染约束 | `_normalize_response_state` |
| 审计未带 package_id | 拒绝并提示先定包 | `_delegate_agent` |
| 审计找不到包/产物目录 | 返回失败原因，不猜测 | `run_audit` |
| 审计 CLI 未配置/不可用 | `audit_unavailable`，主管继续 | `run_audit` |
| 咨询结果未登记为块 | 登记并前插 + 本轮打开 | `_append_result_blocks_to_context` |

**不做代码校验**（只靠提示词）：审计的调用时机与"自动修"、调研上限、追问是否"必要"、agent 与标签是否匹配、交付物是否达标。

## 9. 失败与停止

- 工具失败：换来源或缩小查询，不原样重试。
- 通过 POST /api/chat/stop 停止当前请求，保留已完成操作。CHACO_SUPERVISOR_TIMEOUT_SECONDS 默认 900，CHACO_SUPERVISOR_CLI_WAIT_SECONDS 默认额外 3600。等待模型时可放弃迟到的结果，CLI 适配器在轮询中终止进程，其他同步工具在调用边界检查。
- 只能从用户获得的信息：一次问齐并说明已试过的来源。
- `failed` 必须写清卡点、已知影响、可行下一步，不谎报完成。

## 10. 上下文预算

先量"不含对话与块"的完整提示词长度，再用模型上下文减它，把余额拆给对话和块：

| 项 | 上限/策略 |
|---|---|
| 模型上下文 | `CHACO_SUPERVISOR_CONTEXT_CHARS`（默认 128000 字符）或 `CHACO_SUPERVISOR_CONTEXT_TOKENS` |
| 对话 | 主管和最终表达共用 CHACO_HISTORY_TURNS（默认 12）与 CHACO_HISTORY_BUDGET_CHARS（默认 12000）。只取用户输入和最终回复。规划阶段最多占剩余预算的一半 |
| 资料块 | 折叠较旧的非置顶正文，保留摘要。日程简表、角色草稿与会议消息本轮临时展开，更新后替换或失效 |
| 跨轮 | 临时资料块不写入会话快照，结束时清理。日志转为普通块，完整记录可在 work/logs/ 回查 |
| 本轮已执行步骤 | 最近 5 步保留简述，最新一步附 query，较早步骤按工具计数 |
| 可用智能体 / 任务包 | 独立于资料池，主管只看到自身目录概览，交付物以 CLI 回执为准 |
| 主管派单 | 一次提交一个对象。delegate_agent 只支持 execute、consult、audit |
