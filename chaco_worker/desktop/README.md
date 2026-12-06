# Chaco Worker Desktop

Tauri 2 + Vue 的轻量悬浮壳。收起时是 250×170 的角色显示舱；展开后在其下接出受屏幕底边约束的信息舱，提供主系统同步日程、受控文件传输、快捷入口、截图工具和 Agent 页。Markdown 阅读器源码位于上级 `apps/floatmd/`，由本地 Worker 服务按需启动。

## 两种发行形态

面板不再在运行时判断自己是谁，而是构建成两个固定形态：

| 形态 | 构建 | 产物 | 界面 |
| --- | --- | --- | --- |
| 主系统面板 | `npm run bundle:host` | `chaco-panel-host.exe` / `Chaco 主系统面板` 安装包 | 日程、文件仓库、快捷入口、工具 |
| 独立 Worker | `npm run bundle:worker` | `chaco-worker-standalone.exe` / `Chaco Worker` 安装包 | 日程、传输、快捷入口、Agent、工具、设置 |

- 主系统面板由主系统启动器用 `CHACO_DESKTOP_PANEL_URL` / `TOKEN` 拉起，停靠在主页；它不启动本地 Worker 服务，也没有传输 / Agent / 设置页。
- 独立 Worker 单独安装，启动/守护本地 Worker 服务，负责与主系统配对；它没有主系统文件仓库页。
- Chaco 自带的一体化面板由 `chat/scripts/prepare-worker-panel.js` 复用 Worker 构建，复制成 `chaco-worker-integrated.exe`。

面板代码不再读取 `CHACO_DESKTOP_MODE`；模式在前端构建时通过 `PANEL_MODE=host|worker` 固定，Tauri 也分别使用 `tauri.conf.json` 和 `tauri.host.conf.json`。

## Agent 页

节点不再内嵌 agent 内核，任务交给本机已安装的 CLI（`dsh` / `codex` / `claude`）。Agent 页是两个默认收起的折叠节点：

- **本机 CLI**：本机执行器（设为默认 / 打开终端）、唤起 CLI、协同任务。
- **主节点角色**：从主系统快照读取角色，选择一个角色发送消息；消息经 Worker 转给主系统，由该角色的固定会话执行。子节点只看到主节点角色，不提供本地角色管理。

同一个区域还有「允许主系统签发的任务调用本机 CLI」开关，默认关闭；打开后主系统签名的 `worker-file/v2` 任务才会在本机执行（写入 `data/worker/panel-config.json`）。

## 本机 Worker 服务

面板会先探测设置的 Worker 地址（默认 `http://127.0.0.1:7100`）：

- 端口已在监听 → 直接使用（**手动启动的服务不会被抢，也不会被停**）
- 没在监听且「自动启动本机 Worker」开启 → 按顺序尝试启动：
  1. 面板可执行文件同目录的 `chaco-worker.exe` / `chaco-worker`
  2. `CHACO_WORKER_PYTHON`（或 `python`）`-m chaco_worker`，源码 checkout 或 `CHACO_WORKER_PYTHONPATH` 指向的目录
  3. `py -3 -m chaco_worker`
- 启动时传入设置里的 Worker 地址与令牌；进程意外退出后按 3s 起指数退避重启（上限 60s）
- 关闭面板或退出应用时会停掉它自己拉起的服务
- 服务日志写在应用数据目录的 `worker-service.log`

前端依赖及生产构建已验证。安装 Rust stable MSVC 工具链后可运行：

```powershell
cd chaco_worker/desktop
npm install
npm run tauri dev
```

窗口展开、收起由 Rust 调整原生窗口高度，并按显示器工作区底边留出边距；Vue 只负责内容与卡片渲染。面板不会占用 Windows 任务栏：左键单击系统托盘中的 Chaco Worker 图标可找回面板，右键菜单可切换显示或退出；关闭面板时只会隐藏到托盘。终端由 Worker 按探测到的绝对路径启动，面板不传命令行。
