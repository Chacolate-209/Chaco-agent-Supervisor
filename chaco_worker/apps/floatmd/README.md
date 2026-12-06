# FloatMD

轻量桌面 Markdown 笔记（Python · PySide6 · Windows 优先）。常驻的桌面控制由
Chaco Worker 面板统一承担，FloatMD 仅在需要阅读或编辑笔记时打开。

设计文档见 [`DESIGN.md`](DESIGN.md)。

## 功能规划

1. 独立 Markdown 阅读/编辑窗口 + 托盘
2. 本地 `.md` 笔记读写与切换
3. 编辑 / WebEngine 美化显示
4. AI 解释 / 改写（OpenAI 兼容，无会话记忆）
5. OCR（自绘画框截屏 + PaddleOCR）

## 开发运行

```bash
cd /home/Chaco/chaco_worker/apps/floatmd
python3 -m pip install -e .
python3 -m floatmd
```

或：

```bash
python3 -m pip install -r requirements.txt
PYTHONPATH=. python3 -m floatmd
```

配置与笔记目录：

- Linux: `~/.local/share/floatmd/`
- Windows: `%LOCALAPPDATA%\FloatMD\`

## 当前状态

- [x] 无边框窗口、拖拽、边缘缩放
- [x] 置顶开关、几何记忆
- [x] 系统托盘显示/隐藏/退出
- [x] 默认独立启动 Markdown 窗口；常驻悬浮控制由 Chaco Worker 面板统一承担
- [x] 单实例提示
- [x] 笔记 CRUD、自动保存、弹出切换/新建
- [x] 编辑模式（行号 gutter）
- [x] 显示模式（WebEngine：GFM / 高亮 / KaTeX / Mermaid，本地资源）
- [x] AI 抽屉：加入选区 · 解释 / 改写 / **优化排版** · OpenAI 兼容 · Key 存钥匙串
- [x] OCR 抽屉：画框截屏 / 粘贴 / 拖入 · **仅 PaddleOCR**（`enable_mkldnn=False`，不降级 Rapid）
- [x] 浅色主题（白底 + 墨绿/青/蓝）· CJK 字体 · macOS Notes 风格悬浮面板
