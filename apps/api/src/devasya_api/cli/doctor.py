"""``make doctor``: which product capabilities this configuration enables (M9).

Reads the same settings as the API (``apps/api/.env`` plus the environment) and checks the
live dependencies it can reach without credentials (collab health). Prints setting NAMES and
states only, never a value.
"""

from __future__ import annotations

import sys

import httpx

from devasya_api.core.config import Settings, get_settings


def _secret_set(value: object) -> bool:
    getter = getattr(value, "get_secret_value", None)
    return bool(getter() if getter else value)


def checks(settings: Settings) -> list[tuple[str, bool, str]]:
    collab_secret = settings.collab_internal_secret
    secret_ok = collab_secret is not None and len(collab_secret.get_secret_value()) >= 32
    collab_up = False
    if settings.collab_internal_url:
        try:
            url = settings.collab_internal_url.rstrip("/") + "/health"
            collab_up = httpx.get(url, timeout=1.5).status_code == 200
        except httpx.HTTPError:
            collab_up = False
    llm = settings.llm_provider != "disabled"
    voice = "disabled" not in (settings.voice_asr_provider, settings.voice_tts_provider)
    return [
        ("Sign-in (SUPABASE_URL)", bool(settings.supabase_url), "set SUPABASE_URL"),
        ("Ask / agents LLM (LLM_PROVIDER)", llm, "set LLM_PROVIDER, LLM_MODEL, LLM_API_KEY"),
        (
            "Semantic search (EMBEDDING_PROVIDER)",
            settings.embedding_provider != "disabled",
            "set EMBEDDING_PROVIDER=local (uv sync --extra inference)",
        ),
        (
            "Document service secret (COLLAB_INTERNAL_SECRET)",
            secret_ok,
            "run `make dev-secrets` (same value in apps/api/.env and apps/collab/.env)",
        ),
        (
            "Collaboration service reachable (COLLAB_INTERNAL_URL)",
            collab_up,
            "start it with `make dev-collab`",
        ),
        (
            "External MCP credentials (MCP_ENCRYPTION_KEYS)",
            _secret_set(settings.mcp_encryption_keys),
            "run `make dev-secrets`",
        ),
        (
            "Voice (VOICE_ASR_PROVIDER + VOICE_TTS_PROVIDER)",
            voice and settings.voice_enabled,
            "uv sync --extra speech; set both providers to local",
        ),
        (
            "Agent queue isolation (AGENT_QUEUE_NAME)",
            bool(settings.agent_queue_name),
            "set a queue name per environment",
        ),
    ]


def main() -> int:
    settings = get_settings()
    rows = checks(settings)
    width = max(len(name) for name, _, _ in rows)
    for name, ok, fix in rows:
        mark = "ok " if ok else "-- "
        print(f"{mark} {name.ljust(width)}" + ("" if ok else f"  -> {fix}"))
    core_ready = all(ok for name, ok, _ in rows if not name.startswith(("Voice", "External")))
    print()
    print(
        "Core workflows (capture, ask, delegate, review): "
        + ("ready" if core_ready else "NOT ready, see the items marked --")
    )
    return 0 if core_ready else 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
