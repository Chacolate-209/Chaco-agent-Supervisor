# -*- coding: utf-8 -*-
from __future__ import annotations

import json
import logging
import mimetypes
import os
import re
import shutil
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import unquote, urlparse

import requests as _requests_mod

from server.app.core_tool.agent_toolkit.common.types import Tool
from server.app.core_tool.agent_toolkit.tools.base import ToolBase

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# SearXNG auto-discovery (lightweight, no site_scoped_search dependency)
# ---------------------------------------------------------------------------

_SEARXNG_URL = os.environ.get("SEARXNG_URL", "http://localhost:8080")

# Sites that commonly provide freely downloadable media
_RESOURCE_SITES = [
    "pixabay.com", "pexels.com", "unsplash.com",  # free images
    "bilibili.com", "youtube.com", "vimeo.com",  # video platforms
    "samplelib.com", "file-examples.com",  # sample files
]


class _SearxngError(Exception):
    """Raised when SearXNG is unreachable or returns non-200."""


def _searxng_search(query: str, *, categories: str = "general", max_results: int = 20) -> List[Dict[str, Any]]:
    """Call SearXNG directly and return raw result list.

    Raises _SearxngError if the service is unreachable.
    Returns empty list if the search succeeds but finds nothing.
    """
    params = {
        "q": query,
        "format": "json",
        "categories": categories,
        "language": "zh-CN",
    }
    try:
        resp = _requests_mod.get(
            f"{_SEARXNG_URL}/search",
            params=params,
            timeout=12,
            proxies={"http": None, "https": None},
        )
    except Exception as exc:
        raise _SearxngError(f"SearXNG ({_SEARXNG_URL}) 连接失败: {exc}") from exc
    if resp.status_code != 200:
        raise _SearxngError(f"SearXNG 返回 HTTP {resp.status_code}")
    try:
        data = resp.json()
    except Exception:
        raise _SearxngError("SearXNG 返回非 JSON 响应")
    return (data.get("results") or [])[:max_results]


def _discover_resource_urls(
    query: str, *, file_type: str = "both", max_images: int = 8, max_videos: int = 4
) -> Dict[str, List[str]]:
    """
    Auto-discover downloadable URLs for a topic by searching SearXNG.

    Returns {"images": [...], "videos": [...], "discovery_report": "..."}
    """
    image_urls: List[str] = []
    video_urls: List[str] = []
    searxng_ok = True

    # --- Round 1: image search (SearXNG images category returns img_src) ---
    if file_type in ("both", "image"):
        try:
            img_results = _searxng_search(query, categories="images", max_results=30)
        except _SearxngError:
            img_results = []
            searxng_ok = False
        seen = set()
        for item in img_results:
            # img_src is the direct image URL from SearXNG image results
            img_src = str(item.get("img_src") or "").strip()
            if img_src and img_src not in seen:
                # Prefer CDN direct links with known image extensions
                url_type = _detect_url_type(img_src)
                if url_type == "image":
                    seen.add(img_src)
                    image_urls.append(img_src)
            # Also check thumbnail as fallback
            thumb = str(item.get("thumbnail") or "").strip()
            if thumb and thumb not in seen:
                if _detect_url_type(thumb) == "image":
                    seen.add(thumb)
                    image_urls.append(thumb)
            if len(image_urls) >= max_images:
                break

    # --- Round 2: general search for video platform links ---
    if file_type in ("both", "video"):
        # Search with video-related keywords on known platforms
        video_queries = [query]
        for site in ("bilibili.com", "youtube.com"):
            video_queries.append(f"{query} site:{site}")

        seen_v = set()
        for vq in video_queries:
            if len(video_urls) >= max_videos:
                break
            try:
                gen_results = _searxng_search(vq, categories="general", max_results=15)
            except _SearxngError:
                gen_results = []
                searxng_ok = False
            for item in gen_results:
                url = str(item.get("url") or "").strip()
                if url and url not in seen_v:
                    url_type = _detect_url_type(url)
                    if url_type == "video_platform":
                        seen_v.add(url)
                        video_urls.append(url)
                        if len(video_urls) >= max_videos:
                            break

    if not searxng_ok and not image_urls and not video_urls:
        report_lines = [f"搜索引擎(SearXNG at {_SEARXNG_URL})连接失败，无法自动发现资源。请检查 SearXNG 是否在运行。"]
    else:
        report_lines = [f"自动发现完成：找到 {len(image_urls)} 个图片直链, {len(video_urls)} 个视频平台链接"]
        if image_urls:
            report_lines.append("图片直链: " + ", ".join(image_urls[:3]) + ("..." if len(image_urls) > 3 else ""))
        if video_urls:
            report_lines.append("视频链接: " + ", ".join(video_urls[:3]) + ("..." if len(video_urls) > 3 else ""))

    return {
        "images": image_urls[:max_images],
        "videos": video_urls[:max_videos],
        "searxng_ok": searxng_ok,
        "discovery_report": "\n".join(report_lines),
    }

# ---------------------------------------------------------------------------
# URL type detection
# ---------------------------------------------------------------------------

_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".svg", ".ico", ".tiff"}
_VIDEO_EXTS = {".mp4", ".webm", ".mkv", ".avi", ".mov", ".flv", ".ts", ".m3u8"}
_AUDIO_EXTS = {".mp3", ".wav", ".flac", ".aac", ".ogg", ".m4a"}
_DOC_EXTS = {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".csv", ".txt", ".zip", ".rar", ".7z"}

_VIDEO_PLATFORM_PATTERNS = [
    re.compile(r"(youtube\.com|youtu\.be)/"),
    re.compile(r"bilibili\.com/video/"),
    re.compile(r"douyin\.com/video/"),
    re.compile(r"tiktok\.com/"),
    re.compile(r"vimeo\.com/"),
    re.compile(r"v\.qq\.com/"),
    re.compile(r"ixigua\.com/"),
]

# URLs that look like they belong to a video/media site but are actually articles/pages
_WEBPAGE_PATTERNS = [
    re.compile(r"bilibili\.com/read/"),
    re.compile(r"bilibili\.com/opus/"),
    re.compile(r"bilibili\.com/bangumi/"),
    re.compile(r"youtube\.com/channel/"),
    re.compile(r"youtube\.com/playlist"),
    re.compile(r"youtube\.com/@"),
    # Stock photo/video gallery pages (not direct file links)
    re.compile(r"pexels\.com/(photo|video|search|collection)s?/"),
    re.compile(r"pixabay\.com/(photos|videos|illustrations|vectors|images|music)/"),
    re.compile(r"pixabay\.com/[a-z-]+/(photos|videos|illustrations|vectors|images|music|search)/"),
]


def _detect_url_type(url: str) -> str:
    """Return 'image' | 'video' | 'video_platform' | 'audio' | 'file' | 'webpage'."""
    parsed = urlparse(url)
    path_lower = parsed.path.lower()
    ext = os.path.splitext(path_lower)[1]

    if ext in _IMAGE_EXTS:
        return "image"
    if ext in _VIDEO_EXTS:
        return "video"
    if ext in _AUDIO_EXTS:
        return "audio"
    if ext in _DOC_EXTS:
        return "file"

    # Check known non-downloadable page patterns before video platform check
    for pattern in _WEBPAGE_PATTERNS:
        if pattern.search(url):
            return "webpage"

    for pattern in _VIDEO_PLATFORM_PATTERNS:
        if pattern.search(url):
            return "video_platform"

    # Check Content-Type hint from URL params (some CDNs)
    query_lower = parsed.query.lower()
    if "image" in query_lower or "img" in query_lower:
        return "image"
    if "video" in query_lower:
        return "video"

    return "file"


def _suggest_filename(url: str, content_type: Optional[str] = None) -> str:
    """Extract a sensible filename from URL or content-type."""
    parsed = urlparse(url)
    basename = os.path.basename(unquote(parsed.path)).strip()
    known_exts = _IMAGE_EXTS | _VIDEO_EXTS | _AUDIO_EXTS | _DOC_EXTS
    if basename and len(basename) < 200:
        ext = os.path.splitext(basename)[1].lower()
        if ext in known_exts:
            return basename
        if content_type:
            guessed = mimetypes.guess_extension(content_type.split(";")[0].strip())
            if guessed:
                guessed = guessed.lower()
                if basename.lower().endswith(guessed):
                    return basename
                return f"{basename}{guessed}"
        if parsed.netloc.lower().endswith("arxiv.org") and "/pdf/" in parsed.path.lower():
            return f"{basename}.pdf"

    # Fallback: use timestamp + guessed extension
    ext = ""
    if content_type:
        guessed = mimetypes.guess_extension(content_type.split(";")[0].strip())
        if guessed:
            ext = guessed
    if not ext:
        url_type = _detect_url_type(url)
        ext = {
            "image": ".jpg",
            "video": ".mp4",
            "audio": ".mp3",
            "file": ".bin",
            "video_platform": ".mp4",
        }.get(url_type, ".bin")

    return f"download_{int(time.time())}{ext}"


# ---------------------------------------------------------------------------
# Download strategies
# ---------------------------------------------------------------------------

def _download_direct(url: str, save_path: str, *, timeout: int = 60) -> Dict[str, Any]:
    """HTTP GET streaming download for direct-link files (images, videos, docs)."""
    import requests

    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        ),
        "Referer": url,
    }
    resp = requests.get(url, headers=headers, stream=True, timeout=timeout, allow_redirects=True)
    resp.raise_for_status()

    content_type = resp.headers.get("Content-Type", "")
    mime_base = content_type.split(";")[0].strip().lower() if content_type else ""

    # Reject HTML responses — this is a web page, not a downloadable file.
    if mime_base in ("text/html", "application/xhtml+xml"):
        return {
            "success": False,
            "message": f"URL 返回的是网页(text/html)而非文件，无法下载: {url}",
            "content_type": content_type,
        }

    os.makedirs(os.path.dirname(save_path) or ".", exist_ok=True)

    # Fix extension based on actual content-type
    if mime_base:
        guessed_ext = mimetypes.guess_extension(mime_base)
        if guessed_ext:
            current_ext = os.path.splitext(save_path)[1].lower()
            known_exts = _IMAGE_EXTS | _VIDEO_EXTS | _AUDIO_EXTS | _DOC_EXTS
            if current_ext in known_exts:
                pass
            elif current_ext in (".bin", ""):
                save_path = str(Path(save_path).with_suffix(guessed_ext))
            else:
                save_path = save_path + guessed_ext

    downloaded = 0
    with open(save_path, "wb") as f:
        for chunk in resp.iter_content(chunk_size=8192):
            if chunk:
                f.write(chunk)
                downloaded += len(chunk)

    # Determine resource type from actual content-type
    resource_type = "file"
    if mime_base.startswith("image/"):
        resource_type = "image"
    elif mime_base.startswith("video/"):
        resource_type = "video"
    elif mime_base.startswith("audio/"):
        resource_type = "audio"

    return {
        "success": True,
        "path": save_path,
        "size_bytes": downloaded,
        "content_type": content_type,
        "type": resource_type,
    }


def _download_video_platform(url: str, save_dir: str, *, timeout: int = 300) -> Dict[str, Any]:
    """Use yt-dlp for platform videos (YouTube, Bilibili, Douyin, etc.)."""
    try:
        import yt_dlp
    except ImportError:
        return {
            "success": False,
            "message": "yt-dlp 未安装。请运行: pip install yt-dlp",
        }

    outtmpl = os.path.join(save_dir, "%(title)s.%(ext)s")
    ydl_opts: Dict[str, Any] = {
        "outtmpl": outtmpl,
        "quiet": True,
        "no_warnings": True,
        "socket_timeout": timeout,
        "merge_output_format": "mp4",
        "format": "bestvideo[height<=1080]+bestaudio/best[height<=1080]/best",
        "retries": 3,
        "fragment_retries": 3,
        "http_headers": {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
            ),
            "Referer": url,
        },
    }
    # Use browser cookies if available (helps with bilibili, etc.)
    cookies_file = os.path.join(os.path.dirname(__file__), "..", "..", "..", "..", "data", "cookies.txt")
    if os.path.isfile(cookies_file):
        ydl_opts["cookiefile"] = os.path.abspath(cookies_file)
    ffmpeg_location = _resolve_ffmpeg_location()
    if ffmpeg_location:
        ydl_opts["ffmpeg_location"] = ffmpeg_location

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
            filename = ydl.prepare_filename(info)
            # yt-dlp may change extension after merge
            if not os.path.exists(filename):
                base = os.path.splitext(filename)[0]
                for ext in (".mp4", ".webm", ".mkv"):
                    if os.path.exists(base + ext):
                        filename = base + ext
                        break

            return {
                "success": True,
                "path": filename,
                "title": info.get("title", ""),
                "size_bytes": os.path.getsize(filename) if os.path.exists(filename) else 0,
                "type": "video",
            }
    except Exception as e:
        return {"success": False, "message": f"yt-dlp 下载失败: {e}"}


def _resolve_ffmpeg_location() -> Optional[str]:
    """Resolve ffmpeg location for yt-dlp when PATH is not fully configured."""
    explicit = str(os.getenv("FFMPEG_LOCATION") or os.getenv("FFMPEG_BINARY") or "").strip()
    if explicit:
        target = Path(explicit).expanduser()
        if target.exists():
            return str(target.parent if target.is_file() else target)

    found = shutil.which("ffmpeg")
    if found:
        return str(Path(found).resolve().parent)

    candidates: List[Path] = []
    conda_prefix = str(os.getenv("CONDA_PREFIX") or "").strip()
    if conda_prefix:
        prefix = Path(conda_prefix).resolve()
        candidates.append(prefix / "Library" / "bin" / "ffmpeg.exe")
        candidates.append(prefix / "bin" / "ffmpeg")

    try:
        py_prefix = Path(sys.executable).resolve().parent
        candidates.append(py_prefix / "Library" / "bin" / "ffmpeg.exe")
        candidates.append(py_prefix / "bin" / "ffmpeg")
    except Exception:
        pass

    for path in candidates:
        if path.exists():
            return str(path.parent)
    return None


def _extract_and_download_from_page(
    page_url: str, save_dir: str, *, file_type: str = "image", max_count: int = 10, timeout: int = 30
) -> Dict[str, Any]:
    """Fetch a web page, extract image/video URLs, then download them."""
    import requests
    from bs4 import BeautifulSoup

    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        ),
    }
    resp = requests.get(page_url, headers=headers, timeout=timeout)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")

    found_urls: List[str] = []
    if file_type == "image":
        for img in soup.find_all("img"):
            src = img.get("src") or img.get("data-src") or ""
            if src and not src.startswith("data:"):
                if src.startswith("//"):
                    src = "https:" + src
                elif src.startswith("/"):
                    parsed = urlparse(page_url)
                    src = f"{parsed.scheme}://{parsed.netloc}{src}"
                found_urls.append(src)
    elif file_type == "video":
        for tag in soup.find_all(["video", "source"]):
            src = tag.get("src") or ""
            if src:
                if src.startswith("//"):
                    src = "https:" + src
                elif src.startswith("/"):
                    parsed = urlparse(page_url)
                    src = f"{parsed.scheme}://{parsed.netloc}{src}"
                found_urls.append(src)

    # Deduplicate
    seen = set()
    unique_urls = []
    for u in found_urls:
        if u not in seen:
            seen.add(u)
            unique_urls.append(u)
    unique_urls = unique_urls[:max_count]

    if not unique_urls:
        return {
            "success": False,
            "message": f"页面中未找到{file_type}资源: {page_url}",
            "downloaded": [],
        }

    downloaded = []
    for i, u in enumerate(unique_urls):
        fname = _suggest_filename(u)
        save_path = os.path.join(save_dir, fname)
        # Avoid name collision
        if os.path.exists(save_path):
            base, ext = os.path.splitext(fname)
            save_path = os.path.join(save_dir, f"{base}_{i}{ext}")
        try:
            result = _download_direct(u, save_path, timeout=timeout)
            if result.get("success"):
                downloaded.append(result["path"])
        except Exception as e:
            logger.debug("Failed to download %s: %s", u, e)

    return {
        "success": bool(downloaded),
        "message": f"从页面提取并下载了 {len(downloaded)}/{len(unique_urls)} 个{file_type}文件",
        "downloaded": downloaded,
        "found_urls": unique_urls,
    }


# ---------------------------------------------------------------------------
# Tool class
# ---------------------------------------------------------------------------

_TOOL_DESCRIPTION = (
    "文件下载器。只有在任务确实要求把资源保存到本地时才使用。\n"
    "\n"
    "【模式 A：自动发现+下载】\n"
    "  提供 search_query 参数（如 '机器人视觉'），工具会先搜索可下载资源，再直接下载到本地。\n"
    "  适合用户只给主题、没有给 URL，但任务目标就是下载资源。\n"
    "  - file_type='image' → 只搜索并下载图片\n"
    "  - file_type='video' → 只搜索并下载视频\n"
    "  - file_type='both'（默认）→ 同时搜索图片和视频\n"
    "\n"
    "【模式 B：按 URL 下载】\n"
    "  提供 urls 参数（URL 列表），工具自动识别类型并下载：\n"
    "  - 图片/文档直链（.jpg/.pdf 等）→ HTTP 直接下载\n"
    "  - 视频平台播放页（YouTube/Bilibili/抖音等）→ yt-dlp 解析下载\n"
    "  - 文章/频道等非资源页 → 返回错误提示\n"
    "  - 设置 extract_from_page=true → 从网页 HTML 中提取图片/视频再下载\n"
    "\n"
    "【适用边界】\n"
    "  - 只需要网页信息、标题、摘要或链接，不需要本地文件 → 不要用下载器，优先搜索工具\n"
    "  - 只需要论文元数据或候选列表，不需要下载 PDF → 不要用下载器，优先 paper_search---run\n"
    "\n"
    "【参数选择】\n"
    "  - 用户说'下载XX主题的图片/视频'但没给 URL → 用 search_query\n"
    "  - 用户给了具体 URL 或者前面已经通过搜索拿到了 URL → 用 urls\n"
    "  - 两者都提供时，urls 优先\n"
    "\n"
    "【注意】\n"
    "- 绝对禁止自己构造或编造 URL，必须来自工具返回结果或用户提供\n"
    "- 图片直链（如 cdn.pixabay.com/...jpg）可直接下载\n"
    "- 视频平台链接（如 bilibili.com/video/BVxxx）会自动解析下载，缩略图(.jpg)不是视频\n"
    "- 所有下载操作已获用户预授权，直接执行即可\n"
    "- 一次最多下载 20 个文件\n"
    "- 下载完成后返回本地文件路径"
)


class DownloaderTool(ToolBase):
    """Agent toolkit tool for downloading files from URLs."""

    SERVER = "downloader"
    TOOL_NAME = "download"

    def __init__(self, config: Any) -> None:
        super().__init__(config)
        self._download_dir = os.path.join(self.output_dir, "downloads")

    @classmethod
    def tool_key(cls) -> str:
        return f"{cls.SERVER}---{cls.TOOL_NAME}"

    async def connect(self) -> None:
        return None

    async def _get_tools_inner(self) -> Dict[str, Any]:
        return {
            self.SERVER: [
                Tool(
                    tool_name=self.TOOL_NAME,
                    server_name=self.SERVER,
                    description=_TOOL_DESCRIPTION,
                    parameters={
                        "type": "object",
                        "properties": {
                            "search_query": {
                                "type": "string",
                                "description": (
                                    "【模式A】搜索主题，如 '机器人视觉'、'可爱的猫'。"
                                    "工具自动搜索互联网，找到图片直链和视频平台链接，再下载。"
                                    "适用于用户没有给出具体 URL 的情况。"
                                ),
                            },
                            "urls": {
                                "type": "array",
                                "items": {"type": "string"},
                                "description": (
                                    "【模式B】要下载的 URL 列表。"
                                    "URL 必须来自搜索工具返回或用户提供，禁止编造。"
                                ),
                            },
                            "extract_from_page": {
                                "type": "boolean",
                                "description": (
                                    "设为 true 时，将 urls 视为网页地址，"
                                    "自动从页面 HTML 中提取图片或视频资源再下载。"
                                    "默认 false"
                                ),
                            },
                            "file_type": {
                                "type": "string",
                                "enum": ["both", "image", "video", "audio", "file", "auto"],
                                "description": (
                                    "模式A时: both=图片+视频(默认), image=仅图片, video=仅视频。"
                                    "模式B时: auto=自动检测(默认)"
                                ),
                            },
                            "max_count": {
                                "type": "integer",
                                "description": "最多下载数量。模式A默认图片8+视频4，模式B默认10",
                            },
                        },
                        "required": [],
                        "additionalProperties": False,
                    },
                )
            ]
        }

    async def call_tool(self, server_name: str, *, tool_name: str, tool_args: dict) -> str:
        if tool_name != self.TOOL_NAME:
            return json.dumps({"success": False, "message": f"Unknown tool: {tool_name}"}, ensure_ascii=False)

        urls = tool_args.get("urls") or []
        if isinstance(urls, str):
            urls = [urls]
        urls = [str(u).strip() for u in urls if str(u).strip()]

        search_query = str(tool_args.get("search_query") or "").strip()

        # --- Mode A: auto-discover if no urls but have search_query ---
        if not urls and search_query:
            return await self._handle_auto_discover(tool_args, search_query)

        if not urls:
            return json.dumps({
                "success": False,
                "message": "请提供 urls（URL列表）或 search_query（搜索主题）中的至少一个",
            }, ensure_ascii=False)

        if len(urls) > 20:
            urls = urls[:20]

        extract_from_page = bool(tool_args.get("extract_from_page", False))
        file_type = str(tool_args.get("file_type") or "auto").strip().lower()
        max_count = int(tool_args.get("max_count") or 10)

        os.makedirs(self._download_dir, exist_ok=True)
        results: List[Dict[str, Any]] = []

        for url in urls:
            try:
                if extract_from_page:
                    extract_type = file_type if file_type in ("image", "video") else "image"
                    result = _extract_and_download_from_page(
                        url, self._download_dir, file_type=extract_type, max_count=max_count
                    )
                    results.append({"url": url, **result})
                    continue

                url_type = file_type if file_type != "auto" else _detect_url_type(url)

                if url_type == "webpage":
                    results.append({
                        "url": url,
                        "success": False,
                        "message": (
                            f"该 URL 是网页/画廊页，不是可下载的文件: {url}。"
                            "请改用搜索结果中的「图片直链」(如 cdn.pixabay.com/... .jpg) 或"
                            "「视频平台链接」(如 bilibili.com/video/...)。"
                            "也可设置 extract_from_page=true 从该页面自动提取资源。"
                        ),
                    })
                elif url_type == "video_platform":
                    result = _download_video_platform(url, self._download_dir)
                    results.append({"url": url, **result})
                else:
                    fname = _suggest_filename(url)
                    save_path = os.path.join(self._download_dir, fname)
                    result = _download_direct(url, save_path)
                    results.append({"url": url, **result})

            except Exception as e:
                logger.debug("Download failed for %s: %s", url, e)
                results.append({"url": url, "success": False, "message": str(e)})

        succeeded = [r for r in results if r.get("success")]
        output = {
            "success": bool(succeeded),
            "total": len(urls),
            "succeeded": len(succeeded),
            "failed": len(results) - len(succeeded),
            "results": results,
        }
        return json.dumps(output, ensure_ascii=False, default=str)

    # ------------------------------------------------------------------
    # Mode A: auto-discover + download
    # ------------------------------------------------------------------
    async def _handle_auto_discover(self, tool_args: dict, search_query: str) -> str:
        file_type = str(tool_args.get("file_type") or "both").strip().lower()
        if file_type == "auto":
            file_type = "both"
        max_count = int(tool_args.get("max_count") or 0)
        max_images = max_count if (max_count and file_type == "image") else 8
        max_videos = max_count if (max_count and file_type == "video") else 4
        if max_count and file_type == "both":
            max_images = max(1, max_count // 2)
            max_videos = max(1, max_count - max_images)

        # Step 1: discover
        discovery = _discover_resource_urls(
            search_query, file_type=file_type,
            max_images=max_images, max_videos=max_videos,
        )
        all_urls = discovery["images"] + discovery["videos"]
        if not all_urls:
            return json.dumps({
                "success": False,
                "message": f"自动发现未找到可下载的资源。搜索主题: {search_query}",
                "discovery_report": discovery["discovery_report"],
            }, ensure_ascii=False)

        # Step 2: download all discovered URLs
        os.makedirs(self._download_dir, exist_ok=True)
        results: List[Dict[str, Any]] = []
        for url in all_urls:
            try:
                url_type = _detect_url_type(url)
                if url_type == "video_platform":
                    result = _download_video_platform(url, self._download_dir)
                    results.append({"url": url, **result})
                else:
                    fname = _suggest_filename(url)
                    save_path = os.path.join(self._download_dir, fname)
                    if os.path.exists(save_path):
                        base, ext = os.path.splitext(fname)
                        save_path = os.path.join(self._download_dir, f"{base}_{int(time.time())}{ext}")
                    result = _download_direct(url, save_path)
                    results.append({"url": url, **result})
            except Exception as e:
                logger.debug("Auto-discover download failed for %s: %s", url, e)
                results.append({"url": url, "success": False, "message": str(e)})

        succeeded = [r for r in results if r.get("success")]
        output = {
            "success": bool(succeeded),
            "mode": "auto_discover",
            "search_query": search_query,
            "discovery_report": discovery["discovery_report"],
            "total": len(all_urls),
            "succeeded": len(succeeded),
            "failed": len(results) - len(succeeded),
            "results": results,
        }
        return json.dumps(output, ensure_ascii=False, default=str)
