"""The search index: an interface and its backends."""

from findling.index.base import Index, IndexChunk, SearchHit, SearchQuery

__all__ = ["Index", "IndexChunk", "SearchHit", "SearchQuery"]
