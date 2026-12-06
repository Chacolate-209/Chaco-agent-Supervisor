# agent-dispatch 实施计划

## 已完成

```text
ID | 任务 | 验收标准 | 状态
TASK-001 | 旧 team active work 后台化 | deliver/run 提交后台任务并返回 accepted/queued，不同步等待完整执行 | 已完成
TASK-002 | team ops 锁等待拆分 | proposal/precheck/apply 不在 team_lock 内等待模型或慢调用 | 已完成
TASK-003 | control lane 拒绝处理 | 队列满时 run 写入 failed，并返回 server_busy | 已完成
TASK-004 | 旧团队 workflow 默认实现清理 | 旧页面、旧视图和旧 teamwork 后端包不再存在，旧 teams API 返回 410 | 已完成
TASK-005 | 统一能力中心页面 | capability-manage 内用弹窗承载 Skill 创建、Skill 导入和 MCP 注册，保留旧路由兼容 | 已完成
TASK-006 | Skill Builder 保存 Skill 包 | builder commit 只保存包，使用时导入 work_dir/skills | 已完成
```

## 后续任务

```text
ID | 任务 | 说明
NEXT-001 | agent-workbench 后台任务持久化 | 服务重启后恢复或明确终止未完成 run
NEXT-002 | 继续排查通用执行慢调用 | workspace/skills/mcp 中的同步慢调用后续按按钮路径审查
NEXT-005 | 能力测试流程 | 对 Skill、MCP、内置工具提供轻量验证入口和状态记录
NEXT-006 | MCP 可用性和角色引用说明 | 能力中心显示 MCP 连接/工具状态，角色授权仍跳转 /agent-management 处理
```
