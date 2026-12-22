"""M9 pure helpers: run outcome, capture parsing, Hub cache policy, startup diagnostics."""

from __future__ import annotations

import logging
from typing import Any

import pytest
from pydantic import SecretStr

from devasya_api.agents.outcome import step_outcome
from devasya_api.core.config import Settings
from devasya_api.knowledge import providers
from devasya_api.services.capture import (
    CaptureCreate,
    InvalidCaptureError,
    capture_key,
    derive_title,
    text_to_blocks,
    to_blocks,
)


def _settings(**kw: Any) -> Settings:
    return Settings(_env_file=None, app_env="test", **kw)


# ------------------------------------------------------------------ outcome
@pytest.mark.parametrize(
    ("values", "outcome", "steps"),
    [
        ({"plan": [{"status": "failed", "error_code": "busy"}]}, "failed", (0, 1, 0)),
        ({"plan": [{"status": "done"}, {"status": "failed"}]}, "partial", (1, 1, 0)),
        ({"plan": [{"status": "done"}, {"status": "pending"}]}, "succeeded", (1, 0, 1)),
        ({"plan": []}, "succeeded", (0, 0, 0)),
        (
            {"plan": [{"status": "failed"}], "changeset_ids": ["c1"]},
            "partial",  # a proposal is a result
            (0, 1, 0),
        ),
        (
            {
                "subtasks": {
                    "a": {"status": "failed", "error_code": "x"},
                    "b": {"status": "skipped"},
                }
            },
            "failed",
            (0, 1, 1),
        ),
    ],
)
def test_step_outcome(values: dict[str, Any], outcome: str, steps: tuple[int, int, int]) -> None:
    result = step_outcome(values)
    assert result.outcome == outcome
    assert (result.done, result.failed, result.not_run) == steps
    assert result.as_result()["steps"] == dict(
        zip(("done", "failed", "not_run"), steps, strict=True)
    )


def test_failure_message_explains_known_codes_without_internals() -> None:
    msg = step_outcome(
        {"plan": [{"status": "failed", "error_code": "document_service_unavailable"}]}
    ).failure_message()
    assert msg.startswith("None of the task's step succeeded")
    assert "document service" in msg
    assert "document_service_unavailable" not in msg


# ------------------------------------------------------------------ capture parsing
def test_derive_title_prefers_title_then_file_then_first_line() -> None:
    assert derive_title(CaptureCreate(content="x", title="Given")) == "Given"
    assert (
        derive_title(CaptureCreate(content="x", source="file", file_name="dir/My Notes.md"))
        == "My Notes"
    )
    assert derive_title(CaptureCreate(content="\n\n## Heading here\nbody")) == "Heading here"
    long = "word " * 40
    assert len(derive_title(CaptureCreate(content=long))) <= 80


def test_plain_text_keeps_markdown_markers_as_text() -> None:
    blocks = text_to_blocks("- not a bullet\n\n# not a heading\nline")
    assert [(b.type, b.text) for b in blocks] == [
        ("paragraph", "- not a bullet"),
        ("paragraph", "# not a heading"),
        ("paragraph", "line"),
    ]


def test_markdown_capture_and_empty_content() -> None:
    blocks = to_blocks(CaptureCreate(content="# T\n\n- a\n- b", format="markdown"))
    assert [b.type for b in blocks][:1] == ["heading"]
    with pytest.raises(InvalidCaptureError):
        to_blocks(CaptureCreate(content="   \n "))


def test_capture_key_is_deterministic_per_page() -> None:
    from uuid import uuid4

    page = uuid4()
    assert capture_key(page) == capture_key(page)
    assert capture_key(page) != capture_key(uuid4())


# ------------------------------------------------------------------ hub cache policy
def test_hub_access_modes(monkeypatch: pytest.MonkeyPatch) -> None:
    present = {("cached/model", "config.json"), ("cached/model", "model.safetensors")}

    def fake_lookup(*, repo_id: str, filename: str, revision: str | None) -> str | None:
        return "/cache/file" if (repo_id, filename) in present else None

    import huggingface_hub

    monkeypatch.setattr(huggingface_hub, "try_to_load_from_cache", fake_lookup)
    auto = _settings(model_hub_access="auto")
    assert providers.hub_local_files_only(auto, "cached/model", "rev") is True
    assert providers.hub_local_files_only(auto, "missing/model", "rev") is False
    assert providers.hub_local_files_only(_settings(model_hub_access="offline"), "m", "r") is True
    assert providers.hub_local_files_only(_settings(model_hub_access="online"), "m", "r") is False


# ------------------------------------------------------------------ startup diagnostics
def test_startup_lists_disabled_capabilities_by_setting_name(
    caplog: pytest.LogCaptureFixture,
) -> None:
    from devasya_api.main import _log_disabled_capabilities

    with caplog.at_level(logging.WARNING, logger="devasya_api"):
        _log_disabled_capabilities(_settings(), llm_ready=False)
    text = caplog.text
    for name in ("LLM_PROVIDER", "COLLAB_INTERNAL_SECRET", "EMBEDDING_PROVIDER", "VOICE_ASR"):
        assert name in text
    caplog.clear()
    configured = _settings(
        collab_internal_secret=SecretStr("s" * 40),
        embedding_provider="local",
        voice_asr_provider="local",
        voice_tts_provider="local",
        mcp_encryption_keys=SecretStr("k"),
    )
    with caplog.at_level(logging.WARNING, logger="devasya_api"):
        _log_disabled_capabilities(configured, llm_ready=True)
    assert "capability unavailable" not in caplog.text


def test_new_agent_policy_defaults() -> None:
    s = _settings()
    assert s.agent_sweeper_enabled is True
    assert s.agent_queued_max_age_hours == 24
    assert s.agent_resume_min_seconds == 60
    assert s.model_hub_access == "auto"
