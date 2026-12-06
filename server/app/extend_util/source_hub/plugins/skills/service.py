from __future__ import annotations

"""Skills discovery orchestration (no interest profile)."""

from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Dict, List, Sequence

from server.app.extend_util.source_hub.materials import materials_service

from . import dialogue as dialogue_mod
from .connectors import github_curated, skills_sh, skillsmp
from .models import CHANNEL, merge_hits
from .ranker import rank_items


def health() -> Dict[str, Any]:
    return {
        "channel": CHANNEL,
        "providers": ["skills.sh", "skillsmp", "github_curated"],
        "profile_matching": False,
        "note": "trending uses skills.sh seed merge; SkillsMP optional via SKILLSMP_API_KEY",
    }


def _parallel_search(queries: Sequence[str], *, limit_per: int = 12) -> Dict[str, Any]:
    qs = [str(q).strip() for q in queries if str(q).strip()][:6]
    if not qs:
        return {"ok": False, "items": [], "errors": ["no queries"], "provider_results": []}

    provider_results: List[Dict[str, Any]] = []
    batches: List[List[Dict[str, Any]]] = []
    errors: List[str] = []

    def _job(fn, q: str, **kwargs):
        return fn(q, **kwargs)

    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = []
        for q in qs:
            futures.append(pool.submit(_job, skills_sh.search, q, limit=limit_per))
            futures.append(pool.submit(_job, skillsmp.search, q, limit=limit_per, sort_by="stars"))
            futures.append(pool.submit(_job, github_curated.search_curated, q, limit=limit_per))
        for fut in as_completed(futures):
            try:
                result = fut.result()
            except Exception as exc:
                errors.append(str(exc))
                continue
            provider_results.append(
                {
                    "provider": result.get("provider"),
                    "ok": result.get("ok"),
                    "count": len(result.get("items") or []),
                    "errors": result.get("errors") or [],
                    "query": result.get("query"),
                }
            )
            if result.get("ok"):
                batches.append(list(result.get("items") or []))
            else:
                errors.extend(result.get("errors") or [])

    merged = merge_hits(batches)
    ranked = rank_items(merged, queries=qs, limit=max(limit_per * 2, 24))
    return {
        "ok": bool(ranked) or not errors,
        "items": ranked,
        "queries": qs,
        "count": len(ranked),
        "errors": errors[:8],
        "provider_results": provider_results,
    }


def list_trending(*, limit: int = 24) -> Dict[str, Any]:
    sh = skills_sh.trending(limit=limit)
    curated = github_curated.list_curated()
    merged = merge_hits([list(sh.get("items") or []), list(curated.get("items") or [])])
    ranked = rank_items(merged, queries=[], limit=limit)
    errors = list(sh.get("errors") or []) + list(curated.get("errors") or [])
    return {
        "ok": bool(ranked) or not errors,
        "mode": "trending",
        "items": ranked,
        "count": len(ranked),
        "errors": errors[:6],
    }


def list_new(*, limit: int = 24) -> Dict[str, Any]:
    recent = skillsmp.list_recent(query="skill", limit=limit)
    # Also pull a couple of skills.sh seeds so empty SkillsMP still works
    sh = skills_sh.search("agent", limit=max(8, limit // 2))
    curated = github_curated.list_curated()
    merged = merge_hits(
        [list(recent.get("items") or []), list(sh.get("items") or []), list(curated.get("items") or [])]
    )
    # Prefer recency signal: temporarily boost skillsmp items lacking installs
    for item in merged:
        extra = item.get("extra") if isinstance(item.get("extra"), dict) else {}
        if extra.get("provider") == "skillsmp" and extra.get("updated_at"):
            item["match_score"] = float(item.get("match_score") or 0) + 5
    ranked = rank_items(merged, queries=["skill", "agent"], limit=limit)
    errors = list(recent.get("errors") or []) + list(sh.get("errors") or []) + list(curated.get("errors") or [])
    return {
        "ok": bool(ranked) or not errors,
        "mode": "new",
        "items": ranked,
        "count": len(ranked),
        "errors": errors[:6],
        "skillsmp_ok": bool(recent.get("ok")),
    }


def search(query: str = "", *, queries: Sequence[str] | None = None, limit: int = 24) -> Dict[str, Any]:
    qlist: List[str] = []
    if queries:
        qlist.extend([str(x).strip() for x in queries if str(x).strip()])
    if query.strip():
        qlist.insert(0, query.strip())
    # de-dupe preserve order
    seen = set()
    uniq = []
    for q in qlist:
        key = q.lower()
        if key in seen:
            continue
        seen.add(key)
        uniq.append(q)
    result = _parallel_search(uniq, limit_per=max(8, min(int(limit or 24), 20)))
    result["items"] = (result.get("items") or [])[: max(1, int(limit or 24))]
    result["count"] = len(result["items"])
    result["mode"] = "search"
    return result


def dialogue_start() -> Dict[str, Any]:
    return dialogue_mod.start_session()


def dialogue_turn(session_id: str, message: str, *, use_llm: bool = True) -> Dict[str, Any]:
    return dialogue_mod.turn(session_id, message, use_llm=use_llm)


def dialogue_confirm_search(session_id: str, *, limit: int = 24, force: bool = False) -> Dict[str, Any]:
    """
    User-triggered search only.
    Uses English-preferring queries from the bilingual panel, then clears dialogue + panel.
    """
    session = dialogue_mod.get_session(session_id)
    if session is None:
        raise KeyError(f"session not found: {session_id}")
    labels_zh = list(session.get("panel_labels_zh") or [])
    queries = list(session.get("search_queries") or [])
    if not queries and not force:
        return {
            "ok": False,
            "error": "还没有计划关键词，请先在对话里描述情景",
            "session": session,
            "items": [],
            "panel_labels_zh": [],
            "search_queries": [],
        }
    search_result = search(queries=queries[:6] or ["agent skill"], limit=limit)
    # Clear context + panel after search starts/finishes
    cleared = dialogue_mod.clear_after_search(session_id)
    return {
        "ok": bool(search_result.get("ok")),
        "session": cleared,
        "panel_labels_zh": labels_zh,
        "search_queries": queries,
        "search_refs": labels_zh,
        "queries": queries[:6],
        "items": search_result.get("items") or [],
        "count": search_result.get("count") or 0,
        "errors": search_result.get("errors") or [],
        "provider_results": search_result.get("provider_results") or [],
        "cleared": True,
    }


def save_skill(
    item: Dict[str, Any],
    *,
    status: str = "saved",
    note: str = "",
    download: bool = True,
    publish_chaco: bool = False,
) -> Dict[str, Any]:
    """
    Save skill into materials; optionally download package files then publish-chaco.
    """
    from .download import download_skill_package

    body = dict(item or {})
    body["channel"] = CHANNEL
    body.setdefault("media_type", "skill")
    body.setdefault("source", (body.get("extra") or {}).get("provider") or "skills")

    download_info: Dict[str, Any] = {"ok": False, "skipped": not download}
    if download:
        download_info = download_skill_package(body)
        if download_info.get("ok"):
            extra = dict(body.get("extra") or {})
            payload = dict(body.get("payload") or {})
            dest_dir = str(download_info.get("dest_dir") or "")
            skill_md = str(download_info.get("skill_md") or "")
            files = list(download_info.get("files") or [])
            for bag in (extra, payload, body):
                bag["local_dir"] = dest_dir
                bag["skill_dir"] = dest_dir
                bag["download_dir"] = dest_dir
                if skill_md:
                    bag["local_file_path"] = skill_md
                    bag["source_path"] = skill_md
                    bag["local_markdown_path"] = skill_md
                bag["local_paths"] = files
                bag["downloaded_files"] = files
            extra["download"] = {
                "ok": True,
                "dest_dir": dest_dir,
                "file_count": download_info.get("file_count"),
                "location": download_info.get("location"),
            }
            body["extra"] = extra
            body["payload"] = payload
            if skill_md and not body.get("summary"):
                try:
                    text = Path(skill_md).read_text(encoding="utf-8", errors="replace")
                    # first non-empty non-heading lines as summary hint
                    lines = [ln.strip() for ln in text.splitlines() if ln.strip() and not ln.strip().startswith("#")]
                    if lines:
                        body["summary"] = lines[0][:240]
                except Exception:
                    pass
        else:
            # still save metadata stub; surface download error
            extra = dict(body.get("extra") or {})
            extra["download"] = {
                "ok": False,
                "error": download_info.get("error") or "download_failed",
                "location": download_info.get("location"),
            }
            body["extra"] = extra

    saved = materials_service.save_item(body, status=status or "saved", note=note or "")
    item_id = str((saved or {}).get("item_id") or body.get("item_id") or "")

    publish_info: Dict[str, Any] = {"ok": False, "skipped": not publish_chaco}
    if publish_chaco and item_id:
        try:
            publish_info = materials_service.publish_to_chaco(
                [item_id],
                destination="source_hub",
                include_stub=True,
                organize=False,
            )
        except Exception as exc:
            publish_info = {"ok": False, "error": str(exc)}

    return {
        "item": saved,
        "download": download_info,
        "publish": publish_info,
        "ok": bool(saved) and (publish_info.get("ok") if publish_chaco else True),
    }


def list_saved(*, limit: int = 100, status: str = "", q: str = "") -> Dict[str, Any]:
    rows = materials_service.list_items(
        channel=CHANNEL,
        media_type="skill",
        status=status,
        q=q,
        limit=limit,
    )
    return {"items": rows, "count": len(rows)}


def remove_skill(item_id: str) -> Dict[str, Any]:
    ok = materials_service.delete_item(str(item_id or "").strip())
    return {"removed": ok, "item_id": item_id}
