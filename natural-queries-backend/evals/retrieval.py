"""Score the schema retrievers on the eval's questions, without calling a model.

    uv run python -m evals.retrieval                   # embeddings in memory
    uv run python -m evals.retrieval --database "$URL" # embeddings in pgvector
    uv run python -m evals.retrieval --out evals/results/retrieval.json

A question's gold tables are the schema tables its reference SQL reads (parsed
with sqlglot). For each retriever and question this records whether every gold
table made it into the prompt (``covered``), and how many tables and characters
of schema the prompt carried. A retriever that falls back to the whole schema
covers everything at full size, which is the honest price of the fallback.

``top_k`` for the vector and hybrid retrievers is chosen on the dev split only
(highest coverage, then smallest prompt); the holdout split is reported at that
choice and never used to pick it.
"""

import argparse
import json
import statistics
import time
from datetime import UTC, datetime
from pathlib import Path

import sqlglot
from sqlglot import exp

from app.retrieval import HybridRetriever, KeywordRetriever, SchemaIndex, VectorRetriever
from app.retrieval.embedding import FastEmbedEmbedder
from app.retrieval.store import MemoryStore, PgVectorStore
from app.retrieval.whole import WholeSchemaRetriever
from app.schema import get_schema, render_schema
from evals.run import SPLITS, _git_commit, load_questions

HERE = Path(__file__).parent
K_CHOICES = (1, 2, 3, 4, 5)


def gold_tables(sql: str, table_names: set[str]) -> set[str]:
    """Schema tables a query reads. CTE names and aliases are not tables."""
    lookup = {name.lower(): name for name in table_names}
    tree = sqlglot.parse_one(sql, read="duckdb")
    found = {lookup[t.name.lower()] for t in tree.find_all(exp.Table) if t.name.lower() in lookup}
    return found


def score(retriever, questions: list[dict], all_tables: list[str]) -> list[dict]:
    full_chars = len(render_schema(None))
    records = []
    for q in questions:
        started = time.perf_counter()
        selected = retriever.select(q["question"])
        ms = (time.perf_counter() - started) * 1000
        chosen = set(all_tables) if selected is None else set(selected)
        missing = sorted(q["gold"] - chosen)
        records.append(
            {
                "id": q["id"],
                "split": q["split"],
                "category": q["category"],
                "gold": sorted(q["gold"]),
                "selected": None if selected is None else sorted(selected),
                "fallback": selected is None,
                "covered": not missing,
                "missing": missing,
                "tables": len(chosen),
                "schema_chars": full_chars if selected is None else len(render_schema(selected)),
                "ms": round(ms, 2),
            }
        )
    return records


def summarize(records: list[dict]) -> dict:
    def tally(rows: list[dict]) -> dict:
        if not rows:
            return {}
        return {
            "questions": len(rows),
            "covered": sum(r["covered"] for r in rows),
            "mean_tables": round(statistics.mean(r["tables"] for r in rows), 2),
            "mean_schema_chars": round(statistics.mean(r["schema_chars"] for r in rows)),
            "fallbacks": sum(r["fallback"] for r in rows),
        }

    out = {"all": tally(records)}
    for split in SPLITS:
        out[split] = tally([r for r in records if r["split"] == split])
    out["median_ms"] = round(statistics.median(r["ms"] for r in records), 2)
    return out


def pick_k(make, questions: list[dict], all_tables: list[str]) -> tuple[int, dict]:
    """Best k on dev: most questions covered, then the smallest prompt."""
    dev = [q for q in questions if q["split"] == "dev"]
    sweep = {}
    for k in K_CHOICES:
        s = summarize(score(make(k), dev, all_tables))["dev"]
        sweep[k] = s
    best = max(K_CHOICES, key=lambda k: (sweep[k]["covered"], -sweep[k]["mean_schema_chars"]))
    return best, sweep


def ranking_recall(rank, questions: list[dict]) -> dict[int, int]:
    """Questions whose gold tables all sit in the top k of a ranking, before
    any foreign-key neighbours are added. This is the ranking on its own."""
    out = {}
    rankings = {q["id"]: [name for name, _ in rank(q["question"])] for q in questions}
    for k in K_CHOICES:
        out[k] = sum(q["gold"] <= set(rankings[q["id"]][:k]) for q in questions)
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--database", help="Postgres URL with pgvector (default: in memory)")
    parser.add_argument("--model", default="BAAI/bge-small-en-v1.5")
    parser.add_argument("--out", type=Path, help="write the full results as JSON")
    args = parser.parse_args()

    schema = get_schema()
    all_tables = [t.name for t in schema.tables]
    questions = load_questions()
    for q in questions:
        q["gold"] = gold_tables(q["sql"], set(all_tables))

    store = PgVectorStore(args.database) if args.database else MemoryStore()
    index = SchemaIndex(FastEmbedEmbedder(args.model), store)
    index.ensure_synced()

    vector_k, vector_sweep = pick_k(
        lambda k: VectorRetriever(index, top_k=k), questions, all_tables
    )
    hybrid_k, hybrid_sweep = pick_k(
        lambda k: HybridRetriever(index, top_k=k), questions, all_tables
    )

    retrievers = {
        "whole": WholeSchemaRetriever(),
        "keyword": KeywordRetriever(),
        "vector": VectorRetriever(index, top_k=vector_k),
        "hybrid": HybridRetriever(index, top_k=hybrid_k),
    }
    results = {}
    for mode, retriever in retrievers.items():
        records = score(retriever, questions, all_tables)
        results[mode] = {"summary": summarize(records), "questions": records}
        s = results[mode]["summary"]
        print(
            f"{mode:8} covered {s['all']['covered']}/{s['all']['questions']}"
            f" (dev {s['dev']['covered']}/{s['dev']['questions']},"
            f" holdout {s['holdout']['covered']}/{s['holdout']['questions']})"
            f"  tables {s['all']['mean_tables']}  chars {s['all']['mean_schema_chars']}"
            f"  fallbacks {s['all']['fallbacks']}  median {s['median_ms']} ms"
        )
    print(f"top_k chosen on dev: vector {vector_k}, hybrid {hybrid_k}")
    n_tables = len(all_tables)
    raw = {
        "keyword": ranking_recall(KeywordRetriever().rank, questions),
        "vector": ranking_recall(lambda q: index.rank(q, n_tables), questions),
    }
    for mode, by_k in raw.items():
        cells = ", ".join(f"k={k}: {v}/{len(questions)}" for k, v in by_k.items())
        print(f"{mode} ranking alone, all gold tables in top k: {cells}")

    if args.out:
        payload = {
            "run_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "commit": _git_commit(),
            "embedding_model": args.model,
            "store": "pgvector" if args.database else "memory",
            "schema_tables": len(all_tables),
            "top_k": {"vector": vector_k, "hybrid": hybrid_k},
            "k_sweep_dev": {"vector": vector_sweep, "hybrid": hybrid_sweep},
            "ranking_recall": raw,
            "results": results,
        }
        args.out.write_text(json.dumps(payload, indent=2) + "\n")
        print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
