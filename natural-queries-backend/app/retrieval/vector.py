"""Embedding retrieval over the schema, and a keyword plus embedding hybrid.

Each table is embedded once (see ``documents.py``) and stored in pgvector. A
question is embedded with the same model, the nearest tables are taken, and
their foreign-key neighbours are added so joins still work, as the keyword
retriever does.

Any failure (database unreachable, model missing) falls back to the whole
schema: retrieval can make a prompt smaller, but it must never stop an answer.
"""

import logging
import threading

from app.retrieval.documents import document_hash, fk_neighbors, table_documents
from app.retrieval.embedding import Embedder
from app.retrieval.keyword import KeywordRetriever
from app.retrieval.store import VectorStore
from app.schema import get_schema

logger = logging.getLogger("app.retrieval")

# Reciprocal rank fusion constant; 60 is the value from the original paper
# (Cormack, Clarke and Buettcher, 2009) and the usual default.
RRF_K = 60


class SchemaIndex:
    """The table embeddings, synced to the store on first use."""

    def __init__(self, embedder: Embedder, store: VectorStore) -> None:
        self.embedder = embedder
        self.store = store
        self._synced = False
        self._lock = threading.Lock()

    def ensure_synced(self) -> int:
        """Embed and write any table whose document changed. Returns rows written."""
        if self._synced:
            return 0
        with self._lock:
            if self._synced:
                return 0
            docs = table_documents()
            hashes = {name: document_hash(text) for name, text in docs.items()}
            stored = self.store.hashes(self.embedder.model_name)
            written = 0
            if stored != hashes:
                names = sorted(docs)
                vectors = self.embedder.embed_documents([docs[n] for n in names])
                rows = {n: (hashes[n], v) for n, v in zip(names, vectors, strict=True)}
                written = self.store.sync(self.embedder.model_name, rows)
                logger.info("schema index: wrote %d embeddings", written)
            self._synced = True
            return written

    def rank(self, question: str, k: int) -> list[tuple[str, float]]:
        self.ensure_synced()
        query = self.embedder.embed_query(question)
        return self.store.search(self.embedder.model_name, query, k)


class VectorRetriever:
    mode = "vector"

    def __init__(self, index: SchemaIndex, *, top_k: int = 3) -> None:
        self.index = index
        self.top_k = top_k

    def select(self, question: str) -> list[str] | None:
        try:
            hits = self.index.rank(question, self.top_k)
        except Exception:
            logger.warning("vector retrieval failed; using the whole schema", exc_info=True)
            return None
        if not hits:
            return None
        selected = {name for name, _ in hits}
        selected |= fk_neighbors(get_schema(), selected)
        return sorted(selected)


class HybridRetriever:
    """Reciprocal rank fusion of the keyword and embedding rankings."""

    mode = "hybrid"

    def __init__(
        self, index: SchemaIndex, keyword: KeywordRetriever | None = None, *, top_k: int = 3
    ) -> None:
        self.index = index
        self.keyword = keyword or KeywordRetriever()
        self.top_k = top_k

    def select(self, question: str) -> list[str] | None:
        try:
            vector_hits = self.index.rank(question, len(get_schema().tables))
        except Exception:
            logger.warning("hybrid retrieval failed; using the whole schema", exc_info=True)
            return None
        scores: dict[str, float] = {}
        for ranking in (self.keyword.rank(question), vector_hits):
            for rank, (name, _) in enumerate(ranking, start=1):
                scores[name] = scores.get(name, 0.0) + 1.0 / (RRF_K + rank)
        if not scores:
            return None
        best = sorted(scores, key=lambda name: scores[name], reverse=True)[: self.top_k]
        selected = set(best) | fk_neighbors(get_schema(), set(best))
        return sorted(selected)
