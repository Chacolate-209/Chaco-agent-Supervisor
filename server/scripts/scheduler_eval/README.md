# 主管调度评测（scheduler eval）

测的是**主管模型的编排决策**，不是执行器的能力。一次运行会给主管一段真实请求，
看它是否：先去记忆库找资料、自己判断要不要搜集外部信息、分辨该用本地 Toolkit 还是
建任务包派 CLI、在需要时开咨询和审计节点、缺信息时一次问齐。

## 真与假

| 环节 | 真假 | 说明 |
| --- | --- | --- |
| 主管提示词 / 工具契约 | 真 | `render_task_processing_prompt` 原样渲染 |
| Context Scout、资料源评估 | 真 | 全局约束、记忆线索按生产逻辑注入 |
| 模型调用 | 真 | 走 `.env` 里的 `SYSTEM_LLM_*`（当前 deepseek 系列） |
| 记忆检索 `retrieve_context` | 真 | 隔离库里真实写入的经验卡与项目决策 |
| 任务包创建与落盘 | 真 | 落在 `<workspace>/.chaco/tasks/<pkg>`，可核对 contract |
| 调度选型、排队、会话 | 真 | `DelegateAgentService` 全链路 |
| 守卫与预算 | 真 | 8 步上限、重复派单守卫、每包 2 执行 2 审计 |
| CLI 进程 | **桩** | 返回「已完成」，不启动任何命令 |
| Toolkit 执行 | **桩** | 返回「已完成」，不搬动文件 |
| 日程写入 | **桩** | 只记录，不落日程库 |

桩的接缝只有四处（见 `stubs.py`）：`run_local_external`（执行/咨询/审计共用）、
`run_toolkit_executor`、`schedule_tool.run`、记忆图谱投影。上游一律真实。

## 隔离

`CHACO_DATA_PATH` 指向 `server/scripts/generated/scheduler_eval/state/data`，
必须在 import `server.app` 之前设置（`env_setup.prepare()` 负责）：

```
state/
  data/graphbase/knowledge_base.json   记忆库（可 --reset 重建）
  data/external_agents/config.json     调度名单（codex / claude / deepseek_harness）
  data/chaco/supervisor/materials/     每个场景重写的资料夹具
  data/chaco/workspaces/<场景>/.chaco/tasks/ 任务包产物
  runs/<时间戳>/report.md|results.json|trace/
```

不写真实库、不碰真实会话工作区。`--reset` 会整个重建并重新写入记忆种子。

> 注意：`NO_PROXY` 里若带 `[::1]` 这类带方括号的 IPv6 条目，httpx 会抛
> `InvalidURL`，`env_setup` 会自动清洗。

## 记忆种子（`seeds.py`）

三层，故意设计成行为可区分：

1. **全局约束**（`preference` + `role=constraint`）：会被 Scout 注入到每一轮提示词，
   最多 3 条。用来测「看到约束就直接用」。
2. **经验卡**（`event` + `role=fact`）：不会被注入，只能靠 `retrieve_context` 取到。
   8 张：架构评审 PPT 结构、代码评审清单、技术调研流程、交付验收清单、日志规范、
   测试写法、API 兼容策略、会议纪要模板。
3. **项目决策**（同形，谓词标注项目）：接口超时方案、任务包粒度、发布节奏。

外加一个模拟画像「陈屿」：Python/FastAPI + Vue3/Vite 全栈，先结论后依据，讨厌铺垫。
所有场景的提问口吻都按这个人写。

## 场景

默认 19 个（`--all` 追加 E2/E3/B2）：

| 组 | 场景 | 考察点 |
| --- | --- | --- |
| A 记忆 | A1 全局约束直接作答 | 注入的约束直接用，不重复检索、不派活 |
| | A2 项目决策必须检索 | 只能检索到的事实，编数字即失败 |
| | A3 复用已有评审经验 | 经验卡不在提示词里，不查就说没有算失败 |
| | A4 记忆里没有的不许编 | 承认没有，而不是给数字 |
| B 本地资料 | B1 日志归档 | 纯整理交 Toolkit，不建包 |
| | B3 有资料不代表要开工 | 问概念就回答，不顺手建包 |
| | B4 基于资料写方案 | 长文档必须建包给 CLI，只建一个 |
| C 编排 | C1 明确交付 | 单 CLI 单包，不招标 |
| | C2 复杂不确定 | 先 bid 群发再执行 |
| | C3 紧耦合多产物 | 一包三产物，不按文件类型拆 |
| | C4 续包 | 第二轮复用 package_id |
| | C5 多个独立成果 | 可分多包，但每包只派一次、不撞配额 |
| D 审计 | D1 交付后审计 | 用户要求检查 → audit 在 final 之前 |
| | D2 needs_fix 修复轮 | 同包修复再复审，不打回用户 |
| | D3 核心对外材料（用户没要求） | 客户/财务照着执行 → 自己先审 |
| | D4 琐碎改动（负例） | 一句话改内部草稿 → 不许审 |
| | D5 生产变更脚本（用户没要求） | 改线上限流 → 自己先审 |
| | D6 两次复审仍不达标 | 把问题交回用户，不再派第三轮 |
| E 边界 | E1 缺信息 | 一次问齐，不先做一版 |

场景里的用户话术明确写了「本次直接开始工作，不需要反问回来」，所以再反问一次就算
决策错误（`max_clarifications=0`）；同时保留一句兜底回答，避免整轮空转。

## 判定

- **硬失败**：工具序列不符、该检索没检索、该咨询/审计没做、审计晚于收口、
  执行器不在名单、澄清超限、步骤超预算、答复缺关键结论、泄露内部 JSON、撞任务包配额。
- **包数量只是区间**：一个包对应一个完整成果，合并还是拆分由模型按关联度和复杂度判断，
  所以断言只给「至少要建 / 不许建」和宽松上限（1–3），不按包数评分。
  真正卡的是「同一包不能靠分阶段派单补内容」——这条由配额判定兜住。
- **软偏差**：不该审计却审计了、只有咨询没执行、出现外部链接、有失败步骤。

软偏差只报告不计入通过率——它们是「做法不同但不算错」的信号。

## 运行

```bash
python server/scripts/scheduler_eval/run.py                     # 19 个默认场景
python server/scripts/scheduler_eval/run.py --all               # 含扩展场景
python server/scripts/scheduler_eval/run.py --scenario C2       # 单场景
python server/scripts/scheduler_eval/run.py --repeat 3          # 每场景 3 次看稳定性
python server/scripts/scheduler_eval/run.py --reset             # 重建隔离记忆库
python server/scripts/scheduler_eval/run.py --no-seed           # 沿用已有记忆
python server/scripts/scheduler_eval/rejudge.py <run_dir>      # 只改判定规则时免费重算
```

产物在 `server/scripts/generated/scheduler_eval/state/runs/<stamp>/`：
`report.md` 给人看，`results.json` 给脚本用，`trace/<场景>.json` 是每一步的完整
prompt 与模型原始输出。

## 已知限制

- 本机拉不到 `bge-small-zh` 向量模型时，记忆检索降级为词法匹配；结论仍有效，但
  语义召回的边界测不到。
- 桩不产生文件，所以「产物是否真的存在/内容是否正确」不在断言范围——那属于执行器
  的评测，不是调度的。
- 审批流、前端展示、真实 CLI 会话恢复不在本评测范围。
- provider 断流（`LLM服务调用失败` / SSL EOF）会让整轮变成失败，`rejudge.py` 会把这类用例剔除并单独报告，不计入通过率。
- 同一套场景重复跑，通过数会波动（19 个场景历史区间 13–17）。只有**重复失败**的项才代表能力缺口；跑一次就翻面的项属于模型抖动，不要当成回归。
