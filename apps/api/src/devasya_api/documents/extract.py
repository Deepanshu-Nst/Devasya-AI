"""Server-side text extraction for uploaded documents (M9 capture upload).

Accepted: PDF, DOCX, Markdown, plain text, CSV and HTML. Every function here is pure and
synchronous (the route runs it in a worker thread). The output is text in the capture
pipeline's own formats: ``markdown`` (the subset in :mod:`devasya_api.documents.markdown`)
or ``text`` (one paragraph per line), so an uploaded document becomes an ordinary page.

Trust boundary rules:

* the type is decided by the file extension AND the leading bytes (``%PDF-`` for PDF, a ZIP
  local header plus ``word/document.xml`` for DOCX, no binary signatures for text formats);
  a declared Content-Type must match the extension or be generic;
* nothing is executed or rendered: HTML goes through :class:`html.parser.HTMLParser` (no
  network access, scripts/styles dropped), DOCX XML is parsed with DTDs refused;
* decompressed sizes, pages, rows and columns are capped; the extracted text is truncated to
  ``max_chars`` (and the Markdown block limit) with a visible note;
* error messages never contain file content.
"""

from __future__ import annotations

import csv
import io
import re
import zipfile
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import TYPE_CHECKING, Literal
from xml.etree import ElementTree

from devasya_api.core.errors import AppError
from devasya_api.documents.markdown import MAX_MARKDOWN_BLOCKS, MarkdownError, markdown_to_blocks

if TYPE_CHECKING:
    from pypdf import PdfReader

DocumentKind = Literal["pdf", "docx", "markdown", "text", "csv", "html"]
ContentFormat = Literal["text", "markdown"]

EXTENSIONS: dict[str, DocumentKind] = {
    ".pdf": "pdf",
    ".docx": "docx",
    ".md": "markdown",
    ".markdown": "markdown",
    ".txt": "text",
    ".csv": "csv",
    ".html": "html",
    ".htm": "html",
}

_GENERIC_TYPES = frozenset({"", "application/octet-stream", "binary/octet-stream"})
CONTENT_TYPES: dict[DocumentKind, frozenset[str]] = {
    "pdf": frozenset({"application/pdf", "application/x-pdf"}),
    "docx": frozenset({"application/vnd.openxmlformats-officedocument.wordprocessingml.document"}),
    "markdown": frozenset({"text/markdown", "text/x-markdown", "text/plain"}),
    "text": frozenset({"text/plain"}),
    # Windows browsers report CSV as the Excel type.
    "csv": frozenset(
        {
            "text/csv",
            "application/csv",
            "text/comma-separated-values",
            "application/vnd.ms-excel",
            "text/plain",
        }
    ),
    "html": frozenset({"text/html", "application/xhtml+xml"}),
}

SUPPORTED_LABEL = "PDF, Word (.docx), text (.txt), Markdown (.md), CSV and HTML"

MAX_PDF_PAGES = 500
MAX_CSV_ROWS = 500
MAX_CSV_COLUMNS = 20
MAX_CSV_CELL_CHARS = 200
# Decompressed size of one DOCX part (the compressed upload is already capped).
MAX_DOCX_XML_BYTES = 30 * 1024 * 1024
# Long paragraphs are split so every block stays far below the per-block text limit.
MAX_PARAGRAPH_CHARS = 4000
# A PDF with fewer selectable characters per page (on average) is treated as scanned.
OCR_MIN_CHARS_PER_PAGE = 20

_ZIP_MAGIC = b"PK\x03\x04"
_OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"  # legacy .doc and password-protected Office
_BINARY_SIGNATURES = (b"%PDF-", _ZIP_MAGIC, _OLE_MAGIC, b"\x89PNG", b"\xff\xd8\xff", b"GIF8")


# ------------------------------------------------------------------ errors
class UnsupportedFileError(AppError):
    code = "unsupported_file_type"
    status_code = 415

    def __init__(self, message: str | None = None) -> None:
        super().__init__(message or f"This file type can't be imported. Use {SUPPORTED_LABEL}.")


class FileTooLargeError(AppError):
    code = "file_too_large"
    status_code = 413

    def __init__(self, max_bytes: int) -> None:
        super().__init__(
            f"This file is larger than {max_bytes // (1024 * 1024) or 1} MB. "
            "Split it into smaller files."
        )


class InvalidFileError(AppError):
    code = "invalid_file"
    status_code = 422


class EncryptedFileError(AppError):
    code = "file_encrypted"
    status_code = 422


class NoTextError(AppError):
    code = "no_text_found"
    status_code = 422


class ScannedPdfError(NoTextError):
    """Raised instead of returning text when OCR may run: the PDF has (almost) no text."""


NO_PDF_TEXT = (
    "This PDF has no selectable text, so there is nothing to import. It may be a scanned "
    "image; scanned PDFs aren't supported yet."
)


# ------------------------------------------------------------------ result
@dataclass(frozen=True)
class ExtractedDocument:
    content: str
    format: ContentFormat
    title: str
    truncated: bool


# ------------------------------------------------------------------ validation
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


def safe_file_name(name: str) -> str:
    """The base name only (no directories, no control characters), at most 255 chars."""
    base = re.split(r"[\\/]", name)[-1]
    base = _CONTROL.sub("", base).strip()
    if not base:
        raise InvalidFileError("The file needs a name.")
    return base[:255]


def extension_of(name: str) -> str:
    dot = name.rfind(".")
    return name[dot:].lower() if dot > 0 else ""


def kind_for_name(file_name: str) -> DocumentKind:
    kind = EXTENSIONS.get(extension_of(file_name))
    if kind is None:
        raise UnsupportedFileError
    return kind


def _media_type(content_type: str | None) -> str:
    return (content_type or "").split(";", 1)[0].strip().lower()


def detect_kind(file_name: str, content_type: str | None, data: bytes) -> DocumentKind:
    """Allowed type from the extension, confirmed by the declared type and the file's bytes."""
    kind = kind_for_name(file_name)
    media = _media_type(content_type)
    if media not in _GENERIC_TYPES and media not in CONTENT_TYPES[kind]:
        raise UnsupportedFileError(
            "The file's type doesn't match its name. Save it again with the right extension."
        )
    if not data:
        raise InvalidFileError("This file is empty.")
    if kind == "pdf":
        # The PDF header may follow a little junk; readers accept it within the first 1 KB.
        if b"%PDF-" not in data[:1024]:
            raise InvalidFileError("This file isn't a valid PDF.")
    elif kind == "docx":
        if data.startswith(_OLE_MAGIC):
            raise EncryptedFileError(
                "This Word file is password-protected or in the old .doc format. Remove the "
                "password or save it as .docx, then upload it again."
            )
        if not data.startswith(_ZIP_MAGIC):
            raise InvalidFileError("This file isn't a valid Word (.docx) document.")
    elif data.startswith(_BINARY_SIGNATURES):
        raise InvalidFileError("This file isn't a text file. Check that its extension is right.")
    return kind


def decode_text(data: bytes) -> str:
    """UTF-8 (with or without BOM) or UTF-16 with BOM; Windows-1252 as a last resort."""
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            return data.decode("utf-16")
        except UnicodeDecodeError:
            raise InvalidFileError("This file's text encoding can't be read.") from None
    if b"\x00" in data:
        raise InvalidFileError("This file isn't a text file. Check that its extension is right.")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        pass
    try:
        return data.decode("cp1252")
    except UnicodeDecodeError:
        raise InvalidFileError(
            "This file's text encoding can't be read. Save it as UTF-8."
        ) from None


# ------------------------------------------------------------------ helpers
_WS = re.compile(r"\s+")
_FENCE_START = re.compile(r"^(\s*)```")


def _clean(text: str) -> str:
    return _WS.sub(" ", text).strip()


def _split_long(text: str, limit: int = MAX_PARAGRAPH_CHARS) -> list[str]:
    parts: list[str] = []
    while len(text) > limit:
        cut = text.rfind(" ", limit // 2, limit)
        cut = cut if cut > 0 else limit
        parts.append(text[:cut].rstrip())
        text = text[cut:].lstrip()
    if text:
        parts.append(text)
    return parts


def _md_line(text: str) -> str:
    """Converted text must not open a code fence that would swallow the rest of the page."""
    return _FENCE_START.sub(r"\1` ``", text)


def _join_blocks(lines: list[str]) -> str:
    """One Markdown block per entry: blank lines between, long entries split."""
    out: list[str] = []
    for line in lines:
        prefix = ""
        match = re.match(r"^(#{1,6} |- )", line)
        if match:
            prefix, line = match.group(1), line[match.end() :]
        for index, part in enumerate(_split_long(line)):
            out.append(_md_line((prefix if index == 0 else "") + part))
    return "\n\n".join(out)


def file_stem(file_name: str) -> str:
    ext = extension_of(file_name)
    stem = file_name[: len(file_name) - len(ext)] if ext else file_name
    return stem.strip()[:200] or "Imported file"


# ------------------------------------------------------------------ PDF
# Bullet glyphs: • ◦ ▪ ● ‣ ∙ · and the en dash.
_BULLET_CHARS = "\u2022\u25e6\u25aa\u25cf\u2023\u2219\u00b7\u2013"
# Characters that end a sentence (closing quotes included).
_SENTENCE_END = ".!?:;\"')\u201d\u2019"


def _pdf_paragraphs(page_text: str) -> list[str]:
    """Join visually wrapped lines into paragraphs (heuristic: short line ends a paragraph)."""
    lines = [line.strip() for line in page_text.splitlines()]
    longest = max((len(line) for line in lines), default=0)
    out: list[str] = []
    current: list[str] = []

    def flush() -> None:
        if current:
            out.append(" ".join(current))
            current.clear()

    for line in lines:
        if not line:
            flush()
            continue
        if line[0] in _BULLET_CHARS and len(line) > 1 and line[1].isspace():
            flush()
            current.append("- " + line[1:].strip())
            continue
        if current and current[-1].endswith("-") and line[:1].islower():
            current[-1] = current[-1][:-1] + line  # re-join a hyphenated word
        else:
            current.append(line)
        short = len(line) < 0.7 * longest
        # A short line ends its paragraph after a full stop; a very short one (a heading or a
        # label) also does unless it clearly continues (comma, hyphen).
        if short and (
            line[-1] in _SENTENCE_END or (len(line) < 0.5 * longest and line[-1] not in ",-")
        ):
            flush()
    flush()
    return out


def _pdf_reader(data: bytes) -> PdfReader:
    from pypdf import PdfReader  # imported lazily: only uploads need it

    try:
        reader = PdfReader(io.BytesIO(data))
        locked = reader.is_encrypted and not reader.decrypt("")
    except Exception as exc:  # any parser failure means "unreadable PDF"
        raise InvalidFileError("This PDF can't be read. It may be damaged.") from exc
    if locked:
        raise EncryptedFileError(
            "This PDF is password-protected. Remove the password and upload it again."
        )
    return reader


def extract_pdf(data: bytes, max_chars: int, *, ocr: bool = False) -> list[str]:
    """Paragraphs of the PDF's selectable text.

    With ``ocr`` a PDF with (almost) no text raises :class:`ScannedPdfError` so the caller can
    recognise the page images instead; without it only a PDF with no text at all fails.
    """
    reader = _pdf_reader(data)
    paragraphs: list[str] = []
    total = 0
    pages = 0
    try:
        for index, page in enumerate(reader.pages):
            if index >= MAX_PDF_PAGES or total > max_chars:
                break
            pages += 1
            text = page.extract_text() or ""
            if not text.strip():
                # Some generators position every glyph separately; layout mode recovers them.
                text = page.extract_text(extraction_mode="layout") or ""
            for paragraph in _pdf_paragraphs(text):
                paragraphs.append(paragraph)
                total += len(paragraph) + 2
    except Exception as exc:  # any parser failure means "unreadable PDF"
        raise InvalidFileError("This PDF can't be read. It may be damaged.") from exc
    text_chars = sum(len(p.strip()) for p in paragraphs)
    if ocr and text_chars < OCR_MIN_CHARS_PER_PAGE * max(pages, 1):
        raise ScannedPdfError(NO_PDF_TEXT)
    if not text_chars:
        raise NoTextError(NO_PDF_TEXT)
    return paragraphs


# ------------------------------------------------------------------ DOCX
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_HEADING_NAME = re.compile(r"^heading\s*(\d)$", re.IGNORECASE)


def _read_part(archive: zipfile.ZipFile, name: str) -> bytes | None:
    try:
        info = archive.getinfo(name)
    except KeyError:
        return None
    if info.flag_bits & 0x1:
        raise EncryptedFileError("This Word file is password-protected.")
    if info.file_size > MAX_DOCX_XML_BYTES:
        raise InvalidFileError("This Word file is too large to import.")
    with archive.open(info) as handle:
        raw = handle.read(MAX_DOCX_XML_BYTES + 1)
    if len(raw) > MAX_DOCX_XML_BYTES:
        raise InvalidFileError("This Word file is too large to import.")
    return raw


def _parse_xml(raw: bytes) -> ElementTree.Element:
    # Office XML never has a DTD; refusing one rules out entity expansion attacks. Expat does
    # not fetch external resources.
    if b"<!DOCTYPE" in raw or b"<!ENTITY" in raw:
        raise InvalidFileError("This Word file contains unsupported content.")
    try:
        return ElementTree.fromstring(raw)  # noqa: S314 - DTDs refused above, local bytes only
    except ElementTree.ParseError as exc:
        raise InvalidFileError("This Word file can't be read. It may be damaged.") from exc


def _style_names(archive: zipfile.ZipFile) -> dict[str, str]:
    raw = _read_part(archive, "word/styles.xml")
    if raw is None:
        return {}
    names: dict[str, str] = {}
    for style in _parse_xml(raw).iter(f"{_W}style"):
        style_id = style.get(f"{_W}styleId")
        name = style.find(f"{_W}name")
        if style_id and name is not None:
            names[style_id] = (name.get(f"{_W}val") or "").lower()
    return names


def _run_text(element: ElementTree.Element) -> str:
    parts: list[str] = []
    for node in element.iter():
        if node.tag == f"{_W}t" and node.text:
            parts.append(node.text)
        elif node.tag in (f"{_W}tab", f"{_W}br", f"{_W}cr"):
            parts.append(" ")
    return _clean("".join(parts))


def _paragraph_line(p: ElementTree.Element, styles: dict[str, str]) -> str | None:
    text = _run_text(p)
    if not text:
        return None
    props = p.find(f"{_W}pPr")
    style_id = ""
    outline: int | None = None
    is_list = False
    if props is not None:
        style = props.find(f"{_W}pStyle")
        style_id = style.get(f"{_W}val", "") if style is not None else ""
        level = props.find(f"{_W}outlineLvl")
        if level is not None and (level.get(f"{_W}val") or "").isdigit():
            outline = int(level.get(f"{_W}val") or "0") + 1
        is_list = props.find(f"{_W}numPr") is not None
    name = styles.get(style_id, style_id.lower())
    heading = _HEADING_NAME.match(name) or _HEADING_NAME.match(style_id)
    if name == "title" or style_id.lower() == "title":
        return f"# {text}"
    if heading is not None:
        return f"{'#' * min(max(int(heading.group(1)), 1), 6)} {text}"
    if outline is not None and outline <= 6:
        return f"{'#' * outline} {text}"
    if is_list or "list" in name:
        return f"- {text}"
    return text


def _table_lines(table: ElementTree.Element) -> list[str]:
    lines: list[str] = []
    for row_index, row in enumerate(table.findall(f"{_W}tr")):
        cells = [_run_text(cell).replace("|", "\\|") for cell in row.findall(f"{_W}tc")]
        if not any(cells):
            continue
        lines.append("| " + " | ".join(cells) + " |")
        if row_index == 0:
            lines.append("|" + " --- |" * len(cells))
    return lines


def _docx_lines(parent: ElementTree.Element, styles: dict[str, str], out: list[str]) -> None:
    for child in parent:
        if child.tag == f"{_W}p":
            line = _paragraph_line(child, styles)
            if line:
                out.append(line)
        elif child.tag == f"{_W}tbl":
            out.extend(_table_lines(child))
        elif child.tag in (f"{_W}sdt", f"{_W}sdtContent", f"{_W}customXml"):
            _docx_lines(child, styles, out)


def extract_docx(data: bytes) -> list[str]:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            document = _read_part(archive, "word/document.xml")
            if document is None:
                raise InvalidFileError("This file isn't a valid Word (.docx) document.")
            styles = _style_names(archive)
            root = _parse_xml(document)
    except (
        zipfile.BadZipFile,
        zipfile.LargeZipFile,
        EOFError,
        OSError,
        NotImplementedError,
        RuntimeError,
        ValueError,
    ) as exc:
        raise InvalidFileError("This Word file can't be read. It may be damaged.") from exc
    body = root.find(f"{_W}body")
    lines: list[str] = []
    if body is not None:
        _docx_lines(body, styles, lines)
    return lines


# ------------------------------------------------------------------ HTML
_SKIP_TAGS = frozenset(
    {"script", "style", "noscript", "template", "svg", "math", "iframe", "object", "embed"}
    | {"canvas", "select"}
)
_BLOCK_TAGS = frozenset(
    {"p", "div", "section", "article", "header", "footer", "main", "aside", "nav"}
    | {"blockquote", "pre", "table", "tr", "ul", "ol", "li", "dl", "dt", "dd", "br", "hr"}
    | {"figure", "figcaption", "form", "h1", "h2", "h3", "h4", "h5", "h6", "address"}
)


class _HtmlText(HTMLParser):
    """Text and structure only. Nothing is fetched, executed or rendered."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.lines: list[str] = []
        self.title: str | None = None
        self.first_heading: str | None = None
        self._skip = 0
        self._in_title = False
        self._title_parts: list[str] = []
        self._parts: list[str] = []
        self._prefix = ""
        self._cells: list[str] | None = None
        self._pre = 0

    def _flush(self) -> None:
        if self._cells is not None:
            return
        text = _clean("".join(self._parts))
        self._parts.clear()
        if text:
            line = self._prefix + text
            if self._prefix.startswith("#") and self.first_heading is None:
                self.first_heading = text
            self.lines.append(line)
        self._prefix = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "title":
            self._in_title = True
            return
        if tag in _SKIP_TAGS:
            self._skip += 1
            return
        if self._skip:
            return
        if tag == "tr":
            self._flush()
            self._cells = []
        elif self._cells is not None:
            if tag in ("td", "th"):
                self._parts.clear()
        elif tag in _BLOCK_TAGS:
            self._flush()
            if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
                self._prefix = "#" * int(tag[1]) + " "
            elif tag == "li":
                self._prefix = "- "
            elif tag == "pre":
                self._pre += 1

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self._in_title = False
            if self.title is None:
                self.title = _clean("".join(self._title_parts)) or None
            return
        if tag in _SKIP_TAGS:
            self._skip = max(0, self._skip - 1)
            return
        if self._skip:
            return
        if tag in ("td", "th") and self._cells is not None:
            self._cells.append(_clean("".join(self._parts)).replace("|", "\\|"))
            self._parts.clear()
        elif tag == "tr" and self._cells is not None:
            cells, self._cells = self._cells, None
            if any(cells):
                self.lines.append("| " + " | ".join(cells) + " |")
        elif tag in _BLOCK_TAGS:
            if tag == "pre":
                self._pre = max(0, self._pre - 1)
            self._flush()

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self._title_parts.append(data)
            return
        if self._skip:
            return
        if self._pre and self._cells is None and "\n" in data:
            # Preformatted text keeps its lines (one block per line).
            first, *rest = data.split("\n")
            self._parts.append(first)
            for line in rest:
                self._flush()
                self._parts.append(line)
            return
        self._parts.append(data)

    def close(self) -> None:
        super().close()
        self._cells = None
        self._flush()


def extract_html(text: str) -> tuple[list[str], str | None]:
    parser = _HtmlText()
    parser.feed(text)
    parser.close()
    return parser.lines, parser.first_heading or parser.title


# ------------------------------------------------------------------ CSV
def extract_csv(text: str) -> tuple[list[str], bool]:
    sample = text[:4096]
    try:
        dialect: type[csv.Dialect] | csv.Dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    rows: list[list[str]] = []
    truncated = False
    try:
        for row in csv.reader(io.StringIO(text), dialect):
            if not any(cell.strip() for cell in row):
                continue
            if len(rows) > MAX_CSV_ROWS:  # header + MAX_CSV_ROWS data rows
                truncated = True
                break
            if len(row) > MAX_CSV_COLUMNS:
                truncated = True
            rows.append(row[:MAX_CSV_COLUMNS])
    except csv.Error as exc:
        raise InvalidFileError("This CSV file can't be read. Check its format.") from exc
    if not rows:
        return [], False
    width = max(len(row) for row in rows)

    def cell(value: str) -> str:
        value = _clean(value).replace("|", "\\|")
        return value if len(value) <= MAX_CSV_CELL_CHARS else value[: MAX_CSV_CELL_CHARS - 1] + "…"

    lines: list[str] = []
    for index, row in enumerate(rows):
        padded = [cell(value) for value in row] + [""] * (width - len(row))
        lines.append("| " + " | ".join(padded) + " |")
        if index == 0:
            lines.append("|" + " --- |" * width)
    return lines, truncated


# ------------------------------------------------------------------ fitting
def truncation_note(max_chars: int) -> str:
    return (
        "Note: this document was shortened during import. Only the first part "
        f"(up to {max_chars:,} characters) was saved."
    )


CSV_NOTE = (
    f"Note: only the first {MAX_CSV_ROWS} rows and {MAX_CSV_COLUMNS} columns of this table "
    "were imported."
)


def _fits(markdown: str) -> bool:
    try:
        return len(markdown_to_blocks(markdown)) < MAX_MARKDOWN_BLOCKS
    except MarkdownError:
        return False


def _cut(content: str, budget: int) -> str:
    cut = content.rfind("\n", 0, budget)
    return content[: cut if cut > budget // 2 else budget].rstrip()


def fit_content(
    content: str, fmt: ContentFormat, max_chars: int, *, note: str | None = None
) -> tuple[str, bool]:
    """Truncate to ``max_chars`` (at a line break) and to the Markdown block limit.

    A truncated result ends with a visible note; ``note`` forces one (e.g. capped CSV rows).
    The result, note included, is never longer than ``max_chars``.
    """
    content = content.strip()
    shortened = truncation_note(max_chars)
    budget = max_chars - max(len(note or ""), len(shortened)) - 4
    if len(content) > max_chars:
        content, note = _cut(content, budget), shortened
    if fmt == "markdown" and not _fits(content):
        lines = content.split("\n")
        low, high = 0, len(lines)  # largest prefix that still converts within the limits
        while low < high:
            mid = (low + high + 1) // 2
            if _fits("\n".join(lines[:mid])):
                low = mid
            else:
                high = mid - 1
        if low == 0:
            raise InvalidFileError("This file's content can't be imported.")
        content, note = "\n".join(lines[:low]).rstrip(), shortened
    if note is None:
        return content, False
    if len(content) > budget:
        content = _cut(content, budget)
    return f"{content}\n\n{'> ' if fmt == 'markdown' else ''}{note}", True


# ------------------------------------------------------------------ entry point
def extract_document(
    kind: DocumentKind, data: bytes, *, file_name: str, max_chars: int, ocr: bool = False
) -> ExtractedDocument:
    """Extract ``data`` (already checked by :func:`detect_kind`) into page text.

    ``ocr``: a PDF with (almost) no selectable text raises :class:`ScannedPdfError`.
    """
    title = file_stem(file_name)
    note: str | None = None
    fmt: ContentFormat = "markdown"
    if kind == "pdf":
        content = _join_blocks(extract_pdf(data, max_chars, ocr=ocr))
    elif kind == "docx":
        lines = extract_docx(data)
        heading = next((line.lstrip("#").strip() for line in lines if line.startswith("#")), None)
        title = (heading or title)[:200]
        content = _join_blocks(lines)
    elif kind == "html":
        lines, html_title = extract_html(decode_text(data))
        title = (html_title or title)[:200]
        content = _join_blocks(lines)
    elif kind == "csv":
        lines, capped = extract_csv(decode_text(data))
        note = CSV_NOTE if capped else None
        content = _join_blocks(lines)
    elif kind == "markdown":
        content = decode_text(data)
    else:
        content = decode_text(data)
        fmt = "text"
    if not content.strip():
        raise NoTextError("This file has no text to import.")
    content, truncated = fit_content(content, fmt, max_chars, note=note)
    return ExtractedDocument(content=content, format=fmt, title=title, truncated=truncated)
