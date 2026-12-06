"""从历史/收藏视频学习画像标签."""

from __future__ import annotations

import re
from collections import Counter

from bilinote.config import RecommendConfig
from bilinote.models import UserProfile, VideoMeta

# 简单中英文 token：连续汉字 2+ 或英文词
_TOKEN_RE = re.compile(r"[\u4e00-\u9fff]{2,}|[A-Za-z][A-Za-z0-9\+\#\.]{1,}")


def tokenize(text: str) -> list[str]:
    if not text:
        return []
    return [t.lower() if t.isascii() else t for t in _TOKEN_RE.findall(text)]


def learn_from_videos(
    profile: UserProfile,
    videos: list[VideoMeta],
    *,
    boost: float,
    tag_cap: float = 5.0,
    top_n: int = 40,
) -> UserProfile:
    """把视频标签/标题信号合并进 learned_*。"""
    tag_counter: Counter[str] = Counter()
    up_counter: Counter[int] = Counter()

    for v in videos:
        for t in v.tags:
            if t and len(t) >= 2:
                tag_counter[t] += 2
        for tok in tokenize(v.title):
            if len(tok) >= 2:
                tag_counter[tok] += 1
        if v.owner_mid:
            up_counter[v.owner_mid] += 1

    # 归一到 boost 量级
    if tag_counter:
        max_c = max(tag_counter.values())
        for tag, c in tag_counter.most_common(top_n):
            add = boost * (c / max_c)
            profile.learned_tags[tag] = min(
                tag_cap, profile.learned_tags.get(tag, 0.0) + add
            )

    if up_counter:
        max_u = max(up_counter.values())
        for mid, c in up_counter.most_common(30):
            add = boost * (c / max_u)
            key = mid
            profile.learned_ups[key] = profile.learned_ups.get(key, 0.0) + add

    return profile


def apply_learn(
    profile: UserProfile,
    videos: list[VideoMeta],
    rec_cfg: RecommendConfig,
    kind: str = "history",
) -> UserProfile:
    boost = rec_cfg.history_boost if kind == "history" else rec_cfg.favorite_boost
    return learn_from_videos(profile, videos, boost=boost)
