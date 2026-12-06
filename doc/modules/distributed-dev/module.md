# distributed-dev 模块概览

## 职责

```text
项目 | 内容
模块名 | distributed-dev
目标 | 快速识别产品意图，拆分功能模块，协调智能体建立软件 demo
边界 | 清点主机和智能体；生成阶段文档；拆分功能模块；分发子任务；回收结果；支持二次调度
非目标 | 不替代 /peer-nodes 远程交流；不处理普通资料交换；当前不自动合并代码
UI | /distributed-dev 远程开发工作台，从 /peer-nodes 增加入口进入
```

## 流程阶段

```text
阶段 | 用户确认内容 | 产物
资料导入 | materials/ 已放入资料 | 无固定文件
资料分析 | 资料分析报告可用 | outputs/01-materials-analysis.md
需求确认 | 需求、范围、验收标准可用 | outputs/02-requirements.md
方案设计 | 模块、接口、状态流可用 | outputs/03-design.md
任务拆分 | 拆分草案已应用为正式子任务 | outputs/04-task-plan.md
分发执行 | 子任务均返回 completed/blocked/failed，执行报告可用 | outputs/05-execution-report.md
结果汇总 | 多主机汇总和最终报告可用 | outputs/06-aggregation-report.md, outputs/07-final-report.md
```

## 核心能力

```text
能力 | 说明
资源清单 | 读取本机 provider、已连接 peer、peer.provider_profiles；provider_profiles 包含精简 skills 摘要用于任务分配参考
项目工作区 | 每个 job 建 materials/、outputs/、tasks/
阶段文档 | analysis/requirements/design 使用规划 provider 生成 Markdown；summary 按汇总、最终报告收口
修改意见 | 用户提交意见后重写当前阶段产物
任务拆分 | 基于目标、前序文档、inventory 生成 plan_draft，用户选择后应用；inventory 只保留 skill 名称和短摘要，不注入完整 SKILL.md
子任务分发 | 分发给 local_provider、peer、peer_provider；执行阶段主按钮可批量分发当前可执行子任务
结果回收 | 子任务必须记录 completed/blocked/failed、成果、文件、命令或问题
后台队列 | 阶段生成、修改意见、拆分草案、单项分发可后台执行并轮询状态
结果汇总 | 汇总多主机子任务产物、阻塞、验证缺口、文件冲突、二次调度建议和最终结论
规范注入 | prompt 要求执行智能体使用开发流程和文档规范；找不到 skill 时读取 data/skills/development-standards/
```

## 2026-06-09 子任务执行约定

```text
项目 | 当前实现
分发入口 | distributed-dev 不再直接调用 run_local_external 或 run_peer_request
统一执行层 | delegate_agent_service.run_sync
任务包 | data/chaco/current_work/delegate_tasks/<subtask_id>/
参考资料 | job.json、阶段产物、summary 产物、materials/ 小型文本文件
结果快照 | data/distributed_dev/jobs/<job_id>/tasks/<subtask_id>/result.json
目标类型 | local_provider、peer、peer_provider
```

执行边界：

```text
1 | distributed-dev 负责资料、计划、拆分、目标选择、状态和汇总。
2 | delegate-agent 负责把子任务包装成外部智能体可执行的任务包。
3 | 外部 CLI 智能体负责实际执行，并把交付物写入 delegate workspace。
4 | blocked/failed/partial 结果会回到 distributed-dev，用于二次调度。
```

## 主要文件

```text
路径 | 说明
server/app/core_tool/distributed_dev/service.py | 阶段状态、任务存储、清单生成、子任务分发和结果整理
server/app/views/distributed_dev.py | distributed-dev API
chat/src/views/DistributedDevView.vue | 阶段式远程开发工作台
chat/src/api/distributedDev.js | 前端 API 封装
data/distributed_dev/jobs/ | job 工作区和 job.json
data/skills/development-standards/ | 调度智能体可读取的开发流程和文档规范副本
```

## 当前状态

```text
状态 | 阶段式工作台和后台任务队列第一版已实现
已实现 | 资料导入、阶段产物、修改意见、草案拆分、草案重新生成、应用草案、单项分发、批量分发、执行整理、结果汇总、最终报告、后台轮询、规范 skill 兜底路径注入
待扩展 | 持久化队列、草案编辑、统一验证流水线、自动合并建议、二次调度执行入口
```
