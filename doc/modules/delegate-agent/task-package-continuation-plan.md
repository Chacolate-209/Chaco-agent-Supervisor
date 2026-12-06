# 调度任务包续接改造清单

状态：`核心实现与页面人工验收完成`  
日期：`2026-10-30`  
适用范围：主管 `delegate_agent`、本机 toolkit、Codex/Claude/OpenCode/Antigravity/DeepSeek Harness CLI、Intact 调度视图、项目图谱。

## 已确认的不变量

| 项目 | 规则 |
|---|---|
| CLI 实例唯一性 | `conversation_id × agent_slot_id → native_session_id`；同一 provider 可分配多个 `agent_slot_id`。任务包按轮记录执行实例，同一包允许不同 CLI 接续；普通实例不能跨主管会话共享。 |
| 任务包作用 | 任务包负责保存任务事实、材料、当前轮要求和审计记录；CLI 即使中途执行过别的任务，也通过重新读取任务包恢复上下文。 |
| 正常续接 | 已取得原生 session id 后必须使用 CLI 的 resume 命令。不得把“最近消息回填到新进程”当成正常续接。 |
| 异常恢复 | 原生 session 明确失效时，只替换当前实例的 session 并记录原因，不影响同 provider 的其他实例。 |
| 协议归属 | 通用调度协议放在系统维护的强制 Skill 中，不由普通 Skill 推荐决定，也不在每轮提示词中重复展开。 |
| AI 可见文件 | 核心只保留完整任务说明 `TASK.md` 与本轮增量 `CURRENT_TURN.md`；审计快照由系统保存，不增加模型每轮阅读负担。 |
| 调用命令 | 主管给 `delegate_agent` 的 JSON 保持精简；系统可推导的 mode、reason、strategy、run id 等不要求模型填写。 |

## 精简调用契约

### 新任务

```json
{
  "tool": "delegate_agent",
  "query": "开始执行这个任务",
  "package": {
    "title": "任务名称",
    "goal": "最终目标",
    "requirements": [],
    "materials": [],
    "deliverables": [],
    "acceptance": [],
    "constraints": []
  }
}
```

### 继续已有任务

```json
{
  "tool": "delegate_agent",
  "package_id": "pkg-...",
  "query": "本轮需要继续完成或修改的内容"
}
```

### 用户明确指定 CLI

只在用户明确点名时增加一个可选键：

```json
{
  "tool": "delegate_agent",
  "package_id": "pkg-...",
  "query": "继续处理本轮任务",
  "target": "codex"
}
```

约束：

- `package_id` 缺省表示创建新包；存在表示续接旧包，不再额外要求 `action=continue`。
- `operation=execute`、`mode=local_external`、`reason`、`execution_strategy` 由后端默认或推导，不进入主管常规输出。
- 新包的 `package` 只保留七个模型容易理解的字段；`background/scope/assumptions/open_questions` 由主管预检过程吸收到目标、要求和约束，未决问题不得进入执行阶段。
- 如需从旧任务派生新任务，系统内部记录 `source_package_id`；不为常规调用增加 `fork` 键。

## 目标文件结构

```text
data/chaco/supervisor/_tasks/<package_id>/
  TASK.md                         # 稳定的完整任务描述
  CURRENT_TURN.md                 # 当前轮增量要求，原子替换
  work_notes.md                   # 少量、可复用、经证据支持的工作记录
  materials/                      # 本包引用材料
  package.json                    # 系统元数据，不要求模型每轮读取
  turns/
    <turn_id>/
      request.json                # 当轮请求快照
      result.json                 # 当轮机器结果
      artifacts.json              # 当轮产物与验证
```

`CURRENT_TURN.md` 更新前必须把旧内容归档进对应 `turns/<turn_id>/request.json`，防止并发或异常退出丢失历史。

## 改动与验收表

| ID | 层级 | 当前状态 | 需要改动 | 主要位置 | 验收标准 | 状态 |
|---|---|---|---|---|---|---|
| PKG-01 | 标识模型 | `task_id` 与 `package_id` 相同，每次执行都是一个新包 | 拆为稳定 `package_id`、每轮 `turn_id`、每次执行尝试 `run_id` | `delegate_agent/service.py`, `agent_threads.py` | 同一 package 多轮追加记录并允许换实例；不同 package 可分配同 provider 新实例 | 已完成 |
| PKG-02 | 文件布局 | 每次生成 `task_brief.md` 和整套任务文件 | 改为稳定 `TASK.md` + 可替换 `CURRENT_TURN.md`；系统审计移到 `turns/` | `task_packages.py`, `delegate_agent/service.py` | 测试确认第二轮不重写 `TASK.md`，turn_count 正确增加 | 已完成 |
| PKG-03 | 包续接 | 最近结果只作为上下文恢复，完成后的修改仍创建新包 | `package_id` 存在时加载并校验旧包，追加 turn；同一成果增量续用，独立成果另建包 | `task_processor.py`, `delegate_agent/service.py` | 简化 continue 指令测试通过；同会话校验与跨会话拒绝通过 | 已完成 |
| PKG-04 | 包选择 | 主管主要靠“继续/刚才”等短语和进程内 24h 缓存 | 从持久索引给主管提供当前会话最近少量包：id、标题、状态、更新时间 | `agent_threads.py`, `task_processor.py` | 每轮提示注入最多 5 个持久任务包，不依赖进程内关键词缓存 | 已完成 |
| PKG-05 | 工具 JSON | 常规调用要求 operation、mode、reason、strategy 和完整旧任务包字段 | 接收精简契约；系统字段由后端推导 | `supervisor_prompt_v2.py`, `task_processor.py`, `task_io.py` | 新建与续接简化指令专项测试通过 | 已完成 |
| PKG-06 | 协议 Skill | 文件规则、无人值守规则、汇报格式散落在多层提示词 | 新增系统强制 `chaco-delegation-protocol/SKILL.md`，作为唯一协议源 | `delegate_agent/skills/`, `task_packages.py` | 每个 workspace 自动同步同一份协议 Skill | 已完成 |
| PKG-07 | 提示词瘦身 | task brief、agent wrapper、delegate prompt、handshake 重复任务和规则 | 每轮只发送协议路径、package 路径、turn 路径和触发说明 | `delegate_agent/service.py` | 旧 task brief、report template、delegate prompt 生成器已删除 | 已完成 |
| PKG-08 | 结果协议 | 每轮提示要求最终消息输出整份 JSON，终端可读性差 | 机器结果写 `turns/<turn_id>/result.json`；CLI 最终回答保持自然语言 | 协议 Skill、adapter、`service.py` | 前端 TUI 直接显示原生输出；机器结果独立落盘 | 已完成 |
| SES-01 | 会话主键 | 旧实现把 provider 直接当 slot | slot 改为 provider 下的实例 ID；package 持久绑定实例 | `agent_threads.py`, `task_packages.py` | 同会话可有 Codex 1/2；续接 package 回原实例；跨主管禁止共享 | 已完成 |
| SES-02 | Codex 续接 | 默认 `history_backfill`，实际新开进程并回填最近消息 | 默认改为 native resume；使用 `codex exec resume <id> - --json` | config、Codex adapter | 真实两轮烟测同一 ID `01a187c9-71b8-7933-ae07-b1da6b141ce3` 返回 FIRST/SECOND | 已完成 |
| SES-03 | 其他 CLI 续接 | Claude/OpenCode/Antigravity 也默认 history backfill，DeepSeek 才 native resume | 所有 provider 默认改为 native resume；对本机已安装 CLI 做真实烟测 | provider config、各 adapter、session probe | Codex 与 Claude 真实双轮保持同一 session；桌面版 DeepSeek Harness 的 `dsh.cmd` 已识别，headless 新建/续接保持同一 session，但当前缺 `DEEPSEEK_API_KEY`，未完成模型回答；OpenCode/Antigravity 当前未安装 | 已完成（当前环境） |
| SES-04 | 任务切换 | 同来源的多个任务可能误接到最近会话 | package 保存 `agent_slot_id/thread_id/provider_name`；续接时严格回原实例并重读当前 turn | `task_packages.py`、协议 Skill、薄提示生成器 | A→B 新建同来源两个实例；A2 精确回到 A 的原生会话 | 已完成 |
| SES-05 | session 失效 | 可能回填历史或静默新建，状态不清楚 | 只在明确 invalid/not found 时废止并记录 generation/reset reason | `service.py`, `agent_threads.py` | timeout 保留 ID；session not found 清空并写历史，专项测试通过 | 已完成 |
| SES-06 | 并发 | 线程 running/TUI 有部分互斥，但任务包没有轮次锁 | 同一 package 和同一 agent slot 增加运行互斥 | `task_packages.py`, `service.py`, `interactive_terminal.py` | 并发 turn 被拒绝；running/TUI 阻止后台二次进入 | 已完成 |
| API-01 | 任务包记录 | 每次执行一条平级 TaskPackageRecord | 列表按 stable package 聚合，详情返回 turns | `agent_threads.py`, `views/agent.py` | 同任务不再显示为多个平级包 | 已完成 |
| API-02 | 直连跟进 | 旧网页消息输入绕过任务包 | 调度页移除旧消息输入，CLI 统一进入原生 TUI；toolkit 仍走 package turn | API、Intact 调度组件 | 前端旧 chat API 与后端路由均已退出，不兼容测试期旧调用 | 已完成 |
| UI-01 | Intact | 旧页面仅重放解析后的终端事件 | CLI 调度对象直接接入 xterm + PTY，后台运行时锁输入，完成后 resume | `ScheduledAgentThreadPanel.vue`, `NativeCliTerminal.vue` | 真实 Codex TUI 已核对：后台状态只读、完成自动接入、`/exit` 后同 session 重进、切页结束完整进程树；1100×720 与 1920×1080 均无页面溢出 | 已完成 |
| MEM-01 | 项目图谱 | 每个 turn 会映射为重复任务 | 稳定 package 映射一个任务节点，多轮合并报告 | `project_memory/service.py` | task 主键改为 package_id | 已完成 |
| TST-01 | 回归测试 | 缺少稳定包续接和同来源多实例测试 | 新增 package/resume/实例隔离/项目级咨询/并发测试 | `test_stable_task_packages.py`, `test_multi_agent_instances.py`, `test_delegate_consultation.py` | 同来源双实例、跨主管隔离、package 精确续接、咨询历史按主管会话隔离 | 已完成（当前环境） |
| DOC-01 | 文档 | 旧设计仍把任务包定义为“每次调度一条” | 同步 module/todo/change-log 和本清单 | `doc/modules/delegate-agent/` | 本轮核心结构已同步 | 已完成 |

## 调度协议 Skill 最小内容

协议 Skill 只保留稳定规则：

1. 首次接触任务包、切换回来或上下文不确定时读 `TASK.md`。
2. 每轮都读 `CURRENT_TURN.md`，只执行当前轮要求，不擅自扩大完整任务范围。
3. 遵守 workspace、项目原地修改、材料和产物路径边界。
4. 不递归启动 Codex、Claude、OpenCode 等其他智能体 CLI。
5. 无人值守时不等待交互；低风险细节采用最小可逆假设，真正授权/凭据阻塞则精确报告。
6. `work_notes.md` 只记录可复用且有证据的决策、有效做法与经验，不记录普通命令日志。
7. 自然语言结果供用户阅读；机器状态、文件、验证和风险写入当轮结果文件。

每轮薄提示固定为类似内容：

```text
遵循 Chaco delegation protocol v1：<SKILL.md>。
继续任务包 <package_id>，执行 <CURRENT_TURN.md>。
若尚未加载该包、上下文不确定或期间处理过其他任务，先读取 <TASK.md>。
```

## 实施核对顺序

```text
阶段 1：PKG-01～PKG-05      先稳定数据模型与精简工具契约
阶段 2：PKG-06～PKG-08      建协议 Skill 并收掉重复提示词
阶段 3：SES-01～SES-06      恢复真正的一会话一 CLI session
阶段 4：API-01～UI-01       接好直连跟进与前端入口
阶段 5：MEM-01、TST-01      适配图谱并做完整回归
阶段 6：DOC-01              按实际实现关闭文档清单
```

实施期间每完成一项，把状态从 `待实施` 改为 `已完成`，并在验收标准后补实际测试命令或结果文件位置。
