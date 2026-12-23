"""The search index: an interface and its backends."""

from seekloft.index.base import Index, IndexChunk, SearchFilters, SearchHit, SearchQuery

__all__ = ["Index", "IndexChunk", "SearchFilters", "SearchHit", "SearchQuery"]
