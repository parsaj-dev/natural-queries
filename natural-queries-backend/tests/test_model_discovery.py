"""The rules that turn a provider's live model list into the catalog."""

import asyncio

import pytest

from app.config import Settings
from app.providers import catalog, discovery, router
from app.providers.base import Provider


@pytest.fixture(autouse=True)
def _built_in_catalog():
    catalog.reset()
    yield
    catalog.reset()


def groq(model_id, context=131072, output=65536, active=True):
    return {
        "id": model_id,
        "active": active,
        "context_window": context,
        "max_completion_tokens": output,
    }


def gemini(model_id, methods=("generateContent",), description=""):
    return {
        "name": f"models/{model_id}",
        "displayName": model_id.replace("-", " ").title(),
        "supportedGenerationMethods": list(methods),
        "description": description,
    }


def ids(models):
    return [m.id for m in models]


def test_groq_keeps_chat_models_newest_version_largest_first():
    raw = [
        groq("whisper-large-v3", 448, 448),
        groq("meta-llama/llama-prompt-guard-2-86m", 512, 512),
        groq("openai/gpt-oss-safeguard-20b"),
        groq("allam-2-7b", 4096, 4096),
        groq("openai/gpt-oss-20b"),
        groq("openai/gpt-oss-120b"),
        groq("qwen/qwen3.6-27b"),
        groq("qwen/qwen3.8-27b", output=16384),
        groq("llama-3.3-70b-versatile", active=False),
    ]
    models = discovery.groq_models(raw)
    assert ids(models) == ["openai/gpt-oss-120b", "qwen/qwen3.8-27b", "openai/gpt-oss-20b"]
    assert models[0].recommended and not models[1].recommended
    assert models[0].label == "GPT-OSS 120B (Groq)"
    assert not any(m.byok_only for m in models)


def test_google_keeps_the_two_newest_stable_flash_and_flash_lite():
    raw = [
        gemini("gemini-2.5-flash"),
        gemini("gemini-3.6-flash"),
        gemini("gemini-3.8-flash"),
        gemini("gemini-3.10-flash", description="Deprecated, use something else."),
        gemini("gemini-3.1-flash-lite"),
        gemini("gemini-3.5-flash-lite"),
        gemini("gemini-2.5-flash-lite"),
        gemini("gemini-3.1-flash-lite-preview"),
        gemini("gemini-3.1-pro-preview"),
        gemini("gemini-2.5-pro"),
        gemini("gemini-flash-latest"),
        gemini("gemini-3.8-flash-tts"),
        gemini("gemini-3.1-flash-image"),
        gemini("gemini-4-hydrogen"),
        gemini("gemini-3.9-flash", methods=("embedContent",)),
    ]
    models = discovery.google_models(raw)
    assert ids(models) == [
        "gemini-3.8-flash",
        "gemini-3.6-flash",
        "gemini-3.5-flash-lite",
        "gemini-3.1-flash-lite",
    ]
    assert [m.recommended for m in models] == [True, False, True, False]


def test_anthropic_keeps_the_newest_of_each_family():
    raw = [
        {"id": "claude-sonnet-4-6", "display_name": "Claude Sonnet 4.6"},
        {"id": "claude-sonnet-5", "display_name": "Claude Sonnet 5"},
        {"id": "claude-sonnet-5-5", "display_name": "Claude Sonnet 5.5"},
        {"id": "claude-haiku-4-5-20251001", "display_name": "Claude Haiku 4.5"},
        {"id": "claude-haiku-5-5", "display_name": "Claude Haiku 5.5"},
        {"id": "claude-opus-5-5", "display_name": "Claude Opus 5.5"},
        {"id": "claude-fable-5-2", "display_name": "Claude Fable 5.2"},
        {"id": "claude-mythos-5-2", "display_name": "Claude Mythos 5.2"},
    ]
    models = discovery.anthropic_models(raw)
    assert ids(models) == [
        "claude-sonnet-5-5",
        "claude-haiku-5-5",
        "claude-opus-5-5",
        "claude-fable-5-2",
    ]
    assert all(m.byok_only for m in models)
    assert models[0].recommended and models[0].label == "Claude Sonnet 5.5"


def _refresh(monkeypatch, fetchers, **keys):
    settings = Settings(_env_file=None, **keys)
    monkeypatch.setattr(discovery, "get_settings", lambda: settings)
    monkeypatch.setattr(
        discovery,
        "SOURCES",
        {name: (fetchers[name], discovery.SOURCES[name][1]) for name in fetchers},
    )
    asyncio.run(discovery.refresh())


def test_refresh_replaces_a_provider_and_logs_the_change(monkeypatch):
    async def fetch(key):
        return [groq("openai/gpt-oss-200b"), groq("openai/gpt-oss-20b")]

    logged = []
    monkeypatch.setattr(
        catalog.logger, "warning", lambda message, extra=None: logged.append((message, extra))
    )
    _refresh(monkeypatch, {"groq": fetch}, groq_api_key="k")

    assert ids(m for m in catalog.list_models() if m.provider == "groq") == [
        "openai/gpt-oss-200b",
        "openai/gpt-oss-20b",
    ]
    # Other providers are untouched, and Groq still leads the picker.
    assert catalog.get_model("claude-sonnet-5-5") is not None
    assert catalog.list_models()[0].provider == "groq"
    message, extra = logged[0]
    assert message == "model list changed"
    assert extra["added"] == ["openai/gpt-oss-200b"]
    assert "openai/gpt-oss-120b" in extra["removed"]
    # The default follows the list: the retired id is no longer chosen.
    assert catalog.default_model_id("openai/gpt-oss-120b") == "openai/gpt-oss-200b"


def test_refresh_keeps_the_built_in_list_when_a_provider_call_fails(monkeypatch):
    async def broken(key):
        raise RuntimeError("503 from provider")

    async def nothing_usable(key):
        return [gemini("gemini-9-pro-preview")]

    before = ids(catalog.list_models())
    _refresh(
        monkeypatch,
        {"groq": broken, "google": nothing_usable},
        groq_api_key="k",
        google_api_key="k",
    )
    assert ids(catalog.list_models()) == before


def test_refresh_skips_a_provider_with_no_server_key(monkeypatch):
    async def must_not_run(key):
        raise AssertionError("called without a key")

    before = ids(catalog.list_models())
    _refresh(monkeypatch, {"anthropic": must_not_run})
    assert ids(catalog.list_models()) == before


def test_default_is_chosen_by_rule_and_an_override_must_still_exist():
    assert catalog.default_model_id() == "openai/gpt-oss-120b"
    assert catalog.default_model_id("gemini-3.5-flash-lite") == "gemini-3.5-flash-lite"
    assert catalog.default_model_id("llama-3.3-70b-versatile") == "openai/gpt-oss-120b"
    # A bring-your-own-key model cannot be the default: the server has no key.
    assert catalog.default_model_id("claude-sonnet-5-5") == "openai/gpt-oss-120b"


def test_fallback_chain_changes_provider_first_and_drops_dead_ids():
    chain = catalog.fallback_chain([], "openai/gpt-oss-120b")
    assert chain[0] == "openai/gpt-oss-120b"
    assert catalog.get_model(chain[1]).provider == "google"
    assert "lite" in chain[1]
    assert all(not catalog.get_model(m).byok_only for m in chain)
    assert len(chain) == len(set(chain))
    assert catalog.fallback_chain(
        ["llama-3.3-70b-versatile", "gemini-3.1-flash-lite"], "openai/gpt-oss-120b"
    ) == ["gemini-3.1-flash-lite"]


def test_a_model_that_no_longer_exists_falls_back_to_the_default(monkeypatch):
    seen = {}

    class Fake(Provider):
        name = "groq"

        async def generate(self, request, *, api_key):
            seen.update(model=request.model, key=api_key)
            return "ok"

    monkeypatch.setitem(router._PROVIDERS, "groq", Fake())
    settings = Settings(_env_file=None, groq_api_key="server-groq")
    monkeypatch.setattr(router, "get_settings", lambda: settings)

    result = asyncio.run(
        router.generate("s", [], model="llama-3.3-70b-versatile", api_key="users-own-key")
    )
    assert result.model == "openai/gpt-oss-120b"
    # The visitor's key was for the model they named, not for its stand-in.
    assert seen == {"model": "openai/gpt-oss-120b", "key": "server-groq"}
