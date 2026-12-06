"""Orchestrate life image ingest, OCR, and day-end structuring."""

from __future__ import annotations

import logging
import mimetypes
import os
import re
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from server.app.core_tool.services.life_events import store
from server.app.core_tool.services.life_events.ocr import ocr_image_file
from server.app.core_tool.services.life_events.structure import structure_day_items

logger = logging.getLogger(__name__)

_ocr_claim_lock = threading.Lock()
_structure_lock = threading.Lock()

# Limits (overridable via env)
MAX_FILES_PER_REQUEST = max(1, int(os.getenv("CHACO_LIFE_MAX_FILES", "20")))
MAX_BYTES_PER_FILE = max(1, int(os.getenv("CHACO_LIFE_MAX_FILE_BYTES", str(8 * 1024 * 1024))))
MAX_BYTES_PER_REQUEST = max(1, int(os.getenv("CHACO_LIFE_MAX_BATCH_BYTES", str(40 * 1024 * 1024))))
OCR_MAX_WORKERS = max(1, int(os.getenv("CHACO_LIFE_OCR_WORKERS", "2")))
OCR_MAX_ATTEMPTS = max(1, int(os.getenv("CHACO_LIFE_OCR_ATTEMPTS", "3")))

_ALLOWED_SUFFIX = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif"}
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _today() -> str:
    return date.today().isoformat()


def _safe_filename(name: str) -> str:
    text = Path(str(name or "image.jpg")).name
    text = text.replace("..", "_").replace("/", "_").replace("\\", "_")
    return text or "image.jpg"


def _normalize_event_date(event_date: Optional[str]) -> Tuple[Optional[str], Optional[str]]:
    raw = str(event_date or "").strip()
    if not raw:
        return _today(), None
    day = raw[:10]
    if not _DATE_RE.match(day):
        return None, f"invalid event_date: {raw}"
    try:
        date.fromisoformat(day)
    except Exception:
        return None, f"invalid event_date: {raw}"
    return day, None


def ingest_images(
    file_storages: Sequence[Any],
    *,
    source: str = "mobile",
    client_batch_id: str = "",
    event_date: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Accept uploaded images as life events.
    Returns quickly after disk write; OCR runs in background.
    """
    store.ensure_dirs()
    day, date_error = _normalize_event_date(event_date)
    if date_error:
        return {"ok": False, "error": date_error, "accepted": 0, "items": [], "errors": [date_error]}

    batch_id = str(client_batch_id or "").strip() or store.new_item_id()
    accepted: List[Dict[str, Any]] = []
    errors: List[str] = []
    batch_bytes = 0

    storages = list(file_storages or [])
    if len(storages) > MAX_FILES_PER_REQUEST:
        errors.append(f"too many files: max {MAX_FILES_PER_REQUEST}, got {len(storages)}")
        storages = storages[:MAX_FILES_PER_REQUEST]

    for storage in storages:
        try:
            filename = _safe_filename(getattr(storage, "filename", None) or "image.jpg")
            suffix = Path(filename).suffix.lower() or ".jpg"
            if suffix in {".heic", ".heif"}:
                errors.append(f"{filename}: HEIC/HEIF not supported, convert to JPEG/PNG")
                continue
            if suffix not in _ALLOWED_SUFFIX:
                if not suffix or len(suffix) > 6:
                    suffix = ".jpg"
                else:
                    errors.append(f"{filename}: unsupported type {suffix}")
                    continue

            # Read bytes first for size checks (FileStorage may be stream).
            if hasattr(storage, "read"):
                data = storage.read()
                if hasattr(storage, "seek"):
                    try:
                        storage.seek(0)
                    except Exception:
                        pass
            else:
                data = bytes(storage)
            size = len(data or b"")
            if size <= 0:
                errors.append(f"{filename}: empty file")
                continue
            if size > MAX_BYTES_PER_FILE:
                errors.append(f"{filename}: exceeds {MAX_BYTES_PER_FILE} bytes")
                continue
            if batch_bytes + size > MAX_BYTES_PER_REQUEST:
                errors.append(f"batch exceeds {MAX_BYTES_PER_REQUEST} bytes, remaining files skipped")
                break
            batch_bytes += size

            item_id = store.new_item_id()
            media_dir = store.media_dir_for_date(day)
            abs_path = media_dir / f"{item_id}{suffix}"
            abs_path.write_bytes(data)

            rel_media = f"media/{day}/{abs_path.name}"
            now = datetime.now().isoformat(timespec="seconds")
            event = {
                "id": item_id,
                "kind": "image",
                "source": str(source or "mobile").strip() or "mobile",
                "filename": filename,
                "media_path": rel_media,
                "uploaded_at": now,
                "event_date": day,
                "client_batch_id": batch_id,
                "mime": mimetypes.guess_type(filename)[0] or "image/jpeg",
                "byte_size": size,
                "ocr_status": "pending",
                "ocr_attempts": 0,
                "ocr_text": "",
                "char_count": 0,
                "struct_status": "pending",
                "struct_meta": {},
            }
            store.append_event(day, event)
            accepted.append(
                {
                    "item_id": item_id,
                    "event_date": day,
                    "ocr_status": "pending",
                    "struct_status": "pending",
                }
            )
        except Exception as exc:
            logger.exception("life ingest failed for one file")
            errors.append(str(exc))

    if accepted:
        _spawn_ocr_for_day(day)

    return {
        "ok": True,
        "batch_id": batch_id,
        "event_date": day,
        "accepted": len(accepted),
        "items": accepted,
        "errors": errors,
        "limits": {
            "max_files": MAX_FILES_PER_REQUEST,
            "max_bytes_per_file": MAX_BYTES_PER_FILE,
            "max_bytes_per_batch": MAX_BYTES_PER_REQUEST,
        },
    }


def _parse_hm(value: str, *, default_hm: str = "12:00") -> Tuple[int, int]:
    raw = str(value or "").strip()
    if "T" in raw:
        raw = raw.split("T", 1)[1]
    raw = raw[:5]
    try:
        parts = raw.split(":")
        h = max(0, min(23, int(parts[0])))
        m = max(0, min(59, int(parts[1] if len(parts) > 1 else 0)))
        return h, m
    except Exception:
        try:
            parts = default_hm.split(":")
            return int(parts[0]), int(parts[1])
        except Exception:
            return 12, 0


def _minutes_of_day(h: int, m: int) -> int:
    return max(0, min(24 * 60, h * 60 + m))


def _hm_str(minutes: int) -> str:
    minutes = max(0, min(24 * 60 - 1, int(minutes)))
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def _preview_text(text: str, *, limit: int = 36) -> str:
    body = re.sub(r"\s+", " ", str(text or "").strip())
    if len(body) <= limit:
        return body
    return body[: max(1, limit - 1)].rstrip() + "…"


def _color_index_for_id(item_id: str) -> int:
    # Stable 0..7 palette index
    h = 0
    for ch in str(item_id or ""):
        h = (h * 31 + ord(ch)) & 0xFFFFFFFF
    return int(h % 8)


def _event_to_timeline_node(item: Dict[str, Any], *, event_day: str) -> Dict[str, Any]:
    """Map stored event → timeline node (legacy events get fallback window)."""
    item_id = str(item.get("id") or "")
    text = str(item.get("text") or item.get("ocr_text") or "").strip()
    kind = str(item.get("kind") or "image").strip() or "image"

    start_raw = str(item.get("time_start") or "").strip()
    end_raw = str(item.get("time_end") or "").strip()
    if not start_raw:
        # Fallback: uploaded_at clock → 30min segment
        uploaded = str(item.get("uploaded_at") or "")
        if "T" in uploaded:
            start_raw = uploaded.split("T", 1)[1][:5]
        else:
            start_raw = "12:00"
    sh, sm = _parse_hm(start_raw)
    start_min = _minutes_of_day(sh, sm)
    if end_raw:
        eh, em = _parse_hm(end_raw)
        end_min = _minutes_of_day(eh, em)
    else:
        end_min = min(24 * 60, start_min + 30)
    if end_min <= start_min:
        end_min = min(24 * 60, start_min + 15)

    media: List[Dict[str, Any]] = []
    rel = str(item.get("media_path") or "").strip()
    if rel:
        media.append({"media_path": rel, "filename": item.get("filename") or ""})
    extra_media = item.get("media") if isinstance(item.get("media"), list) else []
    for m in extra_media:
        if isinstance(m, dict) and m.get("media_path"):
            media.append(
                {
                    "media_path": m.get("media_path"),
                    "filename": m.get("filename") or "",
                }
            )

    affairs = str(item.get("affairs") or "").strip()
    schedule_status = str(item.get("schedule_status") or "").strip()
    if kind == "planned" and not text:
        if schedule_status == "cancelled":
            preview = _preview_text(f"已取消 · {affairs or '日程'}", limit=36)
        else:
            preview = _preview_text(f"预定 · {affairs or '日程'}", limit=36)
    elif kind == "planned" and schedule_status == "cancelled":
        preview = _preview_text(f"已取消 · {text or affairs}", limit=36)
    else:
        preview = _preview_text(text, limit=36)

    return {
        "id": item_id,
        "event_date": event_day,
        "time_start": _hm_str(start_min),
        "time_end": _hm_str(end_min),
        "start_minutes": start_min,
        "end_minutes": end_min,
        "kind": kind,
        "text": text,
        "text_preview": preview,
        "affairs": affairs,
        "schedule_id": str(item.get("schedule_id") or "").strip(),
        "schedule_status": schedule_status or ("planned" if kind == "planned" else ""),
        "color_index": int(item.get("color_index") if item.get("color_index") is not None else _color_index_for_id(item_id)),
        "media": media,
        "media_count": len(media),
        "ocr_status": item.get("ocr_status"),
        "struct_status": item.get("struct_status"),
        "source": item.get("source"),
        "uploaded_at": item.get("uploaded_at"),
    }


def list_timeline(day: Optional[str] = None) -> Dict[str, Any]:
    event_day, err = _normalize_event_date(day)
    if err:
        return {"ok": False, "error": err}
    events = store.load_day_events(event_day)
    nodes = [_event_to_timeline_node(ev, event_day=event_day) for ev in events]
    nodes.sort(key=lambda n: (int(n.get("start_minutes") or 0), str(n.get("id") or "")))
    unprocessed = sum(
        1
        for node in nodes
        if str(node.get("kind") or "") == "planned"
        and str(node.get("schedule_status") or "planned") == "planned"
    )
    return {
        "ok": True,
        "event_date": event_day,
        "nodes": nodes,
        "count": len(nodes),
        "unprocessed_planned": unprocessed,
    }


def list_timeline_range(
    *,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
) -> Dict[str, Any]:
    """List timeline nodes across inclusive [start_date, end_date] (default: today only)."""
    from datetime import date, timedelta

    start, err_s = _normalize_event_date(start_date)
    if err_s:
        return {"ok": False, "error": err_s}
    end, err_e = _normalize_event_date(end_date or start_date)
    if err_e:
        return {"ok": False, "error": err_e}
    if end < start:
        start, end = end, start

    try:
        d0 = date.fromisoformat(start)
        d1 = date.fromisoformat(end)
    except Exception:
        return {"ok": False, "error": "invalid date range"}

    # Cap range to avoid huge responses
    if (d1 - d0).days > 31:
        return {"ok": False, "error": "date range too large (max 31 days)"}

    days: List[Dict[str, Any]] = []
    all_nodes: List[Dict[str, Any]] = []
    cur = d0
    while cur <= d1:
        day_s = cur.isoformat()
        day_res = list_timeline(day_s)
        nodes = list(day_res.get("nodes") or []) if day_res.get("ok") else []
        days.append({"event_date": day_s, "nodes": nodes, "count": len(nodes)})
        all_nodes.extend(nodes)
        cur += timedelta(days=1)

    return {
        "ok": True,
        "start_date": start,
        "end_date": end,
        "days": days,
        "nodes": all_nodes,
        "count": len(all_nodes),
    }


def create_timeline_node(
    *,
    event_date: Optional[str] = None,
    time_start: str = "",
    time_end: str = "",
    text: str = "",
    source: str = "mobile_timeline",
    color_index: Optional[int] = None,
) -> Dict[str, Any]:
    day, err = _normalize_event_date(event_date)
    if err:
        return {"ok": False, "error": err}
    body = str(text or "").strip()
    if len(body) > 4000:
        return {"ok": False, "error": "text too long (max 4000)"}

    sh, sm = _parse_hm(time_start or "12:00")
    start_min = _minutes_of_day(sh, sm)
    if time_end:
        eh, em = _parse_hm(time_end)
        end_min = _minutes_of_day(eh, em)
    else:
        end_min = min(24 * 60, start_min + 30)
    if end_min <= start_min:
        end_min = min(24 * 60, start_min + 15)

    store.ensure_dirs()
    item_id = store.new_item_id()
    now = datetime.now().isoformat(timespec="seconds")
    cidx = int(color_index) if color_index is not None else _color_index_for_id(item_id)
    cidx = max(0, min(7, cidx))
    event = {
        "id": item_id,
        "kind": "text" if body else "segment",
        "source": str(source or "mobile_timeline").strip() or "mobile_timeline",
        "filename": "",
        "media_path": "",
        "media": [],
        "uploaded_at": now,
        "event_date": day,
        "time_start": _hm_str(start_min),
        "time_end": _hm_str(end_min),
        "color_index": cidx,
        "client_batch_id": store.new_item_id(),
        "mime": "text/plain",
        "byte_size": len(body.encode("utf-8")),
        "ocr_status": "done",
        "ocr_attempts": 0,
        "ocr_text": body,
        "char_count": len(body),
        "struct_status": "pending",
        "struct_meta": {},
        "text": body,
    }
    store.append_event(day, event)
    node = _event_to_timeline_node(event, event_day=day)
    return {"ok": True, "event_date": day, "node": node}


def update_timeline_node(
    item_id: str,
    *,
    event_date: Optional[str] = None,
    time_start: Optional[str] = None,
    time_end: Optional[str] = None,
    text: Optional[str] = None,
    color_index: Optional[int] = None,
) -> Dict[str, Any]:
    day, err = _normalize_event_date(event_date)
    if err:
        return {"ok": False, "error": err}
    iid = str(item_id or "").strip()
    if not iid:
        return {"ok": False, "error": "item_id required"}

    events = store.load_day_events(day)
    found = None
    for ev in events:
        if str(ev.get("id") or "") == iid:
            found = ev
            break
    if found is None:
        # Search all days if date wrong
        for d in store.list_event_days():
            for ev in store.load_day_events(d):
                if str(ev.get("id") or "") == iid:
                    found = ev
                    day = d
                    break
            if found is not None:
                break
    if found is None:
        return {"ok": False, "error": "node not found"}

    patch: Dict[str, Any] = {}
    if text is not None:
        body = str(text).strip()
        if len(body) > 4000:
            return {"ok": False, "error": "text too long (max 4000)"}
        patch["text"] = body
        patch["ocr_text"] = body
        patch["char_count"] = len(body)
        found_kind = str(found.get("kind") or "")
        if body and found_kind in {"segment", "image"}:
            patch["kind"] = "text" if not found.get("media_path") else "mixed"
        if found_kind == "planned" or found.get("schedule_id"):
            if body:
                patch["schedule_status"] = "filled"
                patch["struct_status"] = "pending"
                patch["struct_meta"] = {}
                patch["kind"] = "planned"
            elif str(found.get("schedule_status") or "") != "cancelled":
                patch["schedule_status"] = "planned"
                patch["struct_status"] = "skip"
    if time_start is not None or time_end is not None:
        sh, sm = _parse_hm(time_start if time_start is not None else str(found.get("time_start") or "12:00"))
        start_min = _minutes_of_day(sh, sm)
        if time_end is not None:
            eh, em = _parse_hm(time_end)
            end_min = _minutes_of_day(eh, em)
        else:
            end_raw = str(found.get("time_end") or "")
            if end_raw:
                eh, em = _parse_hm(end_raw)
                end_min = _minutes_of_day(eh, em)
            else:
                end_min = min(24 * 60, start_min + 30)
        if end_min <= start_min:
            end_min = min(24 * 60, start_min + 15)
        patch["time_start"] = _hm_str(start_min)
        patch["time_end"] = _hm_str(end_min)
    if color_index is not None:
        patch["color_index"] = max(0, min(7, int(color_index)))

    updated = store.update_event(day, iid, patch)
    if updated is None:
        return {"ok": False, "error": "update failed"}
    return {"ok": True, "event_date": day, "node": _event_to_timeline_node(updated, event_day=day)}


def delete_timeline_node(item_id: str, *, event_date: Optional[str] = None) -> Dict[str, Any]:
    day, err = _normalize_event_date(event_date)
    if err:
        return {"ok": False, "error": err}
    iid = str(item_id or "").strip()
    if not iid:
        return {"ok": False, "error": "item_id required"}
    # Prefer given day, else scan
    days = [day] if event_date else store.list_event_days()
    if event_date:
        days = [day]
    else:
        days = store.list_event_days()
    for d in days:
        events = store.load_day_events(d)
        next_events = [e for e in events if str(e.get("id") or "") != iid]
        if len(next_events) != len(events):
            store.save_day_events(d, next_events)
            return {"ok": True, "deleted": iid, "event_date": d}
    return {"ok": False, "error": "node not found"}


def ingest_text(
    text: str,
    *,
    source: str = "mobile_text",
    client_batch_id: str = "",
    event_date: Optional[str] = None,
    time_start: str = "",
    time_end: str = "",
) -> Dict[str, Any]:
    """Accept a plain text life note (no OCR). Ready for day structure immediately."""
    body = str(text or "").strip()
    if not body:
        return {"ok": False, "error": "empty text", "accepted": 0, "items": [], "errors": ["empty text"]}
    if len(body) > 4000:
        return {
            "ok": False,
            "error": "text too long (max 4000)",
            "accepted": 0,
            "items": [],
            "errors": ["text too long (max 4000)"],
        }

    # Prefer timeline node when times provided or source is timeline/quick note
    if time_start or time_end or str(source or "").startswith("mobile_timeline") or source == "mobile_quick":
        node_res = create_timeline_node(
            event_date=event_date,
            time_start=time_start,
            time_end=time_end,
            text=body,
            source=source or "mobile_text",
        )
        if not node_res.get("ok"):
            return {
                "ok": False,
                "error": node_res.get("error") or "create failed",
                "accepted": 0,
                "items": [],
                "errors": [str(node_res.get("error") or "create failed")],
            }
        node = node_res.get("node") or {}
        return {
            "ok": True,
            "batch_id": str(node.get("id") or ""),
            "event_date": node_res.get("event_date"),
            "accepted": 1,
            "items": [
                {
                    "item_id": node.get("id"),
                    "event_date": node_res.get("event_date"),
                    "ocr_status": "done",
                    "struct_status": "pending",
                    "kind": "text",
                    "time_start": node.get("time_start"),
                    "time_end": node.get("time_end"),
                }
            ],
            "node": node,
            "errors": [],
        }

    day, date_error = _normalize_event_date(event_date)
    if date_error:
        return {"ok": False, "error": date_error, "accepted": 0, "items": [], "errors": [date_error]}

    store.ensure_dirs()
    batch_id = str(client_batch_id or "").strip() or store.new_item_id()
    item_id = store.new_item_id()
    now = datetime.now().isoformat(timespec="seconds")
    # Default window around "now" for plain notes
    now_dt = datetime.now()
    start_min = now_dt.hour * 60 + max(0, now_dt.minute - 15)
    end_min = min(24 * 60, start_min + 30)
    event = {
        "id": item_id,
        "kind": "text",
        "source": str(source or "mobile_text").strip() or "mobile_text",
        "filename": "",
        "media_path": "",
        "uploaded_at": now,
        "event_date": day,
        "time_start": _hm_str(start_min),
        "time_end": _hm_str(end_min),
        "color_index": _color_index_for_id(item_id),
        "client_batch_id": batch_id,
        "mime": "text/plain",
        "byte_size": len(body.encode("utf-8")),
        "ocr_status": "done",
        "ocr_attempts": 0,
        "ocr_text": body,
        "char_count": len(body),
        "struct_status": "pending",
        "struct_meta": {},
        "text": body,
    }
    store.append_event(day, event)
    return {
        "ok": True,
        "batch_id": batch_id,
        "event_date": day,
        "accepted": 1,
        "items": [
            {
                "item_id": item_id,
                "event_date": day,
                "ocr_status": "done",
                "struct_status": "pending",
                "kind": "text",
                "time_start": event["time_start"],
                "time_end": event["time_end"],
            }
        ],
        "errors": [],
    }


def get_batch_status(batch_id: str, *, day: Optional[str] = None) -> Dict[str, Any]:
    """Aggregate status for a client_batch_id (optionally scoped to a day)."""
    bid = str(batch_id or "").strip()
    if not bid:
        return {"ok": False, "error": "batch_id required"}
    days = [str(day)[:10]] if day else store.list_event_days()
    items: List[Dict[str, Any]] = []
    counts = {
        "total": 0,
        "ocr_pending": 0,
        "ocr_running": 0,
        "ocr_done": 0,
        "ocr_failed": 0,
        "struct_pending": 0,
        "struct_done": 0,
    }
    for event_day in days:
        for item in store.load_day_events(event_day):
            if str(item.get("client_batch_id") or "") != bid:
                continue
            ocr = str(item.get("ocr_status") or "")
            struct = str(item.get("struct_status") or "")
            counts["total"] += 1
            if ocr == "pending":
                counts["ocr_pending"] += 1
            elif ocr == "running":
                counts["ocr_running"] += 1
            elif ocr == "done":
                counts["ocr_done"] += 1
            elif ocr == "failed":
                counts["ocr_failed"] += 1
            if struct == "pending":
                counts["struct_pending"] += 1
            elif struct == "done":
                counts["struct_done"] += 1
            items.append(
                {
                    "id": item.get("id"),
                    "event_date": item.get("event_date") or event_day,
                    "filename": item.get("filename"),
                    "ocr_status": ocr,
                    "ocr_attempts": item.get("ocr_attempts"),
                    "struct_status": struct,
                    "char_count": item.get("char_count"),
                }
            )
    label = "批次无数据"
    if counts["total"] == 0:
        label = "批次无数据"
    elif counts["ocr_pending"] + counts["ocr_running"] > 0:
        label = f"批次 {counts['total']} 张 · 识别中"
    elif counts["ocr_failed"] > 0:
        label = f"批次 {counts['total']} 张 · OCR失败 {counts['ocr_failed']}"
    elif counts["struct_pending"] > 0:
        label = f"批次 {counts['total']} 张 · 待整理"
    else:
        label = f"批次 {counts['total']} 张 · 已就绪"
    return {
        "ok": True,
        "batch_id": bid,
        "counts": counts,
        "items": items,
        "label": label,
    }


def _spawn_ocr_for_day(day: str) -> None:
    thread = threading.Thread(
        target=process_pending_ocr,
        kwargs={"day": day},
        name=f"life-ocr-{day}",
        daemon=True,
    )
    thread.start()


def _ocr_one_item(event_day: str, item: Dict[str, Any]) -> Tuple[str, str]:
    """Returns (item_id, outcome) where outcome is done|failed|missing."""
    item_id = str(item.get("id") or "")
    rel = str(item.get("media_path") or "")
    abs_path = store.resolve_media_path(rel)
    if not abs_path.exists():
        store.update_event(
            event_day,
            item_id,
            {"ocr_status": "failed", "ocr_text": "", "char_count": 0, "ocr_error": "media missing"},
        )
        return item_id, "missing"

    attempts = int(item.get("ocr_attempts") or 0)
    text = ""
    last_err = ""
    for attempt in range(1, OCR_MAX_ATTEMPTS + 1):
        attempts = int(item.get("ocr_attempts") or 0) + 1
        try:
            text = ocr_image_file(abs_path)
        except Exception as exc:
            last_err = str(exc)
            text = ""
        store.update_event(event_day, item_id, {"ocr_attempts": attempts})
        if text:
            store.update_event(
                event_day,
                item_id,
                {
                    "ocr_status": "done",
                    "ocr_text": text,
                    "char_count": len(text),
                    "ocr_attempts": attempts,
                    "ocr_error": "",
                },
            )
            return item_id, "done"
        # brief backoff via re-read status; no sleep long to keep queue moving
        item["ocr_attempts"] = attempts
        if attempt < OCR_MAX_ATTEMPTS:
            continue
    store.update_event(
        event_day,
        item_id,
        {
            "ocr_status": "failed",
            "ocr_text": "",
            "char_count": 0,
            "ocr_attempts": attempts,
            "ocr_error": last_err or "empty ocr",
        },
    )
    return item_id, "failed"


def process_pending_ocr(day: Optional[str] = None) -> Dict[str, Any]:
    """Run OCR for pending items with limited concurrency and retries."""
    days = [day] if day else store.list_event_days()
    claimed: List[Tuple[str, Dict[str, Any]]] = []

    # Claim pending items under lock so concurrent workers don't double-OCR.
    with _ocr_claim_lock:
        for event_day in days:
            events = store.load_day_events(event_day)
            for item in events:
                status = str(item.get("ocr_status") or "")
                if status not in {"pending", "failed"}:
                    continue
                # Retry failed only if attempts remain
                attempts = int(item.get("ocr_attempts") or 0)
                if status == "failed" and attempts >= OCR_MAX_ATTEMPTS:
                    continue
                if status == "failed":
                    # re-queue failed with remaining attempts
                    pass
                item_id = str(item.get("id") or "")
                store.update_event(
                    event_day,
                    item_id,
                    {"ocr_status": "running"},
                )
                claimed.append((event_day, dict(item)))

    processed = 0
    failed = 0
    if not claimed:
        return {"processed": 0, "failed": 0, "days": days, "claimed": 0}

    with ThreadPoolExecutor(max_workers=OCR_MAX_WORKERS) as pool:
        futures = [
            pool.submit(_ocr_one_item, event_day, item) for event_day, item in claimed
        ]
        for fut in as_completed(futures):
            try:
                _id, outcome = fut.result()
                if outcome == "done":
                    processed += 1
                else:
                    failed += 1
            except Exception:
                failed += 1
                logger.exception("life ocr worker failed")

    return {
        "processed": processed,
        "failed": failed,
        "days": days,
        "claimed": len(claimed),
        "workers": OCR_MAX_WORKERS,
        "max_attempts": OCR_MAX_ATTEMPTS,
    }


def get_day_status(day: Optional[str] = None) -> Dict[str, Any]:
    event_day = str(day or _today())[:10]
    events = store.load_day_events(event_day)
    counts = {
        "total": len(events),
        "ocr_pending": 0,
        "ocr_running": 0,
        "ocr_done": 0,
        "ocr_failed": 0,
        "struct_pending": 0,
        "struct_done": 0,
        "struct_failed": 0,
        "struct_skipped": 0,
    }
    for item in events:
        ocr = str(item.get("ocr_status") or "")
        struct = str(item.get("struct_status") or "")
        if ocr == "pending":
            counts["ocr_pending"] += 1
        elif ocr == "running":
            counts["ocr_running"] += 1
        elif ocr == "done":
            counts["ocr_done"] += 1
        elif ocr == "failed":
            counts["ocr_failed"] += 1
        if struct == "pending":
            counts["struct_pending"] += 1
        elif struct == "done":
            counts["struct_done"] += 1
        elif struct == "failed":
            counts["struct_failed"] += 1
        elif struct in {"skipped_empty", "skipped"}:
            counts["struct_skipped"] += 1

    label = "暂无记录"
    if counts["total"] == 0:
        label = "今日还没有记录"
    elif counts["ocr_pending"] + counts["ocr_running"] > 0:
        label = f"今日 {counts['total']} 条 · 识别中"
    elif counts["ocr_failed"] > 0 and counts["struct_pending"] > 0:
        label = f"今日 {counts['total']} 条 · OCR失败 {counts['ocr_failed']} · 待整理"
    elif counts["ocr_failed"] > 0:
        label = f"今日 {counts['total']} 条 · OCR失败 {counts['ocr_failed']}"
    elif counts["struct_pending"] > 0:
        label = f"今日 {counts['total']} 条 · 待整理"
    elif counts["struct_done"] + counts["struct_skipped"] >= counts["total"]:
        label = f"今日 {counts['total']} 条 · 已整理"
    else:
        label = f"今日 {counts['total']} 条"

    return {
        "event_date": event_day,
        "counts": counts,
        "label": label,
    }


def _structure_ready_body(item: Dict[str, Any]) -> str:
    """Text usable for day structure: user note or OCR body."""
    text = str(item.get("text") or "").strip()
    if text:
        return text
    return str(item.get("ocr_text") or "").strip()


def run_day_structure(day: str, *, force: bool = False) -> Dict[str, Any]:
    """
    Structure ready events for one day into account/diet (+ notes for promote).
    Includes pure text timeline notes (ocr may already be done) and image OCR.
    Default: struct_status in pending/failed; skip empty bodies.
    """
    event_day = str(day)[:10]
    with _structure_lock:
        # Ensure OCR finished for pending images first
        process_pending_ocr(event_day)
        events = store.load_day_events(event_day)
        ready: List[Dict[str, Any]] = []
        empty_ids: List[str] = []
        for item in events:
            item_id = str(item.get("id") or "")
            struct_status = str(item.get("struct_status") or "pending")
            ocr_status = str(item.get("ocr_status") or "")
            if not force and struct_status not in {"pending", "failed"}:
                continue
            # Images still waiting for OCR
            if ocr_status == "pending" and str(item.get("media_path") or "").strip():
                continue
            if ocr_status == "running":
                continue
            body = _structure_ready_body(item)
            # Failed OCR with no fallback text → skip empty
            if ocr_status == "failed" and not body:
                empty_ids.append(item_id)
                continue
            if not body:
                empty_ids.append(item_id)
                continue
            # Normalize so structure pack always sees ocr_text/text
            if body and (
                not str(item.get("ocr_text") or "").strip()
                or not str(item.get("text") or "").strip()
            ):
                item = dict(item)
                if not str(item.get("ocr_text") or "").strip():
                    item["ocr_text"] = body
                if not str(item.get("text") or "").strip():
                    item["text"] = body
            ready.append(item)

        for item_id in empty_ids:
            store.update_event(
                event_day,
                item_id,
                {
                    "struct_status": "skipped_empty",
                    "struct_meta": {"reason": "no_text_body"},
                },
            )

        if not ready:
            store.save_state({"last_structure_day": event_day, "last_structure_result": "empty"})
            return {
                "ok": True,
                "event_date": event_day,
                "items": 0,
                "accounts_written": 0,
                "diet_written": 0,
                "skipped_empty": len(empty_ids),
            }

        try:
            payload, stats = structure_day_items(event_day, ready)
        except Exception as exc:
            logger.exception("day structure failed for %s", event_day)
            for item in ready:
                store.update_event(
                    event_day,
                    str(item.get("id") or ""),
                    {
                        "struct_status": "failed",
                        "struct_meta": {"error": str(exc)[:300]},
                    },
                )
            return {"ok": False, "event_date": event_day, "error": str(exc)}

        promote_stats: Dict[str, Any] = {}
        try:
            from server.app.core_tool.services.life_events.promote import promote_structured_day

            promote_stats = promote_structured_day(event_day, payload if isinstance(payload, dict) else {})
        except Exception as prom_exc:
            logger.warning("life promote failed for %s: %s", event_day, prom_exc)
            promote_stats = {"ok": False, "error": str(prom_exc)}

        # Wave 2: structured rows → working memory (life_capture) → graph/facts
        memory_bridge_stats: Dict[str, Any] = {}
        try:
            from server.app.core_tool.services.life_events.memory_bridge import (
                bridge_structure_to_graph_memory,
            )

            memory_bridge_stats = bridge_structure_to_graph_memory(
                event_day,
                payload if isinstance(payload, dict) else {},
                ready_events=ready,
                promote=True,
            )
        except Exception as bridge_exc:
            logger.warning("life memory bridge failed for %s: %s", event_day, bridge_exc)
            memory_bridge_stats = {"ok": False, "error": str(bridge_exc)}

        meta = {
            "accounts_written": stats.get("accounts_written"),
            "diet_written": stats.get("diet_written"),
            "notes": stats.get("notes"),
            "structured_at": datetime.now().isoformat(timespec="seconds"),
            "promote": promote_stats,
            "memory_bridge": memory_bridge_stats,
        }
        for item in ready:
            store.update_event(
                event_day,
                str(item.get("id") or ""),
                {"struct_status": "done", "struct_meta": meta},
            )

        store.save_state(
            {
                "last_structure_day": event_day,
                "last_structure_result": meta,
            }
        )
        return {
            "ok": True,
            "event_date": event_day,
            "items": len(ready),
            "skipped_empty": len(empty_ids),
            **meta,
        }


def run_day_structure_for_yesterday() -> Dict[str, Any]:
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    return run_day_structure(yesterday, force=False)


def run_pending_structure_up_to_yesterday() -> Dict[str, Any]:
    """Structure all past days that still have pending items (safety net)."""
    today = date.today().isoformat()
    results = []
    for day in store.list_event_days():
        if day >= today:
            continue
        events = store.load_day_events(day)
        needs = any(
            str(item.get("struct_status") or "pending") in {"pending", "failed"}
            and str(item.get("ocr_status") or "") in {"done", "failed", "pending"}
            for item in events
        )
        if needs:
            results.append(run_day_structure(day, force=False))
    return {"ok": True, "runs": results}
