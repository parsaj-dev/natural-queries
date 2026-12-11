"""Keep the model catalog current from the providers' own model lists.

Each provider is asked what it serves; a rule per provider turns that into the
short list the picker shows. No model id is written here: when a provider
ships a newer model or retires one, the next refresh picks it up.

The rules:
- Groq: active text chat models with room for the schema prompt, the newest
  version of each family and at most its two largest sizes.
- Google: stable Gemini Flash and Flash Lite (the tiers with a free quota),
  the two newest versions of each. Previews, Pro, image, audio and "latest"
  aliases never match.
- Anthropic: the newest model of each family (Sonnet, Haiku, Opus and so on).
  Its list needs a key and Claude is bring-your-own-key here, so this runs
  only when the server has ANTHROPIC_API_KEY; otherwise the built-in list
  stands.

A provider whose call fails, or whose list filters down to nothing, keeps the
models it had.
"""

import asyncio
import logging
import re
from collections.abc import Callable

from app.config import get_settings
from app.providers import catalog
from app.providers.base import get_client
from app.providers.catalog import ModelInfo

logger = logging.getLogger("natural_queries")

# The schema prompt is a few thousand tokens and the reply up to 2048.
MIN_CONTEXT = 32_768
MIN_OUTPUT = 2_048
GROQ_LIMIT = 4

_NOT_CHAT = re.compile(r"whisper|tts|orpheus|guard|embed|compound|preview|deprecat", re.I)
_SIZE = re.compile(r"(\d+(?:\.\d+)?)b\b", re.I)
_NUMBER = re.compile(r"\d+(?:\.\d+)?")
_UPPER = {"gpt", "oss", "ai"}


def _groq_label(model_id: str) -> str:
    """openai/gpt-oss-120b -> GPT-OSS 120B (Groq)."""
    label = ""
    previous_acronym = False
    for word in model_id.split("/")[-1].split("-"):
        acronym = word.lower() in _UPPER
        if acronym or _SIZE.fullmatch(word):
            word = word.upper()
        else:
            word = word[:1].upper() + word[1:]
        label += ("-" if acronym and previous_acronym else " ") + word
        previous_acronym = acronym
    return label.strip() + " (Groq)"


def groq_models(raw: list[dict]) -> list[ModelInfo]:
    families: dict[str, list[tuple[float, float, str]]] = {}
    for item in raw:
        model_id = item.get("id", "")
        if (
            not model_id
            or item.get("active") is False
            or _NOT_CHAT.search(model_id)
            or (item.get("context_window") or 0) < MIN_CONTEXT
            or (item.get("max_completion_tokens") or 0) < MIN_OUTPUT
        ):
            continue
        name = model_id.split("/")[-1]
        size_match = _SIZE.search(name)
        size = float(size_match.group(1)) if size_match else 0.0
        rest = _SIZE.sub("", name)
        version_match = _NUMBER.search(rest)
        version = float(version_match.group(0)) if version_match else 0.0
        family = re.sub(r"-+", "-", _NUMBER.sub("", rest)).strip("-.")
        families.setdefault(family, []).append((version, size, model_id))

    picked: list[tuple[float, str]] = []
    for members in families.values():
        newest = max(version for version, _, _ in members)
        sizes = sorted((m for m in members if m[0] == newest), key=lambda m: -m[1])
        picked += [(size, model_id) for _, size, model_id in sizes[:2]]
    picked.sort(key=lambda m: (-m[0], m[1]))

    return [
        ModelInfo(
            id=model_id,
            provider="groq",
            label=_groq_label(model_id),
            recommended=index == 0,
            notes="Largest open model Groq serves, very fast." if index == 0 else None,
        )
        for index, (_, model_id) in enumerate(picked[:GROQ_LIMIT])
    ]


_GEMINI = re.compile(r"gemini-(\d+(?:\.\d+)?)-(flash-lite|flash)")
_TIER_NOTE = {
    "flash": "Gemini Flash: thinks before it answers.",
    "flash-lite": "Gemini Flash Lite: fastest, with the highest free limits.",
}


def google_models(raw: list[dict]) -> list[ModelInfo]:
    tiers: dict[str, list[tuple[float, str, str]]] = {"flash": [], "flash-lite": []}
    for item in raw:
        model_id = item.get("name", "").removeprefix("models/")
        match = _GEMINI.fullmatch(model_id)
        if (
            not match
            or "generateContent" not in (item.get("supportedGenerationMethods") or [])
            or "deprecat" in (item.get("description") or "").lower()
        ):
            continue
        label = item.get("displayName") or model_id
        tiers[match.group(2)].append((float(match.group(1)), model_id, label))

    models = []
    for tier, members in tiers.items():
        members.sort(reverse=True)
        for index, (_, model_id, label) in enumerate(members[:2]):
            models.append(
                ModelInfo(
                    id=model_id,
                    provider="google",
                    label=label,
                    recommended=index == 0,
                    notes=_TIER_NOTE[tier] if index == 0 else "The version before.",
                )
            )
    return models


_CLAUDE = re.compile(r"claude-([a-z]+)-(\d+)(?:-(\d{1,2}))?(-\d{8})?")
# Families that are not generally available.
_CLAUDE_SKIP = {"mythos"}
_CLAUDE_ORDER = ["sonnet", "haiku", "opus"]


def anthropic_models(raw: list[dict]) -> list[ModelInfo]:
    newest: dict[str, tuple[tuple[int, int, int], str, str]] = {}
    for item in raw:
        model_id = item.get("id", "")
        match = _CLAUDE.fullmatch(model_id)
        if not match or match.group(1) in _CLAUDE_SKIP:
            continue
        family, major, minor, dated = match.groups()
        # Same version: prefer the plain alias over a dated snapshot.
        rank = (int(major), int(minor or 0), 0 if dated else 1)
        if family not in newest or rank > newest[family][0]:
            newest[family] = (rank, model_id, item.get("display_name") or model_id)

    def order(family: str) -> tuple[int, str]:
        return (_CLAUDE_ORDER.index(family) if family in _CLAUDE_ORDER else 99, family)

    return [
        ModelInfo(
            id=newest[family][1],
            provider="anthropic",
            label=newest[family][2],
            byok_only=True,
            recommended=family == "sonnet",
            notes="Bring your own key.",
        )
        for family in sorted(newest, key=order)
    ]


async def _get(url: str, headers: dict) -> dict:
    resp = await get_client().get(url, headers=headers, timeout=20)
    resp.raise_for_status()
    return resp.json()


async def _groq(key: str) -> list[dict]:
    data = await _get("https://api.groq.com/openai/v1/models", {"Authorization": f"Bearer {key}"})
    return data.get("data") or []


async def _google(key: str) -> list[dict]:
    data = await _get(
        "https://generativelanguage.googleapis.com/v1beta/models?pageSize=1000",
        {"x-goog-api-key": key},
    )
    return data.get("models") or []


async def _anthropic(key: str) -> list[dict]:
    data = await _get(
        "https://api.anthropic.com/v1/models?limit=1000",
        {"x-api-key": key, "anthropic-version": "2023-06-01"},
    )
    return data.get("data") or []


SOURCES: dict[str, tuple[Callable, Callable[[list[dict]], list[ModelInfo]]]] = {
    "groq": (_groq, groq_models),
    "google": (_google, google_models),
    "anthropic": (_anthropic, anthropic_models),
}


async def refresh() -> None:
    """Refresh every provider the server holds a key for. Never raises."""
    settings = get_settings()
    keys = {
        "groq": settings.groq_api_key,
        "google": settings.google_api_key,
        "anthropic": settings.anthropic_api_key,
    }
    for provider, (fetch, choose) in SOURCES.items():
        if not keys[provider]:
            continue
        try:
            models = choose(await fetch(keys[provider]))
        except Exception as exc:  # noqa: BLE001 - any failure keeps the old list
            logger.warning(
                "model list refresh failed, keeping the last list",
                extra={"provider": provider, "error": str(exc)[:200]},
            )
            continue
        if not models:
            logger.warning(
                "model list filtered to nothing, keeping the last list",
                extra={"provider": provider},
            )
            continue
        catalog.replace_provider(provider, models)


async def refresh_forever() -> None:
    hours = get_settings().model_refresh_hours
    if hours <= 0:
        return
    while True:
        await refresh()
        await asyncio.sleep(hours * 3600)
