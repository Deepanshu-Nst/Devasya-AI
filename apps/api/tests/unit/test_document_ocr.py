"""OCR fallback for scanned PDFs: detection, page images, page cap, 429 handling, the OCR
note, settings resolution and the HTTP client (mock transport; never a real provider)."""

from __future__ import annotations

import io
import json
import logging
from typing import Any

import httpx
import pytest
from PIL import Image
from pydantic import SecretStr

from devasya_api.core.config import Settings
from devasya_api.documents.extract import (
    NO_PDF_TEXT,
    NoTextError,
    ScannedPdfError,
    extract_document,
)
from devasya_api.documents.ocr import (
    BUSY_MESSAGE,
    OCR_NOTE,
    HttpVisionClient,
    OcrBusyError,
    OcrError,
    OcrRateLimitedError,
    OcrUnavailableError,
    build_vision_client,
    clean_transcription,
    collect_scanned_pages,
    resolve_ocr_config,
    to_jpeg,
)
from devasya_api.services.capture import _ocr_pdf
from tests.document_support import make_pdf
from tests.ocr_support import FakeVisionClient, make_scanned_pdf, scan_image, with_blank_pages

MAX = 100_000


@pytest.fixture(autouse=True)
def _no_real_waits(monkeypatch: pytest.MonkeyPatch) -> None:
    async def instant(_seconds: float) -> None:
        return None

    monkeypatch.setattr("devasya_api.documents.ocr._sleep", instant)


async def _ocr(client: FakeVisionClient, pdf: bytes, max_pages: int = 10) -> Any:
    return await _ocr_pdf(client, pdf, file_name="scan.pdf", max_chars=MAX, max_pages=max_pages)


# ------------------------------------------------------------------ detection
def test_scanned_pdf_is_detected_only_when_ocr_is_requested() -> None:
    pdf = make_scanned_pdf(2)
    with pytest.raises(ScannedPdfError):
        extract_document("pdf", pdf, file_name="scan.pdf", max_chars=MAX, ocr=True)
    # OCR disabled: the old plain error, unchanged.
    with pytest.raises(NoTextError) as caught:
        extract_document("pdf", pdf, file_name="scan.pdf", max_chars=MAX)
    assert caught.value.message == NO_PDF_TEXT


def test_almost_no_text_counts_as_scanned_but_real_text_does_not() -> None:
    sparse = make_pdf([["p. 1"], ["p. 2"]])  # 4 characters per page
    with pytest.raises(ScannedPdfError):
        extract_document("pdf", sparse, file_name="s.pdf", max_chars=MAX, ocr=True)
    assert "p. 1" in extract_document("pdf", sparse, file_name="s.pdf", max_chars=MAX).content
    text = make_pdf([["A normal page with plenty of selectable text on it."]])
    doc = extract_document("pdf", text, file_name="t.pdf", max_chars=MAX, ocr=True)
    assert "plenty of selectable text" in doc.content


# ------------------------------------------------------------------ page images
def test_page_images_are_downscaled_jpegs() -> None:
    scan = collect_scanned_pages(make_scanned_pdf(2, size=(2400, 3200)), max_pages=10)
    assert scan.total_pages == 2
    assert scan.image_pages == 2
    for page in scan.pages:
        assert page.image is not None
        assert page.image.startswith(b"\xff\xd8\xff")
        with Image.open(io.BytesIO(page.image)) as image:
            assert image.format == "JPEG"
            assert max(image.size) == 1600
            assert image.size == (1200, 1600)


@pytest.mark.parametrize("mode", ["1", "L", "RGBA", "P", "CMYK"])
def test_to_jpeg_converts_every_mode(mode: str) -> None:
    data = to_jpeg(scan_image((500, 400), mode))
    with Image.open(io.BytesIO(data)) as image:
        assert image.format == "JPEG"
        assert image.size == (500, 400)


def test_bilevel_scans_are_read() -> None:
    scan = collect_scanned_pages(make_scanned_pdf(1, mode="1"), max_pages=10)
    assert scan.image_pages == 1


# ------------------------------------------------------------------ transcription
async def test_ocr_page_starts_with_the_note_and_keeps_markdown() -> None:
    client = FakeVisionClient(
        ["# Invoice\n\n- Item one\n- Item two\n\n| A | B |\n| --- | --- |\n| 1 | 2 |", "Thanks."]
    )
    doc, used = await _ocr(client, make_scanned_pdf(2))
    assert used is True
    assert doc.format == "markdown"
    assert doc.title == "scan"
    assert doc.truncated is False
    assert doc.content.startswith(f"> {OCR_NOTE}\n\n# Invoice")
    assert "- Item one\n\n- Item two" in doc.content
    assert "| 1 | 2 |" in doc.content
    assert doc.content.endswith("Thanks.")
    assert [call[1] for call in client.calls] == ["image/jpeg", "image/jpeg"]


async def test_page_cap_stops_after_max_pages_with_a_note() -> None:
    client = FakeVisionClient()
    doc, used = await _ocr(client, make_scanned_pdf(12), max_pages=10)
    assert used
    assert len(client.calls) == 10
    assert doc.truncated is True
    assert doc.content.endswith("> Pages after 10 were not transcribed.")


async def test_rate_limit_keeps_the_pages_done_so_far() -> None:
    # A 429 is waited out once per page; a second 429 on the same page stops the run.
    client = FakeVisionClient(
        [
            "Page one.",
            "Page two.",
            OcrRateLimitedError("rate_limited"),
            OcrRateLimitedError("rate_limited"),
        ]
    )
    doc, _ = await _ocr(client, make_scanned_pdf(5))
    assert len(client.calls) == 4
    assert "Page one." in doc.content
    assert "Page two." in doc.content
    assert "Pages from 3 on were not transcribed because the text recognition service was busy" in (
        doc.content
    )
    assert doc.truncated is True


async def test_rate_limit_on_the_first_page_is_a_plain_busy_error() -> None:
    client = FakeVisionClient(
        [OcrRateLimitedError("rate_limited"), OcrRateLimitedError("rate_limited")]
    )
    with pytest.raises(OcrBusyError) as caught:
        await _ocr(client, make_scanned_pdf(3))
    assert caught.value.message == BUSY_MESSAGE == "OCR is busy, try again in a minute"
    assert caught.value.status_code == 503
    assert len(client.calls) == 2  # one wait, then a second 429 stops it


async def test_other_failure_on_the_first_page_is_unavailable() -> None:
    with pytest.raises(OcrUnavailableError):
        await _ocr(FakeVisionClient([OcrError("timeout")]), make_scanned_pdf(2))


async def test_vector_only_pages_are_skipped_and_reported() -> None:
    pdf = with_blank_pages(make_scanned_pdf(2), after=1, count=1)  # pages: scan, blank, scan
    client = FakeVisionClient(["First.", "Third."])
    doc, _ = await _ocr(client, pdf)
    assert len(client.calls) == 2
    assert "First." in doc.content
    assert "Third." in doc.content
    assert doc.content.endswith("> Page 2 has no scanned image and was skipped.")


async def test_pdf_without_any_image_keeps_the_plain_error() -> None:
    client = FakeVisionClient()
    with pytest.raises(NoTextError) as caught:
        await _ocr(client, make_pdf([]))
    assert caught.value.message == NO_PDF_TEXT
    assert client.calls == []


async def test_nothing_recognised_is_a_no_text_error() -> None:
    with pytest.raises(NoTextError, match="No text could be recognised"):
        await _ocr(FakeVisionClient(default="  "), make_scanned_pdf(2))


async def test_logs_never_contain_recognised_text(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    client = FakeVisionClient(
        [
            "SECRET-PAYROLL-4242",
            OcrRateLimitedError("rate_limited"),
            OcrRateLimitedError("rate_limited"),
        ]
    )
    await _ocr(client, make_scanned_pdf(2))
    records = [r for r in caplog.records if r.name == "devasya_api.ocr"]
    assert records
    for record in caplog.records:
        assert "SECRET-PAYROLL" not in record.getMessage()
        assert "SECRET-PAYROLL" not in json.dumps(record.__dict__, default=str)
    assert records[-1].__dict__["pages_recognised"] == 1
    assert records[-1].__dict__["error_class"] == "OcrRateLimitedError"


def test_clean_transcription_drops_reasoning_and_wrapping_fences() -> None:
    assert clean_transcription("<think>hmm</think>\n# Title") == "# Title"
    assert clean_transcription("```markdown\n# Title\nBody\n```") == "# Title\nBody"


# ------------------------------------------------------------------ settings
def _settings(**values: Any) -> Settings:
    return Settings(_env_file=None, app_env="test", **values)


GROQ = {"llm_provider": "groq", "llm_model": "m", "llm_api_key": SecretStr("k" * 20)}


def test_ocr_defaults_to_groq_with_the_llm_key_else_disabled() -> None:
    assert resolve_ocr_config(_settings()) is None
    assert build_vision_client(_settings()) is None
    config = resolve_ocr_config(_settings(**GROQ))
    assert config is not None
    assert config.provider == "groq"
    assert config.model == "qwen/qwen3.8-27b"
    assert config.base_url == "https://api.groq.com/openai/v1"
    assert config.api_key is not None
    assert config.api_key.get_secret_value() == "k" * 20
    assert _settings().ocr_max_pages == 10
    assert resolve_ocr_config(_settings(**GROQ, ocr_provider="disabled")) is None
    assert resolve_ocr_config(_settings(**GROQ, ocr_provider="")) is not None  # blank = unset


def test_llm_key_is_never_sent_to_another_host() -> None:
    other = _settings(**GROQ, ocr_provider="openai_compatible", ocr_base_url="https://ocr.test/v1")
    config = resolve_ocr_config(other)
    assert config is not None
    assert config.api_key is None
    # Groq without any usable key is disabled.
    assert resolve_ocr_config(_settings(**GROQ, ocr_base_url="https://proxy.test/v1")) is None
    own = _settings(ocr_provider="openai_compatible", ocr_base_url="https://ocr.test/v1",
                    ocr_api_key=SecretStr("own"), ocr_model="vision-1")  # fmt: skip
    config = resolve_ocr_config(own)
    assert config is not None
    assert config.model == "vision-1"
    assert config.api_key is not None
    assert config.api_key.get_secret_value() == "own"
    assert resolve_ocr_config(_settings(ocr_provider="openai_compatible")) is None  # no URL


# ------------------------------------------------------------------ HTTP client
def _client(handler: Any, **kwargs: Any) -> HttpVisionClient:
    return HttpVisionClient(
        base_url="https://vision.test/v1",
        api_key=SecretStr("test-key"),
        model="vision-model",
        transport=httpx.MockTransport(handler),
        **kwargs,
    )


async def test_http_client_sends_one_image_with_strict_settings() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        message = {"content": "<think></think>Hello page"}
        return httpx.Response(200, json={"choices": [{"message": message}]})

    client = _client(handler, max_tokens=2000, extra_body={"reasoning_effort": "none"})
    assert await client.transcribe(b"\xff\xd8\xffjpeg", "image/jpeg") == "Hello page"
    request = seen[0]
    assert str(request.url) == "https://vision.test/v1/chat/completions"
    assert request.headers["authorization"] == "Bearer test-key"
    body = json.loads(request.content)
    assert body["model"] == "vision-model"
    assert body["temperature"] == 0
    assert body["max_tokens"] == 2000
    assert body["reasoning_effort"] == "none"
    text, image = body["messages"][0]["content"]
    assert text["type"] == "text"
    assert "Transcribe all text" in text["text"]
    assert image["image_url"]["url"].startswith("data:image/jpeg;base64,/9j/")
    assert "test-key" not in repr(client)


async def test_groq_client_disables_qwen_reasoning() -> None:
    client = build_vision_client(_settings(**GROQ))
    assert isinstance(client, HttpVisionClient)
    assert client._payload(b"x", "image/jpeg")["reasoning_effort"] == "none"


@pytest.mark.parametrize(
    ("response", "error"),
    [
        (httpx.Response(429, json={"error": "slow down"}), OcrRateLimitedError),
        (httpx.Response(500, text="boom"), OcrError),
        (httpx.Response(200, text="not json"), OcrError),
        (httpx.Response(200, json={"choices": []}), OcrError),
    ],
)
async def test_http_client_errors_are_typed_and_not_retried(
    response: httpx.Response, error: type[OcrError]
) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return response

    with pytest.raises(error):
        await _client(handler).transcribe(b"img", "image/jpeg")
    assert calls == 1


async def test_http_client_timeout_is_an_ocr_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(OcrError, match="timeout"):
        await _client(handler).transcribe(b"img", "image/jpeg")


async def test_a_single_rate_limit_is_waited_out_and_the_run_continues(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    waits: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        waits.append(seconds)

    monkeypatch.setattr("devasya_api.documents.ocr._sleep", fake_sleep)
    client = FakeVisionClient(["Page one.", OcrRateLimitedError("rate_limited", 3.0), "Page two."])
    doc, _ = await _ocr(client, make_scanned_pdf(2))
    assert "Page one." in doc.content
    assert "Page two." in doc.content
    assert waits == [3.0]
