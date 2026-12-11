"""The catalog of LLM models the backend can use.

The list is not edited by hand. ``app/providers/discovery.py`` asks each
provider for the models it serves, filters them by rule and replaces that
provider's part of the catalog about once a day. ``BUILT_IN`` below is only
what the API starts with, and what a provider keeps when its list call fails.
The frontend reads the result through GET /providers.

The default model and the fallback chain are chosen by rule as well (see
``default_model_id`` and ``fallback_chain``); DEFAULT_MODEL and FALLBACK_MODELS
override them only while they name models that still exist.

BUILT_IN was last checked on 2026-12-11 against each provider's live list.
"""

import logging

from pydantic import BaseModel


class ModelInfo(BaseModel):
    id: str  # API model id, also the catalog key the frontend sends back
    provider: str  # "google" | "groq" | "anthropic"
    label: str  # human-facing name for the picker
    byok_only: bool = False  # requires a user-supplied key (no server key)
    recommended: bool = False  # strong enough to surface prominently
    notes: str | None = None


# Order here is the order the frontend shows them in.
BUILT_IN: list[ModelInfo] = [
    # Groq: server-keyed, very low latency.
    ModelInfo(
        id="openai/gpt-oss-120b",
        provider="groq",
        label="GPT-OSS 120B (Groq)",
        recommended=True,
        notes="Default. Strong open reasoning model, very fast on Groq.",
    ),
    ModelInfo(
        id="openai/gpt-oss-20b",
        provider="groq",
        label="GPT-OSS 20B (Groq)",
        notes="Lighter and faster, good for simple questions.",
    ),
    ModelInfo(
        id="qwen/qwen3.8-27b",
        provider="groq",
        label="Qwen3.8 27B (Groq)",
        notes="Reasoning model, strong at code and SQL. A Groq preview model.",
    ),
    # Google AI Studio: server-keyed, all on the free tier. The Lite models
    # have the highest free limits, so they carry the fallback chain.
    ModelInfo(
        id="gemini-3.6-flash",
        provider="google",
        label="Gemini 3.6 Flash",
        recommended=True,
        notes="Stable Flash: thinks before it answers, still about a second.",
    ),
    ModelInfo(
        id="gemini-3.8-flash",
        provider="google",
        label="Gemini 3.8 Flash",
        notes="Newest Flash. Often busy on the free tier.",
    ),
    ModelInfo(
        id="gemini-3.5-flash-lite",
        provider="google",
        label="Gemini 3.5 Flash Lite",
        recommended=True,
        notes="Newest Flash Lite: the fastest Gemini here, with high free limits.",
    ),
    ModelInfo(
        id="gemini-3.1-flash-lite",
        provider="google",
        label="Gemini 3.1 Flash Lite",
        notes="First fallback; scored 70/70 on the accuracy eval. Served to May 2027.",
    ),
    # Anthropic: bring your own key only in this project.
    ModelInfo(
        id="claude-sonnet-5-5",
        provider="anthropic",
        label="Claude Sonnet 5.5",
        byok_only=True,
        recommended=True,
        notes="Best mix of speed and quality. Schema is prompt-cached. BYO key.",
    ),
    ModelInfo(
        id="claude-haiku-5-5",
        provider="anthropic",
        label="Claude Haiku 5.5",
        byok_only=True,
        notes="Fastest and cheapest Claude. BYO key.",
    ),
    ModelInfo(
        id="claude-opus-5-5",
        provider="anthropic",
        label="Claude Opus 5.5",
        byok_only=True,
        notes="More capable and slower than Sonnet; rarely needed for SQL. BYO key.",
    ),
    ModelInfo(
        id="claude-fable-5-2",
        provider="anthropic",
        label="Claude Fable 5.2",
        byok_only=True,
        notes="Anthropic's most capable and most expensive model. BYO key.",
    ),
]

PROVIDER_ORDER = ["groq", "google", "anthropic"]

logger = logging.getLogger("natural_queries")

_models: list[ModelInfo] = list(BUILT_IN)
_by_id: dict[str, ModelInfo] = {m.id: m for m in _models}


def get_model(model_id: str) -> ModelInfo | None:
    return _by_id.get(model_id)


def list_models() -> list[ModelInfo]:
    return _models


def replace_provider(provider: str, models: list[ModelInfo]) -> None:
    """Swap one provider's models for a freshly discovered list, and log the change."""
    global _models, _by_id
    before = {m.id for m in _models if m.provider == provider}
    after = {m.id for m in models}
    if before != after:
        logger.warning(
            "model list changed",
            extra={
                "provider": provider,
                "added": sorted(after - before),
                "removed": sorted(before - after),
            },
        )
    kept = [m for m in _models if m.provider != provider] + list(models)
    kept.sort(key=lambda m: PROVIDER_ORDER.index(m.provider))  # stable within a provider
    _models = kept
    _by_id = {m.id: m for m in kept}


def reset() -> None:
    """Back to the built-in list (tests)."""
    global _models, _by_id
    _models = list(BUILT_IN)
    _by_id = {m.id: m for m in _models}


def _server_keyed() -> list[ModelInfo]:
    return [m for m in _models if not m.byok_only]


def default_model_id(configured: str = "") -> str:
    """The model used when a request names none, or names one that is gone.

    DEFAULT_MODEL wins while it names a server-keyed model in the catalog.
    Otherwise the rule is the cheapest fast current model: the first recommended
    model in catalog order, which is the lead model of the fastest provider that
    is served on a free tier (Groq, then Google).
    """
    chosen = get_model(configured) if configured else None
    if chosen is not None and not chosen.byok_only:
        return chosen.id
    candidates = _server_keyed()
    for model in candidates:
        if model.recommended:
            return model.id
    return candidates[0].id if candidates else configured


def fallback_chain(configured: list[str], default: str) -> list[str]:
    """Models tried, in order, after the chosen one errors.

    FALLBACK_MODELS is used as far as its ids still exist. With none left the
    rule is: the default, then one model from every other provider before a
    second from the same one, so a provider outage or an exhausted quota moves
    to a different provider first. Flash Lite models lead Google's share
    because their free limits are the highest.
    """
    known = [m for m in configured if (info := get_model(m)) and not info.byok_only]
    if known:
        return known
    by_provider: dict[str, list[str]] = {}
    for model in sorted(_server_keyed(), key=lambda m: "lite" not in m.id):
        by_provider.setdefault(model.provider, []).append(model.id)
    home = get_model(default).provider if get_model(default) else ""
    order = [p for p in by_provider if p != home] + ([home] if home in by_provider else [])
    chain = [default]
    for depth in range(2):
        for provider in order:
            ids = [m for m in by_provider[provider] if m != default]
            if depth < len(ids):
                chain.append(ids[depth])
    return chain
