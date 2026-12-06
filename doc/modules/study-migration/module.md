# 学习工作台迁出模块

## 模块摘要

```text
目标 | 将现有学习资料处理/讲解功能从 Chaco 主程序迁出，形成独立学习软件
阶段 | 已迁出第一版
边界 | Chaco 主程序只保留文件仓库、智能体任务、结果入库；学习任务和讲解 UI 已迁到新软件
```

## 迁出范围

```text
独立目录 | ../StudyWorkbenchApp/
后端学习服务 | ../StudyWorkbenchApp/server/app/core_tool/study_workbench/
后端蓝图 | ../StudyWorkbenchApp/server/app/views/study_docs.py
前端页面 | ../StudyWorkbenchApp/chat/src/views/StudyDocumentView.vue
前端 API | ../StudyWorkbenchApp/chat/src/api/studyDocs.js
路由入口 | 独立软件根路由 /
数据目录 | ../StudyWorkbenchApp/data/study_docs/
```

## 新软件复用范围

```text
agent_toolkit | 复制一份给新学习软件使用，不与 Chaco 主程序共享运行状态
execution_lanes | 可复制最小并发控制逻辑，避免学习任务阻塞服务
文件读取工具 | 复制读文件、打开文件、定位文件的最小实现
开发规范 | 可继续读取 guidance-standard 或复制需要的 skills
```

## Chaco 保留范围

```text
文件仓库 | 继续管理正式资料、current_work 暂存、最近接收
agent-workbench | 继续负责单智能体角色任务、results/ 提交
agent-dispatch | 继续负责本地工具执行、文件生成、MCP/skills 调用
delegate-agent | 继续负责外部智能体和远程主机调用
```

## 文件管理调整

```text
现状 | workspace_state_store 的 recent_imports 已是通用最近入库记录
保留 | agent_workbench_service.submit_profile_results 继续把 results/ 文件提交到文件仓库
调整 | 前端“最近接收”可改为“任务结果”或“智能体提交”
移除 | 文件仓库不再出现学习资料/学习产物专属概念
```

## 当前状态

```text
已完成 | 迁出依赖边界已核对
已完成 | 建立独立学习软件目录 ../StudyWorkbenchApp
已完成 | 复制 study_workbench、agent_toolkit 和最小后端壳
已完成 | 从 Chaco 主程序移除 /study-docs 前后端入口
已完成 | StudyWorkbenchApp 后端 app 创建和前端构建通过
已完成 | Chaco 后端编译和前端构建通过
待做 | 更新文件仓库 UI 文案，偏向任务结果入库
```
