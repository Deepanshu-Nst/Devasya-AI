"""Search the web and read the top pages, within a fixed time budget.

``WebSearcher.run`` returns numbered sources ``W1..Wn`` for the Ask prompt: the top
``WEB_SEARCH_FETCH_PAGES`` result pages are fetched in parallel (each with its own deadline,
all of them within ``WEB_FETCH_TOTAL_SECONDS``); a page that is slow, refused or not text
falls back to its search snippet. It never raises: failures become ``status="failed"``.

Only counts are logged, never the query, URLs or text.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Literal, Protocol

from devasya_api.core.config import Settings
from devasya_api.mcp.ssrf import Resolver
from devasya_api.web.fetch import fetch_page_text
from devasya_api.web.search import (
    SearchResult,
    WebSearchError,
    WebSearchProvider,
    build_search_provider,
    search_timeout,
)

logger = logging.getLogger("devasya_api.web")

WebSearchStatus = Literal["ok", "empty", "failed", "unavailable"]
PageFetcher = Callable[[str], Awaitable[tuple[str, str] | None]]


@dataclass(frozen=True, slots=True)
class WebSource:
    ref: str  # "W1"
    title: str
    url: str
    snippet: str
    # What the model reads: the page text when it was fetched, else the snippet.
    text: str


@dataclass(frozen=True, slots=True)
class WebSearchOutcome:
    status: WebSearchStatus
    provider: str
    sources: list[WebSource] = field(default_factory=list)
    pages_read: int = 0
    reason: str | None = None  # fixed code when failed/unavailable


class WebSearch(Protocol):
    """What Ask needs (``app.state.web_search``; tests inject a fake)."""

    provider: str

    async def run(self, query: str) -> WebSearchOutcome: ...


class WebSearcher:
    def __init__(
        self,
        provider: WebSearchProvider,
        settings: Settings,
        *,
        fetch_page: PageFetcher | None = None,
        resolver: Resolver | None = None,
    ) -> None:
        self.provider = provider.name
        self._provider = provider
        self._settings = settings
        self._fetch_page = fetch_page or (lambda url: fetch_page_text(url, settings, resolver))

    async def run(self, query: str) -> WebSearchOutcome:
        started = time.perf_counter()
        settings = self._settings
        try:
            results = await asyncio.wait_for(
                self._provider.search(query, max_results=settings.web_search_max_results),
                timeout=search_timeout(settings) + 1.0,
            )
        except (WebSearchError, TimeoutError) as exc:
            reason = exc.reason if isinstance(exc, WebSearchError) else "timeout"
            self._log("failed", 0, 0, started, reason)
            return WebSearchOutcome("failed", self.provider, reason=reason)
        except Exception as exc:  # noqa: BLE001 - web search must never break an answer
            self._log("failed", 0, 0, started, type(exc).__name__)
            return WebSearchOutcome("failed", self.provider, reason="internal_error")
        results = results[: settings.web_search_max_results]
        if not results:
            self._log("empty", 0, 0, started)
            return WebSearchOutcome("empty", self.provider)
        pages = await self._read_pages(results[: settings.web_search_fetch_pages])
        sources: list[WebSource] = []
        for index, result in enumerate(results):
            page = pages.get(index)
            text = page[1] if page and page[1] else result.snippet
            if not text:
                text = result.title
            sources.append(
                WebSource(
                    ref=f"W{index + 1}",
                    title=result.title or (page[0] if page else "") or result.url,
                    url=result.url,
                    snippet=result.snippet,
                    text=text,
                )
            )
        read = sum(1 for page in pages.values() if page and page[1])
        self._log("ok", len(sources), read, started)
        return WebSearchOutcome("ok", self.provider, sources, pages_read=read)

    async def _read_pages(self, results: list[SearchResult]) -> dict[int, tuple[str, str] | None]:
        if not results:
            return {}
        tasks = {
            asyncio.ensure_future(self._fetch_quietly(result.url)): index
            for index, result in enumerate(results)
        }
        done, pending = await asyncio.wait(tasks, timeout=self._settings.web_fetch_total_seconds)
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        return {tasks[task]: task.result() for task in done if not task.cancelled()}

    async def _fetch_quietly(self, url: str) -> tuple[str, str] | None:
        try:
            return await self._fetch_page(url)
        except Exception:  # noqa: BLE001 - one bad page must not lose the others
            return None

    def _log(
        self, status: str, results: int, pages: int, started: float, reason: str | None = None
    ) -> None:
        logger.info(
            "web search finished",
            extra={
                "provider": self.provider,
                "status": status,
                "results": results,
                "pages_read": pages,
                "reason": reason,
                "ms": round((time.perf_counter() - started) * 1000, 1),
            },
        )


def build_web_search(settings: Settings) -> WebSearch | None:
    """The configured searcher, or ``None`` (disabled, or a keyed provider without a key)."""
    provider = build_search_provider(settings)
    return WebSearcher(provider, settings) if provider is not None else None
