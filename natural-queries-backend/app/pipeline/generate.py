"""The agentic generate -> validate -> repair loop.

Retrieve the relevant schema, ask the model for a JSON answer (SQL plus
explanation), validate the SQL, and on failure feed the exact error back and let
the model try again, bounded by ``max_attempts``. Only SQL that passes
validation is returned.
"""

from collections.abc import AsyncIterator
from time import perf_counter

from app.cache import LRUCache
from app.jsonutil import JsonParseError, extract_json_object
from app.metrics import CACHE_LOOKUPS, REPAIR_ITERATIONS, SQL_VALIDATION_FAILURES
from app.pipeline.models import Explanation, GenerationOutput
from app.pipeline.prompts import build_system_prompt, repair_prompt
from app.pipeline.validate import validate_sql
from app.providers import Message
from app.providers import generate as provider_generate
from app.retrieval import Retriever, WholeSchemaRetriever
from app.schema import get_schema, render_schema
from app.tracing import tracer


class ParseError(ValueError):
    """The model's reply was not the JSON object we asked for."""


class GenerationFailedError(RuntimeError):
    """No attempt produced valid SQL within the retry budget."""

    def __init__(self, last_error: str):
        self.last_error = last_error
        super().__init__(f"could not generate valid SQL: {last_error}")


def _parse_candidate(text: str) -> tuple[str, Explanation]:
    try:
        data = extract_json_object(text)
    except JsonParseError as exc:
        raise ParseError(str(exc)) from exc

    sql = data.get("sql")
    if not isinstance(sql, str) or not sql.strip():
        raise ParseError("the JSON had no 'sql' string")

    # Explanation fields are best-effort: a missing or malformed part is
    # dropped rather than failing a generation whose SQL is good.
    return sql.strip(), _lenient_explanation(data)


def _strings(value: object) -> list[str]:
    return [item for item in value if isinstance(item, str)] if isinstance(value, list) else []


def _lenient_explanation(data: dict) -> Explanation:
    raw = data.get("sqlBreakdown")
    breakdown = [
        {"part": item["part"], "explanation": item["explanation"]}
        for item in (raw if isinstance(raw, list) else [])
        if isinstance(item, dict)
        and isinstance(item.get("part"), str)
        and isinstance(item.get("explanation"), str)
    ]
    return Explanation(
        reasoning=_strings(data.get("reasoning")),
        sqlBreakdown=breakdown,
        concepts=_strings(data.get("concepts")),
    )


_RESULT_CACHE: LRUCache[GenerationOutput] = LRUCache(256)


def _cache_key(question: str, model: str | None, mode: str = "whole") -> str:
    # Normalize whitespace and case so trivially different phrasings of the same
    # question share a cache entry. The retrieval mode is part of the key: a
    # different schema in the prompt can give different SQL.
    return f"{model or 'default'}\n{mode}\n{' '.join(question.split()).lower()}"


def _elapsed_ms(started: float) -> float:
    return (perf_counter() - started) * 1000


async def generate_sql_events(
    question: str,
    *,
    model: str | None = None,
    api_key: str | None = None,
    max_attempts: int = 3,
    max_tokens: int = 2048,
    use_cache: bool = False,
    retriever: Retriever | None = None,
) -> AsyncIterator[dict[str, object]]:
    started = perf_counter()
    retriever = retriever or WholeSchemaRetriever()
    key = _cache_key(question, model, getattr(retriever, "mode", "whole"))
    if use_cache:
        cached = _RESULT_CACHE.get(key)
        CACHE_LOOKUPS.labels("hit" if cached is not None else "miss").inc()
        if cached is not None:
            yield {"type": "cached"}
            output = cached.model_copy(update={"cached": True})
            yield {"type": "result", "output": output.model_dump()}
            return

    retrieval_started = perf_counter()
    with tracer.start_as_current_span("pipeline.retrieval"):
        selected = retriever.select(question)
        schema_text = render_schema(selected)
        system = build_system_prompt(schema_text)
        table_count = len(get_schema().tables) if selected is None else len(selected)
    timings = {"retrieval": _elapsed_ms(retrieval_started), "llm": 0.0, "validate": 0.0}
    yield {
        "type": "retrieval",
        "mode": getattr(retriever, "mode", "whole"),
        "tables": table_count,
        "ms": timings["retrieval"],
    }

    messages = [Message(role="user", content=question)]
    last_error = "no attempts were made"

    for attempt in range(1, max_attempts + 1):
        yield {"type": "draft_started", "attempt": attempt}
        draft_started = perf_counter()
        with tracer.start_as_current_span("pipeline.generate", attributes={"attempt": attempt}):
            result = await provider_generate(
                system, messages, model=model, api_key=api_key, max_tokens=max_tokens
            )
        draft_ms = _elapsed_ms(draft_started)
        timings["llm"] += draft_ms
        yield {
            "type": "draft",
            "attempt": attempt,
            "model": result.model,
            "provider": result.provider,
            "ms": draft_ms,
        }

        validate_started = perf_counter()
        with tracer.start_as_current_span("pipeline.validate", attributes={"attempt": attempt}):
            try:
                sql, explanation = _parse_candidate(result.text)
            except ParseError as exc:
                SQL_VALIDATION_FAILURES.labels("parse").inc()
                failed_check = "json"
                last_error = str(exc)
                feedback = f"Your reply was not valid JSON: {exc}"
            else:
                validation = validate_sql(sql)
                failed_check = validation.check
                if validation.ok:
                    REPAIR_ITERATIONS.labels("success").observe(attempt - 1)
                else:
                    SQL_VALIDATION_FAILURES.labels("validate").inc()
                    last_error = validation.error or "unknown validation error"
                    feedback = last_error
        timings["validate"] += _elapsed_ms(validate_started)

        for check in ("json", "parse", "read_only", "bind"):
            ok = check != failed_check
            yield {
                "type": "check",
                "attempt": attempt,
                "name": check,
                "ok": ok,
                "error": None if ok else last_error,
            }
            if not ok:
                break

        if failed_check is None:
            timings["total"] = _elapsed_ms(started)
            output = GenerationOutput(
                sql=sql,
                explanation=explanation,
                model=result.model,
                provider=result.provider,
                attempts=attempt,
                timings_ms=timings,
            )
            if use_cache:
                _RESULT_CACHE.put(key, output)
            yield {"type": "result", "output": output.model_dump()}
            return

        # Feed the exact error back so the next attempt can fix it.
        with tracer.start_as_current_span("pipeline.repair", attributes={"attempt": attempt}):
            messages.append(Message(role="assistant", content=result.text))
            messages.append(Message(role="user", content=repair_prompt(feedback)))
        if attempt < max_attempts:
            yield {"type": "repair", "attempt": attempt, "error": feedback}

    REPAIR_ITERATIONS.labels("failed").observe(max_attempts)
    raise GenerationFailedError(last_error)


async def generate_sql(
    question: str,
    *,
    model: str | None = None,
    api_key: str | None = None,
    max_attempts: int = 3,
    max_tokens: int = 2048,
    use_cache: bool = False,
    retriever: Retriever | None = None,
) -> GenerationOutput:
    async for event in generate_sql_events(
        question,
        model=model,
        api_key=api_key,
        max_attempts=max_attempts,
        max_tokens=max_tokens,
        use_cache=use_cache,
        retriever=retriever,
    ):
        if event["type"] == "result":
            return GenerationOutput.model_validate(event["output"])
    raise GenerationFailedError("no attempts were made")
