"""The search index: an interface and its backends."""

from recallo.index.base import Index, IndexChunk, SearchHit, SearchQuery

__all__ = ["Index", "IndexChunk", "SearchHit", "SearchQuery"]
