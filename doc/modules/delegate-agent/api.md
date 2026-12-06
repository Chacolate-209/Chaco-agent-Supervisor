# delegate-agent API 草案

## 2026-06-03 配置补充

```json
{
  "peer": {
    "node": {
      "requireRegisteredPeer": false,
      "resourceSharing": {
        "enabled": true,
        "allowedRoots": [],
        "maxResults": 20,
        "maxDownloadBytes": 52428800,
        "ticketTtlSec": 900,
        "bindTicketToSource": true,
        "singleUseTickets": false
      }
    }
  }
}
```

```text
字段 | 说明
requireRegisteredPeer | 开启后，入站 chat/delegate/resource query 必须带 source_peer 且匹配已启用 registry peer
resourceSharing.allowedRoots | 入站资源查询白名单；为空时默认只搜索 data/chaco/current_work
bindTicketToSource | 资源下载票据绑定查询来源，默认开启
singleUseTickets | 资源票据是否只能下载一次，默认关闭
data/peer_agents/call_log.json | 远程调用和资源交换的核心审计记录
```

说明：`maxDownloadBytes` 同时约束本机入站提供下载和本机从远端导入文件时的接收上限。

失败约定：资源查询、下载和导入失败时返回 `status`、`failure_kind`、`failure_summary`，供后续调度判断认证失败、网络失败、超限或远端拒绝。

## 2026-06-03 本机 provider 队列约定

```text
接口 | 场景 | 返回/后续
/api/agent/peer/chat/send | target_kind=local_provider, chat_mode=0 | 同步调用本机 provider，直接返回 final_text
/api/agent/peer/chat/send | target_kind=local_provider, chat_mode=1 | 提交 local_provider_dispatch_queue，返回 status=queued 和 request_id
/api/agent/peer/chat/status | local_provider + request_id | 从 message_cache 读取 queued/running/completed/failed 和 final_text
```

说明：本机 provider 队列状态保存在进程内 `message_cache`，用于短任务轮询；后端重启后不保证恢复。

## 当前接口

```text
接口 | 方法 | 归属 | 状态 | 说明
/api/agent/peer/config | GET/PUT | peer-registry | 已存在 | 本机 peer 和 provider 配置
/api/agent/peer-registry | GET | peer-registry | 已存在 | 远程节点注册表
/api/agent/peer-registry/quick-add | POST | peer-registry | 已存在 | 探测并导入远程节点
/api/agent/peer-registry/peers | POST | peer-registry | 已存在 | 新增或更新远程节点
/api/agent/peer-registry/peers/<peer_id>/probe | POST | peer-registry | 已存在 | 探测远程节点并刷新 metadata.last_probe
/api/agent/peer/node-info | GET | peer-registry | 已存在 | 本机节点信息
/api/agent/peer/inbound/register | POST | peer-registry | 已实现 | 接收远端回登请求，需本机允许自动登记
/api/agent/peer/workbench | GET | peer-chat | 已存在 | 远程工作台目标列表
/api/agent/peer/chat/send | POST | peer-chat/local-provider | 已存在 | 发消息给本机 provider 或远程 peer
/api/agent/peer/chat/status | GET | peer-chat | 已存在 | 查询远程聊天状态
/api/agent/peer/inbound/chat | POST | peer-chat | 已存在 | 接收远程聊天请求
/api/agent/peer/inbound/delegate | POST | peer delegate | 已存在 | 接收远程委托请求
```

## Inbound Delegate 约定

支持的 `reason`：

```text
coding_task
user_explicit
delegated_task
distributed_dev_subtask
```

`peer_provider` 目标选择：

```text
字段 | 位置 | 说明
target_provider | task.task_input.meta.target_provider | 指定远端本机 provider，如 claude 或 codex
distributed_dev | task.task_input.meta.distributed_dev | 标记该请求来自 distributed-dev 子任务
delegate_origin | task.task_input.meta.delegate_origin | 发起端任务包来源信息
```

说明：远端不会使用发起端的本地 workspace 路径写文件。远端入站后会再次调用本机 `delegate_agent_service.run_sync`，并在远端节点生成自己的任务包和 `workspace/`。

## 已实现：资源查询

```text
接口 | 方法 | 归属 | 说明
/api/agent/peer/resource/query | POST | peer-resource | 本机向一个或多个 peer 查询资源
/api/agent/peer/inbound/resource/query | POST | peer-resource | 远程节点接收资源查询
/api/agent/peer/inbound/resource/download/<resource_id> | GET | peer-resource | 远程节点提供临时资源下载
/api/agent/peer/resource/import | POST | peer-resource | 将远程资源保存到本机导入目录
```

说明：资源查询由新前端页面 `/peer-resources` 调用；`/peer-nodes` 只保留跳转入口和原聊天能力。

## QuickAddPeer

```json
{
  "host": "192.168.1.21",
  "bidirectional": false,
  "scheme": "http",
  "port": 7000,
  "basePath": "",
  "timeoutSec": 120,
  "tokenEnv": "CHACO_PEER_SHARED_TOKEN"
}
```

说明：`bidirectional=true` 时，本机会在导入远端后请求远端登记本机。远端必须启用 peer、允许入站、鉴权通过，并在本机配置中开启 `node.allowAutoRegisterInbound`。

## InboundPeerRegister

```json
{
  "protocol": "chaco-peer-delegate/v1",
  "request_id": "peer-register-xxx",
  "source": "quick_add_reverse_registration",
  "source_node": {
    "node_id": "devbox-a",
    "register_name": "devbox-a",
    "advertise_host": "192.168.1.10",
    "advertise_port": 7000
  }
}
```

返回核心字段：

```json
{
  "success": true,
  "status": "created",
  "message": "Peer registered on remote node.",
  "peer": {},
  "registry_path": "data/peer_agents/registry.json"
}
```

失败状态：`disabled`、`unauthorized`、`auto_register_disabled`、`invalid_source_node`、`missing_source_host`。

## ProbeResult

```json
{
  "peer": {
    "metadata": {
      "last_probe": {
        "ok": true,
        "message": "Peer node is reachable.",
        "status_code": 200,
        "base_url": "http://192.168.1.21:7000",
        "checked_at": "2026-06-02T12:00:00Z"
      }
    }
  },
  "probe": {}
}
```

## ResourceQuery

```json
{
  "target": "auto|peer-xxx|all",
  "query": "文件名、关键词、主题或数据条件",
  "resource_type": "file|text|data|summary",
  "scope": "workspace|archive|knowledge|all",
  "return_mode": "summary|metadata|content|download",
  "max_results": 10
}
```

## ResourceResult

```json
{
  "success": true,
  "request_id": "resource-query-xxx",
  "peer_id": "devbox-a",
  "matches": [
    {
      "resource_id": "res-xxx",
      "resource_type": "file",
      "name": "report.md",
      "summary": "命中摘要",
      "size": 12345,
      "hash": "",
      "source_path": "documents/report.md",
      "downloadable": true,
      "expires_at": "2026-05-26T12:00:00Z"
    }
  ]
}
```

## ImportResult

```json
{
  "success": true,
  "peer_id": "devbox-a",
  "resource_id": "res-xxx",
  "local_path": "peer_imports/report_20260526-120000.md",
  "source_path": "documents/report.md",
  "metadata_path": "peer_imports/report_20260526-120000.md.meta.json"
}
```

## 计划新增：多机开发编排

```text
接口 | 方法 | 归属 | 说明
/api/agent/distributed-dev/jobs | POST | distributed-dev | 创建多机开发任务
/api/agent/distributed-dev/jobs/<job_id> | GET | distributed-dev | 查询任务状态
/api/agent/distributed-dev/jobs/<job_id>/plan | POST | distributed-dev | 生成或更新子任务计划
/api/agent/distributed-dev/jobs/<job_id>/dispatch | POST | distributed-dev | 分发子任务
/api/agent/distributed-dev/jobs/<job_id>/results | GET | distributed-dev | 查看远程结果
/api/agent/distributed-dev/jobs/<job_id>/merge | POST | distributed-dev | 汇总或准备合并
```

说明：这些接口不放进普通 `delegate_agent` 工具自动调用，优先由独立 UI 和固定流程触发。
