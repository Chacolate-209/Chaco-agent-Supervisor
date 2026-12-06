from __future__ import annotations

from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime, timezone
from threading import Lock
from typing import Any, Dict, List
from uuid import uuid4

from .kb_bridge import TopicNewsKBBridge, news_kb_id
from .models import TopicProfile
from .run_service import TopicNewsRunService
from .storage import TopicNewsStorage, write_json
from .text_utils import isoformat_utc


TERMINAL_STATUSES = {"completed", "failed", "rejected"}


class TopicNewsJobRunner:
    def __init__(
        self,
        *,
        storage: TopicNewsStorage | None = None,
        run_service: TopicNewsRunService | None = None,
        kb_bridge: TopicNewsKBBridge | None = None,
        max_workers: int = 1,
    ) -> None:
        self.storage = storage or TopicNewsStorage()
        self.run_service = run_service or TopicNewsRunService(storage=self.storage)
        self.kb_bridge = kb_bridge or TopicNewsKBBridge(storage=self.storage)
        self._executor = ThreadPoolExecutor(max_workers=max(1, int(max_workers)), thread_name_prefix="topic-news")
        self._futures: Dict[str, Future] = {}
        self._lock = Lock()

    def start_run(
        self,
        profile: TopicProfile,
        *,
        payload: Dict[str, Any] | None = None,
    ) -> Dict[str, Any]:
        payload = dict(payload or {})
        job_id = f"tnjob-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}-{uuid4().hex[:8]}"
        status = {
            "job_id": job_id,
            "profile_id": profile.profile_id,
            "status": "queued",
            "phase": "queued",
            "message": "已加入专题新闻采集队列",
            "created_at": isoformat_utc(datetime.now(timezone.utc)),
            "updated_at": isoformat_utc(datetime.now(timezone.utc)),
            "payload": _public_payload(payload),
            "run": None,
            "kb_sync": None,
            "warnings": [],
            "error": "",
        }
        self._write_status(job_id, status)
        future = self._executor.submit(self._run_job, job_id, profile.to_dict(), payload)
        with self._lock:
            self._futures[job_id] = future
        return status

    def get_status(self, job_id: str) -> Dict[str, Any] | None:
        return self._read_status(job_id)

    def list_statuses(self, *, profile_id: str = "", limit: int = 30) -> List[Dict[str, Any]]:
        self.storage.jobs_dir.mkdir(parents=True, exist_ok=True)
        rows: List[Dict[str, Any]] = []
        for path in sorted(self.storage.jobs_dir.glob("*.json"), key=lambda item: item.stat().st_mtime, reverse=True):
            status = self._read_status(path.stem)
            if not isinstance(status, dict):
                continue
            if profile_id and str(status.get("profile_id") or "") != profile_id:
                continue
            rows.append(status)
            if len(rows) >= max(1, int(limit)):
                break
        return rows

    def _run_job(self, job_id: str, profile_payload: Dict[str, Any], payload: Dict[str, Any]) -> None:
        profile = TopicProfile.from_dict(profile_payload)
        apply_profile_run_overrides(profile, payload)
        try:
            self._update_status(
                job_id,
                status="running",
                phase="collecting",
                message="正在采集、标准化、去重和生成日报",
                started_at=isoformat_utc(datetime.now(timezone.utc)),
            )
            connector_configs = connector_configs_from_payload(payload)
            summary = self.run_service.run_profile(
                profile,
                raw_items=payload.get("raw_items") if isinstance(payload.get("raw_items"), list) else None,
                window_start_at=str(payload.get("window_start_at") or ""),
                window_end_at=str(payload.get("window_end_at") or ""),
                fetched_at=str(payload.get("fetched_at") or ""),
                export_kb_bundle=payload.get("export_kb_bundle"),
                connector_configs=connector_configs,
                progress_callback=lambda phase, message: self._update_status(
                    job_id,
                    status="running",
                    phase=phase,
                    message=message,
                ),
            )
            run_payload = summary.to_dict()
            self._update_status(
                job_id,
                phase="exported",
                message="采集完成，已生成日报和资料包",
                run=run_payload,
                warnings=list(summary.warnings or []),
            )

            kb_sync = None
            if _should_auto_parse_kb(profile, payload, summary.export):
                self._update_status(job_id, phase="parsing_kb", message="正在自动解析到专题新闻资料库")
                kb_sync = self.kb_bridge.sync_export(
                    str(summary.export.get("export_path") or ""),
                    kb_id=str(payload.get("kb_id") or news_kb_id(profile.profile_id)),
                    ensure_kb=_bool_payload(payload, "ensure_kb", True),
                ).to_dict()
                run_payload["kb_sync"] = kb_sync
                summary_path = str(summary.paths.get("summary") or "")
                if summary_path:
                    try:
                        from pathlib import Path

                        write_json(Path(summary_path), run_payload)
                    except Exception:
                        pass

            self._update_status(
                job_id,
                status="completed",
                phase="completed",
                message="专题新闻采集完成",
                finished_at=isoformat_utc(datetime.now(timezone.utc)),
                run=run_payload,
                kb_sync=kb_sync,
            )
        except Exception as exc:
            self._update_status(
                job_id,
                status="failed",
                phase="failed",
                message="专题新闻采集失败",
                error=str(exc),
                finished_at=isoformat_utc(datetime.now(timezone.utc)),
            )

    def _status_path(self, job_id: str):
        safe = str(job_id or "").strip()
        if not safe:
            return None
        return self.storage.jobs_dir / f"{safe}.json"

    def _read_status(self, job_id: str) -> Dict[str, Any] | None:
        path = self._status_path(job_id)
        if path is None or not path.exists():
            return None
        try:
            import json

            loaded = json.loads(path.read_text(encoding="utf-8"))
            return loaded if isinstance(loaded, dict) else None
        except Exception:
            return None

    def _write_status(self, job_id: str, payload: Dict[str, Any]) -> None:
        path = self._status_path(job_id)
        if path is None:
            return
        self.storage.jobs_dir.mkdir(parents=True, exist_ok=True)
        write_json(path, payload)

    def _update_status(self, job_id: str, **updates: Any) -> None:
        current = self._read_status(job_id) or {"job_id": job_id}
        current.update(updates)
        current["updated_at"] = isoformat_utc(datetime.now(timezone.utc))
        self._write_status(job_id, current)


def connector_configs_from_payload(payload: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    configs = payload.get("connector_configs") if isinstance(payload.get("connector_configs"), dict) else {}
    out = {str(key): dict(value or {}) for key, value in dict(configs or {}).items() if isinstance(value, dict)}
    if "content_fetch_enabled" in payload:
        out.setdefault("content_fetch", {})["enabled"] = _bool_payload(payload, "content_fetch_enabled", False)
    for key in ("content_fetch_max_articles", "content_fetch_min_text_chars", "content_fetch_excerpt_chars"):
        if key in payload:
            out.setdefault("content_fetch", {})[key.replace("content_fetch_", "")] = payload.get(key)
    return out


def apply_profile_run_overrides(profile: TopicProfile, payload: Dict[str, Any]) -> TopicProfile:
    policy = dict(profile.source_policy or {})
    for key in (
        "content_fetch_enabled",
        "content_fetch_max_articles",
        "content_fetch_min_text_chars",
        "content_fetch_excerpt_chars",
        "model_report_enabled",
    ):
        if key in payload:
            policy[key] = payload.get(key)
    if "auto_parse_kb" in payload:
        profile.auto_parse_kb = _bool_payload(payload, "auto_parse_kb", profile.auto_parse_kb)
        policy["auto_parse_kb"] = profile.auto_parse_kb
    profile.source_policy = policy
    # A one-off run may use a narrower connector set for diagnosis or a fast
    # refresh.  It is deliberately transient: profile JSON is never changed.
    if isinstance(payload.get("connector_policy"), dict):
        profile.connector_policy = {
            str(name): bool(enabled)
            for name, enabled in dict(payload["connector_policy"]).items()
        }
    return profile


def _should_auto_parse_kb(profile: TopicProfile, payload: Dict[str, Any], export: Dict[str, Any]) -> bool:
    if not export or not export.get("export_path"):
        return False
    value = payload.get("auto_parse_kb")
    if value is None:
        value = profile.auto_parse_kb
    return _bool_value(value, default=True)


def _bool_payload(payload: Dict[str, Any], key: str, default: bool) -> bool:
    return _bool_value(payload.get(key), default=default)


def _bool_value(value: Any, *, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    return str(value).strip().lower() in {"1", "true", "yes", "y", "on"}


def _public_payload(payload: Dict[str, Any]) -> Dict[str, Any]:
    hidden = {"api_key", "token", "password"}
    out: Dict[str, Any] = {}
    for key, value in payload.items():
        if any(marker in str(key).lower() for marker in hidden):
            out[key] = "***"
        elif key == "connector_configs":
            out[key] = "<connector_configs>"
        else:
            out[key] = value
    return out
