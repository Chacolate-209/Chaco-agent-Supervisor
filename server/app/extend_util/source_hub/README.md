# Source Hub（信源中心）

固定内置通道的多源聚合宿主：`topic_news`、`github`、`bilibili`。  
**不是**运行时 zip/目录导入，也**不**动态挂载插件 UI。

## 目录

```
source_hub/
  paths.py           # 数据与内置插件目录
  models.py          # Manifest / UnifiedItem / UI meta
  plugin_base.py     # 通道后端基类
  registry.py        # 仅发现 plugins/ 下内置包
  kb_gateway.py      # 知识库统一包装层（不改现有 topic_news 通路）
  service.py         # 宿主服务门面
  interest_profile/  # 总画像 + 通道专项
  materials/         # 统一资料库 → data/source_hub/materials
  plugins/
    topic_news/
    github/
    bilibili/
```

## 前端（固定路由）

| 通道 | 路由 | Vue |
|------|------|-----|
| 专题新闻 | `/source-hub/topic-news` | `TopicNewsView.vue` |
| GitHub | `/source-hub/github` | `sourceHub/GithubView.vue` |
| B站 | `/source-hub/bilibili` | `sourceHub/BilibiliView.vue` |

目录与路由表：`chat/src/sourceHub/channelCatalog.js`  
宿主页：`chat/src/views/SourceHubView.vue`（轮播选择 + 固定组件挂载）

## API

- `GET  /api/source-hub/plugins` · `/channels` — 列出内置通道
- `GET  /api/source-hub/plugins|channels/<id>/actions`
- `POST /api/source-hub/plugins|channels/<id>/actions/<action>`
- `POST /api/source-hub/kb/ingest` — 统一入库包装入口
- `GET/PUT /api/source-hub/profile` — 总用户画像
- `GET/PUT /api/source-hub/profile/channels/<id>` — 通道专项偏好
- `GET/POST /api/source-hub/materials*` — 资料库
- `POST /api/source-hub/materials/publish-chaco` — 复制进 `data/chaco`

专题新闻业务 API **仍为** `/api/topic-news/*`，功能路径不改。

## 画像模型

- **总画像** `interest_profile/global.json`：兴趣、技能、目标、排除主题等
- **专项** `interest_profile/channels/<plugin_id>.json`：该站关键词、语言、过滤设置
- 插件通过 `resolve_search_profile(channel_id)` 合并后生成 search_queries

## 内置通道

- `topic_news`：专题新闻（完整既有能力）
- `github`：轻量 GitHub 搜索 + 画像匹配 + 仓库收录
- `bilibili`：B 站画像推荐/搜索、登录、仓库、转写与笔记（适配 bili-note，数据进 materials）

## 统一资料路径

```text
data/source_hub/materials/
  library/                 # 收藏库
  notes/
  collections/
  archives/
    topic_news/<profile>/<date>/
    github/runs/<run_id>/
```

入库系统文件仓：`POST .../materials/publish-chaco` → **每频道每周一份 digest**
`data/chaco/weekly_reports/source_hub/<ISO周>/<channel>.md`（+ `.json` 清单，用于增量合并）

- 只写「描述 + 清单」：标题、日期、摘要、链接、状态；**不复制原文/附件**。
- 同一周分批入库会按 `item_id` 合并去重，不会覆盖之前的清单。
- 前端在信源首页「本周报告」里按周查看缓存，勾选感兴趣的内容后一键推送；仓库页只作为历史档案浏览。
- 收集箱里的条目不会自动入库：B 站笔记、Skills 都只保存到 `materials/`，由用户勾选后生成周报。
- 归档（`archives/`）发布也只写清单 manifest，不再 copytree。

## 单路径策略

- 只存在于 `data/source_hub/materials/**`
- 启动/打开资料库时合并旧路径并删除旧目录
- 手动：`POST /api/source-hub/materials/migrate-legacy` body `{ "force": true }`

## 运行环境（统一 Chaco Python，不建旁路 venv）

| 通道 | 额外 pip | 说明 |
|------|----------|------|
| topic_news | 无 | `requests` 等已在桌面 lock；本地搜索索引使用 SQLite |
| github | 无 | `requests`；可选 env `GITHUB_TOKEN` |
| bilibili | `bilibili-api-python`、`qrcode[pil]`、`yt-dlp` | 与主环境同一套；转写另按需安装 ASR |

- 清单：`server/app/extend_util/source_hub/requirements-source-hub.txt`
- 桌面 bootstrap / lock：`chat/desktop-env/`
- `bilinote` 源码：内置于 `plugins/bilibili/vendor/bilinote/`（不依赖外部项目目录）
- 数据/Cookie：仅 `data/source_hub/**`
- 系统依赖：`ffmpeg`（B 站抽音频）

## 包导入路径

```
server.app.extend_util.source_hub.plugins.topic_news
server.app.extend_util.source_hub.plugins.github
server.app.extend_util.source_hub.plugins.bilibili
```

## 新增模块

1. `plugins/<id>/` 后端包 + `manifest.json`
2. Vue 固定页 + `channelCatalog.js` 一行
3. 路由 `/source-hub/<path>` 一行
4. `SourceHubView` 的 `CHANNEL_COMPONENTS` 注册

不支持用户 zip 导入、不支持 remote ESM UI。
