"""OCR fallback for scanned PDFs: page images transcribed by a vision model.

Scanned PDFs usually embed one image per page. :func:`collect_scanned_pages` takes the
largest embedded image of each page (nothing is rendered: vector-only pages are skipped and
reported), downscales it to :data:`MAX_IMAGE_SIDE` px and re-encodes it as JPEG.
:func:`transcribe_pages` sends the pages one at a time to an OpenAI-compatible chat
completions endpoint (``image_url`` content parts with ``data:`` URLs; Groq's free tier by
default) with one bounded wait per page on a 429 and no other retries. A failure stops
the run: the pages transcribed so far are kept with a note, or :class:`OcrBusyError` is
raised when there are none.

Privacy: image bytes and recognised text are never logged; only page counts, durations and
error classes. The API key travels only in the ``Authorization`` header.
"""

from __future__ import annotations

import asyncio
import base64
import io
import logging
import re
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol

import httpx
from pydantic import SecretStr

from devasya_api.core.config import Settings
from devasya_api.core.errors import AppError
from devasya_api.documents.extract import (
    ExtractedDocument,
    InvalidFileError,
    NoTextError,
    _join_blocks,
    _pdf_reader,
    file_stem,
    fit_content,
)
from devasya_api.llm.factory import DEFAULT_BASE_URLS, resolve_base_url

if TYPE_CHECKING:
    from PIL.Image import Image

logger = logging.getLogger("devasya_api.ocr")

MAX_IMAGE_SIDE = 1600
JPEG_QUALITY = 85
# Embedded images smaller than this (longest side, px) are logos or icons, not page scans.
MIN_SCAN_SIDE = 300
# Images examined per page (each one is decoded to compare sizes).
MAX_IMAGES_PER_PAGE = 8

OCR_NOTE = "Text recognised from a scanned PDF; check it against the original."
OCR_PROMPT = (
    "Transcribe all text on this page exactly as written. Preserve headings, lists and "
    "tables as Markdown. Output only the transcription: no commentary, no explanations, no "
    "code fences. If the page has no text, output nothing."
)
BUSY_MESSAGE = "OCR is busy, try again in a minute"


# ------------------------------------------------------------------ errors
class OcrError(Exception):
    """A page could not be transcribed (fixed message, no provider content)."""


class OcrRateLimitedError(OcrError):
    """The provider answered 429. ``retry_after`` is the provider's hint in seconds."""

    def __init__(self, message: str, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


# A 429 on the free tier is a tokens-per-minute window: waiting it out once per page is far
# better than dropping the rest of the document. The whole run is still bounded.
MAX_RATE_LIMIT_WAIT_S = 20.0
MAX_TOTAL_WAIT_S = 90.0
_sleep = asyncio.sleep  # replaced in tests


def _retry_after(headers: Any) -> float | None:
    try:
        value = float(headers.get("retry-after", ""))
    except (TypeError, ValueError):
        return None
    return value if value >= 0 else None


class OcrBusyError(AppError):
    code = "ocr_busy"
    status_code = 503

    def __init__(self) -> None:
        super().__init__(BUSY_MESSAGE)


class OcrUnavailableError(AppError):
    code = "ocr_unavailable"
    status_code = 503

    def __init__(self) -> None:
        super().__init__(
            "Text in this scanned PDF couldn't be recognised right now. Try again later."
        )


# ------------------------------------------------------------------ vision client
class VisionClient(Protocol):
    async def transcribe(self, image: bytes, mime_type: str) -> str:
        """Text of one page image. Raises :class:`OcrRateLimitedError` or :class:`OcrError`."""
        ...


_THINK = re.compile(r"<think>.*?</think>", re.DOTALL)
_WRAPPING_FENCE = re.compile(r"^```[A-Za-z]*\s*\n(.*)\n```\s*$", re.DOTALL)


def clean_transcription(text: str) -> str:
    """Drop reasoning tags and a fence wrapped around the whole answer."""
    text = _THINK.sub("", text).strip()
    match = _WRAPPING_FENCE.match(text)
    return (match.group(1) if match else text).strip()


class HttpVisionClient:
    """Minimal OpenAI-compatible client for one image per request (no retries)."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: SecretStr | None,
        model: str,
        timeout_seconds: float = 30.0,
        max_tokens: int = 2000,
        extra_body: dict[str, Any] | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._url = base_url.rstrip("/") + "/chat/completions"
        self._api_key = api_key
        self.model = model
        self._timeout = timeout_seconds
        self._max_tokens = max_tokens
        self._extra = extra_body or {}
        self._transport = transport

    def __repr__(self) -> str:  # never include the key
        return f"HttpVisionClient(model={self.model!r})"

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self._api_key is not None:
            headers["Authorization"] = f"Bearer {self._api_key.get_secret_value()}"
        return headers

    def _payload(self, image: bytes, mime_type: str) -> dict[str, Any]:
        url = f"data:{mime_type};base64,{base64.b64encode(image).decode('ascii')}"
        return {
            "model": self.model,
            # Instructions in the user message (Groq's Qwen guidance: no system prompt).
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": OCR_PROMPT},
                        {"type": "image_url", "image_url": {"url": url}},
                    ],
                }
            ],
            "temperature": 0,
            "max_tokens": self._max_tokens,
            "stream": False,
            **self._extra,
        }

    async def transcribe(self, image: bytes, mime_type: str) -> str:
        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(self._timeout), transport=self._transport
            ) as client:
                response = await client.post(
                    self._url, headers=self._headers(), json=self._payload(image, mime_type)
                )
        except httpx.TimeoutException:
            raise OcrError("timeout") from None
        except httpx.HTTPError:
            raise OcrError("connection") from None
        if response.status_code == 429:
            raise OcrRateLimitedError("rate_limited", _retry_after(response.headers))
        if response.status_code != 200:
            raise OcrError(f"http_{response.status_code}")
        try:
            content = response.json()["choices"][0]["message"].get("content") or ""
        except (ValueError, KeyError, IndexError, TypeError, AttributeError):
            raise OcrError("bad_response") from None
        if not isinstance(content, str):
            raise OcrError("bad_response")
        return clean_transcription(content)


@dataclass(frozen=True)
class OcrConfig:
    provider: str
    base_url: str
    api_key: SecretStr | None
    model: str


def resolve_ocr_config(settings: Settings) -> OcrConfig | None:
    """Effective OCR settings, or None when OCR is disabled or incomplete."""
    has_llm_key = settings.llm_api_key is not None and bool(settings.llm_api_key.get_secret_value())
    provider = settings.ocr_provider
    if provider is None:
        provider = "groq" if settings.llm_provider == "groq" and has_llm_key else "disabled"
    if provider == "disabled":
        return None
    llm_base = resolve_base_url(settings)
    if provider == "groq":
        base_url = settings.ocr_base_url or (llm_base if settings.llm_provider == "groq" else None)
        base_url = base_url or DEFAULT_BASE_URLS["groq"]
    else:
        base_url = settings.ocr_base_url or llm_base
        if not base_url:
            logger.warning("ocr disabled", extra={"reason": "no_base_url"})
            return None
    api_key = settings.ocr_api_key
    # The LLM key is reused only for the same endpoint: it never goes to another host.
    if api_key is None and llm_base and base_url.rstrip("/") == llm_base.rstrip("/"):
        api_key = settings.llm_api_key
    if provider == "groq" and (api_key is None or not api_key.get_secret_value()):
        logger.warning("ocr disabled", extra={"reason": "no_api_key"})
        return None
    return OcrConfig(
        provider=provider, base_url=base_url, api_key=api_key, model=settings.ocr_model
    )


def build_vision_client(settings: Settings) -> VisionClient | None:
    config = resolve_ocr_config(settings)
    if config is None:
        return None
    extra: dict[str, Any] = {}
    if config.provider == "groq" and config.model.startswith("qwen/"):
        # Qwen 3.x on Groq can think; transcription needs no reasoning tokens.
        extra["reasoning_effort"] = "none"
    return HttpVisionClient(
        base_url=config.base_url,
        api_key=config.api_key,
        model=config.model,
        timeout_seconds=settings.ocr_timeout_seconds,
        max_tokens=settings.ocr_max_output_tokens,
        extra_body=extra,
    )


# ------------------------------------------------------------------ page images
@dataclass(frozen=True)
class ScanPage:
    number: int  # 1-based
    image: bytes | None  # JPEG, None when the page has no usable embedded image
    text: str  # the page's own selectable text (usually empty)


@dataclass(frozen=True)
class ScannedPdf:
    pages: list[ScanPage]
    total_pages: int

    @property
    def image_pages(self) -> int:
        return sum(1 for page in self.pages if page.image is not None)


def to_jpeg(image: Image, max_side: int = MAX_IMAGE_SIDE, quality: int = JPEG_QUALITY) -> bytes:
    from PIL import Image as PILImage

    if image.mode in ("RGBA", "LA", "PA") or (image.mode == "P" and "transparency" in image.info):
        rgba = image.convert("RGBA")
        flat = PILImage.new("RGB", rgba.size, "white")
        flat.paste(rgba, mask=rgba.getchannel("A"))
        image = flat
    elif image.mode not in ("RGB", "L"):
        image = image.convert("L" if image.mode in ("1", "I", "I;16", "F") else "RGB")
    if max(image.size) > max_side:
        image = image.copy()
        image.thumbnail((max_side, max_side), PILImage.Resampling.LANCZOS)
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=quality, optimize=True)
    return buffer.getvalue()


def _largest_image(page: Any) -> Image | None:
    best: Image | None = None
    try:
        files = page.images
        for index, file in enumerate(files):
            if index >= MAX_IMAGES_PER_PAGE:
                break
            try:
                image = file.image
            except Exception:  # noqa: BLE001, S112 - undecodable (e.g. JBIG2 without a decoder)
                continue
            if image is None or max(image.size) < MIN_SCAN_SIDE:
                continue
            if best is None or image.width * image.height > best.width * best.height:
                best = image
    except Exception:  # noqa: BLE001 - a broken resource dictionary means "no image"
        return best
    return best


def collect_scanned_pages(data: bytes, max_pages: int) -> ScannedPdf:
    """JPEG page images of the first ``max_pages`` pages (CPU-bound: run in a thread)."""
    reader = _pdf_reader(data)
    pages: list[ScanPage] = []
    try:
        total = len(reader.pages)
        for index in range(min(total, max_pages)):
            page = reader.pages[index]
            image = _largest_image(page)
            try:
                text = (page.extract_text() or "").strip()
            except Exception:  # noqa: BLE001 - the text is optional here
                text = ""
            jpeg = to_jpeg(image) if image is not None else None
            pages.append(ScanPage(number=index + 1, image=jpeg, text=text))
    except Exception as exc:  # any parser failure means "unreadable PDF"
        raise InvalidFileError("This PDF can't be read. It may be damaged.") from exc
    return ScannedPdf(pages=pages, total_pages=total)


# ------------------------------------------------------------------ transcription
@dataclass
class OcrOutcome:
    texts: list[str] = field(default_factory=list)  # one entry per page, in order
    recognised_pages: int = 0
    skipped_pages: list[int] = field(default_factory=list)  # no image and no text
    stopped_at: int | None = None  # first page not transcribed after a 429 or error
    rate_limited: bool = False


async def transcribe_pages(
    client: VisionClient,
    scan: ScannedPdf,
    sleep: Callable[[float], Awaitable[None]] | None = None,
) -> OcrOutcome:
    """Sequential. A 429 waits for the provider's retry-after once per page (bounded in
    total); any other failure, or a second 429 on the same page, stops the run."""
    outcome = OcrOutcome()
    waited = 0.0
    started = time.monotonic()
    error_class: str | None = None
    for page in scan.pages:
        if page.image is None:
            if page.text:
                outcome.texts.append(page.text)
            else:
                outcome.skipped_pages.append(page.number)
            continue
        try:
            try:
                text = await client.transcribe(page.image, "image/jpeg")
            except OcrRateLimitedError as exc:
                wait = min(exc.retry_after or 8.0, MAX_RATE_LIMIT_WAIT_S)
                if waited + wait > MAX_TOTAL_WAIT_S:
                    raise
                waited += wait
                await (sleep or _sleep)(wait)
                text = await client.transcribe(page.image, "image/jpeg")
        except OcrError as exc:
            outcome.stopped_at = page.number
            outcome.rate_limited = isinstance(exc, OcrRateLimitedError)
            error_class = type(exc).__name__
            break
        outcome.recognised_pages += 1
        if text.strip():
            outcome.texts.append(text)
    logger.info(
        "ocr finished",
        extra={
            "pages_total": scan.total_pages,
            "pages_with_images": scan.image_pages,
            "pages_recognised": outcome.recognised_pages,
            "pages_skipped": len(outcome.skipped_pages),
            "stopped_at_page": outcome.stopped_at,
            "error_class": error_class,
            "duration_ms": round((time.monotonic() - started) * 1000),
        },
    )
    return outcome


def _skipped_note(numbers: Sequence[int]) -> str:
    if len(numbers) == 1:
        return f"Page {numbers[0]} has no scanned image and was skipped."
    listed = ", ".join(str(n) for n in numbers[:-1]) + f" and {numbers[-1]}"
    return f"Pages {listed} have no scanned image and were skipped."


def outcome_notes(scan: ScannedPdf, outcome: OcrOutcome, max_pages: int) -> list[str]:
    notes: list[str] = []
    if outcome.stopped_at is not None:
        reason = (
            "the text recognition service was busy"
            if outcome.rate_limited
            else "text recognition failed"
        )
        notes.append(
            f"Pages from {outcome.stopped_at} on were not transcribed because {reason}. "
            "Upload the file again later to import them."
        )
    elif scan.total_pages > max_pages:
        notes.append(f"Pages after {max_pages} were not transcribed.")
    if outcome.skipped_pages:
        notes.append(_skipped_note(outcome.skipped_pages))
    return notes


def ocr_document(
    scan: ScannedPdf, outcome: OcrOutcome, *, file_name: str, max_chars: int, max_pages: int
) -> ExtractedDocument:
    """Page text: the OCR note first, then the pages, then notes on what is missing."""
    if not outcome.texts:
        if outcome.stopped_at is not None:
            if outcome.rate_limited:
                raise OcrBusyError
            raise OcrUnavailableError
        raise NoTextError("No text could be recognised in this scanned PDF.")
    lines = [line.strip() for text in outcome.texts for line in text.splitlines() if line.strip()]
    content = f"> {OCR_NOTE}\n\n" + _join_blocks(lines)
    notes = outcome_notes(scan, outcome, max_pages)
    content, truncated = fit_content(content, "markdown", max_chars, note=" ".join(notes) or None)
    return ExtractedDocument(
        content=content, format="markdown", title=file_stem(file_name), truncated=truncated
    )
