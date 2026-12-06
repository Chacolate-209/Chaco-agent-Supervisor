# distributed-dev 需求分析

## 背景

```text
用户目标 | 快速识别产品意图，拆分功能模块，协调多台主机上的编码智能体建立软件 demo
现有问题 | 普通 delegate-agent 更适合远程交流和资料交换，不适合自由承担多机开发总调度
设计方向 | 单独建立阶段式 distributed-dev 工作台，由用户逐阶段确认产物
```

## 功能需求

```text
ID | 需求 | 验收标准
REQ-001 | 分配前读取主机和智能体清单 | inventory 返回本机 provider、peer、peer.provider_profiles
REQ-002 | 创建开发项目工作区 | job 下自动建立 materials/、outputs/、tasks/
REQ-003 | 按流程推进阶段 | 当前阶段确认后才能进入下一阶段
REQ-004 | 生成阶段产物 | analysis/requirements/design/planning/execution 均有核心 Markdown；summary 生成汇总和最终报告
REQ-005 | 支持修改意见 | 用户提交意见后重写当前阶段产物，并继续等待确认
REQ-006 | 用户确认任务拆分 | plan_draft 只能先生成草案，应用后才写入正式 subtasks
REQ-007 | 分发子任务 | 子任务可单项或批量分发给 local_provider、peer、peer_provider；批量分发需尊重依赖
REQ-008 | 子任务完整返回 | 每项记录 completed/blocked/failed、摘要、产物、文件、命令或问题
REQ-009 | 支持二次调度 | blocked/failed 结果可作为后续新增或重分配子任务依据
REQ-010 | 独立 UI | 不替换 /peer-nodes，只从原页面进入新工作台
REQ-011 | 注入开发规范 | 规划和执行 prompt 要求使用 dev-process-standard 与 dev-documentation-standard
REQ-012 | 提供规范兜底路径 | 智能体找不到内置 skill 时，可读取 data/skills/development-standards/
REQ-013 | 资料分析读取正文 | 小型文本资料直接注入模型上下文，不依赖智能体自行读文件
```

## 阶段产物要求

```text
阶段 | 核心内容
资料分析 | 资料清单、相关模块、已知目标、已知约束、缺失信息、风险、待确认问题
需求确认 | 目标、范围、不做什么、输入输出、用户流程、约束、验收标准、待确认问题
方案设计 | 模块划分、数据结构、接口、前端交互、状态流、错误处理、兼容影响、验证方式
任务拆分 | 产品功能模块、demo 切片、子任务目标、验收、分配目标、依赖、范围、文档同步、验证、风险
执行整理 | 子任务数量、完成数、阻塞数、每项结果、产物、修改文件、问题
结果汇总 | 完成矩阵、产物、文件冲突、验证缺口、阻塞与二次调度建议、最终结论
```

## 非功能需求

```text
ID | 需求 | 说明
NFR-001 | 文档简洁 | 每个阶段只保留核心事实，不写长篇解释
NFR-002 | 可恢复 | job 状态和阶段产物写入 data/distributed_dev/jobs/
NFR-003 | 兼容现有远程连接 | 不破坏 peer chat、peer resource、本机 provider 会话
NFR-004 | 可观测 | 子任务保留状态、目标、时间、结果和错误
NFR-005 | 用户可控 | 每阶段用户确认后才进入下一阶段
NFR-006 | 跨主机可读 | prompt 使用仓库相对路径提示规范位置，不依赖调度端盘符
NFR-007 | 批量分发可控 | 第一版批量分发在后台任务内串行执行，避免并发写 job.json
```

## 范围外

```text
项目 | 原因
自动代码合并 | 第一版风险高，先只回收结果和问题
复杂权限模型 | 先复用 peer 认证
普通聊天调度多机开发 | 已明确交给独立工作台处理
自动拆分直接执行 | 拆分结果必须用户确认
```

## 风险

```text
ID | 风险 | 处理
RISK-001 | 远程 peer 未暴露 provider_profiles | 清单标记未知，不阻塞 peer 级分配
RISK-002 | 子任务执行时间长 | 已支持后台任务队列，后续需持久化任务状态
RISK-003 | 智能体返回格式不一致 | 调度提示要求固定报告，服务端归一化结果
RISK-004 | 阶段文档质量受模型影响 | 用户确认和修改意见作为人工校正入口
RISK-005 | 模型尝试自行读写文件导致变慢或被拒绝 | 阶段文档和拆分草案 prompt 禁止工具调用，只返回结构化内容
```
