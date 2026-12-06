# distributed-dev API

## 接口

```text
方法 | 路径 | 用途
GET | /api/distributed-dev/inventory | 获取本机和远程主机/智能体清单
GET | /api/distributed-dev/jobs | 列出调度任务
POST | /api/distributed-dev/jobs | 创建调度任务
GET | /api/distributed-dev/jobs/<job_id> | 获取任务详情
PUT | /api/distributed-dev/jobs/<job_id> | 更新任务目标或摘要
GET | /api/distributed-dev/jobs/<job_id>/workspace | 获取 job 工作区路径和文件列表
POST | /api/distributed-dev/jobs/<job_id>/files/read | 读取 job 内文件
POST | /api/distributed-dev/jobs/<job_id>/files/open | 用系统方式打开 job 内路径
POST | /api/distributed-dev/jobs/<job_id>/files/reveal | 用系统文件管理器定位 job 内路径
POST | /api/distributed-dev/jobs/<job_id>/stages/<stage>/generate | 生成或整理当前阶段产物
POST | /api/distributed-dev/jobs/<job_id>/stages/<stage>/generate-async | 后台生成或整理当前阶段产物
POST | /api/distributed-dev/jobs/<job_id>/stages/<stage>/revise | 按修改意见重写当前阶段产物
POST | /api/distributed-dev/jobs/<job_id>/stages/<stage>/revise-async | 后台按修改意见重写当前阶段产物
POST | /api/distributed-dev/jobs/<job_id>/stages/<stage>/confirm | 确认当前阶段
POST | /api/distributed-dev/jobs/<job_id>/plan-drafts | 兼容接口：生成拆任务草案
POST | /api/distributed-dev/jobs/<job_id>/plan-drafts/async | 后台生成拆任务草案
GET | /api/distributed-dev/jobs/<job_id>/plan-drafts/<draft_id> | 获取拆任务草案
POST | /api/distributed-dev/jobs/<job_id>/plan-drafts/<draft_id>/apply | 应用草案为正式子任务
POST | /api/distributed-dev/jobs/<job_id>/subtasks | 新增子任务
PUT | /api/distributed-dev/jobs/<job_id>/subtasks/<subtask_id> | 更新子任务
POST | /api/distributed-dev/jobs/<job_id>/subtasks/<subtask_id>/dispatch | 分发子任务
POST | /api/distributed-dev/jobs/<job_id>/subtasks/<subtask_id>/dispatch-async | 后台分发子任务
POST | /api/distributed-dev/jobs/<job_id>/subtasks/dispatch-batch | 批量分发当前可执行子任务
POST | /api/distributed-dev/jobs/<job_id>/subtasks/dispatch-batch-async | 后台批量分发当前可执行子任务
POST | /api/distributed-dev/jobs/<job_id>/subtasks/<subtask_id>/result | 手动回写子任务结果
GET | /api/distributed-dev/background-tasks/<task_id> | 查询后台任务状态
GET | /api/distributed-dev/jobs/<job_id>/background-tasks | 查询 job 后台任务列表
```

## stage 值

```text
stage | 说明
materials | 资料导入
analysis | 资料分析
requirements | 需求确认
design | 方案设计
planning | 任务拆分
execution | 分发执行
summary | 结果汇总
```

## 阶段接口约束

```text
规则 | 返回
只能处理当前 workflow_stage | 400
非资料阶段确认前必须有 pending_confirm 产物 | 400
planning confirm 不直接允许 | 400，需 apply plan_draft
execution confirm 前必须所有子任务返回终态并生成执行报告 | 400
summary confirm 前必须完成 aggregation -> final，且 final 为 pending_confirm | 400
job 不存在 | 404
同一 job 已有 queued/running 后台任务 | 400
```

## StageArtifact 状态

```text
status | 说明
not_started | 未生成
pending_confirm | 已生成可确认产物
confirmed | 已确认
aggregation_ready | summary 已生成 outputs/06-aggregation-report.md
generating | 后台生成中
```

## 后台任务响应

```text
字段 | 说明
task_id | 后台任务 ID
kind | stage_generate / stage_revise / plan_draft / subtask_dispatch / subtask_dispatch_batch
job_id | 归属 job
status | queued / running / completed / failed
metadata | stage、subtask_id 等轻量上下文
result | completed 后写入 job、artifact、draft、subtask 或 result
error | failed 时的错误信息
```

第一版后台队列为进程内状态；服务重启后任务状态不会恢复。同一 job 同时只允许一个后台任务，避免并发写 `job.json`。

## Workspace 响应

```text
字段 | 说明
root | job 根目录
materials | 资料目录
outputs | 阶段产物目录
tasks | 子任务资料目录
files | job 内文件和目录列表
```

## Job 中的规范字段

```text
字段 | 说明
standard_skills.base_dir | 规范 skill 兜底目录，当前为 data/skills/development-standards
standard_skills.skills[].name | skill 名称
standard_skills.skills[].relative_path | 当前仓库相对路径
standard_skills.skills[].dispatcher_path | 调度端参考绝对路径，跨主机只作参考
result_aggregation | summary 第一步的确定性结果汇总
review_report | 历史兼容字段，新流程不再自动生成
final_report | summary 第二步的最终报告摘要
```

## Stage Generate 请求

```json
{
  "instruction": "补充边界条件",
  "extra_instruction": "只保留核心事实"
}
```

说明：

```text
materials | 标记资料待确认
analysis/requirements/design | 调用规划 provider 生成 Markdown
planning | 生成 plan_draft，并写 outputs/04-task-plan.md
execution | 所有子任务终态后，写 outputs/05-execution-report.md
summary | 第一次写 outputs/06-aggregation-report.md；第二次写 outputs/07-final-report.md
```

## Stage Revise 请求

```json
{
  "instruction": "删掉暂不做的自动代码合并，补充手动验收标准。"
}
```

## Job 创建请求

```json
{
  "title": "优化远程调度模块",
  "goal": "让多台主机协作完成开发任务",
  "context_summary": "现有 peer 连接已配置，先做后端骨架和 UI。"
}
```

## PlanDraft 请求

```json
{
  "instruction": "先做后端，再做前端；只使用当前可用 provider。"
}
```

## ApplyPlanDraft 请求

```json
{
  "selected_temp_ids": ["T1", "T2"],
  "overwrite_existing": false
}
```

说明：

```text
selected_temp_ids | 为空时应用草案内全部子任务；不为空时只应用命中的草案子任务
校验 | 草案无子任务、选中项不存在或最终新增子任务为 0 时返回 400，不推进 workflow_stage
```

## Subtask 请求

```json
{
  "title": "实现任务清单接口",
  "objective": "读取本机与远程 provider 清单并返回给前端",
  "acceptance": "GET /api/distributed-dev/inventory 返回 hosts 和 targets",
  "target_id": "local-codex",
  "target_kind": "local_provider"
}
```

`target_kind` 可用值：

```text
local_provider | 本机 provider
peer | 远程主机自动 provider
peer_provider | 远程主机下的指定 provider
```

## Subtask Dispatch 内部结果

分发接口对外仍返回子任务结果；内部执行已统一经过 `delegate-agent` 任务包。

```text
字段 | 说明
delegate_agent_response | delegate-agent 原始响应快照
distributed_dev_target | target_id、target_kind、provider_name、peer_id
result.report | 外部智能体报告字段
result.task_package | task_dir、task_brief_path、request_json_path、report_template_path、workspace_dir
```

`peer_provider` 会把目标 provider 写入 `task_input.meta.target_provider`，远端入站委托据此调用本机 `claude`、`codex` 或其他启用 provider。

## Batch Dispatch 请求

```json
{
  "subtask_ids": ["ddsub-xxx", "T2"],
  "retry_blocked": false,
  "max_tasks": 20
}
```

说明：

```text
subtask_ids | 可选；为空时检查所有子任务；可填 subtask_id 或草案 temp_id
retry_blocked | false 时只处理 pending；true 时允许重新分发 blocked/failed
max_tasks | 单次最多分发数量，范围 1-50
依赖规则 | planning.depends_on 全部 completed 才会分发；缺失或未完成会记录 skipped
执行方式 | 第一版在一个后台任务内串行执行，后续再做真正并行
```

## Result 请求

```json
{
  "completion_status": "completed",
  "summary": "已完成接口和基础验证",
  "outputs": ["server/app/views/distributed_dev.py"],
  "files_changed": ["server/app/core_tool/distributed_dev/service.py"],
  "files_created": [],
  "commands": ["python -m compileall server/app/core_tool/distributed_dev server/app/views/distributed_dev.py"],
  "blockers": []
}
```

记录或分发子任务结果后，服务会写入 `tasks/<subtask_id>/result.json`，供汇总和最终报告读取。

## Summary 输出

```text
文件 | 内容
outputs/06-aggregation-report.md | 完成矩阵、产物、文件冲突、验证缺口、阻塞和二次调度建议
outputs/07-final-report.md | 执行结论、风险缺口、产物索引和后续任务
```

## Provider 可用性

```text
字段 | 说明
status=available | provider 已启用，命令存在，requiredEnv 未缺失
metadata.missing_env | requiredEnv 缺失项；默认 Claude/Codex 为空
requiredEnv | 可配置强制环境变量；为空时允许 CLI 登录态运行
```
