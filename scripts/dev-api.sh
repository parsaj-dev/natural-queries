#!/usr/bin/env bash
# Local API on :8000 with the Groq and Gemini keys read from keyvault at launch.
# Nothing is written to disk. Needs the login keyring (no sandbox).
cd "$(dirname "$0")/../natural-queries-backend"
kv(){ keyvault get "$1" --reveal 2>/dev/null | sed -n 's/^value: //p'; }
export GROQ_API_KEY="$(kv groq)" GOOGLE_API_KEY="$(kv gemini)"
exec uv run uvicorn app.main:app --port "${PORT:-8000}" "$@"
