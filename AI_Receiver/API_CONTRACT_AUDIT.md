# Android 与主机接口核对

从手机端请求出发，对照主机蓝图注册、视图方法、参数和响应字段。52 处 Retrofit 声明按 HTTP 方法和路径合并为 40 项，另有 4 项直接访问。44 项都有对应路由，其中 37 项由页面或后台服务使用（含兼容回退），7 项没有接到手机操作。路径匹配不保证业务已启用。

## 连接与验证范围

- 设置接受主机名、IP 或 HTTP(S) 地址，默认端口 7000。相对路径基于 `/api/connect/`，以 `/api/` 开头的路径基于主机根地址。调试版允许 HTTP，正式版使用 HTTPS。
- 主机配置 `CHACO_LIFE_INGEST_TOKEN` 时，生活记录写请求需要令牌。手机按主机保存令牌，只向对应主机的 `/api/life/` 发送。文件下载使用独立的授权票据。
- **本机**表示对正在运行的 `127.0.0.1:7000` 做过只读请求。除表中注明的工作台会话列表外，本机检查返回 200。没有连接 Android 设备，未验证手机跨网访问、长时间后台保活或真实多机收发。
- **隔离**表示使用新版主机代码、临时数据或模拟依赖执行[回归测试](../server/scripts/test_mobile_routes.py)。未向真实主机写入样例数据或启动模型任务。**未接入**表示没有手机页面或后台服务调用，保留已有代码。
- 当前主机进程仍在运行旧逻辑。待任务结束并重启主机后，重点复查有历史的工作台会话、设置开关读回、手机上传到待审区。

## 逐项结果

| 手机请求 | 主机处理位置 | 验证方式 | 功能与边界 |
| --- | --- | --- | --- |
| POST `/api/chat/sendMessage` | [chat.py](../server/app/views/chat.py#L444) | 隔离 | 发送消息及会话标识，模拟任务派发。手机检查 task_error |
| GET `/api/chat/conversations` | [chat.py](../server/app/views/chat.py#L248) | 本机 | client_type=all，读取 conversations 和工作区名称 |
| GET `/api/chat/history` | [chat.py](../server/app/views/chat.py#L137) | 本机 | 按 conversation_id 读取 history 中的 user 和 assistant |
| POST `/api/chat/conversation/{conversation_id}/clear` | [chat.py](../server/app/views/chat.py#L192) | 隔离 | 模拟忙碌返回 409，未清除真实记录 |
| GET `/api/agent/workspace/browse` | [agent.py](../server/app/views/agent.py#L1361) | 本机 | 按 path 浏览目录，返回 parent 和 directories |
| PUT `/api/agent/conversations/{conversation_id}/workspace/` | [agent.py](../server/app/views/agent.py#L1342) | 隔离 | 提交 workspace_dir，成功后才切换，失败显示主机原因 |
| POST `/api/life/ingest` | [life.py](../server/app/views/life.py#L107) | 隔离 | 相册传 multipart 文件，速记传 JSON 文本。未运行 OCR |
| GET `/api/life/status` | [life.py](../server/app/views/life.py#L194) | 本机、隔离 | 读取处理状态及统计 |
| GET `/api/life/batches/{batch_id}` | [life.py](../server/app/views/life.py#L203) | 未接入 | 按批次查询处理进度，当前只读取总体状态 |
| GET `/api/life/timeline` | [life.py](../server/app/views/life.py#L259) | 本机、隔离 | 按 date 读取 nodes |
| GET `/api/life/timeline/badges` | [life.py](../server/app/views/life.py#L244) | 本机 | 按起止日期读取日历标记 |
| GET `/api/life/timeline/{item_id}` | [life.py](../server/app/views/life.py#L313) | 隔离 | 按日期和条目 ID 读取 node |
| POST `/api/life/timeline` | [life.py](../server/app/views/life.py#L290) | 隔离 | 创建条目，验证启用令牌后缺少令牌返回 401 |
| PUT `/api/life/timeline/{item_id}` | [life.py](../server/app/views/life.py#L338) | 隔离 | 兼容更新，手机仅在 PATCH 返回 405 或 501 时回退 |
| PATCH `/api/life/timeline/{item_id}` | [life.py](../server/app/views/life.py#L338) | 隔离 | 常规更新，未覆盖计划条目联动取消 |
| DELETE `/api/life/timeline/{item_id}` | [life.py](../server/app/views/life.py#L374) | 隔离 | 按日期和 ID 删除临时条目 |
| GET `/api/connect/account/daily-records` | [connect/food.py](../server/app/views/connect/food.py#L290) | 未接入 | 旧账目明细 |
| GET `/api/connect/account/statistics` | [connect/food.py](../server/app/views/connect/food.py#L348) | 未接入 | 旧账目统计 |
| GET `/api/connect/thresholds` | [connect/session.py](../server/app/views/connect/session.py#L96) | 本机、隔离 | 旧进程缺少 time_trigger_enabled，新版读回已验证 |
| POST `/api/connect/thresholds` | [connect/session.py](../server/app/views/connect/session.py#L108) | 隔离 | 使用模拟配置管理器验证支出阈值和时间触发开关的保存与读回 |
| GET `/api/connect/getDailyReport` | [connect/session.py](../server/app/views/connect/session.py#L160) | 未接入 | 旧日报查询，日报通知单独走事件流 |
| DELETE `/api/connect/deleteAccountData/{id}` | [connect/display.py](../server/app/views/connect/display.py#L10) | 未接入 | 旧账目删除 |
| POST `/api/connect/save_schedule_tracking` | [connect/session.py](../server/app/views/connect/session.py#L171) | 隔离 | 记录 duration_seconds 和 complete_schedule，追踪记录进入报告素材 |
| GET `/api/connect/schedules/overview` | [connect/food.py](../server/app/views/connect/food.py#L119) | 本机、隔离 | 读取 today、upcoming、overdue 和 last_wake |
| POST `/api/connect/schedule/{id}/complete` | [connect/food.py](../server/app/views/connect/food.py#L83) | 隔离 | 完成测试日程 |
| POST `/api/connect/schedule/{id}/cancel` | [connect/food.py](../server/app/views/connect/food.py#L95) | 隔离 | 取消测试日程 |
| POST `/api/connect/schedule/{id}/retry` | [connect/food.py](../server/app/views/connect/food.py#L107) | 隔离 | 仅失败的代理任务可重试，普通日程返回 409，未实际重跑任务 |
| POST `/api/connect/receive_data` | [connect/food.py](../server/app/views/connect/food.py#L37) | 隔离 | 通过 date 和 affairs 创建提醒，确认时间线标记 |
| POST `/api/workspace/mobile/upload` | [workspace.py](../server/app/views/workspace.py#L1595) | 隔离 | multipart 上传到临时待审目录。验证成功、空文件、超限和不支持的类型 |
| GET `/api/workspace/mobile/download` | [workspace.py](../server/app/views/workspace.py#L1650) | 隔离 | 用 path 和 ticket 下载测试文件 |
| POST `/api/workspace/mobile/download-authorize` | [workspace.py](../server/app/views/workspace.py#L1615) | 隔离 | 模拟登录校验，用 path 和 password 换取真实测试票据 |
| GET `/api/agent-workbench/profiles` | [agent_workbench.py](../server/app/views/agent_workbench.py#L60) | 本机 | 角色列表为空，实际使用需已配置并绑定 CLI 的角色 |
| GET `/api/agent-workbench/runs` | [agent_workbench.py](../server/app/views/agent_workbench.py#L248) | 本机 | 按角色、会话和条数读取 runs |
| POST `/api/agent-workbench/runs` | [agent_workbench.py](../server/app/views/agent_workbench.py#L394) | 隔离 | 提交消息，synchronous=false，模拟异步执行并验证 202 |
| GET `/api/agent-workbench/runs/{run_id}` | [agent_workbench.py](../server/app/views/agent_workbench.py#L434) | 未接入 | 本机按 ID 查询成功，手机通过列表轮询 |
| POST `/api/agent-workbench/runs/{run_id}/stop` | [agent_workbench.py](../server/app/views/agent_workbench.py#L415) | 隔离 | 模拟停止任务，reason=user_requested |
| GET `/api/agent-workbench/conversations` | [agent_workbench.py](../server/app/views/agent_workbench.py#L299) | 本机、隔离 | 旧进程有历史时返回 500，补齐上下文截断函数后隔离测试通过 |
| GET `/api/workspace/mobile/overview` | [workspace.py](../server/app/views/workspace.py#L1545) | 本机 | 读取工作区概览 |
| GET `/api/workspace/mobile/files` | [workspace.py](../server/app/views/workspace.py#L1550) | 本机 | library 和 temp 两个范围均可读取，支持目录、条数和搜索参数 |
| POST `/api/workspace/mobile/archive` | [workspace.py](../server/app/views/workspace.py#L1610) | 未接入 | 主机明确返回 403，归档仅允许在桌面操作 |
| GET `/api/chat/sse` | [chat.py](../server/app/views/chat.py#L33) | 本机 | client_id 和 client_type=mobile，确认聊天事件流握手和首包 |
| GET `/api/connect/mobile-events` | [connect/food.py](../server/app/views/connect/food.py#L266) | 本机 | 带 client_id，确认通知事件流握手和首包 |
| GET `/api/connect/` | [connect/food.py](../server/app/views/connect/food.py#L32) | 本机 | 发送前检查主机可达性，返回 Chat Get! |
| GET `/api/agent-workbench/avatars/{type}/{filename}` | [agent_workbench.py](../server/app/views/agent_workbench.py#L48) | 静态、单测 | 已按主机根地址拼接头像路径，无已配置角色可验证图片加载 |

## 未启用、旧功能与待确认项

- 主页已移除“安排今天的日程”“查找工作区文件”“整理一份工作小结”三个入口。日程、文件和任务对话功能保留。手机消息走任务队列。
- 旧餐食识别页已下线。旧账目和日报查询无页面调用，通知里的旧记账入口改为速记。语音按钮仍是占位。
- 时间触发偏好和支出阈值可保存。当前启动流程中未找到消费时间开关来主动发起聊天的任务，也未发现定时刷新调用支出告警检查。没有启用这两项自动化。
- 工作台与文件区还有重复的旧 ApiService 声明，时间线仍走现有调用，另有未接入的 LifeRepository。主页的 loadHistoryByDate 和 loadTodayHistoryWithCallback 属于未调用的本地历史逻辑。本次保留。
- 主机临时区列表的筛选范围比仅限已登记传输文件更宽，可能展示其他暂存工作文件。本次未更改可见范围和授权策略，建议单独确认手机应看到哪些目录。
