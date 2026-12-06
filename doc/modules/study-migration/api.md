# 学习工作台迁出接口

## 新软件保留接口

```text
GET  /api/study-docs/defaults
GET  /api/study-docs/jobs
POST /api/study-docs/jobs
GET  /api/study-docs/jobs/<job_id>
PUT  /api/study-docs/jobs/<job_id>
POST /api/study-docs/jobs/<job_id>/sources
POST /api/study-docs/jobs/<job_id>/sources/remove
POST /api/study-docs/jobs/<job_id>/runs
GET  /api/study-docs/jobs/<job_id>/runs/<run_id>
POST /api/study-docs/jobs/<job_id>/teach
POST /api/study-docs/jobs/<job_id>/files/read
POST /api/study-docs/jobs/<job_id>/files/open
POST /api/study-docs/jobs/<job_id>/files/reveal
```

## Chaco 删除接口

```text
前缀 | /api/study-docs
状态 | Chaco 已不再注册
替代 | 学习软件独立提供
```

## Chaco 保留相关接口

```text
GET  /api/workspace/files
POST /api/workspace/files/archive
POST /api/workspace/files/open
POST /api/workspace/files/reveal
GET  /api/agent-workbench/profiles/<agent_id>/results
POST /api/agent-workbench/profiles/<agent_id>/results/submit
```
