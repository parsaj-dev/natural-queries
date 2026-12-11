"""The catalog of LLM models the backend can use.

This is the single place to add, remove, or correct a model. The frontend reads
it through GET /providers to build its model picker. Model ids are the exact
strings each provider's API expects; if a provider renames a model, edit it here
only.

Checked on 2026-12-11 against each provider's model and deprecation pages and,
for Groq and Google, against their live model list and a real request:
- Default when the user picks nothing: GPT-OSS 120B on Groq. A production model
  on the free tier, about half a second a query, and the one the accuracy eval
  has always run on.
- Groq retired Llama 3.3 70B (2026-08-16) and Qwen3 32B (2026-07-17). Qwen3.8
  27B is its current Qwen and a preview model, so Groq may pull it at short
  notice.
- Google retired Gemini 2.5 Flash (2026-12-01), never served "gemini-3-flash"
  under that id, and routes "gemini-3.5-flash" to 3.6 Flash. Gemini 4 Hydrogen
  is free but unlabelled as stable and answered 503 when checked, so it is left
  out.
- Claude is bring-your-own-key: the four current models, Sonnet 5.5 first as
  the one Anthropic calls its best mix of speed and intelligence.
"""

from pydantic import BaseModel


class ModelInfo(BaseModel):
    id: str  # API model id, also the catalog key the frontend sends back
    provider: str  # "google" | "groq" | "anthropic"
    label: str  # human-facing name for the picker
    byok_only: bool = False  # requires a user-supplied key (no server key)
    recommended: bool = False  # strong enough to surface prominently
    notes: str | None = None


# Order here is the order the frontend shows them in.
MODELS: list[ModelInfo] = [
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

_BY_ID = {m.id: m for m in MODELS}


def get_model(model_id: str) -> ModelInfo | None:
    return _BY_ID.get(model_id)


def list_models() -> list[ModelInfo]:
    return MODELS
