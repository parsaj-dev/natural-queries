"""Schema retrieval: choose which tables to put in the prompt."""

from functools import lru_cache

from app.retrieval.base import Retriever
from app.retrieval.keyword import KeywordRetriever
from app.retrieval.vector import HybridRetriever, SchemaIndex, VectorRetriever
from app.retrieval.whole import WholeSchemaRetriever

MODES = ("whole", "keyword", "vector", "hybrid")


@lru_cache
def get_schema_index() -> SchemaIndex:
    """The shared embedding index: pgvector when a database URL is set, else memory."""
    from app.config import get_settings
    from app.retrieval.embedding import FastEmbedEmbedder
    from app.retrieval.store import MemoryStore, PgVectorStore

    settings = get_settings()
    embedder = FastEmbedEmbedder(settings.embedding_model, settings.embedding_cache_dir or None)
    store = PgVectorStore(settings.database_url) if settings.database_url else MemoryStore()
    return SchemaIndex(embedder, store)


def get_retriever(mode: str = "whole") -> Retriever:
    """Return the retriever for a config mode. Unknown modes fall back to whole."""
    if mode == "keyword":
        return KeywordRetriever()
    if mode in ("vector", "hybrid"):
        from app.config import get_settings

        settings = get_settings()
        index = get_schema_index()
        if mode == "vector":
            return VectorRetriever(index, top_k=settings.vector_top_k)
        return HybridRetriever(index, top_k=settings.hybrid_top_k)
    return WholeSchemaRetriever()


__all__ = [
    "MODES",
    "HybridRetriever",
    "KeywordRetriever",
    "Retriever",
    "SchemaIndex",
    "VectorRetriever",
    "WholeSchemaRetriever",
    "get_retriever",
    "get_schema_index",
]
