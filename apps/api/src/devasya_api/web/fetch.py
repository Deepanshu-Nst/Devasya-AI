"""SSRF-guarded HTTP for web search, and readable text from HTML pages.

Every hop (the first request and each redirect) goes through ``devasya_api.mcp.ssrf``:
``resolve_and_check`` (public addresses only, every resolved address checked) and a
``PinnedTransport`` that dials only the validated IP. Redirects are followed by hand, at most
``MAX_REDIRECTS`` times, and each new target is validated again, so a redirect to a private
or loopback address is refused. Only ``https`` is allowed, the MCP development allow-list is
never applied, response bodies are capped and every request has a hard deadline.

Nothing here logs URLs, queries or page content.
"""

from __future__ import annotations

import asyncio
import re
from contextlib import suppress
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Any
from urllib.parse import quote, urljoin, urlsplit, urlunsplit

import httpx2

from devasya_api.core.config import Settings
from devasya_api.mcp.ssrf import (
    PinnedTransport,
    Resolver,
    ResponseTooLargeError,
    UrlNotAllowedError,
    resolve_and_check,
)

MAX_REDIRECTS = 3
# A plain browser identity: some sites (and DuckDuckGo's HTML endpoint) refuse unknown agents.
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
)
_TEXT_TYPES = ("text/html", "application/xhtml+xml", "text/plain")
_CHARSET = re.compile(r"charset=[\"']?([A-Za-z0-9_.:-]+)", re.IGNORECASE)
_PATH_SAFE = "/%:@!$&'()*+,;=-._~"
_QUERY_SAFE = "/%:@!$&'()*+,;=-._~?"


class WebFetchError(Exception):
    """A request was refused or failed. ``reason`` is a fixed code, never the URL."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True, slots=True)
class FetchedResponse:
    status_code: int
    content_type: str
    body: bytes
    url: str  # final URL after redirects

    def text(self) -> str:
        match = _CHARSET.search(self.content_type)
        encoding = match.group(1) if match else "utf-8"
        try:
            return self.body.decode(encoding, errors="replace")
        except LookupError:
            return self.body.decode("utf-8", errors="replace")

    @property
    def media_type(self) -> str:
        return self.content_type.split(";", 1)[0].strip().lower()


def _guard_settings(settings: Settings) -> Settings:
    """The SSRF policy for the web: https only and no private-host allow-list, ever."""
    return settings.model_copy(
        update={"mcp_client_allowed_private_hosts": [], "mcp_client_allow_http": False}
    )


def normalise_url(url: str) -> str:
    """Percent-encode non-ASCII path/query characters, IDNA-encode the host, drop fragments."""
    parts = urlsplit(url.strip())
    netloc = parts.netloc
    if not netloc.isascii():
        host = parts.hostname or ""
        try:
            encoded = host.encode("idna").decode("ascii")
        except UnicodeError:
            raise WebFetchError("invalid_url") from None
        netloc = encoded if parts.port is None else f"{encoded}:{parts.port}"
    return urlunsplit(
        (
            parts.scheme,
            netloc,
            quote(parts.path, safe=_PATH_SAFE),
            quote(parts.query, safe=_QUERY_SAFE),
            "",
        )
    )


async def guarded_fetch(
    method: str,
    url: str,
    *,
    settings: Settings,
    timeout: float,  # noqa: ASYNC109 - a hard deadline for the whole call, redirects included
    max_bytes: int,
    resolver: Resolver | None = None,
    headers: dict[str, str] | None = None,
    data: dict[str, str] | None = None,
    json: Any | None = None,
    max_redirects: int = MAX_REDIRECTS,
) -> FetchedResponse:
    """One request through the SSRF guard. Raises :class:`WebFetchError`."""
    try:
        async with asyncio.timeout(timeout):
            return await _fetch(
                method,
                url,
                guard=_guard_settings(settings),
                timeout=timeout,
                max_bytes=max_bytes,
                resolver=resolver,
                headers={"User-Agent": USER_AGENT, **(headers or {})},
                data=data,
                json=json,
                max_redirects=max_redirects,
            )
    except TimeoutError:
        raise WebFetchError("timeout") from None


async def _fetch(
    method: str,
    url: str,
    *,
    guard: Settings,
    timeout: float,  # noqa: ASYNC109 - per-phase httpx timeout; the caller holds the deadline
    max_bytes: int,
    resolver: Resolver | None,
    headers: dict[str, str],
    data: dict[str, str] | None,
    json: Any | None,
    max_redirects: int,
) -> FetchedResponse:
    current = normalise_url(url)
    for _hop in range(max_redirects + 1):
        parts = urlsplit(current)
        # The guard validates scheme, host and path; the query string is sent as is.
        base = urlunsplit((parts.scheme, parts.netloc, parts.path or "/", "", ""))
        try:
            target = await resolve_and_check(base, guard, resolver, timeout=timeout)
        except UrlNotAllowedError as exc:
            raise WebFetchError(exc.reason) from None
        transport = PinnedTransport(target, max_response_bytes=max_bytes, pass_redirects=True)
        try:
            async with httpx2.AsyncClient(
                transport=transport,
                timeout=httpx2.Timeout(timeout),
                follow_redirects=False,
                trust_env=False,
            ) as client:
                response = await client.request(
                    method, current, headers=headers, data=data, json=json
                )
        except ResponseTooLargeError:
            raise WebFetchError("too_large") from None
        except httpx2.TimeoutException:
            raise WebFetchError("timeout") from None
        except httpx2.HTTPError:
            raise WebFetchError("http_error") from None
        if 300 <= response.status_code < 400:
            location = response.headers.get("location")
            if not location:
                raise WebFetchError("bad_redirect")
            current = normalise_url(urljoin(current, location))
            if response.status_code in (301, 302, 303) and method != "GET":
                method, data, json = "GET", None, None
            continue
        return FetchedResponse(
            status_code=response.status_code,
            content_type=response.headers.get("content-type", ""),
            body=response.content,
            url=current,
        )
    raise WebFetchError("too_many_redirects")


# --------------------------------------------------------------------------- text extraction
# Elements whose content is never readable page text (navigation, chrome, code, forms).
_SKIP_TAGS = frozenset(
    {
        "script",
        "style",
        "noscript",
        "template",
        "svg",
        "canvas",
        "iframe",
        "object",
        "nav",
        "header",
        "footer",
        "aside",
        "form",
        "button",
        "select",
    }
)
_BLOCK_TAGS = frozenset(
    {
        "p",
        "div",
        "br",
        "li",
        "ul",
        "ol",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "tr",
        "table",
        "section",
        "article",
        "main",
        "blockquote",
        "pre",
        "dd",
        "dt",
        "hr",
    }
)
_SPACES = re.compile(r"[ \t\r\f\v\u00a0]+")


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.title_parts: list[str] = []
        self._skip = 0
        self._in_title = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _SKIP_TAGS:
            self._skip += 1
        elif tag == "title":
            self._in_title = True
        elif tag in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIP_TAGS:
            self._skip = max(0, self._skip - 1)
        elif tag == "title":
            self._in_title = False
        elif tag in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title_parts.append(data)
        elif not self._skip:
            self.parts.append(data)


def clip(text: str, max_chars: int) -> str:
    """At most ``max_chars``, cut at a word boundary with an ellipsis."""
    if len(text) <= max_chars:
        return text
    cut = text[: max_chars - 1]
    space = cut.rfind(" ")
    if space > max_chars // 2:
        cut = cut[:space]
    return cut.rstrip() + "\u2026"


def collapse(text: str) -> str:
    """One space between words, no blank lines."""
    lines = (_SPACES.sub(" ", line).strip() for line in text.splitlines())
    return "\n".join(line for line in lines if line)


def extract_text(html: str, max_chars: int) -> tuple[str, str]:
    """``(title, text)`` of an HTML page: scripts, styles, navigation and forms removed."""
    parser = _TextExtractor()
    with suppress(Exception):  # malformed markup: keep what was parsed
        parser.feed(html)
        parser.close()
    title = " ".join("".join(parser.title_parts).split())
    return clip(title, 300), clip(collapse("".join(parser.parts)), max_chars)


async def fetch_page_text(
    url: str, settings: Settings, resolver: Resolver | None = None
) -> tuple[str, str] | None:
    """``(title, text)`` of a public web page, or ``None`` (refused, failed, not text)."""
    try:
        response = await guarded_fetch(
            "GET",
            url,
            settings=settings,
            timeout=settings.web_fetch_timeout_seconds,
            max_bytes=settings.web_fetch_max_bytes,
            resolver=resolver,
            headers={"Accept": "text/html,application/xhtml+xml,text/plain;q=0.8"},
        )
    except WebFetchError:
        return None
    if response.status_code != 200 or response.media_type not in _TEXT_TYPES:
        return None
    body = response.text()
    if response.media_type == "text/plain":
        return "", clip(collapse(body), settings.web_fetch_max_chars)
    return extract_text(body, settings.web_fetch_max_chars)
