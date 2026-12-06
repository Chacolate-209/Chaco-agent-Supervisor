"""B 站只读客户端：搜索 / 历史 / 收藏 / 详情 / 字幕."""

from __future__ import annotations

import asyncio
import re
from typing import Any, Optional

from bilinote.config import AppConfig, BilibiliCredConfig
from bilinote.models import FavoriteFolder, Transcript, TranscriptSegment, VideoMeta, VideoSource, utcnow


def _run(coro):
    """在已有或新建事件循环中跑 async."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None
    if loop and loop.is_running():
        # 嵌套场景：新建线程不安全；CLI 基本无 running loop
        import concurrent.futures

        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(asyncio.run, coro).result()
    return asyncio.run(coro)


def _credential(cfg: BilibiliCredConfig):
    from bilibili_api import Credential

    if not cfg.sessdata:
        return None
    return Credential(
        sessdata=cfg.sessdata or None,
        bili_jct=cfg.bili_jct or None,
        buvid3=cfg.buvid3 or None,
        dedeuserid=cfg.dedeuserid or None,
    )


def _stat_get(stat: dict, *keys: str, default: int = 0) -> int:
    for k in keys:
        if k in stat and stat[k] is not None:
            try:
                return int(stat[k])
            except (TypeError, ValueError):
                pass
    return default


def parse_bvid(text: str) -> Optional[str]:
    text = text.strip()
    m = re.search(r"(BV[\w]+)", text, re.I)
    if m:
        return m.group(1)
    if text.upper().startswith("BV"):
        return text
    return None


def _info_to_meta(info: dict[str, Any], source: VideoSource = VideoSource.MANUAL) -> VideoMeta:
    owner = info.get("owner") or {}
    stat = info.get("stat") or {}
    bvid = info.get("bvid") or ""
    tags: list[str] = []
    # get_info 有时 tags 在别处；get_tags 单独拉
    raw_tags = info.get("tags") or info.get("tag") or []
    if isinstance(raw_tags, list):
        for t in raw_tags:
            if isinstance(t, str):
                tags.append(t)
            elif isinstance(t, dict):
                name = t.get("tag_name") or t.get("name") or ""
                if name:
                    tags.append(str(name))

    return VideoMeta(
        bvid=bvid,
        aid=info.get("aid"),
        title=info.get("title") or "",
        description=info.get("desc") or info.get("description") or "",
        owner_mid=owner.get("mid"),
        owner_name=owner.get("name") or "",
        duration=int(info.get("duration") or 0),
        pic=info.get("pic") or "",
        tags=tags,
        tid=info.get("tid"),
        tname=info.get("tname") or "",
        pubdate=info.get("pubdate") or info.get("ctime"),
        view=_stat_get(stat, "view"),
        like=_stat_get(stat, "like"),
        coin=_stat_get(stat, "coin"),
        favorite=_stat_get(stat, "favorite", "fav"),
        share=_stat_get(stat, "share"),
        danmaku=_stat_get(stat, "danmaku"),
        reply=_stat_get(stat, "reply"),
        url=f"https://www.bilibili.com/video/{bvid}" if bvid else "",
        source=source,
    )


def _parse_duration(value: Any) -> int:
    """解析 B 站搜索时长：'5:03' / '1:02:03' / 秒整数."""
    if value is None:
        return 0
    if isinstance(value, (int, float)):
        return int(value)
    text = str(value).strip()
    if not text:
        return 0
    if text.isdigit():
        return int(text)
    if ":" in text:
        parts = text.split(":")
        try:
            nums = [int(p) for p in parts]
        except ValueError:
            return 0
        if len(nums) == 3:
            return nums[0] * 3600 + nums[1] * 60 + nums[2]
        if len(nums) == 2:
            return nums[0] * 60 + nums[1]
        if len(nums) == 1:
            return nums[0]
    return 0


def _parse_tag_field(item: dict[str, Any]) -> list[str]:
    tags: list[str] = []
    raw = item.get("tag") or item.get("tags") or ""
    if isinstance(raw, str) and raw.strip():
        for part in re.split(r"[,，、\s]+", raw):
            part = part.strip()
            if part and part not in tags:
                tags.append(part)
    elif isinstance(raw, list):
        for t in raw:
            if isinstance(t, str) and t.strip():
                tags.append(t.strip())
            elif isinstance(t, dict):
                name = t.get("tag_name") or t.get("name") or ""
                if name:
                    tags.append(str(name))
    return tags


def _search_item_to_meta(item: dict[str, Any]) -> Optional[VideoMeta]:
    bvid = item.get("bvid") or ""
    if not bvid:
        return None
    # 过滤非视频卡
    if item.get("type") not in (None, "video", "ketang") and not bvid:
        return None
    author = item.get("author") or item.get("owner") or item.get("uname") or {}
    if isinstance(author, str):
        owner_name = author
        owner_mid = item.get("mid") or item.get("uid")
    else:
        owner_name = author.get("name") or item.get("author") or item.get("uname") or ""
        owner_mid = author.get("mid") or item.get("mid") or item.get("uid")

    duration = _parse_duration(item.get("duration") or item.get("length"))
    title = re.sub(r"<[^>]+>", "", item.get("title") or "")
    pic = item.get("pic") or item.get("cover") or ""
    if pic.startswith("//"):
        pic = "https:" + pic

    return VideoMeta(
        bvid=bvid,
        aid=item.get("aid") or item.get("id"),
        title=title,
        description=item.get("description") or item.get("desc") or "",
        owner_mid=int(owner_mid) if owner_mid else None,
        owner_name=str(owner_name or ""),
        duration=duration,
        pic=pic,
        tags=_parse_tag_field(item),
        tid=int(item["typeid"]) if str(item.get("typeid") or "").isdigit() else None,
        tname=item.get("typename") or item.get("cate_name") or "",
        pubdate=item.get("pubdate") or item.get("senddate"),
        view=int(item.get("play") or item.get("view") or 0),
        like=int(item.get("like") or 0),
        favorite=int(item.get("favorites") or 0),
        danmaku=int(item.get("danmaku") or item.get("video_review") or 0),
        url=f"https://www.bilibili.com/video/{bvid}",
        source=VideoSource.SEARCH,
    )


class BiliClient:
    def __init__(self, config: AppConfig):
        self.config = config
        self.cred = _credential(config.bilibili)

    def is_logged_in(self) -> bool:
        return self.config.bilibili.is_logged_in()

    async def _get_video_info(self, bvid: str) -> VideoMeta:
        from bilibili_api import video

        v = video.Video(bvid=bvid, credential=self.cred)
        info = await v.get_info()
        meta = _info_to_meta(info)
        try:
            tags_raw = await v.get_tags()
            tags: list[str] = []
            for t in tags_raw or []:
                if isinstance(t, dict):
                    name = t.get("tag_name") or t.get("name")
                    if name:
                        tags.append(str(name))
            if tags:
                meta.tags = tags
        except Exception:
            pass
        return meta

    def get_video(self, bvid: str) -> VideoMeta:
        bvid = parse_bvid(bvid) or bvid
        return _run(self._get_video_info(bvid))

    async def _search(self, keyword: str, page: int = 1, page_size: int = 20) -> list[VideoMeta]:
        from bilibili_api import search
        from bilibili_api.search import SearchObjectType

        result = await search.search_by_type(
            keyword,
            search_type=SearchObjectType.VIDEO,
            page=page,
            page_size=page_size,
        )
        items = []
        raw_list = []
        if isinstance(result, dict):
            raw_list = result.get("result") or result.get("data") or []
            if isinstance(raw_list, dict):
                raw_list = raw_list.get("result") or []
        for item in raw_list or []:
            if not isinstance(item, dict):
                continue
            # 有的结果 type 字段
            if item.get("type") not in (None, "video", "ketang"):
                # bilibili search 视频 type 有时是 str 'video' 或缺失
                if item.get("type") and item.get("type") != "video" and not item.get("bvid"):
                    continue
            meta = _search_item_to_meta(item)
            if meta:
                items.append(meta)
        return items

    def search_videos(self, keyword: str, page: int = 1, page_size: int = 20) -> list[VideoMeta]:
        return _run(self._search(keyword, page=page, page_size=page_size))

    async def _get_self(self) -> Optional[dict]:
        if not self.config.bilibili.sessdata:
            return None
        # 1) bilibili-api
        if self.cred:
            try:
                from bilibili_api.user import get_self_info

                return await get_self_info(self.cred)
            except Exception:
                pass
        # 2) nav HTTP 兜底（更稳，且能给出明确错误）
        import httpx

        cookies = {"SESSDATA": self.config.bilibili.sessdata}
        if self.config.bilibili.bili_jct:
            cookies["bili_jct"] = self.config.bilibili.bili_jct
        if self.config.bilibili.buvid3:
            cookies["buvid3"] = self.config.bilibili.buvid3
        if self.config.bilibili.dedeuserid:
            cookies["DedeUserID"] = self.config.bilibili.dedeuserid
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            "Referer": "https://www.bilibili.com",
        }
        async with httpx.AsyncClient(headers=headers, cookies=cookies, timeout=20) as client:
            r = await client.get("https://api.bilibili.com/x/web-interface/nav")
            body = r.json()
            data = body.get("data") or {}
            if body.get("code") == 0 and data.get("isLogin"):
                return {
                    "name": data.get("uname") or data.get("name"),
                    "mid": data.get("mid"),
                    "face": data.get("face"),
                    **data,
                }
        return None

    def get_self(self) -> Optional[dict]:
        return _run(self._get_self())

    def require_login(self) -> None:
        if not self.cred or not self.config.bilibili.sessdata:
            raise RuntimeError(
                "未登录。请先执行:\n"
                "  python -m bilinote auth login          # 扫码登录（推荐）\n"
                "  python -m bilinote auth set --cookie 'SESSDATA=...; bili_jct=...'\n"
                "  python -m bilinote auth status"
            )

    async def _history(self, page_size: int = 20, max_pages: int = 3) -> list[VideoMeta]:
        """优先 bilibili-api 新版历史，失败回退 HTTP cursor。"""
        self.require_login()
        out: list[VideoMeta] = []
        seen: set[str] = set()

        # 1) 官方库新版历史（分类+游标）
        try:
            from bilibili_api.user import HistoryType, get_self_history_new

            view_at = 0
            max_oid = 0
            for _ in range(max_pages):
                kwargs = {
                    "credential": self.cred,
                    "_type": HistoryType.ALL,
                    "ps": page_size,
                }
                if view_at:
                    kwargs["view_at"] = view_at
                if max_oid:
                    kwargs["max"] = max_oid
                data = await get_self_history_new(**kwargs)
                lst = (data or {}).get("list") or []
                if not lst:
                    break
                for item in lst:
                    meta = self._history_item_to_meta(item)
                    if meta and meta.bvid not in seen:
                        seen.add(meta.bvid)
                        out.append(meta)
                cursor = (data or {}).get("cursor") or {}
                view_at = int(cursor.get("view_at") or 0)
                max_oid = int(cursor.get("max") or 0)
                if not view_at and lst:
                    view_at = int(lst[-1].get("view_at") or 0)
                if not view_at:
                    break
            if out:
                return out
        except Exception:
            out = []
            seen = set()

        # 2) 旧版分页历史
        try:
            from bilibili_api.user import get_self_history

            for page in range(1, max_pages + 1):
                data = await get_self_history(
                    page_num=page, per_page_item=page_size, credential=self.cred
                )
                # 旧版可能直接是 list，或 {"list": ...}
                lst = data if isinstance(data, list) else (data or {}).get("list") or []
                if not lst:
                    break
                for item in lst:
                    meta = self._history_item_to_meta(item)
                    if meta and meta.bvid not in seen:
                        seen.add(meta.bvid)
                        out.append(meta)
            if out:
                return out
        except Exception:
            pass

        # 3) 裸 HTTP 兜底
        return await self._history_http(page_size=page_size, max_pages=max_pages)

    @staticmethod
    def _history_item_to_meta(item: dict) -> Optional[VideoMeta]:
        if not isinstance(item, dict):
            return None
        hist = item.get("history") or {}
        bvid = hist.get("bvid") or item.get("bvid") or ""
        if not bvid:
            # 旧版字段
            bvid = item.get("history", {}).get("bvid") if isinstance(item.get("history"), dict) else ""
        if not bvid:
            return None
        business = hist.get("business") or item.get("business") or ""
        if business and business not in ("archive", "pgc", "article-list", ""):
            if business not in ("archive", "pgc"):
                return None
        pic = item.get("cover") or item.get("pic") or ""
        if pic.startswith("//"):
            pic = "https:" + pic
        return VideoMeta(
            bvid=bvid,
            aid=hist.get("oid") or item.get("kid") or item.get("aid"),
            title=item.get("title") or "",
            description=item.get("intro") or "",
            owner_name=item.get("author_name") or item.get("name") or "",
            owner_mid=item.get("author_mid") or item.get("mid"),
            duration=int(item.get("duration") or 0),
            pic=pic,
            url=f"https://www.bilibili.com/video/{bvid}",
            source=VideoSource.HISTORY,
            extra={"view_at": item.get("view_at"), "business": business},
        )

    async def _history_http(self, page_size: int = 20, max_pages: int = 3) -> list[VideoMeta]:
        import httpx

        out: list[VideoMeta] = []
        headers = {
            "User-Agent": "Mozilla/5.0",
            "Referer": "https://www.bilibili.com",
        }
        cookies = {"SESSDATA": self.config.bilibili.sessdata}
        if self.config.bilibili.bili_jct:
            cookies["bili_jct"] = self.config.bilibili.bili_jct
        if self.config.bilibili.buvid3:
            cookies["buvid3"] = self.config.bilibili.buvid3

        view_at = 0
        async with httpx.AsyncClient(headers=headers, cookies=cookies, timeout=30) as client:
            for _ in range(max_pages):
                r = await client.get(
                    "https://api.bilibili.com/x/web-interface/history/cursor",
                    params={"ps": page_size, "view_at": view_at},
                )
                body = r.json()
                if body.get("code") != 0:
                    raise RuntimeError(
                        body.get("message")
                        or f"history error code={body.get('code')}（Cookie 可能过期）"
                    )
                resp = body.get("data") or {}
                lst = resp.get("list") or []
                if not lst:
                    break
                for item in lst:
                    meta = self._history_item_to_meta(item)
                    if meta:
                        out.append(meta)
                cursor = resp.get("cursor") or {}
                view_at = int(cursor.get("max") or cursor.get("view_at") or 0)
                if not view_at:
                    view_at = int(lst[-1].get("view_at") or 0)
                if not view_at:
                    break
        return out

    def get_history(self, page_size: int = 20, max_pages: int = 3) -> list[VideoMeta]:
        return _run(self._history(page_size=page_size, max_pages=max_pages))

    async def _fav_folders(self) -> list[FavoriteFolder]:
        self.require_login()
        # 优先 bilibili-api
        try:
            from bilibili_api import favorite_list

            mid = self.config.bilibili.dedeuserid
            if mid:
                mid = int(mid)
            else:
                info = await self._get_self()
                if not info:
                    raise RuntimeError("无法获取用户信息，请重新登录")
                mid = int(info.get("mid"))
            data = await favorite_list.get_video_favorite_list(
                uid=mid, credential=self.cred
            )
            folders = []
            for f in (data or {}).get("list") or []:
                folders.append(
                    FavoriteFolder(
                        media_id=int(f["id"]),
                        title=f.get("title") or "",
                        media_count=int(f.get("media_count") or 0),
                    )
                )
            return folders
        except Exception as primary_err:
            # HTTP 兜底
            try:
                return await self._fav_folders_http()
            except Exception as e:
                raise RuntimeError(
                    f"获取收藏夹失败: {primary_err}; fallback: {e}"
                ) from e

    async def _fav_folders_http(self) -> list[FavoriteFolder]:
        import httpx

        self_info = await self._get_self()
        mid = None
        if self_info:
            mid = self_info.get("mid")
        if not mid and self.config.bilibili.dedeuserid:
            mid = int(self.config.bilibili.dedeuserid)
        if not mid:
            raise RuntimeError("无法获取用户 mid，请重新扫码登录")

        cookies = {"SESSDATA": self.config.bilibili.sessdata}
        if self.config.bilibili.bili_jct:
            cookies["bili_jct"] = self.config.bilibili.bili_jct
        headers = {"User-Agent": "Mozilla/5.0", "Referer": "https://www.bilibili.com"}
        async with httpx.AsyncClient(headers=headers, cookies=cookies, timeout=30) as client:
            r = await client.get(
                "https://api.bilibili.com/x/v3/fav/folder/created/list-all",
                params={"up_mid": mid},
            )
            body = r.json()
            if body.get("code") != 0:
                raise RuntimeError(body.get("message") or str(body))
            data = body.get("data") or {}
            folders = []
            for f in data.get("list") or []:
                folders.append(
                    FavoriteFolder(
                        media_id=int(f["id"]),
                        title=f.get("title") or "",
                        media_count=int(f.get("media_count") or 0),
                    )
                )
            return folders

    def list_favorite_folders(self) -> list[FavoriteFolder]:
        return _run(self._fav_folders())

    async def _fav_videos(self, media_id: int, max_pages: int = 5) -> list[VideoMeta]:
        self.require_login()
        out: list[VideoMeta] = []
        try:
            from bilibili_api import favorite_list

            for page in range(1, max_pages + 1):
                data = await favorite_list.get_video_favorite_list_content(
                    media_id=media_id, page=page, credential=self.cred
                )
                medias = (data or {}).get("medias") or []
                if not medias:
                    break
                for m in medias:
                    meta = self._fav_item_to_meta(m, media_id)
                    if meta:
                        out.append(meta)
                # 无更多
                info = (data or {}).get("info") or {}
                media_count = int(info.get("media_count") or 0)
                if page * 20 >= media_count and media_count > 0:
                    break
                if not (data or {}).get("has_more", True) and page > 1:
                    # 部分版本无 has_more；以 medias 空为准
                    pass
            return out
        except Exception:
            return await self._fav_videos_http(media_id, max_pages=max_pages)

    @staticmethod
    def _fav_item_to_meta(m: dict, media_id: int) -> Optional[VideoMeta]:
        bvid = m.get("bvid")
        if not bvid:
            return None
        upper = m.get("upper") or {}
        cnt = m.get("cnt_info") or {}
        pic = m.get("cover") or m.get("pic") or ""
        if pic.startswith("//"):
            pic = "https:" + pic
        return VideoMeta(
            bvid=bvid,
            aid=m.get("id") or m.get("aid"),
            title=m.get("title") or "",
            description=m.get("intro") or m.get("desc") or "",
            owner_mid=upper.get("mid"),
            owner_name=upper.get("name") or "",
            duration=int(m.get("duration") or 0),
            pic=pic,
            view=int(cnt.get("play") or m.get("play") or 0),
            danmaku=int(cnt.get("danmaku") or 0),
            url=f"https://www.bilibili.com/video/{bvid}",
            source=VideoSource.FAVORITE,
            extra={"media_id": media_id},
        )

    async def _fav_videos_http(self, media_id: int, max_pages: int = 5) -> list[VideoMeta]:
        import httpx

        cookies = {"SESSDATA": self.config.bilibili.sessdata}
        if self.config.bilibili.bili_jct:
            cookies["bili_jct"] = self.config.bilibili.bili_jct
        headers = {"User-Agent": "Mozilla/5.0", "Referer": "https://www.bilibili.com"}
        out: list[VideoMeta] = []
        async with httpx.AsyncClient(headers=headers, cookies=cookies, timeout=30) as client:
            for pn in range(1, max_pages + 1):
                r = await client.get(
                    "https://api.bilibili.com/x/v3/fav/resource/list",
                    params={
                        "media_id": media_id,
                        "pn": pn,
                        "ps": 20,
                        "platform": "web",
                    },
                )
                body = r.json()
                if body.get("code") != 0:
                    raise RuntimeError(body.get("message") or str(body))
                data = body.get("data") or {}
                medias = data.get("medias") or []
                if not medias:
                    break
                for m in medias:
                    meta = self._fav_item_to_meta(m, media_id)
                    if meta:
                        out.append(meta)
                if not data.get("has_more"):
                    break
        return out

    def list_favorite_videos(self, media_id: int, max_pages: int = 5) -> list[VideoMeta]:
        return _run(self._fav_videos(media_id, max_pages=max_pages))

    async def _subtitles(self, bvid: str) -> Optional[Transcript]:
        """官方/AI 字幕。多数视频无字幕，失败返回 None（由 ASR 接管）."""
        import httpx

        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            "Referer": f"https://www.bilibili.com/video/{bvid}",
        }
        cookies = {}
        if self.config.bilibili.sessdata:
            cookies["SESSDATA"] = self.config.bilibili.sessdata
        if self.config.bilibili.bili_jct:
            cookies["bili_jct"] = self.config.bilibili.bili_jct
        if self.config.bilibili.buvid3:
            cookies["buvid3"] = self.config.bilibili.buvid3

        async with httpx.AsyncClient(headers=headers, cookies=cookies, timeout=30) as client:
            r = await client.get(
                "https://api.bilibili.com/x/web-interface/view",
                params={"bvid": bvid},
            )
            body = r.json()
            if body.get("code") != 0:
                return None
            data = body.get("data") or {}
            pages = data.get("pages") or []
            cid = pages[0]["cid"] if pages else data.get("cid")
            if not cid:
                return None

            subtitle = []
            # 1) player/v2（无需 WBI，常可用）
            r2 = await client.get(
                "https://api.bilibili.com/x/player/v2",
                params={"bvid": bvid, "cid": cid},
            )
            pdata = (r2.json().get("data") or {})
            subtitle = (pdata.get("subtitle") or {}).get("subtitles") or []

            # 2) bilibili-api 补充（若已登录）
            if not subtitle and self.cred:
                try:
                    from bilibili_api import video as bvideo

                    v = bvideo.Video(bvid=bvid, credential=self.cred)
                    if hasattr(v, "get_subtitle"):
                        sub_info = await v.get_subtitle(cid=cid)
                        if isinstance(sub_info, dict):
                            subtitle = (
                                (sub_info.get("subtitles") or [])
                                or (sub_info.get("subtitle") or {}).get("subtitles")
                                or []
                            )
                except Exception:
                    pass

            if not subtitle:
                return None

            preferred = None
            for s in subtitle:
                lan = (s.get("lan") or s.get("lang") or "").lower()
                lan_doc = s.get("lan_doc") or ""
                if "zh" in lan or "中" in lan_doc or "ai-zh" in lan:
                    preferred = s
                    break
            if not preferred:
                preferred = subtitle[0]

            url = preferred.get("subtitle_url") or preferred.get("url") or ""
            if url.startswith("//"):
                url = "https:" + url
            if not url:
                return None

            r3 = await client.get(url)
            try:
                data = r3.json()
            except Exception:
                return None

        body_lines = data.get("body") or data.get("data") or []
        if isinstance(body_lines, dict):
            body_lines = body_lines.get("body") or []
        segments: list[TranscriptSegment] = []
        texts: list[str] = []
        for line in body_lines:
            content = line.get("content") or line.get("text") or ""
            if not content:
                continue
            from_ = float(line.get("from") or line.get("start") or 0)
            to_ = float(line.get("to") or line.get("end") or from_)
            segments.append(TranscriptSegment(start=from_, end=to_, text=content))
            texts.append(content)
        if not texts:
            return None
        return Transcript(
            bvid=bvid,
            language=preferred.get("lan") or "zh",
            engine="official_subtitle",
            model="",
            source="subtitle",
            full_text="\n".join(texts),
            segments=segments,
            created_at=utcnow(),
            extra={"lan_doc": preferred.get("lan_doc")},
        )

    def get_subtitles(self, bvid: str) -> Optional[Transcript]:
        bvid = parse_bvid(bvid) or bvid
        return _run(self._subtitles(bvid))
