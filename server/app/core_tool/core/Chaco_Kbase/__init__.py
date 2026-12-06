"""Legacy topic-material scope metadata kept for Source Hub archives."""
from .kb_registry import KnowledgeBaseRegistry, kb_registry
from .kb_scope import (
    KB_DOMAIN_TOPIC_NEWS,
    KB_SCOPE_VERSION,
    topic_news_collection_name,
    topic_news_kb_id,
)

__all__ = [
    'KnowledgeBaseRegistry', 
    'KB_DOMAIN_TOPIC_NEWS',
    'KB_SCOPE_VERSION',
    'kb_registry',
    'topic_news_collection_name',
    'topic_news_kb_id',
]
