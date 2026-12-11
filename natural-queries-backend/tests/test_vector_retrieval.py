"""Tests for the embedding retrievers, the stores and the request option.

A fake embedder stands in for the ONNX model, so these run offline and fast.
``test_pgvector_store_round_trip`` runs against a real Postgres with pgvector
when ``TEST_DATABASE_URL`` is set (CI starts one); otherwise it is skipped.
"""

import asyncio
import os
import uuid

import numpy as np
import pytest
from pydantic import ValidationError

from app import main
from app.pipeline.generate import _cache_key
from app.retrieval import (
    HybridRetriever,
    SchemaIndex,
    VectorRetriever,
    get_retriever,
)
from app.retrieval.documents import document_hash, table_document, table_documents
from app.retrieval.store import MemoryStore, PgVectorStore
from app.schema import get_schema
from evals.retrieval import gold_tables

TABLES = [t.name for t in get_schema().tables]


class FakeEmbedder:
    """One axis per table: a document points along its table's axis, a query
    points along every table whose name appears in it."""

    model_name = "fake"
    dimensions = len(TABLES)

    def __init__(self) -> None:
        self.document_calls = 0

    def _axis(self, names: list[str]) -> np.ndarray:
        v = np.zeros(self.dimensions, dtype=np.float32)
        for name in names:
            v[TABLES.index(name)] = 1.0
        n = np.linalg.norm(v)
        return v / n if n else v

    def embed_documents(self, texts: list[str]) -> np.ndarray:
        self.document_calls += 1
        names = [t.splitlines()[0].removeprefix("Table ").replace(" ", "_") for t in texts]
        return np.array([self._axis([n]) for n in names])

    def embed_query(self, text: str) -> np.ndarray:
        words = text.replace("?", "").split()
        return self._axis([w for w in words if w in TABLES])


def _index() -> SchemaIndex:
    return SchemaIndex(FakeEmbedder(), MemoryStore())


def test_every_table_has_a_document_naming_its_columns():
    docs = table_documents()
    assert set(docs) == set(TABLES)
    wells = next(t for t in get_schema().tables if t.name == "Wells")
    assert table_document(wells).startswith("Table Wells")
    assert all(col.name.replace("_", " ") in docs["Wells"] for col in wells.columns)


def test_index_syncs_once_and_skips_unchanged_documents():
    index = _index()
    assert index.ensure_synced() == len(TABLES)
    assert index.ensure_synced() == 0
    # A fresh index over the same store finds every hash current.
    again = SchemaIndex(index.embedder, index.store)
    assert again.ensure_synced() == 0
    assert index.embedder.document_calls == 1


def test_vector_retriever_takes_nearest_tables_and_their_fk_neighbours():
    selected = VectorRetriever(_index(), top_k=1).select("rows in Chemical_Analysis")
    assert "Chemical_Analysis" in selected
    # Chemical_Analysis is joined to its analysis items and to its well report.
    assert "Analysis_Items" in selected
    assert len(selected) < len(TABLES)


def test_vector_retriever_falls_back_to_whole_schema_on_failure():
    class Broken:
        def rank(self, question, k):
            raise ConnectionError("database asleep")

    assert VectorRetriever(Broken()).select("anything") is None
    assert HybridRetriever(Broken()).select("anything") is None


def test_hybrid_fuses_keyword_and_vector_rankings():
    hybrid = HybridRetriever(_index(), top_k=1)
    selected = hybrid.select("Drillers")
    assert "Drillers" in selected


def test_memory_store_ranks_by_cosine_similarity():
    store = MemoryStore()
    store.sync(
        "m",
        {
            "a": ("h1", np.array([1.0, 0.0], dtype=np.float32)),
            "b": ("h2", np.array([0.0, 1.0], dtype=np.float32)),
        },
    )
    hits = store.search("m", np.array([0.9, 0.1], dtype=np.float32), 2)
    assert [name for name, _ in hits] == ["a", "b"]


def test_get_retriever_builds_every_mode():
    get_retriever.__globals__["get_schema_index"].cache_clear()
    for mode in ("whole", "keyword", "vector", "hybrid"):
        assert get_retriever(mode).mode == mode
    # The dev-split choices from evals/retrieval.py.
    assert get_retriever("vector").top_k == 5
    assert get_retriever("hybrid").top_k == 3


def test_cache_key_separates_retrieval_modes():
    assert _cache_key("q", None, "whole") != _cache_key("q", None, "vector")


def test_gold_tables_ignore_ctes_and_aliases():
    sql = (
        "WITH recent AS (SELECT * FROM Well_Reports w) "
        "SELECT count(*) FROM recent JOIN Wells ON recent.Well_ID = Wells.Well_ID"
    )
    assert gold_tables(sql, set(TABLES)) == {"Well_Reports", "Wells"}


def test_document_hash_changes_with_text():
    assert document_hash("a") != document_hash("b")


def test_generate_request_picks_its_retriever(monkeypatch):
    # Called directly rather than over HTTP, so the shared rate limiter that
    # other endpoint tests spend does not decide the result.
    seen = {}

    async def fake_generate(question, *, retriever=None, **kwargs):
        seen["mode"] = retriever.mode
        return "ok"

    monkeypatch.setattr(main, "generate_sql", fake_generate)
    asyncio.run(main.generate(main.GenerateRequest(question="q", retrieval="keyword")))
    assert seen["mode"] == "keyword"
    asyncio.run(main.generate(main.GenerateRequest(question="q")))
    assert seen["mode"] == main.settings.retrieval_mode
    with pytest.raises(ValidationError):
        main.GenerateRequest(question="q", retrieval="magic")


@pytest.mark.skipif(not os.environ.get("TEST_DATABASE_URL"), reason="no TEST_DATABASE_URL")
def test_pgvector_store_round_trip():
    store = PgVectorStore(os.environ["TEST_DATABASE_URL"], dimensions=3)
    model = f"test-{uuid.uuid4().hex[:8]}"
    rows = {
        "a": ("h1", np.array([1.0, 0.0, 0.0], dtype=np.float32)),
        "b": ("h2", np.array([0.0, 1.0, 0.0], dtype=np.float32)),
        "c": ("h3", np.array([0.0, 0.0, 1.0], dtype=np.float32)),
    }
    try:
        assert store.sync(model, rows) == 3
        assert store.sync(model, rows) == 0
        assert store.hashes(model) == {"a": "h1", "b": "h2", "c": "h3"}
        hits = store.search(model, np.array([0.1, 0.9, 0.0], dtype=np.float32), 2)
        assert [name for name, _ in hits] == ["b", "a"]
        assert hits[0][1] == pytest.approx(0.9 / np.linalg.norm([0.1, 0.9]), abs=1e-4)
        # Dropping a table deletes its row.
        assert store.sync(model, {"a": rows["a"]}) == 2
        assert store.hashes(model) == {"a": "h1"}
    finally:
        store.sync(model, {})


def test_warm_retrieval_loads_the_index_and_never_raises(monkeypatch):
    index = SchemaIndex(FakeEmbedder(), MemoryStore())
    monkeypatch.setattr(main, "get_schema_index", lambda: index)
    main.warm_retrieval()
    assert index.ensure_synced() == 0  # already synced by the warm-up

    def broken():
        raise ConnectionError("database asleep")

    monkeypatch.setattr(main, "get_schema_index", broken)
    main.warm_retrieval()  # logs, does not raise
