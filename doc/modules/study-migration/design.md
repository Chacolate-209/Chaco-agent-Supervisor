# 学习工作台迁出设计

## 设计目标

```text
1. 学习资料处理作为独立软件运行，不再占用 Chaco 主程序导航和后端蓝图。
2. 新软件内置一份 agent_toolkit 副本，学习任务执行不影响 Chaco 的智能体调度。
3. Chaco 主程序保留“任务中枢”和“文件资料管理”定位。
4. 文件仓库只接收通用任务结果，不关心学习任务内部产物结构。
```

## 拆分策略

```text
方式 | 先复制可运行，再逐步精简
原因 | study_workbench/service.py 体量大，直接重构风险高
结果 | 新软件已拥有独立 server、chat、data；Chaco 内入口已清理
```

## 新软件建议结构

```text
../StudyWorkbenchApp/
  server/
    app/
      study_workbench/
      agent_toolkit/
      core/
      file/
  chat/
    src/views/StudyDocumentView.vue
    src/api/studyDocs.js
  data/
    study_docs/
  scripts/
  doc/
```

## Chaco 清理流程

```text
1. 新软件复制并可创建后端 app。
2. 新软件复制前端学习页和学习 API。
3. Chaco 删除 App 导航中的学习入口。
4. Chaco 删除 router 中 /study-docs。
5. Chaco 删除 studyDocs API 封装和 StudyDocumentView。
6. Chaco 后端取消注册 study_docs_bp。
7. Chaco 删除后端学习包和 data/study_docs。
8. 更新项目索引和模块文档。
```

## 文件仓库改造流程

```text
1. 保留 recent_imports 存储结构。
2. 保留 agent-workbench results/submit 入库。
3. 将 UI 文案从“最近接收”调整为“任务结果”或“智能体提交”。
4. 文件详情中增加 source_path 展示，用于说明结果来自哪个智能体。
5. 不新增学习产物专用筛选。
```

## 风险

```text
R-001 | agent_toolkit 复制后会出现两份实现，短期可接受，后续需要同步策略。
R-002 | study_workbench 仍依赖 DATA_PATH、workspace 和文件读取工具，迁出时要先建立兼容层。
R-003 | 旧 data/study_docs 历史任务是否迁移尚未确定。
R-004 | 删除 Chaco 学习入口前必须先确认新软件能独立跑通。
```
