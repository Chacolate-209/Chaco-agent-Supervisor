# distributed-dev 方案设计

## 设计摘要

```text
目标 | 快速识别产品意图并编排多主机建立软件 demo
入口 | /distributed-dev 页面和 /api/distributed-dev/*
状态 | job.workflow_stage + job.stage_artifacts + subtasks
依赖 | 复用 delegate-agent 的 peer/provider 清单与分发能力
```

## 模块边界

```text
模块 | 职责
distributed-dev | 阶段流程、阶段产物、任务拆分、子任务目标、状态跟踪、结果回收
delegate-agent | peer 连接、认证、资料交换、本机 provider 调用
frontend-ui | 远程开发工作台页面、阶段确认、文件打开和状态展示
```

## 工作区结构

```text
路径 | 内容
job.json | job 状态、阶段状态、草案、子任务、事件
materials/ | 用户导入的需求、代码、日志、截图、参考文件
outputs/ | 阶段产物 Markdown
tasks/ | 后续保存子任务独立资料或结果
```

## 数据模型

```text
对象 | 核心字段
Job | job_id, title, goal, status, workflow_stage, stage_artifacts, standard_skills, plan_drafts, subtasks, result_aggregation, final_report
StageArtifact | stage, label, status, path, updated_at, confirmed_at, raw_result
Inventory | collected_at, local_node, targets, hosts
PlanDraft | draft_id, summary, assumptions, subtasks, risks, validation_plan, source_provider
Subtask | subtask_id, title, objective, acceptance, target_id, target_kind, provider_name, peer_id, status
Result | completion_status, summary, outputs, files_changed, files_created, commands, blockers, recommended_next_steps
BackgroundTask | task_id, kind, job_id, status, metadata, result, error
```

## 后台任务队列

```text
项目 | 说明
实现 | 进程内 ThreadPoolExecutor
适用 | 阶段产物生成、修改意见重写、拆任务草案、单项子任务分发、批量分发
查询 | GET /api/distributed-dev/background-tasks/<task_id>
恢复 | 前端进入 job 后读取 /jobs/<job_id>/background-tasks，发现 queued/running 则继续轮询
并发 | 同一 job 同时只允许一个 queued/running 后台任务
限制 | 服务重启后内存任务状态丢失；后续可改为持久化队列
```

## 同步端点保护

```text
项目 | 说明
同步端点 | generate, revise, plan-drafts, dispatch, dispatch-batch
保护方式 | 包装到 control lane，再调用 distributed-dev service
主要目的 | 兼容旧调用和调试调用，避免同步生成或分发卡住 API/UI
前端默认 | 工作台继续使用 async 接口和后台任务轮询
队列拒绝 | 返回 503 server_busy，调用方稍后重试
```

## 阶段状态

```text
阶段顺序 | materials -> analysis -> requirements -> design -> planning -> execution -> summary
not_started | 尚未生成或整理
pending_confirm | 已生成产物，等待用户确认
aggregation_ready | summary 阶段已生成结果汇总，等待生成最终报告
confirmed | 用户已确认
workflow_stage | 当前可操作阶段
```

阶段约束：

```text
规则 | 说明
只能处理当前阶段 | 已确认阶段不能回退处理，未来阶段不能跳过处理
非资料阶段必须有产物 | analysis/requirements/design 确认前必须生成 Markdown；summary 必须先生成最终报告
任务拆分不能直接确认 | 必须应用 plan_draft，应用后进入 execution
执行阶段确认前 | 所有子任务必须返回 completed/blocked/failed，并先生成 execution report
汇总阶段确认前 | 依次生成 aggregation、final，只有 final pending_confirm 后可确认
```

## 流程

```text
步骤 | 动作 | 输出
1 | 创建 job | job.json + materials/outputs/tasks/
2 | 打开 materials/ 并放入资料 | 用户文件
3 | 确认资料导入 | workflow_stage=analysis
4 | 生成资料分析 | outputs/01-materials-analysis.md
5 | 用户确认或提交修改意见 | workflow_stage=requirements
6 | 生成需求文档 | outputs/02-requirements.md
7 | 生成设计文档 | outputs/03-design.md
8 | 生成拆分草案 | outputs/04-task-plan.md + plan_draft
9 | 用户选择草案项并应用 | subtasks + workflow_stage=execution
10 | 批量或单项分发子任务并回收结果 | subtask.result + tasks/<subtask_id>/result.json
11 | 整理执行结果 | outputs/05-execution-report.md
12 | 汇总多主机结果和缺口 | outputs/06-aggregation-report.md
13 | 生成最终报告 | outputs/07-final-report.md
```

## 多主机结果汇总

```text
输入 | 内容
子任务结果 | completed/blocked/failed、summary、outputs、files_changed、files_created、commands、blockers
阶段产物 | 需求、设计、任务拆分、执行报告
工作区文件 | outputs/、tasks/ 和子任务产物路径
```

```text
输出 | 说明
完成矩阵 | 子任务、目标主机、状态、产物、验证结果
成果与冲突 | 子任务产物、文件变更、多个子任务登记同一文件的冲突
阻塞与二次调度 | blocked/failed 归因和建议分配
验证缺口 | 未跑测试、缺少环境、需要人工验收的内容
最终报告输入 | 汇总结果、阻塞、冲突、验证缺口和二次调度建议
```

当前输出文件：

```text
outputs/06-aggregation-report.md | 确定性汇总：完成矩阵、产物、冲突、验证缺口、阻塞和二次调度建议
outputs/07-final-report.md | 最终报告：执行结论、风险缺口、产物索引和后续任务
tasks/<subtask_id>/result.json | 每个子任务的结构化返回快照
```

## 最终报告缺口记录

```text
默认 | distributed-dev summary 不包含内置审核步骤
demo 模式 | 在最终报告中记录风险、验证缺口和二次调度建议
成品化缺口 | 作为后续人工或单独任务处理，不在当前流程内自动审查
```

当前实现：summary 阶段只生成确定性结果汇总和最终报告；不再自动生成额外审核报告。

## 工作台显示

```text
顶部状态 | 当前阶段、可分配目标、子任务完成/异常、文件数、后台任务
左侧流程 | 阶段状态、项目创建、项目列表
中间工作区 | 阶段操作、流程进度、资料文件、草案、阶段产物和修改意见
右侧清单 | 本机/远程主机、智能体状态、工作区文件、子任务状态
交互原则 | 不增加额外流程按钮；只强化当前阶段、可用目标和执行结果的可读性
```

## 阶段文档生成

```text
来源 | 内容
job | 标题、目标、资料摘要、计划摘要
materials/ | 文件清单；小型文本/Markdown/JSON 等资料正文会直接内联
前序产物 | 已确认或已生成的阶段 Markdown
当前产物 | 修改意见模式下作为重写依据
用户意见 | 修改意见文本
```

规划 provider：

```text
当前实现 | Claude provider
认证方式 | 默认依赖 CLI 登录态，不强制 API key
失败处理 | provider 不可用时写入 fallback 内容和风险
工具限制 | 阶段文档和拆分草案 prompt 明确禁止模型调用工具、读写磁盘，只返回结构化内容
```

## 开发规范注入

```text
项目 | 说明
内置 skill | dev-process-standard, dev-documentation-standard
兜底目录 | data/skills/development-standards/
job 字段 | standard_skills
prompt 规则 | 先使用已加载 skill；找不到时读取当前仓库下 data/skills/development-standards/*/SKILL.md
跨主机规则 | 不硬编码调度端盘符；调度端绝对路径只作为参考
```

规划、阶段文档和子任务执行 prompt 都要包含规范要求：

```text
dev-process-standard | 阶段确认、需求分析、设计、实施、验证、交付
dev-documentation-standard | 功能模块拆分、doc/ 文档结构、change-log、简洁记录
```

## 拆分草案

```text
字段 | 说明
summary | 拆分策略摘要
assumptions | 关键假设
subtasks | 按产品功能模块拆分的草案子任务，用户确认后才写入正式子任务
risks | 执行前风险
validation_plan | 总体验证计划
```

草案子任务：

```text
字段 | 说明
temp_id | 草案内临时 ID
title | 子任务标题
objective | 要完成的具体工作
acceptance | 验收标准
target_id | 建议目标，来自 inventory
depends_on | 依赖的 temp_id
scope | 涉及模块或文件范围
expected_outputs | 代码或 demo 产物、必要文档、验证结果
validation | 可执行命令、构建、接口烟测或人工验收方式
parallel_group | 可并行组
risk | 子任务风险
```

## 子任务报告格式

```text
字段 | 说明
completion_status | completed / blocked / failed
summary | 做了什么，结果是什么
outputs | 产物路径、patch、说明或可复制结果
files_changed | 修改过的文件
files_created | 新增文件
commands | 执行过的命令和结果
blockers | 无法完成的原因、缺失资料、需要主机处理的问题
recommended_next_steps | 建议的二次调度动作
```

## 子任务分发任务包

```text
目标类型 | 处理方式
local_provider | distributed-dev 构造 TaskIn，再调用 delegate_agent_service.run_sync(mode=local_external)
peer | distributed-dev 构造 TaskIn，再调用 delegate_agent_service.run_sync(mode=peer)
peer_provider | 同 peer，并在 task_input.meta.target_provider 指定远端 provider
```

任务包内容：

```text
文件 | 来源
task_brief.md | 子任务目标、验收、工作区规则、阶段上下文
task_request.json | TaskIn、runtime_context、inventory 摘要和调度请求
final_report_template.md | 外部智能体最终报告格式
workspace/ | 外部智能体交付文件默认目录
```

资料收集：

```text
job.json | 总任务状态和子任务状态
outputs/*.md | 已生成阶段文档和汇总文档
materials/ | 小于 2MB 的 md/txt/json/yaml/csv/html/css/js/ts/py/vue 文件
tasks/<subtask_id>/result.json | 重试或二次调度时的历史结果
```

结果处理：

```text
1 | delegate-agent 返回 delegate_result、delegate_report 和 task_package。
2 | distributed-dev 从 report 中归一化 completion_status、summary、outputs、files_*、commands、blockers。
3 | partial 被归为 blocked。
4 | completion_status 不明确时，根据 CLI 调用 success 决定 completed 或 failed。
```

## UI 设计

```text
区域 | 内容
顶部 | 当前项目、当前阶段、刷新清单、打开项目文件夹、返回远程交流
左侧 | 阶段流程、项目创建、项目列表
中部 | 当前阶段主操作、阶段产物预览、修改意见
右侧 | 工作区文件、子任务执行状态和单项分发
按钮策略 | 每阶段一个主操作；确认按钮只在满足阶段条件后可用
后台状态 | 长任务显示后台任务 kind/status，完成后刷新 job、文件和产物
规划阶段 | 主按钮应用已选草案；已有草案时提供重新生成任务计划入口，不应用旧草案
汇总阶段 | 主按钮按状态依次执行：汇总执行结果、生成最终报告
执行阶段 | 主按钮优先批量分发当前 pending 且依赖已完成的子任务；没有可分发项时刷新状态
```

## 决策

```text
ID | 决策 | 原因
DEC-001 | 调度前必须生成 inventory | 防止模型不知道可用主机和智能体
DEC-002 | 阶段产物要用户确认 | 避免模型一次性错误推进
DEC-003 | 修改意见只重写当前阶段 | 保持流程可控
DEC-004 | 拆分草案不直接执行 | 用户需要确认范围和目标
DEC-005 | 同一 job 后台任务串行执行 | 避免多个长任务并发写同一个 job.json
DEC-006 | UI 独立页面，不替换 peer chat | 保留原远程交流场景
DEC-007 | 本机 provider 默认不要求 API key | 支持已登录 Claude/Codex CLI
DEC-008 | 规范 skill 放入 data/skills/development-standards/ | 远程或本机智能体没导入 skill 时仍可读取规范
DEC-009 | 拆分按产品功能模块，不按目录机械拆分 | demo 工作流需要围绕可演示能力推进
DEC-010 | 第一版使用进程内后台队列 | 先解决 API/UI 阻塞，后续再做持久化和并行调度
DEC-011 | demo 阶段不内置审查报告 | 当前目标是快速收口 demo 执行结果，已知不足和验证缺口写入最终报告
DEC-012 | 空草案不能进入执行阶段 | 避免规划失败后生成无子任务的卡死 job
DEC-013 | 批量分发先串行执行可用子任务 | 当前后台队列同一 job 串行，先保证状态和依赖可控，后续再做真正并行
DEC-014 | 同步慢端点也必须进入 control lane | 防旧接口或调试调用绕过 async 队列导致后端事件循环卡住
DEC-015 | 子任务分发复用 delegate-agent 任务包 | 统一资料准备、CLI 权限、产物目录和报告格式
DEC-016 | peer_provider 用 task_input.meta.target_provider 传递目标 | 保证远端按用户分配的 provider 执行
```
