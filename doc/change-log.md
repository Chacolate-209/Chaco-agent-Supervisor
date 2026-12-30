# 修改日志

```text
日期：2026-12-27
变更：修复 final_answer 最近对话跨会话读取；明确 final_answer 为完成情况摘要、最终回复独立结合执行结果与角色上下文生成
模块：task-router, prompt
改动：
- `task_processor.py` 的 `_final_answer` 调用 `_get_history_manager_text` 时补传 `session_id=self.current_session_id or None` 与 `conversation_id=self.current_conversation_id or None`，与 `_build_recent_history_context_item` 保持一致；不再读全表 `chat_history` 最近 6 条。
- `final_answer_prompt.py` 将 `<主管草稿>` 改为 `<主管完成情况摘要>`，fallback 与规则同步：摘要只交代结论/状态，最终生成结合用户请求、可靠执行结果、资料池、任务包状态与当前会话最近对话，写成完整、必要、自然的用户回复；保留“不新增事实、不改完成状态、冲突以执行结果为准”。
- `supervisor_prompt_v2.py` 的 final_answer 工具说明改为“结束本轮并简要说明完成情况，最终回复由系统生成”，明确 content 不必复杂、不要写成成品回复。
- 测试 `server/scripts/test_final_answer_style.py` 增加回归用例，校验 final_answer 历史查询绑定当前 session/conversation、limit=6。
验证：`test_final_answer_style.py` 全部通过；相关 Python 文件 `py_compile` 通过；同步 `server/app` 到 unpacked 目录。
```

```text
日期：2026-12-27
变更：会话包匹配窗口改为最近 8 次执行，包列表仍只保留 5 个
模块：delegate-agent
改动：`agent_threads.py` 增加 `RECENT_PACKAGE_WINDOW = 8`，`RECENT_PACKAGE_LIMIT` 仍为 5。`recent_packages` 只保留最近 8 次执行内出现过的包，并按最近执行排序后截到 5 个。重复执行同一个包时，仍可让另一个包在 8 次执行窗口内保留，但不会超过 5 个包的上限。
原因：5 次执行窗口过短，遇到同一包连续执行时很快把旧包挤掉；包列表仍控制在 5 个，避免会话历史变长。
验证：`test_stable_task_packages.py` 新增 8 次窗口内重复包保留和超过窗口淘汰用例，全部通过。
```

```text
日期：2026-12-26
变更：执行器改为按需读 TASK.md，并增加跨包切换提示
模块：delegate-agent
改动：协议 Skill 升到 v11，执行器先读本轮 `CURRENT_TURN.md`；`TASK.md` 作为任务包上下文和记录，只在核对约束或接续前情时读，不再要求每轮必读。`CURRENT_TURN.md` 明确本轮为增量指令，并加“本会话刚执行过其他任务包时不要沿用那个包目标或产物”的切换提示。包选择仍使用最近 5 次执行内的 `recent_packages` 匹配。
原因：包提供可查上下文，不是硬性阅读清单；A/B/A 切换时重新进入已有会话可能带着其他包的上下文，需要明确以本轮包为准。
验证：`compileall`；`test_stable_task_packages.py`、`test_supervisor_scenarios.py`、`test_task_processor_base_tools.py` 通过。
```

```text
日期：2026-12-26
变更：CLI 会话记录最近 5 次包执行，用于派活时优先选会话
模块：delegate-agent
改动：`ConversationAgentStore` 的线程增加 `recent_packages` 和 `package_execution_seq`。每次创建任务包记录时按执行序号更新最近包列表，只保留最近 5 次执行内出现过的包且最多 5 个；重复执行同一包会刷新它的位置。可用的空闲 CLI 线程若最近执行过当前 `package_id`，`acquire_cli_thread` 会优先选它并保留其 native session；没有匹配时仍走原有空闲槽位/新实例逻辑。默认每 provider 最多 3 个会话不变。
原因：会话需要带回最近做过的包，便于跨包匹配；太久以前的包再匹配没有意义。按最近 5 次执行截断，不按自然日过期。
验证：`test_stable_task_packages.py` 新增最近 5 次执行滚动淘汰和按包历史匹配会话两个用例，全部通过。
```

```text
日期：2026-12-26
变更：新包不自动补重字段，执行器不再看审计状态
模块：delegate-agent, core
改动：`build_default_confirmed_task_package` 和 `merge_confirmed_task_package` 不再自动推断 `requirements`、`deliverables`、`success_criteria`；只有调用方明确提供的字段才写入，空包只保留 title、user_goal、本轮 query、materials 等基础信息。删除两个推断函数。提示词里的 package 示例改成只带 title。`render_task_markdown` 不再把 `package_state.audit` 写进执行器读取的 `TASK.md`，审计状态仍保存在 package 状态里供主管 roster 显示，完整审计结论仍走主管的 `delegate_audit_result` 数据块和审计记录。`test_memory_unified_flow.py` 对应断言改为“缺省不推断”；`test_stable_task_packages.py` 改为校验审计只在包状态、不在 TASK.md。
原因：包是目标和历史记录，不是执行器必须填的完整工单；审计和每轮用量是主管侧规则，执行器不能自行续包或调用审计。
验证：`compileall`；`test_stable_task_packages.py`、`test_memory_unified_flow.py`、`test_supervisor_scenarios.py`、`test_task_processor_base_tools.py` 通过。
```

```text
日期：2026-12-26
变更：会话工作区的 Chaco 管理文件统一收进 `.chaco/`
模块：delegate-agent, workspace, prompt
改动：任务包根从 `<工作区>/_tasks` 移到 `<工作区>/.chaco/tasks`；系统协议 Skill 从 `<工作区>/skills/chaco-delegation-protocol` 移到 `<工作区>/.chaco/system/skills/chaco-delegation-protocol`，能力咨询 Skill 与 `CAPABILITIES.json` 同样收进 `.chaco/system/`；原生会话兜底文件从 `.chaco_native_session.json` 移到 `.chaco/system/native_session.json`；工作区文件回收站从 `.chaco-trash` 移到 `.chaco/trash`。新增 `core/chaco_workspace.py` 统一这些路径。协议 Skill 升到 v10；提示词、删除接口、队列恢复、角色起草工具、评测桩和测试同步改路径。用户导入的 Skills 仍在 `.chaco/skills/`，会议仍在 `.chaco/meeting/`。
原因：用户要求一个会话工作区只保留一份管理目录；`.chaco` 是 Chaco 的管理目录，其余目录是用户正常文件。当前没有正式项目数据，不做旧路径兼容和迁移。
验证：`compileall`；`test_stable_task_packages.py`、`test_cli_native_session_and_history.py`、`test_delegate_consultation.py`、`test_supervisor_scenarios.py`、`test_delegate_local_selection.py` 通过。
后续：旧 `_tasks`、根 `skills`、`.chaco-trash`、`.chaco_native_session.json` 不再读写；`doc/modules/agent-workbench` 的路径说明已同步。
```

```text
日期：2026-12-26
变更：任务包目录只保留管理资料，交付物改为写会话工作区
模块：delegate-agent
改动：协议 Skill 升到 v9，明确产物写入当前会话工作区，`_tasks/<package_id>/` 只放任务包资料、材料副本和管理文件；执行器提示中的“任务产物目录”改为“任务包管理目录”。`_discover_package_artifacts` 移除，轮次结束后只扫描工作区新增文件。`StableTaskPackageStore._artifact_paths` 忽略所有 `_tasks/` 下路径，包目录文件不再登记为产物。`test_stable_task_packages` 新增包目录文件不算交付物的断言。
原因：`_tasks` 是类似 `.codex` 的任务管理目录，不是交付目录；交付物应在用户选的会话工作区正常目录里，系统只登记这些文件。
验证：`compileall`；`test_stable_task_packages.py`、`test_task_processor_base_tools.py` 通过。
后续：旧包若已有 `_tasks` 内产物记录，会保留原记录但不再新增；会议资料仍在会话工作区下的 `.chaco/meeting/`，不走任务包。
```

```text
日期：2026-12-24
变更：移除“纯对话/任务模式”双模式切换，只保留任务模式（Web、后端、Android 一起清）
模块：chat, prompt, android
改动：
- Web：`IntactView.vue` 删除灯泡模式切换按钮、`BulbOutlined`、`state.learn`、`effectiveChatMode`、`handleTaskModeToggle`、普通对话的输入占位与 Skills 弹层的 `v-if` 门控（Skills 导入常显）、`chat_mode` 请求字段、`state.learn = 1` 及项目收录 tooltip 的“普通对话记忆”文案；删除 8 秒兜底里的 HTTP 纯文本回退分支和 `recentHttpFallback` SSE 去重逻辑，保留超时错误提示。删除未被引用的 `chat/src/api/chat.js`（原带 `type`/`chat_mode` 的旧发送封装）。
- 后端：`chat_glm.py` 的 `give_chat` 不再区分 `type`，每次消息都写入 `task_processor_dispatch_queue` 并返回同形状任务响应（`task_status`/`task_error`）；删除整个 `Create_Content` 普通对话实现及仅它使用的 imports，删除无调用点的 `send_message_to_floating_window`；`views/chat.py` 的 `/api/chat/`、`/api/chat/sendMessage`、`/api/chat/decision` 不再读取/传递 `chat_mode`/`type`（旧客户端带 `chat_mode=0` 也会按任务模式处理）。
- 提示词与设置：`main_prompt.py` 删除 `BASIC_CHAT_MODE_BOUNDARY`、`get_basic_chat_prompt_text`、模块级 `basic_chat_prompt`；`chat_expression_config.py` 删除 `chat_modes.basic` 的默认值与归一化；`ChatExpressionSettings.vue` 删除“普通聊天方式”输入框和 `basicMode`（保存时删除旧 `basic`，保留主动聊天 `proactive`）；`RemoteDeviceConfigView.vue` 删除 `chat_modes.basic` 编辑器和字段，标签改为“主动聊天”。`test_final_answer_style.py` 移除 `get_basic_chat_prompt_text` 断言。
- Android（AI_Receiver）：`HomeFragment.java` 删除 `chatMode`、`modeToggleButton` 及点击监听、`updateModeButtonText`、`showModeChangedDialog`；`ChatRequest.java` 去掉 `chatMode` 字段和构造参数；`fragment_home.xml` 删除模式切换按钮，标题默认改 `tab_chat`，输入框 hint 改为任务模式文案；`strings.xml` 删除纯对话/任务模式切换与弹窗、旧 hint 相关字符串。
- 文档：同步 `doc/modules/frontend-ui/design.md`、`doc/modules/search-knowledge/design.md`、`doc/memory-system.md` 去掉普通对话分支描述；保留 `delegate_agent` 的 `peer/chat/send` 的 `chat_mode`（另一套同步/异步语义）。
验证：`server/scripts/test_final_answer_style.py` 通过；`give_chat` 用桩队列验证所有消息都提交任务队列并返回 `task_status=queued`、`content=""`，`Create_Content`/`send_message_to_floating_window` 已不存在，配置默认与现有配置的 `chat_modes` 只剩 `proactive`；`chat` 前端 `npm run build` 通过；Android `./gradlew :app:compileDebugJavaWithJavac --offline` 通过；无头 Edge 加载 `/intact` 确认输入区只剩 Skills 与发送按钮、占位为“描述要查询或执行的任务”、页面无纯对话/任务模式切换文案。
后续：`doc/modules/delegate-agent/*` 的 `chat_mode` 文档属于 `/api/agent/peer/chat/send` 同步/异步参数，未改动；若旧 Android 客户端未升级，仍可发送（后端忽略 `chatMode`，按任务模式执行），需重装才会看到去掉按钮的界面。
日期：2026-12-17
变更：新增会话级“会议群聊”功能（左侧面板第三个页签），只做只读问询，不执行任务
模块：delegate-agent, frontend-ui
改动：
- 新增 `server/app/core_tool/delegate_agent/meeting.py`：每个会话一份 `data/conversations/<cid>/meeting/active.json`（当前群聊），归档记录 `records.json`；“新会议”把当前对话归档进记录，可从记录查看并“载入到当前会议”。状态含 `invitees`、`round`、`running`、`current_speaker`、`queue`、`draft`、`messages`。运行轮次用后台线程按点选顺序逐个调用，单聊失败不阻塞后续；发完后 `running=false`。进程重启后残留的 running 会被标记中断。可选 agent 为本会话 `list_scheduled_agents` 中满足 `direct_agent_has_history` 的 CLI。`create_supervisor_draft` 读取本会话最近对话（`history_manager.get_conversation_records`）、当前会议记录与候选名单，调用 `Chat_llm_json` 返回 `title/background/agenda/invitees[{agent_slot_id,reason}]`，只保留合法槽位；草稿先保存等用户确认。
- `views/agent.py` 新增路由：`GET /api/agent/conversations/<cid>/meeting/`（会议状态+记录摘要+候选 agent 名单）、`POST .../meeting/supervisor-draft/`、`POST .../meeting/run/`（参数 topic/agent_slot_ids/use_draft）、`POST .../meeting/new/`、`GET .../meeting/records/<rid>/`、`POST .../meeting/records/<rid>/restore/`。
- 会议发言复用 `consultation._consultation_config(..., ephemeral=True)` 的只读咨询配置（codex read-only 沙箱、claude plan/restricted、DSH read-only 等），每次独立临时目录 `meeting/assets/<meeting_id>/r<round>-<idx>-<slot>-<rand>`（只作为隔离工作区，用完删除），不写任务包、不绑 native session；prompt 明确“纯问询：只输出观点，不执行任务、不改代码文件、不调用写操作工具”，并把前面发言标为【其他智能体 · 名称】仅参考。只保存最终回复；登录态错误（Not logged in 等）记为 failed。
- 前端新增 `chat/src/components/MeetingPanel.vue`：工具栏（仅问询提示/记录/新会议）；左侧可选智能体卡片（主管特殊项 + agent 列表，多选点选顺序即发言顺序，含编号；hover/focus 弹出信息框显示上次任务与最近任务包；选中主管清空其他 agent）；右侧群聊记录（用户/智能体/系统消息、待发言占位、主管草稿卡片）；底部已选顺序 chip、输入框与主按钮（让主管起草会议 / 确认并开会 / 发布话题 / 继续追问）。运行中每秒轮询 `GET meeting/`。
- `SemanticMemoryWindow.vue` 增加第三个 top-tab「会议」、`MeetingPanel` 挂载与刷新/计数联动；`IntactView.vue` 的 `.left-panel:has(.meeting-panel)` 放宽到 `clamp(420px, 46vw, 680px)`；`scheduledAgents.js` 增加会议 API。
- 验证：`npm run build` 通过并同步至 `chat/dist-electron/win-unpacked`（前端 + `server/app`）。实测：主管草稿讨论首页欢迎语返回标题/背景/议程与两个邀请对象；以两个 deepseek_harness 测试槽位依次发言，测试甲答“苹果”，测试乙准确复述“测试甲的发言是苹果”再答“香蕉”，证明顺序链和“其他智能体仅供参考”prompt 生效；均无任务包/项目工作区文件写入；新建会议归档 3 条消息进记录，记录列表/详情/恢复到当前会议成功；无头 Edge 实测会议页签、选中顺序、主管互斥选中、hover 基本信息框、主管起草草稿卡片、记录抽屉均正常。测试槽位与会议测试数据已清理。
原因：用户需要独立于调度/TUI 的会话级群聊问询面板，按顺序发言且后者能看到前者发言，主管仅辅助选人和起草，不执行任务；之前的咨询功能是按 provider 的全局咨询，不满足按会话、按已有 agent 实例和顺序链的需求。
后续：会议只支持本会话有历史的 CLI；主管选人依赖 `Chat_llm_json`，失败时返回错误而不静默；记录只在同一会话内查看/恢复，跨会话共享暂未做；若以后要给每个 agent 累积会议记忆，可把 ephemeral 改为会议专用线程。
日期：2026-12-16
变更：压缩层最近窗口对齐提示词配置，补来源标注，消除唤醒重复注入，推送记录独立并清理删除会话的笔记
模块：memory, wake, chat
改动：`RECENT_HISTORY_TURNS` 统一从 `CHACO_HISTORY_TURNS` 读取（默认 12，6–60），交互最终回答、主管提示词和压缩层 keep 共用；压缩触发默认 `keep + 6`（可用 `CHACO_CONTEXT_TRIGGER_TURNS` 覆盖，且强制高于 keep）。笔记/压缩/推送注入均加“不代表用户确认”的来源标注；`_build_supervisor_query` 不再携带主页 `memory/compressed_context/pushes/recent`，执行型唤醒只由 task_processor 自动注入这一路。新增 `wake_push_log.py`，推送写入 `data/conversations/<id>/wake_pushes.json`（最多 20 条），报告型唤醒、task_processor 和最终回答都按系统记录单独注入，不再追加到 `shared/` 的主页笔记；`append_conversation_note` 删除。清空上下文仍保留笔记和推送，`purge_conversations` 删除会话时同步删掉 `shared/<conversation_id>.md`。提示词、policy manifest 与文档同步。
原因：旧实现压缩 keep 与最近对话窗口不一致造成摘要和原文重叠；执行型唤醒的 note/摘要注入了两遍；笔记/摘要原始注入丢失“主管维护、非用户确认”的语义；系统推送混进模型笔记会被 save 覆盖；移动后的会话笔记在删除会话时没有清理。
验证：`compileall`；`test_context_compression.py`、`test_task_processor_base_tools.py`、`test_wake_chain.py`、`test_schedule_intent_and_recovery.py`、`test_schedule_manager_runtime.py`、`test_context_budget.py`、`test_memory_retrieval_split.py`、`test_memory_unified_flow.py`、`test_memory_safety_pipeline.py`、`test_memory_extraction_time.py`、`test_context_scout.py` 均通过。
后续：压缩触发高于最近窗口，窗口外到下次触发之间最多有 6 轮尚未进摘要；默认主管最近窗口由 24 改为共用默认 12，需要更长可设 `CHACO_HISTORY_TURNS`；未加 delete/rename。
```

```text
日期：2026-12-16
变更：会话笔记改为共享文件区默认文件，较早对话改由内部压缩上下文层处理，去掉笔记→事实抽取
模块：memory, wake, extraction
改动：移除 `conversation_memory.py` 的按会话 `memory.md` 与 note/note_action/memory_id 接口；`session_memory` 只保留 `read/save`，不写 `file_ref` 时读写当前会话在 `shared/<conversation_id>.md` 的默认笔记文件（懒创建），显式引用仍照抄 `shared/`；默认笔记每轮自动注入，其他共享文件只列目录。新增 `context_compression.py`：每会话内部保存压缩摘要 + `folded_upto_id`，较早对话超过 `CHACO_CONTEXT_TRIGGER_TURNS`（默认 12）时保留最近 `CHACO_CONTEXT_KEEP_TURNS`（默认 6）轮原文并合并摘要，独立注入主管/最终回答上下文，不再改写笔记文件；清空上下文清掉压缩状态但保留共享笔记；自唤醒读取主页默认笔记与压缩摘要，推送以追加行写回主页笔记；`session_entity_extractor` 不再接收或抽取会话笔记，抽取只从对话原文来；policy manifest 与流程文档同步。
原因：note 应是共享文件夹里的普通文件而非独立存储；自动压缩应是上下文层而不是模型笔记的寄生内容；长期事实抽取不应以会话笔记为候选来源。
验证：`compileall`；`test_context_compression.py`、`test_task_processor_base_tools.py`、`test_memory_retrieval_split.py`、`test_context_scout.py`、`test_memory_unified_flow.py`、`test_memory_safety_pipeline.py`、`test_wake_chain.py`、`test_schedule_intent_and_recovery.py`、`test_schedule_manager_runtime.py` 均通过。
后续：默认笔记文件按需懒创建；未加 delete/rename；旧 `data/conversations/*/memory.md` 未迁移；后台压缩失败不推进游标。
```

```text
日期：2026-12-15
变更：调度面板把任务包挂到对应 CLI 卡片下，移除独立任务包列表
模块：frontend-ui
改动：`SemanticMemoryWindow.vue` 调度 tab 中，每个 CLI 卡片改为 `scheduledAgentRows` 渲染：用任务包的 `agent_slot_id` 归属到对应 CLI 槽位，只显示一个包（优先执行中的 running/queued/starting/pending/waiting_decision，否则显示该 CLI 最近一次执行的包），卡片下方新增 `.agent-package` 小条显示包标题与状态，点击仍走 `openTaskPackage`。删除原“任务包”列表区块，保留咨询记录和“任务包回收站”入口；没有绑定/槽位已不存在的包收进可折叠的“未归属任务包（N）”，避免老包静默消失。任务包拉取上限从 30 提到 60，5 秒轮询保持不变。
原因：任务包列表无法操作、又和执行它的 CLI 分离；任务包应当实时显示在当前/上一次执行它的 CLI 下。
验证：Vite 构建通过并同步到 `chat/dist-electron/win-unpacked/resources/frontend-dist`；用无头 Edge 打开 `/intact` → 调度，注入一个绑定槽位 `cli.claude.uuitest`、状态 running 的测试任务包，卡片下正确显示“UI 测试任务包：看板 执行中”，独立任务包列表已移除；清理测试线程与测试包后调度列表和任务包列表均为空。同时把 `server/app` 同步到 `resources/server/app`。
日期：2026-12-14
变更：手动 CLI 会话改为按历史存在、交互输入后绑定原生会话、切换回来自动续接
模块：delegate-agent, frontend-ui
改动：`direct_agents.py` 新增 `is_direct_agent_slot` / `direct_agent_has_history`（有 native_session_id、消息数、turn/package/任务标题/输入之一才算存在）；`create_direct_agent` 计数前清理未输入且不在运行的旧槽位、只把有历史的会话计入 3 个上限；`finalize_user_session` 回写 `last_package_id`/`last_turn_id`/`last_turn_input`/`last_task_title`。`views/agent.py` 的 `/scheduled-agents/` 过滤掉无历史的直连会话。`interactive_terminal.py` 新增：①`_has_real_user_input` 过滤 xterm.js 对 TUI 查询（DA1/OSC/CPR）的自动回复，避免空打开就被当成输入、建包和绑定；②`_detect_native_session_id` / `_capture_native_session` 在输入后轮询并严格按 `after_mtime` 窗口（无匹配不回落旧文件）探测 claude（按工作区 slug 的项目目录）、codex（校验 rollout 的 cwd）、opencode（sqlite `session_v2` 的 directory/time_created）及其他 provider 会话目录，成功后 `update_native_session_id(source=interactive_tui)`；③`write()` 首次真实输入才建包并写 `last_package_id`；④`close()` 在杀进程前做最后一次捕获，并删除仍未输入的空直连线程。已验证 claude：打开空终端不会进调度列表；输入 `hi` 后绑定 native id；返回再点回卡片后用 `claude --resume` 恢复上下文。
原因：空打开的直接 CLI 也建线程并占 3 个名额；交互 TUI 从未回写原生会话 id，切换离开时又杀掉 PTY，回来只能起新会话；xterm 自动回复触发了输入标记导致“空会话”也被当成已用。
验证：浏览器实测 `/intact` → 调度 → 打开 claude 空终端 5 秒后列表为空、thread 无 native/package；输入 `hi` 回车后 `native_session_id=2991085d…` 且出现在列表；返回主管再点该卡片，终端显示上一轮 `hi` 与回复。清理测试线程与测试会话文件后又回到 0 条。
后续：三个上限仍是每 provider 3 个有历史的直连会话；空打开开关的临时 thread 由 `close()` 清理，异常断连遗留的旧空线程由 `create_direct_agent` 与列表过滤兜底。
```

```text
日期：2026-12-14
变更：调度区点击智能体卡片直接进入接管终端，切换后不再卡在「暂无终端输出」
模块：frontend-ui, delegate-agent
改动：`ScheduledAgentThreadPanel` 新增 `interactiveState`（`interactive_ready|interactive_attached`），`canTakeOver` 允许交互态接管；`initialize()` 在不是包记录、且 `selection.direct || freshDirect || interactiveState` 时自动置 `takeover=true`，点击卡片即挂原生 TUI，不再只在「打开 CLI」那条路径自动接管。后端 `GET /scheduled-agents/` 与 `GET /agents/<slot>/thread/` 用 `interactive_terminal_manager.state()` 校正持久化的 `interactive_*` 状态：服务器重启或终端已关闭后显示 idle，不再误报「手动接管」。
原因：从「调度」点卡片时 `selection.direct` 为 false，面板回退到空的 transcript 视图；新开一个因为走了 `openAgentThread(agent, true)` 能连，一切换又回到空记录。旧 `interactive_*` 状态在重启后残留，卡片看着是接管态但其实没有 PTY。
验证：浏览器实测 `/intact` → 调度 → 点 codex 卡片自动进入终端（显示 Codex 更新提示），再点 opencode 卡片自动切换并显示 OpenCode 横幅，再切回 codex 正常；重启后端后列表六条均为 `idle`；`npm run build` 通过并同步到 `dist-electron/win-unpacked/resources/frontend-dist`。
后续：前端只走 `vite` 开发服 5090，需要刷新页面；后端已重启在 7000。
```

```text
日期：2026-12-14
变更：时间线内新建日程，日程完成后同步时间线 planned 标记
模块：AI_Receiver, schedule, life-events
改动：手机时间线 FAB 菜单新增“新建日程”，选事项/日期/时间后调用 `/api/connect/receive_data` 创建 reminder 日程，服务端现有 `schedule_bridge` 自动生成当天 `kind=planned` 时间线节点；创建成功后跳到目标日期刷新；`ScheduleManager.mark_completed` 现在调用 `mark_planned_marker_completed`，把 planned 标记置为 filled，避免完成后 badge 残留。
原因：把日程入口和时间线合并，同时保持 schedule 为事实源、timeline 为展示与入口。
验证：Android `:app:compileDebugJavaWithJavac` 通过；`test_schedule_timeline_bridge`、`test_schedule_manager_runtime`、`test_stable_task_packages`、`test_task_processor_guardrails` 通过。
后续：agent/wake 类型日程仍不生成时间线标记；如需展示需另定规则。
```

```text
日期：2026-12-14
变更：手机聊天改为服务端会话，支持新建会话选目录与固定 client_id
模块：AI_Receiver, chat, agent
改动：手机端发送消息带 conversation_id，启动/切换会读取服务端历史，新建会话可浏览电脑端目录并设置 conversation workspace；切换/清空按钮改为服务端会话操作，停止写入和读取本地 chat_history JSON；client_id 持久化到 SharedPreferences；服务端 `/api/chat/conversations` 支持 client_type=all，清空会话不再只限主页会话，新增 `/api/agent/workspace/browse` 目录浏览；桌面会话列表也改为 all，两端共用一套会话。
原因：手机本地日志与桌面/服务端会话不是同一份数据；client_id 每次启动变化导致 SSE 缓存无法补发。
验证：Android `:app:compileDebugJavaWithJavac` 通过；服务端相关文件编译通过。
后续：日程新建入口与时间线合并尚未实现，仅完成可行性评估；旧本地日志方法仍有未挂 UI 的死代码。
```

```text
日期：2026-12-13
变更：日程通知条在深色卡片上文字看不清
模块：frontend-ui
改动：`ScheduleNoticeBar` 的卡片基础文字色从 `var(--tech-text)`（浅色主题下是 #222a2e）改为固定的 `#edf6fb`；正文再压一层 `color: #edf6fb !important` 和 `-webkit-text-fill-color: #edf6fb`，避免主题 ink 或渐变文字填充把正文染深。重新构建 `chat/dist`，并同步到 `dist-electron/win-unpacked/resources/frontend-dist`。
原因：通知卡本身是深色金属底，但文字色继承页面的深色 ink；旧包里只有正文单独设了浅色，一旦该规则失效或被覆盖，整条通知就是深字压深底。
验证：构建产物中 `.schedule-notice{…color:#edf6fb…}`、`.schedule-notice__body{color:#edf6fb!important;-webkit-text-fill-color:#edf6fb}`；解包目录的 `index.html` 已指向新的 `index-8ccf594e.css`。
后续：安装版需要重新打包才会更新；当前解包目录已同步，直接跑 `win-unpacked` 或 `npm run electron` 可见。
```

```text
日期：2026-12-04
变更：toolkit 工作目录声明与执行结果块补全
模块：agent-toolkit, prompt, task-processor
改动：`environment.py` 的环境信息明确工作目录在调度器路径下是 toolkit 专用材料区，其他执行器通过任务包副本获取文件；`base.py` 增加 toolkit 工作区归属约束；`_delegate_result_block_text` 对 executor=toolkit 的结果块追加工作目录、最近执行步骤和文件列表，仍通过 `_register_delegate_result_block` 注册为 delegate 结果块。
原因：模型能看到工作目录，但原提示没有明确“这是 toolkit 专用区”；toolkit 结果块只有摘要，缺少工作目录和执行细节。
验证：toolkit 结果块文本实测包含“工作目录/执行步骤/文件”；`test_final_answer_style`、`test_stable_task_packages`、`test_task_processor_base_tools`、`test_task_processor_guardrails`、`test_source_hub_digest` 通过。
```

```text
日期：2026-12-03
变更：最终答复补任务包状态，去掉冗余指令和表情提示
模块：prompt, task-processor
改动：`build_final_answer_input` 新增 `<任务包状态>`，由 `_render_package_roster(limit=3)` 生成，包含包 id、标题、上次摘要、执行/审计用量；删除 `<任务模式最终答复>` 重复指令；不再计算和传入 `sticker_hint`，也不再调用 `process_stickers`；资料块和执行结果仍分别走 `<本轮资料池>`、`<本轮可靠执行结果>`。
原因：最终答复阶段此前只看到工具结果摘要，没有包状态；重复指令和已隐藏的表情提示白占 token。
验证：`test_final_answer_style`、`test_stable_task_packages`、`test_task_processor_base_tools`、`test_task_processor_guardrails`、`test_source_hub_digest` 通过。
```

```text
日期：2026-12-03
变更：主管表达人设切换为查可儿，去掉硬性短句限制
模块：prompt
改动：`chat_expression_prompts.json` / 默认配置的 `base_persona.core` 改为查可儿（理性、可靠、结论先行、克制自信与傲娇、被叫小助手会纠正）；`final_answer_prompt` 的表达契约移除“1–3 句 / 最多 6 句”硬限制，改为该短则短、解释原理可成段；mood 四档 12 个状态的提示词名称与基调同步为查可儿；主管决策提示词开头改为“你是查可儿，Chaco 主管”；测试断言同步。
原因：接入新人设，同时避免短句契约压掉解释和判断。
验证：`test_final_answer_style`、`test_stable_task_packages`、`test_task_processor_base_tools`、`test_task_processor_guardrails`、`test_source_hub_digest` 通过。
```

```text
日期：2026-12-03
变更：精简主管包 roster，扩大窗口到 12 个包
模块：task-processor, task-packages
改动：包 roster 每行只保留 `package_id｜标题｜上次摘要｜执行/审计用量`；删除 functional_scope、产物文件名、参与智能体、固定 runtime_status、轮数；last_turn_result 状态合入摘要（failed→“失败：”，interrupted→“中断：”）；runtime_status 只在 running/starting/queued 时追加“运行中/排队”；窗口 5→12；`list_task_packages` 在没有 index 时扫描 `_tasks` 目录，TUI 占位包也能出现在包列表和主管 roster。
原因：主管窗口太小、单行字段太多；runtime_status 多为 idle，固定显示浪费 token。
验证：draft/完成后 roster 输出 `pkg｜标题｜上次：摘要｜执行 0/2｜审计 0/2`；`test_stable_task_packages`、`test_task_processor_base_tools`、`test_task_processor_guardrails`、`test_source_hub_digest` 通过。
```

```text
日期：2026-12-03
变更：用户 TUI 会话首次输入建占位包，结束时补上次执行摘要
模块：delegate-agent, task-packages, frontend-ui
改动：`task_packages.create_draft_package` 新增空包（draft=true、origin=user_direct、无 turn）；`direct_agents` 在用户 `.u*` 会话第一次写入时，如果会话没有任何包则建占位包，已有包则沿用当前包；TUI 退出时读取原生历史和工作区改动，追加一条 completed turn，`last_turn_result.summary` 写入摘要，`draft=false`，标题从首条用户内容生成；包卡片和主管包 roster 都显示上次执行摘要（截断）；未引入新状态枚举，仍用 lifecycle_status / runtime_status / turn.status。
原因：用户新建 CLI 会话在没有当前包时是临时会话；占位包让这段操作从一开始就有归属，结束后再补全，不需要事后补包。
验证：draft 创建/结束补 turn/标题/摘要实测通过；`test_stable_task_packages`、`test_task_processor_base_tools`、`test_task_processor_guardrails`、`test_source_hub_digest` 通过。
后续：摘要目前是原生历史文本抽取，不是额外模型总结；需要更精炼可再加一步 LLM。
```

```text
日期：2026-12-02
变更：把用户 TUI 会话内容同步给主管
模块：delegate-agent, task-processor
改动：AgentThread 增加 `session_digest`；终端退出刷新线程时从原生历史生成最近 6 条、900 字内的摘要并写回；主管每轮 prompt 增加“用户自开 CLI 会话”段（最多 2 个会话），让主管知道这些会话此前做了什么；项目收录关闭时不再创建 `work_notes.md` / `node_review.json`；调度池优先复用空闲 `.u*` 会话并保留 native_session_id。
原因：补包不是会话注册机制；用户 TUI 会话本身已经是 AgentThread，但主管缺少其历史背景。
验证：摘要生成/展示测试通过；`.u*` 会话复用保留 native session；`test_stable_task_packages`、`test_task_processor_base_tools`、`test_task_processor_guardrails`、`test_source_hub_digest` 通过。
后续：TUI 未关闭时摘要不会实时刷新，需切回/关闭终端触发线程刷新；如需实时可加定期 native sync。
```

```text
日期：2026-12-02
变更：明确补包与会话复用的边界；优先复用用户 TUI 会话
模块：delegate-agent, task-packages
改动：用户新建 Agent 时已写入 `AgentThread`（会话注册、工作区绑定、首次输入后回填 native_session_id），主管可直接复用，不再需要“补包”才能使用；`acquire_cli_thread` 在未满 3 个时也优先复用空闲的 `.u*` 用户会话，并保留其 native_session_id；达到 3 个时直接复用其中一个，不需要删除；TUI 打开中的 `interactive_*` 会话仍不会被调度池抢占；关闭项目收录时不再创建 `work_notes.md` / `node_review.json`。
原因：补包是项目图谱/记忆归属，不是会话可用性的前提；用户会话本身已经是注册实体，调度池应直接复用。
验证：`.u*` 会话在 idle 时被 acquire 选中且 native session 保留；`test_stable_task_packages`、`test_task_processor_base_tools`、`test_task_processor_guardrails`、`test_source_hub_digest` 通过。
后续：TUI 历史若要进入项目图谱，可另做“读取原生历史后归档”，与调度复用无关。
```

```text
日期：2026-12-02
变更：用户 Agent 改为前台 TUI；移除后台直跑/补包；保护 TUI 会话不被调度抢占
模块：delegate-agent, task-packages
改动：`direct_agents` 只保留“新建/列出”，删除后台 DirectRun、自动补包和 `/direct-agents/.../turns`、`/direct-runs/...` 接口；TUI 运行中的线程状态为 `interactive_*`，调度池和 `reserve_cli_thread` 都跳过这些会话；用户创建的 `.u*` 会话被调度复用时保留 `native_session_id`，主管继续同一会话，不再按包隔离清空；同一 provider 每会话最多 3 个用户会话；协议 Skill 从 5605 字缩到 2758 字，移除已删除的 `usage.json` 说明。
原因：TUI 前台不需要后台直跑，补包若自动改动旧包会干扰主管调度；TUI 打开时被调度池当空闲抢走会破坏用户会话。
验证：用户 `.u*` 会话被 acquire 复用时 native session 保留；interactive 状态被排除；`test_stable_task_packages`、`test_task_processor_base_tools`、`test_task_processor_guardrails`、`test_source_hub_digest` 通过。
后续：第 4 个同 provider 会话会被拒绝，但前端还没有删除旧会话入口，需要补一个。
```

```text
日期：2026-12-01
变更：Worker 任务派发从“主系统推”改为“Worker 外连拉取”
模块：delegate-agent, chaco_worker
改动：主系统新增本地 worker job 队列（`data/worker_jobs/<child>/<job>/`，含 manifest、签名、输入、结果、产物）；`submit_child_job` 改为入队，sync 模式轮询本地结果；新增 Worker 拉取接口 `POST .../jobs/claim`、输入下载、`POST .../jobs/<id>/result`、`release`；`get_child_job` / `download_child_job_output` 改为读本地队列与产物，不再回连 Worker。Worker 在心跳启动后新增 pull 循环：空闲时 claim，下载输入并校验 size/sha，回灌本地 `/v2/jobs` 执行，再轮询本地结果并把签名结果与 artifacts 回传主系统；已有 run 的重复 claim 直接续看，不重复执行；失败/忙时 release 回队列。旧 `POST /v2/jobs` 推送接口保留，兼容局域网与未升级 Worker。worker README 更新为“外连拉取、无需公网 IP/入站端口”。
原因：主系统主动调 `child_base_url/v2/jobs` 要求 Worker 地址可达，跨 NAT/CGNAT 无法使用；外连拉取后设备只要能出网即可。
验证：新增 `test_worker_pull_jobs.py`（入队、claim、租约防重复、输入镜像、结果签名与产物 hash、下载）通过；source hub digest、supervisor scenarios、context budget 通过。
后续：尚未用真实 Worker + 主系统做端到端联调；旧推送接口暂时保留，后续可加“仅拉取”开关；产物目前整文件回传，后续可改分片/断点续传。
```

```

```text
日期：2026-12-01
变更：专题新闻页宽屏/窗口自适配；大模型主题过滤具身智能等跑题内容
模块：frontend-ui, source-hub/topic-news
改动：页面主体最大宽度 1500px 并居中；新建抽屉宽度改为 `clamp(360px, 38vw, 560px)`、最大 92vw；推荐服务按主题 `excluded_terms` 过滤标题+摘要（大小写不敏感）；“大模型前沿”画像移除单独 `Meta`/`AI 行业`/`人工智能行业` 等过宽关键词，加入具身智能、机器人、物理AI、智能眼镜、VR头显、智能驾驶、自动驾驶、智能终端、儿童手表排除词，最低相关度提到 0.18。
原因：宽屏下内容/抽屉拉伸过度；大模型主题被机器人/物理AI/自动驾驶稿件污染，标题或正文只要沾“AI”就通过。
验证：`/topic-news` 推荐接口前几条不再出现具身智能/物理AI/自动驾驶稿件；页面在 1264 宽窗口正常，抽屉宽度随窗口变化。
```

```text
日期：2026-12-01
变更：推荐与采集合并；新增信源管理页；修复一句话描述输入框
模块：frontend-ui, source-hub/topic-news
改动：移除“采集”一级 tab，把采集状态和“开始采集”按钮放进推荐页顶部采集条（显示上次状态/文章/事件，采集中禁用并提示）；新增“信源”一级页，支持勾选来源包、添加 RSS 自定义源、保存信源；编辑主题仍用原三步抽屉；一句话描述 textarea 改为 100% 宽、可纵向拉伸。
原因：推荐和采集本质是同一工作流；采集入口不直观；新增来源缺少独立页面。
验证：浏览器顶部只剩 推荐/研究/信源；推荐页显示采集条；信源页可勾选来源并在顶部添加 RSS；新建抽屉描述框已占满宽度。
```

```text
日期：2026-12-01
变更：新建专题改为单页简化流程，支持直接添加 RSS 信源
模块：frontend-ui, source-hub/topic-news
改动：新建主题不再使用三步页签，改为单页：一句话描述+生成、专题名称、信源卡片多选、名称/RSS 添加行；全局关注/中英/说明收进“高级设置”折叠；编辑已有主题仍保留三步页签；新增的自定义 RSS 写入 `custom_source_packs` 并自动勾选；修复来源包名称、折叠标题、状态文字在浅色抽屉里的白字问题，标签改为深色。
原因：原新建页字段过多、信源只能手写 JSON，不适合普通使用。
验证：浏览器打开新建主题，单页显示描述/生成、名称、信源卡片、RSS 添加行和折叠高级设置；标签与来源包文字均为深色可读。
后续：添加行目前接受 RSS/feed URL，普通网页链接还需做 RSS 发现。
```

```text
日期：2026-12-01
变更：新建主题抽屉改为银白配色
模块：frontend-ui
改动：`TopicNewsView` 的新建/配置抽屉底色改浅、边框金色、标题和标签用深色；输入框白底深字；关注配置/全局关注/中英/信源包卡片改半透明白底；选中面包片用蓝色强调；底部操作栏同步浅色。
原因：原抽屉是深海军蓝，与银白主题和左侧布局不一致。
验证：浏览器打开新建主题抽屉，面板、输入框、步骤页签、底部按钮均为浅色可读配色。
```

```text
日期：2026-12-01
变更：专题新闻页增加统一页头
模块：frontend-ui
改动：`TopicNewsView` 顶部增加与其他信源页一致的页头：返回入口、专题新闻标识、当前主题名；页头横跨左右两栏，主题栏从页头下方开始。
原因：重做左右布局后缺少统一导航头。
验证：浏览器 `/source-hub/topic-news` 页头横跨全宽，返回按钮、标题、当前主题正常显示。
```

```text
日期：2026-12-01
变更：信源新闻页改为左侧主题、右侧内容；删除日报，研究改为数据图表
模块：frontend-ui, source-hub/topic-news
改动：`TopicNewsView` 使用左侧主题栏（大卡片）+ 右侧内容区；移除“日报”tab、日报页和模型日报开关；研究页改为数据面板（文章/事件/实体统计 + 每日文章折线 + 来源分布条形 + 高频实体）；统计在当天无导出时自动回退到该主题最新导出，并返回 `data_date` 展示数据日期；研究统计/图表面板改用银白主题。
原因：四个 tab 并排、主题在顶部小胶囊不符合使用；日报已被信源周报取代；研究更适合看数据分布。
验证：浏览器 `/source-hub/topic-news` 左右布局正常，研究页显示 74 篇文章、72 事件、53 实体及两张图；`TopicNewsView.vue` SFC 编译通过。
后续：主题不一致源于 `min_relevance` 默认仅 0.05~0.10，建议提高到 0.2~0.3 或加严格模式。
```

```text
日期：2026-12-01
变更：技能库改为文件夹视图，不做文件分析
模块：frontend-ui, file-manage
改动：仓库「技能库」范围直接读取 `data/chaco/skills/` 的技能包目录，只展示文件夹（名称/说明/路径/数量），不再走文件列表和内容摘要；`skills/` 从普通文件扫描中排除，避免生成文件分析；技能库工具栏只保留刷新，导入仍按整包复制到 `<会话工作区>/.chaco/skills`；左侧统计在技能库下显示“技能包”数量。
原因：技能包是目录结构（SKILL.md + 脚本/资源），逐文件展示和分析没有意义。
验证：浏览器技能库显示 pdf、autoreview 两个文件夹卡片；仓库普通文件数不含 skills；`WorkspaceView.vue` SFC 编译通过。
```

```text
日期：2026-12-01
变更：调度面板精简；仓库恢复技能库并统一导入到会话工作区
模块：frontend-ui, skills
改动：调度面板隐藏“会话工作区”路径行，移除新建行的“新建”字样；仓库新增“技能库”范围（`data/chaco/skills/`），技能目录从 `temp/skills` 迁回；`list_warehouse_skill_packages` 扫描 `skills/` 并兼容旧 `source_hub/skills`；聊天技能选择改为从技能库导入到 `<会话工作区>/.chaco/skills`，仓库是源、工作区是副本，不再有独立会话技能库。
原因：会话工作区路径不需要在调度面板展示；技能需要一个仓库来源，导入只是复制给工作区使用。
验证：仓库“技能库”范围 40 个文件；catalog 返回 2 个技能；导入接口把 `skills/skills-anthropics-skills-pdf` 复制到 `data/workspaces/single_user_main/.chaco/skills` 成功。
```

```text
日期：2026-12-01
变更：修复调度面板通知颜色和重复弹出
模块：frontend-ui
改动：Ant message 被 teleport 到 body，原有 `#app` 作用域覆盖未命中；在 `silver-command.less` 增加全局 `.ant-message-notice-content` 银白样式（深色文字/白底）。新建 Agent 对话的 API 请求加 `suppressErrorToast`，由组件统一弹一次，避免 axios 拦截器与 catch 各弹一次；布局上把“新建/provider/+ Agent 对话”从 tab 行移到独立一行。
原因：浅色 toast 继承深色主题文字导致看不清；400 响应被拦截器和局部 catch 重复提示。
验证：浏览器实测 toast 文字 `rgb(34,42,46)`、背景 `rgb(255,255,255)`，DOM 只有一条 notice；第 4 个同 provider 会话被 3 个上限拦截。
```

```text
日期：2026-12-01
变更：CLI 运行转录统一，修复分块 JSON 和原始 JSON 回退
模块：delegate-agent, frontend-ui
改动：`cli_events.sink` 增加按 channel 的按行缓冲，JSON 行完整后再写入事件，避免半截 JSON；`formatCliTerminalText` 在 `protocolEvent` 模式下不再回退原始 JSON，未知 envelope 直接隐藏；补充 OpenCode `tool_use`/`error` 的可读提取；主管派活和用户直开共用 `ScheduledAgentThreadPanel` + `CliTerminalTranscript`，运行中转录、完成后 `v-else` 切原生 TUI。
原因：之前 stdout 分块导致事件是半截 JSON，formatter 对未知结构又回退原始 JSON，看起来就是整段 JSON。
验证：Claude/Codex/OpenCode 样例输出可读文本，未知结构返回空；`test_stable_task_packages`、`test_task_processor_base_tools`、`test_task_processor_guardrails`、`test_source_hub_digest` 通过。
```

```text
日期：2026-12-01
变更：运行中的 CLI 显示实时转录，完成后切回原生 TUI
模块：frontend-ui, delegate-agent
改动：`ScheduledAgentThreadPanel` 在 CLI 运行中改为渲染 `CliTerminalTranscript`（复用 `cli_events` 事件流和现有 `formatCliTerminalText`），支持 Claude/Codex/OpenCode；不支持的 provider 显示“系统暂不支持此cli输出解析”；运行结束后用 `v-else` 卸载转录并挂载 `NativeCliTerminal`，两者不同时存在，不会抢 PTY；direct run 启动时写 `cli_run_event_store`、更新 thread 的 `cli_run_id`，并记录 final/error 生命周期事件。
原因：用户直开/主管派活的运行中看不到输出；原生 TUI 无法直接接后台进程，只读转录窗口更稳。
验证：direct 失败直跑能写出 status/error 事件并回落到 idle；`test_stable_task_packages`、`test_task_processor_base_tools`、`test_task_processor_guardrails`、`test_source_hub_digest` 通过；`ScheduledAgentThreadPanel.vue` SFC 编译通过。
```

```text
日期：2026-12-01
变更：调度面板支持用户新建 Agent 对话并直跑；精简任务包记录
模块：delegate-agent, task-packages, frontend-ui
改动：新增 `direct_agents`：调度面板可新建 `cli.<provider>.u*` 线程、发送输入，线程状态 running/idle 与主管派活一致，运行中 TUI 只读、完成后可 attach 原生会话；DirectRun 存在会话工作区 `.chaco/direct_runs/<run_id>.json`，只记 prompt/result/files；完成后用 `package_matcher` 自动并入相似旧包，否则补建轻量包（origin=user_direct、retro=true）；任务包删除 `artifacts.json`（产物并入 `result.json.files`）、`context_usage.json`（无下游消费者）和 `policy_manifest`（任务包侧无读取方），审计优先读 result.json 并兼容旧 artifacts；`progress.md`、`work_notes.md`、`node_review.json`、`context_manifest.json` 保留。
原因：用户直开 CLI 不应强制先建包；旧记录中 artifacts/context_usage/policy_manifest 属于重复或无人读取，占空间和输出 token。
验证：`test_stable_task_packages`、`test_task_processor_base_tools`、`test_task_processor_guardrails`、`test_source_hub_digest` 通过；`SemanticMemoryWindow.vue` SFC 编译通过；direct agent 创建/失败直跑/状态回落实测通过。
后续：运行中暂不直播 CLI 输出（与主管派活一致）；补包目前用确定性匹配，不是 LLM 判断。
```

```text
日期：2026-12-01
变更：Skills 改为会话级导入，随单条消息一次性交给 CLI
模块：skills, chat, delegate-agent, frontend-ui
改动：新增 `conversation_skills`（存放 `<会话工作区>/.chaco/skills/<name>/`，manifest 记录导入与交付）；`/workspace/skills/import` 支持 conversation 目标，`GET /workspace/skills/conversation/<cid>` 列出会话 skills；聊天请求新增 `skills`、`skill_note`、`skill_target`，经任务队列透传到 TaskProcessor；仅在本次 execute 派活时向 CLI prompt 追加“用户传来的 skills：...，位置在...，使用它辅助任务。任务说明：...”，无说明时默认只读，使用后清空；前端技能选择改为“导入到本会话”，增加目标 CLI 和任务说明输入，发送后清空；移除仓库“技能导入”入口、temp skills scope、`temp/skills` 与 `.imported_skills.json`。
原因：旧技能入口只复制文件、没有消费方；改为会话工作区内 `.chaco/skills`，用户显式随消息传给 CLI，避免自动匹配和重复注入。
验证：`conversation_skills` 导入/列举/prompt/交付记录实测通过；`test_task_processor_base_tools`、`test_task_processor_guardrails`、`test_source_hub_digest` 通过；IntactView、WorkspaceView SFC 编译通过。
后续：并行 batch 派单暂不注入 skills（只处理单次 execute）。
```

```text
日期：2026-12-01
变更：仓库暂存区改为按功能列出的入口
模块：frontend-ui, file-manage
改动：去掉“临时区”包装入口，改为「交换区 / Worker 收件 / 手机上传 / 技能导入 / 其他暂存」五个功能范围；后端新增 `worker_uploads`、`mobile_uploads`、`skills`、`temp_root` scope（skills 同时覆盖 temp/skills 与 temp/intact_skills，temp_root 仅显示 temp 根目录直接文件）；`temp` scope 仍保留给手机端等旧调用，但界面不再使用；交换区与临时区互斥逻辑保留。旧 `temp/deliveries`、`temp/source_hub` 未列入入口（前者为历史交付、当前无代码写入，后者已废弃）。
原因：临时区是包含 exchange/worker_uploads/mobile_uploads/skills 的“大包装”，两个入口重叠；按功能列出更直观。
验证：`_list_workspace_files` 实测 exchange 2、worker_uploads 0、mobile_uploads 0、skills 40、temp_root 0；`WorkspaceView.vue` SFC 编译通过。
```

```text
日期：2026-12-01
变更：仓库范围收敛（临时区排除交换区、信源周报并入知识周报、笔记改名）
模块：frontend-ui, file-manage, source-hub
改动：后端新增 `weekly_reports` scope，`library` 不再包含 `weekly_reports/`；`temp` scope 排除 `temp/exchange/`，与交换区互斥；信源周报 digest 默认落盘改到 `data/chaco/weekly_reports/source_hub/<ISO周>/<channel>.md`（含 `.json` 清单），归档 manifest 同步到该目录；前端左侧范围改为「全部资料 / 正式资料 / 人工笔记 / 知识周报 / 交换区 / 临时区」，去掉「信源入库」，交换区与临时区互斥；笔记描述改为 FloatMD/Markdown 人工笔记；补充 weekly_reports 的目录定位与推荐文案；README、file-manage 设计文档同步。
原因：临时区包含交换区造成两个入口重叠；信源入库已是周报 digest、且信源侧已有推送审核，仓库再留独立分类冗余；笔记定位不清晰。
验证：`_list_workspace_files` 实测 temp 139 条不含 exchange、exchange 2 条、weekly_reports 0、library 33；source hub digest 测试通过；`WorkspaceView.vue` SFC 编译通过。
后续：全量测试中提示词长度、progress 文件结构、块选择相关用例仍有失败，属其它模块近期改动，本轮未处理。
```

```text
日期：2026-12-01
变更：新增 dsh-haoduoyu（好多鱼）分角色记忆插件，替代 dsh-factbook
模块：plugin/dsh-haoduoyu
改动：角色全局、会话只绑定默认角色；每个角色独立 persona/recent/preferences/todos JSON，记忆按轮注入，角色切换时保留旧记忆并注入“角色已改变”边界；统一记录工具 haoduoyu_remember 选择分类；近期/偏好 30 条或 6000 字压缩较早 15 条，待办完成 30 天归档。项目图谱改为“项目 → 事件 → 经验”：开关开启后代码自动创建事件并记录过程，注入规则/事件 ID/经验文件路径；模型只在有经验时写 JSONL，轮末代码自动挂到事件下。事件/经验带角色署名。新增好多鱼角色页、会话头角色切换/图谱开关、实时角色记忆浮窗。
原因：事实簿的事实抽取与三档模式不适合分角色记忆；角色和记忆必须独立于会话，项目经验需要可追溯到具体角色和事件。
验证：3 项核心单测通过（角色隔离/会话选择、压缩阈值、事件→经验自动入图）；源码语法检查通过。
后续：经验摘要目前为确定性拼接压缩，可再接入模型摘要；主页侧栏受 DSH single 槽位限制，当前用会话头角色选择 + 侧栏入口。
```

```text
日期：2026-11-29
变更：唤醒收敛成一种用户可见类型，删除 wake_parent_run_id
模块：schedule, prompt, mobile
改动：删除 `wake_parent_run_id`（schedule_manager 的规范化/构建/add，调度器 `_dispatch_next_wake` 的参数与写入），链条只保留 `wake_chain_id + wake_depth`；新增 `_resolve_wake_mode`：存储的 `report` 仍然生效，否则目标文本里出现“只看 / 只汇报 / 只检查 / 不要动手 / 别执行”等明确措辞时自动走 report（省掉主管），其余一律 execute；`_dispatch_next_wake` 现在把本次解析出的 mode 传给下一次唤醒；主管提示词移除 `wake_mode` 参数，`schedule` 变为 `(query, kind?)`，并说明“只想看看就把‘只看’写进目标”；`/connect/schedules/overview` 不再返回 `wake_mode`，手机日程行的徽标从“计划唤醒 · 汇报/执行”改为“计划唤醒”。
原因：用户侧只需要“计划唤醒”一种东西，到点由主管自己决定是看看还是动手；“汇报/执行”是实现细节，不该出现在工具参数和界面上。`wake_parent_run_id` 从来没有任何读取方（和 wake_allow 一样只写不读），留着只会制造“派生”这种多余概念。
验证：`test_wake_chain` 新增 `test_report_mode_inferred_from_goal`（目标写“只看”时不调用主管、只推送），连同 `test_conversation_memory_compression`、`test_schedule_manager_runtime`、`test_schedule_intent_and_recovery` 全部通过；overview 返回字段中已无 `wake_mode`；全仓无 `wake_parent_run_id` 引用；`./gradlew :app:assembleDebug --offline --no-daemon` 通过。
后续：`wake_mode` 字段仍保留在存储与内部映射里（`script_util` / `schedule_tool` / `schedule_service` 仍可传），只服务内部调用与旧记录；界面与提示词不再暴露。
```

```text
日期：2026-11-29
变更：删除唤醒的「授权边界」概念（wake_allow）
模块：schedule, memory
改动：唤醒记录上的 `wake_allow` 字段连同 `_normalize_schedule` 的读取、`_build_schedule`/`add` 的参数、链条继承、`schedule_context._envelope().allow` 一并删除；`_WAKE_ENVELOPE_NOTE` 从「允许哪些动作」的授权说明改成只声明唯一目标（「这次唤醒的目标（唯一）：…」），不再给主管列禁止项；`_build_supervisor_query` 不再拼 allow；`/connect/schedules/overview` 的 `wake_allowed` 改名为 `is_wake`（按 kind/action 判断，手机端同步）。
原因：该字段从来没有被任何创建入口赋值，链条又只继承空列表，所以每次唤醒的边界恒为默认值；而且它只是提示词里的一段文字，不是工具级约束。下一级主管本身有完整规则，不需要在这层再做权限声明，留着只会让模型以为有额外授权信息。
验证：`test_wake_chain`、`test_conversation_memory_compression`、`test_schedule_manager_runtime`、`test_schedule_intent_and_recovery`、`test_schedule_timeline_bridge` 通过；全仓（含 Vue、Java）已无 `wake_allow`/`wake_allowed` 引用；`./gradlew :app:assembleDebug --offline --no-daemon` 通过。
后续：历史 schedule 记录里可能还留着 `wake_allow` 这个死键，读取时会被忽略，不影响运行；`wake_mode`、`wake_why`、`wake_depth` 保留（用于链条与界面展示）。
```

```text
日期：2026-11-27
变更：手机端工作台支持新建会话
模块：mobile, agent-workbench
改动：会话选择弹窗加「新建会话」；手机按桌面的同一约定生成 `manual:<agent_id>:<yyyyMMddHHmmss>` 的 conversation_id 和「任务会话 HHMM」标题，先在本地作为待创建会话显示（选择器里标「（未发送）」），首次发消息时由服务端 `_ensure_role_conversation` 落库；发送成功后重拉会话列表，若服务端已出现该会话则清掉本地占位；空态提示改为「新会话：发第一条消息后创建」。未加删除入口（按要求只做新建）。
原因：手机端只能切已有会话，出门时想开一个干净的任务会话必须先回桌面。
验证：`./gradlew :app:assembleDebug --offline` 通过；新建会话的 id 规则与 `TeamWorkspace.vue` 的 `manual:` 前缀、时间戳格式一致（服务端首次运行前不会出现在 `/conversations`，与桌面行为相同）。
```

```text
日期：2026-11-27
变更：手机端工作台补齐「停止」「完成推送」「多会话切换」
模块：mobile, agent-workbench
改动：服务端 `_execute_run_serial` 收尾时调用新增的 `_publish_run_result`，把 completed/failed 的角色运行通过 `daily_refresh_manager.put_message(type=2)` 推到移动端（事件 `agent_workbench_result`，带 agent_id/agent_name/conversation_id/run_id/run_status，正文截断 600 字）；手机 `NotificationService` 新增该类型的标题「角色任务完成」、弹窗与点击跳转（`fragment=agent_workbench` + agent_id/conversation_id），MainActivity 收到后导航到工作台并由 Fragment 预选对应角色与会话；该类型通知不再显示「记一笔 / 日程跟踪」两个日程动作。手机工作台：进行中的 assistant 消息下方新增「停止」按钮，调用 `POST /api/agent-workbench/runs/<id>/stop`；顶栏新增会话按钮，调用 `GET /api/agent-workbench/conversations` 列出该角色的会话并可切换，切换后按新 conversation_id 重新拉 runs；`WorkbenchApi`/`WorkbenchModels`/`WorkbenchRepository` 相应增加 stop、conversations 契约。
原因：手机端此前只能等 CLI 跑完，既停不了也收不到完成提醒；会话只固定看角色默认那一个，和桌面不同步。
验证：`_publish_run_result` 单测（completed/failed 各推一条、running 不推、type=2 只发移动端）；`/conversations` 与 `/runs/<id>/stop` 接口冒烟（未知 run 返回 404）；`./gradlew :app:assembleDebug --offline` 通过。
后续：会话只支持切换，新建/删除仍留在桌面端；桌面发起的 run 也会推手机通知，若嫌吵可加来源过滤（例如只推 source_context 为移动端的 run）。
```

```text
日期：2026-11-27
变更：手机端「专注」tab 升级为「日程」看板，计时器降级为行内操作
模块：mobile, schedule
改动：新增 `GET /api/connect/schedules/overview`：按今天 / 未来（默认 14 天）/ 已过期分组，每条只回手机需要的字段（id、date、affairs、status、kind、action、priority、repeat_type、source、wake_allowed、wake_mode、wake_why、wake_depth、last_wake），`last_wake` 从运行日志里合并最近一次 `wake`/`wake_failed` 的 outcome、mode、迟到分钟和消息摘要。手机新增 `ScheduleListFragment` + `fragment_schedule_list`/`item_schedule_row` 布局：分组卡片显示时间、事项、状态、唤醒徽标（汇报/执行）、上次唤醒摘要，行内提供「计时 / 完成 / 取消 / 重试」；底部 tab 由「专注」改为「日程」，`ScheduleTrackerFragment` 从主 tab 降级为 `nav_schedule_tracker` 子页，由日程行的「计时」进入；通知深链改为导航到该子页并带 `schedule_id`/`track_data`；`ApiService` 新增 `getScheduleOverview`/`completeSchedule`/`cancelSchedule`/`retrySchedule`。
原因：手机端此前只收日程推送、看不到日程本身，自唤醒在手机上只有「被叫醒」没有「看要叫醒什么」；计时器使用频率低，不该占一个主 tab，但不该消失，所以挂到日程行上。
验证：`./gradlew :app:assembleDebug --offline` 通过；overview 接口用构造的今天/未来/过期数据验证了分组与 `last_wake` 合并，真实数据为空时返回空分组和 counts；底部导航为 对话/工作台/时间轴/日程/文件。
```

```text
日期：2026-11-27
变更：手机端清理：摘掉「个人数据」「备用模型」，删除死代码与死权限，并把图片摄取入口接回时间轴
模块：mobile
改动：删除「个人数据」整页：顶栏 `action_personal_data`、导航图 `nav_personal_data`、`PersonalDataFragment`（612 行）及 `fragment_personal_data`/`item_date` 布局，`fragment=account` 深链统一落到时间轴（`nav_data_upload`）；随之删除只服务该页的 `ScheduleAdapter`、`DailyReportAdapter` 和顶层 `DateAdapter`/`DateViewHolder`/`OnDateSelectedListener`（`PersonalDataFragment` 用的是自己的内部类）。删除「备用模型」：`BackupLLMManager`（160 行，含硬编码人设 prompt）、设置页「备用模型」整块（URL/Key/Model 输入与读写逻辑）、`chat_status_backup` 字符串；现在连不上电脑端时直接提示检查网络与服务器地址，不再把消息发给第三方模型。删除死代码：`database/`（Room 的 `AppDatabase`/`ScheduleData`/`ScheduleDataDao`，168 行）、17 个无人引用的 layout（`custom_menu_item`、`switch_item`、`item_main_lv`、`item_frag_gv`、`item_chat_ai`、`item_schedule`、`item_schedule_detail`、`item_daily_report`、`dialog_bz`、`dialog_his`、`dialog_create_node`、`dialog_threshold_settings`、`layout_floating_window`、`nav_header_main`、`ic_mic2`、`fragment_personal_data`、`item_date`）、`menu/activity_main_drawer.xml`、11 个只服务已删界面的 drawable（`ic_personal_data`、`ic_nav_account/food/live/upload`、`ic_story`、`nav_header_background`、`nav_drawer_gradient`、`nav_header_gradient`、`card_header_personal_gradient`、`ic_mood`）。删除无人使用的权限：`SYSTEM_ALERT_WINDOW`、`ACCESS_WIFI_STATE`、`CHANGE_WIFI_STATE`、`SCHEDULE_EXACT_ALARM`、`FOREGROUND_SERVICE_MEDIA_PROJECTION`。修复断链：`DataUploadFragment`（速记/截图上传，`ingestLifeImages` 的唯一调用方）挂在 `nav_quick_note` 上却没有任何入口，时间轴的 FAB 现在点开是菜单（「速记（文字）」「上传图片 / 截图」），后者跳转到该页。
原因：个人数据是只读账目图表，手机端没有录入入口；备用模型绕过记忆与工具、还复制了一份人设，容易让用户误以为仍在和系统对话；其余是长期积累的死文件和权限。图片摄取是手机端生活记录的主入口，之前不可达等于该功能一直没生效。
验证：`./gradlew :app:assembleDebug --offline` 通过（只剩 deprecation/unchecked 提示），产物 `app/build/outputs/apk/debug/app-debug.apk`；全仓 grep 无已删类、布局、权限的引用；时间轴 FAB 菜单可跳到上传页。
后续：工作台保留（远程调用电脑端角色）；「专注」tab（日程计时器）与是否新增「日程」tab 尚未定，等确认；drawable 里还有一批未被引用的渐变/背景资源，留给 release 的资源压缩或后续 lint 清理。
```

```text
日期：2026-11-27
变更：日报/周报/月报的「饮食」段换成「项目与数据概况」，并规范化手机端三组结构化数据
模块：schedule, report, memory, mobile
改动：日报去掉 `_load_yesterday_diet_records`，新增 `_load_active_projects`（project memory 的进行中项目，含任务数/候选笔记/更新时间）和 `_load_system_stats`（昨日对话轮数、记忆事实数、知识图谱实体/关系数），材料包与日报提示词第 3 段改成「项目与数据概况」；周报/月报的提示词与 `raw_stats` 同步把 `diet` 换成 `projects`；`report_material_collector` 删除 `collect_diet_material`，新增 `collect_project_material`（按更新时间落在统计区间内的项目），材料包与逐日总览去掉 `diet`，渲染段改成「项目材料」。手机端三组数据规范化：`save_schedule_tracking` 接受 `duration_seconds`(int) / ISO-8601 的 `completed_at` / 布尔 `complete_schedule` / `source` / `client_version`，旧 `duration`（含 `"unknown"`）、本地时间、字符串布尔仍兼容，落盘同时保留 `duration` 与 `duration_seconds`；`thresholds` 统一为 `{version:1, daily_expense, weather_alerts}`，GET 改为 `{status,data}` 信封，POST 只认白名单字段并校验类型，保存时丢弃 `calorie_max`（`data/thresholds.json` 已迁移，原文件备份为 `.json.bak-20261127`）；`/account/daily-records` 改为 `{date, categories:[{category,type,amount}], summary}`，`/account/statistics` 改为 `{start_date,end_date,daily}`，都不再返回 ECharts 造型与英文标签。手机端：`ApiService.saveScheduleTracking` 改 `Map<String,Object>`，`ChatAdapter` 与 `ScheduleTrackerFragment` 改用新字段和新增的 `utils/TimeFormats.localIso8601()`，`SettingsActivity` 读 `data.data`，`PersonalDataFragment` 适配 categories/daily，`NotificationService` 删除已死的 `schedule_agent` 分支。修复上一轮清理误删的 `session.py` 中 `schedule_manager` 导入（只在运行 `save_schedule_tracking` 时才炸）。
原因：饮食写入入口已随死接口删除，日报继续保留该段只会展示历史数据；项目与数据统计是每天都能反映系统状态的内容。手机端三组载荷长期靠魔法字符串和展示层造型，既难校验也无法在不改后端的情况下调整 UI。
验证：`_duration_seconds("unknown")=None`、`"01:02:03"=3723`、`90=90`；`_parse_completed_at` 同时接受本地时间与带时区 ISO；旧载荷与新载荷 POST `/save_schedule_tracking` 均 200 且落盘字段正确，缺 `affair` 返回 400；`GET /thresholds` 返回信封并已无 `calorie_max`；`/account/daily-records` 返回 `categories/summary`、`/account/statistics` 返回 `daily`；`_build_daily_materials()` 键位为 account/weather/events/projects/system_stats/schedule_stats，`collect_time_event_materials()` 无 `diet` 且有 `projects`、「项目材料」段已替换；7 个专项脚本通过；`create_app()` 仍 478 条路由。
后续：`data/diet/*.json` 与 `diet_utils`、`life_events/records.py` 的饮食读取保留为历史数据（`/api/life/records` 仍能看到旧餐食）；旧版手机安装包的账目饼图与阈值输入会因响应结构变化显示不出数据，需要安装新包；如需过渡期兼容可加 `format=legacy` 参数，暂未做。
```

```text
日期：2026-11-27
变更：删除 connect 上 13 条无人调用的旧接口
模块：chat, schedule, frontend-ui
改动：删除 `DELETE /schedule/<id>`（网页改用 `/cancel`）、`/schedules/stats`、`/daily-reports`、`/mobile/daily-reports`、`/mobile/schedules`、`/mood-state`、`/memos`、`/deleteKnowledge`、`/account/category-stats`、`/analyze_food`、`/analyze_food_text`、`/uploadFoodData`、`/diet`。同时删掉随之失效的 `FOOD_VISION_PROMPT`/`FOOD_TEXT_PROMPT`、`_common` 的 `_memo_path`/`_load_memos`/`_normalize_food_items` 与 30 多个 import；`display.py` 只保留 `/deleteAccountData`，`food.py` 的模块注释改成实际职责（日程、日程 SSE、账目读取）。手机端 `ApiService.java` 删掉指向已删接口的 `getSchedules`/`getMoodState` 两个声明。保留 `/getDailyReport`（网页首页）、`/receive_data`（网页建日程）、`/account/daily-records` 与 `/account/statistics`（手机账目）、`/thresholds`（手机设置）、`/save_schedule_tracking`（手机确认日程）、`/deleteAccountData`（账号数据删除，留作安全阀）和 `/` 探活。手机不传 `conversation_id` 是设计：`normalize_conversation_id` 会落到系统共用会话 `single_user_main`，因此无需补字段。
原因：这些接口在仓库内的网页、手机、浮动窗、Worker 四类客户端里都没有调用点，其中 `/mobile/schedules`、`/getDailyReport`、`/mood-state`、`/deleteAccountData`、`/receive_data` 在手机 `ApiService` 里只有声明、从未被调用；`/memos` 连写入方都没有。留着只会让人误以为还在用。
验证：`create_app()` 路由数 491 → 478，`/api/connect` 剩 19 条规则；剩余接口逐个 GET 返回 200（schedules、history、getDailyReport、thresholds、account/daily-records、account/statistics），被删的 6 个接口返回 404；`test_conversation_memory_compression`、`test_wake_chain`、`test_schedule_manager_runtime`、`test_schedule_intent_and_recovery`、`test_task_processor_base_tools`、`test_schedule_timeline_bridge` 通过。
后续：`data/diet/*.json` 仍被日报和材料采集读取，但写入入口已删除，日报里的「饮食」段只会显示历史数据——要不要保留这段需要产品决定；手机来的结构化数据还没规范化（`save_schedule_tracking` 的 `duration` 魔法值 `"unknown"`、`completed_at` 无时区、`complete_schedule` 用字符串布尔；`thresholds` 无 schema 且文件里还有死字段 `calorie_max`；`/account/daily-records` 返回 ECharts 的 `itemStyle` 和英文标签；三个日报接口应合成一个）；如果手机上还装着旧 APK，删接口前需要确认它不调这些路径。
```

```text
日期：2026-11-26
变更：清理日程/唤醒周边的旧设计与死代码
模块：schedule, chat, frontend-ui
改动：删除唤醒已不再使用的隐藏会话 `schedule_manager_default`（`SCHEDULE_MANAGER_CONVERSATION_ID`、`_ensure_default_workspace`、`runs_path`），唤醒执行统一以主页会话身份跑；删除判官的旧协议兼容层（`decision=finish|report|continue|reschedule` → `outcome/continue_now/next` 的映射与 `legacy_report`），测试同步改用新协议；删除无处发出的 `schedule_agent` 事件类型（前端 store 标签与两处分支）；删除 `schedule_tool` 里没人引用的 `run_reminder` / `run_agent_task` 别名；删除 `views/connect/session.py` 里 13 个已无装饰器的重复路由处理函数（`save_schedule`/`get_schedules`/`sse`/`mobile_sse`/`delete_knowledge` 等，约 155 行）与 `display.py` 里 3 个同样性质的账号处理函数（约 95 行），并裁掉随之失效的 import；两个文件的路由总数不变（491 条）。`schedule_service.infer_action` 改为直接复用 `schedule_intent.infer_kind`，删掉自己的两套关键词表——此前同一句话（如「每天 18:00 整理今日工作」）在聊天路由被判成日程、在缺省 payload 路径却被判成唤醒。旧数据 `data/conversations/schedule_manager_default/` 与 `data/schedule_manager/` 归档到 `data/trash/`（分别带 `_20261126` 后缀，可恢复）。
原因：唤醒改成「只接主页会话」后，隐藏会话、隐藏工作区与旧判官协议都没有调用方了；`session.py`/`display.py` 上次把路由迁到 `food.py` 时只摘了装饰器、函数体留在原文件，和 `food.py` 里的实现完全重复，读代码时容易误改。
验证：`create_app()` 仍为 491 条路由，`/api/connect/mobile/*`、`/api/connect/thresholds`、`/api/connect/diet` 等原路径都在；`test_conversation_memory_compression`、`test_wake_chain`、`test_schedule_manager_runtime`、`test_schedule_intent_and_recovery`、`test_task_processor_base_tools`、`test_schedule_timeline_bridge` 通过；`npm run build` 通过。
后续：`wake_allow` 目前只进 prompt 未在执行侧硬拦截；`wake_parent_run_id` 只写不读；`views/connect/food.py` 仍同时承载日程、SSE、饮食与账号路由，逐次迁移到 `schedule.py` 更清晰。
```

```text
日期：2026-11-26
变更：主页会话成为固定入口，自唤醒改用它的一份短时记忆，并引入上下文折叠压缩
模块：chat, memory, schedule, frontend-ui
改动：`single_user_main` 定为「主页会话」：`/api/chat/conversations` 无论有没有消息都返回它、置顶并带 `is_default`，标题统一为「主页会话」；前端会话栏置顶显示、金色底与「主页」标记，首屏没有上次会话时直接进入它，新建话题仍走 `conv-uuid`。新增 `POST /api/chat/conversation/<id>/clear`，只允许主页会话：删该会话的 `chat_history` 与 Block 快照（`ConversationBlockStateStore.delete`），保留 `memory.md` 和日程；前端只在这个会话显示「清空上下文」。普通上下文窗口从 5 轮改成 10–15 轮（`CHACO_HISTORY_TURNS` 默认 12）并加字符上限（`CHACO_HISTORY_BUDGET_CHARS` 默认 3000），交互聊天与主管两条路径一致。会话记忆新增折叠压缩 `ConversationMemoryStore.compress()`：未折叠轮数超过 12 时，把除最近 6 轮以外的对话连同现有 `memory.md` 原文交给工具模型，产出 `add/revise` ops 写回同名文件；游标 `folded_upto_id` 只在写成功后前进，失败下一轮重试；`HistoryManager.add_dialogue` 落库后后台触发（默认只对主页会话，`CHACO_MEMORY_COMPRESS_ALL` 可对所有会话开启）。自唤醒接入这份记忆：`build_schedule_context` 注入主页会话的 `memory.md` + 最近 8 轮；唤醒执行以主页会话身份运行（`conversation_id=single_user_main`、`client_type=system`、不伪造用户消息），推送内容以「已推送：…」写回同一份 `memory.md`；新增 `wake_mode=report|execute`，report 只生成 1–3 句汇报并推送、不派任务，execute 才走主管流程，`schedule` 工具契约与主管提示词同步。
原因：主页会话此前只是"没有会话 id 时的兜底"，前端每次随机生成话题，导致唤醒和用户共享不到同一份上下文；5 轮上下文对连续任务太短，而简单加长会挤掉 Block 预算；唤醒自己关在隐藏会话里，既读不到用户最近在等什么，推送也不进入任何记忆。
验证：新增 `server/scripts/test_conversation_memory_compression.py`（主页会话恒在且置顶、清空保留记忆、15 轮折叠成 9 轮且游标只前进一次、记忆满 20 条时推送条目不丢）；`test_wake_chain.py` 增加 report 模式用例；`test_schedule_intent_and_recovery`、`test_schedule_manager_runtime`、`test_task_processor_base_tools`、`test_schedule_timeline_bridge`、`test_context_budget`、`test_task_processor_context_selection` 全部通过；`create_app()` 491 条路由，`/api/chat/conversations` 首位返回 `single_user_main` 且 `is_default=true`，非主页会话调用清空返回 403；`cd chat && npm run build` 通过。
后续：主页会话的「固定」只体现在接口排序与前端样式，没有禁止删除（也没有删除入口）；唤醒执行不写聊天记录，只有产生推送时才留一条 assistant 消息；压缩默认只覆盖主页会话，其他话题要显式开 `CHACO_MEMORY_COMPRESS_ALL`；`data/conversations/single_user_main/memory.md` 首次压缩/推送时才创建。
```

```text
日期：2026-11-25
变更：删除交付审核缓存与审核 UI，交换区入库门接管
模块：file-manage, frontend-ui, chaco-worker
改动：删除 `server/app/core_tool/file/delivery_cache.py`；移除 `/api/workspace/files/reject`、`pending_review`/`worker_inbox` 文件 scope、手机上传后登记待审核、Worker `/panel/upload` 与 Worker 面板 `/v1/panel/upload`。`agent_threads` 不再把任务产物 stage 到 delivery cache；Source Hub 发布不再引用审核缓存。`WorkspaceView.vue` 删除「待审核收件」入口、按来源/任务审核分组、批量收录/驳回、审核复选框和审核按钮；临时区详情按钮文案改为「归档到资料库」。交换区新增独立 scope 和「放入正式资料」动作，走 `/api/workspace/exchange/promote`（与主面板门同一实现）；仓库原件仍在时返回 409，禁止交换区副本回流。主面板交换区文件显示「入」按钮。
原因：Source Hub 自身有质量审核并直接发布到 source_hub，仓库旧 pending_review 层对信源冗余；交换区作为唯一的人工确认门，删除旧审核链路。
验证：`compileall server/app`、`create_app()`（490 routes）通过；chat 构建通过；交换区门 409/200 行为已验证；host/worker 前端构建通过。
后续：旧数据目录 `data/chaco/temp/deliveries`、`_internal/deliveries`、`temp/worker_uploads` 未自动删除；确认无需保留后可手工清理。
```

```text
日期：2026-11-25
变更：交换区成为仓库入库门，禁止仓库原件的交换副本回流
模块：file-manage, chaco-worker
改动：`store_exchange_files` 记录每个文件的 `origin_path`（来源在仓库内的相对路径）；新增 `POST /api/workspace/desktop-panel/exchange/promote`，把交换区文件移入 `library` 并注册摘要，若 `origin_path` 对应原件仍存在则返回 409 `origin_still_in_warehouse`，不允许回存；原件删除后才允许入库。主系统面板交换区文件的操作从「复制到工作区」改为「放入仓库（入）」；Worker 复制到交换区的文件同样记录 origin。Source Hub 自身已有 `content_quality/needs_review` 与发布选择，直接写 `source_hub/`，因此仓库审核层对信源确实无用，交换区可作为仓库界面的审核门。
原因：旧 delivery cache 审核层与交换区重复；信源内部已完成审核，仓库入口只需要一个“确认后入正式库”的门，并防止仓库↔交换区循环。
验证：仓库文件复制到交换区后 promote 返回 409；删除仓库原件后 promote 成功并移动到 `library/`；host 前端构建通过。
后续：`delivery_cache.py`、workspace 的 pending_review/archive/reject 接口和 WorkspaceView 审核 UI 仍未删除（迁移量大，且会影响手机/文件仓旧入口），下一轮单独清理。
```

```text
日期：2026-11-25
变更：文件仓库权限按主/子节点重做，交换区取代审核/收件入口
模块：chaco-worker, file-manage, frontend-ui
改动：主系统面板文件页置顶「当前会话工作区」，会话切换由 `/api/workspace/desktop-panel/active-conversation` 上报、快照返回 workspace 并自动刷新；工作区支持目录浏览、打开、复制到交换区、删除（移入工作区 .chaco-trash）。完整仓库列表保留 全部/资料/笔记/信源/临时/交换，文件支持打开、复制到交换区、复制到工作区、删除（进回收站）；移除面板里的收件/主管目录/审核入口。Worker 子节点传输页改为只读完整仓库浏览：目录导航、文件「复制到交换区」需输入主系统登录密码、交换区文件可下载到 Worker storage；移除上传/收件/接收位置下拉。`list_child_warehouse_files`/`copy_child_file_to_exchange`/`resolve_child_exchange_file` + 子节点 files/copy/download 路由与 Worker 代理已加。
原因：旧审核链路（temp/deliveries + _internal/deliveries、temp/worker_uploads 收件）与新的直接交换区并存，权限和入口重复；主节点需要管理会话工作区，子节点只需要只读浏览和受密码保护的交换区复制。
验证：host/worker 前端构建通过；chat 构建通过；后端编译通过。主系统文件仓 `WorkspaceView.vue` 的旧审核页和后端 delivery cache/review API 仍未删除（迁移量大），属于下一轮清理。
后续：彻底删审核页/Worker 收件箱需同步移除 `delivery_cache.py`、workspace pending_review/archive/reject 和 WorkspaceView 审核 UI。
```

```text
日期：2026-11-25
变更：角色 CLI 文件交换脚本、交换区上传、子节点上传位置下拉
模块：agent-workbench, file-manage, chaco-worker
改动：共享交换区定为临时区 `data/chaco/temp/exchange`（所有设备在文件仓库「临时」/新增「交换」scope 可见）。新增 `POST /api/workspace/exchange/upload`，直接把上传写入 `temp/exchange/<batch>`，不经过 delivery cache 审核；新增 `server/app/core_tool/file/exchange_zone.py` 提供批量文件落盘。每个角色的 `.chaco/bin/` 自动生成 `chaco_submit.py`、`chaco-submit`、`chaco-submit.cmd`；所有 CLI 提示词（bootstrap/refresh/continuation）要求“用户要求提交/交付文件，或语义上需要给其他设备文件”时执行 `python .chaco/bin/chaco_submit.py <路径...>`，目录自动打包 zip，成功后返回 batch/path。Workbench「结果文件」的提交从 `stage_files` 审核缓存改为直接交换区，按钮和提示改为「提交到交换区」。Worker 子节点传输区增加上传位置下拉（收件 / 交换区），Worker 代理转发 `zone`，主系统交换区分支直接落 temp/exchange。
原因：旧的 delivery cache/review 流程不再用于角色交付，角色需要一个人和 CLI 都能调用的统一提交入口；交换区必须所有设备可见。
验证：`store_exchange_files` 与 workbench `submit_profile_results` 实际落盘校验通过；启动本地服务后用 `chaco_submit.py --server ...` 上传成功并返回 `temp/exchange/...`；Workbench/角色提示词编译通过；Worker 前端 worker/host 构建通过。旧审核残留未全删：`delivery_cache.py`、workspace pending_review/archive/reject、worker inbox 交付登记仍在，供文件仓审核 UI 使用；workbench 路径已不再走它们。
后续：若要彻底删除交付审核，需要单独迁移文件仓审核页和 Worker 收件箱语义；子节点上传下拉目前是「收件/交换区」两档，若还要选择具体仓库目录需扩展 master upload API。
```

```text
日期：2026-11-25
变更：Worker 面板拆成两个固定构建（主系统面板 / 独立 Worker），移除运行时形态检测
模块：chaco-worker, chat, server
改动：前端不再读取 `CHACO_DESKTOP_MODE`/`panel_bootstrap.mode`；Vite 通过 `PANEL_MODE=host|worker` 编译 `__PANEL_MODE__`，`hostMode` 由编译常量决定。新增 `dist-host`/`dist-worker` 两个构建脚本、Tauri `tauri.host.conf.json`（product `Chaco 主系统面板`、identifier `com.chaco.panel.host`、frontendDist `dist-host`）与 `npm run bundle:host` / `bundle:worker`；Worker 默认 `tauri.conf.json` 固定 `dist-worker`。主系统面板固定只有日程/文件仓库/快捷/工具，不启动本机 Worker 服务；独立 Worker 固定日程/传输/快捷/Agent/工具/设置，不再显示主系统文件仓库。`desktop_panel_launcher.py` 只找 `chaco-panel-host.exe`，不再传 `CHACO_DESKTOP_MODE`；`chat/electron.js` 不再传 `CHACO_DESKTOP_MODE`/`CHACO_WORKER_VARIANT`；`prepare-worker-panel.js` 同时构建 worker 一体化面板和 host 面板并复制到 Chat 资源；Rust `panel_bootstrap` 删除 mode 字段。
原因：同一二进制靠环境变量切换形态容易误启动/误显示，两个发行形态需要在构建期固定。
验证：`npm run build:host`/`build:worker` 通过；host 预览 tab 为 日程/文件仓库/快捷/工具，worker 为 日程/传输/快捷/Agent/工具/设置；`cargo check` 通过；host Tauri release 构建通过并生成 `chaco-panel-host.exe`；`desktop_panel_launcher._executable()` 命中 host 面板。
后续：主系统安装包需要把 `worker-panel/chaco-panel-host.exe` 一起打包；独立 Worker 安装包由 `bundle:worker` 生成。未跑完整 host/worker 安装器与真实配对回归。
```

```text
日期：2026-11-25
变更：移除旧偏好循环残留，补 CLI 解析契约测试
模块：agent-workbench
改动：删除 `_profiles.update_profile` 里唯一一处 `refresh_preferences_from_work_log` 调用；`ensure_role_memory_files` 不再生成 `PREFERENCES.md`（已有文件保留不动），新角色 `.chaco` 只保留 persona/rules/files/work/results/WORK_LOG；`preferences_path` 在没有文件时返回空，不再伪造路径。新增 `server/scripts/test_workbench_cli_parsers.py`：覆盖 codex/claude/opencode/antigravity/deepseek_harness 的协议事件、混合日志行、DSH session/final、JSON 参数识别、纯文本兜底，共 9 项断言；配合 `_fallback_cli_message` 保证解析不出文本时不会出现空回答。
原因：偏好学习/选择 CLI 的旧循环太复杂且已不适用于固定会话模型；当前只需要保证 5 个 CLI 的解析契约可回归。
验证：`python server/scripts/test_workbench_cli_parsers.py` 通过；`create_app()` 480 路由；新角色 `.chaco` 不再生成 PREFERENCES。
后续：契约测试使用合成事件，不能替代真实 CLI 升级后的 live 验证；上游格式变更仍需人工 smoke。
```

```text
日期：2026-11-25
变更：CLI 结果解析兜底，明确旧「选 CLI + 偏好记忆」循环已移除
模块：agent-workbench
改动：`_execute_cli_run` 增加 `_fallback_cli_message`：当 provider 适配器成功但解析不出 message 时，先用 `terminal_protocol` 从 stdout 的 JSON/JSONL 事件里提取对话文本，再退回带标注的原始 stdout/stderr 尾部，并在事件流写一条「协议解析未取到文本」状态；结果里标记 `parse_warning=empty_message_after_protocol_parse`，避免手机/桌面收到空回答。当前 Workbench 支持 codex/claude/opencode/antigravity/deepseek_harness 五个 provider，各自适配器仍负责 JSON schema；`decode_json_values` 会跳过非 JSON 行，但上游格式变化仍可能解析不到。旧的「按任务选 CLI → 偏好回写 → 下轮影响选择」循环已不存在：角色固定一个 CLI，`PREFERENCES.md` 只在旧 CLI 范围更新时刷新且未注入提示，`WORK_LOG.jsonl` 只记录；记忆现在主要是 native session + `.chaco` 文件。
原因：provider 协议不是稳定契约，不能让解析失败表现为空回答。
验证：兜底函数对 codex JSON 事件、纯文本、stderr 三种输入分别返回对话文本/带标注原文/错误尾部；Python 编译通过。
后续：需要每个 CLI 的真实输出回归样本；若要恢复偏好学习，应在成功 run 后调用 `refresh_preferences_from_work_log` 并在 bootstrap/refresh 提示中注入。
```

```text
日期：2026-11-25
变更：手机端改用角色固定会话
模块：AI_Receiver, agent-workbench
改动：`WorkbenchModels.Profile` 增加 `conversation_id`/`duties`，`WorkbenchProfile` 同步字段；`AgentWorkbenchFragment` 选中角色时 `selectedConversationId` 改为 `profile.conversation_id`（回退 id），不再创建 `mobile:<id>` 会话；角色列表副标题改用 `duties`（回退 core_goal），空状态文案改为「当前角色还没有对话」。手机端仍通过 `GET /runs?conversation_id=...` 读取该会话的所有 run，渲染 `assistant_message`/`final_text`/`error`，不解析 CLI 协议 JSON；CLI 的 JSON/NDJSON 解析仍只在服务端 headless 适配器里。
原因：手机与桌面/定时任务共享角色固定会话和 native session，记忆不再分裂；手机没有 TUI，不需要也不应该解析 CLI 流式协议。
验证：Android `:app:compileDebugJavaWithJavac` 通过；后端 profiles 已返回 conversation_id/duties；手机 run 列表按共享 conversation_id 过滤。
后续：桌面 TUI 的交互只在 PTY 里，不产生 run 记录，手机看不到这段原始终端内容；若需要，可把 PTY 输出落到 `.chaco/logs` 并提供只读接口。桌面 TUI 打开期间手机发起的 headless run 会被服务端拒绝（native session 被占用），手机显示失败原因。
```

```text
日期：2026-11-25
变更：角色规约只在首次启动装载，后续沿用会话
模块：agent-workbench
改动：角色新增 `contract_version`，人设/职责/rules/名称/工作区/CLI 变化时递增；`cli_sessions` 增加 `contract_version`。`_prepare_run` 根据「是否已有 native session / 已见版本」判定 `bootstrap`（首次：完整注入 persona/duties/rules 并要求先读 persona.md、rules.md、files/ 后严格执行）、`refresh`（规约版本变化：重新读取最新规约）、`continuation`（已有同版本会话：不再注入完整人设/规则，只给角色名、工作区和本轮要求，让 CLI 依赖 native session 记忆）。成功运行后才把当前版本写回会话；首次失败不标记。TUI 打开前校验会话规约版本，过期则要求先在对话里发一条消息同步，避免用旧规约开原生终端。
原因：conversation_id + native session 已经持久化上下文，每轮重复注入并强制读文件既浪费 token 也打断角色；但配置变更必须让会话感知，所以用版本号触发一次 refresh。
验证：新角色 version=1、首轮 bootstrap；手工绑定同版本会话后为 continuation；改 rules 后 version=2、下轮 refresh；假 CLI 成功运行后会话 contract_version=1，下一轮 continuation；continuation 提示词不再包含完整人设/rules。
后续：直接手改 `.chaco/rules.md` 不会触发版本递增（目前以角色配置保存为准），如需检测文件改动可再加 hash。
```

```text
日期：2026-11-25
变更：Worker 子节点面板支持向主节点角色发消息
模块：chaco-worker, delegate-agent, frontend-ui
改动：主系统子节点快照 `build_child_panel_snapshot` 增加 `roles`（角色 id/name/cli_provider/duties/schedule_enabled，不暴露工作区路径）；新增 `submit_child_role_message` 与 `POST /api/agent/children/<child_id>/panel/roles/<role_id>/messages`，子节点面板可让主系统角色在其固定 conversation 上启动一次 run，source_context 标记 worker_child；Worker 增加同路径代理 `/v1/panel/master/roles/<role_id>/messages`。Worker 桌面面板 Agent 栏改为两个并列可折叠节点：`本机 CLI`（执行器/唤起 CLI/协同任务）和 `主节点角色`（角色下拉、职责、消息框、发送），默认都折叠；子节点只展示主节点角色，不提供本地角色管理。手机端沿用已有「角色工作台」入口（nav_agent_workbench → AgentWorkbenchFragment），无需新增页面。
原因：子节点需要复用主系统角色的固定会话与记忆，而不是在本地再建一套角色；Agent 栏原先只有本机 CLI，两个能力需要并列且默认收起，避免面板过长。
验证：`list_child_visible_roles` 返回角色摘要；`submit_child_role_message` 使用 `role-<id>` 作为默认 conversation 并通过假 `start_run` 验证；Worker 桌面 `npm run build` 通过；主系统/Worker Python 编译通过。
后续：子节点发消息目前直接触发主系统角色 run，没有单独审批/额度开关；手机端仍使用 `mobile:<id>` 会话，与主系统角色固定会话的记忆是分开的。
```

```text
日期：2026-11-25
变更：角色页接入原生 TUI（按 conversation 复用固定 session）
模块：agent-workbench, frontend-ui
改动：`InteractiveTerminalManager` 增加 `open_role`/`_open_thread`，角色终端按 `(conversation_id, "role")` 复用已有 PTY，不引入新的 role target 概念；角色固定 `conversation_id` + `cli_sessions` 里的 `native_session_id` 直接 resume。新增 `POST /api/agent-workbench/profiles/<id>/terminal` / `.../terminal/close`，`get_role_terminal_target` 负责取当前会话、校验已有 native session 并拒绝在有 running/queued run 时打开；角色页「终端」tab 改用 `NativeCliTerminal`（xterm + PTY），打开 tab 才启动，切回对话/离开角色/关闭页面时卸载组件并杀 PTY 进程树。TUI 打开期间 headless 运行会被拒绝（避免同一 native session 被两个进程占用）；定时任务仍走 headless JSON。角色页首次运行完成后刷新 profile，使 TUI 能拿到刚绑定的 native session。
原因：前台手动操作适合原生 TUI，不需要为每种 CLI 再解析 JSON；后台无人值守继续用 headless 协议。角色只有一个固定会话，按 conversation 识别即可。
验证：`open_role` 用假 PTY 命令打开/关闭成功；角色 terminal 路由用假 `open_role` 验证 conversation/native_session_id 传递正确、close 200；无 native session 时返回 400 提示先发消息；前端构建通过；`get_role_terminal_target` 在有活跃 run 时拒绝打开。真实 CLI 的交互 TUI 仍需一次人工验证（当前环境 pywinpty 对非 UTF-8 子进程 stderr 有已知解码告警，不影响 PTY 建连/关闭）。
后续：角色首个会话仍由 headless 首条消息建立；TUI 不能从零创建 native session（避免不可靠的终端 id 抓取）。若需要「点角色即开 TUI」，需接受进程常驻与空闲回收策略。
```

```text
日期：2026-11-24
变更：Workbench CLI 进程纳入统一监管，明确「按消息起进程」生命周期
模块：agent-workbench, frontend-ui
改动：`start_run` 时为运行创建 `cli_run_controller` 记录（scope=workbench），`_execute_cli_run` 用 `cli_run_controller.bind(run_id)` 包住 `run_local_external`，使适配器 Popen 出的 CLI 进程挂到控制器上；新增 `/api/agent-workbench/runs/<run_id>/stop`，前端终端停止按钮改打该接口并击杀进程树；取消后 run 标记失败、消息为「已取消」，事件流发送 cancelled 终态。服务启动时 `_recover_interrupted_runs()` 把上次进程遗留的 queued/running run 标记失败（server_restarted）；优雅关闭时 `cli_run_controller.cancel_all(scope="workbench")` 取消并杀进程树。修复 SSE `onerror` 只置空不关闭导致浏览器反复重连的问题，运行中每 2.5s 轮询在无 SSE 时自动重连；页面刷新/重新进入角色时，若有 running run 会重新接上终端事件流。另修复 `_normalize_run_conversation_id` 丢失 `@staticmethod` 导致 `start_run` 报参数数量错误的问题。
原因：此前 Workbench 的 CLI 进程没有注册到 run_controller，停止接口无法取消、服务重启后 run 永远停在 running；SSE 结束后可能反复重连。需要明确「点角色不启动 CLI，发送消息才启动，一次运行一个进程，结束即回收」的模型。
验证：控制器绑定测试（假 `run_local_external` 内读到当前 run id）、运行完成状态 completed、取消后 queued/running 运行返回「已取消」；`cancel_all(scope="workbench")` 只取消工作台运行；恢复逻辑把 running 标记 failed；stop 路由返回 cancelling；构建通过。
后续：硬崩溃/强制杀进程时 Windows 子进程仍可能残留（控制器记录了 pid 但启动时不自动杀未知 pid，避免误杀）；如需「离开角色页立即取消」可作为可选策略再加。
```

```text
日期：2026-11-24
变更：恢复角色定时触发、统一角色会话、补角色终端视图
模块：agent-workbench, frontend-ui
改动：新增 `_schedule.py`（RoleScheduleMixin）：每 30 秒检查 `profile.schedule`，支持「仅一次 / 固定间隔 / 每天 / 每周」，按 `data/agent_workbench/role_schedule_state.json` 去重，命中后调用 `start_run` 用定时任务文本触发对应角色；`before_serving/after_serving` 启停该 ticker。工位大厅的定时弹窗去掉已无意义的「资料范围」，保留周期/时间/定时任务/启用；「开始任务」和定时运行都使用角色绑定会话（`conversation_id`），不再创建 `manual:*` 临时会话。修复 `TeamWorkspace` 默认会话取角色 `conversation_id`（此前取 agent id，导致定时任务和手动对话落在两个会话）。角色对话页新增「对话 / 终端」切换，复用 `CliTerminalTranscript` 展示绑定 CLI 的历史与实时输出（终端沿用全站深色 inset 风格；工位运行尚未接 PTY，停止按钮不显示）。
原因：简化模型后 `profile.schedule` 只剩数据没有执行器，工位定时名存实亡；同时默认会话 id 与定时运行不一致，定时结果看不到。
验证：服务层用假 `start_run` 验证每天 09:00 在 09:30 触发、当天不重复、次日再触发；ticker 启停正常；`create_app()` 启动 473 路由；构建通过；工位定时弹窗字段与视觉检查通过；角色页终端切换后能显示历史消息的终端行。
后续：如果「TUI」要的是可交互的原生 xterm/PTY（像 Intact 的调度对象），需要另接角色级 PTY 与 `resume`，当前终端是只读 transcript。
```

```text
日期：2026-11-24
变更：移除全局顶部居中返回按钮，所有页面改用页头局部返回
模块：frontend-ui
改动：新增共享组件 `PageBackLink.vue`（浅色小胶囊，支持 inline）；在设置、日程、文件仓库、对话页（话题栏顶部）、个人数据、远程协作/远程设备、远程开发、能力创建/能力管理、信源中心页头插入「← 首页」；信源中心用 `.hub-leading` 包住品牌与返回，信源子页（专题/GitHub/B站/Skills/周报/仓库/插件）继续用各自已有的「返回信源中心」，B站登录页返回 B站通道；能力页在 `embedded` 嵌入模式下不显示返回。删除 App.vue 里的 `.home-return` 模板、`showHomeReturn`/`goHome` 和对应 CSS，并清掉路由里临时的 `hideHomeReturn` meta。
原因：`position:fixed; top:0; left:50%` 的全局按钮会和页头标题/工具条抢位置，且无法适配各页不同的 header 布局。
验证：构建通过；逐页检查 `/home`、`/settings`、`/schedule`、`/workspace`、`/intact`、`/profile`、`/remote-devices`、`/distributed-dev`、`/source-hub`、`/capability-create`、`/capability-manage`、`/multi-agent*`、`/agent-management*`：不再出现 `.home-return`，除首页外每个页面都有且仅有一个返回入口，返回按钮与标题/右侧操作无重叠（已按 bounding box 检查）。
```

```text
日期：2026-11-24
变更：Workbench 路由与返回按钮重排
模块：frontend-ui
改动：给 `/multi-agent`、`/multi-agent/role/:id`、`/agent-management`、`/agent-management/:id` 加 `meta.hideHomeReturn`，隐藏全局固定在顶部居中的 `.home-return`，避免与页头标题/工具条重叠。返回入口改到各页头左侧：工位大厅「← 首页」、角色对话「← 角色工作台」、角色管理「← 角色工作台」、角色配置「← 角色列表 / 返回角色」；窄屏下角色对话只保留箭头。角色对话进入配置时带 `?from=role`，配置页返回据此回到原角色会话，否则回角色列表；去掉角色管理页右侧重复的「返回任务处理」。`multi-agent-role` 加入 Electron 锁定视口名单。
原因：全局返回按钮 `position:fixed;left:50%;top:0` 在 Workbench 页压住标题栏并和会话工具条争位置；配置页返回固定去列表，打断「角色 → 配置 → 角色」的路径。
验证：构建通过；预览中 `/multi-agent`、`/multi-agent/role/agent-demo`、`/agent-management` 均不再出现顶部居中按钮，返回按钮位于页头左侧且与右侧操作不重叠；角色页点配置进入 `/agent-management/agent-demo?from=role`，返回按钮显示「返回角色」并回到原角色页。
```

```text
日期：2026-11-24
变更：清理旧工作区与协作/任务包死代码，统一 Workbench 浅色 UI
模块：agent-workbench, frontend-ui
改动：删除旧角色工作区目录 `data/chaco/agent/*`（新角色使用用户自选工作区）；删除已不可达的 `_collaboration.py`、`_routing.py`、`_prompts.py`、`_function_packages.py` 及对应 mixin，`_runs.py` 去掉协作分支、`_resolve_workbench_allowed_tool_keys`/`_build_recent_conversation`，`_workspace.py` 去掉任务文件策略，`_cli.py` 去掉 `build_default_cli_task_package` 与执行期打包，`_profiles.py` 去掉默认任务包生成；下线 `/function-packages`、`/profiles/<id>/function-package`、`/profiles/<id>/workspace-skills` 数组路由，`views/workspace.py` 不再向角色同步 skills 列表。前端把角色创建页、配置页、角色对话页统一为全站浅色 command 主题（页面透明底、浅金属卡片、金色描边、浅色输入框与按钮），修复全局 `textarea` 的 `!important` 深色规则导致的表单错色；工位大厅保持原浅色风格。
原因：旧工作区与协作/任务包路径在单 CLI 模型下已不可达；agent 页面仍停留在深色主题，与设置页/工位大厅不一致。
验证：`create_app()` 启动 473 条路由（原 484），角色创建/列表/删除 HTTP 通过；`python -m compileall` 通过；`cd chat && npm run build` 通过；预览下检查创建页、角色对话页、工位大厅均为浅色且可读。
后续：`_profiles.py` 仍保留 `task_goals`/`workspace_skills` 等旧字段的兼容归一化，可后续再删；工位/定时的「预设任务」已移除，数据层字段保留。
```

```text
日期：2026-11-24
变更：Workbench 角色简化为「单 CLI + 自选工作区 + .chaco 记忆目录」
模块：agent-workbench, frontend-ui
改动：角色模型收敛为一个 `cli_provider`、一个用户自选 `workspace_dir`、一个默认 `conversation_id`；新增 `duties`、`rules` 字段，`allowed_cli_providers` 只保留当前绑定 CLI。工作区不再固定到 `data/chaco/agent/<id>`，改为用户目录，并在其中生成 `.chaco/`：`persona.md`（人设+职责）、`rules.md`（规则）、`files/`（用户文件）、`session.json`（CLI 会话绑定），内部另有 `work/`、`results/`、`PREFERENCES.md`、`WORK_LOG.jsonl`。执行固定为单 CLI 直连：忽略旧 `execution_mode`，CLI 的 cwd 为工作区根目录，不再走协作内核/能力询价/任务包；提示词改为读取 `.chaco/persona.md`、`rules.md`、`files/`，不再限制读写目录、不再注入功能包/Skills/工具白名单。后端 `_prepare_run` 重写，`_profiles` 支持工作区校验与 persona/rules 同步，`_workspace` 改用 `.chaco` 布局并新增 `chaco` 路径类型，`_chaco.py` 负责布局/文档/会话落盘。前端重写创建页与配置页（名称、工作区选择、单 CLI、人设、职责、规则），`TeamWorkspace` 去掉「自动调度/指定 CLI」切换、CLI 下拉和会话导入，顶部显示绑定 CLI 与工作区；工位大厅与定时任务保留，任务弹窗去掉预设任务/调用方式选择。旧 7 个测试角色与测试会话已备份到 `data/agents.json.bak-20261124-221737` / `data/agent_workbench/conversations.json.bak-...` 后清空（工作区目录保留未删）。
原因：真实使用中 7 个角色全部授权 5 个 CLI、0 个 Skills、0 个功能包，只有 2 次 direct 运行；多 CLI 协商、任务模块、功能包和 Skills 约束没有产生价值，反而让创建和维护角色很重。
验证：服务层创建/更新/删除角色通过，`.chaco` 文件随保存同步；HTTP `POST/GET/PUT/DELETE /api/agent-workbench/profiles` 通过；`_prepare_run` 输出单 CLI、工作区根目录与 `.chaco` 路径；`cd chat && npm run build` 通过；创建页与配置页在预览中渲染正常。未真实调用 CLI 跑一轮（会产生模型消耗）。
后续：`_runs.py` 仍保留旧协作/任务包代码路径（现不可达），可后续清理；工位与定时依赖旧 `task_goals` 字段已不参与执行，相关 UI 可再简化；移动端无需改动即可读取新角色并下发任务。
```

```text
日期：2026-11-23
变更：对话页新增显式话题栏，按会话工作区命名
模块：frontend-ui, chat
改动：`IntactView` 最左侧新增 168px 的话题列表（`.conversation-rail`），显式列出历史会话；每项主名称取该会话 CLI 工作区的文件夹名（`workspace_name`），未选择工作区或使用默认目录时显示「默认工作区」，副行显示更新时间，鼠标悬停用原生 `title` 兜底原名。移除聊天头部的「选择话题」按钮和抽屉（`conversationDrawerVisible` / `openConversationDrawer` / 抽屉样式一并删除），新建话题按钮移到话题栏头部；挂载时立即加载列表，创建会话后照旧刷新。`GET /api/chat/conversations` 为每条会话补 `workspace_dir` / `workspace_source` / `workspace_name`（读取 conversation settings；`source=default` 或空路径都归为「默认工作区」）。布局上把 `left-panel` 的 60px 左偏移移到话题栏，两个面板整体右移且聊天区不再被挤窄；窄屏（≤980px）话题栏改为横向滚动条。
原因：会话列表藏在抽屉里不可见；会话的上下文本质是它所在的工作区，用文件夹名命名比自动生成的标题更容易识别。
验证：`cd chat && npm run build` 通过；用 stub 数据渲染 4 个会话（chaco / 默认工作区 / deepseek-harness / photoshop-scripts），点击切换后 active 状态与聊天标题同步变化；`server/app/views/chat.py` 编译通过。
后续：会话很多时每条会读取一次工作区设置 JSON（100 条约几十毫秒），后续可在 store 侧加缓存；同一工作区下的多个会话会显示同名，目前靠悬停原名区分，后续可加轮次或时间后缀。
```

```text
日期：2026-11-23
变更：计划唤醒升级为可追溯的「唤醒链」，并把失败/错过的原因留痕
模块：schedule, frontend-ui, task-router
改动：日程记录新增唤醒包 `wake_chain_id` / `wake_depth` / `wake_parent_run_id` / `wake_allow` / `wake_why`（旧记录兼容，默认根唤醒、空授权）。新增 `schedule_runs.py` 作为运行日志唯一写入方与读取方（轮次、判官决定、链摘要、连续无变化计数），对外新增 `GET /api/connect/schedule/<id>/runs`；日程页右栏为计划唤醒增加「唤醒记录」（执行/失败/错过/中断 + 下一次及原因）和「唤醒链第 N 次 · 为什么存在」。判官协议从 `finish|report|continue|reschedule` 改为 `outcome(done|need_user|blocked|nothing_changed) + user_message + continue_now + next{goal,at,why,confidence}`，旧协议仍可解析；`next` 由代码校验：必须写 why、至少提前 `CHACO_SCHEDULE_MIN_LEAD_MINUTES`（默认 10 分钟）、链深不超过 `CHACO_SCHEDULE_MAX_DEPTH`（默认 5）、与已执行目标/待触发唤醒去重、连续 `CHACO_SCHEDULE_MAX_NOCHANGE`（默认 2）次无变化即终止链、落在安静时段（默认 23:00–07:00）自动推到结束时刻。tick 改为：唤醒在 `CHACO_SCHEDULE_LATE_GRACE_HOURS`（默认 72h）内迟到就跑（prompt 里说明迟到原因、要求先判断目标是否仍成立），超过才过期，且过期会推送「没有执行」而不是静默消失。主管返回 `response_state=failed` 时改为标 `failed`（保留正文），不再记成已完成。每日分析失败把 LLM 错误原文写进 `daily.last_error` 与运行日志（原先 `Chat_llm_json` 把异常吞成字符串、`logger.warning` 永远走不到，原因丢失），重试耗尽时推送一次「今天不会再自动安排唤醒」。每日分析创建的唤醒也要求最小提前量，并做相似目标去重。
原因：自唤醒上线后自动创建的 2 条唤醒里，1 条因程序未运行被静默过期、1 条主管在 CLI 环节失败却被记成「已完成」；11-22 每日分析连续两次失败后当天彻底静默且查不到原因。唤醒缺「上次以来变了什么」，判官给的下一次没有理由约束，链没有终点。
验证：新增 `server/scripts/test_wake_chain.py`（下一次创建/链字段、缺 reason/太近/坏时间被拒、链深与无变化上限、安静时段顺延、主管失败标记 failed、迟到补跑与过期通知）；`test_schedule_intent_and_recovery`、`test_schedule_manager_runtime`、`test_task_processor_base_tools`、`test_schedule_timeline_bridge` 通过；`create_app()` 485 条路由，`/api/connect/schedule/<id>/runs` 已注册；`cd chat && npm run build` 通过。
后续：`wake_allow` 目前只进 prompt，未在执行侧硬拦截（需要能力层配合）；`schedule_runs.json` 仍为单文件、上限 800 行，未做归档；链的跨天视图和「手动立刻跑一次唤醒」入口未做；能力注册（谁能干什么）与多 CLI 组合编排属于下一步，不在本次范围。
```

```text
日期：2026-11-22
变更：CLI 列表收敛（保留 codex/claude/opencode/antigravity/deepseek_harness/qwen，新增 Hermes，移除 github_copilot/cursor_agent/kiro），并统一“启用=可调度”
模块：delegate-agent, frontend-ui
改动：`LOCAL_CLI_PROVIDERS` 收敛为 7 个；新增 Hermes 适配（`hermes chat --oneshot -q {PROMPT} --format stream-json`、`--resume`、TUI `hermes --tui --resume`、stream-json 事件解析、session id 捕获、二进制/目录探测、安装项、品牌图标）；qwen 保留（Qwen Code CLI 存在，首轮改为 `-p {PROMPT}`）。移除 github_copilot/cursor_agent/kiro 的配置页/安装项/检测入口（adapter 与历史读取代码暂留，不再暴露）。`schedulableProviders` 改为由 `providers.*.enabled` 派生：配置加载/保存时自动同步，`schedulable_provider_names()` 只读启用状态；远端设置页的“参与系统调度的 CLI”改为只读提示，启用/停用统一在 CLI 页。
原因：产品面只保留可维护的 CLI；Hermes 有完整 CLI/TUI/stream-json，符合现有适配模式；此前“启用”和“调度名单”两个开关会不一致。
验证：`npm run build` 通过；test_cli_configs（含 Hermes stream-json/调度同步）、test_cli_quick_install、test_resumable_cli_providers、test_delegate_local_selection、test_package_matching 等 14 个专项脚本通过。
后续：github_copilot/cursor_agent/kiro 的 adapter/history 代码仍在，彻底删除需再清 capability_registry、history、interactive_terminal 和测试；Hermes 未在本机安装，真实调用待装后验证。
```

```text
日期：2026-11-22
变更：CLI 配置页图标换成真实品牌图标，并校正未安装 CLI 的首轮命令模板
模块：frontend-ui, delegate-agent
改动：`CliBrandIcon` 不再手绘，改用 simple-icons 的 Claude/OpenCode/Qwen/GitHub Copilot/Cursor/DeepSeek 官方路径，Codex/Antigravity/Kiro 使用各自站点图标（本地 PNG 资产）；`chat` 增加 simple-icons 依赖。校正 qwen/copilot/cursor/kiro 的首轮模板：首轮不再带 `{SESSION_ID}`，qwen 改为 `-p {PROMPT}`，copilot 移除首轮 `--session-id`，cursor/kiro 改为显式传 prompt，恢复模板仍保留会话续接。新增 `test_cli_configs.py`：九个 provider 的模板可渲染、首轮不带会话、恢复带会话、prompt 不丢。
原因：图标与真实品牌不一致；未安装 CLI 的首轮模板带空 session 会导致首次调用失败。
验证：`npm run build` 通过；test_cli_configs 通过；已安装 codex/claude/agy 的 `--help` 标志核对通过。
后续：opencode/qwen/github_copilot/cursor_agent/kiro 本机未安装，适配器与模板存在但未做真实调用验证；用户计划下线部分 CLI，待定名单。
```

```text
日期：2026-11-21
变更：任务最终答复改为两段式改写（人格/契约在 system，草稿在 user），压住默认助手腔
模块：task-router, prompt
改动：`final_answer_prompt` 拆成 `build_final_answer_prompt`（system：人格 + Chaco 表达契约 + 语气示例 + 硬性规则）和 `build_final_answer_input`（user：用户请求、最近对话、执行结果、资料池、主管草稿，最后一句要求只输出正文）。删除与人格冲突的“不表演人设”，表达契约写死禁用开头/结尾、禁 Markdown 标题加粗、1–3 句、不复述用户原话等；历史对话不再追加到 system 末尾，改放 user。`Chat_llm_raw` 增加可选 `temperature`，final_answer 这次传 0.4。用户请求里的语气/风格从句由 `split_style_directives()` 拆出来放进 system 的 `<本轮表达要求>`，内容请求留在 user，避免模型把“语气别太正式”当成对话材料、回复“语气按你说的放轻松了”。主管契约把 `final_answer.content` 从“草稿”改为“只写事实要点，不要写成成品回复”，让改写层真正有活干。
原因：旧结构把草稿放在 system，模型把它当参考资料重新回答；人格是描述性的，且被“不表演人设”抵消，deepseek 默认腔压不住；历史追加在 system 末尾会强化前几轮的助手腔。
验证：新增 `server/scripts/test_final_answer_style.py`（system 含人格不含草稿、user 含草稿/历史、真实调用 temperature=0.4 且 history 为空）；`test_task_processor_evidence_pipeline`、`test_supervisor_role_builder` 按新结构更新断言后通过；同一段“鲸鱼味”草稿做 3 次对照：旧版 170–181 字、2/3 次带 Markdown 标题和“随时说”，新版 48–90 字、0 次禁用词，且草稿里的三件事和文件路径都保留；把语气从句移到 system 后再跑 3 次，0 次出现“语气/口吻”这类过程描述。
后续：普通对话模式（`Create_Content`）仍用旧的基本聊天提示词，只有人格没有表达契约；`chat/dist-electron` 里的打包副本是 2026-10-24 的，其 `_final_answer` 直接返回主管草稿、没有改写，桌面安装包需要重新打包后才会生效。
```

```text
日期：2026-11-20
变更：首页左栏由人物立绘改为「今日调度」仪表盘
模块：frontend-ui
改动：`HomeView` 移除管家立绘、逐帧动画与相关资源引用，左栏改为纵向卡片列（440px）：顶部日期 +「一句话命令」输入（回车把文本经 `sessionStorage['chaco-home-draft']` 交给 `/intact`，由 `IntactView` 填入输入框，**不自动发送**）、接下来 5 条今日日程、运行中任务（执行中/排队/待派发，来自 `/api/home/runtime-queues` 的各 execution lane 与 task_processor 队列）、节点状态（本机主系统 + 已绑定 Worker，按 10 分钟内心跳/探测判定在线）。日程来自 `/api/charts/schedule-timeline`，节点来自 `/api/agent/children`；右侧 COMMAND CENTER 导航与 Worker 入口保持原样。卡片改为高不透明度浅色面板，保证压在命令室背景上仍可读；立绘资源文件保留但不再被引用。左栏加装饰层：金色细网格 + 双光源光晕 + 缓慢旋转的双环、卡片金色切角与左侧金脊、菱形区块标记、在线节点呼吸点、卡片错峰入场；左栏底部新增 122px 的「OPERATIONS FEED」视觉视窗（CSS 生成抽象画面 + 旋转扫描 + LIVE 指示），通过 `--deck-art` 预留替换位，后续接 AI 生成图只需给 `.deck-visual__art` 换背景图，HUD 与外框不动。动效统一尊重 `prefers-reduced-motion`。
原因：首页除了导航没有停留理由，且不再需要角色立绘占据左半边。
验证：`cd chat && npm run build` 通过；用本地 stub 接口渲染首页，日程/队列/节点数据正常显示（1/2 在线、3 执行中、1 排队、1 待派发）；在「一句话命令」输入并点「进入」后跳转 `/intact?draft=1`，聊天输入框收到同一段文字；接口不可用时各卡片降级为空状态。
后续：日程只取当天；若要看本周可后续加时间范围切换；首页数据目前一次性加载，回到首页不会自动刷新（可加 30s 轮询）；视觉视窗现在是占位画面，等 AI 图产出后替换 `--deck-art` 即可。
```

```text
日期：2026-11-20
变更：设置页统一为「顶部一行分类 + 左侧子面板 + 右侧内容」，整页占满视口
模块：frontend-ui
改动：`SettingsView` 顶部 5 个模块由 `silver-command.less` 里的 `auto + repeat(4)` 改成 `auto + repeat(5)`，5 个分类保持同一行不再换行；页面改为固定视口高度，`.settings-body/.settings-content/.module-shell` 逐级 `flex:1; min-height:0`，内容面板自己滚动，页面不再整体出现滚动条。五个模块统一套用模型页的外壳：左侧「配置分区」+ 右侧内容，子面板分别为 模型（系统/工具/视觉）、CLI（1 项）、聊天（聊天设置/表述提示词）、连接（外部消息/远程 Worker）、数据与安全（下载密码/数据备份/桌面迁移），子面板状态进 URL `section` 参数。移除数据页的多卡片堆叠布局，备份与迁移面板各自独立成页，不再互相挤压。另修复这套浅色金属主题下的对比度问题：标题的浅色渐变文字（`-webkit-text-fill-color: transparent` 叠在浅底上几乎不可见）改回实色，`base-nav-title/sub`、`chat-profile-field` 标签的文字颜色改为 command ink；`CliConfigView` 原来自带一套深色配色（卡片、输入框、角色标签、安装面板、日志块），嵌入设置页后文字几乎不可读，改为复用 command 主题的浅色面板与深色文字，主按钮沿用青色渐变。
原因：原设置页只有模型页有侧边分区，其他页是纵向堆卡片，且顶部 5 个分类被挤到两行；整页高度不受控，出现外层滚动条。
验证：`cd chat && npm run build` 通过；`vite preview` 下逐个切 5 个分类与各子面板，均为一排分类 + 左侧导航 + 右侧内容，页面无外层滚动条；模型/聊天/连接/数据页标题与字段标签对比度正常；子面板切换写入 `?tab=…&section=…`。
后续：CLI 卡片内部的品牌图标仍是各自厂商色，保持品牌识别；其余配色已统一。
```

```text
日期：2026-11-19
变更：删除整套账号登录（前后端），保留本地下载密码
模块：frontend-ui, security, user-settings
改动：前端删除 `LoginView.vue`（1409 行、含改密/重置密码）、`utils/auth.js`、路由守卫与全部 `requiresAuth` 元信息、axios 的 Bearer 注入与 401 刷新/跳转逻辑、`App.vue` 的登录态检查、`HomeView` 的退出登录按钮；`/` 改为直接重定向 `/home`。后端删除 `server/app/security/auth.py`（JWT 签发/校验、`jwt_required`）、`views/user.py` 的 login/generate-reset-token/reset-password/change-password/refresh-token/logout 六条路由与登录锁定/cookie/刷新令牌逻辑，并摘除 `children.py`（13 处）与 `agent.py`（2 处）的 `@jwt_required`。保留「下载密码」链路：password.json 的读写迁到新 `security/local_password.py`，下载票据签名密钥迁到 `security/signing.py`（优先 `CHACO_DOWNLOAD_SECRET`，兼容旧 `CHACO_JWT_SECRET` 与 `data/jwt_secret.txt`），`download_auth.py` 改为依赖这两者；新增 `POST /api/user/download-password`（凭当前密码换新密码，复用尝试限流），设置页「数据与安全」里的 JWT 高级安全段替换为下载密码卡片。`views/user.py` 保留 settings/数据备份/聊天表达配置/desktop-readiness 等非认证接口。
原因：单机本地应用只有一个用户，26 个受保护接口中的登录会话从未真正承担安全边界，其余接口本来就不鉴权；登录页与 JWT 只增加启动摩擦。移动端取文件、Worker 拉取文件需要的是「人工确认」，与账号登录无关，因此单独保留下载密码。
验证：`create_app()` 可启动（484 条路由，`/api/user/login` 已不存在）；无 token 时 `/api/user/settings` 与 `/api/agent/children` 返回 200；设置页可改下载密码，改后旧密码失效、新密码生效；下载票据签名/路径校验正常；`cd chat && npm run build` 通过；用 `vite preview` 打开 `/` 直接落在 `/home` 且不再出现登录页；顺带修复设置页两个既有样式问题（`.settings-stack` 的 auto 行被压缩成 50px、`background` 简写重置 `background-clip:text` 导致标题变成色块）；worker 相关测试与 `test_remote_devices`、`test_helper_workbench_e2e` 全部通过。
后续：`chat/dist-electron/win-unpacked` 里仍是旧的打包产物（含登录页），需要重新打桌面安装包才会更新；`server/.env` 里遗留的 `CHACO_JWT_*` 已无作用，可手动清理。
```

```text
日期：2026-11-17
变更：dsh-factbook 项目图谱按 Chaco ProjectGraphChart 补齐
模块：plugin/dsh-factbook
改动：图谱页新增任务/待审核/已保留/工作记忆/可见数概览条；状态筛选改为全部/待审核/已保留/工作记忆，新增类型筛选；结点详情增加工作记忆状态说明、关联事实/实体、删除节点；项目详情增加工作记忆计数；后端新增 deleteNode 与 DELETE /factbook/api/nodes/:id，memory_node_update 支持 action=delete（删除时同步 expire promoted 事实）。保留 promoted 金色高亮和 kept/promote 两层语义。
原因：Chaco 项目图谱是“项目/任务/节点 + 审核动作 + 筛选/概览”的项目台，插件之前只有基础图 + 保留/忽略，缺少 memory 过滤、类型筛选、删除和概览。
验证：13 项核心单测通过；client/api/store 语法检查通过。
后续：图谱仍用轻量 SVG，未接 ECharts 拖拽；项目/任务没有物理删除，只有节点删除。
```

```text
日期：2026-11-17
变更：dsh-factbook 接入会话 memory.md，并把长期记忆改成事实+实体/关系/属性
模块：plugin/dsh-factbook
改动：新增会话短期记忆 `memory.md`（20 条/单条 180 字/正文 3600 字/文件 6000 字，remember/revise/forget/list，按条目 hash 标记已抽取）；新增 `memory_note` 工具，短期记忆作为“助手候选”注入每轮记忆块；facts 契约改为 `domain(event|preference|resource)/text/evidence/entities/source/memory_id`，抽自短期记忆的事实 source=conversation_memory、memory_id=M-xxxx、弱候选不可 supersede 用户事实；facts 实体注册为 entities，并支持 relations/attributes（a/b 只能引用事实实体，source_fact_ids 回链事实）；新增 `memory_graph` 只读工具；经验卡增加 entities/source_fact_ids，检索加入实体重合权重，promote 事实带实体。work 结点仍从工作会话复盘（DSH 无任务包），但通过 source_fact_ids/entities 与事实链对齐。
原因：Chaco 改成“常态 memory.md + 长期 facts/实体/关系/属性”，插件之前只有事实和结点，生活/聊天抽取与工作卡没有共同证据链。
验证：13 项核心单测通过，新增 memory.md 生命周期、事实→实体/关系/属性→卡回链断言。
后续：关系和属性目前由同一次抽取模型顺带产出，未做 Chaco 式后台独立 projector；实体别名归一/跨事实合并仍简化。
```

```text
日期：2026-11-16
变更：四个内置信源插件适配插件包契约
模块：source-hub, frontend-ui
改动：bilibili/github/skills/topic_news 的 manifest 补齐 `dependencies`（B 站 yt-dlp、bilibili-api-python、qrcode，另标 ffmpeg 系统依赖；其余 requests）与 `actions` 主动作元数据；`PluginManifest` 增加 dependencies/actions 字段并正确解析、不再落进 extra；前端插件管理器对内置项「打开」改为回到固定频道页（topic_news/github/bilibili/skills），只有用户安装插件才进通用插件页。新增 `test_source_hub_builtin_plugins.py`：四插件清单字段、入口文件、依赖为数组、actions 都已实现、health 可执行。
原因：内置频道也要和安装插件用同一份契约，插件管理面板才能统一展示/启停/打开。
验证：16 个专项脚本全绿；注册表四个内置插件 ready，actions 数量 8/6/6/5。
后续：内置依赖仍由全局 requirements-source-hub.txt 提供，manifest 里的 dependencies 目前只做声明与安装包复用。
```

```text
日期：2026-11-16
变更：信源插件化 P1（本地 zip 安装/卸载/启停/私有依赖）与最小前端入口
模块：source-hub, frontend-ui
改动：注册表改为双根发现（内置 `plugins/` + `data/source_hub/plugins/`，内置优先）；用户插件用 `spec_from_file_location` 按包加载，`data/source_hub/plugin_deps/<id>` 插入 `sys.path`；新增 `plugin_installer.py`：本地 zip 安装（大小/文件数/路径穿越校验、同 id 拒绝、内置冲突拒绝）、`pip --target` 后台装依赖、状态文件、卸载（内置拒绝）、模板 zip；新增 API `/plugins/install`、`/plugins/template.zip`、`/plugins/<id>/status|enable|disable`、`DELETE /plugins/<id>`；前端信源首页加「插件」入口（安装/启停/卸载/打开/模板）与通用插件页（动作 + JSON 参数 + 结果）。`PluginUISpec` 支持 generic 模式。测试新增 `test_source_hub_plugin_install.py`（安装→动作→同 id 拒绝→卸载、路径穿越拒绝、模板内容）。
原因：信源需要按需安装、依赖隔离、不污染全局；同时保留内置频道的固定 Vue 页面。
验证：15 个专项脚本全绿；真实注册表仍只加载 4 个内置插件且 ready。
后续：用户插件尚未合并进首页“已接入信源”列表（从「插件」弹窗打开）；依赖安装进度未做前端进度条；只支持本地上传，不做 URL/市场。
```

```text
日期：2026-11-15
变更：仓库页切回银白主题，分类视图改为按更新时间排序
模块：frontend-ui
改动：`WorkspaceView.vue` 删除本地深色变量块与深色背景，改为引用 `--tech-*` 令牌，让 `silver-command.less` / `command/pages/workspace.less` 的银白材质接管；分类卡新增“最近更新”时间；分类按该分类下最新文件时间倒序，分类内文件按 `modified_at` 倒序；默认选中最近有更新的分类；`command/pages/workspace.less` 补充 `.category-recent` 样式。保留目录视图与文件管理器式操作（打开/打开位置/复制路径/移动/重命名/删除），不做站内阅读/预览。
原因：页面本地深色变量优先级高于全局银白主题，导致颜色被“锁”在深色；分类固定按配置顺序排列，最近资料不靠前。
验证：`WorkspaceView.vue` 通过 SFC 模板/脚本编译；银白相关样式由既有主题层接管。
后续：部分细节按钮仍走组件自带样式，若出现残留深色可继续在 `command/pages/workspace.less` 补覆盖。
```

```text
日期：2026-11-15
变更：删除信源仓库页的旧“收集箱”视图分支
模块：frontend-ui
改动：`SourceHubWarehouseView` 去掉收集箱/已入库切换、`isInbox` 判断和内嵌 `SourceHubInboxView`，只保留历史档案浏览；删除 `SourceHubInboxView.vue`；专题新闻的“打开收集箱”改为跳“本周报告”；信源首页“历史档案”不再带 `view=published` 查询；仓库页只按记录/文件树/预览展示，不再承担筛选、勾选和入库。
原因：本周报告页已经承接“查看缓存、勾选、推送仓库”，旧收集箱分支成为重复入口。
验证：`SourceHubWarehouseView`、`SourceHubView`、`TopicNewsView` 通过 SFC 编译；source hub digest 测试通过。
```

```text
日期：2026-11-15
变更：信源新增“本周报告”视图，选内容直接推送仓库；仓库页退为历史档案
模块：source-hub, frontend-ui
改动：新增 `GET /source-hub/materials/weekly?week=YYYY-Www`（从 materials 缓存按 ISO 周分组，返回频道、描述、条目和 pushed_at）；新增前端 `SourceHubWeeklyView.vue`（周选择、频道分组、默认勾选未推送条目、一键推送、已推送标记）；信源首页顶部改为「关注画像 / 本周报告 / 历史档案」，底部提示同步；推送沿用 digest（每频道每周一份，合并去重），成功后写 `extra.last_pushed_at` 与 `weekly_digest`；仓库页不再承担收集/审核入口，仅作历史档案浏览（旧收集箱路由保留但不再从导航进入）；README 补充本周报告流程。
原因：收集箱与已入库档案两个页面来回切换、周分组不可见、需要逐条勾选，流程偏复杂；改为在信源缓存上直接看本周报告并勾选推送。
验证：`test_source_hub_digest` 新增周报分组与 pushed_at 断言；14 个专项脚本全绿；`SourceHubWeeklyView`、`SourceHubView` 通过 vue-tsc/vite SFC 编译。
后续：周报仍是“勾选后直接生成”，没有草稿预览/编辑；旧收集箱页面仍可通过 URL 访问，需要的话可移除。
```

```text
日期：2026-11-15
变更：日程协议收口：取消/改期不再被时间闸门拦截，循环日程与中断执行可收敛
模块：schedule, task-router, task_processor, frontend-ui, AI_Receiver
改动：新增 `schedule_intent.classify_schedule_request()` 作为「新建/改期/取消」的唯一判据，`schedule_tool` 与 `action_invariants` 都改用它，闸门只对新建要求具体时刻。无 S-编号的取消/改期改为按「时刻 + 事项」在未来日程中确定性匹配：唯一命中直接操作，多解返回候选项，无解返回提示，**任何情况下都不再落成新建**。`ScheduleManager.next_repeat_after()` 统一计算「严格晚于当前时刻的第一个合法触发点」，`create_next_repeat`、`cleanup_expired` 与 tick 的 24h 过期分支共用；`schedule_service` 清理了一条从 5 月起逐次顺延、始终停在过去的僵尸循环项。每日分析状态改为 idle/running/succeeded/failed，失败写 `next_retry_at`（默认最多 2 次、间隔 10 分钟），成功才把当天标记完成。`mark_running` 记录 `execution_boot_id`/`execution_heartbeat_at`，tick 每次做租约检查：上一个进程遗留或心跳超期的 running 一律标 failed、推送「执行中断，未自动重试」且不重跑；计划唤醒执行期间起心跳线程。`process_task` 新增 `context_conversation_id` 与 `persist_blocks`：来源会话的历史与资料块快照只读装载，执行仍在隐藏的 `schedule_manager_default`，资料块不回写。计划唤醒日志统一 `schedule_run_id`，逐轮写 wake_round / wake_decision；continue 目标做规范化去重，总轮数上限固定 3（`CHACO_SCHEDULE_MAX_ROUNDS` 仍夹在 1..3）。桌面新增全局顶部通知条与 `/api/connect/schedule-events` 专用队列，日程事件不再混入聊天流；桌面只在来源会话打开时插聊天气泡，点击通知可跳转；手机端 `schedule_proactive` 补标题与弹窗。删除 `_schedule` 里已不可达的 `task_plan.operation` 读取。
原因：取消/改期被当成新建拦截或直接新建；循环日程在停机后永远追不上当前时间并静默归档；每日分析和 running 都由单次状态决定，失败即当天失效或永久卡住；后台唤醒共用 default 会话会串资料块；日程消息没有独立通知层且不按 conversation_id 过滤。
验证：新增 `server/scripts/test_schedule_intent_and_recovery.py`（分类、闸门放行、唯一/多解/无解匹配、只改日期保留时刻、running 拒改、循环追赶、每日重试、租约回收、轮数与 run_id 去重）；`test_schedule_manager_runtime.py`、`test_task_processor_base_tools.py`、`test_schedule_timeline_bridge.py`、`test_unified_scheduler.py`、`test_context_budget.py`、`test_task_processor_guardrails.py`、`test_task_processor_context_selection.py` 全部通过；`/api/connect/schedule-events` 已注册进 URL map；`cd chat && npm run build` 通过（仅既有大 chunk 警告）；`data/schedules.json` 僵尸循环项已归档到 history。
后续：判断器仍未使用 JSON Schema（现为 json_object + 枚举校验 + 失败兜底汇报）；侧效应授权仍靠执行工具/CLI 边界，日程管理器只限制 continue 不扩大原目标；`chat/dist-electron` 里的打包副本未重建，桌面安装包需要重新打包后才会带上通知条与租约恢复。
```

```text
日期：2026-11-15
变更：信源周报修复四项（增量合并、禁止自动入库、删除全文发布入口、更新文档）
模块：source-hub
改动：`publish_weekly_digests_to_chaco` 增加同周同频道 `item_id` 合并（.md 与 .json 清单同时维护），分批入库不再覆盖之前的清单；B 站生成笔记后不再自动 publish，返回 `skipped` 提示用户到收集箱勾选；Skills 的 `publish_chaco` 默认改为 False；`publish_items_to_chaco` 变为 digest-only 包装，整篇复制分支删除；`publish_archive_to_chaco` 改为写归档清单 manifest（不 copytree、不做 delivery 审核）；README 的入库路径改为 `data/chaco/source_hub/weekly/<ISO周>/<channel>.md`，说明只写描述+清单、支持增量合并、B站/Skills 不自动入库。test_source_hub_digest 增加“分批入库合并、不重复、item_count 为累计值”用例。
原因：同周第二批会覆盖第一批；B站/Skills 绕过人工选择；旧全文复制与归档 copytree 仍可被内部调用绕过新流程；文档仍是旧设计。
验证：14 个专项脚本全绿；source hub digest 测试覆盖合并与去重。
后续：仍无“周报草稿预览/编辑”步骤，当前是勾选后直接生成并写入；需要的话可加预览/编辑再入库。
```

```text
日期：2026-11-14
变更：上下文预算（模型窗口减提示词，余额分给对话与块）与 workbench_role 下线
模块：task-router
改动：`_build_current_prompt` 先用量化后的骨架提示（不含对话与块）算出占用，用 `CHACO_SUPERVISOR_CONTEXT_CHARS`（默认 128000；也可用 `CHACO_SUPERVISOR_CONTEXT_TOKENS`）减去它得到余额；对话拿余额 15%（上限 2000 字），用户消息完整保留、AI 回复按预算截断、超限先丢最旧一轮；资料块拿其余余额，超限时从最下方已展开块开始折叠（保留摘要），咨询块永不折叠；下一轮只有咨询块保持展开，其余全部回到摘要。新增 `_fit_context_blocks_to_budget`、`_build_budgeted_history`、`_consultation_block_ids_to_keep_open`。workbench_role 从 TOOL_CONTRACTS 标记 hidden、不再渲染进提示词与可选列表，同时从控制类规则中删除；handler 与兼容字段保留（`MODEL_TOOL_FIELDS` 仍接受），不影响既有调用。
原因：此前上下文没有硬上限，块一多就无界增长；调用其他角色的入口与 delegate_agent 职责重叠，先下线。
验证：新增 test_context_budget.py（折叠顺序、咨询不折叠、跨轮只保留咨询、用户完整/AI 截断、env 覆盖、workbench_role 不在提示词）；14 个专项脚本全绿；静态提示 4224 字符。
后续：模型窗口目前靠环境变量配置，未接模型元数据；块预算的字符/令牌换算按 1:1 保守估计。
```

```text
日期：2026-11-14
变更：悬浮面板负责探测、拉起并守护本机 Worker 服务
模块：chaco_worker, frontend-ui
改动：Tauri 侧新增 `WorkerService` 状态与 `ensure_worker_service` / `set_worker_autostart` 命令：先 TCP 探测面板设置的 Worker 端点，已在监听则直接使用（手动启动的服务不抢不停）；未监听且开启自动启动时按顺序尝试「可执行文件同目录的 chaco-worker(.exe) → `python -m chaco_worker`（源码 checkout 或 `CHACO_WORKER_PYTHONPATH`）→ `py -3 -m chaco_worker`」，传入地址与令牌，stdout/stderr 写应用数据目录的 `worker-service.log`；进程退出后 3s 起指数退避重启（上限 60s），正常退出（托盘退出）时 `RunEvent::Exit` 停掉自己拉起的子进程；强制结束面板进程时服务会作为独立服务继续运行。设置页新增「自动启动本机 Worker」（默认开，持久化 `panel-settings.json`，旧文件按默认 true 迁移）；首屏与连接失败时各自动尝试一次拉起，成功后再刷新，避免开机后必须先手动开服务。
原因：独立节点上没人记得手动启动 Python 服务，面板本身就是用户唯一会打开的东西；同机场景又不能抢用户自己开的服务。
验证：`cargo check` 通过；`npm run build` 通过；实机 `CHACO_WORKER_ALLOW_EMPTY_TOKEN=1 npm run tauri dev` 启动面板，在 Worker 未运行时由面板拉起 `python -m chaco_worker`，`/health` 与快照正常；杀掉子进程后由守护线程自动拉起；关闭面板后子进程退出，`worker-service.log` 有记录。
后续：未做单实例锁，同一用户启动两个面板会各自守护一个服务（后启动的会遇到端口占用并退避）；安装器层面仍建议把 Worker 打包成 sidecar 可执行文件。
```

```text
日期：2026-11-14
变更：Worker 独立运行边界审计：稳定数据目录、面板 Worker 地址可配、加防回退测试
模块：chaco_worker, frontend-ui
改动：`_default_data_root` 不再以当前目录兜底：顺序改为 `CHACO_WORKER_DATA` → `CHACO_DATA_PATH/worker` → 真 checkout 的 `<repo>/data/worker` → 独立节点固定目录（Windows `%LOCALAPPDATA%\ChacoWorker`，其他 `$XDG_DATA_HOME/chaco-worker`）；此前从别的目录启动会换数据根，`node-identity.json` 丢失，主系统看来是新设备、配对全断。面板设置新增 Worker 地址输入（默认 `http://127.0.0.1:7100`），加载时只有空值才回落默认、不再覆盖已保存地址；主系统地址与令牌文案改为可选/通用。主系统 `test_remote_devices` 的能力桩从 `caps.toolkit` 改为 `local_cli/executors`。新增 `server/scripts/test_worker_standalone_layout.py`：断言 Worker 包内无 `server.*` import、默认数据根不随 cwd 变化且 checkout 布局正确、`CHACO_DATA_PATH` 生效、面板保留可配置端点、无 `chaco-native`/`native-terminal` 残留。
原因：Worker 既与主系统同机运行，也会单独作为远程节点；任何"借用主系统源码/跟随当前目录"的假设都会在远程场景下失效。
验证：`test_worker_standalone_layout` 通过；把 worker 包单独拷到临时目录、`LOCALAPPDATA` 指向临时目录、从无关 cwd 启动 `python -m chaco_worker`，health/snapshot 正常，数据根生成在 `ChacoWorker/` 且未污染 cwd；面板 `npm run build` 通过并按 250px 宽度目检设置页；worker 相关测试与 `test_remote_devices`、`test_helper_workbench_e2e` 全过。
后续：面板仍不会自动拉起 Worker 服务，独立节点需要自己启动（或后续做安装器服务化）。
```

```text
日期：2026-11-14
变更：主系统「辅助设备」支持给指定节点发命令；修复 v2 任务两处协议阻塞
模块：chaco_worker, delegate-agent, frontend-ui
改动：`HelperDevicesPanel` 每台节点新增「发送命令」：可选执行器（节点默认或已探测 CLI）、可选空跑，Ctrl+Enter 发送；发送走已签名异步 v2 任务（`POST /api/agent/children/<id>/jobs`, `sync=false`），随后按 2.5s 轮询 `GET .../jobs/<job_id>`，展示状态、结果文本、错误与产物名；节点 `caps.allow_master_cli=false` 时直接提示去节点面板 Agent 页授权；收起面板、删除节点或组件卸载时清理轮询定时器。`chat/src/api/children.js` 新增 `submitChildJob` / `getChildJob`。节点侧 `/v2/jobs` 不再强制 `multipart/form-data`：无输入文件的 job 由 requests 把空 files 映射 urlencode 成普通表单，旧检查必然 400。主系统 `children.build_child_job_manifest` 的输出预算默认值从 2 GiB 改为 Worker 的 `MAX_JOB_BYTES`（50 MiB）并统一 clamp——此前任何未显式指定小预算的任务都会被 Worker 以 `output max_bytes out of range` 拒绝。节点能力徽章从 `toolkit` 改为执行器列表，并新增「主系统调用未授权」标记。
原因：节点执行已换成本机 CLI，主系统需要一个能给指定节点下达命令且能看结果的入口；原有远程工作台是同步请求 + 120s 超时，跑不了几分钟级的 CLI 任务。
验证：新增 `server/scripts/test_worker_remote_command.py`：真起 Worker 子进程，`children.submit_child_job` 返回 202 → 轮询 → `succeeded`（dry-run），未授权时任务 `failed` 且错误含「未允许主系统调用 CLI」，授权后 `node-info caps.allow_master_cli=true`；`test_worker_local_cli_executor`、`test_worker_http_smoke`、`test_worker_bind_security`、`test_worker_dry_run`、`test_worker_file_v2`、`test_worker_workspace`、`test_remote_devices`、`test_helper_workbench_e2e` 通过；`cd chat && npm run build` 通过。
后续：节点同一时刻只跑一个任务（`max_concurrent_runs=1`），并发下发会返回 worker_busy；旧「远程协作工作台」仍是同步发送，长任务建议改用「发送命令」。
```

```text
日期：2026-11-14
变更：Worker 节点改为调度本机 CLI 执行任务，移除内嵌 agent_toolkit
模块：chaco_worker, delegate-agent, frontend-ui
改动：executor 不再 import `server.app.core_tool.agent_toolkit`，新增 `chaco_worker/local_cli.py` 承载 dsh（deepseek_harness）/codex/claude 三支无头执行器：固定命令模板、NDJSON 解析、超时、整棵进程树终止；执行器选择顺序为「payload.cli_id → manifest permissions.allow_cli → 面板默认执行器 → 已安装顺序」，`dsh` 作为 `deepseek_harness` 的别名。worker-file/v2 签名 manifest、输入 hash、输出上限与沙箱目录不变，只是沙箱内跑的是 CLI（cwd=任务根目录，CLI 自身 workspace-write）；`allow_shell` 不再能关掉 shell 工具，权限语义改为「CLI 自己的沙箱 + 任务目录写边界」。主系统签发任务默认需要设备侧同意：面板 Agent 页新增「允许主系统签发的任务调用本机 CLI」，写 `data/worker/panel-config.json`，环境变量 `CHACO_WORKER_ALLOW_CLI` 只作默认值。面板 Agent 页重做为「本机执行器（设为默认 / 开终端）+ 在本机跑（选 CLI 输目标，本机直接派发，不走主系统签名）+ 协同任务（状态、执行器、输出，运行中 2.5s 轮询）」。删除 chaco-native / `chaco-worker agent repl` / `/v1/panel/native-terminal` / Rust `open_local_agent_terminal`；终端统一由 `/v1/panel/executors/terminal` 用 Worker 探测到的绝对路径打开。删除 `runtime/bootstrap.py` 与 bundle 的 vendor toolkit，节点不再需要主系统源码即可启动；`WorkerConfig` 自行解析数据目录（monorepo `data/worker` 或 `cwd/data/worker`）。RunStore 重启后可恢复 `wjob-*` 任务记录；取消接口改为真正终止 CLI 进程树。面板 webview 与 loopback Worker 跨源，`create_worker_app` 新增面板来源 CORS 白名单（`tauri.localhost` / `localhost` / `127.0.0.1` / `::1`，回显 Origin，非白名单不回 CORS 头），preflight 由 Quart 自动 OPTIONS 处理。node-info caps 用 `local_cli` / `executors` / `allow_master_cli` 取代 `toolkit` / `native_cli`，`cli` 列表保留给主系统分发参考。
原因：节点应复用设备上已安装的 CLI 及其自有模型凭据，而不是再打包一份主系统 agent 内核；面板也需要能在本机直接派活，而不只是展示主系统签发的任务。
验证：`server/scripts/test_worker_local_cli_executor.py`（三个解析器、stub CLI 全链路、签名任务、同意门禁、超时）；`test_worker_http_smoke.py`（面板 CORS preflight 与外来 Origin 不回 ACAO、执行器列表、默认执行器、授权开关、本机派发、快照）；`test_worker_bind_security.py`、`test_worker_dry_run.py`、`test_worker_file_v2.py`、`test_worker_workspace.py` 通过；面板 `npm run build` 通过；`src-tauri` `cargo check` 通过。本机已探测到 dsh、codex、claude，但未做真实模型长任务。
后续：CLI 会话续跑（codex/dsh `--session-id`）未接，每次任务都是新会话；`allow_shell` 的旧语义若还有调用方依赖，需要在主系统侧同步说明。
```

```text
日期：2026-11-11
变更：补齐任务包/咨询/Scout 回归并修复审查发现
模块：task-router, delegate-agent, project-memory
改动：任务包场景测试改为“紧耦合 PPT+演讲稿可共用一个成果包”；task_io 增加 success_criteria_source（provided/generic/generic_fallback），通用兜底在 TASK.md 中明确标注；咨询 consult_kind 读取请求值，测试改为按主管会话验证线程隔离与咨询简报不含其他会话历史；修复 Context Scout fake DB 的新过滤参数；Scout 经验召回补“剪片/剪辑、演示文稿/PPT、配音/音频”等轻量别名，解决自然语言漏检；新增 test_memory_unified_flow 覆盖 Profile 优先级、project_review 隔离、Source Eval、通用验收标记和经验别名。
原因：上一轮改动的主干方向正确，但存在测试未更新、咨询类型硬编码、通用验收兜底静默、Scout 词面漏检等回归。
验证：test_context_scout、test_delegate_consultation、test_supervisor_scenarios、test_memory_unified_flow、test_memory_vector_integration、test_package_matching、test_stable_task_packages、memory quality/safety/reference、task_memory_vector、source routing、guardrails 全部通过。
后续：Scout 经验召回仍是词面+别名，不是通用语义；跨项目经验最终仍以任务包正式召回为准。
```
```text
日期：2026-11-11
变更：统一任务包语义、隔离项目咨询、补齐执行上下文并清理跟进缓存死代码
模块：task-router, delegate-agent, project-memory
改动：任务包定义改为围绕明确成果协作，拆包按关联度、复杂度、独立验收能力和协作收益判断；functional_scope 改为成果用途域，默认交付与验收补充为可核对描述。续包从磁盘恢复稳定契约，防止元数据随轮次 query 漂移。咨询支持独立的 consult_context 简报，咨询原生线程按主管会话隔离，历史不跨项目混用。Scout 对已审核经验索引做低预算候选探测，不再要求先命中工作类型词；执行经验仍按最终任务包扩展召回，已投影到工作记忆的同源节点会在执行上下文中去重。本轮全局约束与项目护栏写入 CURRENT_TURN.md，确保执行 CLI 实际可见。删除 RecentWorkContext 的弃用空操作及不可达逻辑，保留同文件中的 conversation Block 状态存储；同步更新任务路由、调度和图谱文档。
验证：未运行测试；同日的补齐回归见下一条。
```

```text
日期：2026-11-10
变更：统一记忆探测/检索审查修复：Profile 优先级、统一评分、作用域与执行期注入
模块：search-knowledge, project-memory, task-router
改动：Query Profile 的显式 intent_hint 优先；retrieval query 变化时重新解析 intent/time，不再沿用 Scout 的旧时间窗；Scout 补 life-data 意图标记。语义事实统一 0..1 评分：role/stability 并入 semantic_fact_relevance_score，Full Retrieval 不再二次加 resolution bonus；实体扩展改用同一 relevance 公式。core profile 排除 project_review，防止项目局部约束全局化。Source Eval include_memory=False 时从 association/snapshot 剥离 memory。probe 支持 time_scope 并补 effective strength；全局约束查询上限 160→500；新增 final_rerank 过滤后诊断；任务包 CURRENT_TURN 增加执行期轻量工作记忆（4 偏好/相关实践/资料指针）。
原因：审查发现 confirmed preference 被 proposed plan 压过、显式 intent/新查询时间被 Profile 覆盖、project_review 可进入全局 core、Source Eval 仍写 memory snapshot、任务执行期轻量记忆未接线。
验证：新增 test_memory_unified_flow.py 3 项回归；test_memory_vector_integration 由失败转通过；context scout、memory quality/safety/reference、project graph/review、lightweight preference、local index、package matching、stable task packages、source routing、guardrails 均通过；检索 300 条事实平均约 14ms。
后续：引用加强仍按 memory block 级，不是 item 级；RecentWorkContext 死代码未删；Scout 仍会做一次独立 encoder 调用，首次加载 embedding 的延迟需在实际部署观察。
```
```text
日期：2026-11-10
变更：审计节点改为“每个项目一个固定审计会话”（非调度）
模块：task-router, delegate-agent
改动：审计会话 ID 由 `__auditor__:<项目会话id>` 派生，每个项目独立且固定；审计线程以模块工作区为只读根目录（可读该模块所有包），不再使用全局共享审计线程；审计不走调度实例池、不复用执行会话，因此同一 CLI 也不会自审。`audit_target` 增加 `module_workspace`；提示词补充模块工作区路径。场景测试新增“审计会话按项目隔离”断言与 `module_workspace` 断言。
原因：全局共享审计会话会把不同项目混在一条对话里，也会占用调度实例；按项目固定会话更符合“项目指定 CLI 的固定审计会话”的要求。
验证：13 个专项脚本全绿；场景测试断言 audit_target.module_workspace 等于项目工作区、不同项目审计会话不同且不等于执行会话。
后续：审计 CLI 仍是全局配置，暂不支持每个项目单独指定；审计用全局锁串行，跨项目审计会排队。
```

```text
日期：2026-11-10
变更：调度新增审计节点（只读、全局配置、模型自决），咨询结果本轮前置并打开；任务包语义改为"模块内工作项"
模块：task-router, delegate-agent
改动：新增 delegate_agent 的 operation="audit"（audit.py）：全局策略 policy.auditProvider 指定审计 CLI（默认 codex，提示词不含模型名）；审计线程以任务包目录为只读工作区，按包内 requirements/success_criteria/constraints 与本轮 query 核对产物，返回 pass/needs_fix/blocked + checklist + issues，不改产物；审计需 package_id，找不到包/目录或 CLI 不可用时返回明确失败。提示词新增「审计」：只在有真实产物、即将交付时调用，问答/纯规划/琐碎改动不审，每阶段最多一次；needs_fix 时主管自动在同一任务包派修复轮（问题写进 requirements），修完最多复审计一次。任务包语义从"一个最终产物"改为"一个会话=项目模块，任务包=模块内工作项，可多轮多产物"；deliverables 改为预期产物清单，success_criteria 才是硬验收。咨询结果登记为 data block 并前插，且本轮自动标记已读（无需再 check）；跨轮恢复为摘要。docs/decision-spec 同步更新（审计节点、校验矩阵、包语义）。
原因：工程工作不可能把所有代码塞进一个"产物包"；交付前需要按用户已知标准做一次独立核对；咨询建议长文此前只以 160 字摘要出现在提示词里，主管用不上。
验证：13 个专项脚本全绿；新增场景测试覆盖"审计 needs_fix → 同包自动修复"和"咨询块前置且本轮打开"；静态提示 3573 字符。
后续：审计的调用时机与"自动修"仍靠提示词（未做代码强制）；auditProvider 暂无前端设置项，只能在 delegate 配置里改；审计与创作共用同一 CLI 时"自审"标准偏松，后续可讨论。
```

```text
日期：2026-11-08
变更：提示词与上下文瘦身（两步），并补场景化回归测试
模块：task-router
改动：第一步压缩静态提示 5428→3284 字符——工具表改为一行一个工具（字段在签名里，规则只保留在正文对应章节）、示例收敛为 3 个信封（新建包执行/续包/追问）、合并收尾与前置校验、去掉重复表述；第二步压动态上下文——执行步骤改为一步一行且只给最新一步保留 query（8 步 2599→1442）、智能体清单 463→166、任务包清单 125→77/包、已读资料上限 6000→4000、最近对话 1200→800、资料块最多 8 块、可用文件最多 10 条。新增 test_supervisor_scenarios.py：用真实 process_task 跑四个真实任务场景（PPT+演讲稿两包、简单问答、缺信息先追问、续包复用 package_id），只替换模型与 CLI 执行，包创建/工作区/清单走真实代码。场景测试暴露并修复了一个闸门过严问题：同轮第二次 delegate_agent（新产物）会被"重复执行"闸门误判成重复，现在只有续同一包且 query 相同、或无包重复才收口，新产物与新的续包增量放行。
原因：静态提示与动态状态叠加后单轮上下文偏大；原测试多为单点断言，无法发现"两个产物被闸门拦掉"这类流程级问题。
验证：13 个专项脚本全绿（含新增场景测试与既有契约/闸门测试）；静态提示 3284、智能体清单 166、任务包行 77、8 步执行历史 1442。
后续：还可继续压缩（如 think 只给最新一步、资料块摘要进一步截断），但需先看真实任务表现。
```

```text
日期：2026-11-07
变更：规范化主管决策逻辑，并补一份"提示词为准、代码只做校验"的决策规范
模块：task-router
改动：按七步状态机重写静态路由提示——对话/任务判定 → 五维追问 → 调研分级 → 续包/新包 → 交接 → 控制类 → 收口；把追问收敛为"目标、产物与验收、材料与路径、约束与偏好、权限与风险"五维一次问齐；明确工作区与文件入口（主管+toolkit 共用 supervisor、CLI 用会话工作区、悬浮窗文件落 materials/inbox、交给 CLI 走 package.materials）；明确一包一产物、续包只传 package_id、执行器不提问、同包串行不同包并行；把"被前置校验改判"与"后台完成待转达"写成显式规则。新增 doc/modules/task-router/decision-spec.md：决策模型、五维追问、调研分级与上限、任务包与协作规约、代码校验矩阵（哪些由代码兜底、哪些只能靠提示词）。
原因：提示词经过多轮增量修改，决策顺序、追问标准、调研程度、包与交接规则散落在多处，模型容易跳过步骤或重复调研；需要一份可对照的规范。
验证：提示词 5428 字符（契约测试上限 6000）；12 个专项脚本全绿，其中提示词契约测试与 role_builder 提示词测试通过。
后续：调研上限（资料包 1 个、≤2 轮）目前只靠提示词；检索类重复调用也未做代码拦截，若线上出现重复检索再补结构化校验。
```

```text
日期：2026-11-06
变更：悬浮窗支持拖拽投递到主管目录；CLI 会话工作区移出仓库浏览范围
模块：frontend-ui, task-router, delegate-agent
改动：Worker 面板（主系统模式）接入 Tauri onDragDropEvent：拖入的文件按本地路径提交主管新增的 `/api/workspace/desktop-panel/import-paths`，复制到 `主管暂存区/materials/inbox/panel/`，自动切到文件页并定位该目录；远程站点模式仍走原来的快捷方式拖拽；tools 页拖入 markdown 仍用 FloatMD 打开。CLI 默认会话工作区从 `data/chaco/workspaces` 挪到 `data/workspaces/<cid>`（不在 chaco 仓库内），面板仓库浏览因此看不到 CLI 工作区；清理了仓库下残留的 test workspace。上传按钮与拖拽都只写主管目录。
原因：平台 Web 端没有上传，悬浮窗需要直接接收文件；CLI 工作区是用户项目目录，不应该出现在主管仓库浏览里。
验证：面板 `npm run build`（vue-tsc + vite）通过，dist 已重建；12 个后端专项脚本通过；默认工作区路径测试改为校验 data/workspaces 且 passed。
后续：拖拽目前只支持主系统模式；单次最多 30 个文件、单文件 256MB；同名文件按时间戳改名。
```

```text
日期：2026-11-06
变更：Worker 面板（主系统模式）文件页支持仓库内文件夹切换、文件图标与主管目录快捷入口
模块：frontend-ui, task-router
改动：主管 `/api/workspace/desktop-panel/files` 支持 `path` 参数（校验必须落在 chaco 仓库内），返回 `path/parent/directories/dir` 供面板导航；scope 按钮改为路径快捷方式（全部/资料/笔记/信源/临时/收件/主管目录）；文件页新增路径栏与上一级、文件夹卡片、按扩展名的文件图标；上传入口只保留「上传到主管工作目录」，不提供任意位置上传；Worker 面板重建 dist 通过。仅做主系统模式，不动远程站点模式。
原因：面板文件区原本只能在固定 scope 平铺浏览、没有文件夹层级，也找不到主管工作目录；上传与找文件需要明确分工。
验证：面板 `npm run build`（vue-tsc + vite）通过；`_list_workspace_files` 以 directory=supervisor 实测返回 selected_dir=supervisor；12 个后端专项脚本全绿。
后续：悬浮窗拖拽仍未接（Tauri onDragDropEvent + 按路径上传端点）；上传仍会在 temp/worker_uploads 保留一份用于交付登记。
```

```text
日期：2026-11-06
变更：主持工作区收敛为唯一共享目录，Worker 面板上传落到主管暂存区，清理旧测试数据
模块：task-router, delegate-agent
改动：toolkit 的工作区改回主管共享工作区 data/chaco/supervisor（所有会话共用），保留全局读与复制；交给 CLI 时仍通过 package.materials 在开轮时复制进会话工作区，不要求 toolkit 直接写外部目录。Worker 面板上传/拖入的文件在原有 temp/worker_uploads 落盘之外，再复制一份到「主管暂存区/materials/inbox/<worker>/」，并在返回体里给出 supervisor_inbox_path，供 toolkit 直接读取。提示词更新：toolkit 是主管直接使用的文件助手（全局读、解析 PDF/Word/Excel/PPT/图片、复制进暂存区、不创作）；用户从悬浮窗拖入的文件落在暂存区 inbox；交给 CLI 走 package.materials。删除 data/conversations 下全部旧会话与 data/chaco/supervisor/_tasks 下两个旧测试包（用户确认为测试数据）。
原因：主管/toolkit 的工作区应是一个共享目录，而不是每会话一份；平台 Web 端没有文件上传，需要一个明确的文件入口；旧测试会话与旧包会干扰新的会话工作区模型。
验证：12 个专项脚本通过；提示词拼装（5348 字符）通过契约测试；数据清理后 conversations/_tasks 均为空。
后续：悬浮窗拖拽前端尚未接（Tauri onDragDropEvent + worker 按路径上传端点 + 面板重建）；chat_history.db 未删除。
```

```text
日期：2026-11-06
变更：新建会话时选择工作区（不选用默认），并加入调研/分工的复杂度决策规则
模块：task-router, frontend-ui
改动：会话工作区改为在新建会话时选择，取消或没有 Electron 目录选择器时使用默认目录 `<chaco data>/workspaces/<cid>`（ensure_conversation_workspace）；会话设置记录 workspace_source=user|default，GET 接口返回来源；派发不再因缺工作区阻塞（保留 workspace_required 作为极端兜底）。前端新建话题时弹出目录选择，取消即默认；任务面板显示会话工作区并可更换。提示词新增「调研与分工」：资料够就直接派工；复杂且做法不确定先 consult 一次；缺资料先建资料收集包（toolkit 或 CLI）；资料齐了再按产物拆交付包；consult 每轮最多一次、资料包最多一个、调研不超过两轮。路由提示上限从 5000 调到 6000（规则增多），对应契约测试同步。
原因：工作区应在会话建立时确定，而不是等到派活才阻塞追问；复杂交付需要明确"先调研到什么程度"，避免主管要么盲目开工、要么无限调研。
验证：12 个专项脚本通过；test_package_matching 改为验证默认工作区/用户工作区、包落在工作区 _tasks、provider 绑定；三个前端 SFC 编译通过；提示词冒烟包含新章节。
后续：浏览器模式（无 electronAPI）目前跳过选择器，需要时可补站内目录输入弹窗；默认工作区目录建议后续加清理策略。
```

```text
日期：2026-11-06
变更：会话工作区与任务包位置调整：CLI 在会话工作区执行，任务包放进工作区 _tasks 供所有 CLI 共用
模块：task-router, delegate-agent, frontend-ui
改动：新增会话级工作区（data/conversations/<cid>/conversation.json 的 workspace_dir），一个会话一个目录、所有 CLI 共用，前端任务面板可「选择目录/更换」；任务包根目录从主管工作区迁到 <会话工作区>/_tasks，CLI 在自己 cwd 下即可读到包；未设置工作区时 delegate_agent 返回 status=workspace_required，提示词在状态区显示会话工作区并在未设置时要求主管先追问；provider 绑定改用会话工作区，toolkit 的 work_dir 改为会话工作区（保留全局读、复制入工作区）；启动恢复扫描改为遍历各会话工作区；回收站/删除接口按会话工作区解析；提示词明确「一个包 = 一个最终产物」「主管/toolkit 用主管暂存区」「CLI 用会话工作区」。
原因：CLI 工作区此前被固定在主管工作区，用户无法指定；任务包放在主管工作区，CLI 在自己的目录下看不到；一个包塞多个产物导致任务边界不清。
验证：12 个专项脚本通过；test_package_matching 新增「未设置工作区拒绝派发、包落在 <workspace>/_tasks、provider 绑定到会话工作区」用例；面板 SFC 编译通过。
后续：toolkit 的「只复制/读、不创作」目前靠提示词约束，工具白名单尚未收紧；旧包仍在主管工作区，可按需迁移；前端工作区选择需要一次真机确认。
```

```text
日期：2026-11-06
变更：补完任务包队列残留：启动恢复、后台完成通知、延迟删除与回收站、载荷清理
模块：task-router, delegate-agent, frontend-ui
改动：应用 before_serving 钩子调用 delegate_agent_service.resume_pending_queues() 扫描并恢复重启前遗留的队列，首次调度仍保留兜底扫描；无等待者完成的后台轮次写 queue_notice，主管提示词的任务包清单以「后台完成（待转达）」呈现，本轮结束后清除（_flush_queue_notices）；运行中删除任务包改为 active→deleting→deleted 三态，当前轮 finalize 时才移入 _tasks/.trash，deleting 状态禁止开新轮次并取消排队项；新增回收站列表/恢复 API 与面板「回收站」展开、恢复按钮；队列行记录 payload_bytes，请求进入终态即删除载荷文件，避免 queue/ 无限增长。删除 recent_work_context.render_routing_hint 死代码。
原因：队列虽然持久化，但重启后无人继续；后台完成的轮次没有回到对话；运行中删除只能报 409；回收站只有文件没有入口；每次入队都把 12k/块的正文留在 queue 目录且从不清理。
验证：12 个专项脚本通过；test_package_matching 新增延迟删除与回收站、后台通知与载荷清理、提示词只回显一次通知三组用例。
后续：回收站暂未做按时间自动清理；前端改动需要一次页面确认；阻塞式队列仍会长时间占用主管全局锁。
```

```text
日期：2026-11-14
变更：dsh-factbook 对齐 fact-only 抽取契约，并用事实/实体把经验卡接回新链路
模块：plugin/dsh-factbook
改动：每轮 facts 改为 `domain/text/evidence/entities/locator/supersedes_id`，不再让模型填 kind/type/role，内部 role 由程序推断；facts 存 entities/entity_refs 并加入倒排索引；work 结点增加 entities/source_fact_ids；applyExtraction 把 nodes.source_fact_indexes 映射为本轮 fact id；经验卡新增 entities/source_fact_ids/promoted_memory_id，检索加入实体重合 0.05 权重；promote 生成的 work 事实带 node 实体。输入仍保留 DSH 特有的 work 结点候选（Chaco 是任务报告/work_notes，这里没有任务包，只能从工作会话复盘），但 facts 与 nodes 通过 source_fact_ids/entities 形成证据链，不再混成同一层。
原因：Chaco 这轮把抽取改成 facts-only，life/chat 走 domain+entities；插件旧的 kind/content+nodes 混合契约会让生活事实无法按实体关联到 work 经验卡。
验证：12 项核心单测通过，新增 fact→node→card 的 source_fact_ids/entities 回链断言。
后续：实体关系投影/别名归一未接；work 结点仍来自每轮复盘，不是任务报告。
```

```text
日期：2026-11-10
变更：dsh-factbook 对齐 Chaco 项目图谱与工作/生活记忆边界
模块：plugin/dsh-factbook
改动：项目图谱改为“项目 → 工作会话 → 结点”的审核流，结点类型对齐 decision/effective_practice/innovation/user_preference/work_lesson/risk/followup/artifact；新增经验卡 read model（title/applicable_when/recommended_practice/risk_boundary/evidence/domain/support_count），从 kept 结点派生，按卡片/领域/项目画像重合度检索，对应 Chaco 的 ReasoningBank 式经验卡；保留（kept）已生成卡并可跨项目召回，“加入工作记忆”（promote）再生成 memory_domain=work 的 confirmed 事实并给卡加信任分；user_preference 只投影工作记忆、不生成卡；followup/artifact 两者都不进；忽略/移出会 expire 对应工作记忆事实。直接 work 抽取收紧为四类（长期约束、协作/沟通偏好、交付/验证偏好、AI 使用习惯），必须有用户原话，项目技术栈/单文件/步骤/命令流水/一次结果只能进结点；chat 模式抽生活/人物/资源，resource 存 locator 指针。memory_node_update 增加 keep/promote/unpromote/ignore/update。
原因：此前 kept 直接进入跨项目经验，且没有经验卡格式，无法按“相似场景”排序；直接 work facts 也没有边界，容易把项目细节写成长期偏好。
验证：12 项核心单测通过（新增经验卡字段/长度、keep 生成卡、promote 加信任并生成工作记忆、unpromote 降信任、followup 不可 promote）。
后续：尚未接任务包 work_notes/结构化报告的候选节点导入；图谱页 promote 按钮需刷新验证。
```

```text
日期：2026-11-10
变更：dsh-factbook 搬入 Chaco 本地派生索引与批量写/冲突安全优化
模块：plugin/dsh-factbook
改动：事实检索新增可重建的内存倒排索引（canonical 仍为 store.json，启动时重建、写入时增量更新，不依赖 SQLite/向量服务），BM25 只对 query token 命中的候选打分，不再每次全表分词；一次抽取的 facts/nodes 用 beginBatch/endBatch 合并为一次 JSON 落盘；supersede 收紧为“新事实必须来自用户证据且旧事实未 pin”，自动 proposed 槽位候选不能覆盖 confirmed；strength<0.2 的未 pin 事实按 dormant 不进入检索/注入。对应 Chaco 这轮把检索从外部向量服务换成可重建本地索引、事实冲突只允许用户原话失效旧事实、批量落盘的逻辑。
原因：全表 BM25 在 5k 事实时约 70ms/次，且每轮最多 5 次全量 JSON 写；Chaco 的本地派生索引思路能直接消掉这两个主要扩展瓶颈，且不增加 Docker/原生依赖。
验证：8 项核心单测通过（新增倒排索引更新、proposed 不覆盖 confirmed、批量落盘三组）；合成 1000/5000 条事实基准：查询 17ms→4.4ms / 70ms→7.2ms，批量 5 次写入 26.7ms / 90.5ms（优化前约 80/240ms）。
后续：未搬 sqlite-vec 语义向量（DSH 侧没有 embedding provider）；kept 结点仍是词面检索；实际引用加强尚未接。
```

```text
日期：2026-11-06
变更：dsh-factbook 完成 M3 界面并替换本地记忆插件
模块：plugin/dsh-factbook, desktop-profile
改动：新增同源 `/factbook/api`（bootstrap/mode/facts/projects/graph/nodes）与会话客户端 bundle；会话头改成三档滑块“工作 / 关 / 聊天”，关档跳过抽取与注入，项目不再手填、直接由当前工作区 cwd 派生（同一工作区共用一个项目）；右下角悬浮事实面板可收起、搜索、改状态/文本；项目图谱改挂 `conversation.view`，与“对话 / 刷过的视频”同一行顶栏标签（不再有侧栏/左下角入口），页面支持项目选择、状态/搜索筛选、缩放、会话与结点详情、结点保留/忽略/改文本、项目状态；修客户端样式热重载：`ensureStyles()` 每次覆盖同一个 `<style>`，避免新 DOM 继续使用旧 CSS（实机出现未样式化按钮与图谱页）。desktop profile 移除 dsh-memory-palace，装入 dsh-factbook@0.3.0。
原因：界面是事实簿的核心卖点；旧记忆插件和新插件同时注入会重复吃 token，测试期先只保留事实簿。会话头弹项目选择太重，项目本来就应由工作区决定；图谱只有画布没有操作，无法承担项目管理。
验证：node --test 5 项核心用例通过；真实 API 核对 projects/graph 返回 Chaco 工作区项目；真实工具验证 work/off/chat 三档与项目显隐；桌面端 UI 需刷新/重启后人工确认。
后续：刷新后检查三档滑块、悬浮面板、顶栏项目图谱标签；M4 再做强度/冲突加固与真实会话抽取质量校准。
```

```text
日期：2026-11-06
变更：新增 dsh-factbook 轻量记忆插件 M1/M2
模块：plugin/dsh-factbook
改动：新建独立插件（不占用项目名），JSON store + 中文 BM25 + 事实/项目/会话/结点工具；会话级默认、工作级才进项目图谱；turn/end 一次抽取 facts（工作级加 nodes），pre-step 注入相关事实与 kept 经验，core 约束/偏好走 system prompt section；项目可见性由“至少一个 work 会话”派生。
原因：把 Chaco 的事实记忆压成可安装的 DSH 插件，去掉 Milvus/实体图/episode/意图分类等重设施，保留事实状态、证据、强度衰减和跨项目经验复用。
验证：node --test（9 项）覆盖精确去重、槽位替换、半衰期、中文检索、项目可见性、kept 经验检索、抽取应用与注入文本；尚未装到宿主做真实会话验证。
后续：M3a 悬浮事实面板 + 对话/项目图谱顶栏页 + 会话头模式开关；M3b 经验自动注入已接但需真实会话验证。
```

```text
日期：2026-11-06
变更：同包排队改为"执行完再返回"，并开放后台 CLI 的实时终端流
模块：task-router, delegate-agent, frontend-ui
改动：delegate_agent 遇到同包繁忙不再立即回执 queued，而是入队后同步推进该包 FIFO，直到本次请求真正执行完并返回执行结果；只有超过 DELEGATE_QUEUE_DRAIN_TIMEOUT_SECONDS（默认 1800s）才回执 queued 并交给后台 worker 继续。新增 _drain_queued_request / _queued_request_row / _ensure_queue_recovery_started（进程内首次调度扫描残留队列并恢复）。前端 ScheduledAgentThreadPanel 取消对 CLI 跳过 SSE，后台 CLI 运行的终端流与 toolkit 一样实时回放。删除 recent_work_context.render_routing_hint 死代码。提示词把 queued 的语义改为"仅等待超时时出现"。
原因：异步排队完成后没有回到对话，用户拿不到结果；前端已有终端面板与 SSE 数据源，把等待过程可视化后就可以直接阻塞到执行完成，不再需要额外的完成通知通道。
验证：12 个专项脚本通过；test_package_matching 中队列用例改为断言"调用方拿到执行结果而不是排队回执"。
后续：阻塞期间主管全局调度锁被整段队列占用，多会话并发会被拉长；超时转后台的那部分仍无对话内通知；终端面板仍需用户打开任务包才可见。
```

```text
日期：2026-11-06
变更：清理调度命令的死键，执行闸门与检测器分家
模块：task-router
改动：删除无效的模型字段与内部键——delegate_agent 的 context/file_names/files 死读、web_capability 的固定 mode、retrieve_context 的不可达 limit、role_builder 的 params.query、check 的恒定 include_data、workbench_role 的空值 role/run_id、schedule 的重复 kind、prepared 上永不触发的 source/package/package_id 投影；删除 _prepare_task_plan_for_execution 里 10 处 pop 已不可能出现的旧字段（file_mode/delivery_mode/ui_event/mode/target/reason/execution_strategy/operation/kind）与 _resolve_module_block_ids 的不可达 schedule 分支、_build_current_prompt 的无槽位 user_input 参数。final_answer 去掉 used_memory_ids（模型看不到 memory id，永远填不对），记忆引用回归"按实际携带的 block 推导"。执行闸门从 route_guardrails 拆到 action_invariants.py，只保留三条不变量（日程时刻、主机文件范围、同轮重复执行），删除 retrieve_context→delegate_agent 的关键词改判与 ROLE_CREATED 特判，字段清洗职责交回白名单；route_guardrails 只留检测器库。operation 保持必填但提示词注明省略时的默认值（execute / list / refine）。
原因：一年多轮改动累积了大量"看着在防护、其实打不中"的键与 pop，既误导改代码的人也掩盖真实契约；闸门里混入按关键词的重路由，与提示词打架且误判，且与检测器混在一个 1600 行文件里难以评估影响面。
验证：12 个专项脚本通过（含新增 test_package_matching 与 test_memory_reference_trace）；guardrails 测试同步改为断言"闸门不再做语义重路由"。
后续：路由检测器与 source_eval 的标记表仍有重复，后续可抽到共用模块。
```

```text
日期：2026-11-06
变更：事实级软遗忘、四类记忆意图与模型冲突裁决
模块：search-knowledge, task-router, frontend-ui
改动：memory_facts 新增 strength_base/strength/reinforcement_count/last_reinforced_at/pinned，读时按半衰期衰减（默认 60 天，可配），实际回答引用时 +8% 基础强度，strength<0.2 标 dormant 且不注入任务包；实体权重衰减不再删除实体（保底 0.05）；意图从 7 类收敛为 fact_recall/episode_recall/state_followup/life_data_lookup 四类，旧值保留兼容映射，路由检测器与检索层同步；新增 fact_reconciler，在日结后用模型判断新事实是否 contradicts 旧事实，仅当新事实来自用户原话且旧事实未 pinned 时把旧事实置 expired；事实卡新增强度/有效期 chip。
原因：旧遗忘只作用在实体引用权重，无法表达事实层“记得多牢”；7 类意图层映射重叠、扩展成本高；手动可改事实，但模型抽取的新事实缺少推翻旧事实的通道。
验证：新增 test_memory_fact_strength（强度默认值/衰减/加强/pin/冲突失效）；intent resolver、quality packets、safety、bulk upsert、daily catchup、memory chain、reference trace、project graph、life bridge、guardrails、context selection 通过；前端 npm run build 通过。
后续：半衰期与 dormant 阈值需用真实使用数据校准；冲突裁决暂只失效不合并，且每日限 6 条；角色卡下一轮再做。
```

```text
日期：2026-11-06
变更：新增记忆系统跨模块设计总览
模块：search-knowledge, project-memory, memory-scope-policy, task-router, agent-workbench
改动：新增 doc/memory-system.md，把会话抽取、日结固化、项目图谱投影、检索选层与打分、memory_packet、任务期轻量注入、本轮引用回显、作用域与策略、性能基线和已知局限合成一张全图，并按当前代码核对阈值与状态机；project-index 增加记忆系统入口。
原因：记忆设计分散在 5 个模块文档，缺少从写入到引用回显的端到端视图，评审或对外说明时需要来回拼。
验证：逐项对照 session_entity_extractor、daily_relation_extractor、knowledge_agent、lightweight_context、project_memory、policy_manifest 与前端事实卡；文中引用的代码路径均存在。
后续：补充真实对话抽取样例，并给事实卡增加证据短句与来源详情。
```

```text
日期：2026-11-06
变更：任务包成为唯一执行身份：智能体点名、包/轮次匹配、同包排队、执行进展落盘
模块：task-router, delegate-agent
改动：主管可点名智能体（delegate_agent.agent，取自提示词里的「可用智能体」只读清单），仍不能点名会话，名字失效或未启用时回退 auto 并记录 agent_note；package 契约新增 functional_scope（功能范围），写入 TASK.md 并在提示词的「最近任务包」清单回显（package_id、标题、功能范围、绑定智能体、状态、最近一轮）；新增 package_matcher，用实体重合（文件/标识符/日期）+ 字符 2-gram + 本地 embedding 语义做确定性打分，主管未给 package_id 时先查重再决定续包，续包前挑最相似历史轮次作为「本轮参照轮次」，结果写进 selection_meta；CURRENT_TURN.md 增加最近 5 轮摘要、参照轮次与进展记录路径，新增 progress/<turn_id>.md 由执行器逐阶段追加，协议升到 v5 并明确「同一会话可能服务两个包、不要假设记得上一轮」；package.json 的轮次记录补 result_summary；同包第二次推进不再直接报错，改为在存储锁之外排队等待（180s）；CLI 实例达并发上限后复用空闲实例（标记 shared_across_packages）而不是失败。
原因：主管只能看到包的 id/标题/状态，无法判断该续哪个包、也看不到已绑定的智能体，导致同一目标反复新建包与新 CLI 会话；包内只有当前轮次，中断或换执行器后无法快速接上；同包并发推进直接报错，用户请求被拒绝。
验证：11 个专项脚本通过，新增 test_package_matching 覆盖相似度打分、包级查重、参照轮次、同包排队、智能体回退与实例复用；提示词拼装与包清单渲染用真实工作区数据核对通过。
后续：等待中继（排队期间给用户回执）、包清单的 token 预算裁剪、语义阈值按真实样本校准、跨进程排队（当前排队只在单进程内）。
```

```text
日期：2026-11-05
变更：恢复路由前置校验接线，统一主管与最终答复提示词真源
模块：task-router
改动：主管提示词收敛为单一真源，TOOL_CONTRACTS 同时渲染模型可见工具表并派生字段白名单 MODEL_TOOL_FIELDS，每个工具声明必填/可选字段、用途、禁用边界和一条可执行 JSON 示例；每步提示只渲染事实（已执行步骤 + 一句下一步提示），删除 _build_current_prompt 里英文硬编码的 Completion/Recovery/Role-builder/Consult 规则补丁，状态区标签统一中文；think 进入字段白名单并写入 think_pool 驱动进度提示；final_answer 第二段提示词迁到 final_answer_prompt.py，明确 content 是草稿、response_state 为 completed|needs_user_input|failed；_prepare_task_plan_for_execution 恢复 apply_guardrails（默认 True），在字段过滤前执行 _apply_route_guardrails_v2，新增只读 guardrail_note 观测字段；任务包同时兼容 package 与 confirmed_task_package，改判追问时清空任务包。
原因：guardrail 决策层曾从生产链路断线，提示词承诺的「提示词→guardrail→时间解析」三层保护只剩两层；提示词与字段白名单各写一份已漂移（think 被静默丢弃、failed 未记录、content 语义与实现不符），英文动态补丁又与中文静态规则重复表述。
验证：py_compile 通过；base_tools、guardrails、context_selection、workbench_role、evidence_pipeline、source_routing_boundary、role_builder、prompt 契约、mock_routing、delegate_consultation 共 10 个脚本通过；真实模型跑通「直接回答」与「缺具体时刻的提醒被改判追问」两轮。
后续：test_p0_p3_cleanup_verify 仍调用已删除的 _normalize_task_plan；test_task_processor_mock_routing 的 mock 仍是退休工具名，需按现行 8 工具重写；delegate_agent 真实执行链路仍缺端到端回归。注意本机 shell 的 NO_PROXY 含 [::1] 会让 httpx 0.26 抛 InvalidURL，导致所有 LLM 调用失败并被当成答复返回，跑真实模型前需去掉该条。
```

```text
日期：2026-11-03
变更：统一模块数据块消费声明与调度材料交接
模块：task-router, data-context, delegate-agent, agent-toolkit
改动：TaskContext 新增 none/summary/full/material 四种消费方式并由各模块显式声明；候选选择只保留顶层 block，相关性同时参考摘要和正文预览；修复超长单行无法分块、父块渲染丢失子块正文和未消费块被错误标为派生来源。调度执行把完整 block 按轮次固化为 manifest + block 文件，toolkit 与外部 CLI 共用；增加 usage.json 区分已交付与实际消费。调度协议压缩到约 1.7K 字符，保留读取顺序、资料安全、执行边界、节点回填和自然语言返回规则。
原因：旧链路在模块间只传 block ID/摘要，外部 CLI 不一定拿到正文；分块父项可能渲染为空，lineage 又会把所有候选都声称为已使用，无法判断资料是否真正参与结果。
验证：数据块证据管线、上下文选择、稳定任务包、协作工具、咨询、选型、无人值守 CLI、统一调度和联网状态回归通过；目标 Python 文件编译通过。
```

```text
日期：2026-11-03
变更：删除第一版数据块与任务交接兼容层
模块：task-router, task-io, agent-toolkit, delegate-agent
改动：删除 include_data 与 consumption_mode 双轨推断，所有 TaskIn 创建点必须明确 block 消费方式；TaskIn 字典不再猜测 task/instruction/question/message 等旧字段或拆嵌套 task_input；输出只保留 data_block_ids；task_out_to_legacy_response 更名为当前正式 task_out_to_response；删除 agent_workbench_chat 模式别名；跟进任务只注入结构化 task_followup_context，不再重复创建 recent_work_context block。工具授权只认 allowed_tool_keys，移除 enable_*、allowed_tools、tool_keys 等运行时别名，Worker 与独立 Toolkit CLI 同步迁移。任务包归一化停止接受 objective/outputs/rules/files 等测试期字段别名。
原因：项目尚处第一版，不需要为测试期格式保留多条数据通路；旧分支会掩盖缺失声明、重复占用 block 候选并增加模块理解成本。
验证：TaskIn/TaskOut 编译、数据块证据、上下文选择、稳定任务包、Toolkit handoff、轻量偏好、协作调度和咨询回归通过。
```

```text
日期：2026-10-31
变更：统一文件归档状态、审核、去重、清退与信源质量门槛
模块：file-manage, source-hub, workspace-ui
改动：主管、子智能体、Workbench、Worker、手机统一进入交付审核缓存，Source Hub 直入正式信源区但保留来源记录；文件摘要增加生成/向量状态、SHA-256、重复指向、分用途使用次数与可恢复回收站；仓库支持按来源/任务批量收录或驳回、重复内容清理排序、恢复和过期清除。Source Hub 发布改为稳定路径及内容去重，保留 item_id；B站标题/转录增加无模型一致性审计，异常内容保留供人工检查、阻止自动归档并排除出智能体检索。
原因：原链路状态分散，fallback 被误认为模型理解完成，重复文件与旧信源会污染检索，清退又不可恢复；历史样本还出现标题和转录完全错配。
验证：重建 91 个正式文件元数据并完成向量索引；生命周期、500 文件性能、Source Hub 离线端到端、手机上传审核/驳回/归档、真实检索和 Vue 生产构建通过；当前清理接口识别 21 个重复副本并保护 20 个规范副本，错配 B站样本 6 个仓库文件均标记待核对且不再被检索。
```

```text
日期：2026-10-30
变更：DeepSeek Harness 桌面 CLI 发现修复与 Intact 原生 TUI 人工验收
模块：delegate-agent, intact-ui
改动：DeepSeek 不再只依赖 PATH，确认并使用桌面程序内置 dsh.cmd；headless 命令删除当前版本不支持的 permission/approval 参数，按 --session-id 续接，未提供独立 TUI profile 时不再生成无效交互命令。PTY 强制 TERM=xterm-256color；打开调度对象前先读取最新线程状态，后台运行时使用遮罩和 xterm disableStdin 双重锁定；退出或切页按 PTY 根进程结束完整 CLI 子树，避免孤儿 Codex 进程占用原生 session。
原因：DeepSeek 实际已随桌面应用安装但不在 PATH；旧参数会让 dsh 立即退出。Intact 原来可能因卡片状态滞后先启动可写 TUI，pywinpty 单独终止 wrapper 又会遗留 node/codex 子进程，导致下一次 resume 报“会话在另一个应用中打开”。
验证：DeepSeek Harness 0.2.1-rc.2 完成真实 headless 新建/续接并保持 session id（当前缺 DEEPSEEK_API_KEY，模型执行停在 MISSING_CREDENTIAL）；真实 Codex TUI 完成后台输入锁定、完成自动接入、/exit code 0、同 session 重进及返回列表后零残留进程；1100×720 与 1920×1080 页面均无横纵溢出。
```

```text
日期：2026-10-30
变更：稳定任务包续接收尾并移除测试期兼容接口
模块：delegate-agent, project-memory, frontend-ui
改动：删除旧智能体网页直聊路由、前端调用和直聊专项测试；产品消息关联字段由含混的 task_package_id 改为 turn_id，不读取旧测试 JSONL；删除 native_continue 别名，仅保留 native_resume 与显式 history_backfill 恢复策略；同步任务包、会话和 API 文档。Intact 调度对象继续统一使用原生 TUI，后台运行期间锁定输入，完成后恢复同一 CLI session。
原因：旧接口会形成第二套聊天状态，并把 turn 当成 package；保留测试期字段会重新引入任务包、轮次和原生会话边界混淆。
验证：六组后端回归与 Vue 生产构建通过；Codex 和 Claude 均完成真实双轮原生 resume，同一次烟测前后 session id 不变。Claude 在 CCSwitch 第三方模型 deepseek-v4-flash 下有非致命 unrecognized_model 提示，但执行和续接成功。
```

```text
日期：2026-10-29
变更：稳定任务包、原生 CLI resume 与 Intact TUI 核心链路落地
模块：delegate-agent, task-router, project-memory, frontend-ui
改动：任务包拆为稳定 package_id 与增量 turn_id，落盘 TASK.md、CURRENT_TURN.md 和逐轮 request/result/artifacts；新增强制调度协议 Skill，删除旧 task_brief、报告模板与大段 JSON 提示生成器；主管调用收敛为新建 package 或 package_id+query；持久索引向主管提供最近任务包。Codex/Claude/OpenCode/Antigravity/DeepSeek Harness 默认切为 native_resume；同一会话同一 CLI 固定 thread/session，明确会话无效才记录并重置，普通超时不新建；增加 package/agent 并发互斥。任务包 API 按 package 聚合 turns，项目图谱以 package_id 去重；Intact 调度对象接入 xterm+PTY 原生 TUI。
原因：避免每轮重发完整任务与协议、完成后修改却创建重复任务、历史回填伪装成续接，以及解析 JSONL 后终端难以阅读的问题。
验证：test_stable_task_packages、test_unified_scheduler、test_task_processor_guardrails、test_agent_thread_task_status、test_cli_native_session_and_history、test_delegate_unattended_cli 全部通过；Vue 生产构建通过；Codex 0.154.0 真实两轮 exec/resume 使用同一 session id，分别返回 CHACO_NATIVE_FIRST 与 CHACO_NATIVE_SECOND。
后续：逐个启用 Claude/OpenCode/Antigravity/DeepSeek Harness 做真实双轮 resume；人工核对 Intact TUI 输入、缩放、断开与重连；清理后端未再由前端调用的旧 direct-chat 路由。
```

```text
日期：2026-10-29
变更：确定稳定任务包续接与 CLI 原生会话改造清单
模块：delegate-agent, task-router, project-memory, frontend-ui
改动：新增逐项实施/验收表，明确 package_id、turn_id、run_id 分层；模型可见任务文件收敛为 TASK.md 与 CURRENT_TURN.md；常规调度 JSON 收敛为 query、可选 package_id、可选 target 及新任务 package；通用执行协议规划迁入系统强制 Skill。再次确认同一系统会话内同一 CLI 只能有一个当前原生 session，任务包不拥有独立 CLI session；正常续接必须使用 provider 原生 resume，history_backfill 仅保留为显式异常恢复。
原因：当前每轮新建任务包、重复展开协议和以最近消息回填代替原生续接，既增加提示词负担，也会在任务切换后削弱上下文连续性；同时不能破坏既定的“会话 × CLI 固定线程”产品规则。
验证：核对 DelegateAgentService、ConversationAgentStore、recent_work_context、直连跟进 API 与 provider 配置；本机 codex-cli 0.154.0 的 exec resume 帮助确认支持按 session id 续接、JSONL 输出和 stdin/文本提示。此次仅记录方案，未改运行时代码。
```

```text
日期：2026-10-29
变更：记忆模型输出收敛为 kind/content 紧凑契约
模块：working-memory, semantic-memory
改动：会话候选抽取和日结语义固化不再要求模型同时填写 type、memory_role、subject/predicate/value、text、状态、时间、置信度及来源字段；统一由一次模型调用输出混合 kind 数组，常规条目只需 kind/content，按需增加 domain、evidence、subject、locator 或 entity。程序以 kind 为唯一分类依据并生成完整内部事实结构；存在 kind 时会丢弃模型额外输出的旧富字段，无 kind 的生活事件、项目审核和导入写入仍保持兼容。
原因：type 与 memory_role 重复表达类别，三元组、text 和证据元数据又让模型重复描述同一件事，增加 token、理解负担和字段冲突概率；存储检索仍需要这些字段，但更适合由确定性程序生成。
验证：Python 编译；紧凑会话条目覆盖约束、待跟进、人物、资源、实体和非法 practice；日结覆盖混合 constraint/resource、冲突旧字段屏蔽、证据来源和资源定位恢复；原有轻量偏好与日结补偿测试通过。
```

```text
日期：2026-10-27
变更：记忆补偿整理、状态收敛与主管首轮偏好注入
模块：working-memory, semantic-memory, task-processor, daily-refresh
改动：日结状态从单一 last_processed_date 改为逐日处理签名，应用每次启动都独立检查昨天及更早日期，漏跑或后来追加记录的日期自动补做；重复整理会更新同日同会话 Episode；长期事实状态收敛为 proposed/confirmed/ignored/resolved/expired，手工编辑直接视为 confirmed，替代与压缩淘汰统一使用 expired；主管第一次选择工具前最多注入 3 条工作约束/偏好，可执行任务仍携带有界轻量记忆，并把这些隐式引用写入本轮 memory_refs；自然语言纠错命中多条近似事实时不再批量修改。
原因：设备不保证整夜在线，单日期水位会永久跨过漏处理日；旧 active/edited/superseded 兼容状态增加理解和交互成本；主管应在路由前看到最关键的长期工作规则，同时保留候选与确认事实的可信度边界。
验证：新增 daily memory catch-up 测试；memory chain、quality、safety、identity/dedup、reference trace、life bridge、TaskProcessor、Workbench 共 15 组脚本通过；Python 编译及 Vue 生产构建通过。
```
```text
日期：2026-10-28
变更：主管项目图谱与用户审核式工作经验记忆
模块：project-memory, search-knowledge, delegate-agent, frontend-ui
改动：主管会话映射为项目、任务包映射为任务；执行报告和 work_notes.md 可生成决策、有效做法、创新、用户反馈、心得、风险、后续与交付节点；Profile 新增项目图谱和节点审核；只有用户选择的节点投影为 confirmed work 记忆；直接 work 抽取收窄为明确长期约束、协作偏好、交付/验证偏好和 AI 使用习惯；任务执行按相关性限量读取已确认经验。
原因：项目过程可以保留较多复盘数据，但不应把每次任务细节都塞入全局主管提示词；工作偏好和具体经验需要成为一套可追溯、可审核的系统。
验证：py_compile；旧任务包同步/API smoke；项目节点幂等测试；轻量工作记忆测试；前端 npm build。
后续：积累真实任务报告后调整节点质量规则，并在项目图谱中补任务依赖与用户评价维度。
```

```text
日期：2026-10-26
变更：长期偏好收敛为轻量生活/工作/资料关联模型
模块：working-memory, semantic-memory, task-processor, agent-workbench
改动：会话记忆取消偏好关键词触发，改为每轮结束统一做语义候选抽取；新增 memory_domain（life/work/resource）与 resource_locator，工作偏好只保留跨任务的协作、表达、交付、验证和 AI 使用习惯，资料仅保存可定位指针；兼容现有 proposed/confirmed/superseded 状态并对外映射候选/生效/已替代；自动工作偏好候选做高相似折叠并限制规模；TaskProcessor 的可执行任务自动附带有界的工作偏好、相关记忆与资料线索；Workbench 停止按短语摘取用户偏好，角色文件只保留结果驱动的角色经验并在运行时临时合并少量全局上下文。
原因：全局工作偏好不应细化到项目技术栈或一次操作，也不应依赖关键词才被发现；资料正文应留在仓库，记忆只负责建立轻量关联。
验证：memory quality packet、memory safety pipeline、新增 lightweight preference memory 专项测试、Python 编译；真实模型试跑正确区分跨任务工作偏好、生活偏好、一次性界面指令和带路径的资料线索。
```

```text
日期：2026-10-22
变更：Worker 工具页整合临时记事与识图折叠组
模块：chaco-worker-desktop
改动：取消角色屏左侧扩展面板和原生窗口横向扩宽逻辑，将临时记事移入工具页；工具页以类似快捷入口的圆形加减节点分别折叠图像识别与临时记事，Markdown 保留为紧凑启动项。记事支持按换行暂存、逐行复制、复制全部、删除单行和清空，并使用本机 WebView 存储；记事玻璃材质统一为面板的青绿色系。角色屏高度调整为 170px，内层显示框上移且水平居中，底部展开细条同步居中并上移，避免角色、按钮和主面板被窗口边界裁切。
原因：方形原生窗口横向展开会产生白边并裁切现有面板；把轻量工具收在统一纵向操作区，能维持固定宽度和无边框悬浮窗的一致视觉。
验证：Vue/TypeScript 生产构建、Rust cargo check、Tauri 开发窗口启动。
```

```text
日期：2026-10-21
变更：长期记忆面板改为本轮引用与完整管理分层
模块：task-processor, chat-history, semantic-memory, intact-ui
改动：任务模式主管仅在最终回答实际选中知识块时记录其中的 semantic 事实，普通对话主管则记录实际送入回答提示的记忆摘要事实；引用快照随 SSE 返回并写入对应聊天轮次，切换或恢复话题后可还原最近一轮引用；Intact 左侧仅展示本轮引用，右上角小按钮打开完整记忆弹窗；两处共用同一记忆卡片编辑、确认和忽略逻辑；事实接口增加按 id 批量读取；同时修复聊天历史 SQLite 连接在 Windows 下未及时关闭的问题。
原因：完整记忆常驻面板会掩盖当前回答究竟使用了哪些事实，也无法区分“检索候选”与“实际引用”；独立管理弹窗能保留动态记忆控制能力而不干扰对话阅读。
验证：本轮引用块筛选与历史快照回读测试、事实 id 顺序读取测试、记忆标识/去重与反馈回归、Python 编译及前端生产构建通过。
```

```text
日期：2026-10-21
变更：重构长期记忆标识、去重与检索索引
模块：search-knowledge, graphbase, portable-backup
改动：memory_facts 新增 memory_id、normalized_key、content_hash、slot_key 和 slot_hash；统一 NFKC、自我主体、空白与尾部标点归一化；精确重复、事实槽、实体引用和文本候选改用进程内索引；批量写入先合并重复和同槽位输入，再一次落盘；跨 working/semantic 层按结构化事实合并并保留来源列表；取消旧 semantic_facts 表启动迁移，备份导出不再携带旧表。
原因：原实现依赖逐字符串全表匹配，缺少稳定节点标识，旧数据缺 memory_role 时槽位替换会失效，且跨层去重把 source_layer 放进键后实际无法生效。当前内部数据均为测试数据，因此直接收敛到新结构，不保留旧字段兼容。
验证：记忆标识与去重、48 路并发同事实写入、3000 条同槽位批量折叠、1000 条批量写入、质量包、反馈、向量预热与集成、便携备份测试通过；300 条无向量查询平均约 14ms，优化前约 44ms。
```

```text
日期：2026-10-21
变更：增加 Worker 角色四组明显表情轮播
模块：chaco-worker-desktop
改动：基于现有角色锚点新增惊讶、俏皮眨眼、疑惑和小得意四张透明表情资产；沿用 42 秒统一待机计时，只在非眨眼、非动作状态触发，随机播放且不连续重复；每组使用过渡表情、峰值表情和独立位移动画组成约 2.1 秒短动作，并预加载、预解码全部素材。待机、眨眼、过渡与动作统一收敛到一个最终显示槽，同一时刻只允许一张角色帧可见；动作回调增加版本校验，普通功能反馈不再抢占正在播放的表情。
原因：原有随机动作以眼睛和轻微位移为主，表情差异不够明显；直接切图又容易产生空白和突兀感。
验证：Worker Vue/TypeScript 生产构建与资源尺寸、透明通道检查。
```

```text
日期：2026-10-20
变更：扩展主管场景回归并将 Worker 快捷分类改为树节点
模块：task-processor, delegate-agent, chaco-worker-desktop
改动：主管 live 回归扩为 16 类问题并统计平均/中位/P95 耗时；执行策略会结合原始用户请求复核模型选择，代码、PPT、图表等专业创作即使被误标 native_direct 也会回到 toolkit 主持的 collaborative；兼容模型 JSON 字符串中的非转义换行；Worker 快捷入口的分类头改为紧凑的圆形 +/- 节点、名称与数量，去掉分类卡片外观，并保留拖入分类的反馈。
原因：验证主管在真实多类请求下能否稳定遵守架构规则，同时减少快捷入口分类占用空间，让展开层级和拖放目标更清楚。
验证：主管 live 路由 16/16 hard pass、0 error、0 旧工具名泄漏，平均 12.63s/中位 11.87s/P95 27.44s；静态架构 9/9；主管角色、路由守卫测试、Python 编译、Worker Vue/TypeScript 生产构建和 diff-check 通过。
```

```text
日期：2026-10-20
变更：精简主管提示词并移除旧执行入口
模块：task-router, role-builder, delegate-agent
改动：主管提示词合并重复的模块边界、执行规则和 JSON 示例；增加角色访谈/创建工具及执行前一次问齐门槛；彻底移除旧执行工具名及其别名改写、守卫分支和 toolkit 内部遗留命名，统一只通过 delegate_agent 进入调度。
原因：旧提示词在多个章节反复描述相同边界，增加 token 与规则冲突；旧入口继续兼容会让模型和维护者误以为存在两套并列执行链路。
验证：Python 编译、主管角色生成、toolkit 提示标准化、路由守卫、文件路由、P0-P3 清理、mock 路由与静态架构测试通过；运行提示由 18648 字符/9315 tokens 降为 4861 字符/2228 tokens。
```

```text
日期：2026-10-20
变更：固定知识周报角色、单角色定时消息与 CLI 输出净化
模块：agent-workbench, task-trigger, workspace, delegate-agent-ui
改动：将“情报主编”改为默认固定的“知识周报编辑”；角色定时器从 task_goals 抽离为单一 schedule，只配置运行规则和到点发送的消息；周报审核后进入 weekly_reports/ 独立空间，并在仓库分类视图中显示为“知识周报”；CLI 终端统一解析 JSON/JSONL 协议外壳，仅显示回答、工具动作、交付和错误等可读内容；未知 JSON 保持原样，并提供“简洁/原始”切换以防语义提取遗漏。
原因：避免一个角色重复创建多个定时器、混淆角色说明与定时任务消息，同时让周报可独立查找并改善不同 CLI 的终端可读性。
验证：前端生产构建、Python 编译、角色调度唯一性、周报交付归档、分类强制规则，以及普通文本、残缺 JSON、未知 JSON、嵌套未知结构、Codex/Claude 样例、JSONL 和原始模式边界测试通过。
```

```text
日期：2026-10-19
变更：补齐资料生命周期、定时汇总与统一阅读入口
模块：workspace, agent-workbench, task-trigger, chaco-worker, FloatMD
改动：仓库增加长期保留、访问计数、按时间/使用频率排序的快捷清理及批量删除；工作台角色任务支持每周定时，新增 SourceHub 周报预设，定时产物作为普通文件进入仓库审核；主系统 Worker 面板可浏览全部仓库并用 FloatMD 打开文档，FloatMD 支持仓库文档列表和拖入 Markdown/文本文件；移除服务器启动循环中已经失效的疲劳触发队列轮询。
原因：让各入口产生的资料经过统一审核、使用、汇总、保留和清理流程，同时避免为周报增加孤立页面。
验证：前后端生产构建、FloatMD 29 项测试、仓库保留与批量清理真实接口集成测试、每周调度边界测试、工作台配置真实接口验证。
```

```text
日期：2026-10-14
变更：完成 TaskProcessor 记忆性能与澄清状态收尾
模块：task_processor, semantic-memory, resource-manager
改动：启动时在守护线程预热 BGE 与 memory_facts collection，并在系统健康接口暴露状态；无冲突的大批事实改为 TinyDB 一次落盘，重复/冲突继续走严格合并；final_answer 增加 completed/needs_user_input 结构化状态，SSE 与前端消息组透传且保留原文本协议；来源边界测试隔离真实记忆库。
原因：避免第一条记忆查询承担模型加载、解决迁移时逐条 JSON 重写，并让前端可靠区分任务完成与等待补充。
验证：实际预热调用约 1–2ms 返回、后台约 17–20s ready，预热后首查约 122ms；1000 条批量事实约 0.09–0.14s；TaskProcessor、文件、专题、调度、记忆质量回归通过。
```

```text
日期：2026-09-17
变更：日程与时间线改为即时投影同步
模块：schedule, life-events
改动：提醒日程创建、修改、取消与重复生成时立即同步时间线预定节点；删除日程改为取消并保留历史；主管定时任务（kind=task / action=agent）不创建时间线节点；角标扫描仅作旧数据补偿。
原因：避免从日程管理入口修改或取消后，时间线遗留过期的“未完善”标记，并区分用户提醒与后台主管任务。
验证：server/scripts/test_schedule_timeline_bridge.py。
```

```text
日期：2026-09-15
变更：创建任务说明支持 Markdown 导入，并补齐 CLI 会话删除
模块：agent-workbench, frontend-ui
改动：创建/配置页任务说明可点选、拖入或用桌面对话框导入 .md；说明写入工作目录「任务说明.md」并随 CLI 提示发送。删除工作台会话会同时解绑 CLI session。
原因：任务说明只有文本框不够用；导入的 CLI 会话删不掉。
验证：python3 -m compileall 相关模块；无浏览器实机点选。
```

```text
日期：2026-09-11
变更：创建专项智能体可写任务说明并导入 Markdown
模块：agent-workbench, frontend-ui
改动：创建页增加任务说明；支持导入 .md；配置页同样可导入。保存时用说明重建发给 CLI 的任务包。
原因：创建时任务包是空的，专项智能体缺少场景说明。
验证：结构核对创建/配置页；无浏览器实机。
```

```text
日期：2026-09-11
变更：按官方文档修正 Antigravity CLI 探测、运行和历史
模块：delegate-agent
改动：命令改为 `agy`（不是 gemini）；主目录 `~/.gemini/antigravity-cli`；无交互用 `agy -p` + `--output-format json` + `--conversation <id>` 续跑；历史读 history.jsonl 与 conversations/<uuid>.db。旧的 gemini -p 模板会自动改写。
原因：先前误当成 Gemini CLI。
验证：python3 -m compileall 相关模块。
```

```text
日期：2026-09-11
变更：工作台专项智能体改为绑定 CLI 处理器，并独立 CLI 配置页
模块：agent-workbench, delegate-agent, frontend-ui
改动：创建智能体必须选 Codex/Claude/OpenCode/Antigravity；发消息走现有 CLI 适配器不再进 toolkit；对话加载 CLI 真实历史并可导入本机会话；设置新增 CLI 智能体页（一键导入+选目录）；补品牌图标。
原因：工作台原先本地 toolkit 循环多余，厂牌 CLI 调用与历史适配已在调度链路存在。
验证：python3 -m compileall 相关模块；无浏览器实机点选。
```

```text
日期：2026-09-11
变更：IntactView 记忆/调度面板停靠到左边栏，隐藏 Live2D
模块：frontend-ui
改动：SemanticMemoryWindow 不再 Teleport/拖拽/悬浮收起钮，铺满左侧栏；LeftPanel Live2D 本页不加载。调度发生时仍切到「调度」tab。
原因：左边栏原先只有模型、没有业务；记忆调度浮在聊天上挡操作。
验证：结构核对 IntactView 左边栏挂载 SemanticMemoryWindow；无浏览器实机点选。
```

```text
日期：2026-09-11
变更：主管日程工具拆成两种 kind，并写明调用格式
模块：schedule, task_processor, route_guardrails, task_prompts
改动：去掉主管 `base_tools` 并列入口（旧名仍转发）；新增 `schedule`。两种都写个人日历：`kind=reminder` 到点提醒；`kind=task` 对应既有 `action=agent`，到点由 DailyRefreshManager 交给主管 `task_processor`。不填工作台角色，不走 `task_trigger`。
原因：日程里的两种是提醒/代理，角色定时是旧工作台分配路径，和现行个人日程对不上。
验证：server/scripts/test_task_processor_base_tools.py；server/scripts/test_task_processor_guardrails.py
```

```text
日期：2026-09-11
变更：收紧 Helper Worker 绑定与安全边界
模块：chaco_worker, delegate-agent, frontend-ui
改动：Worker 无 Token 拒绝启动；默认关闭 shell/CLI；工具权限不再静默并入 core shell；登记 Token 不回传前端；探测必须 chaco-worker/v1；host/child_id/zone 消毒；导入大小上限；链路本地地址拒绝绑定。
原因：核对绑定与文件助手能力时发现 Token 可空、shell 默认开启、路径可逃逸、协议未强制。
验证：server/scripts/test_worker_bind_security.py；test_worker_workspace.py；test_helper_workbench_e2e.py
```

```text
日期：2026-09-11
变更：Helper Worker 固定工作目录（临时区/存储区）并支持与主机互传
模块：chaco_worker, delegate-agent, frontend-ui
改动：Worker workspace/temp + workspace/storage；/v1/workspace 列表上传下载；主机 /api/agent/children/*/workspace/* 发到子机、下载到本机 temp/worker_imports；工作台默认真实任务、异步轮询、产物拉回；绑定后自动探测。
原因：Worker 由 AI 管文件，存储区需在主机可见并可手动互传。
验证：server/scripts/test_worker_dry_run.py；server/scripts/test_worker_workspace.py；server/scripts/test_helper_workbench_e2e.py
```

```text
日期：2026-09-09
变更：日程在时间线生成预定标记；未完善用日期角标；主管 base_tools 只保留 schedule
模块：life-events, schedule, base_tools, AI_Receiver timeline
改动：创建提醒后写入时间线 kind=planned；补记正文后进入日终记忆晋升；取消日程=事件不发生；未完善不算废弃，/timeline/badges 给日期角标。截图/开应用不再作为主管动作。
原因：日程、时间线、记忆原先分库，用户无法在时间轴上处理预定。
验证：server/scripts/test_schedule_timeline_bridge.py
```

```text
日期：2026-09-09
变更：Source Eval 改为模块卡片语义关联，不再用场景词表打建议
模块：source_eval, task_prompts
改动：问句与 memory/files/materials/execution 职责卡片做余弦；encoder 不可用时用小 JSON 打关联分；文件证据改走摘要向量+文件名身份匹配；recommended = 关联∪命中（files 必须有命中，memory/materials 可以无命中仍建议）；主管上下文只保留 association/recommended/evidence。
原因：词表和二字切片误中，且本地无命中时不建议外网/记忆。
验证：server/scripts/test_supervisor_source_routing_boundary.py
```

```text
日期：2026-09-09
变更：新闻/信源与文件仓库检索边界对齐
模块：file-manage, source-eval, web_capability, topic-news-report docs
改动：publish/摘要重建为 source_hub 副本打 library_domain/source_module/channel；Source Eval 不把信源文件推进 files 推荐，弱文件命中不再压过专题命中，记忆场景不被信源文件带跑；匹配关注组时 web_capability.collect 必做本地专题预检；文档与 C-024 改为现行工具名 web_capability.collect。
原因：仓库改版后新闻入库稿与普通文件摘要混检索，主管会把最新新闻/饮食记忆错派到 file_manage。
验证：server/scripts/test_supervisor_source_routing_boundary.py
```

```text
日期：2026-09-06
变更：清理多余工具名 / 旧 skill_id UI / 能力中心遗留文案 / agent_dispatch 空壳
模块：agent-workbench, delegate_agent, capability center UI, task_processor, docs
改动：todo/默认搜索工具键名修正；SemanticMemoryWindow 去掉全局 skill 选择死代码；catalog Skill 不可启停并标遗留；_agent_dispatch 薄转发；设计文档补当前状态；废弃 main_prompt 旧路由提示。
原因：配置页开关无效、主路径仍像绑定 skill_id/MCP。
验证：build_toolkit_runtime_context 键名烟测；list_tool_catalog skills_binding_deprecated；SemanticMemoryWindow 脚本无 skill 死引用。
```

```text
日期：2026-09-06
变更：找文件禁止扫盘：主管要范围；toolkit 只在 search_root 内搜并拦截过宽根
模块：task-processor prompts, route-guardrails, agent-toolkit file_tools
改动：task_prompts 明确仓库路径 vs 外部 search_root/先问范围；FILE_TOOLS_PROMPT/base 5b 写清「列目录→按名→按内容」；runtime 拒绝过宽根；guardrail 把无范围/裸家目录的外部查找改写为 final_answer 追问。
原因：外部找文件不应全盘或整家目录 rglob；实测主管会把追问塞进任务包仍 delegate。
验证：test_file_search_root_guard.py；scenario_supervisor_file_fetch.py（含 ask 场景）。
```

```text
日期：2026-09-06
变更：修复 toolkit DeepSeek V4 thinking：默认关 thinking，并回传 reasoning_content
模块：agent-toolkit, chat-llm
改动：deepseek 请求 extra_body thinking.disabled；assistant 消息格式化/返回携带 reasoning_content；chat_llm 同步禁用 deepseek thinking。
原因：带 tools 的多轮未回传 reasoning_content 会 400，实测出现 primary LLM failed fallback。
验证：ProjectOpenAILLMAdapter 两轮 tool-call 烟测 PASS（deepseek-v4-flash）。
```

```text
日期：2026-09-06
变更：修复主管取文件：guardrail 不再把本机/临时区任务强改 file_manage；弱化无块 check
模块：task-processor, route-guardrails
改动：host-path/临时区豁免归档前置；workspace 判定补 temp；check 无块改写 file_manage/delegate；提示词写明本机直交 delegate、有块才 check；场景脚本按 case 清空资料池。
原因：实测本机找文件被纠成归档搜，关键词下载误选 check。
验证：scenario_supervisor_file_fetch.py → generated/supervisor_file_fetch/20260906-123236（5/5 expect）。
```

```text
日期：2026-08-28
变更：仓库暂存区 current_work 更名为 temp（临时区）；主管提示词区分 temp 与 toolkit 工作目录
模块：file-manage, frontend-ui, AI_Receiver, task-processor
改动：library_layout TEMP_ROOT=temp，兼容读 current_work；启动时迁移目录；桌面仓库页/手机 App 文案改为「临时区」；scope 接受 temp/current_work；task_prompts 说明归档可搜、temp 可写可给手机取；toolkit base 补一句。
原因：消除「current_work」与智能体工作目录的歧义。
验证：chaco_manager 迁移烟测；is_staging_path；compile 关键模块。
```

```text
日期：2026-08-28
变更：workbench 路由只留 direct_reply/act；删私有 KB；工作区 STATUS/tips；拆除 MCP 整栈
模块：agent-workbench, agent-toolkit, capability-registry, frontend-ui
改动：路由收敛；seed PROJECT_STATUS.md+operation_tips.json；删除 agent_private_kb/schedule_kb/task_memory 与 /kb API；TeamWorkspace 去掉模块选择与知识库文案；注销 /api/mcp、删除 agent_toolkit/mcp 与能力中心 MCP UI。不动本体 knowledge_agent / AstrBot mcp_server.json。
原因：专项对话以功能包+工作区文件跟进；不再维护 workbench 向量库与 MCP。
验证：compileall；route/memory 烟测；test_function_packages.py。
```

```text
日期：2026-08-28
变更：清理 workbench MCP 与全局 skill_id 绑定；角色配置页拆分
模块：agent-workbench, frontend-ui
改动：profile/task_goal 强制 selected_skill_ids=[]；delegate_policy.recommended_mcp 恒空并不再参与路由信号；workspace-skills 仅接受 source_path 拷贝；新增 /agent-management/:agentId 配置页；列表页去掉 skill/MCP 勾选；能力中心文案改为仅管家主路径。
原因：专项角色不以 data/skills 的 skill_id 加载，也不接 MCP；配置与主路径能力中心分离。
验证：compileall + test_function_packages.py。
```

```text
日期：2026-08-27
变更：workbench 功能包地基：data/function_packages + 动态工具注册 + 绑定/工作目录 skills API
模块：agent-workbench, agent-toolkit
改动：新增 function_packages store/loader/Dynamic ToolBase；demo-echo 示例包；profile 字段 function_package_id/workspace_skills；run/context 透传；API list/bind/preview 与 workspace-skills 拷贝；默认工具去掉 skill---*；toolkit api 按包注入 extra_tools。
原因：单功能智能体以可换绑功能包为专项能力，本地通用工具开关 + 工作目录 skills。
验证：server/scripts/test_function_packages.py。
```

```text
日期：2026-08-27
变更：workbench 文件权限对齐：host 可读可复制，写入仍限工作目录
模块：agent-workbench, agent-dispatch
改动：DEFAULT/TASK 读路径改为 *；task_io workbench_act 默认同步；更新 workbench 系统提示；任务 file_policy 读侧允许 *。
原因：与主调度 toolkit 权限模型一致，避免专项角色仍被锁在 materials/work/results 只读。
验证：test_toolkit_handoff_protocol.py。
```

```text
日期：2026-08-27
变更：调度默认本机 toolkit；CLI 收窄为项目编程/应用接入；toolkit 可读全盘、只写工作区
模块：delegate-agent, agent-dispatch, capability-registry, task-router
改动：schedule.resolve_executor 增加 CLI 准入门槛（审查留本地）；收窄 CLI 画像；toolkit 工作区 scope 支持 host 只读/copy_into_workspace，写入仍限工作区；更新 base/environment/file/shell 提示词与 scheduler 路径默认 (* 读 / . 写)。
原因：产品非编程 IDE；本地 toolkit 应覆盖常态文件与 shell；外调仅重活。
验证：server/scripts/test_unified_scheduler.py；workspace scope 烟测。
```

```text
日期：2026-08-27
变更：确认 conversation 切换绑定调度智能体历史；清理遗留按日 chat_history JSON
模块：frontend-ui, task-router, connect
改动：SemanticMemoryWindow 在 conversationId 变化时始终清空并重拉该会话的 scheduled-agents/task-packages；删除 message_cache/_common 对 data/chat_history/*.json 的写入与 HISTORY_DIR；删除磁盘旧 JSON，正式历史仍用 chat_history.db。
原因：切换话题后调度面板需对应到当时会话绑定的智能体；按日 JSON 无人读取且与 SQLite 双写。
验证：代码路径检查；compileall message_cache/_common。
```

```text
日期：2026-08-27
变更：本机 CLI 按用户目录自动登记；会话 id 改由 CLI 自报；前端绑定并实时展示原生历史
模块：delegate-agent, frontend-ui
改动：探测 ~/.codex ~/.claude ~/.opencode（含 WSL Windows 用户目录）并在 Peer 设置页显示登记与「允许系统调用」开关；执行提示词要求 CLI 把 native_session.json 写到会话线程目录（workspace 有回退文件）；mtime 目录探测改为兜底；adapter 解析 codex/claude/opencode 原生历史；IntactView 调度面板轮询并按 CLI 历史气泡展示。
原因：前端原先只显示 Chaco 摘要日志，会话 id 靠目录更新猜测，设置页也不按本机安装目录登记。
验证：server/scripts/test_cli_native_session_and_history.py；设置页/调度面板手工。
```

```text
日期：2026-07-19
变更：调度成功后悬浮板自动切到「调度」并高亮智能体
模块：frontend-ui
改动：IntactView 在 SSE tool/agent 事件识别 delegate 后调用 SemanticMemoryWindow.notifyScheduledAgent；展开面板、切 tab、刷新列表、高亮最近 slot。
原因：调度结果可见性。
验证：前端接线；真实调度后观察面板。
```

```text
日期：2026-07-19
变更：文档：系统会话×外部智能体固定线程与 CLI 会话跟踪设计
模块：delegate-agent
改动：新增 doc/modules/delegate-agent/conversation-agent-threads.md；unified-scheduler 交叉引用。无运行时代码变更。
原因：IntactView 调度对象面板、任务包找回、固定线程替代 soft-match；明确 native_session_id 跟踪方式。
验证：文档评审。
```

```text
日期：2026-07-19
变更：弱化 codingish 兜底；CLI session 仅在 delegate_agent 内处理
模块：delegate-agent, task-router
改动：弱匹配默认 toolkit；CLI session 续跑/软匹配/新建只在 service+LocalProviderSessionStore；统一经 message/result 返回；组织层不再拆 session 字段，selection 一行摘要不含 session 细节。
原因：session 是执行层职责；组织层只消费 delegate_agent 统一回传。
验证：test_unified_scheduler / test_cli_session_resolve / guardrails。
```

```text
日期：2026-07-18
变更：任务移交默认 confirmed_task_package；调度选型主读任务包；去掉组织层 code 味路由
模块：task-io, task-router, delegate-agent
改动：task_io 收敛 normalize/build/merge/selection_text_from_task_package；delegate 前必挂最小任务包；resolve_executor(task_package=) 按包字段 brief 打分；删除 org code→delegate seatbelt；提示词改为发包人+任务包，禁止 coding_task 选型话术。
原因：入口已统一但移交契约未默认，组织层仍用 code 启发式补洞。
验证：test_unified_scheduler / guardrails / mock_routing / scenario_post_arch_verify。
```

```text
日期：2026-07-18
变更：auto 选型：纯工作区文档任务并列分时优先 toolkit；收紧 codex 画像；澄清执行授权口径
模块：delegate-agent, capability-registry, task-router
改动：resolve_executor 在 workspaceish 且非 codingish 时，若 toolkit 与 top CLI 分差≤2 则选 toolkit；cli.codex 画像去掉泛化「workspace 写」表述并排除纯文档整理；task_prompts 明确祈使执行句即授权；guardrail 对「代码域+执行动作」直 final 薄 seatbelt 改走 delegate_agent。
原因：展开 query 后 codex/toolkit 并列分误选 CLI；修 bug 被过严授权提示挡在组织层且模型易直接 final。
验证：test_unified_scheduler / test_task_processor_guardrails；scenario_post_arch_verify。
```

```text
日期：2026-07-16
变更：下线主对话 skills 勾选 UI；组织层移除 agent_dispatch 工具名
模块：frontend-ui, task-router, delegate-agent
改动：SemanticMemoryWindow/IntactView 隐藏任务 skills 勾选；available_tools 去掉 agent_dispatch，旧名规范化为 delegate_agent+target=toolkit；提示词与测试同步；mock 路由 9/10 exact（既有仿真噪声可接受）。
原因：执行自选 skills；统一调度后不再并列工作区工具名。
验证：guardrails / unified_scheduler / context_selection / file_lookup / mock_routing 脚本。
```

```text
日期：2026-07-16
变更：统一执行调度器落地（delegate_agent 调度 toolkit/cli/peer）
模块：delegate-agent, task-router, capability-registry, frontend-ui
改动：新增 schedule.resolve_executor、toolkit_runner；service 分发 toolkit|cli|peer；agent_dispatch 兼容转发 target=toolkit；透传 toolkit 回传形状；可用 skills 目录自选（取消面板预选带入）；toolkit.local 画像；提示词与 guardrail 工作区改走 delegate_agent；IntactView 不再强制 skills 任务模式。
原因：执行入口统一、配置定责、平替原 dispatch 回传并覆盖原 delegate。
验证：test_unified_scheduler / test_delegate_local_selection / test_task_processor_guardrails；见 doc/unified-executor-scheduler-todolist.md。
```

```text
日期：2026-07-16
变更：统一执行调度器架构设计落文档（delegate 为壳、toolkit 为内嵌 agent）
模块：delegate-agent, task-router, capability-registry, agent-dispatch
改动：新增 doc/modules/delegate-agent/unified-scheduler.md；明确资料留组织层、任务包通信、skills 执行自选、toolkit 平替 agent_dispatch 回传、覆盖原 delegate；更新 module/todo/design 交叉引用。无运行时代码变更。
原因：组织层双执行入口过重；应用配置画像 + 单调度器选型更贴产品。
验证：文档评审；编码按 TASK-US-01～08 分期。
```

```text
日期：2026-07-16
变更：Peer 设置强化 CLI 工作画像：配置定责 + 展示绑定 Skills
模块：capability-registry, peer-settings UI
改动：PeerNodeConfigView 本机 provider 详情展示/编辑 suitable_for、绑定 skills（可改描述/启停）、同步扫描入口；明确 auto 选型读配置画像而非代码偏好。
原因：CLI 分工应由用户在配置处声明，调用侧只按 confirmed 画像匹配 skills 与职责。
验证：前端字段接线；选型链路仍走 selection-brief + resolve_local_provider_order。
```

```text
日期：2026-07-16
变更：精简 task_processor route guardrails（组织层安全带，非第二路由）
模块：task-router
改动：删除默认 code→delegate、泛化 web→collect、skill→dispatch 等强制改写；保留确认执行门、成功后收口、高置信缺料前置（归档/topic/工作区/base）、少量能力错配；完成态后允许 final_answer。评测与 Source Eval 承担软路由。
原因：过厚 hard rewrite 在模型已成功执行后仍强制重入，压制组织能力并与意图评估叠床架屋。
验证：python server/scripts/test_task_processor_guardrails.py。
```

```text
日期：2026-07-16
变更：完成能力画像 Slice 2–3 与组织能力联调脚本
模块：capability-registry, delegate-agent, capability-manage UI
改动：CapabilityManageView / PeerNodeConfigView 接入工作画像字段（suitable_for、preference_rank、draft_status、capabilities）；confirmed 样例 CLI 画像；delegate local auto 读 brief 选型；新增 scenario_capability_org_sim.py（selection 层 + 真实 SYSTEM LLM 路由 + mock 工具/CLI）。
原因：在无真实 CLI 环境下仍可验证主管如何组织记忆/联网/工作区/外调工具，以及 CLI 画像如何影响 auto 选型。
验证：test_delegate_local_selection.py；scenario_capability_org_sim.py --layer selection；routing 层依赖 server/.env 模型。
后续：真机 CLI 接通后去掉 mock invoke 再跑 e2e。
```

```text
日期：2026-07-16
变更：delegate 本地 CLI 自动选型接入 capability-registry selection-brief（Slice 3）
模块：capability-registry, delegate-agent
改动：新增 rank.py / local_selection.py；external.run_local_external 支持 target_order；service 在 local_external auto 时读取 confirmed cli_agent brief 按 suitable_for/tags/capabilities 打分排序，explicit target 仍最高优先；peer 模式不读 brief；TaskOut.meta/artifacts 写入 selection_reason 与 selected_capability_id。不改 task_processor 技能路由。
原因：本机多 CLI 自动委托需要用户可维护的工作画像，而不是写死 codex>claude>opencode。
验证：python3 server/scripts/test_delegate_local_selection.py；py_compile rank/local_selection/external/service。
后续：Slice 2 管理页画像字段接线；联调用例需 confirmed 画像与真机 provider。
```

```text
日期：2026-06-24
变更：补充对话上下文压缩设计结论
模块：task-router, agent-workbench, agent-dispatch
改动：task-router 文档新增对话上下文压缩现状、缺口和推荐方向；agent-workbench 文档新增角色会话上下文设计说明，明确当前只保留最近 run，长讨论后应增加短期 task draft；agent-dispatch 仍保持执行期压缩定位，不承担长期记忆和需求草稿管理。
原因：当前 agent_toolkit 已能处理执行期上下文压缩，但上层多轮需求讨论缺少稳定任务草稿，确认执行时可能只依赖最近几轮截断原文。
验证：文档更新，无代码执行。
```

```text
日期：2026-06-24
变更：主流程增加短期任务包跟进缓存
模块：task-router, agent-dispatch
改动：recent_work_context 从结果摘要扩展为短期任务包缓存，记录 previous task package、executor task_id/status/work_dir、结果摘要、输出文件和未完成问题；task_processor 在命中“继续/刚才那个”等跟进请求时注入 task_followup_context，并保留旧 recent_work_context block 兼容；TaskIn.meta.confirmed_task_package 透传到执行器 runtime_context，agent_toolkit 自动压缩后会恢复 task_contract/recent_files/evidence/runtime_context 附件；agent-dispatch 文档明确长期记忆和用户偏好由上层任务包提供，执行层只管理工具上下文、证据、摘要和执行状态。
原因：用户完成一次任务后常会继续要求调整结果，不能只依赖长期记忆，也不应复用完整旧执行上下文污染新任务。
验证：python -m py_compile 覆盖 recent_work_context、task_processor、task_io、agent_toolkit 上下文压缩/状态/API；轻量 smoke 验证成功执行结果可保存 task_package/executor，后续“继续刚才那个”可恢复 task_followup_context，confirmed_task_package 可进入 runtime，压缩恢复附件包含任务契约。pytest tests/unit/test_core_modules.py 为 40 passed、1 个既有文件摘要索引用例失败。
```

```text
日期：2026-06-21
变更：外部智能体目标增加精简 skills 能力画像
模块：agent-dispatch, agent-workbench, distributed-dev
改动：delegate_agent 的 provider_profiles 扫描本机 Codex/Claude/OpenCode 常见 skills 目录，生成 id/name/summary 的精简 skills、skill_count 和 skill_summary；默认忽略 .system 系统 skills；/api/agent/peer/workbench 和 distributed-dev inventory 透传目标 skills 摘要，远程 peer 注册的 provider_profiles 也可带同样字段；文档补充 workbench run 创建阶段使用临时规则路由，后台执行前再用模型复判。
原因：任务组织和拆分需要知道每个外部智能体大概装有哪些 skills，但不应把完整 SKILL.md 塞进调度上下文，也不应改变现有委托执行逻辑。
验证：python -m py_compile 覆盖 delegate_agent、distributed_dev 和 agent view；轻量 smoke 确认本机 Claude 读取到 5 个 skills，Codex 默认不计入 .system skills，inventory targets 带 skill_count/skill_summary。
后续：前端可在执行目标下拉或详情中显示 skill_summary；后续任务规划可结合 skill_summary 做更准确的目标建议。
```

```text
日期：2026-06-21
变更：主流程和智能体工作台增加讨论/执行确认门与精简任务包
模块：task-router, agent-dispatch, agent-workbench
改动：task_processor 增加执行确认 guardrail，用户仍在讨论需求、询问方案或确认边界时强制 final_answer，不进入 agent_dispatch/delegate_agent；agent_dispatch/delegate_agent 的 TaskIn 注入模型可见 confirmed_task_package，字段只保留目标、背景、需求、范围、资料、交付、验收、约束、假设和未决问题；agent-workbench 路由增加同类 guardrail，未确认执行时强制 direct_reply，并在本地执行系统提示中加入未确认不写文件/不调用工具规则；主流程提示词补充电脑管家定位、执行授权和任务包格式。
原因：系统定位是电脑管家和任务中枢，复杂任务应先澄清并形成可交接任务包，再交给本地或外部执行器，避免未确认需求时直接写文件或委托执行。
验证：python -m py_compile 覆盖 task_processor、agent_workbench、task_prompts；临时 smoke 验证讨论型消息被路由为 final_answer/direct_reply，明确执行型 agent_dispatch 自动注入 confirmed_task_package。
后续：如需要更稳定的多轮任务草案，可把 confirmed_task_package 持久化为可编辑任务草案，并在 UI 上提供确认入口。
```

```text
日期：2026-06-20
变更：智能体外部私聊接口一对一分配和文件接收提示增强
模块：agent-workbench, task-trigger, frontend-ui
改动：/agent-management 的任务模块外部入口收敛为“外部接口权限”，新增 AstrBot 私聊、bot_id、接收范围和最近 QQ/微信私聊事件辅助套用；新增 GET /api/task-triggers/private-interfaces；角色配置保存时校验 astrbot_private 的 QQ/微信接口按 source_type + platform + bot_id + scope 一对一归属，全部私聊与指定会话不能重叠；task-trigger 匹配支持 bot_ids，运行时遇到多个私聊入口同时命中会标记冲突而不是静默选一个；带附件事件的 workbench 消息新增文件处理规则，要求先识别类型、优先 extract_file_text、生成摘要，再按用户意图写 results/ 清单或交付物。
原因：QQ/微信私聊入口本质是分配给某个角色的外部平台交流权限，不应被多个任务抢占；外部文件应作为智能体输入由提示词引导处理，不在代码层做平台专用任务分支。
验证：python -m py_compile 覆盖 agent_workbench、task_trigger 和 task_trigger API；临时服务层 smoke 验证重复私聊接口被阻止、最近私聊入口返回归属、附件消息包含 materials/inbox 和 extract_file_text 处理规则；npm run build 通过，仅保留既有 Vite 大 chunk 警告。
后续：真实 QQ/微信消息测试后，可在角色管理页用最近私聊事件套用实际 bot_id/conversation_id/sender_id；图片 OCR、语音转写、URL 附件下载和文件回发仍不在本轮实现。
```

```text
日期：2026-06-19
变更：agent_toolkit 新增资料文件文本抽取工具
模块：agent-dispatch
改动：file_system 新增 extract_file_text，只读抽取文本/PDF/Office/图片等资料文件内容；read_file 保持文本/代码、行号定位和编辑前确认职责；默认系统提示、工具规划提示和运行时 guardrails 增加文件读取分级策略；文档记录 py---run 作为授权后兜底脚本方案。
原因：智能体需要处理 QQ/微信、角色 materials 和文件库中的多格式资料，但不应把多格式解析混入现有 read_file 的行号和大文件保护逻辑。
验证：py_compile 覆盖 agent_toolkit 文件工具、提示词和 API；临时工作区 smoke 验证 extract_file_text 注册、文本抽取、read_file 保持可用、白名单外路径拒绝。
后续：如需提升扫描 PDF/图片能力，需要单独配置 OCR 或视觉模型依赖。
```

```text
日期：2026-06-19
变更：智能体外部附件 inbox 7 天保留策略
模块：agent-workbench, task-trigger
改动：AgentWorkbenchService 新增 materials/inbox 过期清理器，后端启动时后台运行，默认每 6 小时扫描 data/chaco/agent/<agent_id>/materials/inbox/ 并删除超过 7 天的文件；普通 materials、work、results 不受影响；提示词和文档明确 inbox 是 7 天保留的原件备份。
原因：QQ/微信等外部文件需要在智能体内部保留一段时间供后续处理，但不应长期堆积，也不应影响 results 中的正式交付。
验证：py_compile 覆盖 agent_workbench、task_trigger 和 app 初始化；临时目录 smoke 验证旧 inbox 文件会删除，新 inbox 文件与 results 文件保留。
后续：如需要调整保留期，可通过 CHACO_AGENT_INBOX_RETENTION_DAYS 配置。
```

```text
日期：2026-06-19
变更：AstrBot 外部附件进入角色资料目录
模块：agent-workbench, task-trigger
改动：/api/task-triggers/events/astrbot 兼容 multipart/form-data；AstrBot 私聊和任务插件在能拿到本地文件路径时随事件上传附件；task-trigger 命中角色后把附件保存到 data/chaco/agent/<agent_id>/materials/inbox/，并在 workbench 消息中写入 materials/inbox/... 可读路径；提示词明确 materials/inbox 是原件备份，不移动/删除，用户意图为接收、转交、归档或提交时由智能体在 results/ 写入交付副本、整理后文件或交付清单；纯附件消息允许用默认文本进入；普通资料导入仍保持写入 materials/。
原因：外部 QQ/微信文件应作为角色资料输入进入工作台，并保留一段时间供智能体后续处理；但不应在代码层为“接收文件任务”做专门分支，也不应由后端默认污染 results。
验证：py_compile 覆盖 task_trigger、agent_workbench 和两个 AstrBot 插件；scenario_task_trigger_astrbot_event.py 通过；临时服务层 smoke 验证上传文件记录为 materials/inbox/demo.txt 且路径进入 run 消息。
后续：真实 AstrBot 文件组件是否暴露本地 path 仍依赖平台适配器；若只提供 URL/文件名，当前只记录元数据，不自动下载。
```

```text
日期：2026-06-19
变更：Home 与 Workspace 增加文件上传入库入口
模块：file-manage, frontend-ui
改动：新增 /api/workspace/files/upload 通用上传接口，移动端 /mobile/upload 复用同一上传逻辑；上传默认进入 library，按后缀直接写入 documents/images/tables/code/audio/video/archives/others，并记录 recent_imports、触发摘要/检索缓存刷新；摘要刷新和向量索引前后复查文件仍存在，避免上传后立刻删除时后台任务复活索引；Home 文件统计面板新增“上传文件”按钮；/workspace 工具栏新增小型“上传”按钮，上传后自动切到“最近接收”。
原因：后续不再依赖悬浮窗交付用户新增文件，需要在首页和资料库页直接把文件送入正式文件库整理机制。
验证：py_compile server/app/views/workspace.py、chaco_file_manager.py 通过；临时后端烟测 POST /api/workspace/files/upload 一次上传 2 个 txt 文件，返回 uploaded_count=2，归档路径为 documents/...，/api/workspace/files?scope=recent_imports 可见；测试文件和测试索引已清理。
后续：如需大文件体验优化，再补上传进度、失败详情列表和后台摘要生成状态。
```

```text
日期：2026-06-18
变更：悬浮助手取消默认自动启动
模块：floating-assistant
改动：保留 server/app/extend_util/floating_assistant 和 /api/floating-assistant/start 手动启动入口，但将 CHACO_AUTO_START_FLOATING_ASSISTANT 改为显式开启才自动启动；scripts/windows/run_server.ps1 默认写入 false；本机 server/.env 增加 CHACO_AUTO_START_FLOATING_ASSISTANT=false；停止当前已运行的悬浮助手子进程。
原因：悬浮窗暂时保留程序但不随桌面端/后端启动自动拉起，避免启动后多出 Live2D/浮窗进程。
验证：py_compile process_manager.py、floating_assistant.py、server/__init__.py 通过；is_auto_start_enabled 在未设置/false 时返回 False，在 1 时返回 True；/api/floating-assistant/status 显示 running=false；当前只剩后端主 python 进程。
后续：如需手动测试悬浮助手，仍可调用 /api/floating-assistant/start 或运行 run_floating_preview.bat。
```

```text
日期：2026-06-18
变更：AstrBot 私聊回复体验收紧
模块：agent-workbench
改动：在 task-trigger 生成 workbench 消息时，针对 astrbot_private/private 会话追加私聊回复规则，要求最终回复短、自然、可直接发回 QQ/微信，不默认包含 results/ 路径、完成清单、关键文件或内部过程；agent_workbench 通用系统提示补充私聊例外规则；同步收紧运行态“外部消息测试助手”的 persona/system_prompt/任务交付要求。
原因：QQ/微信私聊链路已经跑通，但早期回复会把内部结果文件路径和系统测试清单直接发给联系人，单人场景体验偏生硬。
验证：chat/.desktop/python-env/python.exe -m py_compile server/app/extend_util/task_trigger/service.py server/app/core_tool/agent_workbench/service.py 通过；模拟 astrbot_private+qq 私聊事件命中 conversation 白名单并 completed，reply_source 内容为自然短回复且不含 results/ 路径；模拟 reply_source 已标记 sent，避免 AstrBot 向假会话源重试。
后续：用真实 QQ/微信各发一条普通短消息，确认真实回包不再带内部路径；后续正式角色可按联系人/任务分别配置更具体的回复风格。
```

```text
日期：2026-06-18
变更：AstrBot 私聊优先稳定性补强
模块：agent-workbench
改动：优化 chaco_private_chat 与 chaco_task_trigger 插件的平台识别和发送者提取，优先读取 AstrBot 的 get_platform_name/get_platform_id/get_sender_id/get_sender_name/session_id，微信会话根据 weixin/wechat 标识和 @im.wechat 后缀识别为 wechat；当前外部消息测试助手的 astrbot_private 私聊入口收紧到已验证的 QQ/微信 conversation_id；/api/task-triggers/deliveries 对 astrbot_private 查询也要求 AstrBot plugin token。
原因：真实单人私聊已能返回，但微信事件曾被记录为 platform=qq，且私聊触发器过宽；单人私聊是优先场景，需要先保证平台区分、会话范围和投递访问权限稳定。
验证：python -m py_compile integrations/astrbot/astrbot_plugin_chaco_private_chat/main.py integrations/astrbot/astrbot_plugin_chaco_task_trigger/main.py server/app/views/task_trigger.py 通过；插件同步到 data/astrbot/plugins 并重启 AstrBot；重启 Electron 后端后 /api/task-triggers/triggers 显示 QQ/微信私聊白名单；无 token 查询 astrbot_private deliveries 返回 403，有 token 查询成功；Docker 内访问 Chaco health 成功。
后续：请用真实 QQ 和微信私聊各发一条新消息，确认新事件 platform 分别为 qq/wechat，sender_id 能否从 AstrBot 事件中取到；若 sender_id 仍为空，后续以 conversation_id 作为单人私聊主键即可。
```

```text
日期：2026-06-18
变更：AstrBot 真实运行链路启动验证
模块：agent-workbench
改动：启动 Electron 桌面端并确认 Chaco 后端在 127.0.0.1:7000 健康；确认 AstrBot Docker 容器可通过 host.docker.internal:7000 访问 Chaco；把外部消息测试助手写入桌面端运行态数据目录；修正 chaco_private_chat 轮询 ready delivery 时使用 source_type=astrbot_private，并同步到 AstrBot 已安装插件目录后重启容器。
原因：桌面端后端读取 %APPDATA%/chat-vue/runtime/data/agents.json，不读取项目目录 data/agents.json；若不写入运行态数据，/api/task-triggers/triggers 会为空。私聊插件若继续轮询 source_type=astrbot，会导致私聊回复无法由正确插件取回。
验证：/api/system/health 返回 ok；Docker 内部访问 http://host.docker.internal:7000/api/system/health 成功；/api/task-triggers/triggers 返回 4 个动态触发器；模拟 astrbot_private+qq 私聊事件成功创建 agent-workbench run，run completed，并生成 reply_source/results delivery。模拟事件使用假 unified_msg_origin，导致 AstrBot 日志出现不合法 session 警告，已将模拟投递标记 sent 清理。
后续：用真实 QQ/微信消息测试后，记录实际 conversation_id、sender_id 和机器人自身 sender_id，并写入对应任务模块的白名单/忽略列表。
```

```text
日期：2026-06-18
变更：新增 AstrBot 私聊直连插件
模块：agent-workbench
改动：新增 integrations/astrbot/astrbot_plugin_chaco_private_chat，注册为 chaco_private_chat；该插件只转发 private/friend/direct 消息，默认不要求 /task 前缀，source_type=astrbot_private；复制到 data/astrbot/plugins 并生成 AstrBot 配置，沿用 Chaco plugin_token；外部消息测试助手新增 astrbot_private 的 QQ/微信触发绑定。
原因：私聊场景应像正常对话，不需要每次输入 /task；群聊仍保留 /task 前缀，避免所有群消息进入 Chaco。
验证：python -m json.tool data/agents.json 通过；python -m json.tool integrations/astrbot/astrbot_plugin_chaco_private_chat/_conf_schema.json 通过；python -m py_compile integrations/astrbot/astrbot_plugin_chaco_private_chat/main.py 通过；docker logs 确认 chaco_private_chat 与 chaco_task_trigger 均加载；task_trigger_service 检查外部消息测试助手动态生成 4 个触发器。
后续：真实私聊测试后记录 conversation_id/sender_id，按个人联系人收紧触发范围。
```

```text
日期：2026-06-18
变更：新增外部消息测试角色
模块：agent-workbench
改动：在 data/agents.json 新增“外部消息测试助手”，包含“外部消息应答测试”任务模块；该模块绑定 AstrBot QQ 和微信入口，默认匹配 /task 前缀，不限制 conversation_id，输出策略为直接生成 reply_source ready 回复。
原因：便于在真实 QQ/微信接入后直接发消息验证 AstrBot -> Chaco -> agent-workbench -> AstrBot 回发链路。
验证：python -m json.tool data/agents.json 通过；通过 agent_workbench_service/task_trigger_service 检查到该角色动态生成 2 个触发器。
后续：真实测试成功后，将 conversation_id 和机器人自身 sender_id 写入该任务模块，收紧触发范围并避免机器人自回环。
```

```text
日期：2026-06-17
变更：AstrBot 默认连接配置收敛
模块：agent-workbench
改动：在 server/.env 写入 CHACO_ASTRBOT_BASE_URL、CHACO_ASTRBOT_PLUGIN_TOKEN、CHACO_ASTRBOT_POLL_INTERVAL_SECONDS、CHACO_ASTRBOT_AUTO_SEND_READY；AstrBot 插件 schema 默认按同机 Docker 使用 http://host.docker.internal:7000，并将 command_prefixes 默认设为 /task；README 改为说明默认情况下只需从 Chaco 复制 plugin_token。
原因：降低首次接入 AstrBot 的配置量，避免把每条平台消息都转给 Chaco。
验证：python -m json.tool integrations/astrbot/astrbot_plugin_chaco_task_trigger/_conf_schema.json 通过。
后续：真实 AstrBot 容器中填写 plugin_token，发 /task 测试消息后再记录 conversation_id 和机器人自身 sender_id。
```

```text
日期：2026-06-17
变更：外部消息入口并入角色任务模块
模块：agent-workbench, frontend-ui
改动：撤回独立 /task-triggers 前端页和智能体页入口；/multi-agent 保持主任务处理界面；/agent-management 的任务模块新增“外部消息入口”配置，可设置 AstrBot/Webhook/手动来源、平台、会话/发送者白名单、命令前缀、关键词、@要求和回复确认策略；agent_workbench 规范化保存 task_goals[].trigger_bindings；task_trigger 服务读取角色任务模块绑定并动态生成内部触发器，同时保留旧 triggers.json 兼容；新增 scenario_task_trigger_profile_binding.py 验证只依赖角色任务模块绑定即可触发对应角色 run；AstrBot 插件 README 和设置页说明改为连接层配置。
原因：QQ/微信等外部消息只是任务输入来源之一，不应替代原有智能体聊天任务机制，也不需要单独消息处理 UI。
补充：修复角色管理页加载任务模块外部入口时误读 trigger_bindings 的前端错误，并将“@要求”默认值与后端保持一致，避免普通群消息配置后意外无法触发。
验证：python -m py_compile server/app/core_tool/agent_workbench/service.py server/app/extend_util/task_trigger/service.py server/app/views/user.py scripts/windows/scenario_task_trigger_profile_binding.py scripts/windows/scenario_task_trigger_astrbot_event.py scripts/windows/scenario_task_trigger_api_token.py 通过；python scripts/windows/scenario_task_trigger_profile_binding.py 通过；python scripts/windows/scenario_task_trigger_astrbot_event.py 通过；python scripts/windows/scenario_task_trigger_api_token.py 通过；cd chat && npm run build 通过，仅保留既有大 chunk 警告。
后续：在真实 AstrBot Docker 环境中试跑 QQ/微信消息收发；确认旧 /workbench-assignments 和 /api/agent-workbench-ext 无默认入口依赖后再删除。
```

```text
日期：2026-06-17
变更：AstrBot Chaco task-trigger 插件与连接设置
模块：agent-workbench, frontend-ui
改动：新增 integrations/astrbot/astrbot_plugin_chaco_task_trigger 插件目录，包含 metadata.yaml、_conf_schema.json、main.py、requirements.txt 和 README；插件监听 AstrBot 消息并转发 Chaco 标准事件，轮询 ready 的 reply_source delivery 并回写 mark-sent；/api/task-triggers AstrBot 入口、AstrBot delivery 查询和 mark-sent 支持 CHACO_ASTRBOT_PLUGIN_TOKEN 校验；设置页新增 AstrBot/任务触发器分区，旧飞书分区标记为 legacy；delivery payload 保留 unified_msg_origin 供 AstrBot 回发。
原因：真实 QQ/微信/飞书连接交给 AstrBot Docker，Chaco 只管理标准事件、触发器规则、角色任务执行和输出投递。
验证：python -m py_compile server/app/extend_util/task_trigger/models.py server/app/extend_util/task_trigger/store.py server/app/extend_util/task_trigger/service.py server/app/extend_util/task_trigger/__init__.py server/app/views/task_trigger.py server/app/views/user.py server/app/__init__.py scripts/windows/scenario_task_trigger_astrbot_event.py scripts/windows/scenario_task_trigger_api_token.py 通过；AstrBot 插件 main.py ast 语法解析通过；scenario_task_trigger_api_token.py 通过，覆盖无 token 403、有 token 正常；scenario_task_trigger_astrbot_event.py 通过，覆盖 unified_msg_origin 写入 delivery；cd chat && npm run build 通过，仅保留既有大 chunk 警告。
后续：在真实 AstrBot Docker 环境中试跑 QQ/微信消息收发；确认插件 API 与当前 AstrBot 版本完全兼容后再清理旧 agent_workbench_ext。
```

```text
日期：2026-06-17
变更：agent-workbench task-trigger 后端最小闭环
模块：agent-workbench
改动：新增 server/app/extend_util/task_trigger，包含 TaskTrigger、TaskEvent、OutputDelivery、JSON 存储、事件匹配、去重、manual/schedule/AstrBot/webhook 入口、run 状态同步和输出投递记录；新增 /api/task-triggers 蓝图并注册到应用；新增 scenario_task_trigger_astrbot_event.py，用临时数据和 mock workbench 验证标准事件链路。
原因：将 QQ/微信/飞书等平台连接交给 AstrBot Docker 插件后，Chaco 需要一个更窄的触发器层，只负责接收标准事件、触发角色 run 和记录投递，不继续强化旧 agent_workbench_ext connector。
验证：python -m py_compile server/app/extend_util/task_trigger/models.py server/app/extend_util/task_trigger/store.py server/app/extend_util/task_trigger/service.py server/app/extend_util/task_trigger/__init__.py server/app/views/task_trigger.py server/app/__init__.py scripts/windows/scenario_task_trigger_astrbot_event.py 通过；python scripts/windows/scenario_task_trigger_astrbot_event.py 通过，覆盖 AstrBot QQ 事件匹配、message_id 去重、未匹配忽略、run payload、completed 后生成 reply_source/results delivery。
后续：将外部消息入口配置并入角色任务模块；旧 /api/agent-workbench-ext 与 WorkbenchAssignmentView 确认无引用后再删除。
```

```text
日期：2026-06-17
变更：agent-workbench 外部触发层重构方案
模块：agent-workbench
改动：新增 task-trigger-redesign.md，明确保留 core_tool/agent_workbench，删除重做 agent_workbench_ext；新 task-trigger 只负责 AstrBot/定时/手动标准事件触发、角色任务匹配、run 创建、状态同步和输出投递；同步更新模块文档、待办和项目索引。
原因：QQ/微信/飞书等平台连接将交给 Docker 中运行的 AstrBot 和 Chaco 插件，Chaco 不再维护各平台 connector。
验证：文档变更，无代码验证。
后续：按新设计实现 task_trigger 模块、/api/task-triggers、模拟脚本和角色任务模块外部消息入口，再清理旧 agent_workbench_ext。
```

```text
日期：2026-06-16
变更：智能体页面 UI 重绘说明
模块：frontend-ui, agent-workbench
改动：新增 doc/modules/frontend-ui/agent-workbench-ui-redraw-brief.md，整理 /multi-agent 智能体页面的页面定位、现有功能、必须保留的交互、布局建议和 AI 重绘提示词要点。
原因：后续准备用 AI 辅助重绘智能体页面，需要先固定功能边界，避免重绘时丢失资料导入、执行过程、结果提交和角色管理入口。
验证：文档变更，无代码验证。
后续：基于截图和重绘方案改 TeamWorkspace.vue。
```

```text
日期：2026-06-15
变更：能力中心与专项角色授权边界统一并完成第一版页面收敛
模块：agent-dispatch, agent-workbench, frontend-ui
改动：明确能力中心只维护系统级能力目录和管家/主智能体可用状态；专项角色的 skills/tools/MCP 授权继续放在 /agent-management；capability-manage 改为用弹窗承载 Skill 创建、Skill 导入和 MCP 注册；Skill Builder commit 支持 make_available，保存后可直接写入管家 available_skill_ids；设置页文案改为管家能力中心；能力中心、Skill 创建和 Skill 导入统一为 TopicNews/file/workbench 类深色固定工作台视觉。
原因：避免把 IntactView/管家智能体的能力管理与 agent-workbench 专项角色能力分配混为一个页面或一组字段。
验证：python -m py_compile server/app/views/skills.py 通过；cd chat && npm run build 通过，仅保留既有 chunk 体积警告。
后续：补能力测试入口、MCP 连接状态细化和角色引用只读展示。
```

```text
日期：2026-06-11
变更：search-knowledge 记忆质量报告对话抽取试跑
模块：search-knowledge
改动：memory_quality_cases.json 增加 dialogue_cases；test_memory_quality_report.py 增加 --include-dialogue-extraction，可调用真实工作记忆抽取器并在报告中展示结果；默认不启用，避免本地模型波动影响常规门禁。
原因：需要开始验证完整 user/assistant 对话片段下的抽取效果，而不是只验证结构化候选。
验证：默认 test_memory_quality_report 通过；带 --include-dialogue-extraction 试跑通过，抽取“项目文档精简”偏好且未保存“帮我看一下页面”一次性请求。
后续：为 dialogue_cases 增加期望检查；评估模型返回 confidence=0.0 时是否需要归一化下限。
```

```text
日期：2026-06-11
变更：search-knowledge 记忆质量报告可配置样例集
模块：search-knowledge
改动：新增 memory_quality_cases.json；test_memory_quality_report.py 支持 --cases-file，从样例集读取候选记忆、查询和期望；报告输出 Expectations；任一期望失败时脚本退出非 0。
原因：后续加入真实对话质量样例时不应改脚本代码，只维护样例和期望结果。
验证：test_memory_quality_report 通过，11 项期望 0 失败；test_memory_quality_packets 通过；pytest tests/unit/test_core_modules.py -q 为 41 passed。
后续：支持完整 user/assistant 对话片段驱动抽取器，而不只使用结构化候选。
```

```text
日期：2026-06-11
变更：search-knowledge 记忆质量报告脚本
模块：search-knowledge
改动：新增 test_memory_quality_report.py，用合成真实风格样例生成 report.md/report.json，展示工作记忆接受/拒绝、长期事实提升、语义查询、低质量过滤和 memory_packet 分区；语义检索相关度过滤明显泛词 bigram，降低“用户请求帮助”类查询误召回；文档补充质量报告说明。
原因：后续调记忆质量需要可读报告，不能只看单元测试通过与否。
验证：py_compile 通过；test_memory_quality_report 通过并生成 report.md/report.json；test_memory_quality_packets 通过；pytest tests/unit/test_core_modules.py -q 为 41 passed。
后续：把报告扩展为可配置样例集，并支持用户提供对话片段和期望记忆结果。
```

```text
日期：2026-06-11
变更：search-knowledge 语义记忆来源和证据字段
模块：search-knowledge
改动：工作记忆和长期语义事实新增 source_type/source_ref/evidence_text/evidence_level；日结整理传递证据字段；TinyDB semantic_facts 入库、更新、查询和列表接口兼容这些字段；召回排序根据证据等级和来源进行轻量加权；补充证据字段测试和文档。
原因：记忆质量优化需要知道信息来自用户原话、助手总结、日结推断还是文件资料，避免只靠文本内容判断可信度。
验证：py_compile 通过；test_memory_quality_packets 通过；test_knowledge_intent_resolver 通过；pytest tests/unit/test_core_modules.py -q 为 41 passed。
后续：在 semantic-memory UI 和质量报告中展示来源/证据，支持人工确认、降级和清理。
```

```text
日期：2026-06-11
变更：search-knowledge 记忆质量过滤和抽取规则收紧
模块：search-knowledge
改动：工作记忆抽取 prompt 明确不保存一次性操作请求和低信息摘要；归一化阶段过滤低价值工作记忆；日结 fallback 不再把低价值请求升为长期事实；KnowledgeAgent.run_sync 与 run_text_only 统一低质量过滤；补充记忆质量样例。
原因：当前速度可接受，优先减少记忆污染和弱相关召回，提升抽取、存储和最终上下文质量。
验证：py_compile 通过；test_memory_quality_packets 通过；test_knowledge_intent_resolver 通过；pytest tests/unit/test_core_modules.py -q 为 41 passed。
后续：补真实对话样例和记忆质量报告，观察是否误过滤有效短计划。
```

```text
日期：2026-06-11
变更：search-knowledge 记忆库现状梳理与诊断脚本
模块：search-knowledge
改动：补充记忆库设计文档和待办，明确工作记忆、语义事实、实体关系、记忆片段、历史对话以及文件库/知识库/专题新闻边界；新增合成数据诊断脚本 test_memory_retrieval_perf.py。
原因：后续优化记忆库前需要先固定内部结构和可重复的性能观察入口。
验证：py_compile 通过；test_memory_quality_packets 通过；test_knowledge_intent_resolver 通过；合成检索诊断 300/1000 条通过，1000 条查询平均约 70ms。
后续：评估 run_sync/run_text_only 结果过滤差异，并考虑 semantic_facts 与 working_memory 缓存。
```

```text
日期：2026-06-10
变更：file-manage 大文件库压测脚本
模块：file-manage
改动：新增 server/scripts/test_file_manage_large_library_perf.py，在临时目录构造归档文件和摘要库，验证 cold 查询、连续 warm 查询、clear_search_doc_cache 后查询的耗时和 list_files/get_all_summaries 调用计数；file-manage 文档记录 500/5000 文件基线。
原因：确认文件库文件数量增大后检索仍可用，并量化路径列表缓存和检索文档缓存的收益。
验证：500 文件压测通过；5000 文件压测通过，cold 约 1.3-1.4s，warm 平均约 165ms；python -m py_compile server/scripts/test_file_manage_large_library_perf.py 通过。
后续：大文件库 warm 查询仍会扫描内存 docs 做 BM25/keyword 排序，后续可引入倒排索引或 SQLite/FTS。
```

```text
日期：2026-06-10
变更：file-manage 归档路径列表短 TTL 缓存
模块：file-manage
改动：smart_find_file 的检索准备阶段增加归档路径列表缓存，默认 5 秒 TTL；clear_search_doc_cache 同时清理路径列表缓存和检索文档缓存；归档、上传、移动、删除、自动整理、摘要刷新和缺失摘要清理会主动失效路径缓存。
原因：减少连续文件检索时反复递归枚举归档目录的成本，同时保留外部手动投放文件后的短延迟可见性。
验证：python -m py_compile server/app/core_tool/file/file_agent/tools/file_tools.py tests/unit/test_core_modules.py 通过；python -m pytest tests/unit/test_core_modules.py -q 为 41 passed。
后续：增加大文件量压测脚本；摘要库升级 SQLite；文件仓库 UI 展示 domain/source/content_kind。
```

```text
日期：2026-06-10
变更：file-manage 检索文档缓存和向量结果边界修正
模块：file-manage
改动：smart_find_file 增加内存检索文档缓存，按摘要库路径和归档文件路径列表复用；归档、上传、自动整理、摘要刷新和清理入口主动调用 clear_search_doc_cache；usage_count 更新不再打穿缓存；向量检索结果按 file_path 对齐摘要库元数据后再执行 domain 过滤，避免旧向量索引缺少 library_domain 时混入 topic_news。
原因：减少普通文件检索重复读取摘要库和构建 tokens 的成本，同时保持专题新闻资料与普通文件库的边界。
验证：python -m py_compile server/app/core_tool/file/file_agent/tools/file_tools.py server/app/core_tool/file/chaco_file_manager.py tests/unit/test_core_modules.py 通过；python -m pytest tests/unit/test_core_modules.py -q 为 40 passed。
后续：减少每次检索的目录枚举成本；摘要库升级 SQLite；增加大文件量压测脚本；文件仓库 UI 展示 domain/source/content_kind。
```

```text
日期：2026-06-10
变更：agent-workbench 结果提交写入 file-manage 任务结果元数据
模块：agent-workbench, file-manage
改动：agent_workbench_service.submit_profile_results 复制 results/ 文件到 Chaco 文件库后，调用文件注册时写入 library_domain=task_result、source_module=agent-workbench、content_kind=report、profile_id 和角色标签；file-manage 文档同步标记该后续项完成。
原因：让智能体任务产物能进入普通文件检索，同时能与用户手动归档资料、上传资料和专题新闻资料区分。
验证：py_compile 通过；python -m pytest tests/unit/test_core_modules.py -q 为 37 passed。
后续：文件仓库 UI 展示 domain/source/content_kind；摘要库缓存或 SQLite；大文件量压测。
```

```text
日期：2026-06-10
变更：file-manage 文件注册元数据和候选召回优化
模块：file-manage, task-router, topic-news-report
改动：新增 doc/modules/file-manage 模块文档；file_summaries 兼容新增 library_domain/source_module/content_kind/tags/project_id/profile_id/task_id/report_date 等元数据；归档和上传入口写入默认来源元数据；smart_find_file 支持 result_limit、recall_limit、include_domains、exclude_domains，并默认排除 topic_news/system 域；检索结果返回 domain/source/kind/tags；FileAgent 新增 recall 模式，reference/file_name 保留候选 candidates；task_processor 透传 recall_limit 和 domain 过滤参数；提示词补充 recall 和专题新闻边界。
原因：文件库需要在大量归档资料中先召回候选、再选择部分资料交给后续阶段，同时避免专题新闻资料污染普通文件检索。
验证：py_compile 通过；python -m pytest tests/unit/test_core_modules.py -q 为 36 passed；server/scripts/test_file_manage_prompt_standardization.py 通过；server/scripts/test_file_lookup_routing_fields.py 通过；server/scripts/test_file_lookup_ranking_quality.py 通过。
后续：agent-workbench 结果提交补 task_result 元数据；摘要库缓存或 SQLite；大文件量压测；文件仓库 UI 展示 domain/source/content_kind。
```

```text
日期：2026-06-10
变更：学习工作台迁出为独立软件
模块：study-workbench, study-migration, frontend-ui, file-manage
改动：在 Chaco 同级目录创建 StudyWorkbenchApp，复制 study_workbench、agent_toolkit、学习页、学习 API、workspace 最小接口和 data/study_docs；StudyWorkbenchApp 新增最小 Quart 后端壳和 Vite 前端壳；Chaco 删除 /api/study-docs 后端注册、study_workbench 包、study_docs 视图、学习页、studyDocs API、study 组件、学习脚本、学习数据目录和旧 study-workbench 文档；前端导航和路由移除 /study-docs；项目索引改为只保留 study-migration 迁出记录；同步移除 test_core_modules 中已失效的旧团队工作流单测引用。
原因：学习资料处理后续改为独立软件，Chaco 主程序回到文件资料管理、任务规划和智能体调度中枢定位。
验证：StudyWorkbenchApp 后端 app 创建成功，仅注册 study_docs 和 workspace 蓝图；StudyWorkbenchApp 前端 npm install 后构建通过；Chaco 后端 py_compile 通过；Chaco 前端 npm run build 通过，仅保留既有大 chunk 提示；python -m pytest tests/unit/test_core_modules.py -q 为 33 passed。
后续：调整 Chaco 文件仓库 UI 文案为任务结果/智能体提交。
```

```text
日期：2026-06-09
变更：distributed-dev 子任务分发复用 delegate-agent 任务包
模块：delegate-agent, distributed-dev
改动：delegate-agent 为每次外部委托生成 task_brief.md、task_request.json、final_report_template.md 和 workspace/；CLI 模板支持 {WORKSPACE_DIR} 等变量并注入 UTF-8 环境；Codex 默认使用 workspace-write + add-dir，Claude 默认使用 acceptEdits + add-dir；distributed-dev 子任务分发统一调用 delegate_agent_service.run_sync，不再直接调用本机 provider 或 peer 请求；peer 入站允许 distributed_dev_subtask reason，并通过 task_input.meta.target_provider 指定远端 provider。
原因：让本系统承担资料管理、计划拆分和状态汇总，外部智能体只负责执行子任务并把结果写回任务包。
验证：`python -m compileall server/app/core_tool/delegate_agent server/app/core_tool/distributed_dev server/app/views/agent.py` 通过；UTF-8 读取 `data/external_agents/config.json` 可正常显示中文和 CLI 模板；轻量服务层检查确认 `peer_provider` 会写入 `task_input.meta.target_provider`，入站校验接受 `distributed_dev_subtask`，blocked 结果不会被误判为 completed；本机 Claude CLI workspace 写入烟测此前通过，远程双节点 peer_provider 后续在真实节点开启后补测。
后续：补远程双节点分发回归；Codex 结构化报告仍需增强。
```

```text
日期：2026-06-09
变更：四个运行模块并行兼容检查和隔离修正
模块：IntactView, agent-dispatch, agent-workbench, topic-news-report
改动：新增 local_toolkit、local_toolkit_child、local_toolkit_subtask 执行 lane；本地 agent_toolkit 外层异步调用进入 local_toolkit lane，不再占用 control lane；MCP 子 agent、agent skill 子 agent 和 split 子任务进入本地工具专用子队列；topic-news 的 AI profile 草案生成、智能检索、列表和统计类文件扫描改为后台线程执行；task_processor_dispatch_queue 增加失败统计并捕获 worker 异常，避免单次任务异常导致队列消费线程退出；同步补充模块运行隔离文档。
原因：避免 IntactView、agent-dispatch、agent-workbench 和 topic-news 任一长任务占住后端事件循环、远程控制 lane 或工作台 lane，降低页面切换卡住和模块互相牵制风险。
验证：`chat\.desktop\python-env\python.exe -m compileall server\app\core_tool\core\execution_lanes.py server\app\core_tool\core\chat_glm.py server\app\views\topic_news.py server\app\core_tool\agent_toolkit\service.py server\app\core_tool\agent_toolkit\mcp\mcp_proxy_tool.py server\app\core_tool\agent_toolkit\skill\agent_runtime.py server\app\core_tool\agent_toolkit\tools\split_task_tool.py` 通过；轻量 lane 并行脚本确认 workbench/local_toolkit 长任务运行时 control、interactive、workbench、local_toolkit_child、local_toolkit_subtask 短任务可独立返回且最终 inflight 为 0；`scenario_agent_workbench_auto_task_goal.py`、`scenario_agent_workbench_delegate_policy.py` 和 topic-news 线程 helper smoke 通过；`cd chat && npm run build` 通过，仅既有 Vite 大 chunk 警告。
后续：TaskProcessor 当前仍因内部状态共享按进程串行执行；这是任务模式吞吐限制，不是系统级卡死。
```

```text
日期：2026-06-08
变更：agent-workbench 默认自动识别任务目标
模块：agent-workbench, frontend-ui
改动：agent_workbench_service 在未传 task_goal_id 时按任务目标 trigger_examples、tags、title 做保守自动匹配，并在 run 中记录 task_goal_selection；未命中时保持普通 local 聊天；/multi-agent 任务目标下拉改为小型可选覆盖入口，默认显示“自动”；新增 workbench 专用执行 lane，避免长任务占用 control lane；同步 API 入口改为在线程池等待，不直接阻塞 Quart 事件循环；新增 scripts/windows/scenario_agent_workbench_auto_task_goal.py 覆盖自动命中、未命中和手动覆盖。
原因：角色聊天不应要求用户每轮选择任务，任务目标应由调度层轻量识别，手动选择仅用于明确覆盖。
验证：`chat\.desktop\python-env\python.exe -m compileall server\app\core_tool\core\execution_lanes.py server\app\core_tool\agent_workbench\service.py server\app\views\agent_workbench.py server\app\views\agent_workbench_ext.py scripts\windows\scenario_agent_workbench_auto_task_goal.py scripts\windows\scenario_agent_workbench_delegate_policy.py` 通过；`scenario_agent_workbench_auto_task_goal.py`、`scenario_agent_workbench_delegate_policy.py`、`scenario_agent_workbench_connector_event.py`、`smoke_agent_workbench_ext.py`、`scenario_agent_workbench_scheduler.py` 通过；轻量 lane 并行检查确认 control/workbench 统计分离；`cd chat && npm run build` 通过，仅既有 Vite 大 chunk 警告。
后续：真实使用中若触发词不足，再在角色任务目标中补 trigger_examples；暂不引入模型路由，避免普通聊天误触发。
```

```text
日期：2026-06-07
变更：topic-news-report 入库稳定性和实体质量修正
模块：topic-news-report, search-knowledge
改动：KB bridge 在知识库未启用时返回 disabled 明确状态；修复知识库注册表 Lock 二次加锁导致的建库死锁；KnowledgeBaseManager 改为创建 KB 不加载 embedding、写入/检索时懒加载；KB sync state 记录 queued/task_id，后台失败可重试；实体抽取过滤正文页面模板、时间缩写和断句碎片；正文缓存命中与新抓取均做基础模板清洗；默认 AI profile 补充 Meta、Apple、Google、Microsoft、Siri、ChatGPT 等实体和别名。
原因：真实 AI 新闻测试暴露自动入库失败诊断不清、建库卡住、正文抓取后实体噪声偏高和入队状态不可重试的问题。
验证：python -m pytest tests/unit/test_topic_news_entity_dedupe.py tests/unit/test_topic_news_collect_normalize.py tests/unit/test_topic_news_run_export.py tests/unit/test_topic_news_kb_bridge.py -q 通过，43 passed；python -m py_compile 通过；临时 topic-news 样本链路实体记录由 33 降到 13，页面噪声消失；临时 CHACO_ENABLE_KNOWLEDGE_BASE=1 + CHACO_DATA_PATH 验证可创建 topic_news 独立 registry/collection 并提交 6 个文档入队；cd chat && npm run build 通过，仅既有 Vite 大 chunk 警告。
后续：当前环境缺 sentence_transformers 时后台向量写入仍会失败，需在桌面/部署环境补齐 embedding 依赖或改为可配置远端 embedding。
```

```text
日期：2026-06-07
变更：topic-news-report 采集交互、自动入库和模型日报增强
模块：topic-news-report, frontend-ui, search-knowledge
改动：新增 TopicNewsJobRunner 和 /api/topic-news/jobs 状态接口，/profiles/<profile_id>/run 默认异步返回 job；采集可按配置自动解析到专题新闻独立资料库；profile 和运行参数支持 auto_parse_kb、content_fetch_enabled、model_report_enabled；DailyReportGenerator 支持工具 LLM 生成中文 Markdown 日报，失败回退规则日报；/topic-news 页面新增自动入库/缓存正文/模型日报开关、异步采集状态、智能检索结果和删除关注组入口。
原因：避免新闻采集超过前端请求超时，并让采集结果能自动进入模型可检索资料库，同时提升日报质量和页面检索能力。
验证：python -m py_compile server/app/views/topic_news.py server/app/extend_util/topic_news/models.py server/app/extend_util/topic_news/profile_store.py server/app/extend_util/topic_news/reporter.py server/app/extend_util/topic_news/job_runner.py server/app/extend_util/topic_news/run_service.py 通过；python -m pytest tests/unit/test_topic_news_entity_dedupe.py tests/unit/test_topic_news_collect_normalize.py tests/unit/test_topic_news_run_export.py tests/unit/test_topic_news_kb_bridge.py -q 通过，38 passed；cd chat && npm run build 通过，仅既有 Vite 大 chunk 警告。
后续：用真实 AI 行业关注组跑一次开启“缓存正文+自动入库+模型日报”的端到端采集，观察 LLM 日报质量和自动入库任务状态。
```

```text
日期：2026-06-07
变更：agent-workbench 任务目标新增外部委托执行模式
模块：agent-workbench, frontend-ui
改动：任务目标新增 execution_mode 和 delegate_policy，支持 local、delegate、prepare_then_delegate、auto；agent_workbench_service 按任务目标在本地 agent_toolkit 和 delegate_agent 之间分流，调度器不暴露为 agent_toolkit 工具；delegate 外发任务注入角色目录、任务目标、推荐 MCP、必需能力、资料路径和结果报告要求；prepare_then_delegate 先生成 handoff 并让本地角色整理资料，再调用外部智能体；角色管理页可配置执行方式、外部目标、推荐 MCP、必需能力、准备说明、外发规范和资料路径；新增 scripts/windows/scenario_agent_workbench_delegate_policy.py。
原因：需要让 workbench 管理 Codex/Claude/远程主机等外部智能体工作，同时保持 agent_toolkit 只负责本地执行和工具调用。
验证：`chat\.desktop\python-env\python.exe -m compileall server\app\core_tool\agent_workbench\service.py scripts\windows\scenario_agent_workbench_delegate_policy.py` 通过；`chat\.desktop\python-env\python.exe scripts\windows\scenario_agent_workbench_delegate_policy.py` 通过，覆盖 delegate 和 prepare_then_delegate 两条路径；`cd chat && npm run build` 通过，仅保留既有 pymilvus/pkg_resources 警告和 Vite 大 chunk 警告。
后续：在真实 Codex/Claude 和具体 MCP 场景下做一次端到端任务验证，再决定是否在任务处理页展示 delegate_summary。
```

```text
日期：2026-06-07
变更：agent-workbench 扩展层新增飞书文本消息入口
模块：agent-workbench, frontend-ui
改动：AgentWorkbenchExtService 新增 ingest_feishu_event，支持飞书 URL 验证、verification token 校验、未加密 im.message.receive_v1 文本消息解析、message_id 幂等和 source_type=feishu 工作分配匹配；新增 /api/agent-workbench-ext/connectors/feishu/events；系统设置页和后端 settings 白名单新增 FEISHU_* 配置；工作分配页开放飞书来源并支持 chat_ids、sender_ids、command_prefixes 匹配条件；新增 scripts/windows/scenario_agent_workbench_feishu_event.py。
原因：飞书先作为外部消息触发入口，不把平台适配、回复发送和智能体执行逻辑混在一起。
验证：`chat\.desktop\python-env\python.exe -m compileall server\app\extend_util\agent_workbench_ext server\app\views\agent_workbench_ext.py server\app\views\user.py scripts\windows\scenario_agent_workbench_feishu_event.py scripts\windows\smoke_agent_workbench_ext.py scripts\windows\scenario_agent_workbench_connector_event.py scripts\windows\scenario_agent_workbench_scheduler.py` 通过；`chat\.desktop\python-env\python.exe scripts\windows\scenario_agent_workbench_feishu_event.py` 通过，覆盖 URL 验证、文本消息派发、message_id 去重、非目标事件忽略、空/非文本消息忽略、错误 token、未匹配分配、加密回调拒绝、completed 后生成 results/reply_source delivery；`chat\.desktop\python-env\python.exe scripts\windows\smoke_agent_workbench_ext.py` 通过；`chat\.desktop\python-env\python.exe scripts\windows\scenario_agent_workbench_connector_event.py` 通过；`chat\.desktop\python-env\python.exe scripts\windows\scenario_agent_workbench_scheduler.py` 通过；`cd chat && npm run build` 通过，仅保留既有 pymilvus/pkg_resources 警告和 Vite 大 chunk 警告。
后续：补飞书回复 API、Encrypt Key 加密回调和用户确认后发送 reply_source。
```

```text
日期：2026-06-06
变更：agent-workbench 扩展层新增轻量 scheduler
模块：agent-workbench, frontend-ui
改动：AgentWorkbenchExtService 新增 scheduler_tick、start_scheduler、stop_scheduler 和 get_scheduler_status；schedule 分配读取 source_config，支持 once/run_at、interval/interval_seconds、daily/time 三种轻量配置；新增 scheduler_state.json 记录 last_fire_at、last_source_event_id、next_fire_at；新增 /schedule/status、/schedule/tick、/schedule/start、/schedule/stop API；Quart 应用启动时自动启动 scheduler，关闭时停止；工作分配页支持填写最小 schedule 配置；新增 scripts/windows/scenario_agent_workbench_scheduler.py。
原因：schedule 应先作为触发器层能力，到点调用已有工作分配链路，不把任务执行、项目维护或平台逻辑放进 scheduler。
验证：`chat\.desktop\python-env\python.exe -m compileall server\app\__init__.py server\app\extend_util\agent_workbench_ext server\app\views\agent_workbench_ext.py scripts\windows\smoke_agent_workbench_ext.py scripts\windows\scenario_agent_workbench_scheduler.py scripts\windows\scenario_agent_workbench_connector_event.py scripts\windows\scenario_agent_workbench_external_request.py scripts\windows\scenario_agent_workbench_real_local_task.py` 通过；`chat\.desktop\python-env\python.exe scripts\windows\scenario_agent_workbench_scheduler.py` 通过；`chat\.desktop\python-env\python.exe scripts\windows\smoke_agent_workbench_ext.py` 通过；`chat\.desktop\python-env\python.exe scripts\windows\scenario_agent_workbench_connector_event.py` 通过；`chat\.desktop\python-env\python.exe scripts\windows\scenario_agent_workbench_external_request.py` 通过；`chat\.desktop\python-env\python.exe scripts\windows\scenario_agent_workbench_real_local_task.py` 通过；`cd chat && npm run build` 通过，仅保留既有大 chunk 警告。
后续：如真实使用中需要更复杂规则，再评估 cron 表达式、节假日策略和 UI 状态展示。
```

```text
日期：2026-06-06
变更：agent-workbench 扩展层新增 connector 标准事件入口
模块：agent-workbench, frontend-ui
改动：新增 AgentWorkbenchExtService.ingest_connector_event，把外部消息标准化为 assignment_id/source_type/source_event_id/sender/text/payload 后复用事件去重和 run 调度链路；新增 /api/agent-workbench-ext/connectors/event 和 /connectors/local-webhook；工作分配来源类型增加 local_webhook；新增 scripts/windows/scenario_agent_workbench_connector_event.py 验证本地 webhook/mock connector。
原因：先做触发器层的标准输入契约，后续接飞书、企业微信、QQ 等平台时只需写 connector 适配，不改 agent-workbench 主执行流程。
验证：`chat\.desktop\python-env\python.exe -m compileall server\app\extend_util\agent_workbench_ext server\app\views\agent_workbench_ext.py scripts\windows\smoke_agent_workbench_ext.py scripts\windows\scenario_agent_workbench_connector_event.py scripts\windows\scenario_agent_workbench_external_request.py scripts\windows\scenario_agent_workbench_real_local_task.py` 通过；`chat\.desktop\python-env\python.exe scripts\windows\smoke_agent_workbench_ext.py` 通过；`chat\.desktop\python-env\python.exe scripts\windows\scenario_agent_workbench_connector_event.py` 通过；`chat\.desktop\python-env\python.exe scripts\windows\scenario_agent_workbench_external_request.py` 通过；`chat\.desktop\python-env\python.exe scripts\windows\scenario_agent_workbench_real_local_task.py` 通过；`cd chat && npm run build` 通过，仅保留既有大 chunk 警告。
后续：设计第一个真实外部消息 connector 的鉴权、事件映射、回执确认和失败重试。
```

```text
日期：2026-06-06
变更：agent-workbench 扩展层收敛为触发器
模块：agent-workbench, frontend-ui
改动：移除扩展层中的 ProjectProfile、SoftwareAdapter、projects/software API 和对应 dry-run 脚本断言；新增 /api/agent-workbench-ext/schedule/trigger，并让 schedule 事件复用工作分配、收件箱去重、agent_workbench run、状态同步和输出路由计划；工作分配页面来源类型增加 schedule，移除长期项目占位；文档同步明确项目维护和软件操作交给角色 skills/tools/MCP。
原因：agent_workbench_ext 应作为外部/定时事件触发层，避免把软件适配、GUI 自动化和长期项目执行策略堆在这一层。
验证：`chat\.desktop\python-env\python.exe -m compileall server\app\extend_util\agent_workbench_ext server\app\views\agent_workbench_ext.py scripts\windows\smoke_agent_workbench_ext.py scripts\windows\scenario_agent_workbench_external_request.py scripts\windows\scenario_agent_workbench_real_local_task.py` 通过；`chat\.desktop\python-env\python.exe scripts\windows\smoke_agent_workbench_ext.py` 通过；`chat\.desktop\python-env\python.exe scripts\windows\scenario_agent_workbench_external_request.py` 通过；`chat\.desktop\python-env\python.exe scripts\windows\scenario_agent_workbench_real_local_task.py` 通过；`cd chat && npm run build` 通过，仅保留既有大 chunk 警告。
后续：接入真实外部消息 connector 前，先定义事件标准化、回执确认和失败重试策略。
```

```text
日期：2026-06-06
变更：agent-workbench 本机真实任务场景验证
模块：agent-workbench
改动：新增 scripts/windows/scenario_agent_workbench_real_local_task.py；脚本在临时目录中创建角色、写入 materials、通过工作分配触发同步 run，并用脚本化本地 LLM 驱动真实 agent_toolkit file_system 工具读取资料、写入 results、同步事件和生成输出路由；修正 agent_toolkit expected_output_files 推断，避免把 work/results 这类写权限目录误判为必须生成的文件。
原因：需要先在内部验证“角色配置 -> 分配触发 -> 工具执行 -> 结果文件 -> 投递计划”的真实链路，再接入具体外部消息 connector 或真实项目维护流程。
验证：`chat\.desktop\python-env\python.exe -m compileall server\app\core_tool\agent_toolkit\agent\llm_agent.py scripts\windows\scenario_agent_workbench_real_local_task.py` 通过；`chat\.desktop\python-env\python.exe scripts\windows\scenario_agent_workbench_real_local_task.py` 通过，run_status=completed，event_status=completed，生成 results/reply_source 两类 delivery。
后续：接入第一个真实外部消息 connector 前，继续沿用场景脚本先验证 connector 输入和输出确认策略。
```

```text
日期：2026-06-06
变更：agent-workbench 扩展层内部闭环和脚本场景验证
模块：agent-workbench, frontend-ui
改动：扩展层新增事件状态同步、输出路由计划、内部 dry-run 事件模拟、项目维护配置占位、项目快照计划干跑、软件适配器 registry 和干跑动作；新增 deliveries/projects JSON 存储；保留工作分配页作为正式配置入口，不做测试平台；新增 scripts/windows/smoke_agent_workbench_ext.py 和 scripts/windows/scenario_agent_workbench_external_request.py，用脚本模拟“外部请求触发项目文档维护”场景；文档记录“先内部做完并用场景脚本测试，再接真实项目/平台”的阶段。
原因：外部消息、长期项目和软件适配能力需要先在 extend_util 内部闭环，避免直接接入真实平台或真实项目目录时影响 agent-workbench 主流程。
验证：`chat\.desktop\python-env\python.exe -m compileall scripts\windows\smoke_agent_workbench_ext.py scripts\windows\scenario_agent_workbench_external_request.py server\app\extend_util\agent_workbench_ext server\app\views\agent_workbench_ext.py` 通过；`chat\.desktop\python-env\python.exe scripts\windows\smoke_agent_workbench_ext.py` 通过；`chat\.desktop\python-env\python.exe scripts\windows\scenario_agent_workbench_external_request.py` 通过，场景结果生成 completed 事件和 results/reply_source/knowledge_base 三类输出计划；`cd chat && npm run build` 通过，仅保留既有大 chunk 警告。
后续：先逐项验证内部能力，再接安全复制/确认写回和第一个真实 connector。
```

```text
日期：2026-06-06
变更：agent-workbench 扩展层和工作分配第一版
模块：agent-workbench, frontend-ui
改动：新增 server/app/extend_util/agent_workbench_ext，包含 Assignment、ExternalEvent、JSON 存储和手动触发调度；新增 /api/agent-workbench-ext 独立 API，支持工作分配列表/保存/删除、事件列表、manual 触发；新增 /workbench-assignments 页面，用于把手动事件分配给角色和任务目标并创建 agent-workbench run；/multi-agent 增加工作分配入口；文档记录扩展层边界。
原因：外部消息、长期项目维护、软件适配器等新能力需要放在 extend_util 中隔离，避免改坏 agent-workbench 主执行流程。
验证：`chat\.desktop\python-env\python.exe -m compileall server\app\extend_util\agent_workbench_ext server\app\views\agent_workbench_ext.py server\app\__init__.py` 通过；`cd chat && npm run build` 通过，仅保留既有大 chunk 警告；扩展层 smoke 确认 manual 工作分配可保存、读取和删除；Quart test client 访问 `/api/agent-workbench-ext/assignments` 返回 200。
后续：先用 manual 链路验证工作分配，再接长期项目维护和真实平台 connector。
```

```text
日期：2026-06-06
变更：agent-workbench 增加角色下任务目标
模块：agent-workbench, frontend-ui
改动：角色配置新增 task_goals；/agent-management 支持为角色维护多个任务目标，包含目标、指导、触发示例、附加 skills/tools、文件权限子集和交付要求；/multi-agent 支持选择任务目标后发送消息；后端 run 保存 task_goal_id/task_goal_title/task_goal，并在系统提示词中注入当前任务目标；运行时合并角色默认 skills/tools 和任务目标附加 skills/tools；任务目标文件权限只允许在 materials/work/results 内继承或收紧。
原因：角色不应只有一个固定核心目标，需要支持“同一角色下多个可复用任务目标”，并为后续任务型 skills 和长期项目/消息处理类能力预留结构。
验证：`chat\.desktop\python-env\python.exe -m compileall server\app\core_tool\agent_workbench\service.py server\app\views\agent_workbench.py` 通过；`cd chat && npm run build` 通过，仅保留既有大 chunk 警告；轻量 smoke 确认 task_goal_id 可选中任务目标、合并 skills/tools、收紧文件权限并注入提示词。
后续：评估任务目标自动匹配、任务目标导出为 skill 包，以及显式项目目录挂载策略。
```

```text
日期：2026-06-06
变更：agent-workbench 执行过程展示和任务页精简
模块：agent-workbench, frontend-ui
改动：agent-workbench run 响应新增 execution_steps，来源于 agent_toolkit 已有 steps/execution_history；/multi-agent 助手消息下方增加折叠执行过程；任务页保留左侧角色管理入口，移除聊天头部和右侧重复角色管理按钮；右侧改为目录权限和 materials/work/results 路径；系统提示词明确只能读 materials/work/results、只能写 work/results；文档同步记录工具/skill 仍由能力管理维护。
原因：任务处理页需要看到每次工具调用完成情况，同时避免重复标签和无意义按钮；过程展示不能影响 IntactView 和 agent_toolkit 通用执行路径。
验证：`chat\.desktop\python-env\python.exe -m compileall server\app\core_tool\agent_workbench\service.py server\app\views\agent_workbench.py` 通过；`cd chat && npm run build` 通过，仅保留既有大 chunk 警告；轻量 smoke 确认 execution_steps 可从 agent_toolkit steps 整理出工具调用和工具返回。
后续：如需实时阶段更新，再单独评估 agent-workbench 专用状态轮询或事件流。
```

```text
日期：2026-06-06
变更：agent-workbench 角色管理独立页面和任务页重排
模块：agent-workbench, frontend-ui
改动：/agent-management 独立承接角色创建、核心目标、人设、系统提示、skills 和工具权限配置；/multi-agent 移除内联角色配置，重排为左侧角色列表、中间聊天委托、右侧资料与结果；系统设置页移除内嵌角色管理标签；新角色不再由工作台主动写入旧 role=manager；/multi-agent 和 /agent-management 在桌面壳中锁定视口，页面外层不滚动，长内容只在内部列表、卡片、消息区和结果区滚动；agent-workbench 与 frontend-ui 文档同步页面边界。
原因：角色管理不应放在任务处理页内，任务页应专注于选择角色、发送本轮要求、导入资料和提交结果。
验证：`cd chat && npm run build` 通过，仅保留既有大 chunk 警告。
后续：保留组件/CSS 历史命名和旧 data/agents.json role=manager 兼容数据，后续如有路由整理再统一重命名。
```

```text
日期：2026-06-06
变更：distributed-dev 工作台显示优化
模块：distributed-dev, frontend-ui
改动：/distributed-dev 页面新增顶部状态概览、流程进度、materials 文件提示、主机/智能体清单、任务状态标签、文件类型图标和产物路径栏；按钮补充图标并统一响应式布局；distributed-dev 与 frontend-ui 文档同步记录页面结构和已完成任务。
原因：当前功能主链路已经具备阶段生成、任务拆分、分发、汇总和最终报告能力，但页面缺少可用目标和执行状态的直接反馈，用户难判断下一步和分配对象。
验证：`cd chat && npm run build` 通过，仅保留既有大 chunk 警告。
后续：保留持久化队列、草案编辑、验证流水线、成果合并建议、真正并行批量分发等工程增强项。
```

```text
日期：2026-06-06
变更：distributed-dev 取消内置审核必经流程
模块：distributed-dev, frontend-ui, development-standards
改动：summary 阶段从“汇总 -> 审查 -> 最终报告”简化为“汇总 -> 最终报告”；服务层不再生成独立审查报告和 review 输出文件，新最终报告写入 outputs/07-final-report.md；前端主按钮不再显示“生成审查报告”；开发流程 skill 移除独立审查阶段和审查报告模板，默认只在最终总结记录已知不足、验证缺口和后续任务；distributed-dev 文档、项目索引和 API 文档同步更新。
原因：当前目标是快速识别产品意图、拆分模块并形成 demo，强制内置审核机制会让流程过重；当前不再规划内置审核机制。
验证：`chat\.desktop\python-env\python.exe -m compileall server/app/core_tool/distributed_dev/service.py server/app/views/distributed_dev.py` 通过；`cd chat && npm run build` 通过，仅保留既有大 chunk 警告；summary 烟测确认第一次生成 `outputs/06-aggregation-report.md`、第二次生成 `outputs/07-final-report.md`，且不生成 `outputs/07-review-report.md`。
后续：按汇总和最终报告流程继续完善多主机结果回收。
```

```text
日期：2026-06-05
变更：旧团队工作流默认实现清理
模块：agent-workbench, agent-dispatch, study-workbench, frontend-ui
改动：删除旧 TeamCreate/TeamManage 页面组件、旧团队看板组件、legacy_multi_agent 后端视图和旧 teamwork 后端实现包；/api/multi-agent 仅保留 tools/skills 配置接口，旧 teams/team-blueprints/team-scenarios 返回 410；MCP 注册与调用迁入 agent_toolkit/mcp；/api/agent 不再从旧团队 manager 同步智能体；学习工作台后端迁到 core_tool/study_workbench/service.py，views/study_docs.py 仅保留蓝图导出；首页、工作区和浮窗移除旧团队入口与样式残留。
原因：团队工作页已改为单智能体聊天式委托，旧经理/成员/QA/定时交付工作流不再适配当前产品方向。
验证：`chat/.desktop/python-env/python.exe -m compileall ...` 覆盖本次后端视图、agent_toolkit/mcp、runtime、study_workbench 和脚本改动，通过；`cd chat && npm run build` 通过，仅保留既有大 chunk 警告；`git diff --check` 通过，仅有既有 CRLF 提示。
后续：确认质量模块现状，并决定是否新建独立 quality-review 模块承接 demo 审查报告。
```

```text
日期：2026-06-05
变更：学习资料处理入口迁移到 study-workbench
模块：study-workbench, frontend-ui, agent-dispatch
改动：新增 study-workbench 模块文档；学习页面承接创建学习工作、保存目标、选择 skills、加入资料快照和启动异步 run；chat/src/api/studyDocs.js 封装 /api/study-docs/jobs、sources 和 runs；旧 TeamManage 学习 work 不再作为默认入口，仅保留兼容；项目索引、前端设计和 agent-dispatch 设计同步更新。
原因：旧团队页面已降级为 legacy，不应继续承担学习资料处理固定流程；学习任务、资料、运行和讲解应归独立学习工作台管理。
验证：`cd chat && npm run build` 通过，仅保留既有大 chunk 警告；`chat/.desktop/python-env/python.exe -m compileall server/app/views/study_docs.py server/app/views/multi_agent.py` 通过；学习页代码搜索未发现继续依赖 `TeamWorkPanel` 或 `/multi-agent/manage`。
后续：确认旧 TeamManage 学习入口无历史依赖后隐藏旧页面入口；后续拆分 study_docs.py 内资料任务、讲解和文件访问逻辑。
```

```text
日期：2026-06-05
变更：agent-workbench 改为聊天式委托界面
模块：agent-workbench, agent-dispatch, frontend-ui
改动：/multi-agent 主页面从一次性任务 run 表单改为智能体联系人聊天界面；右侧固定任务改为核心目标；后端保留 /api/agent-workbench/runs 兼容路径，但每条用户消息作为一次委托回合；系统提示词自动注入核心目标、角色设定、工作目录、skills、工具权限和新增文件名时间后缀规则；工作台不再额外传 enable_* 扩大工具权限；旧 /multi-agent/create 和 /multi-agent/manage 标记为 legacy，学习讲解页入口文案改为返回资料处理。
原因：团队页面不再作为复杂工作流入口，新任务界面应像联系人聊天一样委托单个智能体，由核心目标和权限配置提供背景，用户最新消息决定本轮工作。
验证：`chat/.desktop/python-env/python.exe -m compileall server/app/core_tool/agent_workbench server/app/views/agent_workbench.py server/app/__init__.py` 通过；`cd chat && npm run build` 通过，仅保留既有大 chunk 警告；Quart test client 访问 `/api/agent-workbench/profiles` 返回 200 并读取 6 个智能体；服务层 prompt smoke 确认用户消息不被核心目标替代，核心目标、文件名时间后缀规则和权限强制开关已注入。
后续：把学习资料处理从旧 TeamManage 迁到学习界面或专用流程后，再隐藏或删除旧团队创建/管理页面。
```

```text
日期：2026-06-05
变更：multi-agent 主入口迁移为单智能体工作台第一版
模块：agent-workbench, agent-dispatch, frontend-ui
改动：新增 agent-workbench 模块文档、后端 /api/agent-workbench、单智能体 run 存储和后台执行；/multi-agent 主页面改为联系人式智能体任务台，支持配置提示词、固定任务、skills、工具权限并轮询执行状态；旧团队 create/manage 和 /api/multi-agent 兼容保留。
原因：团队页面不再作为复杂工作流入口，核心转为单个智能体及其工具、skills、提示词和固定任务管理。
验证：`chat/.desktop/python-env/python.exe -m compileall server/app/core_tool/agent_workbench server/app/views/agent_workbench.py server/app/__init__.py` 通过；`cd chat && npm run build` 通过，仅保留既有大 chunk 警告；轻量 service smoke 可读取 6 个智能体配置；Quart test client 访问 `/api/agent-workbench/profiles` 返回 200。
后续：迁移 TeamManage 中学习资料 work 到 study-workbench，确认历史入口后隐藏或删除旧团队蓝图、经理 ops、定时交付和成员串行工作流。
```

```text
日期：2026-06-03
变更：资源交换票据和目录边界回归补齐
模块：delegate-agent
改动：双节点回归新增 allowedRoots 白名单隐藏文件、singleUseTickets 单次票据二次导入拒绝、重复导入不同票据不覆盖已有文件。
原因：文件交换的安全边界不只在查询和下载成功路径，票据使用次数、目录白名单和导入落盘都需要可回归验证。
验证：compileall；`chat/.desktop/python-env/python.exe server/scripts/test_peer_registration_dual_node.py`。
后续：票据过期因配置最小 60 秒，后续可拆成单元测试覆盖。
```

```text
日期：2026-06-03
变更：资源交换异常场景和失败结构补强
模块：delegate-agent
改动：资源查询/下载失败返回 status、failure_kind、failure_summary；修复单关键词无命中时误匹配任意文件的问题；双节点回归覆盖无命中、目标 peer 不存在、认证失败、下载超限失败结构。
原因：多机调度后续需要按失败类型判断重试、换节点、提示用户或调整配置，不能只依赖 message 文本。
验证：compileall；`chat/.desktop/python-env/python.exe server/scripts/test_peer_registration_dual_node.py`。
后续：补票据过期用例。
```

```text
日期：2026-06-03
变更：远程资源导入执行本机下载上限
模块：delegate-agent
改动：resource/import 调用远端下载时读取本机 peer.node.resourceSharing.maxDownloadBytes 作为接收上限；双节点回归新增低上限拒绝导入、恢复上限后成功导入的断言。
原因：文件交换需要同时尊重远端共享策略和本机接收策略，避免本机配置较小上限时仍按默认 50MB 接收。
验证：compileall；`chat/.desktop/python-env/python.exe server/scripts/test_peer_registration_dual_node.py`。
后续：继续补路径限制、重复文件名和无命中/认证失败等资源交换异常用例。
```

```text
日期：2026-06-03
变更：本机 provider 异步队列路径修复
模块：delegate-agent, frontend-ui
改动：/api/agent/peer/chat/send 在 target_kind=local_provider 且 chat_mode=1 时提交 local_provider_dispatch_queue，返回 queued/request_id；/peer/chat/status 读取 message_cache 返回状态和 final_text；远程工作台对 queued/task_queued 统一进入轮询；修复聊天发送页几处损坏中文提示。
原因：旧回归脚本发现本机 provider 异步模式没有进入队列，直接同步返回 completed，和远端任务轮询模型不一致。
验证：compileall；`chat/.desktop/python-env/python.exe server/scripts/test_delegate_agent_peer.py`；`chat/.desktop/python-env/python.exe server/scripts/test_peer_registration_dual_node.py`。
后续：如需重启恢复，需要把 local_provider_queue 状态持久化到独立任务存储。
```

```text
日期：2026-06-03
变更：远程连接和文件交换安全边界增强
模块：delegate-agent
改动：资源共享默认目录收紧为 data/chaco/current_work；新增 requireRegisteredPeer 严格来源校验开关；资源 ticket 绑定 source_peer；新增 data/peer_agents/call_log.json 记录 chat/delegate/resource 核心调用结果；双节点回归补充严格来源和调用日志断言。
原因：为后续多机调度、文件交换和失败后二次调度提供更清晰的权限边界和可追踪记录。
验证：compileall 通过；`chat/.desktop/python-env/python.exe server/scripts/test_peer_registration_dual_node.py` 通过。
后续：前端配置页可补充 requireRegisteredPeer 和 resourceSharing 可视化配置。
```

```text
日期：2026-06-03
变更：多机连接双节点回归测试补齐
模块：delegate-agent
改动：新增 `server/scripts/test_peer_registration_dual_node.py`，使用两个临时节点、独立数据目录和随机端口验证 peer 登记、远程调用和资源交换流程。
原因：确认“默认单向登记、显式双向登记、目标机授权写注册表、连接状态刷新、文件查询导入”的实际接口行为。
验证：`chat/.desktop/python-env/python.exe server/scripts/test_peer_registration_dual_node.py` 通过，覆盖单向 quick-add、双向登记拒绝、双向登记成功、远程聊天、入站委托、文件查询导入、probe 成功/失败 last_probe 刷新。
后续：上真实两台物理主机时再测防火墙、局域网 IP、token 环境变量和文件交换导入。
```

```text
日期：2026-06-02
变更：多机连接登记和连通状态增强
模块：delegate-agent, frontend-ui
改动：quick-add 支持可选双向登记；新增 /api/agent/peer/inbound/register；本机配置新增 allowAutoRegisterInbound；probe 写入 metadata.last_probe 并在成功时刷新节点摘要；远程连接配置页新增双向登记选项和最近连通状态展示。
原因：明确两台机器连上后的登记关系，默认单向登记，只有用户勾选且目标机允许自动登记时才双向写注册表。
验证：`python -m compileall server/app/views/agent.py server/app/core_tool/delegate_agent/peer.py server/app/core_tool/delegate_agent/peer_resource.py` 通过；`cd chat && npm run build` 通过，仅既有大 chunk 警告；peer 构造函数 smoke 通过。
后续：补真实双进程/双主机接口测试，覆盖双向登记成功、目标机拒绝和 token 错误。
```

```text
日期：2026-06-02
变更：移除独立知识库管理前端页面
模块：search-knowledge, frontend-ui
改动：删除 `KnowledgeBaseView.vue` 和 `KnowledgeAgentManagementView.vue`，移除 `/knowledge-base` 与 `/knowledge-base/agents` 前端路由；保留后端 KB/API/向量库能力供资料解析、专题新闻入库和模型检索使用。
原因：专题新闻资料查看集中在专题新闻页面，独立知识库界面对当前产品形态多余。
验证：`rg "KnowledgeBaseView|KnowledgeAgentManagementView|knowledge-base" -n chat/src chat/electron.js chat/preload.js doc` 通过，前端只剩文档说明项；`cd chat && npm run build` 通过，仅既有大 chunk 警告。
后续：如后续需要管理日常知识库，可重新设计轻量入口，不复用旧复杂页面。
```

```text
日期：2026-06-02
变更：知识库管理页边界展示精简
模块：search-knowledge, frontend-ui
改动：知识库卡片从 domain/scope/query_hint 详情展示改为只在标题旁展示轻量类型标签；移除卡片主体中的 scope、查询提示和重复描述。
原因：集合边界信息主要服务后端和模型路由，直接铺在管理界面会干扰日常知识库管理。
验证：cd chat && npm run build 通过，仅既有大 chunk 警告。
后续：如果用户需要查看完整 metadata，可后续做折叠详情或调试入口，而不是默认展示。
```

```text
日期：2026-06-02
变更：知识库边界可视化和专题新闻检索上下文补强
模块：search-knowledge, topic-news-report, task-router
改动：知识库管理页卡片展示 domain/scope/query_hint；旧库缺 metadata 时按 category/kb_id 推断普通资料库或专题新闻库；topic_news 动态上下文追加 kb_id/collection/scope；主管提示词明确 `metadata.domain=topic_news` 不走普通 search_knowledge，应走 topic_news_search。
原因：让用户和模型都能理解不同集合边界，避免多个新闻方向资料库与日常知识库混查。
验证：python -m py_compile server/app/core_tool/core/task_processor.py server/app/prompt/task_prompts.py 通过；python -m pytest tests/unit/test_topic_news_entity_dedupe.py tests/unit/test_topic_news_collect_normalize.py tests/unit/test_topic_news_run_export.py tests/unit/test_topic_news_kb_bridge.py -q 通过，36 passed；cd chat && npm run build 通过，仅既有大 chunk 警告。
后续：知识库启用/分配界面如需过滤 domain，可在 agent 知识库选择页继续复用 metadata。
```

```text
日期：2026-06-02
变更：专题新闻日报 UI 优化和知识库集合边界 metadata
模块：topic-news-report, search-knowledge
改动：/topic-news 默认显示日报，新增日报/事件/文章/统计四视图切换；移除英文眉标、文章语言标签、重复入库按钮和页面内打开源文件按钮，仅保留资料定位；新增 KB scope 工具和 search-knowledge 文档；知识库注册表支持 metadata，专题新闻新建 KB 使用 collection `kb_topic_news_<profile_id>` 并写入 `domain/scope/owner_module` 边界；专题新闻入库文档 tags 保留 `kb_domain/kb_scope`。
原因：专题新闻后续会有多个关注方向，需要 UI 更清晰，并让普通知识库、不同方向新闻库、文件摘要、实体向量和图谱资料边界明确。
验证：python -m py_compile server/app/core_tool/core/Chaco_Kbase/kb_scope.py server/app/core_tool/core/Chaco_Kbase/kb_registry.py server/app/core_tool/core/Chaco_Kbase/kb_manager.py server/app/core_tool/core/main_manager/vector_store.py server/app/extend_util/topic_news/kb_bridge.py server/app/views/topic_news.py 通过；python -m pytest tests/unit/test_topic_news_entity_dedupe.py tests/unit/test_topic_news_collect_normalize.py tests/unit/test_topic_news_run_export.py tests/unit/test_topic_news_kb_bridge.py -q 通过，36 passed；cd chat && npm run build 通过，仅既有大 chunk 警告。
后续：如需迁移旧专题新闻 collection，需要单独设计非破坏迁移脚本和回滚方案。
```

```text
日期：2026-06-01
变更：topic-news-report 日报中文输出约束
模块：topic-news-report
改动：DailyTopicReport 增加 output_language=zh-CN 和 language_instruction；report.md 顶部写入“报告正文使用中文；新闻标题、来源名称和专有名词可保留原文”；补充单测和 API/模块文档说明。
原因：专题新闻可能含大量国际新闻，日报需要明确中文输出，避免后续 LLM 摘要或人工阅读被英文来源内容带偏。
验证：python -m pytest tests/unit/test_topic_news_run_export.py -q 通过。
```

```text
日期：2026-05-31
变更：topic-news-report AI 14 天临时采集测试和质量修正
模块：topic-news-report
改动：使用 `.codex-temp/topic-news-ai-14d-20260531` 跑通 AI 行业 14 天日报测试，生成 14 个 export；修正历史回填日报日期优先使用有效文章日期/窗口开始日；Google News URL 解包补充签名式 batchexecute 路径；专题新闻检索改为全日期排序后截断，并降低泛 AI 词对排序的干扰；正文抓取优先已解析原站 URL，跳过未解包的 news.google.com 占位链接；实体抽取过滤标题动作短语和常见来源标签。
原因：真实测试暴露 Google News 新链接解包受限、GDELT 429、检索被文本包含关系误导、正文抓取额度浪费在 Google 占位链接、实体噪声偏多等问题。
验证：AI 14 天临时测试完成，产物位于 `.codex-temp/topic-news-ai-14d-20260531/ai_14d_quality_report.json`；Google News 单链接现场解包成功解析到 WSJ 原文 URL；python -m pytest tests/unit/test_topic_news_entity_dedupe.py tests/unit/test_topic_news_collect_normalize.py tests/unit/test_topic_news_run_export.py tests/unit/test_topic_news_kb_bridge.py -q 通过，结果 36 passed；相关 Python 文件 py_compile 通过。
后续：需要在 Google 429 冷却后重跑完整 14 天，以更新 URL 解包率/正文抓取率；GDELT 需要限速/退避或拆查询；事件簇合并阈值仍偏保守。
```

```text
日期：2026-05-31
变更：topic-news-report 采集质量三项增强
模块：topic-news-report
改动：新增 GoogleNewsURLResolver，对 Google News RSS 中间链接解包并缓存真实媒体 URL；新增 ArticleContentFetcher，支持可选原文正文抓取缓存并写入 full_text_excerpt/full_text_path/content_fetch_status；NewsClusterer 增加事件簇二次合并，按实体、标题/动作词和时间合并跨来源同事件；文章摘要展示可用 full_text_excerpt 兜底。
原因：提升新闻去重质量、模型可用文本量和跨来源同事件聚合效果。
验证：python -m pytest tests/unit/test_topic_news_entity_dedupe.py tests/unit/test_topic_news_collect_normalize.py tests/unit/test_topic_news_run_export.py tests/unit/test_topic_news_kb_bridge.py -q 通过，结果 32 passed；python -m compileall server/app/extend_util/topic_news server/app/views/topic_news.py server/app/core_tool/core/task_processor.py 通过；cd chat && npm run build 通过（仅既有大 chunk 警告）。
后续：用 AI 主题 14 天临时采集再测一次 URL 解包命中率、正文抓取成功率和事件簇合并率。
```

```text
日期：2026-05-31
变更：topic-news-report 事件簇优先检索和源文件证据链
模块：topic-news-report, search-knowledge
改动：export 资料包新增 article/cluster 详情 JSON 和 Markdown 文件；articles/clusters 索引写入本地路径；KB bridge 在 event_cluster/entity_day 文档中保留源文件路径、cluster 路径和来源 URL；关注内容检索解析 KB extra_tags 并对 event_cluster 向量结果加权；topic_news_search 内部调用默认读取命中本地详情片段写入工具结果，UI 保持打开/定位文件；date 查询按新闻 published_at/实体日过滤，避免日报目录日期串天；实体抽取补充复数别名归一和来源标签/泛词过滤。
原因：针对 AI 14 天测试暴露的重复事件、实体别名、文章内部保存和模型无法直接定位证据文件问题，改为事件簇优先召回，并保留详细资料文件供二次查看。
验证：python -m pytest tests/unit/test_topic_news_entity_dedupe.py tests/unit/test_topic_news_collect_normalize.py tests/unit/test_topic_news_run_export.py tests/unit/test_topic_news_kb_bridge.py -q 通过，结果 27 passed；python -m compileall server/app/extend_util/topic_news server/app/views/topic_news.py server/app/core_tool/core/task_processor.py 通过；cd chat && npm run build 通过（仅既有大 chunk 警告）。
后续：补可选全文抓取/readability 缓存、Google News 原始 URL 解析和跨来源二次事件合并。
```

```text
日期：2026-05-31
变更：topic-news-report 前端来源包和固定工作台界面补齐
模块：topic-news-report, frontend-ui
改动：/topic-news profile 编辑器新增来源包多选和自定义来源包 JSON 入口，保存到 source_policy.enabled_source_packs/custom_source_packs；页面新增“解析到资料库”按钮调用 parse-kb；专题新闻页改为固定工作台外壳，关注组列表、检索/统计结果和编辑弹窗均使用内部滚动；桌面壳将 /topic-news 视口锁定，避免外层页面滚动。
原因：补齐此前约定的来源可选、资料库解析和 UI 尺寸固定要求，使专题新闻页贴近现有工作台页面交互。
验证：cd chat && npm run build 通过（仅既有大 chunk 警告）；python -m compileall server/app/extend_util/topic_news server/app/views/topic_news.py server/app/core_tool/core/task_processor.py server/app/prompt/task_prompts.py 通过；python -m pytest tests/unit/test_topic_news_entity_dedupe.py tests/unit/test_topic_news_collect_normalize.py tests/unit/test_topic_news_run_export.py tests/unit/test_topic_news_kb_bridge.py -q 通过，结果 22 passed。
后续：补 run 历史详情、报告全文预览、采集任务后台进度和 source pack health 统计。
```

```text
日期：2026-05-29
变更：topic-news-report 页面、API 和交互检索接入
模块：topic-news-report, frontend-ui, task-router
改动：新增 /api/topic-news 实际接口和前端 API 封装；主页右侧加入“当日收集新闻”面板；新增 /topic-news 页面，支持关注目标组管理、按天/关键词/实体检索、统计视图切换和源文件打开/定位；task-router 新增 topic_news_search 工具，主管提示词动态列出专题新闻关注组和最近导出日期，并区分已收集专题新闻检索与全网实时搜索。
原因：专题新闻模块需要适配实际交互入口，并允许对已保存的专题新闻资料进行问答检索。
验证：python -m compileall server/app/views/topic_news.py server/app/extend_util/topic_news server/app/core_tool/core/task_processor.py server/app/prompt/task_prompts.py；python -m pytest tests/unit/test_topic_news_entity_dedupe.py tests/unit/test_topic_news_collect_normalize.py tests/unit/test_topic_news_run_export.py tests/unit/test_topic_news_kb_bridge.py -q；cd chat && npm run build。
后续：补定时调度、采集运行后台进度、报告全文预览和更完整的 UI 细节。
```

```text
日期：2026-05-29
变更：topic-news-report 知识库桥接和关注内容查询核心
模块：topic-news-report, search-knowledge
改动：新增 TopicNewsKBBridge，将 export 资料包转换为现有知识库 {source, chunk_id, text, extra_tags} 文档，支持独立新闻 kb_id、知识库创建/队列写入、kb_sync_state 幂等台账和 export/kb_sync.json；新增 NewsFocusSearchService，支持按 profile/entity/date 精确查询本地 export/entity-day，并可选调用独立新闻 KB 做向量补充；补充 KB 桥接单元测试。
原因：专题新闻需要可解析进独立知识库，同时保留实体和日期结构化查询能力，不污染日常知识库。
验证：python -m compileall server/app/extend_util/topic_news；python -m pytest tests/unit/test_topic_news_entity_dedupe.py tests/unit/test_topic_news_collect_normalize.py tests/unit/test_topic_news_run_export.py tests/unit/test_topic_news_kb_bridge.py -q。全量 tests/unit 为 58 passed, 3 failed，失败仍是既有 study_docs mindmap/profile 相关测试。
后续：接入 /api/topic-news 接口，并把关注内容查询挂到需要的知识查询入口。
```

```text
日期：2026-05-29
变更：topic-news-report run 服务、日报和独立资料包导出
模块：topic-news-report
改动：新增 DailyTopicReport、DailyReportGenerator、TopicNewsStorage、TopicNewsExporter 和 TopicNewsRunService；支持 raw items -> normalize -> cluster -> entity-day index -> report -> export 的后端链路；run 目录落 articles/clusters/entities/report/normalization/raw/run_summary，export 目录落独立知识库资料包；补充端到端单元测试。
原因：继续按计划把专题新闻结果生成为独立文件，供后续知识库解析和问答，避免直接污染日常知识库。
验证：python -m compileall server/app/extend_util/topic_news；python -m pytest tests/unit/test_topic_news_entity_dedupe.py tests/unit/test_topic_news_collect_normalize.py tests/unit/test_topic_news_run_export.py -q。全量 tests/unit 为 56 passed, 3 failed，失败仍是既有 study_docs mindmap/profile 相关测试。
后续：实现知识库解析桥接、关注内容查询分支和 /api/topic-news。
```

```text
日期：2026-05-29
变更：topic-news-report profile 存储、来源连接器和实时标准化
模块：topic-news-report
改动：新增 TopicProfileStore 和默认 AI 行业专题；新增 TopicNewsCollector、RSS/Atom、GDELT、NewsAPI、Brave News Search、site_scoped_search 连接器；新增 ArticleNormalizer，校验 title/url/published_at，支持时间窗口、freshness、未来时间、排除源和原始重复过滤；补充采集/标准化单元测试。
原因：继续按计划打通专题新闻从用户关注目标、来源采集到标准 NewsArticle 的前半段链路。
验证：python -m compileall server/app/extend_util/topic_news；python -m pytest tests/unit/test_topic_news_entity_dedupe.py tests/unit/test_topic_news_collect_normalize.py -q。全量 tests/unit 为 55 passed, 3 failed，失败仍是既有 study_docs mindmap/profile 相关测试。
后续：实现 run 产物目录、报告生成、独立资料包导出和 /api/topic-news。
```

```text
日期：2026-05-28
变更：topic-news-report 实体抽取与去重聚类核心
模块：topic-news-report
改动：新增 server/app/extend_util/topic_news/ 包，包含 TopicProfile/NewsArticle/NewsEventCluster/EntityDayRecord 模型、profile 驱动实体抽取、URL/标题硬去重、同事件聚类评分和 entity-day 索引；补充单元测试。
原因：先落地专题新闻日报的实体识别和重复报道压缩能力，避免后续知识库资料包写入大量重复内容。
验证：python -m compileall server/app/extend_util/topic_news；python -m pytest tests/unit/test_topic_news_entity_dedupe.py -q。全量 tests/unit 仍有 3 个既有 study_docs 测试失败，未改动无关模块。
后续：接入 profile 存储、来源连接器、实时过滤和 API。
```

```text
日期：2026-05-28
变更：topic-news-report 数据隔离和来源策略收紧
模块：topic-news-report, search-knowledge
改动：明确专题新闻先生成独立资料包和新闻专用索引；知识库通过解析资料包导入；补充按实体和日期查询、来源连接器优先级、去重评分和浏览器兜底策略。
原因：避免专题新闻污染日常知识库和向量库，并提升国际新闻实时采集能力。
验证：查阅 GDELT、NewsAPI、RSSHub、Brave Search API 文档；人工检查 topic-news-report 模块文档。
后续：实现独立 data/topic_news/ 存储、entity-day 索引和来源连接器框架。
```

```text
日期：2026-05-28
变更：topic-news-report 专题新闻日报规划
模块：topic-news-report, search-knowledge, web-capability
改动：新增专题新闻日报模块文档，明确实时新闻采集、事件聚合、每日报告、知识库和语义图谱沉淀的需求、设计、接口草案和实施计划；项目索引登记该模块和数据位置。
原因：需要按用户关注目标收集全网专题新闻，支持国际新闻聚合，并将结果保存为可问答的知识资产。
验证：人工检查 guidance-standard 规范、worldmonitor-main 参考项目、现有 site_scoped_search、知识库和语义记忆接口。
后续：确认第一版范围后实现 server/app/extend_util/topic_news/ 和 /api/topic-news。
```

```text
日期：2026-05-28
变更：distributed-dev 批量分发可执行子任务
模块：distributed-dev, frontend-ui
改动：新增批量分发服务和 API；execution 阶段主按钮在存在 pending 子任务时启动后台批量分发；批量分发按 planning.depends_on 判断依赖，已完成依赖后继续执行，缺失或未完成依赖记录 skipped。
原因：用户确认任务拆分后，不应只能逐项点击分发；需要按流程自动推进当前可执行子任务，同时保持依赖和 job 状态可控。
验证：python -m compileall server/app/core_tool/distributed_dev/service.py server/app/views/distributed_dev.py；cd chat && npm run build；临时目录批量分发依赖链烟测。
后续：持久化后台队列后再做真正并行分发和二次调度执行入口。
```

```text
日期：2026-05-28
变更：distributed-dev 汇总与独立审查闭环
模块：distributed-dev, frontend-ui
改动：summary 阶段改为依次生成结果汇总、独立审查报告和最终报告；子任务结果写入 tasks/<subtask_id>/result.json；前端主按钮按汇总/审查/最终报告状态推进；文档更新输出路径和阶段状态。
原因：多主机执行后需要确定性汇总产物、阻塞、验证缺口和二次调度建议，并在 demo 模式下单独记录不足与成品化缺口。
验证：python -m compileall server/app/core_tool/distributed_dev/service.py server/app/views/distributed_dev.py；cd chat && npm run build；临时目录 summary 阶段三步烟测。
后续：补批量分发、持久化后台队列、草案编辑和可执行合并建议。
```

```text
日期：2026-05-28
变更：清理旧位置/地图/疲劳功能，隔离浏览器自动化
模块：frontend-ui, base-tools, web-capability, agent-dispatch
改动：移除桌面首页旧团队/地图入口、个人页位置图表、Android 位置共享页面和地图 SDK 依赖；后端移除地图接口、位置跟踪服务和疲劳值运行逻辑；聊天表述配置只保留心情状态；浏览器自动化默认不注册接口和工具，需 CHACO_ENABLE_BROWSER_AUTOMATION 显式启用。
原因：旧位置跟踪、疲劳值和地图入口不再适配当前产品方向；浏览器自动化保留代码但先从默认运行路径隔离。
验证：python -m compileall；cd chat && npm run build；Android compileDebugJavaWithJavac 因本机 Gradle 代理 127.0.0.1:7890 拒绝连接未完成依赖下载。
后续：代理可用或关闭代理后重跑 Android 编译。
```

```text
日期：2026-05-27
变更：distributed-dev 规划阶段流程修正
模块：distributed-dev, frontend-ui
改动：规划阶段已有草案时增加重新生成任务计划入口；应用草案时校验草案不能为空、选中项必须命中，最终新增子任务为 0 时不推进到执行阶段。
原因：避免用户无法重生成草案，以及规划失败后进入无子任务执行阶段。
验证：python -m compileall server/app/core_tool/distributed_dev/service.py server/app/views/distributed_dev.py；cd chat && npm run build。
后续：继续实现多主机结果汇总和独立审查报告。
```

```text
日期：2026-05-27
变更：开发流程增加 demo 独立审查关口
模块：development-standards, distributed-dev
改动：dev-process-standard 增加独立审查阶段和 code-review-report 模板；demo 模式只要求审查报告，不强制二轮修复；distributed-dev 设计和计划补充多主机结果汇总、独立审查报告和成品化缺口输出。
原因：demo 工作流不追求一次完整成品，但需要稳定记录不足、风险和后续成品化任务。
验证：python -X utf8 C:\Users\<user>\.codex\skills\.system\skill-creator\scripts\quick_validate.py data/skills/development-standards/dev-process-standard；人工检查 distributed-dev 文档无重复待办编号。
后续：实现多主机结果汇总功能，并把审查报告接入工作台。
```

```text
日期：2026-05-27
变更：distributed-dev 后台任务队列
模块：distributed-dev, frontend-ui
改动：新增进程内后台任务队列；阶段生成、修改意见重写、拆任务草案和单项子任务分发支持 async 接口；工作台启动后台任务后轮询状态，并在重新进入 job 时恢复未完成任务轮询。
原因：真实 Claude 阶段生成和规划调用耗时数分钟，同步请求会阻塞 API 和 UI。
验证：python -m compileall server/app/core_tool/distributed_dev/service.py server/app/views/distributed_dev.py；临时目录后台 materials 任务烟测；cd chat && npm run build。
后续：将后台任务状态持久化，并补批量分发和二次调度建议。
```

```text
日期：2026-05-26
变更：delegate-agent 远程资源交换第一阶段
模块：delegate-agent, frontend-ui, task-router
改动：新增 peer-resource 后端服务和接口；新增 /peer-resources 页面；/peer-nodes 保留原交流界面并增加资料查询入口；收窄普通 delegate_agent 的多机开发边界。
原因：支持跨主机文件/摘要/文本资料查询与本机拉取导入，避免多机开发被普通模型自由编排。
验证：python -m compileall；cd chat && npm run build；本地资源查询和票据解析烟测；Electron 生产模式加载 `#/peer-resources`。
后续：distributed-dev 独立编排模块仍待设计。
```

```text
日期：2026-05-26
变更：distributed-dev 多主机开发调度第一阶段
模块：distributed-dev, delegate-agent, frontend-ui
改动：新增 distributed-dev 模块文档、后端任务存储和 API、/distributed-dev 前端工作台；/peer-nodes 增加远程工作台入口；远程入站委托支持 target_provider。
原因：开发调度前需要知道已连接主机和各自主可用智能体；子任务需要完整返回完成情况或问题，便于主机二次调度。
验证：python -m compileall；cd chat && npm run build；服务层临时目录烟测 inventory/job/subtask/result。
后续：补自动拆分任务、异步执行队列、patch 汇总和统一验证。
```

```text
日期：2026-05-26
变更：distributed-dev 本机调度预检
模块：distributed-dev, delegate-agent
改动：修正 provider inventory 可用性判断，requiredEnv 缺失时不再显示 available；记录工作台任务拆分为后续独立功能。
原因：本机 claude/codex 命令存在，但当前进程缺少配置要求的 API key，原清单会误判为可用。
验证：python -m compileall；inventory 预检显示 local-claude/local-codex 为 configured 并列出 missing_env。
后续：已被后续“本机 CLI 登录态调度”变更覆盖。
```

```text
日期：2026-05-26
变更：distributed-dev 本机 CLI 登录态调度
模块：distributed-dev, delegate-agent
改动：Claude/Codex 默认 requiredEnv 改为空；CLI 命令解析真实可执行路径；prompt 改为 stdin 传入；stdout 按 UTF-8 容错解析；Claude 读取 structured_output；Codex 增加基础文本字段解析。
原因：本机 provider 可依赖 CLI 登录态，不应强制 API key；Windows 下 .cmd 传参和默认 GBK 解码会导致执行或解析不稳定。
验证：python -m compileall；inventory 显示 local-claude/local-codex available；local-claude/local-codex 只读分发完成，files_changed/files_created 为空。
后续：补 Codex 严格 schema 和异步执行队列。
```

```text
日期：2026-05-27
变更：distributed-dev 拆任务草案第一版
模块：distributed-dev, frontend-ui
改动：job.json 增加 plan_drafts；新增生成/读取/应用草案 API；工作台新增拆分草案区域，可选择草案项应用为正式子任务；Claude 规划调用支持专用 schema。
原因：拆任务结果需要先由用户确认，不能由模型直接生成并执行正式子任务。
验证：python -m compileall；cd chat && npm run build；服务层草案应用测试；local-claude 真实生成 3 项草案。
后续：补异步执行队列、草案编辑能力和更严格的 Codex 规划支持。
```

```text
日期：2026-05-27
变更：distributed-dev 阶段式工作台重构
模块：distributed-dev, frontend-ui
改动：工作台改为资料导入、资料分析、需求确认、方案设计、任务拆分、分发执行、结果汇总流程；新增 job workspace 文件接口；阶段产物写入 outputs/；支持修改意见重写当前阶段；执行阶段生成执行结果整理；后端限制只能处理当前阶段。
原因：多机开发需要先确认需求和设计，再拆分任务和分发执行，避免按钮式界面让模型或用户跳过关键确认。
验证：python -m compileall server/app/core_tool/distributed_dev/service.py server/app/views/distributed_dev.py；cd chat && npm run build。
后续：补异步执行队列、批量分发、草案编辑、汇总验证和二次调度建议。
```

```text
日期：2026-05-27
变更：distributed-dev 开发规范 skill 兜底注入
模块：distributed-dev
改动：把 dev-process-standard 和 dev-documentation-standard 复制到 data/skills/development-standards/；job 增加 standard_skills；阶段文档、拆分草案和子任务执行 prompt 提示优先使用规范 skills，找不到时读取 data 下副本；拆分目标改为快速识别产品意图、按功能模块建立 demo。
原因：远程或本机编码智能体可能没有内置导入项目规范，需要稳定的仓库内兜底路径，且 demo 工作流应按产品功能切片推进。
验证：python -m compileall server/app/core_tool/distributed_dev/service.py server/app/views/distributed_dev.py；确认 data/skills/development-standards/ 下两份 SKILL.md 存在。
后续：用真实小产品需求测试拆分质量和文档同步效果。
```

```text
日期：2026-05-27
变更：distributed-dev demo 拆分烟测与资料注入修正
模块：distributed-dev
改动：materials/ 小型文本资料会内联到阶段模型上下文；阶段文档和拆分草案 prompt 明确禁止模型调用工具或读写磁盘；新增个人物品借还管理 Demo 测试资料；完成资料分析、需求确认、方案设计和任务拆分烟测。
原因：首次烟测发现仅传文件清单会导致模型尝试自行读文件，CLI 工具权限拒绝后变慢；内联正文后模型能稳定识别产品意图。
验证：python -m compileall server/app/core_tool/distributed_dev/service.py server/app/views/distributed_dev.py；测试 job ddjob-20260527-175323-aefbd44b 生成 4 个功能模块子任务。
后续：将草案应用为正式子任务，按 local-claude/local-codex 分步执行 demo。
```
```text
日期：2026-05-29
变更：topic-news-report 采集来源和检索质量增强
模块：topic-news-report
改动：新增 Google News RSS 无密钥连接器并加入默认采集策略；ArticleNormalizer 增加主题相关性过滤和 article.confidence 评分；NewsFocusSearchService 增加 article/cluster 本地召回，并与 entity-day 和独立新闻 KB 向量结果混合返回；补充相关单元测试和模块文档。
原因：提升专题新闻实时来源覆盖，降低不相关新闻入库概率，并改善无实体关键词查询和问答检索质量。
验证：python -m compileall server/app/extend_util/topic_news server/app/views/topic_news.py server/app/core_tool/core/task_processor.py server/app/prompt/task_prompts.py；python -m pytest tests/unit/test_topic_news_entity_dedupe.py tests/unit/test_topic_news_collect_normalize.py tests/unit/test_topic_news_run_export.py tests/unit/test_topic_news_kb_bridge.py -q，结果 16 passed。
后续：修复 ai-industry-daily profile 历史编码/JSON 损坏，补官方/主流 RSS 源和 source tier 配置，跑真实采集 smoke test。
```
```text
日期：2026-05-30
变更：topic-news-report 采集阶段质量优化
模块：topic-news-report
改动：默认 AI profile 补齐 RSS feed、Google News 窄查询、trusted_domains、source tier 和 google_news_language；ensure_defaults 对历史 profile 只补缺失字段；RSS 连接器增加 HTML/RDF 识别、跨 feed 取样和按发布时间排序；Google News 拆分真实来源并默认英文 locale；GDELT 默认注入 freshness 时间窗；rsshub 独立读取 rsshub_feed_urls；site_scoped_search 延后到主来源无结果时执行并默认限制 12 条。
原因：提升实时专题新闻来源质量，减少重复/旧闻/慢兜底对日报采集的影响，并吸收 worldmonitor-main 的精选 feed、RSS sniff、时间门槛和兜底分层思想。
验证：python -m compileall server/app/extend_util/topic_news server/app/views/topic_news.py server/app/core_tool/core/task_processor.py server/app/prompt/task_prompts.py；python -m pytest tests/unit/test_topic_news_entity_dedupe.py tests/unit/test_topic_news_collect_normalize.py tests/unit/test_topic_news_run_export.py tests/unit/test_topic_news_kb_bridge.py -q，结果 19 passed；真实 smoke：Google News RSS 可用，RSS 可用但部分源连接重置/空 feed，GDELT 当前 429。
后续：增加连接器缓存、重试/backoff、source health 台账，并评估 Google News 中转链接解析到原始 URL。
```
```text
日期：2026-05-31
变更：topic-news-report 来源包结构
模块：topic-news-report
改动：新增 source_packs.py，内置 ai-industry、tech-general、world-general、finance-markets 来源包；profile 改为通过 source_policy.enabled_source_packs 选择来源包，并保留 feed_urls/rsshub_feed_urls/google_news_queries 作为手工追加；rss/google/rsshub/normalizer 统一通过 resolve_source_policy 展开包配置；新增 /api/topic-news/source-packs 只读接口；默认 AI profile 迁移为启用 ai-industry 包。
原因：后续专题不只 AI 新闻，需要可选、可扩展、可由 UI 勾选的 RSS/Google News 来源集合，而不是把 AI 源硬编码在默认 profile。
验证：python -m compileall server/app/extend_util/topic_news server/app/views/topic_news.py server/app/core_tool/core/task_processor.py server/app/prompt/task_prompts.py；python -m pytest tests/unit/test_topic_news_entity_dedupe.py tests/unit/test_topic_news_collect_normalize.py tests/unit/test_topic_news_run_export.py tests/unit/test_topic_news_kb_bridge.py -q。
后续：前端 profile 编辑页增加来源包多选；补 source pack health 统计和包级 smoke test。
```

```text
日期：2026-06-04
变更：后端和桌面主进程阻塞风险治理
模块：agent-dispatch, delegate-agent, distributed-dev, frontend-ui
改动：新增 execution control lane 提交能力；旧 team active work/run 改为后台提交；team ops 不在锁内等待模型调用；peer 探测、快速添加回登、远程聊天、入站委托、资源查询和导入进入 control lane；distributed-dev 同步慢端点进入 control lane；Electron 后端日志和主进程日志改为批量异步写入；旧团队页面提示改为后台提交。
原因：避免智能体执行、远程网络、文件交换或高频日志写盘抢占事件循环，导致页面切换和按钮交互卡住。
验证：compileall；node --check；前端构建。
后续：旧团队 run 状态轮询、后台队列持久化、继续按按钮路径排查 workspace/skills/mcp 等老接口。
```
```text
日期：2026-06-08
变更：topic-news-report 新增 AI profile 草稿生成
模块：topic-news-report, frontend-ui
改动：新增 profile_generator 服务和 /api/topic-news/profiles/generate；TopicNews 创建/编辑弹窗可按关注目标生成 profile 草稿并回填实体、别名、类型提示、排除词和来源包；保存时保留 alias_map/entity_type_hints/excluded_terms；补充 profile-generation 文档和 API 说明；新增单元测试覆盖 fallback 与归一化。
原因：创建不同新闻方向时需要可扩展的 AI profile 生成能力，并在代码层补充实体、别名和生成指导。
验证：待运行 targeted pytest、py_compile 和前端 build。
后续：真实 LLM 输出需要继续观察实体冗余和来源包选择质量，必要时加 UI 侧草稿差异预览。
```

```text
日期：2026-06-13
变更：记忆库自我主体归一化与聊天设置
模块：search-knowledge, frontend-ui
改动：新增 self identity 归一化工具；工作记忆、日结语义事实、TinyDB semantic_facts、entity_refs 和实体入库统一把当前使用者写作“用户”；聊天表达配置新增 user_profile；设置页新增聊天设置，可配置如何称呼用户、自我指代别名和基础聊天偏好；旧 task_processor 直接聊天分支改为动态读取聊天提示词。
原因：避免图数据中“我、本人、用户、昵称”等表达形成多个主体，同时保留聊天中对用户的自然称呼。
验证：py_compile；python server/scripts/test_memory_quality_packets.py；python server/scripts/test_memory_quality_report.py；python -m pytest tests/unit/test_core_modules.py -q；cd chat && npm run build。
后续：如需清理历史图数据，再单独增加自我实体合并脚本。
```
```text
日期：2026-10-14
变更：TaskProcessor 全链路实测与记忆生产数据兼容修复
模块：task-router, search-knowledge, file-manage, web-capability, delegate-agent, schedule
改动：完成资料收集、文件检索、联网、日程、toolkit 执行和记忆链路的实际测试；缺少具体时刻的日程在路由层直接追问；旧 semantic_facts 幂等迁移到 memory_facts 并回填 Milvus；优化事实冲突索引、批量向量同步和用户别名缓存；补充验证报告与专项回归脚本。
原因：确保主管先尽量收齐资料再回答/委派，执行阶段少追问，并避免升级后旧长期事实因表名变化不可见。
验证：task_processor/文件/专题/知识/调度/生命记忆专项脚本全部通过；真实 SearXNG 查询和 Milvus 向量集成通过；生产 34 条事实回填，热查询平均约 104ms。
后续：异步预热 embedding；为大规模事实迁移增加批量存储；考虑给澄清回复增加 needs_user_input 状态。
```

```text
日期：2026-10-17
变更：Workbench 角色记忆与 Skills 执行上下文收敛
模块：agent-workbench, frontend-ui
改动：角色长期记忆统一为 WORK_LOG.jsonl 与 PREFERENCES.md，ROLE.md 继续作为稳定角色定义；退出 PROJECT_STATUS.md、operation_tips.json、GUIDANCE.md，并在迁移时保留其中有效内容；角色 Skills 固定从角色目录加载，绑定本地项目或切换 CLI 不再改变 Skill 集合；任务记录新增 CLI 模型、实际 Skills、验证与经验字段；PREFERENCES.md 自动建议区按任务结果重算且限制大小；工作台页面同步展示角色定义、偏好、任务记录和 Skills 位置。
原因：重复工作应由稳定角色和角色 Skills 主导，CLI 只是可替换执行器；旧记忆分散且在不同执行链路中不一致，也缺少结果驱动的偏好收敛。
验证：py_compile；角色记忆迁移、结果报告解析、偏好重算和统一提示词专项测试；前端 build。
后续：积累真实 PPT、表格、文案与本地项目任务样本后，再调整模型推荐的最小样本数与评分权重。
```

```text
日期：2026-10-20
变更：主管角色生成工具、执行前完整性门槛与提示词压缩
模块：task-router, agent-workbench
改动：主管新增 role_builder，可按会话持久化角色访谈草稿，主动补齐核心目标、具体职责、交付/验收与人设表达，完整后直接调用 Workbench create_profile；delegate_agent 的 open_questions 非空时在代码层改为一次集中追问，禁止带未决问题开始执行；check 的用户可见名称改为“读取已选资料全文”；运行提示词迁到 supervisor_prompt_v2，合并重复模块说明并强化 preflight。
原因：原主管提示约 18,663 字符、模块边界重复，且“合理默认”可能让复杂任务先执行再确认；创建复用角色也只能手工进 Workbench 配置。
验证：静态提示从约 9,314 降到 2,233 个 o200k token；样例完整运行提示约 3,240 token；角色缺项、草稿续接、重名、真实隔离 Workbench 创建、未决问题拦截及 task_processor 现有 guardrail/路由/资料证据测试通过；真实主管模型抽查中，模糊方案请求先集中追问，角色信息不全和信息完整请求均进入 role_builder.refine，完整草稿会在下一步自动 create。
后续：积累真实角色访谈样本后，再评估是否把普通执行任务也升级为独立的多轮需求草稿，而不是只依赖最近对话。
```

```text
日期：2026-11-19
变更：咨询会话收口、调度白名单与 Toolkit 资料区边界
模块：delegate-agent, task-router, agent-toolkit, frontend-ui
改动：咨询改为“项目 × CLI”固定会话，恢复时仍用只读沙箱并跳过 git 仓库检查；普通咨询在主管未点名时按能力清单排序挑一个 CLI，群发仍沿用 bid 并对每个 CLI 复用各自会话；删除招标回答的 JSON 猜测解析，单条输出上限 1600 字、合并上限 6500 字，Skill 改为结论/方案要点/适合承担/需要的输入/关键限制五段式；Toolkit 直接操作步数从 3 提到 12，保留重复调用拦截与执行上限；主管上下文只列 materials 浅层索引并注明“文件存在不代表要处理”；supervisor 下不再创建 work/results/_tasks，调度器和本地会话改用独立运行目录；调度面板新增每个 CLI 的咨询记录与清空入口。
原因：同一项目重复咨询此前不保留上下文，咨询与执行会话边界不清；招标协议与 JSON 解析错位；supervisor 目录被误当 CLI 工作区；资料区文件列表不够明确。
验证：py_compile；test_cli_run_control、test_bidding、test_delegate_consultation、test_unified_scheduler、test_stable_task_packages、test_toolkit_handoff_protocol、test_context_budget、test_task_processor_guardrails、test_task_processor_mock_routing、test_p0_p3_cleanup_verify、test_warehouse_lifecycle、test_supervisor_scenarios 全部通过。
后续：codex 二次咨询需在本机实测一次（resume 命令带只读参数）；Toolkit 自动路由仍由主管点名，不恢复关键词路由。
```

```text
日期：2026-11-21
变更：主管主动审计、招标触发与同包预算收口
模块：task-router, delegate-agent, prompt
改动：主管提示词把审计从“用户要求才做”改为核心任务主动复查——对外材料、生产/线上变更、不可逆操作、对外数字与口径、自己判定的核心交付，即使没人要求也先 audit；审计结论为 pass 时直接 final_answer，不再派一次“定稿”执行；needs_fix 只允许在同包内按审计问题修一轮，再发现的新问题不再派单而是汇报；任务包段落要求首次派单一次说全，禁止“先 PPT、再讲稿、再 FAQ”分阶段派同一包；招标改为“看做法是否已定”：用户说还没定/先给建议、存在多条路线、成果是要说服人的方案或决策材料时先 consult(bid=true)，并补了一条 consult 信封示例；新增“说记忆里没有之前必须先 retrieve_context”规则；Toolkit 整理不建包、不审计。代码侧：同包执行/审计配额用尽后不再 continue 空转，而是带审计结论收口（先由 final_answer 渲染，缺结论时机械拼接）；审计只能跟在一次新的执行之后，对未改动的产物复审直接拦下；think_pool 记录审计 status 供收口引用。
原因：实测发现审计基本是“被要求才做”，核心业务任务没有覆盖；招标在“用户明说还没定”时仍被跳过（12 次跑批 0 次触发），招标成了摆设；同包预算被撞后模型会连续重派直到耗尽 8 步，最后以 failed 收口，且旧逻辑允许对未改动产物复审。
验证：新增 scheduler_eval 评测（真实提示词、真实记忆检索、真任务包落盘，只把 CLI/toolkit/日程执行换成桩），19 场景全量 16 通过；C2 招标从 0/12 变为可触发（单跑 3/3，全量 1/1），D3/D5 核心材料主动审计、D4 琐碎任务不审计、B1 回到 Toolkit、C1 不再二次派单；D2/D3/D5 仍会翻面。py_compile 通过。
后续：D3（对外口径材料）与 D5（生产变更）仍有概率不审；D2 偶尔把同包执行打到配额上限。下一步要么继续收提示词，要么换更强的调度模型再测。
```

```text
日期：2026-11-22
变更：主管提示词改为「决策顺序 + 派单硬约束」两段，清掉不生效的工具 rules
模块：task-router, prompt
改动：把原来 1-9 条的单一有序列表拆开——1-7 条只写决策顺序（对话/追问/资料/续包/控制类/派单或招标/收口），新增独立「派单硬约束」段写每轮都适用、不参与顺序判断的规则：一个包本轮只派一次、审计 pass 即收口、needs_fix 只修报出项、被守卫改判不重派、写文件交 CLI、只读 materials 用 toolkit；一次说全并入第 6 条。删除 TOOL_CONTRACTS 里 29 条 rules（约 1564 字符，从未被渲染，属死文本），其中真正有用的事实并入正文：retrieve_context 的 source 取值与边界、check 的 block_ids、session_memory 的 operation 与 memory_id、schedule 的 kind 与 S-编号、role_builder 的 refine/cancel/restart、delegate_agent 的 queued 语义、final_answer 不外泄内部结构。
原因：提示词第二段写着「按序判断，命中即停」，而 6-9 条其实是约束，混在顺序列表里永远不会被命中；「一次说全」原本在渲染提示 51% 深度，模型走到第 5 条「执行」就动手了。另一方面 TOOL_CONTRACTS.rules 写着唯一真源却从不进入提示词，模型对 toolkit 的全部认知只有「整理」两个字，误导它把归档派给 CLI。
验证：prompt_audit 显示决策顺序 + 硬约束占渲染提示前 17%，一次说全 9.3%、硬约束 12-15%；test_toolkit_prompt_standardization、test_supervisor_scenarios、test_task_processor_mock_routing 通过；scheduler_eval 子集 B1/C1/D1/D3/E3 各 2 次 10/10；--all 22 场景（含 E2/E3/B2）21 通过，1 个因 provider SSL 失败被新增的 infra 排除机制剔除。
后续：单次 100% 不代表稳定，仍需多次抽样；D1 曾出现 8890 秒的 provider 重试，评测侧只做了排除，未加单场景超时。
```

```text
日期：2026-11-28
变更：任务包目录收敛（progress 并入 turns、去掉 request.json、轮次保留上限）
模块：delegate-agent
改动：每轮进展文件从顶层 progress/<turn_id>.md 移到 turns/<turn_id>/progress.md，顶层 progress/ 目录不再创建；不再写 turns/<turn_id>/request.json，并从模板变量 REQUEST_JSON_PATH 与产物清单里移除；新增 TURN_RETENTION=20，开轮时裁剪更早的轮次目录——删除 materials 副本与 node_review.json，保留 result.json、artifacts.json 与 progress.md；协议 Skill 的进展路径说明同步更新。
原因：progress/ 与 turns/ 是两套平行的按轮目录，容易混淆；request.json 只写不读；turns 每轮复制资料块且没有上限，长任务包会持续膨胀。
验证：test_stable_task_packages、test_context_budget 通过；临时包实测 turns/<id>/ 下同时有 progress.md 与 node_review.json、无 request.json、无顶层 progress/；22 轮模拟验证第 1 轮丢失 materials/node_review 而保留 result.json，最近 20 轮完整。
后续：历史包里遗留的 progress/ 目录未做迁移清理；如需可加一次性清理脚本。
```

```text
日期：2026-11-28（补）
变更：咨询默认广播、历史任务包目录迁移脚本
模块：task-router, delegate-agent
改动：consults 在未点名 agent 时自动置 bid=true（按 consult_kind=plan/capability 群发给调度名单），点名 agent 时仍走单 CLI；_build_internal_params 同步写入 bid，避免只改请求层导致 params 与请求不一致。新增 server/scripts/migrate_task_package_layout.py：把历史的 progress/<turn>.md 迁到 turns/<turn>/progress.md、删除 turns/*/request.json、清理空 progress/ 目录，可选 --prune 裁剪超过 20 轮的旧轮次；默认 dry-run，--apply 才写入。
原因：prompt 改成 consult_kind 后 bid 字段不再被写入，未点名 agent 的咨询会静默退化成单 CLI，与提示词「多个 CLI 各自回答」不符；旧包目录需要一次性对齐新布局。
验证：test_delegate_consultation（已改为断言默认广播）、test_bidding、test_stable_task_packages、test_context_budget、test_task_processor_guardrails、test_supervisor_scenarios、test_toolkit_handoff_protocol 通过；迁移脚本在 26 个历史包上 dry-run 与 apply 各跑一次，24 个 progress 文件搬迁、24 个 request.json 删除、0 孤儿。
后续：test_unified_scheduler（copilot 别名）与 test_delegate_collaboration_tool（collaboration 工具键）仍失败，属并发改动带来的既有问题，不在本次范围。
```

```text
日期：2026-11-28（提示词重排）
变更：主管静态提示词按"一类规则只出现一次"重排
模块：supervisor-prompt
改动：把原来 114 行、9,670 字、同一规则平均出现 2–3 次的提示词压到 101 行、7,317 字，改为十节结构：每轮决策（8 步短句，只写判断→去向）→ 硬约束（4 条）→ 任务包 → 执行与并行 → 审计 → 咨询 → 记忆与资料块 → 会话短期记忆 → 工作区与文件 → 输出 → 工具 → 示例。合并的重复：咨询规则从决策 6（420 字）+ 调研节 8 条（1,100 字）并为「## 咨询」一处；包粒度从三处并为任务包节；审计从决策/硬约束/审计节三处并为审计节一处；toolkit 只读从三处并为一处；并行规则从 6.1 + 执行交接两处并为一处；工具表改为签名+一句用途。统一了互相矛盾的口径：咨询是否点名 agent（不点名=多 CLI，点名=单顾问）、batch 数量（2-3）、"核心任务"判定（审计节一处列全）、复审是否算再派单（不算）。决策序列里把 6.1/6.5 提升为正式步骤 6/7，取消小数编号；审计与咨询在决策序列只留一句指向分节。删掉了能力咨询示例，示例从 8 条降到 7 条。
原因：同一条规则在决策序列、分节、工具表、示例里反复出现且措辞不一，模型按决策序列执行时读不到后面更完整的补充（审计规则埋在 42%、咨询补充埋在 40%+），与之前"审计埋太深"是同一个结构问题。
验证：临时探针 9 个场景（A2 检索、C2 咨询、C5 并行 batch、D3/D2 审计链、C4 续包、B4 建包、D1 审计、E1 追问）全部 9/9 通过；prompt_audit 显示示例占比从 22.5% 降到 18%，工具表 10%，决策序列仍在 1–14%。
后续：prompt_audit 里几条关键短语探针（"审计 pass 就"、"不是归档工具"、"不要咨询"）与重排后的措辞不再匹配，需要按新文案更新探针。
```

```text
日期：2026-11-28（审计与额度口径）
变更：审计修复一次性、核心判定进决策序列、任务包额度前置提示
模块：supervisor-prompt, task-processor
改动：决策第 7 步补核心判定词（对外交付/生产变更/不可逆/对外数字）；硬约束加「needs_fix 的修复必须一次覆盖全部问题、不要分多次小修，修完复审一次」；任务包清单每行追加「本轮执行 N/2｜审计 M/2」，并用满或需先审时附加一句禁止性说明（执行已用满，不能再派；下一步只能审计）。
原因：全量重排后仍有 4 个场景失败，其中 3 个是把一次修复拆成多次小修导到撞执行配额，1 个是生产变更类任务漏审。
验证：全量 22 场景从 16/22 → 18/22（重排后）→ 20/22（本次两条规则后）；D1/D5 复跑各两次证明撞配额不再出现，剩余失败变为「收口早于审计」的模型判断问题。
后续：剩余失败属于「该不该审」的判断，用户决定不做 final_answer 强制拦截，保持提示词引导。
```

```text
日期：2026-11-28（待决策卡片）
变更：question.json 的答案显式标记、超时按默认值继续、界面决策卡片
模块：task-router, delegate-agent, chat-view, chat-ui
改动：① 主管续包回答待决策问题时，query 自动加前缀「回答你上一轮的问题「…」：」，CLI 能明确知道这是答案而不是普通任务；② delegate_agent_service 新增 QUESTION_DEFAULT_TIMEOUT_SECONDS（默认 1800 秒，可用 CHACO_QUESTION_TIMEOUT_SECONDS 覆盖）与 resume_expired_questions/start_question_watchdog：超过时限仍未回答的问题，用 default（没有则「按你建议的默认方案继续」）自动续包，并在应用启动钩子里起一个 120 秒轮询的后台线程；③ 新增 GET /api/chat/pending-questions?conversation_id= 与 POST /api/chat/decision；④ 新增 chat/src/components/PendingQuestionCard.vue（选项按钮 + 自由输入 + 提交后隐藏），挂在 IntactView 输入框上方，每 5 秒轮询。
原因：answer 之前只混在任务描述里，CLI 无法区分“这是回答”还是“新任务”；问题没人处理时会一直挂着；用户此前要求在界面上用卡片给出选择或输入。
验证：test_answer_marker（续包 task 前缀与问题文件清除）、test_question_watchdog（超时用默认值续包、未超时不动）通过；_pending_questions 用临时包验证返回 package_id/title/options；chat 前端 vite build 通过（1m29s）。
后续：需要重启 Chaco 后端与界面才能看到卡片；还没有用真实 CLI 写入 question.json 做过端到端演示（当前只有桩可以模拟）。
```

```text
日期：2026-11-29
变更：OpenCode 适配修复 + 模型目录去噪 + 交互终端会话参数兜底
模块：delegate-agent, interactive-terminal
改动：① opencode 适配器不再注入 --add-dir（v2.4.2 的 opencode run 没有这个参数，注入后必然 "Unrecognized flag" 失败）；② _list_opencode_session_ids 改为从第一个 [ 开始解析，兼容 Windows npm shim 输出的 "Active code page: 65001" 前缀；③ _split_trusted_command 在 native session id 为空时丢掉悬空的 --session/-s/-r/--resume/resume，避免生成 `opencode --session` 这种会让 TUI 立刻退出的命令；④ 模型目录解析跳过 "Active code page" 一类 CLI 横幅行，opencode 目录从 12 条（含一条 "Active"）变为 11 条干净的 provider/model。
原因：opencode 装好后实际无法执行（--add-dir 报错）、会话列表解析失败导致绑定不到 native session、空会话时交互终端命令悬空直接退出；模型下拉里混入了 CLI 横幅。
验证：run_opencode 真实调用成功（message=OK、session=ses_…、usage 有值）；resume 调用保留同一 session 且带上 --model；_split_trusted_command 四种模板输出符合预期；opencode 模型目录 11 条且无横幅项。
后续：交互 TUI 里 Enter 是否恢复正常需要重启后实测；若仍不发送，下一步排查 opencode TUI 的终端能力协商（opentui 会发 \x1b[>0q / iTerm2 Capabilities 查询）。
```

```text
日期：2026-11-30
变更：数据页标签筛选、终端 WebSocket、会话列表与清理、新闻页主题统一
模块：chat-ui, chat-view, runtime
改动：① ProfileView 从"纵向长页 + 锚点滚动"改为"一次只渲染当前分区"，图表文字颜色改用浅色主题变量；② 非桌面模式的 CORS 不再用 quart_cors 包 ASGI（它会让 WebSocket 升级返回 400），改为 after_request/before_request 写响应头，WebSocket 恢复正常；③ 会话列表的 workspace_name 改为显示真实文件夹名（此前 source=default 时一律显示"默认工作区"）；新增 POST /api/chat/conversations/purge（默认 dry-run）按会话 id 前缀清理测试会话；④ TopicNewsView 增加浅色主题覆盖、HTML 实体解码（&nbsp; 等）与本地时间格式化。
原因：数据页标签只是滚动定位、四段内容同时渲染；终端 WebSocket 在非桌面模式必然 400；大量测试会话让列表看起来像"一个默认工作区挂了很多会话"；新闻页沿用旧深色主题且标题里直接显示 &nbsp;。
验证：浏览器实测 ProfileView 只渲染当前分区（切到 03 时 DOM 只有 report-section--tokens）；WebSocket 用 websockets 客户端连上并收到 {"type":"ready"}；CORS 响应头仍正确；清理后会话列表只剩 single_user_main；新闻页 20 条内容正常显示、实体与时间已修正。
后续：信源中心其余页面（GitHub/B站/技能/周报/仓库/插件）仍是旧深色主题，需要同样的浅色迁移；图表组件内部仍有硬编码深色值，后续应统一改用主题变量。
```

```text
日期：2026-11-30（Token 明细）
变更：Token 统计细化到「每个 CLI × 每个模型」
模块：token-usage, token-usage-ui
改动：token_usage.statistics() 新增 provider_models 交叉表（provider、model、input/output/cached/total、runs）；record_result 的 model 在配置为空时回退到适配器回执里的 model（opencode 适配器现在会把 --model 带上）；TokenUsageChart 新增「按 CLI 分模型」面板：每个 CLI 一段，列出模型总用量与入/出拆分，未知模型显示为「未指定模型」。
原因：原来只有 CLI 维度和模型维度两个平面列表，看不到「某个 CLI 下某个模型用了多少」。
验证：接口返回 6 行 provider×model；把 opencode 默认模型设为 opencode-go/claude-haiku-5-5 后跑一次真实任务，新记录 model 正确写入（total 153、runs 1），旧记录显示「未指定模型」。
后续：历史记录没有模型字段，无法回溯归属；需要归属的 CLI 请在设置页选好执行模型。
```

```text
日期：2026-11-30（远程 TUI）
变更：主系统可通过远程协作工作台，直接驱动 Worker 上 CLI 的交互式 TUI
模块：chaco-worker, children, chat-ui
改动：① Worker 新增 terminal_session（winpty/pty 会话管理、票据、backlog 回放）与两个接口 POST /v1/panel/terminal/session、WS /v1/panel/terminal/<id>/ws；只接受 cli_id，二进制由 Worker 自己解析，cwd 固定为 Worker 工作区；② 主系统 children 新增 open_child_terminal / child_terminal_ws_url，路由 POST /api/agent/children/<child_id>/terminal/open 与 WS /api/agent/children/<child_id>/terminal/<id>/ws（服务端用 websockets 中继）；③ 前端新增 RemoteWorkerTerminal 组件（xterm + 输入 + resize），工作台对远程 Worker 增加「远程 TUI」按钮与 CLI 选择；④ Worker pyproject 增加 pywinpty（仅 Windows）。
修复：chaco_worker/app.py 里 `@app.post("/v1/panel/pull")` 重复写在同一行，导致 Worker 启动即 TypeError；已拆开。Worker 的 PTY 不再要求目标 CLI 具备结果解析器（opencode 也能开 TUI）。
原因：此前 Worker 的「终端」只是在本机弹一个 cmd 窗口，主系统看不到；需要把 PTY 流回主系统并用同一套 xterm 渲染。
验证：本机起一个 Worker（127.0.0.1:7200），主系统代理实测：WS 握手 ready 104ms、首屏 paint 1120 字节、输入后回显 9384 字节；浏览器端在远程协作工作台选中 probe-worker 点「远程 TUI」，opencode 的 TUI 正常渲染并可输入。
后续：Worker 侧缺少会话与后台任务的互斥（running_lock），同时开 TUI 和跑任务需要再确认；断线重连目前是重新开票（旧会话保留到超时）；生产打包的 Worker venv 需要重装依赖以带上 pywinpty。
```

```text
日期：2026-11-30
变更：移除 AstrBot 接入
模块：task-trigger, agent-workbench, settings-ui
改动：删除 /api/task-triggers/events/astrbot 路由与 /private-interfaces 路由；删除 AstrBot 插件令牌校验（CHACO_ASTRBOT_PLUGIN_TOKEN）与 server/.env 中的四条 ASTRBOT 配置；task_trigger 服务删除 ingest_astrbot_event、store_astrbot_event_files、list_private_interfaces、私聊冲突判定与私聊回复规则；astrbot/astrbot_private 来源类型从 models/_runs/_profiles 中移除（默认 require_review 统一为 true，绑定默认来源改为 manual）；设置页删除「外部消息入口」分区与 AstrBot Token 字段，TeamWorkspace 的外部来源标签改为 webhook；文档同步（project-index、todo、frontend-ui design、task-trigger-redesign 加废弃说明）。
原因：AstrBot 接入不再使用，相关入口、令牌与私聊特化逻辑属于死代码。
验证：服务重启后 /api/system/health 200、/api/task-triggers/triggers 200、POST /api/task-triggers/events/astrbot 返回 405；设置页「连接」只剩远程 Worker；chat 构建通过。
后续：data/astrbot（约 33MB，含 data_v4.db 与 dashboard）已按确认删除。
```

```text
日期：2026-11-30
变更：远程会话文件推送 + 角色工作区改为系统分配
模块：chaco-worker, children, chat-ui
改动：① Worker 的 TUI 会话改为每个会话一个工作文件夹（workspace/sessions/<id>/，含 inbox/），新增 GET/POST /v1/panel/terminal/<id>/files 用于列出与推送文件（只写会话目录、拒绝重名覆盖）；主系统新增对应代理路由与 listChildTerminalFiles/pushChildTerminalFile；工作台右侧从「存储区/临时区」改为「会话文件」：显示当前会话目录、推送文件、文件列表，没有会话时提示先开 TUI。② 角色创建工作区不再要求手填：留空即使用 data/chaco/agent/<id> 托管目录；新增 GET /api/system/directories 与 DirectoryPicker 组件，创建/编辑页都改成「系统统一分配 + 指定目录」的文件夹选择器。
原因：Worker 上的 CLI 只能看到自己的工作目录，把文件推到共享 zone 里它并不在 cwd；角色工作区本来就不该让用户手填绝对路径。
验证：open 返回 folder=workspace/sessions/s-xxx；推送 note.md 成功且 list 可见；角色不带 workspace_dir 创建后 workspace_root=data/chaco/agent/agent-xxx；目录选择器可浏览 C:\Users\<user> 并选中；工作台右侧面板文案与输入正常。
后续：会话文件夹命名目前是随机的 s-xxxxxxxx，接 resume 前需要改成稳定命名并在文件夹里写 .chaco/session.json。
```

```text
日期：2026-11-30
变更：浅色主题下提示/通知类文字可读性修复
模块：chat-ui
改动：① SemanticMemoryWindow、SemanticMemoryFactCard、ScheduleModal、IntactView 里 78 处 `color: rgba(255,255,255,x)` 按透明度映射到 --command-ink / --command-ink-soft / --command-ink-faint；② silver-command.less 增加可读性兜底层：.notice/.base-note/.form-tip/.hint/.target-sub/.status-chip/.install-status/.dir-error/.file-list 等统一用 ink-soft，.empty/.empty-hint 用 ink-faint，并给 .notice 补浅色底。
原因：主题已切到浅色金属，但多个组件仍沿用深色主题的近白文字，导致提示、空状态、记忆面板文案几乎看不见。
验证：浏览器实测聊天页「本轮没有引用长期记忆 / 需要管理完整记忆时…」可读；远程协作工作台空状态文案可读；设置→CLI 智能体页提示文案正常；构建通过。
后续：仍有个别组件（如 BilibiliAuthView 的 .hint/.empty）保留硬编码白色，已被全局兜底层覆盖；彻底做法是把这些组件迁到主题变量。
```

```text
日期：2026-12-01
变更：贴纸/表情包功能整体隐藏
模块：chat-core, chat-ui
改动：sticker_processor 增加 stickers_enabled()（环境变量 CHACO_STICKERS_ENABLED，默认关闭）；关闭时 build_sticker_prompt 返回空串（不再向模型注入 [:key:] 提示），process_stickers 直接剥离所有标记并返回纯文本；前端 useMessageFormat 的 enableStickers 默认改为 false，关闭时把残留标记从文本中删掉而不是渲染成图。聊天页与首页日报因此不再出现贴纸。
原因：贴纸方案（选型、渲染、管理）要先搁置，但模型仍会收到提示并产出标记，只隐藏前端会让原始标记泄漏成正文。
验证：process_stickers('今天不错 [:happy:] 明天见 [:smile:smile_01.png:]') 返回 '今天不错  明天见'；build_sticker_prompt 返回空串；浏览器实测聊天页 .message-sticker 数量为 0、页面无 [: 标记；构建通过。
后续：要恢复时设置 CHACO_STICKERS_ENABLED=1 并把前端 enableStickers 打开即可；贴纸库、渲染尺寸与管理 UI 仍待按选型重做。
```

```text
日期：2026-12-01
变更：新建话题弹窗补工作区选择 + 修弹窗文字可读性
模块：chat-ui
改动：IntactView 的「新建话题」弹窗新增工作区行（显示"自动分配"或已选目录，带「选择目录 / 用默认」），复用 DirectoryPicker 浏览目录；确认创建时把选中的目录通过 setConversationWorkspace 绑定到新会话，不再依赖 Electron 原生弹窗（浏览器环境同样可用）；弹窗内提示文案、工作区值、项目收录说明由近白改成 --command-ink / --command-ink-soft。
原因：弹窗里的说明文字是深色主题遗留的近白色，在浅色弹窗上看不清；同时创建会话时没有让用户选工作区的入口（浏览器下 Electron 目录对话框不存在，直接被跳过）。
验证：浏览器打开「新建话题」，弹窗文字可读、工作区行显示"自动分配（按会话创建目录）"，点「选择目录」能打开目录浏览器（C:\Users\<user> 列表正常）；chat 构建通过。
后续：会话创建后仍可在会话设置里改工作区；角色创建页同样复用 DirectoryPicker，两处行为一致。
```

```text
日期：2026-12-01（续）
变更：全部记忆面板黑屏、通知白字、目录选择被遮挡、贴纸未彻底隐藏
模块：chat-ui, memory-store
改动：① SemanticMemoryWindow 弹窗底色从 #0b101c 深色改为浅色金属（文字此前已改为 ink，深底黑字导致整块看不清），内部两个半透明白色控件改为半透明深色；② silver-command.less 新增 .ant-message-notice-content 浅底 ink 文字 + 四类图标配色（此前是白底近白字）；③ DirectoryPicker 的 z-index 从 60 提到 3000（原来被 antd 弹窗 1000+ 压住）；④ ChatMessage 的 shouldRenderStickersForKind 固定返回 false（此前仅改了 formatter 默认值，消息渲染层仍显式传 enableStickers: true，导致贴纸照旧显示）。
修复：data/graphbase/knowledge_base.json 被截断写坏（完整 JSON 后跟一段残缺片段），导致 /api/semantic-memory/facts 500、记忆面板只显示"获取长期记忆失败"；已用首个完整对象的边界截断重写，53 条事实恢复，接口 200。损坏前副本留在 knowledge_base.json.corrupt-backup。
验证：全部记忆弹窗显示 52/52 条事实卡片且可读；聊天页 .message-sticker 数量为 0；构建通过。
后续：knowledge_base 的写入仍是整体覆写、非原子写，进程中断会产生同类损坏，建议后续改成临时文件 + os.replace。
```

```text
日期：2026-12-01（续2）
变更：新建话题弹窗文字、长期记忆证据标签可读性
模块：chat-ui
改动：① 找到根因——antd 弹窗/抽屉被 teleport 到 body，位于 #app 之外，所以此前所有 `#app .xxx` 前缀的全局覆盖对它无效；改为不带 #app 的 `.ant-modal-body .new-conversation-hint / .workspace-value / .project-capture-option small` 显式 ink 色（#526068 / #222a2e）；② 长期记忆里「证据 用户确认 / fact / 强度 97%」这些 chip 在 SemanticMemoryFactCard.vue（不是 Window.vue），仍是 `rgba(210,230,255,.92)` 近白色，改为 ink + 浅蓝底。
验证：浏览器实测 .new-conversation-hint/.workspace-value 计算色均为 rgb(82,96,104)，弹窗文字清晰；.evidence-chip 计算色 rgb(34,42,46)、muted 为 rgb(82,96,104)；两处截图均正常。
后续：其他 teleport 到 body 的 antd 弹窗如果还有深色文字，同样需要不带 #app 的规则；建议后续统一用 `.ant-modal-body` 前缀做主题覆盖。
```

```text
日期：2026-12-02
变更：设置页表单与说明文字可读性
模块：chat-ui
改动：silver-command.less 统一设置面板表单样式——#app .base-panel 下 input/textarea/select 改为白底 + --command-ink 文字 + 金色描边（此前是深色控件底配近白文字 rgb(207,232,255)，在浅色卡片上不可读）；补充全局输入框/占位符配色（含 .ant-modal-body，供 teleport 到 body 的弹窗使用）；设置页说明区 li/p/small 由近白改为 --command-ink-soft。
验证：设置→模型→工具 LLM 页面，API Key/Base URL/Model Name 输入框计算色为 rgb(34,42,46)、背景 #fff；说明列表计算色 rgb(82,96,104)；截图正常。
后续：其他仍用深色控件风格的面板（如插件工作区）需逐个确认，避免白底控件落在深色容器上。
```

```text
日期：2026-12-02
变更：远程工作台改为「会话 / 文件」双视图，补齐文件下载
模块：chaco-worker, children, chat-ui
改动：① Worker 新增 GET /v1/panel/terminal/<tid>/files/download?path=，主系统新增同名代理（children.download_child_terminal_file，返回二进制 + Content-Disposition）；② 工作台主区加「会话 / 文件」切换：会话页保留 TUI，文件页是会话文件夹选择器 + 文件列表（双击下载）+ 上传 + 刷新；③ 删除远程任务式调用的输入框与产物行（远程场景以可见 TUI 为主），右侧旧的「会话文件」侧栏移除，布局回到两列。
验证：接口链路实测 open→push hello.txt→list→download 返回 200、内容 "from master"、Content-Disposition 正常；页面文件页能列出会话文件夹（opencode · sessions/s-xxx）、空状态与提示正常；构建通过。
后续：文件页目前只列出本次会话期间打开过的会话，历史会话需要 Worker 提供会话列表接口后再补；删除/重命名等文件管理操作未做。
```

```text
日期：2026-12-02（续）
变更：远程工作台改为「左侧目标 + 中间 TUI + 右侧会话文件」三栏
模块：chat-ui
改动：去掉会话/文件标签切换；选中 Worker 即按当前 CLI 打开 TUI；移除「探测」「远程 TUI」「Worker dry-run」按钮，改为头部只保留 CLI 选择（切换即重开对应会话）；右侧独立「会话文件」面板：会话文件夹下拉（打开过的会话）、上传文件、文件列表双击下载、刷新。会话建立后 TUI 与文件面板同步更新（同一个 session 驱动两边）。
验证：浏览器实测选中 probe-worker 后 TUI 自动出现（opencode），右侧面板显示 sessions/s-xxx 会话、上传按钮、空状态与「双击文件下载到本机」提示；构建通过。
后续：右侧会话下拉目前只含本次打开过的会话，历史会话仍需 Worker 端会话枚举接口。
```

```text
日期：2026-12-02（续2）
变更：Worker 会话历史枚举 + 历史文件夹可浏览
模块：chaco-worker, children, chat-ui
改动：① Worker 每个会话目录写 .chaco/session.json（cli_id、folder、created_at）；新增 GET /v1/panel/terminal/history 扫描 workspace/sessions/* 按更新时间倒序返回；文件类接口改用 terminal_manager.resolve()，既能命中活会话，也能把历史目录名解析成只读会话（alive=False），因此历史文件夹同样可列文件、上传、下载；② 主系统新增 list_child_terminal_history 与 /api/agent/children/<cid>/terminal/history；③ 工作台选中 Worker 时拉取历史并合并进右侧会话下拉（历史项标为 history）。
验证：接口实测 history 返回 9 条（新会话带 cli_id/created_at，旧目录无元数据），对历史目录 s-8b53cfc239b7 调用 files 返回 success=True；页面下拉出现 11 项（当前会话 + 历史），可选中。
后续：旧会话缺 .chaco/session.json，cli_id 显示为 history；若要支持 resume，需要在开会话时探测并写入 CLI 自己的 session_id。
```

```text
日期：2026-12-02（续3）
变更：远程会话改为「共享工作目录 + CLI session 注册表」，支持续接
模块：chaco-worker, chat-ui
改动：① 去掉一会话一目录：所有 CLI 都以 Worker 的 workspace 根目录为 cwd（可自行用子目录细分）；② workspace/.chaco/cli_sessions.json 记录每个 CLI 的 session_id 与更新时间，开 TUI 时读取并按 CLI 拼接续接参数（claude --resume、codex resume、opencode --session）；③ 打开会话后异步探测并回写 session_id：opencode 用 session list 过滤 directory，claude 取 ~/.claude/projects/<编码目录> 下最新 jsonl；opencode 的 .CMD shim 需经 cmd /c 执行（此前直接 subprocess 调用静默失败）；④ /v1/panel/terminal/history 改为返回注册表里的 CLI 会话（cli_id、session_id、updated_at、folder），文件接口 resolve() 对未知 key 回落到 workspace 根目录。
验证：history 返回 {"cli_id":"opencode","session_id":"ses_dd4d...","updated_at":...}；再次 open 同一 CLI 成功（走 --session 续接）；workspace 文件列表正常；构建通过。
后续：codex 的 session_id 探测未实现（需要扫 rollout 的 session_meta.cwd）；旧 sessions/ 目录属于历史遗留，可清理；续接是否真的回到原对话还需在 opencode 里肉眼确认一次。
```

```text
日期：2026-12-02（续4）
变更：补齐 codex 与 deepseek_harness 的会话探测与续接
模块：chaco-worker
改动：_detect_cli_session 增加两条分支——codex 扫 ~/.codex/sessions/**/*.jsonl，读首行 payload.cwd 与 workspace 比对后取 payload.session_id；deepseek_harness 用 ~/.dsh/sessions/--<cwd 编码>--/ 下最新的 session-<uuid> 目录，编码时把 : \\ / . 换成 - 并折叠连续短横线。_resume_argv 增加 deepseek_harness → `dsh tui --resume <id>`；codex 保持 `codex resume <id>`。
验证：_detect_cli_session('codex', C:\Users\<user>\Desktop\work_space\fire) 返回 01a0a951-…；_detect_cli_session('deepseek_harness', C:\Users\<user>\Desktop\Chaco) 返回 4ee73df9-…；_resume_argv 输出分别为 ['codex.CMD','resume','abc'] 与 ['dsh.cmd','tui','--resume','abc']；opencode 仍返回 ses_…。
后续：dsh 的 --resume 参数位于 `dsh tui` 之后（launcher 参数顺序），实际续接需真机确认一次；编码规则若 DSH 版本变化需要同步。
```

```text
日期：2026-12-02（续5）
变更：清理旧会话目录 + 补齐主系统 CLI 续接表
模块：worker-data, delegate-agent
改动：① 删除 data/worker/workspace/sessions/（旧的一会话一目录结构，10 个目录）；② interactive_terminal._DEFAULT_INTERACTIVE_COMMANDS 补上 deepseek_harness → "dsh tui --resume {SESSION_ID}"（此前 TUI 续接表里没有 dsh，只有 headless 适配器支持 --session-id）。
核查结论：headless 适配器 claude(-r)/codex(exec resume)/opencode(run --session)/deepseek_harness(--session-id)/antigravity(resumeCommandTemplate) 均有续接模板，native_session_id 由各适配器 capture 后经 agent_threads.update_native_session_id 持久化；交互式终端从 thread.native_session_id 取 id 拼 resume 命令，opencode 等以 --session 传入，空 id 时会丢弃悬挂 flag。
验证：py_compile 通过；interactive_terminal 现有 10 个 CLI 的 TUI 续接模板（含 deepseek_harness）。
后续：worker 端 dsh 续接与主系统 dsh TUI 续接都只做了参数构造验证，需真机各跑一次确认上下文接续。
```

```text
日期：2026-12-02（续6）
变更：CLI 续接验证脚本 + opencode 续接实测通过
模块：scripts
改动：新增 server/scripts/verify_cli_resume.py（--static 离线核查适配器/TUI 续接表/Worker 探测器；--live 两轮对话真机验证，支持 opencode 与 deepseek_harness，可传 --model）。修正 opencode live 用例：第一轮必须带 --format json，否则 opencode run 输出纯文本、解析不到 sessionID，导致"续接失败"的假阴性。
原因：先前 --live 判 FAIL 是脚本自身缺陷，不是 CLI 续接有问题。
验证：--static PASS（5 个适配器有 resume 模板、TUI 续接表 10 个含 deepseek_harness、Worker 四个探测器参数正确）；--live opencode --model opencode-go/claude-haiku-5-5 两轮后 nonce 回显，RESULT PASS。
后续：--live deepseek_harness 未跑；claude/codex 的 live 用例未实现（需要各自的非交互参数）。
```

```text
日期：2026-12-05
变更：日程推送接入角色提示词 + 清理称呼残留
模块：schedule, chat, data
改动：① schedule_scheduler._deliver_calendar_item 生成推送文案时，把 get_proactive_chat_prompt_text()（base_persona.core + proactive 模式）拼到 schedule_prompt 前面，推送改用角色口吻；② 清空 chat_expression user_profile.display_name（程哥），删除 schedules_history.json / schedule_runs.json 中 13 处「程哥」残留；③ 日程页（/schedule）文字由深色主题的白字改为 ink 色阶，修白底白字。
验证：服务重启后 /api/system/health 200；data 目录已无「程哥」；persona 预览为「你的名字叫查可儿…」共 664 字符；日程页截图文字可读。
后续：推送文案仍无用户称呼（display_name 为空属预期）；如需称呼，在设置页填回即可。
```

```text
日期：2026-12-05（续）
变更：手动新建日程弹窗改版
模块：chat-ui
改动：触发方式/类型/优先级由 a-radio-button 组改为 a-segmented 单选切换（点击切换、不再是一排按钮）；指定时间拆成日期选择 + 时间选择（a-time-picker，5 分钟步进，时钟面板）；弹窗按钮改为「取消 / 保存」；弹窗内容沿用浅色金属主题。
验证：DOM 实测弹窗内 3 个 segmented、2 个 picker，按钮文案为「取 消 / 保 存」，modal-content 背景为浅色重复纹理（与外部主题一致）。
后续：时间面板是 antd 默认时钟/滚轮样式，若要更"表盘"的交互需换自定义组件。
```

```text
日期：2026-12-05（续2）
变更：日程弹窗改为「单按钮 + 下拉」+ 圆表盘时间
模块：chat-ui
改动：新增 chat/src/components/ClockDial.vue（SVG 圆表盘：12 个数字、60 格刻度、拖动/点击设置指针，点击时分数字切换小时/分钟，支持「此刻」回填）；ScheduleModal 的触发方式/类型/优先级由 segmented 改为一个按钮 + a-dropdown 菜单；指定时间改为日期选择 + 圆表盘（绑定 formData.specificDateTime）；按钮文案「取消 / 保存」。
验证：构建通过；浏览器实测弹窗中三组均为单按钮下拉，时间区为圆表盘（09:00 指针可拖）。
后续：表盘只支持 24 小时制的 12 小时面（上午/下午由输入值决定），如需 AM/PM 切换再加。
```

```text
日期：2026-12-05（续3）
变更：Worker 面板设置页支持查看/复制配对令牌
模块：chaco-worker-desktop
改动：src/App.vue 设置页令牌输入改为 token-row：密码/明文切换按钮（showWorkerToken）+ 复制按钮（copyWorkerToken，复用 writeClipboard，复制后 1.6s 内显示 ✓）；src/style.css 增加 .token-row 布局。另新增 Worker 接口 GET /v1/panel/credentials（返回遮蔽令牌与主系统地址）与 POST /v1/panel/credentials/reveal（显式取明文，仅本地鉴权通过时可用），供后续面板卡片或排障使用。
验证：npm run build:worker 通过（dist-worker 输出正常）。
后续：面板 UI 已用本地 settings.workerToken 实现复制，无需新接口；主系统侧按约定不加复制，只保留绑定状态。
```

```text
日期：2026-12-07
变更：安装包瘦身 + 根目录安装包目录
模块：packaging, chaco-worker-desktop
改动：① 从 chat/.desktop/python-env 卸载 opencv-python(108MB)、sympy(72MB)、PySide6_WebEngine(380MB 级)，并删除 PySide6 的 translations/qml/resources/opengl32sw/av*.dll 与 Qt3D/Quick/Qml/WebChannel/Multimedia/Charts/Sql 等未使用模块（PySide6 645.8MB → 135.3MB）；② 环境总量 1201MB → 509MB；③ Worker 打包 NSIS 314MB → 129MB、MSI 461MB → 195MB；④ 新建根目录 installers/，放入主系统 setup、Worker setup、standalone 与 INSTALL.txt。
验证：PySide6.QtWidgets/QtGui/QtNetwork/QtPrintSupport 导入正常；floatmd 导入正常且 webengine_available=False（回退 QTextBrowser）；主系统 dist 构建通过（226MB，其导出环境本来就不含 PySide6，属既有状态）。
后续：floatmd 依赖 PySide6，桌面版导出环境未包含它；若要 Worker 保留 Markdown 阅读器需把 PySide6_Essentials 加回 Worker 环境（约 +80MB）。
```

```text
日期：2026-12-09
变更：修复安装版启动失败与默认图标
模块：server(source_hub), packaging
改动：① source_hub/paths.py 不再用「向上找含 data/ 的目录」猜项目根，改为走 server.app.runtime 的 get_project_root()/get_data_path()（尊重 CHACO_DATA_PATH）；新增 data_root()，pack_store.py 与 materials/migrate.py 同步改用。安装到 Program Files 时旧逻辑会把 resources/data 当数据目录，mkdir 触发 PermissionError: [WinError 5]，后端 exit 1，前端报 ECONNREFUSED 127.0.0.1:7000。② 新增 chat/build/icon.ico（由 chaco-app-icon-tsundere.png 生成 16-256 多尺寸）；electron-builder 的 signAndEditExecutable 保持 false（winCodeSign 解压会失败），改为 afterPack 钩子 chat/scripts/after-pack.js 调用缓存里的 rcedit-x64.exe 写入图标；NSIS 增加 installerIcon/uninstallerIcon/installerHeaderIcon。
验证：打包后 win-unpacked/Chaco.exe 提取图标为角色图标（非 Electron 默认）；用打包运行时 + 外部 CHACO_DATA_PATH 启动，/api/system/health 返回 200（修复前 PermissionError 直接退出）；installers/ 内主安装包已更新（226MB）。
后续：安装版需重新安装验证一次；Worker 安装包未受影响。
```

```text
日期：2026-12-09（续）
变更：降低两台机器联调的人工步骤
模块：server, chaco-worker installers
改动：① server/desktop_entry.py 默认监听 0.0.0.0（原 127.0.0.1），网页版启动即可被另一台机器访问；② 新增 chaco_worker/desktop/src-tauri/installer-hooks.nsh，NSIS 安装时执行 netsh 添加入站规则「Chaco Worker」放行 TCP 7100，卸载时删除；tauri.conf.json 增加 bundle.windows.nsis.installerHooks + installMode=perMachine（netsh 需要管理员权限，安装时会有 UAC）。
验证：netstat 显示 0.0.0.0:7000 LISTENING；主系统 POST /api/agent/children {"address":"127.0.0.1:7210","token":...} 登记成功（仅写 IP 时按默认端口 7100 解析）；nsis/x64/installer.nsi 已 include installer-hooks.nsh 并插入 POSTINSTALL/PREUNINSTALL 宏；Worker 安装包 93MB（环境导出后不含 PySide6）。
后续：Worker 不再带 PySide6，面板里的 Markdown 阅读器（floatmd）在安装版里不可用；需要的话把 PySide6_Essentials 加回 Worker 环境（约 +80MB）。
```

```text
日期：2026-12-09（续2）
变更：Worker 本机 CLI 探测修复 + 面板设置页重做
模块：chaco-worker, chaco-worker-desktop
改动：① chaco_worker/cli_detect.py 新增 _extra_binary_dirs()/_which()：在 PATH 之外额外搜索 %APPDATA%\npm、%LOCALAPPDATA%\npm、%ProgramFiles%\nodejs、scoop/volta/bun/.local\bin、pnpm，并按 PATHEXT 优先匹配 .CMD/.EXE（扩展名缺失的 npm shim 无法被 CreateProcess 启动）；② 新增 GET /v1/panel/endpoint 返回本机可达地址、worker_id、last_master_seen_at；③ before_request 在收到 X-Chaco-Master 头时记录主系统最近访问时间，主系统注册与 probe 请求已带上该头；④ 面板设置页去掉「Worker 地址」「主系统地址」输入，改为只读「本机地址 / 访问令牌 / 主系统状态」，「访问令牌」只保留「生成」「复制」，生成随机 36 位十六进制令牌并重启本地 Worker 服务。
验证：PATH 仅保留 System32 时仍能探测到 codex/claude/opencode/deepseek_harness（均解析到 .CMD）；/v1/panel/endpoint 返回 ["10.213.195.18:7211", ...] 且过滤 127./169.254.；主系统 register 之后 last_master_seen_at 由空变为 2026-12-09T13:38:28Z；npm run build:worker 通过。
后续：安装包未重打；面板「已连接」状态依赖主系统带 X-Chaco-Master 头访问，worker→master 心跳场景不记录。
```

```text
日期：2026-12-09（续3）
变更：远程工作台支持「无 TUI 的 CLI」按一问一答展示；CLI 能力带 terminal 标记
模块：chaco-worker, chat-ui, delegate-agent
改动：① worker /v1/node-info 的 cli_details 增加 terminal 字段（依据 describe_executors.launchable，dsh 为 false）；② 主系统远程工作台下拉把不可终端 CLI 标为「· 问答」，TUI 位置改用新组件 chat/src/components/RemoteWorkerAsk.vue（历史列表 + textarea + 运行 + 结果/错误），走 POST /api/agent/children/<id>/runs（cli_id + goal + sync），读取 response.run.result_text；③ 错误信息优先取 response.run.error，避免只显示 "status code 500"。
验证：probe 返回 codex/claude/opencode terminal=true、deepseek_harness=false；/remote-devices 选 deepseek_harness 时显示一问一答面板；点击运行后 master→worker /v1/runs 成功往返，失败原因（dsh MISSING_CREDENTIAL: OPENCODE_GO_API_KEY 未配置）原样回显。
后续：dsh 真正跑通需在 Worker 侧配置模型凭据（OPENCODE_GO_API_KEY 或改 provider 路由）；主/Worker 安装包未重打。
```

```text
日期：2026-12-09（续4）
变更：外部调用 dsh 时自动补全 DSH 自己的模型凭据
模块：chaco-worker
改动：新增 chaco_worker/dsh_credentials.py：读取 $DSH_HOME/.credentials.yaml 的 refs 段（env 名 → 值，不引入 PyYAML 依赖，手写块解析），只在环境变量缺失时注入；local_cli._base_env 对 deepseek_harness 调用 dsh_credentials.apply_to，terminal_session._spawn_pty 增加 env 参数，dsh 终端同样注入并默认 DSH_PERMISSION_MODE=workspace-write。
验证：主系统向 Worker 发任务 {"goal":"只回复两个字母：OK","cli_id":"deepseek_harness"} → run.status=succeeded，result_text=OK（修复前报 MISSING_CREDENTIAL: OPENCODE_GO_API_KEY）。
后续：凭据来自用户本机 DSH 存储，不写日志、不覆盖已存在的环境变量；主系统侧适配器本来就自行解析密钥，无需改动。
```

```text
日期：2026-12-10
变更：修复远程连接 Worker 超时（15s）
模块：chaco-worker-desktop, server, chat
改动：① 面板启动本地 Worker 时，监听地址由「跟设置里的并对端一致」改为固定 0.0.0.0（面板自己仍用 127.0.0.1 连），原因是默认设置 http://127.0.0.1:7100 会把服务绑在回环口，远程必然超时；② upsertChild 前端超时 15s → 60s；③ 服务端登记探测超时 15s → 40s，并把 requests 超时与拒绝区分（worker_timeout / worker_unreachable）。
验证：本地 /v1/node-info 实测 1.0s（不是慢导致的超时）；Worker 安装包重打成功（NSIS 91MB，含 bind_host 改动）；chat 前端重建。
后续：已装旧版 Worker 的用户需重装新包，否则服务仍只听 127.0.0.1。
```

```text
日期：2026-12-10（续）
变更：修复 Worker 打开终端报 No module named 'winpty'
模块：chaco-worker-desktop, packaging
改动：① 打包环境的 python-env 缺少 pywinpty（bootstrap 里列了但导出环境没有），从本机 conda 复制 winpty 2.0.10（cp311 ABI 兼容）与 winpty.dll 进 site-packages/winpty/，验证 import 通过；② prepare-python-env.js 把 winpty 从 OPTIONAL 移到 REQUIRED，打包时会校验，缺失即失败，避免再次发出没有 PTY 的包；③ 重打 Worker 安装包（NSIS 91.7MB）。
验证：用该环境启动 Worker，POST /v1/panel/terminal/session（opencode、claude）均返回 success=true 与 terminal_id；dsh 仍报缺少交互式 profile（另一问题，需 dsh --from-default-profile tui）。
后续：安装包更新在 installers/；dsh 终端需要用户在 Worker 机器上补一个 TUI profile。
```

```text
日期：2026-12-10（续2）
变更：CLI 探测与唤醒下拉一致性
模块：chaco-worker, chat-ui
改动：① cli_detect._extra_binary_dirs 增加 nvm（%APPDATA%\\nvm 下各 v* 目录）、NVM_HOME/NVM_SYMLINK、Program Files\\nodejs、LocalAppData\\Programs\\nodejs —— 面板从资源管理器启动时 PATH 很薄，原先找不到 nvm 装的 CLI；② 主系统设备面板的「执行器」下拉默认选该设备上报的第一个可用 CLI（此前默认空值，浏览器把第一项 opencode 显示出来却没有实际选中）；设备未上报 CLI 时显示提示并隐藏下拉。
验证：thin PATH 启动 Worker，node-info 仍报告 codex/claude/opencode/deepseek_harness；Worker 安装包重打（NSIS 91.7MB）；chat 前端重建。
后续：主系统展示的 caps 是注册/探测时的缓存，面板显示的是实时探测，两者不一致时点一次「探测」即可对齐。
```

```text
日期：2026-12-10（续3）
变更：Worker 会话独立目录 + 主系统文件管理器面板
模块：chaco-worker, chat-ui, master-api
改动：① terminal_session.open() 的 cwd 改为 <workspace>/sessions/<cli>/<会话id或时间戳>，每个会话一个独立目录；AGENTS.md/CLAUDE.md 规则改为「只可改自己目录，其他 CLI 的 sessions 目录只读可用」；② list_history 改为按 sessions/<cli>/* 列出；③ Worker 新增通用工作区文件接口 /v1/panel/workspace/files|download|delete（限定 workspace 内路径），支持按路径浏览/上传/下载/删除；④ 主系统新增 /api/agent/children/<id>/workspace/browse(+ /download、/delete) 代理；⑤ HelperWorkbenchView 右侧面板改为文件管理器：面包屑 + 上一级、点目录进入、点文件下载、上传到当前目录、删除（文件与空/非空目录）。
验证：主系统端到端实测——browse 根目录/子目录、上传到 sessions/claude/20261210-194124/inbox、下载内容正确、删除成功；open claude 返回 folder=sessions/claude/20261210-194124；history 返回新目录结构。Worker 安装包重打（91.7MB），chat dist 重建。
后续：旧的 temp/cli/* 目录仍在，history 会一并列出，可清理；删除目录为递归删除，前端已二次确认。
```

```text
日期：2026-12-10（续4）
变更：安装包改为 0.1.1，明确覆盖升级（不卸载）
模块：packaging
改动：① chat/package.json、chaco_worker/desktop/package.json、tauri.conf.json、Cargo.toml 版本统一升到 0.1.1，产物文件名带版本号（Chaco Setup 0.1.1.exe / Chaco Worker_0.1.1_x64-setup.exe）；② installers/INSTALL.txt 重写，加「升级：不需要卸载，直接装到原目录」、版本记录与数据保留说明；③ 主系统打包新增 vendor/pywinpty（3MB，含 winpty 2.0.10 与 winpty.dll），prepare-python-env.js 在重建环境后自动合并，解决打包机离线时因缺 pywinpty 导致 prepare 失败。
验证：主系统 dist 成功（227MB，0.1.1），Worker bundle 成功（91.7MB，0.1.1），旧 0.1.0 安装包已从 installers/ 移除。
后续：更新仍为整包下载安装，不做差分；如需增量再做 electron-updater / Tauri updater。
```

```text
日期：2026-12-10（续5）
变更：Worker 面板加 CLI 探测诊断
模块：chaco-worker, panel
改动：① 新增 GET /v1/panel/executors/diagnose，返回 python 解释器、关键环境变量（APPDATA/LOCALAPPDATA/USERPROFILE/PATH/PATHEXT/NVM_HOME）、实际搜索目录列表、四个候选项的 which 结果与最终 detected 列表；② 面板「本机执行器」标题旁增加「诊断」按钮，点击后把探测摘要写入提示条，未探测到时弹窗列出 python 路径与搜索目录。
验证：面板前端构建通过，Worker 安装包重打（91.7MB，22:15 覆盖 installers/）。
后续：等用户升级 0.1.1 后点「诊断」贴回结果，再定位面板拿不到 agents 的原因（可能是服务端检测为空或面板读取字段不匹配）。
```

```text
日期：2026-12-10（续6）
变更：修复面板复制令牌时弹出 BT/下载对话框
模块：chaco-worker-desktop
改动：复制不再走 WebView 剪贴板（`navigator.clipboard` 与 `execCommand` 兜底在打包 WebView 里行为异常，用户反馈点 ⧉ 每次都弹外部下载器窗口）。新增 Tauri 命令 copy_to_clipboard：以无窗口方式启动 clip.exe，把文本写入其 stdin；前端 writeClipboard 改为先调用该命令，失败再退回 navigator.clipboard，彻底移除 textarea+execCommand 分支。
验证：前端构建通过，Tauri bundle 成功（NSIS 91.7MB），installers/ 已更新。
后续：需要用户覆盖安装 0.1.1 后验证 ⧉ 不再弹窗；「诊断」按钮同版本可用。
```

```text
日期：2026-12-10（续7）
变更：修复面板「Worker 地址未配置」导致诊断与主系统探测全失败
模块：chaco-worker-desktop
改动：① workerApi 的 base 在本地模式下改为「settings.workerUrl 或 DEFAULT_WORKER_URL」，不再因空串直接抛错；② loadSettings 合并已保存配置后，强制把 workerUrl 回落为 127.0.0.1:7100（保存值可能为空，此前会覆盖默认值，导致面板连不上自己的服务、主系统探测也拿不到 200）。
验证：面板前端构建通过；Worker 安装包重打（91.7MB），installers/ 已更新。
后续：用户覆盖安装后应先确认设置里地址非空，再把令牌重新复制到主系统（令牌若重新生成过，主系统存的是旧的，会报 worker_auth_failed）。
```

```text
日期：2026-12-11
变更：修复主系统→Worker 探测 502（Windows 系统代理）
模块：master-api, chaco-worker
改动：requests 在 Windows 上会通过 urllib.request.getproxies() 读取注册表里的系统代理（本机是 Clash 127.0.0.1:7897），主系统访问 Tailscale 内网地址时被代理返回 502；curl 不读注册表所以正常，造成「curl 通、系统报 worker_probe_rejected (HTTP 502)」。两侧都改为 trust_env=False + proxies=None 的 Session：server/.../children.py 全部 17 处 Worker 调用、chaco_worker/app.py 全部 13 处 master/本地调用。
验证：禁用代理的 Session 请求 Worker 返回 401（未带令牌）而非 502；重启主系统后登记错误从 worker_probe_rejected(502) 变为 worker_auth_failed（令牌不对才会这样）；Worker 安装包重打 91.7MB。
后续：Worker 机器需装新包，心跳/配对同样不走代理。
```

```text
日期：2026-12-11（续）
变更：修复远程 TUI 连不上（WebSocket 走系统代理）
模块：master-api
改动：master 的 WS 中继使用 websockets.connect 连 Worker，而 websockets ≥14 默认 proxy=True 会读取系统代理（Clash 127.0.0.1:7897），到 Tailscale 内网地址被代理断开，表现为 InvalidMessage / RemoteDisconnected / 握手 500；改为 proxy=None。另将 master/worker 的 requests 会话统一 Connection: close，避免 Hypercorn 关闭空闲 keep-alive 后复用连接报 RemoteDisconnected。
验证：经 master 中继的 WS 收到 {"type":"ready"}；浏览器里 opencode 远程 TUI 正常渲染，工作目录为 Worker 的 sessions/opencode/20261211-212928。
后续：若在另一台机器用浏览器打开主系统，浏览器自身的代理也可能挡住 ws://，需把 Tailscale 网段加进代理排除列表。
```

```text
日期：2026-12-12
变更：Worker 面板新增「打开工作区」入口
模块：chaco-worker-desktop
改动：设置页令牌下方增加工作区路径行 + 打开按钮（▤），Agent 页「本机执行器」标题旁增加「打开工作区」；均调用 Tauri open_shortcut_target 用资源管理器打开 <data_root>/workspace。路径来自 snapshot 的 worker.workspace.root。
验证：面板构建通过，Worker 安装包重打（91.7MB）。
说明：安装版的工作区固定为 %LOCALAPPDATA%\ChacoWorker\workspace，其同级目录不放代码；worker-runtime 与 python-env 在安装目录（resources 下），不在工作区里。
```

```text
日期：2026-12-12（续）
变更：Worker 工作区改为按 CLI 划分（不再按会话）
模块：chaco-worker
改动：_cli_workspace 从 <workspace>/temp/cli/<cli> 改为 <workspace>/sessions/<cli>；terminal_session.open 直接用该目录作为 cwd（同一 CLI 的多次会话共用一个文件夹，续接参数仍按 CLI 记录在 .chaco/cli_sessions.json）；AGENTS.md/CLAUDE.md 规则改为「自己的 CLI 目录可随意读写，兄弟 CLI 目录仅可读/引用，禁止修改」；list_history 改为每个 CLI 一条，folder 指向 sessions/<cli>。
验证：本地 worker 连续两次开 claude，cwd 都是 ...\workspace\sessions\claude；Worker 安装包重打 91.7MB。
遗留：旧版本留下的 sessions/<cli>/<时间戳> 子目录还在，可在该 CLI 目录里手动清；temp/cli 为更早遗留。
```

```text
日期：2026-12-12（续2）
变更：所有 CLI 共享 sessions 作为 cwd，仅靠提示词约束写入范围
模块：chaco-worker
改动：terminal_session.open 的 cwd 改为 <workspace>/sessions（不再进入各自子目录），同时创建 <sessions>/<cli> 作为该 CLI 的写入目录；AGENTS.md/CLAUDE.md 改为按 CLI 生成（打开谁就写谁的规则），内容为「你在 sessions 里工作，可以读任何 CLI 的目录，只能修改 <你的cli>/」；_cli_workspace 保留为写入目录，history 仍指向 sessions/<cli>。
验证：连续 open claude / opencode，cwd 都是 ...\workspace\sessions；sessions/AGENTS.md 内容随当前 CLI 生成（You are `opencode` …）；Worker 安装包重打 91.7MB。
说明：规则文件共用一个位置，后打开的 CLI 会覆盖文本，但每次 spawn 前都会按当前 CLI 重写，运行中的会话已读取过各自版本。
```

```text
日期：2026-12-22
变更：设置 → 模型 增加接口厂商预设（含 OpenCode Go 套餐 / OpenCode Zen 直连）
模块：server-user + chat-settings
改动：
- 新增 server/app/core_tool/core/llm_vendors.py：厂商清单（opencode-go、opencode-zen、deepseek、openai、openrouter、moonshot、zhipu、qwen、siliconflow、gemini、xai、custom），每个含 OpenAI 兼容 Base URL、Key 页面、获取 /models 的地址与回退模型。
- OpenCode Go 用 https://opencode.ai/inference/go/openai/v1（订阅套餐）；OpenCode Zen 用 https://opencode.ai/inference/openai/v1（按量直连）；模型从 zen/go 的 models 接口实时拉取并只保留 chat-completions 方言（Go 20 个、Zen 28 个），因为系统/工具/视觉 LLM 客户端是 OpenAI SDK 的 chat.completions。
- 拉模型请求用 trust_env=False 的 session（绕过 Windows 系统代理）。
- 新增 GET /api/user/llm-vendors、POST /api/user/llm-vendors/models。
- SettingsView 模型页顶部新增「接口厂商」卡片：厂商胶囊（套餐标「套餐」）、点击自动填 Base URL 并拉模型；模型胶囊点选填入 Model Name；可重新「拉取模型」；API Key 仍填原字段，保存仍走原接口（写入 server/.env，重启生效）。
验证：headless Chrome 渲染 /settings?tab=model 出现 12 个厂商胶囊；接口实测 opencode-go 20 个、opencode-zen 28 个实时模型；deepseek 无 Key 时回退常用模型。
说明：Anthropic messages / Responses 等非 chat-completions 方言的模型未列入该入口（客户端是 chat.completions）。
```

```text
日期：2026-12-27
变更：远程工作台文件面板重做（P0 + 多选/新建/重命名/移动）+ CLI 工作区规则按"推荐不强制"重写
模块：chat-ui, master-api, chaco-worker
改动：① 前端 HelperWorkbenchView 删除遗留死代码与无入口的仓库发送 modal（sourcePicker/sessionList/fileSessionId/importArtifact/pushLog/send/pollUntilDone 等约 500 行）；② 文件面板改为：单击选中（多选）、双击进入目录/下载、按钮下载走 fetch+blob（带成功提示）、面包屑分段可点、显示 mtime、目录优先排序、默认隐藏 inbox/storage/temp/AGENTS.md/CLAUDE.md（「内部」勾选显示）、「CLI 目录」快捷跳到 sessions/<cli>；③ 新增工具栏：新建文件夹、重命名（单选）、移动（多选，目标目录 prompt）、删除（多选）；④ 上传冲突：提示 确定=覆盖 / 取消=自动改名，批量逐文件报结果不中断；⑤ Worker 新增 POST /v1/panel/workspace/files/mkdir、/move（含目录防自嵌套、目标存在 409、overwrite），上传支持 conflict=error|overwrite|rename，列表支持 internal=1；⑥ 主系统新增 /workspace/browse/mkdir、/workspace/browse/move 路由并透传 conflict/internal；⑦ 修正「拉取落到收件箱」错误文案（拉取=下载是同一件事）；⑧ terminal_session 的 AGENTS.md/CLAUDE.md 规则文本重写：cwd=sessions、每个 CLI 一个文件夹（多会话共用）、其他 CLI 文件夹和 sessions 内文件视为共享参考资料可直接用、要修改就复制到自己文件夹（明确"惯例，非沙箱"）。
验证：chat 前端构建通过；实测 root 列表默认 ['sessions','README.md']，internal=1 显示 inbox/storage/temp/AGENTS.md/CLAUDE.md；mkdir/上传三次（error→409、overwrite→成功、rename→a (1).txt）/move（成功、目标存在 409、overwrite 成功）/download（README.md 200）/删除目录全部通过。
后续：安装包未重打（源码运行态：主系统 7000、Worker 7100 token devtoken123）。
```
