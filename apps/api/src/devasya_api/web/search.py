"""Web search providers.

* ``DuckDuckGoProvider`` (default, no key): the HTML endpoint ``html.duckduckgo.com/html/``,
  parsed with the standard library HTML parser. Result links point at DuckDuckGo's redirector
  (``//duckduckgo.com/l/?uddg=<target>``); :func:`decode_result_url` recovers the target and
  drops ads and internal links.
* ``TavilyProvider`` and ``BraveProvider``: JSON APIs, used when ``WEB_SEARCH_PROVIDER`` names
  them and ``WEB_SEARCH_API_KEY`` is set.

Every request goes through the SSRF guard (``web.fetch.guarded_fetch``). Queries, URLs and
results are never logged; the key travels only in a request header.
"""

from __future__ import annotations

import json
import re
from contextlib import suppress
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Protocol
from urllib.parse import parse_qs, urlencode, urlsplit

from devasya_api.core.config import Settings
from devasya_api.mcp.ssrf import Resolver
from devasya_api.web.fetch import WebFetchError, clip, collapse, guarded_fetch

DDG_URL = "https://html.duckduckgo.com/html/"
TAVILY_URL = "https://api.tavily.com/search"
BRAVE_URL = "https://api.search.brave.com/res/v1/web/search"
MAX_QUERY_CHARS = 400
MAX_SNIPPET_CHARS = 400
_SEARCH_MAX_BYTES = 2_000_000
_TAGS = re.compile(r"<[^>]{0,200}>")


class WebSearchError(Exception):
    """The provider failed. ``reason`` is a fixed code (never the query or a body)."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True, slots=True)
class SearchResult:
    title: str
    url: str
    snippet: str


class WebSearchProvider(Protocol):
    name: str

    async def search(self, query: str, *, max_results: int) -> list[SearchResult]: ...


def clean_query(query: str) -> str:
    return " ".join(query.split())[:MAX_QUERY_CHARS]


def _result(title: str, url: str, snippet: str) -> SearchResult:
    return SearchResult(
        title=clip(" ".join(title.split()), 300) or url,
        url=url,
        snippet=clip(" ".join(snippet.split()), MAX_SNIPPET_CHARS),
    )


def _strip_tags(text: str) -> str:
    return _TAGS.sub("", text)


# --------------------------------------------------------------------------- DuckDuckGo
def decode_result_url(href: str | None) -> str | None:
    """The real target of a DuckDuckGo result link, or ``None`` (ad, internal, not http)."""
    if not href:
        return None
    href = href.strip()
    if href.startswith("//"):
        href = "https:" + href
    elif href.startswith("/"):
        href = "https://duckduckgo.com" + href
    try:
        parts = urlsplit(href)
    except ValueError:
        return None
    host = (parts.hostname or "").lower()
    if host == "duckduckgo.com" or host.endswith(".duckduckgo.com"):
        if parts.path != "/l/":
            return None  # ads (/y.js) and DuckDuckGo's own pages
        target = parse_qs(parts.query).get("uddg")
        if not target:
            return None
        return decode_result_url(target[0]) if target[0].startswith("http") else None
    if parts.scheme not in ("http", "https") or not host:
        return None
    return href


class _DuckDuckGoParser(HTMLParser):
    """Collects ``a.result__a`` (title, link) and ``.result__snippet`` (snippet) in order."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.items: list[tuple[str, str | None, str]] = []  # (title, href, snippet)
        self._ad = False
        self._title: list[str] | None = None
        self._href: str | None = None
        self._snippet: list[str] | None = None
        self._snippet_tag = ""
        self._snippet_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        classes = (values.get("class") or "").split()
        if tag == "div" and "result" in classes:
            self._ad = "result--ad" in classes
        if self._snippet is not None and tag == self._snippet_tag:
            self._snippet_depth += 1
        if tag == "a" and "result__a" in classes:
            self._title, self._href = [], values.get("href")
        elif "result__snippet" in classes and self._snippet is None:
            self._snippet, self._snippet_tag, self._snippet_depth = [], tag, 1

    def handle_endtag(self, tag: str) -> None:
        if tag == "a" and self._title is not None:
            if not self._ad:
                self.items.append(("".join(self._title), self._href, ""))
            self._title, self._href = None, None
        if self._snippet is not None and tag == self._snippet_tag:
            self._snippet_depth -= 1
            if self._snippet_depth == 0:
                if self.items and not self._ad and not self.items[-1][2]:
                    title, href, _ = self.items[-1]
                    self.items[-1] = (title, href, "".join(self._snippet))
                self._snippet = None

    def handle_data(self, data: str) -> None:
        if self._title is not None:
            self._title.append(data)
        if self._snippet is not None:
            self._snippet.append(data)


def parse_duckduckgo_html(html: str, max_results: int = 10) -> list[SearchResult]:
    """Organic results of a DuckDuckGo HTML results page (ads dropped, URLs decoded)."""
    parser = _DuckDuckGoParser()
    with suppress(Exception):  # malformed markup: keep what was parsed
        parser.feed(html)
        parser.close()
    results: list[SearchResult] = []
    seen: set[str] = set()
    for title, href, snippet in parser.items:
        url = decode_result_url(href)
        if url is None or url in seen:
            continue
        seen.add(url)
        results.append(_result(title, url, snippet))
        if len(results) >= max_results:
            break
    return results


class DuckDuckGoProvider:
    name = "duckduckgo"

    def __init__(self, settings: Settings, resolver: Resolver | None = None) -> None:
        self._settings = settings
        self._resolver = resolver

    async def search(self, query: str, *, max_results: int) -> list[SearchResult]:
        try:
            response = await guarded_fetch(
                "POST",
                DDG_URL,
                settings=self._settings,
                timeout=self._settings.web_search_timeout_seconds,
                max_bytes=_SEARCH_MAX_BYTES,
                resolver=self._resolver,
                headers={"Accept": "text/html", "Referer": "https://html.duckduckgo.com/"},
                data={"q": clean_query(query), "kl": "wt-wt"},
            )
        except WebFetchError as exc:
            raise WebSearchError(exc.reason) from None
        if response.status_code != 200:
            # 202 is DuckDuckGo's "unusual traffic" page.
            raise WebSearchError("blocked" if response.status_code == 202 else "provider_error")
        return parse_duckduckgo_html(response.text(), max_results)


# --------------------------------------------------------------------------- keyed APIs
def _json_body(body: bytes) -> object:
    try:
        return json.loads(body)
    except ValueError:
        raise WebSearchError("bad_response") from None


class TavilyProvider:
    name = "tavily"

    def __init__(self, settings: Settings, resolver: Resolver | None = None) -> None:
        self._settings = settings
        self._resolver = resolver

    async def search(self, query: str, *, max_results: int) -> list[SearchResult]:
        key = self._settings.web_search_api_key
        if key is None:
            raise WebSearchError("not_configured")
        try:
            response = await guarded_fetch(
                "POST",
                TAVILY_URL,
                settings=self._settings,
                timeout=self._settings.web_search_timeout_seconds,
                max_bytes=_SEARCH_MAX_BYTES,
                resolver=self._resolver,
                headers={
                    "Authorization": f"Bearer {key.get_secret_value()}",
                    "Accept": "application/json",
                },
                json={
                    "query": clean_query(query),
                    "max_results": max_results,
                    "search_depth": "basic",
                },
            )
        except WebFetchError as exc:
            raise WebSearchError(exc.reason) from None
        if response.status_code != 200:
            raise WebSearchError("provider_error")
        return parse_tavily(_json_body(response.body), max_results)


def parse_tavily(body: object, max_results: int) -> list[SearchResult]:
    items = body.get("results") if isinstance(body, dict) else None
    results: list[SearchResult] = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        url = item.get("url")
        if not isinstance(url, str) or decode_result_url(url) is None:
            continue
        results.append(
            _result(str(item.get("title") or ""), url, collapse(str(item.get("content") or "")))
        )
    return results[:max_results]


class BraveProvider:
    name = "brave"

    def __init__(self, settings: Settings, resolver: Resolver | None = None) -> None:
        self._settings = settings
        self._resolver = resolver

    async def search(self, query: str, *, max_results: int) -> list[SearchResult]:
        key = self._settings.web_search_api_key
        if key is None:
            raise WebSearchError("not_configured")
        url = f"{BRAVE_URL}?{urlencode({'q': clean_query(query), 'count': max_results})}"
        try:
            response = await guarded_fetch(
                "GET",
                url,
                settings=self._settings,
                timeout=self._settings.web_search_timeout_seconds,
                max_bytes=_SEARCH_MAX_BYTES,
                resolver=self._resolver,
                headers={
                    "X-Subscription-Token": key.get_secret_value(),
                    "Accept": "application/json",
                },
            )
        except WebFetchError as exc:
            raise WebSearchError(exc.reason) from None
        if response.status_code != 200:
            raise WebSearchError("provider_error")
        return parse_brave(_json_body(response.body), max_results)


def parse_brave(body: object, max_results: int) -> list[SearchResult]:
    web = body.get("web") if isinstance(body, dict) else None
    items = web.get("results") if isinstance(web, dict) else None
    results: list[SearchResult] = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        url = item.get("url")
        if not isinstance(url, str) or decode_result_url(url) is None:
            continue
        title = _strip_tags(str(item.get("title") or ""))
        results.append(_result(title, url, _strip_tags(str(item.get("description") or ""))))
    return results[:max_results]


class GroqBrowserSearchProvider:
    """Groq's built-in ``browser_search`` tool on a gpt-oss model, used only for the result
    list (titles, urls, snippets); Devasya writes and cites the answer itself."""

    name = "groq"

    def __init__(self, settings: Settings, resolver: Resolver | None = None) -> None:
        self._settings = settings
        self._resolver = resolver

    async def search(self, query: str, *, max_results: int) -> list[SearchResult]:
        key = self._settings.llm_api_key
        if key is None or not key.get_secret_value():
            raise WebSearchError("not_configured")
        base = (self._settings.llm_base_url or GROQ_BASE_URL).rstrip("/")
        try:
            response = await guarded_fetch(
                "POST",
                f"{base}/chat/completions",
                settings=self._settings,
                timeout=search_timeout(self._settings),
                max_bytes=4_000_000,
                resolver=self._resolver,
                headers={
                    "Authorization": f"Bearer {key.get_secret_value()}",
                    "Accept": "application/json",
                },
                json={
                    "model": self._settings.web_search_groq_model,
                    "messages": [
                        {
                            "role": "user",
                            "content": "Search the web for: "
                            + clean_query(query)
                            + "\nReply with one word: done.",
                        }
                    ],
                    "tools": [{"type": "browser_search"}],
                    "tool_choice": "required",
                    "temperature": 0,
                    "max_tokens": 300,
                },
            )
        except WebFetchError as exc:
            raise WebSearchError(exc.reason) from None
        if response.status_code == 429:
            raise WebSearchError("rate_limited")
        if response.status_code != 200:
            raise WebSearchError("provider_error")
        return parse_groq_browser_search(_json_body(response.body), max_results)


GROQ_BASE_URL = "https://api.groq.com/openai/v1"


def parse_groq_browser_search(body: object, max_results: int) -> list[SearchResult]:
    """``choices[0].message.executed_tools[*].search_results.results`` -> results (deduped)."""
    results: list[SearchResult] = []
    seen: set[str] = set()
    choices = body.get("choices") if isinstance(body, dict) else None
    message = choices[0].get("message") if isinstance(choices, list) and choices else None
    tools = message.get("executed_tools") if isinstance(message, dict) else None
    for tool in tools if isinstance(tools, list) else []:
        found = tool.get("search_results") if isinstance(tool, dict) else None
        items = found.get("results") if isinstance(found, dict) else None
        for item in items if isinstance(items, list) else []:
            if not isinstance(item, dict):
                continue
            url = item.get("url")
            if not isinstance(url, str) or decode_result_url(url) is None:
                continue
            key = url.rstrip("/").lower()
            if key in seen:
                continue
            seen.add(key)
            results.append(
                _result(str(item.get("title") or ""), url, collapse(str(item.get("content") or "")))
            )
    return results[:max_results]


# --------------------------------------------------------------------------- configuration
GROQ_SEARCH_TIMEOUT_S = 15.0  # the hosted browser tool searches and reads: ~4-8 s typical


def search_timeout(settings: Settings) -> float:
    if effective_provider(settings) == "groq":
        return max(settings.web_search_timeout_seconds, GROQ_SEARCH_TIMEOUT_S)
    return settings.web_search_timeout_seconds


def effective_provider(settings: Settings) -> str:
    if settings.web_search_provider != "auto":
        return settings.web_search_provider
    return "groq" if settings.llm_provider == "groq" else "duckduckgo"


def provider_problem(settings: Settings) -> str | None:
    """Why the configured provider cannot run (a fixed code), or ``None``."""
    provider = effective_provider(settings)
    if provider == "disabled":
        return "web_search_disabled"
    if provider in ("tavily", "brave") and (
        settings.web_search_api_key is None or not settings.web_search_api_key.get_secret_value()
    ):
        return "web_search_not_configured"
    if provider == "groq" and (
        settings.llm_api_key is None or not settings.llm_api_key.get_secret_value()
    ):
        return "web_search_not_configured"
    return None


def build_search_provider(
    settings: Settings, resolver: Resolver | None = None
) -> WebSearchProvider | None:
    if provider_problem(settings) is not None:
        return None
    provider = effective_provider(settings)
    if provider == "tavily":
        return TavilyProvider(settings, resolver)
    if provider == "brave":
        return BraveProvider(settings, resolver)
    if provider == "groq":
        return GroqBrowserSearchProvider(settings, resolver)
    return DuckDuckGoProvider(settings, resolver)
