"""混合推荐：多路召回 + 可解释加权打分."""

from __future__ import annotations

import math
import time
from typing import Optional

from bilinote.bilibili.client import BiliClient
from bilinote.config import AppConfig, RecommendConfig
from bilinote.models import RecommendItem, UserProfile, VideoMeta, VideoSource
from bilinote.recommend.profile_learn import tokenize


class RecommendEngine:
    def __init__(self, config: AppConfig, client: Optional[BiliClient] = None):
        self.config = config
        self.profile: UserProfile = config.profile
        self.rec: RecommendConfig = config.recommend
        self.client = client or BiliClient(config)

    def recall(self, exclude_bvids: Optional[set[str]] = None) -> list[VideoMeta]:
        exclude_bvids = exclude_bvids or set()
        keywords = list(self.profile.keywords)
        # 标签扩展
        for tag, w in sorted(
            self.profile.effective_tags().items(), key=lambda x: -x[1]
        )[:5]:
            if tag not in keywords:
                keywords.append(tag)

        if not keywords:
            keywords = ["知识区"]

        seen: dict[str, VideoMeta] = {}
        per = self.rec.candidate_per_keyword
        for kw in keywords:
            try:
                items = self.client.search_videos(kw, page=1, page_size=per)
            except Exception:
                continue
            for v in items:
                if v.bvid in exclude_bvids:
                    continue
                if v.owner_mid and v.owner_mid in self.profile.blocked_ups:
                    continue
                if v.bvid not in seen:
                    v.source = VideoSource.RECOMMEND
                    seen[v.bvid] = v
        return list(seen.values())

    def score_one(self, video: VideoMeta) -> RecommendItem:
        w = self.rec
        profile = self.profile
        tags = profile.effective_tags()
        breakdown: dict[str, float] = {}
        reasons: list[str] = []

        # Tag overlap：只允许「偏好标签完整出现在视频标签/标题」或完全相等
        # 禁止短词反向命中（如视频 token「学习」命中偏好「机器学习」）
        title_blob = f"{video.title} {video.description}"
        vtags = set(video.tags)
        tag_score = 0.0
        hit_tags: list[str] = []
        if tags:
            for t, weight in tags.items():
                t_l = t.lower() if t.isascii() else t
                hit = False
                for vt in vtags:
                    vt_l = (vt.lower() if vt.isascii() else vt)
                    if t_l == vt_l or (len(t_l) >= 2 and t_l in vt_l):
                        hit = True
                        break
                blob = title_blob.lower() if t.isascii() else title_blob
                if not hit and len(t_l) >= 2 and t_l in blob:
                    hit = True
                if hit:
                    tag_score += weight
                    hit_tags.append(f"{t}({weight})")
            max_possible = sum(sorted(tags.values(), reverse=True)[:5]) or 1.0
            tag_score = min(1.0, tag_score / max_possible)
        breakdown["tag"] = tag_score
        if hit_tags:
            reasons.append("标签命中: " + ", ".join(hit_tags[:5]))

        # Keyword
        blob = f"{video.title} {video.description}".lower()
        kw_hits = 0
        kw_total = max(1, len(profile.keywords))
        for kw in profile.keywords:
            if kw.lower() in blob or kw in video.title:
                kw_hits += 1
                reasons.append(f"关键词: 「{kw}」")
        kw_score = kw_hits / kw_total
        breakdown["keyword"] = kw_score

        # Negative
        neg = 0.0
        for nk in profile.negative_keywords:
            if nk and (nk.lower() in blob or nk in video.title):
                neg += 0.3
                reasons.append(f"负向词: 「{nk}」")
        breakdown["negative"] = neg

        # UP
        up_score = 0.0
        if video.owner_mid:
            if video.owner_mid in profile.preferred_ups:
                up_score = 1.0
                reasons.append(f"偏好 UP: {video.owner_name or video.owner_mid}")
            elif video.owner_mid in profile.learned_ups:
                up_score = min(1.0, profile.learned_ups[video.owner_mid] / 2.0)
                if up_score > 0.2:
                    reasons.append(f"常看 UP: {video.owner_name or video.owner_mid}")
        breakdown["up"] = up_score

        # Popularity (log views)
        pop = math.log1p(max(0, video.view)) / math.log1p(10_000_000)
        pop = min(1.0, max(0.0, pop))
        breakdown["popularity"] = pop

        # Recency
        now = int(time.time())
        recency = 0.5
        if video.pubdate:
            age_days = max(0, (now - int(video.pubdate)) / 86400)
            # 半衰期约 90 天
            recency = math.exp(-age_days / 90.0)
        breakdown["recency"] = recency

        # Duration gaussian-like
        prefer = profile.duration_prefer_sec or 900
        tol = max(1, profile.duration_tolerance_sec or 1800)
        if video.duration > 0:
            dist = abs(video.duration - prefer)
            dur_score = math.exp(-((dist / tol) ** 2))
            if dist < tol * 0.5:
                reasons.append("时长接近偏好")
        else:
            dur_score = 0.5
        breakdown["duration"] = dur_score

        total = (
            w.weight_tag * tag_score
            + w.weight_keyword * kw_score
            + w.weight_up * up_score
            + w.weight_popularity * pop
            + w.weight_recency * recency
            + w.weight_duration * dur_score
            - neg
        )
        return RecommendItem(
            video=video,
            score=round(total, 4),
            reasons=reasons,
            breakdown={k: round(v, 4) for k, v in breakdown.items()},
        )

    def rank(self, candidates: list[VideoMeta], top_k: Optional[int] = None) -> list[RecommendItem]:
        top_k = top_k or self.rec.top_k
        scored = [self.score_one(v) for v in candidates]
        scored.sort(key=lambda x: x.score, reverse=True)
        return scored[:top_k]

    def recommend(self, exclude_bvids: Optional[set[str]] = None, top_k: Optional[int] = None) -> list[RecommendItem]:
        candidates = self.recall(exclude_bvids=exclude_bvids)
        return self.rank(candidates, top_k=top_k)
