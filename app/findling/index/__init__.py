"""The search index: an interface and its backends."""

from findling.index.base import Index, IndexChunk, SearchFilters, SearchHit, SearchQuery

__all__ = ["Index", "IndexChunk", "SearchFilters", "SearchHit", "SearchQuery"]
