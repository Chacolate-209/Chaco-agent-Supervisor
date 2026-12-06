"""Build a compact supervisor-facing summary from a full CLI result."""
from __future__ import annotations

from typing import Any, Dict, List


def _texts(value: Any, *, limit: int = 8, width: int = 500) -> List[str]:
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, (list, tuple, set)):
        return []
    rows: List[str] = []
    for item in value:
        text = str(item or "").replace("\x00", "").strip()
        if text and text not in rows:
            rows.append(text[:width])
        if len(rows) >= limit:
            break
    return rows


def build_result_capsule(result: Dict[str, Any], *, run_id: str = "") -> Dict[str, Any]:
    outer = result if isinstance(result, dict) else {}
    payload = outer.get("result") if isinstance(outer.get("result"), dict) else {}
    report = payload.get("report") if isinstance(payload.get("report"), dict) else {}
    digest = payload.get("execution_digest") if isinstance(payload.get("execution_digest"), dict) else {}
    outcome = digest.get("outcome") if isinstance(digest.get("outcome"), dict) else {}
    status = str(
        report.get("completion_status")
        or payload.get("status")
        or ("completed" if outer.get("success") else "failed")
    ).strip()[:64]
    summary = str(
        report.get("task_summary")
        or report.get("summary")
        or outcome.get("summary")
        or outer.get("message")
        or ""
    ).strip()[:1600]
    artifacts = _texts(
        payload.get("file_names")
        or report.get("deliverables")
        or report.get("files_created")
        or report.get("outputs"),
        limit=12,
        width=700,
    )
    verification = _texts(
        report.get("commands_and_validation")
        or report.get("commands")
        or outcome.get("verification"),
        limit=6,
        width=500,
    )
    blockers = _texts(
        report.get("risks_or_unresolved_issues")
        or report.get("blockers")
        or payload.get("blocker"),
        limit=6,
        width=500,
    )
    return {
        "schema_version": 1,
        "run_id": str(run_id or payload.get("cli_run_id") or ""),
        "success": bool(outer.get("success")),
        "status": status,
        "summary": summary,
        "artifacts": artifacts,
        "verification": verification,
        "blockers": blockers,
        "retryable": bool(
            payload.get("interruption_recovery")
            or payload.get("status") in {"needs_user_input", "session_binding_failed"}
        ),
        "native_session_id": str(payload.get("session_id") or "")[:200],
    }


def attach_result_capsule(result: Dict[str, Any], *, run_id: str = "") -> Dict[str, Any]:
    outer = dict(result or {})
    payload = outer.get("result") if isinstance(outer.get("result"), dict) else {}
    payload = dict(payload)
    payload["result_capsule"] = build_result_capsule(outer, run_id=run_id)
    outer["result"] = payload
    return outer

