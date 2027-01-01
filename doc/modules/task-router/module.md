# task-router 模块

## 模块摘要

```text
目标 | 作为 Chaco 主流程调度器，负责理解用户消息、澄清需求、选择资料/记忆/文件/执行模块，并汇总结果
入口 | server/app/core_tool/core/task_processor.py, server/app/prompt/supervisor_prompt_v2.py
边界 | 负责组织和交接，不承担复杂任务的具体执行
```

## 会话并发

单个后端进程内，主管按会话排队。同一会话按入队顺序执行，不同会话默认最多并行 4 个。通过 `CHACO_TASK_PROCESSOR_WORKERS=1` 可退回串行。每轮新建 TaskProcessor，按会话恢复资料块。计划唤醒和主页聊天使用同一条队列，唤醒占用执行线程但不计入用户排队容量和统计。

前端按 `conversation_id` 和 `request_id` 识别消息与停止请求。切换话题不会取消后台任务，切回时从消息缓存补拉进度。主管轮次按会话并发；同一会话内可并行调度多个 CLI，不同会话之间也可并行。一个项目目录只能被一个会话选择为 CLI 工作区，代码在设置工作区时按规范化路径拒绝重复占用。

## 核心规则

```text
电脑管家定位 | 优先处理记忆、回答、资料定位、文件管理、任务组织和结果归档
讨论阶段 | 用户在讨论需求、询问方案、确认边界时，只返回 final_answer，不调用执行型工具
执行阶段 | 用户明确说开始执行、按方案做、生成、修改、调用外部智能体后，才进入执行型工具
简单读答 | 记忆、文件检索、专题新闻、普通回答可直接执行，不强制任务包
复杂执行 | 写文件、改代码、下载/批处理、完整项目开发、外部委托必须交接已确认任务包
执行前门槛 | 目标、交付、材料/路径、关键偏好、验收和边界有会影响结果的缺口时，必须先一次问齐；禁止先做一半再确认
角色创建 | role_builder 按会话保存访谈草稿；先补齐目标、职责、交付和人设，再直接创建为 Workbench 固定角色
```

## 任务包

```text
用途 | 给执行模型看的已确认任务说明，不保存调度器内部字段
位置 | task_input.meta.confirmed_task_package；稳定目标写入 TASK.md，本轮增量与本轮护栏写入 CURRENT_TURN.md
包含 | title、user_goal、functional_scope、requirements、deliverables、success_criteria、constraints、materials
不包含 | executor、execution_plan、result_policy、队列、执行目标、系统权限、会话/线程 id
非主管入口 | Workbench 等直接执行入口未显式组包时，由后端从当前 query 生成最小包；主管调度必须显式组包，且 open_questions 非空会集中追问
生命周期 | 包不自动结束，只由用户在前端删除；包内稳定成果目标不随轮次改变，增量完善续用原包，独立成果或显著独立的专业阶段可另建包
```

## 任务包匹配与并发

```text
包语义 | 一个包围绕一个明确成果，可包含多个紧密相关、难度适中的组成产物；按复杂度、独立验收能力和拆分收益灵活决定，不按产物数量机械拆分
工作区 | 主管在每个会话的 work/ 内准备资料和保存日志，diary/ 全局私用，library/ 和 materials/ 只读。各 CLI 共用用户为本会话选择的项目目录，主管不浏览该目录。
文件入口 | Worker 面板（主系统模式）文件页支持在整个仓库内切换文件夹、显示文件图标、一键跳到「主管目录」；上传与拖拽都只写主管工作目录（materials/inbox/），不支持写任意位置；CLI 会话工作区不在仓库浏览范围内；要交给 CLI 时把路径写进 package.materials，开轮时复制进 CLI 会话工作区的包材料目录
包位置 | `<会话工作区>/.chaco/tasks/<package_id>`，所以每个 CLI 在自己的 cwd 下都能看到任务包；未设置会话工作区时拒绝派发（status=workspace_required），主管必须先追问
第一层：选包 | 主管根据「最近任务包」只读清单（package_id、标题、成果范围、参与智能体、运行状态、最近结果、最近产出）决定续包或新建；续包只回 package_id，不重写包。跨项目相似经验由记忆经验卡召回，不复用其他会话的 package_id
不做自动合并 | 主管没给 package_id 就新建包，调度层不做跨包相似度合并（避免把不同项目静默并到一个包里）
第二层：选轮次 | 包内用实体重合（文件/标识符/日期）+ 字符 2-gram + 本地 embedding 语义，挑出最相似的历史轮次作为「本轮参照轮次」
阈值 | 同一件事 ≥0.55；同包新线头 <0.30 不挂参照；语义项只在灰区或候选前 3 名计算
智能体 | 主管只能点名智能体（delegate_agent.agent，取自「可用智能体」清单，只列已启用的并带占用），不能点名会话；名字失效/未启用时回退 auto 并回执原因
包内多智能体 | 每个包按轮保存 executor_history + current_binding，同包可以换智能体或 CLI 接手；包目录共享目标与材料，CLI 原生会话仍由各自实例管理
并发 | 同一个包一次只推进一轮：后到的调用入队后**等到自己这一轮真正执行完才返回**；只有超过上限（默认 1800s）才回执 queued 并转后台。不同包可并行
队列恢复 | 应用启动钩子扫描各会话工作区的 `.chaco/tasks` 并恢复执行；首次调度也会兜底扫一次
后台完成通知 | 没有等待者完成的后台轮次写入 `queue_notice`，下一次主管轮次在包清单里显示「后台完成（待转达）」，转达一次后清除
生命周期 | active → deleting（运行中删除，本轮结束再移动）→ deleted（移入 `.chaco/tasks/.trash`，可恢复）；deleted/deleting 的包不再出现在清单里，也不能开新轮次
回收站 | `GET /agent/conversations/<cid>/task-packages-trash` 列表 + `POST .../<pid>/restore` 恢复；面板任务包区有「回收站」展开与恢复按钮
队列载荷 | 每条约 12k/块的正文随请求持久化，行内记 `payload_bytes` 便于排查；请求终态即删除载荷文件，队列量有界
```

## 调研与分工

```text
判断顺序 | 先看资料与做法是否足够，再决定要不要调研；调研本身不是交付物
0 | 资料够、做法明确 → 直接建交付包派工，不调研
1 | 交付物复杂、做法不确定（PPT/方案/研究型内容）→ delegate_agent(consult) 问一次「怎么做、怎么拆」，附上已知任务简报，建议写进 requirements
2 | 缺资料时先查知识库或用 file 读允许的目录。需要项目内文件、外部调研或专业处理时交给 CLI。
3 | 资料与做法齐了 → 按成果关联度、复杂度、独立验收能力与拆分收益决定包的粒度，按标签分给对应智能体
上限 | consult 一轮最多一次；资料包最多一个；调研不超过两轮
```

## 执行器的可见状态

```text
TASK.md | 稳定契约：目标、功能范围、要求、范围、材料、交付、验收，不随轮次重写
CURRENT_TURN.md | 本轮增量 + 最近 5 轮摘要 + 本轮参照轮次 + 资料块清单 + 进展记录路径
progress/<turn_id>.md | 执行器按协议追加的阶段进展；中断后下一轮靠它恢复
turns/<turn_id>/ | 审计：request/result/artifacts/node_review；不作为常规上下文
work_notes.md | 跨轮保留的项目节点（决策、做法、风险、交付）
```

## 执行闸门

```text
定位 | 模型输出之后、执行之前唯一的否决层；实现在 action_invariants.py
判据 | 违规后果不可逆，或用户要等/返工才拦；只是"比模型猜得准"的规则不进来
三条 | 日程写缺具体时刻 → 追问；主机找文件缺目录范围 → 追问；同轮同一动作已成功 → 收口
输出 | 只能把 tool 改成 final_answer 并给出 note/追问文案；不改写其他语义，也不清洗字段（字段由白名单负责）
记录 | 改判时写 guardrail_note（只读，模型不可写），用于观测与回归
不做 | 不做 retrieve_context→delegate_agent 这类按关键词的重新选路（2026-11-06 删除）
```

## 数据块交接

```text
统一协议 | TaskContext.consumption_mode 明确声明 none / summary / full / material
none | 模块不接收资料块；日程、角色创建、Workbench 角色管理等控制型模块使用
summary | 只用摘要做检索词扩展或关联判断；知识检索、联网搜索使用
full | 模块在当前进程直接读取正文；文件引用、最终回答和核对使用
派单 | 主管只传任务说明和明确列出的资料文件，任务包接收文件副本。会议通过 meeting 读消息或发言。
选择规则 | 只选择顶层 block，相关性排序同时参考摘要和有限正文预览，避免分块子项挤占候选窗口
审计规则 | input 表示已交付，consumed 表示模块实际采用，derived 表示输出确由这些块派生
```

## 跨轮任务续接

```text
定位 | 最近任务包清单和对话历史帮助主管判断是否续接；跨项目相似做法由记忆经验卡检索，不用短期跟进缓存代替
保存内容 | 稳定目标在 TASK.md；本轮增量、近期轮次、参照轮次与进展在 CURRENT_TURN.md / progress；执行器历史在任务包元数据
恢复方式 | 主管选择同一成果时传 package_id 与本轮 query；包内串行排队，执行器从任务包文件恢复
边界 | 用户偏好和可迁移工作经验仍由记忆库与项目图谱管理
```

## 对话上下文压缩

```text
对话 | 主管与最终表达共用 CHACO_HISTORY_TURNS 和 CHACO_HISTORY_BUDGET_CHARS，默认最近 12 轮、12000 字符，只包含用户输入和最终回答。
轮次记录 | 本轮日志置顶，结束后转为普通资料块。完整日志和过长返回保存在 work/logs/。
临时展开 | 日程简表、会议消息、角色草稿在工具返回时展开，收口或停止后清理。草稿本身由角色工具保管。
上下文 | 可用智能体和近期任务包单独展示，context scout 提供线索，日程、角色草稿与私用笔记正文按需读取。
防空转 | 只展示最近 5 个步骤，较早步骤合并计数。重复请求会被拦截，连续 3 步无进展提醒，连续 6 步无进展说明原因并收口。
停止 | 前端 POST /api/chat/stop。请求必须匹配客户端、会话和任务标识，已执行的操作保留。
时间 | 主管默认有 900 秒处理时间，等待 CLI 可单独延长，总时间不超过 4500 秒。详见 decision-spec.md。
验证 | server/scripts/test_supervisor_boundaries.py 和 test_supervisor_fs_and_turnlog.py
真实 file 场景 | server/scripts/file_scenario_suite.py：真实模型 + 真实 TaskProcessor + 真实 file 工具；输入不含工具名；每个场景独立子进程和临时 CHACO_DATA_PATH；报告在 server/scripts/generated/file_scenarios/。非 file/final_answer 工具只记录并拦截。
真实 memory 场景 | server/scripts/memory_scenario_suite.py：真实模型 + 真实 TaskProcessor + 真实 memory_search / memory_timeline；输入不含工具名；每个场景独立子进程和临时 CHACO_DATA_PATH，种子数据直接写真实语义/历史/账目/饮食存储；报告在 server/scripts/generated/memory_supervisor_scenarios/。
```

## 相关文件

```text
server/app/core_tool/core/task_processor.py | 主管循环、状态渲染、执行模块入口（不写提示词文案）
server/app/core_tool/core/action_invariants.py | 执行闸门：日程时刻、主机文件范围、重复执行；只否决与改写，不做语义重路由
server/app/core_tool/core/route_guardrails.py | 检测器库：提示词状态与闸门共用的 _looks_like_* 判断
server/app/core_tool/core/role_builder_tool.py | 角色访谈草稿、完整性校验和 Workbench 角色创建
server/app/core_tool/core/recent_work_context.py | conversation-scoped Block 状态，保存跨轮次可恢复的资料块选择
server/app/prompt/supervisor_prompt_v2.py | 工具契约唯一真源：工具表、字段白名单、静态路由提示、步骤渲染与修复提示
`doc/modules/task-router/decision-spec.md` | 主管决策规范：一轮一个决定、追问五维、调研分级、任务包与协作规约、代码校验矩阵
server/app/prompt/final_answer_prompt.py | 两段式收口的第二段：把主管完成情况摘要结合执行结果与资料池写成用户可见回复
server/app/prompt/task_prompts.py | 当前提示的稳定导出入口
server/app/core_tool/core/task_io.py | TaskIn 协议
server/app/data_context/data_manager.py | block 分块、完整父块恢复、候选列表与渲染
```

## 契约与校验

```text
提示词真源 | supervisor_prompt_v2.TOOL_CONTRACTS 同时渲染「工具表」和 task_processor 的字段白名单 MODEL_TOOL_FIELDS，改契约只改一处
字段 | 每个工具只接受契约声明的字段；tool 与 think 通用。params/executor/mode/target/execution_strategy/result_policy 一律丢弃，模型无法夹带调度内部参数
think | 一句话进度说明（≤40 字），进入 think_pool 驱动前端进度提示；被前置校验改判时会附带更正说明
前置校验 | _prepare_task_plan_for_execution(apply_guardrails=True) 在字段过滤前调用 _apply_route_guardrails_v2；缺具体时刻的日程、无目录范围的主机文件查找会被改写成 final_answer 追问
提示词语言 | 全部中文，且静态规则只写一次；每步只渲染事实（已执行步骤 + 一句下一步提示），不再追加英文规则补丁
两段式 | final_answer.content 是简要完成情况摘要；final_answer_prompt 结合执行结果、资料池与角色上下文生成完整、必要的最终回复，不新增事实、不删要点、不改变完成状态
```

## 验证记录

- `validation-2026-10-14.md`：主管资料收集、路由、执行移交、日程和记忆库的完整实测记录。
- 2026-11-05：恢复 guardrail 决策层接线，统一提示词真源；`test_task_processor_base_tools`、`test_task_processor_guardrails`、`test_supervisor_role_builder`、`test_file_manage_prompt_standardization`（已改为契约测试）等 9 个脚本通过，并用真实模型跑通「直接回答」与「缺时刻提醒被改判追问」两轮。
