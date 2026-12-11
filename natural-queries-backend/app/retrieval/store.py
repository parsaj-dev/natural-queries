"""Where the table embeddings live: pgvector in Postgres, or memory.

``PgVectorStore`` keeps one row per (table, model) in ``schema_embeddings`` and
ranks with pgvector's cosine distance operator ``<=>``. With 17 tables a
sequential scan is exact and instant, so there is no HNSW or IVFFlat index; one
would only matter with thousands of rows.

``MemoryStore`` does the same ranking with numpy. Tests use it, and so does the
API when no database URL is set.
"""

import threading
from typing import Protocol

import numpy as np


class VectorStore(Protocol):
    def sync(self, model: str, rows: dict[str, tuple[str, np.ndarray]]) -> int: ...

    def hashes(self, model: str) -> dict[str, str]: ...

    def search(self, model: str, query: np.ndarray, k: int) -> list[tuple[str, float]]: ...


def _literal(vector: np.ndarray) -> str:
    return "[" + ",".join(f"{x:.7f}" for x in vector.tolist()) + "]"


class MemoryStore:
    def __init__(self) -> None:
        self._rows: dict[str, dict[str, tuple[str, np.ndarray]]] = {}

    def hashes(self, model: str) -> dict[str, str]:
        return {name: h for name, (h, _) in self._rows.get(model, {}).items()}

    def sync(self, model: str, rows: dict[str, tuple[str, np.ndarray]]) -> int:
        current = self._rows.setdefault(model, {})
        changed = sum(1 for name, (h, _) in rows.items() if current.get(name, ("",))[0] != h)
        self._rows[model] = dict(rows)
        return changed

    def search(self, model: str, query: np.ndarray, k: int) -> list[tuple[str, float]]:
        rows = self._rows.get(model, {})
        scored = [(name, float(np.dot(vec, query))) for name, (_, vec) in rows.items()]
        scored.sort(key=lambda item: item[1], reverse=True)
        return scored[:k]


SCHEMA_SQL = """
CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE IF NOT EXISTS schema_embeddings (
    table_name text NOT NULL,
    model text NOT NULL,
    doc_hash text NOT NULL,
    embedding vector({dims}) NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (table_name, model)
);
"""


class PgVectorStore:
    """pgvector over psycopg. One connection, reopened if it drops.

    Neon's pooled endpoint runs PgBouncer in transaction mode, so prepared
    statements are off (``prepare_threshold=None``).
    """

    def __init__(self, url: str, dimensions: int = 384, connect_timeout: int = 10) -> None:
        self.url = url
        self.dimensions = dimensions
        self.connect_timeout = connect_timeout
        self._conn = None
        self._lock = threading.Lock()
        self._ready = False

    def _connection(self):
        import psycopg

        if self._conn is None or self._conn.closed:
            self._conn = psycopg.connect(
                self.url,
                autocommit=True,
                prepare_threshold=None,
                connect_timeout=self.connect_timeout,
            )
            self._ready = False
        if not self._ready:
            self._conn.execute(SCHEMA_SQL.format(dims=int(self.dimensions)))
            self._ready = True
        return self._conn

    def _run(self, fn):
        with self._lock:
            try:
                return fn(self._connection())
            except Exception:
                # A dropped connection (Neon scales to zero) gets one fresh try.
                if self._conn is not None:
                    self._conn.close()
                self._conn = None
                return fn(self._connection())

    def hashes(self, model: str) -> dict[str, str]:
        def query(conn):
            cur = conn.execute(
                "SELECT table_name, doc_hash FROM schema_embeddings WHERE model = %s", (model,)
            )
            return dict(cur.fetchall())

        return self._run(query)

    def sync(self, model: str, rows: dict[str, tuple[str, np.ndarray]]) -> int:
        def write(conn):
            existing = dict(
                conn.execute(
                    "SELECT table_name, doc_hash FROM schema_embeddings WHERE model = %s",
                    (model,),
                ).fetchall()
            )
            changed = 0
            with conn.transaction():
                for name, (doc_hash, vector) in rows.items():
                    if existing.get(name) == doc_hash:
                        continue
                    conn.execute(
                        """
                        INSERT INTO schema_embeddings (table_name, model, doc_hash, embedding)
                        VALUES (%s, %s, %s, %s::vector)
                        ON CONFLICT (table_name, model) DO UPDATE
                        SET doc_hash = EXCLUDED.doc_hash, embedding = EXCLUDED.embedding,
                            updated_at = now()
                        """,
                        (name, model, doc_hash, _literal(vector)),
                    )
                    changed += 1
                stale = sorted(set(existing) - set(rows))
                if stale:
                    conn.execute(
                        "DELETE FROM schema_embeddings WHERE model = %s AND table_name = ANY(%s)",
                        (model, stale),
                    )
                    changed += len(stale)
            return changed

        return self._run(write)

    def search(self, model: str, query: np.ndarray, k: int) -> list[tuple[str, float]]:
        literal = _literal(query)

        def select(conn):
            cur = conn.execute(
                """
                SELECT table_name, 1 - (embedding <=> %s::vector) AS similarity
                FROM schema_embeddings
                WHERE model = %s
                ORDER BY embedding <=> %s::vector
                LIMIT %s
                """,
                (literal, model, literal, k),
            )
            return [(name, float(sim)) for name, sim in cur.fetchall()]

        return self._run(select)
