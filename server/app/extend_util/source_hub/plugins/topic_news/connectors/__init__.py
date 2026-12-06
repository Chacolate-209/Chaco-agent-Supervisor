from __future__ import annotations

from .base import ConnectorResult, NewsConnector
from .brave import BraveNewsConnector
from .gdelt import GDELTDocConnector
from .google_news import GoogleNewsRSSConnector
from .newsapi import NewsAPIConnector
from .rss import RSSConnector, parse_feed_items
from .site_search import SiteScopedSearchConnector

__all__ = [
    "BraveNewsConnector",
    "ConnectorResult",
    "GDELTDocConnector",
    "GoogleNewsRSSConnector",
    "NewsAPIConnector",
    "NewsConnector",
    "RSSConnector",
    "SiteScopedSearchConnector",
    "parse_feed_items",
]
