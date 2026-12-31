"""LLM errors. Messages are safe to show to clients; provider bodies never appear in them."""

from __future__ import annotations

from devasya_api.core.errors import AppError


class LLMError(AppError):
    """Base class for generation failures (``code`` is stored as the message ``error_code``)."""

    code = "llm_unavailable"
    status_code = 503
    # HTTP status the provider answered with, when there was a response (never sent to
    # clients; used by evaluations to tell rate limits, auth and billing failures apart).
    provider_status: int | None = None


class LLMNotConfiguredError(LLMError):
    code = "llm_not_configured"
    status_code = 503

    def __init__(self) -> None:
        super().__init__("The answer service is not configured.")


class LLMUnavailableError(LLMError):
    code = "llm_unavailable"
    status_code = 503

    def __init__(self) -> None:
        super().__init__("The answer service is temporarily unavailable.")


class LLMTimeoutError(LLMError):
    code = "llm_timeout"
    status_code = 504

    def __init__(self) -> None:
        super().__init__("The answer service timed out.")


class LLMRateLimitedError(LLMError):
    code = "llm_rate_limited"
    status_code = 503

    def __init__(self) -> None:
        super().__init__("The answer service is busy. Try again shortly.")


class LLMEmptyResponseError(LLMError):
    code = "llm_empty_response"
    status_code = 502

    def __init__(self) -> None:
        super().__init__("The answer service returned no answer.")
