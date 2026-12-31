"""Scanned-style PDFs generated in the test (Pillow + pypdf) and a fake vision client.

No test talks to a real OCR provider: the fake returns scripted text or raises scripted
errors and records only the size and type of each image it was given.
"""

from __future__ import annotations

import io
from dataclasses import dataclass, field

from PIL import Image, ImageDraw
from pypdf import PdfReader, PdfWriter

from devasya_api.documents.ocr import OcrError


def scan_image(
    size: tuple[int, int] = (800, 1000), mode: str = "RGB", label: str = "Scan"
) -> Image.Image:
    image = Image.new("RGB", size, "white")
    ImageDraw.Draw(image).text((40, 40), label, fill="black")
    return image if mode == "RGB" else image.convert(mode)


def make_scanned_pdf(
    pages: int = 1, *, size: tuple[int, int] = (800, 1000), mode: str = "RGB"
) -> bytes:
    """A PDF whose pages contain only an embedded image each (no selectable text)."""
    images = [scan_image(size, mode, f"Page {n}") for n in range(1, pages + 1)]
    buffer = io.BytesIO()
    images[0].save(buffer, "PDF", save_all=True, append_images=images[1:], resolution=100)
    return buffer.getvalue()


def with_blank_pages(pdf: bytes, *, after: int, count: int = 1) -> bytes:
    """Insert vector-only (empty) pages after page ``after`` (1-based)."""
    reader = PdfReader(io.BytesIO(pdf))
    writer = PdfWriter()
    for index, page in enumerate(reader.pages, start=1):
        writer.add_page(page)
        if index == after:
            for _ in range(count):
                writer.add_blank_page(width=612, height=792)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


@dataclass
class FakeVisionClient:
    """Scripted page results: a string is the transcription, an exception is raised."""

    results: list[str | OcrError] = field(default_factory=list)
    default: str = "Recognised text."
    calls: list[tuple[int, str, tuple[int, int]]] = field(default_factory=list)

    async def transcribe(self, image: bytes, mime_type: str) -> str:
        with Image.open(io.BytesIO(image)) as decoded:
            self.calls.append((len(image), mime_type, decoded.size))
        index = len(self.calls) - 1
        result = self.results[index] if index < len(self.results) else self.default
        if isinstance(result, OcrError):
            raise result
        return result
