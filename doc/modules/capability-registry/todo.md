# capability-registry 待办

状态：`设计中，不急于实现`

## 近期（文档与边界）

- [x] 需求与设计文档落在 `doc/modules/capability-registry/`
- [x] 现有配置 → 画像草稿字段对照（`source-field-mapping.md`）
- [x] 与 `delegate-agent` module 交叉引用
- [ ] 与 `agent-dispatch` 文档交叉引用（实现前）
- [ ] 确认注册数据落盘路径与现有 config 的单一真相源策略

## 中期（结构，仍可不碰 task_processor）

- [x] Work Profile / Selection Brief / 草稿门禁（见 design + mapping）
- [x] CLI skills / MCP / toolkit 草稿同步流程（逻辑，见 mapping §9）
- [x] 实施路径：复用能力中心/peer-settings（`implementation-plan.md`）
- [ ] 规划 `delegate_agent` 配置如何挂到注册项下（可随 Slice 1–3 编码时定）

## 实现切片（见 implementation-plan.md）

- [x] Slice 1：Profile Store + sync + selection-brief API（**不含 peer**）
- [x] Slice 2：CapabilityManageView / PeerNodeConfigView 画像字段接线
- [x] Slice 3：delegate 自动选型读 brief（task_processor 不扩技能路由；仅 local CLI）
- [x] Slice 4（局部）：TaskOut 带 selection_reason / selected_capability_id（peer 不走 brief）
- [x] 联调脚本：`server/scripts/scenario_capability_org_sim.py`（selection + live LLM routing / mock tools）
- [ ] 真机 CLI provider 端到端（本机无 CLI 时可继续用 mock）

## 明确延后

- [ ] 桌面应用深度自动化
- [ ] 复杂多能力自动编排
