"""Sentence embeddings, computed in-process.

The default model is BAAI/bge-small-en-v1.5 through fastembed: 384 dimensions,
an ONNX model of about 130 MB that runs on the CPU, so there is no embedding API
to pay for or rate-limit. It loads on first use, which keeps the default
whole-schema deployment from paying its memory cost.

Memory, measured on 2026-12-11: the app alone is about 115 MB resident, the
loaded model adds about 230 MB. ONNX Runtime grows its arena with batch size
(17 documents in one batch added another 100 MB), so this embeds one text at a
time on one thread and stays near 355 MB, inside a 512 MB free instance.
"""

import threading
from typing import Protocol

import numpy as np

# bge models want this instruction on the query side only.
BGE_QUERY_PREFIX = "Represent this sentence for searching relevant passages: "


class Embedder(Protocol):
    model_name: str
    dimensions: int

    def embed_documents(self, texts: list[str]) -> np.ndarray: ...

    def embed_query(self, text: str) -> np.ndarray: ...


def _normalize(vectors: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(vectors, axis=-1, keepdims=True)
    return vectors / np.where(norms == 0, 1, norms)


class FastEmbedEmbedder:
    def __init__(self, model_name: str = "BAAI/bge-small-en-v1.5", cache_dir: str | None = None):
        self.model_name = model_name
        self.cache_dir = cache_dir
        self.dimensions = 384
        self._model = None
        self._lock = threading.Lock()

    def _load(self):
        with self._lock:
            if self._model is None:
                from fastembed import TextEmbedding

                self._model = TextEmbedding(self.model_name, cache_dir=self.cache_dir, threads=1)
                self.dimensions = len(next(iter(self._model.embed(["probe"]))))
        return self._model

    def embed_documents(self, texts: list[str]) -> np.ndarray:
        model = self._load()
        vectors = [next(iter(model.embed([text], batch_size=1))) for text in texts]
        return _normalize(np.array(vectors, dtype=np.float32))

    def embed_query(self, text: str) -> np.ndarray:
        prefix = BGE_QUERY_PREFIX if "bge" in self.model_name.lower() else ""
        vector = next(iter(self._load().embed([prefix + text], batch_size=1)))
        return _normalize(np.array(vector, dtype=np.float32))
