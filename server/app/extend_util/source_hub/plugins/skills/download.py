from __future__ import annotations

"""Download a small Agent Skill package (SKILL.md + assets) into materials, then ready for publish-chaco."""

import base64
import json
import os
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import unquote, urlparse

import requests

from server.app.extend_util.source_hub.paths import materials_archives_dir

GITHUB_API = "https://api.github.com"
MAX_FILES = 50
MAX_FILE_BYTES = 512 * 1024
MAX_DEPTH = 5
TEXTISH = {
    ".md",
    ".txt",
    ".json",
    ".jsonl",
    ".yaml",
    ".yml",
    ".toml",
    ".py",
    ".js",
    ".ts",
    ".tsx",
    ".jsx",
    ".sh",
    ".css",
    ".html",
    ".xml",
    ".csv",
    ".svg",
    ".gitignore",
    ".editorconfig",
}


def _headers() -> Dict[str, str]:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "chaco-source-hub-skills",
    }
    token = str(os.getenv("GITHUB_TOKEN") or "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _safe_seg(value: str) -> str:
    raw = re.sub(r"[^A-Za-z0-9_.\u4e00-\u9fff-]+", "-", str(value or "").strip()).strip("-._")
    return (raw[:80] or "skill")


def parse_github_tree_url(url: str) -> Optional[Tuple[str, str, str]]:
    """
    Parse https://github.com/owner/repo/tree/ref/path...
    or blob URLs → (owner/repo, ref, path_dir)
    """
    text = str(url or "").strip()
    if not text:
        return None
    m = re.match(
        r"^https?://github\.com/(?P<owner>[^/]+)/(?P<repo>[^/]+)/(?P<kind>tree|blob)/(?P<ref>[^/]+)(?:/(?P<path>.*))?$",
        text,
    )
    if not m:
        return None
    owner_repo = f"{m.group('owner')}/{m.group('repo')}"
    ref = unquote(m.group("ref") or "main")
    path = unquote((m.group("path") or "").strip("/"))
    if m.group("kind") == "blob" and path:
        # file → use parent dir
        path = str(Path(path).parent).replace("\\", "/")
        if path == ".":
            path = ""
    return owner_repo, ref, path


def guess_repo_and_path(item: Dict[str, Any]) -> Dict[str, Any]:
    """Infer GitHub repo/ref/path from a normalized skill hit."""
    extra = item.get("extra") if isinstance(item.get("extra"), dict) else {}
    payload = item.get("payload") if isinstance(item.get("payload"), dict) else {}
    github_url = str(
        extra.get("github_url")
        or payload.get("github_url")
        or item.get("url")
        or ""
    ).strip()
    source = str(extra.get("source") or payload.get("source") or "").strip()
    skill_id = str(extra.get("skill_id") or payload.get("skill_id") or item.get("title") or "").strip()

    parsed = parse_github_tree_url(github_url)
    if parsed:
        repo, ref, path = parsed
        return {"repo": repo, "ref": ref, "path": path, "skill_id": skill_id or Path(path).name, "from": "github_url"}

    # skills.sh style page: https://skills.sh/owner/repo/skill
    m = re.match(r"^https?://skills\.sh/(?P<owner>[^/]+)/(?P<repo>[^/]+)/(?P<skill>[^/?#]+)", github_url)
    if m:
        repo = f"{m.group('owner')}/{m.group('repo')}"
        sid = m.group("skill")
        return {
            "repo": repo,
            "ref": "main",
            "path": "",  # will probe
            "skill_id": sid,
            "path_candidates": [f"skills/{sid}", sid, f"packages/{sid}", f".claude/skills/{sid}"],
            "from": "skills_sh_url",
        }

    if re.match(r"^[^/]+/[^/]+$", source):
        sid = skill_id or "skill"
        return {
            "repo": source,
            "ref": "main",
            "path": "",
            "skill_id": sid,
            "path_candidates": [f"skills/{sid}", sid, f"packages/{sid}", f".agents/skills/{sid}", f".claude/skills/{sid}"],
            "from": "source_skill_id",
        }

    return {"repo": "", "ref": "main", "path": "", "skill_id": skill_id, "from": "unknown", "error": "cannot resolve github location"}


def _api_get(url: str, *, timeout: float = 20.0) -> Any:
    resp = requests.get(url, headers=_headers(), timeout=timeout)
    if resp.status_code >= 400:
        raise RuntimeError(f"GitHub API HTTP {resp.status_code}: {resp.text[:200]}")
    return resp.json()


def _list_dir(repo: str, path: str, ref: str) -> List[Dict[str, Any]]:
    rel = str(path or "").strip("/")
    base = f"{GITHUB_API}/repos/{repo}/contents"
    if rel:
        base = f"{base}/{rel}"
    data = _api_get(f"{base}?ref={ref}", timeout=25.0)
    if not isinstance(data, list):
        if isinstance(data, dict) and data.get("type") == "file":
            return [data]
        raise RuntimeError(f"unexpected contents payload for {repo}:{rel}")
    return data


def resolve_skill_path(repo: str, ref: str, path: str, candidates: Optional[List[str]] = None) -> str:
    """Find a directory that contains SKILL.md."""
    tried: List[str] = []
    ordered: List[str] = []
    if path:
        ordered.append(path.strip("/"))
    for c in candidates or []:
        c = str(c or "").strip("/")
        if c and c not in ordered:
            ordered.append(c)

    def has_skill_md(dir_path: str) -> bool:
        tried.append(dir_path or ".")
        try:
            rows = _list_dir(repo, dir_path, ref)
        except Exception:
            return False
        for row in rows:
            if str(row.get("name") or "").lower() == "skill.md" and row.get("type") == "file":
                return True
        return False

    for cand in ordered:
        if has_skill_md(cand):
            return cand

    # If path itself is empty, don't scan whole repo; fail fast
    raise FileNotFoundError(
        f"SKILL.md not found in {repo}@{ref}; tried={tried[:8]}"
    )


def _download_file(row: Dict[str, Any], dest: Path) -> Dict[str, Any]:
    dest.parent.mkdir(parents=True, exist_ok=True)
    size = int(row.get("size") or 0)
    name = str(row.get("name") or dest.name)
    suffix = Path(name).suffix.lower()
    download_url = str(row.get("download_url") or "").strip()
    if size > MAX_FILE_BYTES and suffix not in TEXTISH:
        return {"ok": False, "name": name, "reason": "file_too_large", "size": size}
    content_bytes: bytes
    if download_url:
        resp = requests.get(download_url, headers={"User-Agent": "chaco-source-hub-skills"}, timeout=30)
        if resp.status_code >= 400:
            return {"ok": False, "name": name, "reason": f"http_{resp.status_code}"}
        content_bytes = resp.content
    else:
        # fallback content field (base64)
        encoding = str(row.get("encoding") or "")
        raw = str(row.get("content") or "")
        if encoding == "base64" and raw:
            content_bytes = base64.b64decode(raw)
        else:
            return {"ok": False, "name": name, "reason": "no_download_url"}
    if len(content_bytes) > MAX_FILE_BYTES * 2:
        return {"ok": False, "name": name, "reason": "decoded_too_large", "size": len(content_bytes)}
    dest.write_bytes(content_bytes)
    return {"ok": True, "name": name, "path": str(dest), "size": len(content_bytes)}


def download_skill_tree(
    repo: str,
    path: str,
    ref: str,
    dest_dir: Path,
    *,
    depth: int = 0,
    stats: Optional[Dict[str, Any]] = None,
) -> None:
    stats = stats if stats is not None else {"files": 0, "skipped": [], "errors": []}
    if depth > MAX_DEPTH:
        stats["skipped"].append({"path": path, "reason": "max_depth"})
        return
    if stats["files"] >= MAX_FILES:
        stats["skipped"].append({"path": path, "reason": "max_files"})
        return
    rows = _list_dir(repo, path, ref)
    for row in rows:
        name = str(row.get("name") or "")
        if not name or name in {".git"}:
            continue
        rel = f"{path}/{name}".strip("/") if path else name
        typ = str(row.get("type") or "")
        if typ == "dir":
            download_skill_tree(repo, rel, ref, dest_dir, depth=depth + 1, stats=stats)
            continue
        if typ != "file":
            continue
        if stats["files"] >= MAX_FILES:
            stats["skipped"].append({"path": rel, "reason": "max_files"})
            break
        target = dest_dir / rel.replace("/", os.sep)
        # keep structure relative to skill root: strip leading path prefix
        # caller sets dest_dir as skill root and path is relative to skill root already
        # so use name-only relative from current path
        rel_from_root = rel
        # When path is skill root prefix, files should be under dest_dir with relative path from skill root
        # We pass skill_root_path separately — simplify: dest file = dest_dir / Path(rel).relative_to(skill_root)
        # Here `path` arg is always under skill root, and dest_dir is skill root.
        # So join relative to dest_dir using `rel` but need to remove skill_root prefix.
        # Easiest: compute relative by storing skill_root on stats.
        skill_root = str(stats.get("skill_root") or "").strip("/")
        if skill_root and rel_from_root.startswith(skill_root + "/"):
            rel_from_root = rel_from_root[len(skill_root) + 1 :]
        elif skill_root and rel_from_root == skill_root:
            rel_from_root = name
        target = dest_dir / rel_from_root.replace("/", os.sep)
        result = _download_file(row, target)
        if result.get("ok"):
            stats["files"] += 1
            stats.setdefault("saved", []).append(result)
        else:
            stats["skipped"].append({"path": rel, **result})


def download_skill_package(item: Dict[str, Any], *, dest_root: Optional[Path] = None) -> Dict[str, Any]:
    """
    Download skill folder into materials archives and return local paths.
    """
    loc = guess_repo_and_path(item)
    repo = str(loc.get("repo") or "").strip()
    ref = str(loc.get("ref") or "main").strip() or "main"
    skill_id = str(loc.get("skill_id") or item.get("title") or "skill").strip()
    if not repo:
        return {"ok": False, "error": loc.get("error") or "missing repo", "location": loc}

    try:
        skill_path = str(loc.get("path") or "").strip("/")
        if not skill_path:
            skill_path = resolve_skill_path(repo, ref, "", list(loc.get("path_candidates") or []))
        else:
            # verify SKILL.md exists; if not, try candidates
            try:
                skill_path = resolve_skill_path(repo, ref, skill_path, list(loc.get("path_candidates") or []))
            except Exception:
                skill_path = resolve_skill_path(repo, ref, "", list(loc.get("path_candidates") or []))
    except Exception as exc:
        return {"ok": False, "error": str(exc), "location": loc}

    item_key = str(item.get("item_id") or f"skills:{repo}/{skill_id}")
    root = dest_root or (materials_archives_dir() / "skills")
    dest_dir = root / _safe_seg(item_key)
    if dest_dir.exists():
        shutil.rmtree(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)

    stats: Dict[str, Any] = {"files": 0, "skipped": [], "errors": [], "saved": [], "skill_root": skill_path}
    try:
        download_skill_tree(repo, skill_path, ref, dest_dir, depth=0, stats=stats)
    except Exception as exc:
        return {
            "ok": False,
            "error": str(exc),
            "location": {**loc, "path": skill_path},
            "dest_dir": str(dest_dir),
            "stats": stats,
        }

    skill_md = dest_dir / "SKILL.md"
    if not skill_md.is_file():
        # sometimes case differs
        found = next((p for p in dest_dir.rglob("SKILL.md")), None)
        if found is None:
            found = next((p for p in dest_dir.rglob("skill.md")), None)
        if found is not None:
            skill_md = found

    meta = {
        "downloaded_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "repo": repo,
        "ref": ref,
        "path": skill_path,
        "skill_id": skill_id,
        "item_id": item_key,
        "files": stats.get("files"),
        "skipped": stats.get("skipped"),
        "source_item_title": item.get("title"),
        "provider": (item.get("extra") or {}).get("provider") if isinstance(item.get("extra"), dict) else "",
    }
    (dest_dir / "_chaco_download.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    files = sorted(str(p) for p in dest_dir.rglob("*") if p.is_file())
    return {
        "ok": bool(skill_md.is_file()) or bool(files),
        "dest_dir": str(dest_dir),
        "skill_md": str(skill_md) if skill_md.is_file() else "",
        "files": files,
        "file_count": len(files),
        "location": {**loc, "path": skill_path},
        "stats": {"files": stats.get("files"), "skipped": stats.get("skipped")},
        "error": "" if (skill_md.is_file() or files) else "download produced no files",
    }
