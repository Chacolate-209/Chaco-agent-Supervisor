from __future__ import annotations

"""
Thin aggregation wrapper around existing knowledge-base pathways.

Important: this layer does **not** change current topic_news KB behavior.
It only provides a stable host-facing API so future plugins can submit
documents through one place. Topic-news still uses TopicNewsKBBridge
directly for its existing parse/sync routes.
"""

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class KBGatewayResult:
    ok: bool
    channel: str
    status: str = "ok"
    data: Dict[str, Any] = field(default_factory=dict)
    warnings: List[str] = field(default_factory=list)
    error: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "ok": self.ok,
            "channel": self.channel,
            "status": self.status,
            "data": dict(self.data),
            "warnings": list(self.warnings),
            "error": self.error,
        }


class SourceHubKBGateway:
    """
    Host-side KB entrypoint.

    Current adapters:
    - topic_news: delegate to existing TopicNewsKBBridge (unchanged pathway)
    - generic: accept pre-built documents for future channels (no-op store yet)
    """

    def __init__(self) -> None:
        self._topic_bridge = None

    def _get_topic_bridge(self):
        if self._topic_bridge is None:
            from server.app.extend_util.source_hub.plugins.topic_news.kb_bridge import TopicNewsKBBridge

            self._topic_bridge = TopicNewsKBBridge()
        return self._topic_bridge

    def ingest(
        self,
        channel: str,
        *,
        mode: str = "passthrough",
        payload: Optional[Dict[str, Any]] = None,
    ) -> KBGatewayResult:
        channel_id = str(channel or "").strip()
        body = dict(payload or {})
        mode_name = str(mode or "passthrough").strip() or "passthrough"

        if not channel_id:
            return KBGatewayResult(ok=False, channel="", status="failed", error="channel is required")

        if channel_id in {"topic_news", "topic-news"}:
            return self._ingest_topic_news(mode_name, body)

        # Future plugins: accept normalized documents without wiring new KB domains yet.
        documents = body.get("documents")
        if isinstance(documents, list):
            return KBGatewayResult(
                ok=True,
                channel=channel_id,
                status="accepted_pending",
                data={
                    "mode": mode_name,
                    "document_count": len(documents),
                    "note": "generic ingest is reserved; no KB domain mutation yet",
                },
                warnings=["generic channel ingest is not fully wired; documents accepted but not written"],
            )

        return KBGatewayResult(
            ok=False,
            channel=channel_id,
            status="unsupported",
            error=f"no KB adapter for channel: {channel_id}",
        )

    def _ingest_topic_news(self, mode: str, body: Dict[str, Any]) -> KBGatewayResult:
        # Validate before importing the retired KB compatibility bridge.
        if mode in {"sync_export", "export", "parse_kb", "passthrough", "build_documents", "build"}:
            export_path = str(body.get("export_path") or "").strip()
            if not export_path:
                return KBGatewayResult(
                    ok=False,
                    channel="topic_news",
                    status="failed",
                    error="export_path is required for topic_news ingest",
                )
        else:
            return KBGatewayResult(
                ok=False,
                channel="topic_news",
                status="unsupported",
                error=f"unsupported topic_news ingest mode: {mode}",
            )

        try:
            bridge = self._get_topic_bridge()
            if mode in {"build_documents", "build"}:
                result = bridge.build_documents(export_path)
                payload = result.to_dict() if hasattr(result, "to_dict") else dict(result or {})
                return KBGatewayResult(ok=True, channel="topic_news", status="built", data=payload)

            result = bridge.sync_export(
                export_path,
                kb_id=str(body.get("kb_id") or "") or None,
                ensure_kb=bool(body.get("ensure_kb", True)),
            )
            payload = result.to_dict() if hasattr(result, "to_dict") else dict(result or {})
            status = str(payload.get("status") or "ok")
            return KBGatewayResult(
                ok=status not in {"failed", "error"},
                channel="topic_news",
                status=status,
                data=payload,
                warnings=list(payload.get("warnings") or []),
            )
        except Exception as exc:
            return KBGatewayResult(ok=False, channel="topic_news", status="failed", error=str(exc))


source_hub_kb_gateway = SourceHubKBGateway()
