# 结构改造预研：调度、Worker 与 FloatMD

日期：2026-09-24  
状态：调度首个实施切片已完成；Worker v2 文件任务协议首个切片已完成；FloatMD 轻量化切片已完成；新闻的多方向采集与收集箱入口已实施首个切片。  
范围：本文件记录已核对的现状、目标边界与已实施的兼容约束。

## 结论总览

| 事项 | 现状 | 推荐方向 | 是否可直接开工 |
| --- | --- | --- | --- |
| 智能体调度 | 已落地 `native_direct` / `collaborative` 顶层策略，普通任务 toolkit 直办 | 协作时 toolkit 主持并按需调用 CLI 子任务工具；DAG 留作代码参考而非执行入口 | 首个切片完成，待真实任务验收与 UI 呈现 |
| 新闻 | 已有完整 Source Hub 专题新闻后端与独立 `TopicNewsView` | 多方向独立采集，保留专题 ID 的资料/KB 边界；用户显式收集到统一收集箱 | 首个切片完成，待启动服务做页面闭环验收 |
| Chaco Worker | 已有 Token 保护的主从 HTTP 工作区传输，也可被远端直接要求运行 toolkit | 收敛为主系统维护的、以文件包为中心的辅助桌面节点；Tauri 负责悬浮面板，agent 留在受限本地 sidecar | v2 协议已开工，面板待 Rust 环境就绪 |
| FloatMD | PySide6 + WebEngine + PaddleOCR，功能完整；旧 Tauri 方案已归档 | 不立即全量重写；已将笔记/WebEngine 改为按需创建，后续以实际指标决定是否采用 Tauri 外壳 + Python sidecar | 首个轻量化切片完成 |

---

## 1. 调度：原生直办与协作主管

### 已核对的现状（实施前）

核心代码在 `server/app/core_tool/delegate_agent/`。

- `policy.py` 只识别用户是否显式要求 Codex/Claude 或 peer；默认语义是 `local_external`。
- `planner.py` 的 DAG 节点只接受 `local_external`、`peer` 两类 `mode`；规划提示也要求优先选择外部本地 CLI。
- `orchestrator.py` 把 DAG 的每个 ready node 交给 `DelegateAgentService` 执行；它已有 DAG、进度账本、重试、资源路径冲突检查、反思/replan 和汇总报告。
- `service.py` 已能制作任务包、固定 CLI 会话、读取 CLI 历史，并且已有 child worker 分支。
- `toolkit_runner.py` 能以受权限控制的 `agent_toolkit` 执行任务；`agent_toolkit.tools.tool_manager.ToolManager` 已是扩展 ToolBase 工具的正确入口。

因此并不需要重做 CLI adapter、任务包或历史；需要改变的是**谁拥有主任务，以及外部 CLI 在什么条件下出现**。既有 DAG 编排保留为可选的分析/参考能力，不再承担普通任务的默认执行过程。

### 目标模型

先产出一个独立于执行目标的 `execution_strategy`：

```text
用户任务
  └─ 调度预检 / 路由决策
       ├─ native_direct
       │    └─ agent_toolkit 直接用原生工具完成，直接报告
       └─ collaborative
            └─ agent_toolkit（主管/Steward）主持
                 ├─ 自己用原生工具分析、做可完成的部分
                 ├─ 仅在能力缺口成立时调用 collaboration---delegate_cli
                 ├─ 收取 CLI 的任务包、状态、产物与报告
                 ├─ 用原生工具验收必要证据
                 └─ 输出统一的验收结论与最终报告
```

`execution_strategy` 不能复用当前的 `mode`：

- `execution_strategy` 是产品层决策：`native_direct` / `collaborative`。
- 当前 `mode` 应退到协作内部的执行通道，例如 `local_cli`、后续可保留的 `child`，而不是面向用户的第一层选择。
- `peer` 不再是本调度链的执行通道，也不出现在策略判断或任务包中；既有 peer/资料交换界面不在本切片改动范围内。
- 外部 CLI provider 是主管工具的候选能力，不再是一般任务一开始的直接目的地。

### 决策规则

第一期用“结构化判断 + 用户覆盖”，不要只靠关键词：

1. 明确只需已有原生工具、单一信息查询、文件整理、归类、转存或轻量格式处理：`native_direct`。
2. 代码、PPT/幻灯片、图表/数据可视化、视觉/多媒体，以及需要实质分析、设计、叙事创作或专项审查的交付：`collaborative`。
3. 用户可明确要求协作模式；用户指定某 CLI 只作为协作中优先候选，不绕过 toolkit 主持。
4. 判断不确定时默认 `native_direct`；运行中 toolkit 发现缺口时才升级为协作，升级原因进入报告。

这避免了“为了用智能体而调度智能体”，也保留真正重任务的外部能力。

### 已实现的协作工具契约

新增一个 toolkit ToolBase provider（建议命名 `collaboration`），只在 `execution_strategy=collaborative` 的 runtime context 中注册：

| 工具 | 职责 | 关键限制 |
| --- | --- | --- |
| `collaboration---delegate_cli` | 创建不可递归的 CLI 子任务并返回 task/run id | 只能用启用的 provider；必须填目标、验收标准、读写范围、为什么 toolkit 不能完成 |
| `collaboration---get_result` | 读取本轮已创建 CLI 子任务的结果、产物摘要和选型信息 | 只读，只能读取本次 steward 创建的记录 |

实现时复用 `DelegateAgentService` 的任务包、固定线程、CLI adapter 和报告模板；不要让工具直接拼 shell 命令。该工具必须显式设置 `local_external` 的固定 CLI target，避免再次进入 strategy 路由造成递归。

协作的拆分不预先固化为 DAG：toolkit 先自行推进，只有发现清晰、可独立验收的能力缺口，才即时创建一个或多个 CLI 子任务。保留 planner 只作为“任务理解/子任务建议”的可选参考，不创建默认 DAG、不启动 ready-node 调度、不做 DAG replan 或并行资源锁。

### 已实现边界与后续验收

- Steward 自己必须读取子任务的完成状态、产物 manifest、失败信息和验收标准，再给最终结论；不能把 CLI 的最后一句原样当最终答复。
- 策略与升级理由写入 `selection_meta`；toolkit 的最终回复承担验收与报告责任。下一步可把子任务清单提升为独立 `collaboration_report` 字段。
- 限制最大协作深度为 1、默认最多 3 个顺序 CLI 子任务；CLI 子任务不可再获得 collaboration 工具。
- CLI 子任务仍须声明预计读写范围；第一期按顺序执行，避免在去掉 DAG 后失去并发写冲突控制。
- 保留原 `delegate_agent` HTTP/API 的兼容映射一段迁移期，但前端不再展示“直接选择调度对象”作为默认入口。
- 删除 `delegate_agent` 中 `peer` 的调度分支、peer target inventory 与相关界面入口。`peer_resource.py` 的受控资料交换需单独核对后再处理，不能因名称相同而误删。

### 首个实施切片（已完成）

1. 已定义 `execution_strategy`，支持 `native_direct` 与 `collaborative`，并保留用户显式 CLI 的优先 provider 信息。
2. 普通入口已固定走 `native_direct -> agent_toolkit`；不再根据“像不像代码”自动启动 CLI。
3. 已新增仅协作模式可见的 `collaboration` ToolBase 和固定 CLI 子任务 API。
4. `DelegateAgentService` 主路径已不再调用 orchestrator DAG；旧 planner/orchestrator 文件仅保留为参考。
5. 已删除 delegate 调度内的 peer 执行分支；资料交换相关 `peer_resource.py` 未动。调度面板的策略可视化留待下一步。

---

## 2. 新闻交互

已定位模块：

- 前端：`chat/src/views/TopicNewsView.vue`、`chat/src/api/topicNews.js`、主页 `HomeTopicNewsPanel.vue`。
- 后端入口：`server/app/views/topic_news.py`。
- 采集、去重、推荐、资料包和入库：`server/app/extend_util/source_hub/plugins/topic_news/`。

### 已确认的资料边界

专题资料并不在旧的 `data/topic_news/exports` 目录继续维护。`TopicNewsStorage.exports_dir` 的唯一正式位置是：

```text
data/source_hub/materials/archives/topic_news/<profile_id>/<YYYY-MM-DD>/
```

运行过程的 jobs、cache、indexes 仍在 `data/topic_news/`；这不是用户资料库。`TaskProcessor` 通过 `TopicNewsStorage` 与 `profile_id` 查找专题导出和对应知识库，而非拼接旧路径。因此目录统一后，已存在专题仍按同一 ID 命中原有日报、事件、文章与 KB；不要为了调整新闻界面改动 profile ID 或另建一份资料根目录。

### 首个实施切片（已完成）

1. `TopicProfile.watch_directions` 支持多个可启用方向。每个方向含名称、主题和关键词；旧的 `target_topics/keywords` 仍保留为兼容字段。
2. 采集器按方向分别调用连接器并写入 `watch_direction_id/name` 与 topic tag，随后再在同一专题内归一化、去重、聚类、导出和入 KB。宽泛方向不会把狭窄方向饿死。
3. `TaskProcessor` 的专题识别与本地资料预检改用 `profile.monitoring_terms()`；它同时覆盖旧字段与新方向词，但仍以 `profile_id` 作为资料/KB 边界。
4. `TopicNewsView` 的“画像”和“专题”收敛为一个“关注配置”抽屉：全局目标/兴趣/排除、多个方向和信源/高级项在一处保存。默认回看 72 小时，排序沿用已有的发布时间衰减、来源互证、文章数、重要性与生命周期信号，所以“热门”只表示可解释的多源事件，而不伪造社交热度。
5. 推荐详情增加“收集到资料箱”。它只在用户点击时向 Source Hub 的统一收集箱写入摘要、原文 URL 列表、专题 ID、事件 ID 与日期；自动日报/KB 归档与用户挑选的资料箱保持分层。

待页面闭环验收：启动 7000 后端后，保存一份带两方向的既有专题，跑一次采集；确认两个方向都有标签、旧专题检索仍命中历史资料、单击收集后在 `/source-hub/warehouse?view=inbox` 可见条目。

---

## 3. Chaco Worker：文件交换节点 + 轻量桌面面板

### 已核对的现状

`chaco_worker/` 已不是空壳：

- Python Quart Worker 使用 `chaco-worker/v1`，Bearer Token 鉴权，默认 shell/CLI 关闭。
- 已有 `workspace/temp` 与 `workspace/storage`，支持主机上传、下载、列表，单文件上限 50 MiB。
- 主系统 `delegate_agent/children.py` 和 `/api/agent/children/*` 已能向子机发文件、从子机导入文件到主机 `temp/worker_imports`。
- 但 Worker 仍公开 `/v1/runs`，远端可提交 agent_toolkit 任务；其 toolkit runtime 还允许 `file_system_read_paths=["*"]`。这与“Worker 只经主系统交换文件、维护责任在主系统”的边界冲突。

### 推荐目标边界

```text
主系统（唯一控制平面/维护者）
  ├─ 配对、授权、版本与更新策略
  ├─ 创建任务包和文件 manifest
  ├─ 下发 input 文件包，拉取 output 文件包
  ├─ 保存任务、审计、索引和长期资料
  └─ 不授予 Worker 主系统文件浏览或管理权

Worker 桌面工具（受限数据平面）
  ├─ 只接收主系统授权的 input 文件包
  ├─ 本地 agent 可整机只读观察；要修改的文件必须先复制入 job/work
  ├─ 本地 agent 只可写 job/work 与 job/out
  ├─ 只将 output 文件包发布回主系统
  ├─ 显示连接、传输、任务与本地能力状态
  └─ 不提供 Worker → Worker 通道，也不管理主系统资料
```

网络语义保持“点对点传输”，但第一期建议复用现有 Tailscale 直连 HTTPS 作为底层，不额外引入 WebRTC/公网打洞。它已经具备直接节点到节点链路和配对 Token；协议升级应聚焦文件 manifest、签名与能力收窄，而非另造传输网络。

### 协议调整

将当前远程 REST 的“运行任务”能力改为文件化 job：

1. 主系统生成签名 `job-manifest.json`，其中含 `job_id`、输入文件 SHA-256、允许的输出路径/大小、可选 agent 指令、过期时间与最小 Worker 版本。
2. 主系统把 manifest 和 input 上传 Worker 的受限 `job/<id>/in`。
3. Worker 的本地 agent 保留整机只读能力；只能写 `job/<id>/work` 与 `job/<id>/out`，不能原地修改本机文件，也不得直接访问主系统资料接口。
4. Worker 发布 `result-manifest.json` 和输出文件；主系统校验签名、hash、大小和路径后导入其临时区，再由主系统决定归档。
5. 不提供 Worker-to-Worker 转发；配对、撤销、升级、清理和任务历史都由主系统执行。

迁移完成后应废弃或禁用面向远端的 `/v1/runs*`；`read_paths=["*"]` 保留为整机**只读**权限，写入权限固定为 job sandbox。CLI/shell 仍需主系统 manifest 的显式允许。

### Tauri 桌面工具建议

建议在 `chaco_worker/desktop/` 新建 Tauri 2 + Vue/TypeScript 壳，而不是把 Python UI 继续扩展：

- **Rust 层**：单实例、托盘、开机启动可选、配对凭据安全存储、Tailscale/传输状态、文件 hash、队列与本地 Python sidecar 生命周期。
- **前端面板**：默认常态是一小块今日/近期日程时间线；顶部只切换到“传输”或“Agent”。传输页只有上传、下载队列、重试与最近文件；Agent 页只显示主系统签发的任务、结果与本地能力状态。不提供主系统资料管理界面或第二套日程管理。
- **Python sidecar**：继续承载现有 `agent_toolkit`，只按需启动；通过 loopback IPC 收 job manifest，不能对外开放维护 API。
- **主系统**：新增 Worker card 的版本、在线、文件队列、job 状态和撤销/更新操作；仍是唯一长期数据拥有者。

首期面板可先读取现有 Worker `node-info`、workspace 摘要和 run store，再逐步替换传输协议；不要同时重写网络、agent 和 UI。

### 首个实施切片

1. 已定义并实现 `worker-file/v2` manifest、HMAC 签名、hash/path/过期校验和 job sandbox；有端到端 dry-run smoke test。
2. 已实现主系统 v2 下发、结果签名校验、按 hash 拉回输出；v1 workspace 导入仍兼容。
3. v2 agent 已收紧写入到 `job/work`、`job/out`，整机读取仅为只读观察；旧 `/v1/runs*` 暂保留给已有页面，迁移完成再关闭。
4. 下一切片搭建 Tauri 悬浮壳：默认日程、传输、Agent 三页，连接/侧车健康状态。
5. 完成迁移后再删除 v1 run/工作区的宽权限路径。

---

## 4. FloatMD 是否迁移到 Rust + Tauri

### 已核对的现状

FloatMD 当前是 Windows 优先的 PySide6 工具：无边框置顶、托盘、Markdown 笔记、WebEngine 预览、AI/OCR、识图问答、OCR 后文本翻译，以及连接 Chaco 的对话与日程浮层均已存在。

当前设计文档明确选择 Qt 的理由是 Windows 悬浮窗和 PaddleOCR 同属 Python 运行时；`DESIGN-tauri-v05-archive.md` 是已经放弃的旧 Tauri/Linux 基线。实际大头也不是单纯 Qt：`QWebEngineView` 与 PaddleOCR/模型才是内存、体积和启动成本的主要来源。

### 结论

**值得做 Tauri 技术验证，但不建议现在全量重写。**

单纯把壳从 PySide6 换成 Tauri，不会消除 WebView、截图、OCR、视觉模型调用与本地模型的主要成本，反而会在现有功能完整时制造双栈回归风险。合理路线是“先量化、再渐进”：

1. 先测现有 FloatMD 的空闲、笔记预览、截图、OCR、视觉问答五种状态下的启动时长、常驻内存、安装体积和退出释放。
2. 做一个仅包含悬浮球、托盘、日程只读/创建、截图入口的 Tauri spike，比较空闲成本与 Windows 置顶/拖拽/多屏表现。
3. 若 Tauri 空壳明显更轻，先迁移壳、日程/Chaco HTTP bridge、配置与笔记索引；Markdown 渲染保持 WebView。
4. OCR、视觉识图和 Paddle 继续作为**按需 Python sidecar**，未打开 OCR/识图时不启动；这样才真正降低日常常驻成本。
5. 等同一套交互与安全测试通过后，再决定是否迁移笔记编辑器与预览；不要为了“Rust”迁移已稳定的笔记核心。

可以让 Worker 与 FloatMD 共用 Tauri 的窗口、托盘、设置、sidecar 健康检查和文件 hash 基础设施，但不强行共享产品代码：前者是受控文件节点，后者是个人悬浮工具，权限模型不同。

### 已实施：Qt 懒加载切片

- `floatmd.app` 不再在创建 `QApplication` 前导入 `QtWebEngineWidgets`。
- 默认启动只创建 OrbShell 和托盘；`MainWindow` 仅在点击笔记卫星、托盘“显示/隐藏笔记”，或使用 `--open` / `--open-path` 时创建；其中的 `NotePreview/QWebEngineView` 再延后到首次切换显示模式。
- PaddleOCR 原本已是首次 OCR 时初始化；识图问答和 OCR 文本翻译也都是按操作发起，不增加常驻模型。
- 笔记窗口的移动/缩放保存改由 OrbShell 绑定后的 400ms 去抖处理，退出时仅保存已创建的笔记窗口。
- 完整 FloatMD 测试集已通过（58 tests）；实测本机“仅悬浮球”约 97 MiB 工作集、“编辑笔记”约 120 MiB、“显示预览”约 245 MiB；这可作为是否迁移 Tauri 壳的基线。

### FloatMD 技术验证的验收

- Windows 上保留：无边框拖拽、置顶、托盘、单实例、多屏位置恢复。
- 空闲状态不启动 OCR/Paddle/视觉 sidecar。
- 日程 API 行为与当前 `chaco_schedule.py` 一致：只创建提醒、取消为逻辑取消，不创建主管任务时间线节点。
- 截图传给识图模式、OCR → 文本翻译两条现有流程都有明确的 sidecar/HTTP 边界。
- 用同一机器的实际指标，而不是仅比较安装包大小，决定是否继续迁移。

---

## 推荐推进顺序

1. 先实施调度的 strategy 判定与协作工具接口（不立即迁移前端全部界面）。
2. 确定 Worker 的 v2 文件 manifest 与权限边界，再搭 Tauri 面板空壳。
3. 结合 Worker Tauri 经验做 FloatMD 轻量 spike，并用指标决定是否迁移。
4. 启动后端后验收新闻的多方向采集、专题资料检索和收集箱显式收集闭环。
