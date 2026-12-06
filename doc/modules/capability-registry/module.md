# capability-registry 模块概览

## 模块

- 名称：`capability-registry`
- 功能边界：为调度/执行侧维护「可注册工作能力」目录；每项由用户参与维护**适合做什么的工作画像**，供模型选型，而不是仅列出可调用入口。
- UI 部分：`待定（配置/管理页）`
- 状态：`设计中（未实现）`
- 负责人：项目维护者
- 最后更新：2026-07-16

## 职责

- 登记可调用能力：CLI 智能体、MCP、skill 相关能力、后续网页应用等。
- 为每个注册项维护**工作画像**：适用场景、已有功能说明、约束与风险、与同类能力的关系。
- 同步或挂载子能力清单（如 CLI 侧已配置的 skills、MCP tools 摘要）。
- 支持用户对**同类能力**设置偏好排序，供选型时加权。
- 向调度模块输出「选型用摘要」（给模型读），不向主管层暴露底层 invoke 细节。

## 非职责

- **不**实现在 `task_processor` / task-router 内直接对接各 AI。
- **不**替代资料收集（Source Eval、file/web/knowledge）。
- **不**替代 `confirmed_task_package` 的需求澄清。
- **不**在第一阶段解决桌面应用深度自动化。
- **不**让主管模型自由发明未注册能力。

## 与现有模块关系

```text
模块 | 关系 | 说明
task-router | 上游 | 只下发任务书/执行意图；不维护注册画像
agent-dispatch | 相关执行面 | workspace 工具环、skill、MCP 运行时；能力卡片可引用其工具/skill
delegate-agent | 相关执行面/重构对象 | 已覆盖本机 CLI provider 与 peer 的部分调用；长期应纳入统一注册与画像，而非仅 provider 开关
agent-workbench | 可选 UI 入口 | 管理与调试可挂工作台或独立设置页
distributed-dev | 消费方候选 | 多机编排可读取注册能力与偏好，但不定义画像 schema
```

## 代码路径（Slice 1 已落地）

```text
路径 | 用途 | 说明
server/app/core_tool/capability_registry/ | store/sync/brief/service | 仅本机工作画像；拒绝 peer
server/app/views/capability_registry.py | /api/capability-registry/* | HTTP API
data/capabilities/work_profiles/entries/ | JSON 条目 | 不使用 peer_agents 目录
doc/modules/capability-registry/ | 本文档 | 统一文档入口
```

**明确不包含**：`peer` 主机交流、资料交换、远程 chat；该方向独立，未定方案前不并入本模块。

## 文档

| 文件 | 用途 |
| --- | --- |
| `requirements-analysis.md` | 需求与问题定义 |
| `design.md` | 结构设计与分阶段方案 |
| `source-field-mapping.md` | 现有 provider/skills/MCP → 画像草稿字段对照 |
| `implementation-plan.md` | **如何完成功能**：复用能力中心/peer 管理页，Slice 实施路径 |
| `module.md` | 本概览 |
| `todo.md` | 实施待办 |
