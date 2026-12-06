# distributed-dev 实施计划

## 当前阶段

```text
阶段 | 目标 | 状态
第一阶段 | 后端任务存储、inventory、子任务分发骨架、前端入口 | 已完成
第二阶段 | 阶段式工作台、阶段产物、修改意见、任务拆分草案 | 已完成
第三阶段 | 异步执行、结果汇总、最终报告和二次调度建议 | 已完成
第四阶段 | 工作台状态展示、主机清单、任务和文件可读性优化 | 已完成
```

## 已完成

```text
ID | 任务 | 验收标准 | 状态
TASK-001 | 创建模块文档 | module/design/api/todo/requirements 齐全 | 已完成
TASK-002 | 实现 inventory 服务 | 返回本机 provider、peer、peer.provider_profiles | 已完成
TASK-003 | 实现 job/subtask 存储 | data/distributed_dev/jobs/ 可保存和读取 | 已完成
TASK-004 | 实现子任务分发 | local_provider/peer/peer_provider 可写回结果 | 已完成
TASK-005 | 注册后端 API | /api/distributed-dev/* 可访问 | 已完成
TASK-006 | 新增前端工作台入口 | /peer-nodes 进入 /distributed-dev | 已完成
TASK-007 | 支持 CLI 登录态 | Claude/Codex 不强制 API key | 已完成
TASK-008 | 拆分草案数据结构 | job.json 保存 plan_drafts 和 latest_plan_draft_id | 已完成
TASK-009 | 拆分草案 API/UI | 生成、选择、应用草案 | 已完成
TASK-010 | 阶段式工作台 | 按资料、分析、需求、设计、拆分、执行、汇总推进 | 已完成
TASK-011 | 阶段产物文件 | outputs/ 下生成阶段 Markdown | 已完成
TASK-012 | 修改意见 | 可重写当前阶段产物 | 已完成
TASK-013 | 流程保护 | 只能处理当前阶段，确认前检查产物和子任务状态 | 已完成
TASK-014 | 规范 skill 兜底目录 | data/skills/development-standards/ 保存流程和文档规范 | 已完成
TASK-015 | 调度 prompt 注入规范 | 阶段文档、拆分草案、子任务执行均提示使用规范 | 已完成
TASK-016 | 小型资料正文注入 | materials/ 下小型文本资料会内联给阶段模型 | 已完成
TASK-017 | demo 拆分烟测 | 个人物品借还管理 Demo 生成 4 项功能模块子任务 | 已完成
TASK-018 | 后台任务队列 | 阶段生成、修改意见、拆分草案、单项分发不阻塞 API/UI | 已完成
TASK-019 | 前端后台轮询 | 工作台启动后台任务后轮询状态，完成后刷新 job 和产物 | 已完成
TASK-020 | 规划阶段流程修正 | 草案可重新生成，空草案或无效选择不能推进到执行阶段 | 已完成
TASK-021 | 子任务结果快照 | 每个子任务结果写入 tasks/<subtask_id>/result.json | 已完成
TASK-022 | 多主机结果汇总 | summary 阶段生成完成矩阵、产物、冲突、验证缺口和二次调度建议 | 已完成
TASK-023 | 最终报告 | summary 阶段基于结果汇总生成最终报告，不自动二轮修复 | 已完成
TASK-024 | 批量分发可执行子任务 | execution 阶段按依赖检查 pending 子任务并后台串行分发 | 已完成
TASK-025 | 同步慢端点保护 | generate/revise/plan/dispatch/batch 同步端点进入 control lane，旧调用不阻塞事件循环 | 已完成
TASK-026 | 工作台状态概览 | 页面显示当前阶段、可用目标、子任务异常、文件数和后台任务 | 已完成
TASK-027 | 主机/智能体清单显示 | 页面直接展示本机/远程主机及可分配智能体状态 | 已完成
TASK-028 | 任务与文件显示优化 | 子任务状态标签、目标摘要、材料文件和产物路径不撑破布局 | 已完成
TASK-029 | 子任务分发复用 delegate-agent 任务包 | local_provider/peer/peer_provider 均通过 delegate_agent_service.run_sync 分发；结果中保留 task_package | 已完成
TASK-030 | 外部 CLI workspace 写入权限 | Codex/Claude 默认命令允许写 delegate workspace，产物不落项目根目录 | 已完成
TASK-031 | peer_provider 目标透传 | task_input.meta.target_provider 传到远端入站委托，避免远端走 auto | 已完成
```

## 后续任务

```text
ID | 任务 | 说明
NEXT-001 | 持久化后台队列 | 服务重启后恢复任务状态，支持更可靠的长任务
NEXT-002 | 草案编辑能力 | 用户可直接调整草案子任务内容和目标
NEXT-003 | 验证流水线 | 按模块自动运行测试、构建和静态检查
NEXT-004 | Codex 规划 schema | 增强 Codex 结构化返回稳定性
NEXT-005 | 成果合并建议 | 从子任务产物生成可执行的合并建议或 patch 清单
NEXT-006 | 二次调度执行 | 根据 blocked/failed 建议一键创建下一轮子任务
NEXT-007 | 真正并行批量分发 | 按 parallel_group 并发执行，并持久化每项运行状态
NEXT-008 | 执行 demo 子任务 | 将本次拆分草案应用为正式子任务，并用 local-claude/local-codex 分步执行
NEXT-009 | 队列状态持久化 | control lane 和 distributed-dev 后台任务重启后可恢复或明确失败
NEXT-010 | 远程双节点分发回归 | peer.enabled 和远端 allowInbound 打开后，测试 peer_provider 子任务端到端执行
```

## 验证计划

```text
检查项 | 方法
后端语法 | python -m compileall server/app/core_tool/distributed_dev/service.py server/app/views/distributed_dev.py
前端构建 | cd chat && npm run build
服务层烟测 | 临时目录创建 summary 阶段 job，连续生成汇总和最终报告
流程保护 | 非当前阶段处理返回 400；无产物确认返回 400
页面烟测 | Electron 或构建产物加载 /distributed-dev
真实分发 | local-claude/local-codex 通过 CLI 登录态执行只读子任务
批量分发 | 临时目录模拟依赖链，确认已完成依赖后继续分发，缺失依赖被跳过
```

## 当前阻塞

```text
ID | 内容 | 影响 | 处理建议
B-005 | 后台任务状态只在进程内保存 | 服务重启后任务状态丢失 | 后续改持久化队列
B-006 | Codex 返回结构不如 Claude 稳定 | 复杂输出可能提取不全 | 增加 Codex schema 或更严格字段规则
B-007 | 草案只能选择应用，不能逐项编辑 | 分配目标或范围不准时需要重新生成 | 增加草案编辑 UI
B-008 | control lane 是进程内队列 | 进程重启后正在执行的同步保护任务不会恢复 | 后续统一做持久化任务状态
B-009 | 当前远程 peer 未开启 | 本次只完成协议和本机 CLI 回归，远程双节点需后续接入真实节点验证 | 打开远程节点后补端到端测试
```
