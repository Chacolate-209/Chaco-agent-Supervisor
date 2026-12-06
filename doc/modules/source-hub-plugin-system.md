# 信源插件系统设计

> 目标：信源从"四个写死的频道"变成"可按需安装的插件"。
> 安装一个 zip 即得到一个信源；依赖随包安装；卸载即移除；新建走统一脚手架。

## 1. 现状

| 项 | 现状 | 限制 |
|---|---|---|
| 插件发现 | 只扫 `server/app/extend_util/source_hub/plugins/` | 不能运行时安装/卸载 |
| 清单 | `manifest.json`（plugin_id/entry/api_version/ui…） | 没有依赖、动作 schema、宿主版本约束 |
| 依赖 | 全局 `requirements-source-hub.txt` | 装一个插件会污染所有插件 |
| 启用状态 | `data/source_hub/registry.json` 的 `enabled/disabled` | 没有 API/UI |
| 前端 | `SOURCE_CHANNELS` + `CHANNEL_COMPONENTS` 写死 | 新插件没有入口 |
| UI | `ui.mode=builtin`，固定 Vue 路由 | 装上的插件无法展示 |

插件协议本身是好的：`SourceHubPlugin` + `action_*` + `PluginActionResult`，动作是通用的，所以"通用插件页"可做。

## 2. 插件包结构

```text
my_channel/
  manifest.json
  plugin.py                # class Plugin(SourceHubPlugin)
  requirements.txt         # 可空；装到插件私有目录
  README.md
  actions.json             # 可选：动作名、表单字段、说明，供通用 UI 渲染
  tests/test_plugin.py     # 可选
```

`manifest.json` 在现有字段上增加：

```json
{
  "plugin_id": "my_channel",
  "name": "我的信源",
  "version": "0.1.0",
  "api_version": "1",
  "entry": "plugin:Plugin",
  "kind": "source_channel",
  "enabled_by_default": true,
  "builtin": false,
  "dependencies": ["requests>=2.31", "feedparser>=6"],
  "min_host_version": "0.1.0",
  "permissions": ["net:example.com"],
  "actions": [
    {"name": "collect", "label": "采集", "fields": [{"name": "query", "type": "text", "required": true}]}
  ],
  "ui": {"mode": "generic"}
}
```

- 安装包只允许**声明式 UI**（`actions.json` / `actions`），不执行远程 JS。
- `dependencies` 与 `requirements.txt` 二选一，前者优先。

## 3. 安装位置与加载

```text
data/source_hub/
  plugins/<plugin_id>/            # 用户安装的插件（持久化，升级不覆盖）
  plugin_deps/<plugin_id>/        # pip --target 依赖
  plugin_state/<plugin_id>.json   # installing/ready/failed + 日志尾部
  registry.json                   # enabled/disabled（沿用）
```

- 注册表扫描两个根：内置 `.../source_hub/plugins/` + 用户 `data/source_hub/plugins/`。
- **内置优先**：`plugin_id` 与内置冲突时拒绝安装（或只允许同 id 升级，内置版本随应用升级）。
- 加载用户插件：
  - 把 `plugin_deps/<id>` 插入 `sys.path`；
  - 用 `importlib.util.spec_from_file_location` 以包形式加载 `plugin.py`（支持 `from .x import`）；
  - `on_load()` 失败 → 标记 `error`，不影响其他插件。
- 卸载：`on_unload()` → 移除 `sys.modules` 前缀 → 删除插件目录、deps、状态文件 → 重载注册表。

## 4. 安装 API（统一入口）

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/source-hub/plugins` | 列表（含 `source=builtin/installed`、`status`、版本） |
| POST | `/api/source-hub/plugins/install` | multipart zip；校验后安装，返回 `installing` |
| GET | `/api/source-hub/plugins/<id>/status` | 安装状态 + 日志尾部 |
| POST | `/api/source-hub/plugins/<id>/enable` / `disable` | 启停 |
| DELETE | `/api/source-hub/plugins/<id>` | 卸载（内置拒绝） |
| POST | `/api/source-hub/plugins/<id>/dependencies/install` | 依赖失败重试 |
| POST | `/api/source-hub/plugins/<id>/actions/<action>` | 已有，通用执行 |
| GET | `/api/source-hub/plugins/template.zip` | 下载脚手架 |

### 安装流程

1. 限制上传大小（如 50MB）与文件数；
2. 解压到临时目录，拒绝绝对路径/`..`/符号链接；
3. 定位 manifest（zip 根或唯一顶层目录）；
4. 校验 `plugin_id` 正则、`api_version`、`entry`、内置冲突；
5. 移动到 `data/source_hub/plugins/<id>`；
6. 若有依赖，后台线程 `pip install --target data/source_hub/plugin_deps/<id> -r requirements.txt`；
   状态写 `plugin_state/<id>.json`，前端轮询；
7. 依赖成功后 `registry.reload()`；失败保留目录并标记 `failed`，可重试。

> 依赖隔离用 `pip --target`，不建 venv；纯 Python 包够用。含二进制/系统库的插件后续再加 per-plugin venv + 子进程桥。

## 5. 前端

### 信源首页

- 频道列表改为 `GET /plugins` 返回的已启用插件（内置 + 安装）。
- 已知 `ui.builtin_key`（topic_news/github/bilibili/skills）继续用现有 Vue 组件。
- 未知插件进入 **通用插件页**：
  - 顶部：名称、版本、状态、启用/停用、卸载；
  - 动作区：按 `actions` 渲染按钮和简单表单；
  - 结果区：JSON/文本预览；
  - 失败时显示 `plugin_state` 日志尾部。

### 插件管理

信源首页加「插件」入口（或顶栏按钮）：

- 已安装列表：来源、版本、状态、启用开关、卸载；
- 「安装插件」：选择 zip → 上传 → 轮询状态 → 完成后刷新；
- 「下载模板」：`template.zip`。

## 6. 新建插件（统一流程）

```bash
python -m server.scripts.new_source_hub_plugin my_channel --name "我的信源"
```

生成：

```text
data/source_hub/plugins/my_channel/
  manifest.json
  plugin.py
  requirements.txt
  actions.json
  README.md
  tests/test_plugin.py
```

开发时直接放在 `data/source_hub/plugins/`（注册表已扫描），改完重载即可；分发时把目录压成 zip，通过安装接口导入。

## 7. 安全

- zip：路径穿越、zip bomb、文件数/大小上限；
- 代码执行：安装前明确提示"插件会以本机权限运行"；内置不可卸载；
- 权限字段只做展示与告警，不做沙箱（Python 进程内无法强隔离）；
- 依赖安装仅允许 pip 源，记录日志；可选 `CHACO_PLUGIN_ALLOW_DEPS=0` 关闭依赖安装。

## 8. 已实现（P1 + 最小 P2）

- 注册表双根：内置 `plugins/` + `data/source_hub/plugins/`，内置优先。
- 用户插件动态加载：`spec_from_file_location` 包加载 + `data/source_hub/plugin_deps/<id>` 入 `sys.path`。
- 安装 API：本地上传 zip、同 id 拒绝、zip 路径/大小/数量校验、依赖 `pip --target` 后台安装、状态文件轮询。
- 卸载/启停 API；内置不可卸载。
- 模板：`GET /api/source-hub/plugins/template.zip`。
- 前端：信源首页「插件」入口（安装/启停/卸载/打开/下载模板）+ 通用插件页（动作 + JSON 参数 + 结果）。
- 内置插件适配：四个内置 channel 的 `manifest.json` 补齐 `dependencies` 与 `actions` 元数据（B 站另标 `system_dependencies: ffmpeg`）；`PluginManifest` 正式解析这两个字段；插件管理器里内置项「打开」回到固定频道页，不再进通用页。
- 测试：`test_source_hub_plugin_install.py`（安装→动作→同 id 拒绝→卸载、路径穿越拒绝、模板内容）、`test_source_hub_builtin_plugins.py`（四个内置插件清单/入口/动作/health 校验）。

### 尚未做

- 依赖安装进度目前靠状态文件轮询，前端未做进度条。
- 用户插件未合并进首页“已接入信源”列表，只能从「插件」弹窗打开。
- 无插件市场/远程 URL 安装（按决定只做本地上传）。

## 9. 分阶段实施

| 阶段 | 内容 | 验证 |
|---|---|---|
| P1 后端 | 双根发现、用户插件动态加载、zip 安装/卸载/启停、依赖 --target、状态文件、模板接口 | 单测：安装一个最小插件、动作可执行、卸载干净、依赖失败可重试 |
| P2 前端 | 插件列表改为 API、插件管理弹窗、通用插件页、安装/卸载/启停 | 手动：装一个 demo 插件并跑 action |
| P3 脚手架 | `new_source_hub_plugin`、template.zip、README/示例插件 | 生成 → 安装 → 执行全链路 |
| P4 加固 | 大小/数量限制、日志、权限提示、可选依赖开关 | 恶意 zip 用例 |

## 10. 需要先定的点

1. **zip 来源**：只支持本地上传，还是也支持 URL 下载？（URL 需要 SSRF 防护）
2. **依赖隔离**：`pip --target` 够不够，还是一次上 per-plugin venv？
3. **内置冲突**：同 id 安装是拒绝，还是允许覆盖内置（便于本地改内置插件）？
4. **前端通用页**：动作表单用 `actions.json` 声明式渲染，还是先只做"JSON 输入 + 结果"？
5. **插件市场**：现在不做，只做本地 zip + 模板下载，对吧？
