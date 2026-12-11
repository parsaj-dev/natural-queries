"""A lightweight keyword retriever.

Scores each table by how many question words appear in its name, description, or
column names/descriptions, keeps the best few, then pulls in any tables those
connect to by foreign key so joins still work. Returns ``None`` (meaning "use the
whole schema") when nothing matches, so a vague question never ends up with an
empty prompt.

This is intentionally simple. ``evals/retrieval.py`` measures it against the
whole schema and the embedding retrievers in ``vector.py``.
"""

import re
from functools import lru_cache

from app.retrieval.documents import fk_neighbors
from app.schema import get_schema

# Common words that carry no schema signal.
_STOPWORDS = {
    "the",
    "a",
    "an",
    "of",
    "in",
    "on",
    "for",
    "to",
    "and",
    "or",
    "by",
    "with",
    "show",
    "me",
    "list",
    "find",
    "get",
    "give",
    "all",
    "how",
    "many",
    "much",
    "what",
    "which",
    "where",
    "is",
    "are",
    "was",
    "were",
    "count",
    "number",
    "each",
    "per",
    "from",
    "that",
    "have",
    "has",
    "do",
    "does",
    "their",
}

_TOKEN_RE = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|[0-9]+")


def _tokenize(text: str) -> set[str]:
    """Split into lowercase word tokens, breaking CamelCase and snake_case."""
    return {t.lower() for t in _TOKEN_RE.findall(text)}


@lru_cache
def _table_tokens() -> dict[str, set[str]]:
    """Bag of tokens describing each table (name, description, columns)."""
    schema = get_schema()
    index: dict[str, set[str]] = {}
    for table in schema.tables:
        tokens = _tokenize(table.name)
        if table.description:
            tokens |= _tokenize(table.description)
        for col in table.columns:
            tokens |= _tokenize(col.name)
            if col.description:
                tokens |= _tokenize(col.description)
        index[table.name] = tokens - _STOPWORDS
    return index


class KeywordRetriever:
    mode = "keyword"

    def __init__(self, *, top_k: int = 6):
        self.top_k = top_k

    def rank(self, question: str) -> list[tuple[str, int]]:
        """Tables with at least one shared word, most overlap first."""
        question_tokens = _tokenize(question) - _STOPWORDS
        if not question_tokens:
            return []
        index = _table_tokens()
        scored = [(name, len(question_tokens & tokens)) for name, tokens in index.items()]
        hits = [(name, score) for name, score in scored if score > 0]
        hits.sort(key=lambda item: item[1], reverse=True)
        return hits

    def select(self, question: str) -> list[str] | None:
        hits = self.rank(question)
        if not hits:
            return None
        selected = {name for name, _ in hits[: self.top_k]}
        selected |= fk_neighbors(get_schema(), selected)
        return sorted(selected)
