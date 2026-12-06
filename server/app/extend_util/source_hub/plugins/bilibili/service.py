from __future__ import annotations

"""Bilibili channel services: recommend, sync, warehouse via materials, media pipeline."""

import hashlib
import json
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

from server.app.extend_util.source_hub.materials import materials_service

from .auth_session import auth_status, logout, set_cookie, start_qr_login
from .bridge import (
    apply_host_profile,
    channel_data_dir,
    ensure_bilinote_path,
    load_host_config,
    profile_from_host,
    video_meta_to_item,
)


CHANNEL = "bilibili"
_BVID_RE = re.compile(r"^[A-Za-z0-9_-]{1,80}$")


def _title_transcript_quality(title: str, transcript_text: str) -> Dict[str, Any]:
    """Flag likely title/transcript mix-ups without spending model tokens."""
    title_text = re.sub(r"\s+", " ", str(title or "")).strip()
    body = re.sub(r"\s+", " ", str(transcript_text or "")).strip().lower()
    if not title_text or len(body) < 120:
        return {
            "status": "unknown",
            "reason": "标题或转录内容不足，无法自动核对",
            "matched_terms": [],
            "checked_terms": [],
        }

    latin_terms = {
        token.lower()
        for token in re.findall(r"[A-Za-z][A-Za-z0-9+#._-]{1,}", title_text)
        if token.lower() not in {"video", "bilibili", "www", "com"}
    }
    cjk_terms: list[str] = []
    for run in re.findall(r"[\u4e00-\u9fff]{2,}", title_text):
        cjk_terms.extend(run[index : index + 2] for index in range(len(run) - 1))
    generic = {
        "视频", "教程", "入门", "最新", "全套", "干货", "分享", "一个", "什么",
        "怎么", "如何", "可以", "这个", "那个", "我们", "你们", "真的", "就是",
        "分不", "不清", "只会", "就别", "不要", "没有", "还是", "现在", "已经",
    }
    cjk_terms = [term for term in dict.fromkeys(cjk_terms) if term not in generic]
    checked = list(sorted(latin_terms)) + cjk_terms[:40]
    matched_latin = [term for term in sorted(latin_terms) if term in body]
    matched_cjk = [term for term in cjk_terms[:40] if term in body]
    matched = matched_latin + matched_cjk
    latin_conflict = len(latin_terms) >= 2 and not matched_latin and len(matched_cjk) < 3
    cjk_conflict = not latin_terms and len(cjk_terms) >= 6 and len(matched_cjk) < 2
    if latin_conflict or cjk_conflict:
        return {
            "status": "needs_review",
            "reason": "标题与转录没有检测到有效内容重合，可能串用了字幕或缓存",
            "matched_terms": [],
            "checked_terms": checked[:20],
        }
    return {
        "status": "passed",
        "reason": "标题与转录通过轻量一致性检查",
        "matched_terms": matched[:12],
        "checked_terms": checked[:20],
    }


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _normalize_bvid(value: str) -> str:
    bvid = str(value or "").strip()
    if not _BVID_RE.fullmatch(bvid):
        raise ValueError("invalid bvid")
    return bvid


def _study_dir() -> Path:
    path = channel_data_dir() / "studies"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _study_path(bvid: str) -> Path:
    return _study_dir() / f"{_normalize_bvid(bvid)}.json"


def _load_study(bvid: str) -> dict:
    path = _study_path(bvid)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _save_study(bvid: str, data: dict) -> None:
    path = _study_path(bvid)
    data = dict(data)
    data["bvid"] = _normalize_bvid(bvid)
    data["updated_at"] = _now()
    fd, temp_name = tempfile.mkstemp(dir=str(path.parent), prefix=f".{bvid}.", suffix=".tmp")
    try:
        with open(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        Path(temp_name).replace(path)
    except Exception:
        Path(temp_name).unlink(missing_ok=True)
        raise


def _timestamp(value: Any) -> str:
    if value in (None, ""):
        return ""
    if isinstance(value, str) and ":" in value:
        return value
    try:
        seconds = max(0, int(float(value)))
    except (TypeError, ValueError):
        return ""
    return f"{seconds // 3600:02d}:{(seconds % 3600) // 60:02d}:{seconds % 60:02d}"


def _transcript_from_path(path: Path) -> dict:
    if not path.is_file():
        return {"available": False, "path": "", "text": "", "segments": [], "version": ""}
    raw_bytes = path.read_bytes()
    raw_text = raw_bytes.decode("utf-8", errors="replace")
    try:
        payload = json.loads(raw_text)
    except json.JSONDecodeError:
        payload = {"full_text": raw_text}
    if not isinstance(payload, dict):
        payload = {"full_text": raw_text}
    text = str(payload.get("full_text") or payload.get("text") or payload.get("content") or "").strip()
    raw_segments = payload.get("segments") if isinstance(payload.get("segments"), list) else []
    segments: list[dict] = []
    for index, row in enumerate(raw_segments, start=1):
        if not isinstance(row, dict):
            continue
        segment_text = str(row.get("text") or row.get("content") or row.get("sentence") or "").strip()
        if not segment_text:
            continue
        start = row.get("start") if "start" in row else row.get("start_time")
        end = row.get("end") if "end" in row else row.get("end_time")
        label = _timestamp(start) or f"P{index}"
        segments.append(
            {
                "ref": f"S{index}",
                "label": label,
                "start": start,
                "end": end,
                "text": segment_text,
            }
        )
    if not text and segments:
        text = "\n".join(item["text"] for item in segments)
    if not segments and text:
        blocks = [part.strip() for part in re.split(r"\n{2,}", text) if part.strip()]
        if not blocks:
            blocks = [text]
        segments = [
            {"ref": f"S{index}", "label": f"P{index}", "start": None, "end": None, "text": block}
            for index, block in enumerate(blocks, start=1)
        ]
    return {
        "available": bool(text),
        "path": str(path),
        "text": text,
        "segments": segments,
        "version": hashlib.sha256(raw_bytes).hexdigest()[:16],
        "engine": str(payload.get("engine") or ""),
        "source": str(payload.get("source") or ""),
        "language": str(payload.get("language") or ""),
    }


def _note_snapshot(bvid: str, path: Path, *, style: str, transcript_version: str) -> dict | None:
    if not path.is_file():
        return None
    content = path.read_text(encoding="utf-8")
    if not content.strip():
        return None
    digest = hashlib.sha256(content.encode("utf-8")).hexdigest()[:16]
    versions = channel_data_dir() / "notes" / "versions"
    versions.mkdir(parents=True, exist_ok=True)
    snapshot_path = versions / f"{_normalize_bvid(bvid)}-{digest}.md"
    if not snapshot_path.exists():
        snapshot_path.write_text(content, encoding="utf-8")
    return {
        "note_id": f"note-{digest}",
        "path": str(snapshot_path),
        "content": content,
        "style": style,
        "transcript_version": transcript_version,
        "created_at": _now(),
    }


def _append_note_revision(bvid: str, revision: dict | None) -> None:
    if not revision:
        return
    study = _load_study(bvid)
    rows = [row for row in study.get("notes", []) if isinstance(row, dict)]
    rows = [row for row in rows if row.get("note_id") != revision.get("note_id")]
    rows.insert(0, revision)
    study["notes"] = rows[:20]
    _save_study(bvid, study)


def _append_study_revision(bvid: str, key: str, revision: dict | None) -> None:
    """Keep generated artifacts versioned without mixing their purposes.

    ``notes`` remains the legacy video-wide AI note.  Review notes are a
    separate, interaction-led artifact and therefore live under
    ``review_notes`` in the study manifest.
    """
    if not revision:
        return
    study = _load_study(bvid)
    rows = [row for row in study.get(key, []) if isinstance(row, dict)]
    rows = [row for row in rows if row.get("note_id") != revision.get("note_id")]
    rows.insert(0, revision)
    study[key] = rows[:20]
    _save_study(bvid, study)


def _source_ref_index(transcript: dict) -> dict[str, dict]:
    return {
        str(segment.get("ref")): segment
        for segment in transcript.get("segments") or []
        if isinstance(segment, dict) and segment.get("ref")
    }


def _outline_groups(transcript: dict, *, max_chars: int = 900) -> list[dict]:
    """Build timestamped, readable chunks before asking a model to name them."""
    groups: list[dict] = []
    current: list[dict] = []
    size = 0
    for segment in transcript.get("segments") or []:
        if not isinstance(segment, dict) or not str(segment.get("text") or "").strip():
            continue
        text = str(segment.get("text") or "").strip()
        if current and size + len(text) > max_chars:
            groups.append(current)
            current, size = [], 0
        current.append(segment)
        size += len(text)
    if current:
        groups.append(current)
    if not groups and str(transcript.get("text") or "").strip():
        groups = [[{"ref": "S1", "label": "全文", "start": None, "end": None, "text": transcript["text"]}]]

    rows: list[dict] = []
    for index, group in enumerate(groups, start=1):
        rows.append(
            {
                "id": f"O{index}",
                "start": group[0].get("start"),
                "end": group[-1].get("end"),
                "start_label": str(group[0].get("label") or f"第{index}段"),
                "end_label": str(group[-1].get("label") or f"第{index}段"),
                "source_refs": [str(item.get("ref")) for item in group if item.get("ref")],
                "text": " ".join(str(item.get("text") or "").strip() for item in group),
            }
        )
    return rows


def _fallback_section_summary(text: str) -> str:
    compact = re.sub(r"\s+", " ", str(text or "")).strip()
    if not compact:
        return "此段没有可用转录文本。"
    sentence = re.split(r"(?<=[。！？!?])", compact, maxsplit=1)[0].strip()
    return sentence[:180] + ("…" if len(sentence) > 180 else "")


def _study_model(message: str, prompt: str) -> str:
    from server.app.core_tool.core.chat_llm import Chat_llm_raw

    return str(Chat_llm_raw(message=message, prompt=prompt, flag=0) or "").strip()


def _json_object_from_model(raw: str) -> dict:
    if not raw:
        return {}
    candidate = raw.strip()
    fenced = re.search(r"```(?:json)?\s*([\s\S]*?)```", candidate, re.I)
    if fenced:
        candidate = fenced.group(1).strip()
    if not candidate.startswith("{"):
        matched = re.search(r"\{[\s\S]*\}", candidate)
        candidate = matched.group(0) if matched else candidate
    try:
        parsed = json.loads(candidate)
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def generate_outline(bvid: str) -> Dict[str, Any]:
    """Store a video map: concise summaries tied to ranges of the transcript."""
    bvid = _normalize_bvid(bvid)
    cfg = load_host_config()
    transcript = _transcript_from_path(Path(cfg.transcript_dir) / f"{bvid}.json")
    if not transcript.get("available"):
        raise ValueError("请先完成转录，再生成视频导览")
    groups = _outline_groups(transcript)
    fallback_rows = [
        {
            **{key: value for key, value in group.items() if key != "text"},
            "summary": _fallback_section_summary(group["text"]),
        }
        for group in groups
    ]
    prompt_sections = "\n\n".join(
        f"{group['id']} [{group['start_label']}–{group['end_label']}] refs={','.join(group['source_refs'])}\n{group['text']}"
        for group in groups
    )
    model_data: dict = {}
    try:
        model_data = _json_object_from_model(
            _study_model(
                "请生成视频分段导览。",
                "你是视频学习导览助手。只能依据下面的转录文本，不要补充画面信息或外部知识。"
                "每段只说明‘这一段在做什么/讲什么’，方便用户决定是否细看，而不是代替用户学习。"
                "返回严格 JSON：{\"overall_summary\":\"不超过120字\",\"sections\":[{\"id\":\"O1\",\"summary\":\"不超过70字\"}]}。\n\n"
                + prompt_sections,
            )
        )
    except Exception:
        # A useful, source-preserving outline is preferable to making this
        # learning workflow unavailable when the LLM is offline.
        model_data = {}
    summaries = {
        str(row.get("id")): str(row.get("summary") or "").strip()
        for row in model_data.get("sections", [])
        if isinstance(row, dict)
    }
    sections = [{**row, "summary": summaries.get(row["id"]) or row["summary"]} for row in fallback_rows]
    overall = str(model_data.get("overall_summary") or "").strip()
    if not overall:
        overall = "；".join(row["summary"] for row in sections[:3])[:240]
    outline = {
        "transcript_version": str(transcript.get("version") or ""),
        "generated_at": _now(),
        "overall_summary": overall,
        "sections": sections,
    }
    study = _load_study(bvid)
    study["outline"] = outline
    _save_study(bvid, study)
    return outline


def save_learning_feedback(
    bvid: str,
    content: str,
    *,
    source_refs: List[str] | None = None,
    kind: str = "reflection",
) -> Dict[str, Any]:
    """Persist the learner's own observation with references to the source."""
    bvid = _normalize_bvid(bvid)
    content = str(content or "").strip()
    if not content:
        raise ValueError("请写下你的理解、疑问或提醒")
    study = read_video_study(bvid)
    transcript = dict(study.get("transcript") or {})
    sources = _source_ref_index(transcript)
    requested = [str(ref).strip() for ref in source_refs or [] if str(ref).strip()]
    refs = list(dict.fromkeys(ref for ref in requested if ref in sources))
    record = {
        "record_id": f"record-{hashlib.sha256((bvid + content + _now()).encode('utf-8')).hexdigest()[:16]}",
        "kind": kind if kind in {"reflection", "highlight"} else "reflection",
        "content": content,
        "source_refs": refs,
        "sources": [sources[ref] for ref in refs],
        "transcript_version": str(transcript.get("version") or ""),
        "created_at": _now(),
    }
    manifest = _load_study(bvid)
    rows = [row for row in manifest.get("learning_records", []) if isinstance(row, dict)]
    rows.insert(0, record)
    manifest["learning_records"] = rows[:100]
    _save_study(bvid, manifest)
    return record


def _source_label(source: dict) -> str:
    ref = str(source.get("ref") or "")
    label = str(source.get("label") or "")
    return " · ".join(value for value in (label, ref) if value)


def _review_note_fallback(title: str, outline: dict, records: list[dict], qa_history: list[dict]) -> str:
    lines = [f"# {title}｜我的复习记录", "", "## 视频导览", "", str(outline.get("overall_summary") or "（尚未生成视频导览）")]
    if records:
        lines.extend(["", "## 我的理解与重点", ""])
        for row in reversed(records):
            labels = "、".join(_source_label(item) for item in row.get("sources") or [])
            lines.append(f"- {row.get('content')}{f'（{labels}）' if labels else ''}")
    if qa_history:
        lines.extend(["", "## 看视频时问过的问题", ""])
        for row in reversed(qa_history):
            lines.append(f"### {row.get('question')}")
            lines.extend(["", str(row.get("answer") or ""), ""])
    lines.extend(["## 下次复习", "", "- 先回答上面的提问，再回看带时间标记的原文确认。"])
    return "\n".join(lines).strip() + "\n"


def generate_review_note(bvid: str) -> Dict[str, Any]:
    """Create a revision note led by user interaction, not a second video summary."""
    bvid = _normalize_bvid(bvid)
    study = read_video_study(bvid)
    transcript = dict(study.get("transcript") or {})
    if not transcript.get("available"):
        raise ValueError("请先完成转录，再整理复习记录")
    outline = dict(study.get("outline") or {})
    if outline.get("transcript_version") != transcript.get("version"):
        outline = generate_outline(bvid)
        study = read_video_study(bvid)
    records = [row for row in study.get("learning_records", []) if isinstance(row, dict)]
    qa_history = [row for row in study.get("qa_history", []) if isinstance(row, dict)]
    item = dict(study.get("item") or {})
    title = str(item.get("title") or bvid)
    content = _review_note_fallback(title, outline, records, qa_history)
    if records or qa_history:
        evidence = json.dumps(
            {"video_overview": outline.get("overall_summary"), "learner_records": records[:30], "qa": qa_history[:20]},
            ensure_ascii=False,
        )
        try:
            drafted = _study_model(
                "请按学习者记录整理复习笔记。",
                "你是严谨的学习记录整理助手。只能依据给出的 JSON。笔记的主角必须是用户的理解、问题和反馈；"
                "视频导览仅作背景。保留已有的时间标签/来源编号，不要编造用户没有表达过的结论。"
                "输出简洁 Markdown，包含：视频导览、我的理解与重点、看视频时问过的问题、下次复习。\n\n" + evidence,
            )
            if drafted:
                content = drafted
        except Exception:
            pass
    cfg = load_host_config()
    path = Path(cfg.notes_dir) / f"{bvid}-review.md"
    path.write_text(content, encoding="utf-8")
    revision = _note_snapshot(
        bvid,
        path,
        style="interaction_review",
        transcript_version=str(transcript.get("version") or ""),
    )
    _append_study_revision(bvid, "review_notes", revision)
    return {"ok": True, "bvid": bvid, "review_path": str(path), "preview": content[:4000], "note": revision}


def _audio_path(cfg, bvid: str) -> str:
    root = Path(cfg.transcribe.audio_dir)
    for path in sorted(root.glob(f"{_normalize_bvid(bvid)}.*")):
        if path.is_file():
            return str(path)
    return ""


def resolve_profile() -> Dict[str, Any]:
    return profile_from_host()


def recommend(*, top_k: int = 15) -> Dict[str, Any]:
    ensure_bilinote_path()
    from bilinote.recommend.engine import RecommendEngine

    cfg = apply_host_profile(load_host_config())
    cfg.recommend.top_k = int(top_k or cfg.recommend.top_k)
    engine = RecommendEngine(cfg)
    # exclude already saved
    saved = {str((i.get("extra") or {}).get("bvid") or "") for i in materials_service.list_items(channel=CHANNEL, limit=2000)}
    saved.discard("")
    items = engine.recommend(exclude_bvids=saved)
    out = []
    for rec in items:
        out.append(
            video_meta_to_item(
                rec.video,
                match_score=float(rec.score or 0.0),
                reasons=list(rec.reasons or []),
            )
        )
    return {"items": out, "count": len(out), "profile": resolve_profile()}


def search(query: str, *, page: int = 1, page_size: int = 20, add_profile_boost: bool = True) -> Dict[str, Any]:
    ensure_bilinote_path()
    from bilinote.bilibili.client import BiliClient
    from bilinote.recommend.engine import RecommendEngine

    cfg = apply_host_profile(load_host_config())
    client = BiliClient(cfg)
    q = str(query or "").strip()
    if not q:
        return {"items": [], "count": 0, "query": q}
    videos = client.search_videos(q, page=page, page_size=page_size)
    engine = RecommendEngine(cfg)
    out = []
    for v in videos:
        if add_profile_boost:
            rec = engine.score_one(v)
            out.append(video_meta_to_item(rec.video, match_score=rec.score, reasons=rec.reasons))
        else:
            out.append(video_meta_to_item(v))
    out.sort(key=lambda x: -float(x.get("match_score") or 0))
    return {"items": out, "count": len(out), "query": q}


def list_history(*, max_pages: int = 2) -> Dict[str, Any]:
    ensure_bilinote_path()
    from bilinote.bilibili.client import BiliClient
    from bilinote.models import VideoSource

    cfg = load_host_config()
    if not cfg.bilibili.is_logged_in():
        return {"ok": False, "error": "未登录", "items": []}
    client = BiliClient(cfg)
    videos = client.get_history(page_size=20, max_pages=max_pages)
    items = []
    for v in videos:
        v.source = VideoSource.HISTORY
        items.append(video_meta_to_item(v))
    return {"ok": True, "items": items, "count": len(items)}


def list_favorite_folders() -> Dict[str, Any]:
    ensure_bilinote_path()
    from bilinote.bilibili.client import BiliClient

    cfg = load_host_config()
    if not cfg.bilibili.is_logged_in():
        return {"ok": False, "error": "未登录", "folders": []}
    client = BiliClient(cfg)
    folders = client.list_favorite_folders()
    rows = []
    for f in folders:
        if hasattr(f, "model_dump"):
            rows.append(f.model_dump(mode="json"))
        elif isinstance(f, dict):
            rows.append(f)
        else:
            rows.append({"media_id": getattr(f, "media_id", 0), "title": getattr(f, "title", ""), "media_count": getattr(f, "media_count", 0)})
    return {"ok": True, "folders": rows}


def list_favorite_videos(media_id: int, *, max_pages: int = 3) -> Dict[str, Any]:
    ensure_bilinote_path()
    from bilinote.bilibili.client import BiliClient
    from bilinote.models import VideoSource

    cfg = load_host_config()
    if not cfg.bilibili.is_logged_in():
        return {"ok": False, "error": "未登录", "items": []}
    client = BiliClient(cfg)
    videos = client.list_favorite_videos(int(media_id), max_pages=max_pages)
    items = []
    for v in videos:
        v.source = VideoSource.FAVORITE
        items.append(video_meta_to_item(v))
    return {"ok": True, "items": items, "count": len(items), "media_id": int(media_id)}


def save_videos(items: List[Dict[str, Any]], *, status: str = "saved", action: str = "") -> Dict[str, Any]:
    saved = []
    for raw in items or []:
        payload = dict(raw)
        payload["channel"] = CHANNEL
        payload["media_type"] = "video"
        extra = dict(payload.get("extra") or {})
        # user_tags into tags merge optional
        user_tags = list(extra.get("user_tags") or payload.get("user_tags") or [])
        if user_tags:
            payload["tags"] = list(dict.fromkeys(list(payload.get("tags") or []) + user_tags))
        if "payload" not in payload:
            payload["payload"] = extra
        row = materials_service.save_item(payload, status=status or None, action=action or "")
        saved.append(row)
    return {"ok": True, "items": saved, "count": len(saved)}


def list_library(
    *,
    status: str = "",
    q: str = "",
    tag: str = "",
    limit: int = 100,
) -> Dict[str, Any]:
    rows = materials_service.list_items(channel=CHANNEL, status=status, media_type="video", q=q, limit=limit)
    if tag:
        tag_l = tag.lower()
        rows = [
            r
            for r in rows
            if tag_l in " ".join(r.get("tags") or []).lower()
            or tag_l in " ".join((r.get("payload") or {}).get("user_tags") or []).lower()
        ]
    return {"items": rows, "count": len(rows)}


def update_item_tags(item_id: str, tags: List[str]) -> Dict[str, Any]:
    item = materials_service.get_item(item_id)
    if not item:
        raise KeyError(f"item not found: {item_id}")
    item["tags"] = [str(t).strip() for t in tags if str(t).strip()]
    payload = dict(item.get("payload") or {})
    payload["user_tags"] = list(item["tags"])
    item["payload"] = payload
    saved = materials_service.save_item(item)
    return {"item": saved}


def transcribe_bvid(bvid: str) -> Dict[str, Any]:
    bvid = _normalize_bvid(bvid)
    ensure_bilinote_path()
    from bilinote.media.pipeline import MediaPipeline

    cfg = load_host_config()
    pipe = MediaPipeline(cfg)
    tr = pipe.transcribe(bvid)
    # update materials item paths if present
    item_id = f"bilibili:{bvid}"
    existing = materials_service.get_item(item_id)
    transcript_path = str(cfg.transcript_dir / f"{bvid}.json")
    audio_path = _audio_path(cfg, bvid)
    transcript_text = str(getattr(tr, "full_text", "") or "")
    quality = _title_transcript_quality(
        str((existing or {}).get("title") or ""),
        transcript_text,
    )
    if existing:
        payload = dict(existing.get("payload") or {})
        payload["transcript_path"] = transcript_path
        payload["local_audio_path"] = audio_path
        payload["artifacts"] = {
            "audio": {"available": bool(audio_path), "path": audio_path},
            "transcript": {"available": Path(transcript_path).is_file(), "path": transcript_path},
        }
        payload["pipeline_status"] = "transcribed"
        payload["content_quality"] = quality
        existing["payload"] = payload
        existing["summary"] = existing.get("summary") or transcript_text[:280]
        materials_service.save_item(existing, status=existing.get("status") or "saved")
    return {
        "ok": True,
        "bvid": bvid,
        "transcript_path": transcript_path,
        "text_preview": (getattr(tr, "full_text", "") or "")[:500],
        "engine": getattr(tr, "engine", ""),
        "source": getattr(tr, "source", ""),
        "audio_path": audio_path,
        "content_quality": quality,
    }


def generate_note(bvid: str, *, style: str = "structured") -> Dict[str, Any]:
    bvid = _normalize_bvid(bvid)
    ensure_bilinote_path()
    from bilinote.notes.organizer import NoteOrganizer

    cfg = load_host_config()
    transcript = _transcript_from_path(Path(cfg.transcript_dir) / f"{bvid}.json")
    # Preserve the prior generated note before the organizer rewrites bvid.md.
    previous = _note_snapshot(
        bvid,
        Path(cfg.notes_dir) / f"{bvid}.md",
        style=style,
        transcript_version=str(transcript.get("version") or ""),
    )
    _append_note_revision(bvid, previous)
    org = NoteOrganizer(cfg)
    doc = org.organize(bvid, style=style)
    note_path = str(getattr(doc, "path", None) or (Path(cfg.notes_dir) / f"{bvid}.md"))
    item_id = f"bilibili:{bvid}"
    existing = materials_service.get_item(item_id)
    quality = _title_transcript_quality(
        str((existing or {}).get("title") or ""),
        str(transcript.get("text") or ""),
    )
    if existing:
        payload = dict(existing.get("payload") or {})
        payload["note_path"] = note_path
        payload["artifacts"] = {
            **dict(payload.get("artifacts") or {}),
            "note": {"available": Path(note_path).is_file(), "path": note_path},
        }
        payload["pipeline_status"] = "noted"
        payload["content_quality"] = quality
        existing["payload"] = payload
        materials_service.save_item(existing, status=existing.get("status") or "saved")
        # also materials note
        try:
            materials_service.add_note(item_id, f"[自动笔记] {style} → {note_path}")
        except Exception:
            pass
    content = ""
    p = Path(note_path)
    if p.exists():
        content = p.read_text(encoding="utf-8")[:4000]
    revision = _note_snapshot(
        bvid,
        p,
        style=str(getattr(doc, "style", "") or style),
        transcript_version=str(transcript.get("version") or ""),
    )
    _append_note_revision(bvid, revision)

    # Detect degraded / failed AI notes (organizer stamps a visible banner + key_point).
    degraded = False
    degrade_reason = ""
    if content.lstrip().startswith(">") and "AI 笔记未成功" in content[:400]:
        degraded = True
    kps = list(getattr(doc, "key_points", None) or [])
    if kps and str(kps[0]).startswith("[AI笔记失败]"):
        degraded = True
        degrade_reason = str(kps[0])[len("[AI笔记失败]") :].strip()

    # Notes stay in the Source Hub inbox: the user selects items and publishes
    # a weekly digest explicitly.  Never auto-write the warehouse from here.
    published = {
        "ok": True,
        "skipped": True,
        "reason": "已保存到收集箱；请在信源勾选后生成周报入库。",
        "needs_review": quality.get("status") == "needs_review",
    }

    return {
        "ok": True,
        "bvid": bvid,
        "note_path": note_path,
        "preview": content,
        "published": published,
        "degraded": degraded,
        "degrade_reason": degrade_reason,
        "style": getattr(doc, "style", "") or style,
        "content_quality": quality,
    }


def batch_transcribe(bvids: List[str]) -> Dict[str, Any]:
    results = []
    for bvid in bvids or []:
        bvid = str(bvid or "").strip()
        if not bvid:
            continue
        try:
            results.append(transcribe_bvid(bvid))
        except Exception as exc:
            results.append({"ok": False, "bvid": bvid, "error": str(exc)})
    return {"results": results, "count": len(results)}


def batch_notes(bvids: List[str], *, style: str = "structured") -> Dict[str, Any]:
    results = []
    for bvid in bvids or []:
        bvid = str(bvid or "").strip()
        if not bvid:
            continue
        try:
            results.append(generate_note(bvid, style=style))
        except Exception as exc:
            results.append({"ok": False, "bvid": bvid, "error": str(exc)})
    return {"results": results, "count": len(results)}


def read_video_study(bvid: str) -> Dict[str, Any]:
    """Return one video together with its retained transcript, notes, and Q&A."""
    bvid = _normalize_bvid(bvid)
    cfg = load_host_config()
    path = Path(cfg.notes_dir) / f"{bvid}.md"
    transcript = Path(cfg.transcript_dir) / f"{bvid}.json"
    transcript_data = _transcript_from_path(transcript)
    study = _load_study(bvid)
    note_rows = [row for row in study.get("notes", []) if isinstance(row, dict)]
    if not note_rows and path.is_file():
        legacy = _note_snapshot(
            bvid,
            path,
            style="structured",
            transcript_version=str(transcript_data.get("version") or ""),
        )
        if legacy:
            note_rows = [legacy]
    item = materials_service.get_item(f"bilibili:{bvid}") or {}
    audio_path = str((item.get("payload") or {}).get("local_audio_path") or _audio_path(cfg, bvid))
    return {
        "bvid": bvid,
        "item": item,
        "artifacts": {
            "audio": {"available": bool(audio_path), "path": audio_path},
            "transcript": {"available": bool(transcript_data.get("available")), "path": str(transcript)},
            "note": {"available": path.is_file(), "path": str(path) if path.exists() else ""},
        },
        "transcript": transcript_data,
        "notes": note_rows,
        "outline": dict(study.get("outline") or {}),
        "learning_records": [row for row in study.get("learning_records", []) if isinstance(row, dict)][:100],
        "review_notes": [row for row in study.get("review_notes", []) if isinstance(row, dict)][:20],
        "qa_history": [row for row in study.get("qa_history", []) if isinstance(row, dict)][:30],
        "note_path": str(path) if path.exists() else "",
        "note_text": path.read_text(encoding="utf-8") if path.exists() else "",
        "transcript_path": str(transcript) if transcript.exists() else "",
    }


def _chunk_transcript(transcript: dict, *, max_chars: int = 1600) -> list[dict]:
    chunks: list[dict] = []
    for segment in transcript.get("segments") or []:
        text = str(segment.get("text") or "").strip()
        if not text:
            continue
        while text:
            piece, text = text[:max_chars], text[max_chars:]
            chunks.append(
                {
                    "ref": str(segment.get("ref") or f"S{len(chunks) + 1}"),
                    "label": str(segment.get("label") or f"P{len(chunks) + 1}"),
                    "text": piece,
                }
            )
    return chunks


def _query_terms(question: str) -> list[str]:
    words = re.findall(r"[A-Za-z0-9_]{2,}|[\u4e00-\u9fff]+", question.lower())
    terms: list[str] = []
    for word in words:
        terms.append(word)
        if len(word) > 3 and re.fullmatch(r"[\u4e00-\u9fff]+", word):
            terms.extend(word[index : index + 2] for index in range(len(word) - 1))
    return list(dict.fromkeys(terms))


def _ask_with_model(question: str, context: str) -> str:
    from server.app.core_tool.core.chat_llm import Chat_llm_raw

    return str(
        Chat_llm_raw(
            message=question,
            prompt=(
                "你是视频学习助手。只能依据给出的转录片段回答；信息不足时明确说明。"
                "回答使用简洁中文，并在相关句末附上给定的 [S编号] 引用。"
                "不要声称看到了画面、图表或动作。\n\n转录片段：\n" + context
            ),
            flag=0,
        )
        or ""
    ).strip()


def ask_video(bvid: str, question: str) -> Dict[str, Any]:
    """Answer from transcript excerpts and retain its source references."""
    bvid = _normalize_bvid(bvid)
    question = str(question or "").strip()
    if not question:
        raise ValueError("question is required")
    study = read_video_study(bvid)
    transcript = dict(study.get("transcript") or {})
    if not transcript.get("available"):
        raise ValueError("请先完成转录，再基于视频提问")
    chunks = _chunk_transcript(transcript)
    if not chunks:
        raise ValueError("转录中没有可用文字")
    terms = _query_terms(question)
    ranked = sorted(
        chunks,
        key=lambda item: sum(term in str(item["text"]).lower() for term in terms),
        reverse=True,
    )
    sources = ranked[: min(6, len(ranked))]
    context = "\n\n".join(
        f"[{item['ref']} {item['label']}]\n{item['text']}" for item in sources
    )
    answer = _ask_with_model(question, context)
    if not answer or answer.startswith("LLM服务调用失败") or answer.startswith("LLM API密钥未配置"):
        raise RuntimeError(answer or "视频问答模型没有返回内容")
    record = {
        "question": question,
        "answer": answer,
        "transcript_version": str(transcript.get("version") or ""),
        "sources": sources,
        "created_at": _now(),
    }
    manifest = _load_study(bvid)
    history = [row for row in manifest.get("qa_history", []) if isinstance(row, dict)]
    history.insert(0, record)
    manifest["qa_history"] = history[:50]
    _save_study(bvid, manifest)
    return record


def read_note(bvid: str) -> Dict[str, Any]:
    """Backward-compatible alias for older clients."""
    return read_video_study(bvid)
