# 生活图上传（DataUpload）修复批次清单

范围：`AI_Receiver/.../ui/dataupload` + `/api/life/*`  
排除：食物分析整页当作不存在（隐藏入口）

## Batch 0 — 产品入口
- [x] 隐藏「食物热量分析」入口与相关导航逻辑

## Batch 1 — 客户端稳健
- [x] 单张大小上限、一次最多 N 张（8MB / 20 张 / 批次 40MB）
- [x] 按扩展名 MIME；HEIC 跳过并提示
- [x] 临时文件 UUID 唯一命名
- [x] 展示服务端 error / errors
- [x] 上传可取消（destroy cancel Call + Future）
- [x] 传 event_date（当天 ISO）
- [x] status 展示 OCR 失败 / 识别中

## Batch 2 — 后端 ingest
- [x] 单文件/批量数量/大小限额（env 可配）
- [x] 可选共享 token：`CHACO_LIFE_INGEST_TOKEN`（Bearer / X-Life-Token）
- [x] event_date 校验
- [x] GET `/api/life/batches/{batch_id}` 状态
- [x] 响应错误结构统一（ok/accepted/errors）

## Batch 3 — OCR
- [x] 失败有限次重试（默认 3）
- [x] 限并发队列（默认 2 workers，claim `running` 防双跑）
- [x] status 含 ocr_running / 失败文案

## 测试
- [x] `server/scripts/test_life_ingest_limits.py`（模拟 multipart/OCR）

## 已知限制
- 手机端未强制带 life token（需用户配置时再加拦截器）
- HEIC 未转码，仅拒绝
- OCR `running` 进程崩溃后可能需手动 `/ocr/run` 捞回（未做超时 reclaim）

## UI 改版（方案 A，无副标题）
- [x] 文本优先 composer 卡片 + 发送
- [x] 附加图片平级卡片 + 缩略图（长按移除）
- [x] 语音按钮占位（禁用）
- [x] 状态 pill；主机 status 文案用「条」
- [x] 文本 `POST /api/life/ingest` JSON；图仍 multipart
- [x] `test_life_ingest_limits` 含 text ingest
