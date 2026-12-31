"""Network side of the MCP client: connect, discover, call (contract section 6).

Only the official SDK client is used (``mcp.Client`` over ``streamable_http_client``), handed an
httpx2 client built on ``ssrf.PinnedTransport``. Each operation opens its own connection to the
validated address and closes it afterwards; no connection outlives a call.

Failures are reported as ``McpClientError`` with a stable ``code`` (never the remote message:
it is attacker-controlled text and may echo credentials or internal addresses).
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any, Final

import anyio
import httpx2
import mcp_types as types
from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError
from mcp import Client, MCPError
from mcp.client.streamable_http import streamable_http_client

from devasya_api.core.config import Settings
from devasya_api.mcp.ssrf import (
    PinnedTransport,
    RedirectBlockedError,
    ResponseTooLargeError,
    UrlNotAllowedError,
    ValidatedTarget,
)

MAX_TOOL_DESCRIPTION = 2000
MAX_TOOL_TITLE = 200
MAX_SCHEMA_BYTES = 32768
MAX_ANNOTATIONS_BYTES = 4096
MAX_LIST_PAGES: Final = 20
_TOOL_NAME = re.compile(r"[A-Za-z0-9_.-]{1,128}")
# Total bytes any single HTTP response may carry (list pages and results are smaller).
MIN_RESPONSE_CAP: Final = 1024 * 1024


class McpClientError(Exception):
    """An external MCP operation failed. ``code`` is client-safe; the message never is."""

    def __init__(self, code: str, *, retryable: bool = False) -> None:
        super().__init__(code)
        self.code = code
        self.retryable = retryable


class _Incidents(httpx2.AsyncBaseTransport):
    """Wraps the pinned transport and remembers *why* a request failed.

    The SDK turns transport failures into generic JSON-RPC errors; recording the cause here
    lets callers report ``auth_failed`` or ``response_too_large`` precisely.
    """

    def __init__(self, inner: PinnedTransport) -> None:
        self._inner = inner
        self.code: str | None = None

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        try:
            response = await self._inner.handle_async_request(request)
        except RedirectBlockedError:
            self.code = self.code or "redirect_blocked"
            raise
        except ResponseTooLargeError:
            self.code = self.code or "response_too_large"
            raise
        except httpx2.TimeoutException:
            self.code = self.code or "timeout"
            raise
        except httpx2.ConnectError:
            self.code = self.code or "connect_failed"
            raise
        except httpx2.TransportError:
            self.code = self.code or "server_disconnected"
            raise
        if response.status_code in (401, 403):
            self.code = self.code or "auth_failed"
        elif response.status_code == 429:
            self.code = self.code or "remote_rate_limited"
        return response

    async def aclose(self) -> None:
        await self._inner.aclose()


@dataclass(slots=True)
class _Session:
    client: Client
    incidents: _Incidents


def build_headers(auth_type: str, header_name: str | None, secret: str | None) -> dict[str, str]:
    if auth_type == "bearer" and secret:
        return {"Authorization": f"Bearer {secret}"}
    if auth_type == "header" and secret and header_name:
        return {header_name: secret}
    return {}


def response_cap(settings: Settings) -> int:
    return max(MIN_RESPONSE_CAP, settings.mcp_client_max_result_bytes * 4)


@asynccontextmanager
async def open_session(
    target: ValidatedTarget, headers: Mapping[str, str], settings: Settings
) -> AsyncIterator[_Session]:
    """Connect (initialize or discover) with the pinned transport. Raises ``McpClientError``."""
    timeout = settings.mcp_client_timeout_seconds
    incidents = _Incidents(PinnedTransport(target, max_response_bytes=response_cap(settings)))
    http = httpx2.AsyncClient(
        transport=incidents,
        headers={**headers, "User-Agent": f"devasya-mcp-client/{settings.app_version}"},
        timeout=httpx2.Timeout(timeout),
        follow_redirects=False,
        trust_env=False,
    )
    try:
        async with http:
            client = Client(
                streamable_http_client(target.url, http_client=http, terminate_on_close=True),
                read_timeout_seconds=timeout,
                cache=None,
            )
            async with client:
                yield _Session(client, incidents)
    except McpClientError:
        raise
    except BaseException as exc:
        if isinstance(exc, anyio.get_cancelled_exc_class() | KeyboardInterrupt | SystemExit):
            raise
        raise McpClientError(classify_failure(exc, incidents.code)) from None


def _leaves(exc: BaseException) -> list[BaseException]:
    if isinstance(exc, BaseExceptionGroup):
        found: list[BaseException] = []
        for inner in exc.exceptions:
            found.extend(_leaves(inner))
        return found
    return [exc]


def classify_failure(exc: BaseException, incident: str | None = None) -> str:
    """Map an exception (or exception group) to a stable error code."""
    if incident is not None:
        return incident
    for leaf in _leaves(exc):
        if isinstance(leaf, McpClientError):  # raised inside the SDK's task group
            return leaf.code
        if isinstance(leaf, UrlNotAllowedError):
            return "url_not_allowed"
        if isinstance(leaf, ResponseTooLargeError):
            return "response_too_large"
        if isinstance(leaf, RedirectBlockedError):
            return "redirect_blocked"
        if isinstance(leaf, TimeoutError | httpx2.TimeoutException):
            return "timeout"
        if isinstance(leaf, httpx2.ConnectError):
            return "connect_failed"
        if isinstance(leaf, httpx2.TransportError):
            return "server_disconnected"
        if isinstance(leaf, MCPError):
            if leaf.code == types.REQUEST_TIMEOUT:
                return "timeout"
            if leaf.code == types.CONNECTION_CLOSED:
                return "server_disconnected"
            return "protocol_error"
        if isinstance(leaf, RuntimeError) and str(leaf).startswith("Invalid structured content"):
            # The SDK validated the result against the tool's outputSchema and refused it.
            return "invalid_tool_output"
    return "connection_failed"


# --------------------------------------------------------------------------- discovery
@dataclass(frozen=True, slots=True)
class DiscoveredTool:
    name: str
    title: str | None
    description: str
    input_schema: dict[str, Any]
    output_schema: dict[str, Any] | None
    annotations: dict[str, Any]
    schema_hash: bytes


@dataclass(slots=True)
class DiscoveryResult:
    protocol_version: str
    server_name: str | None
    server_version: str | None
    tools: list[DiscoveredTool] = field(default_factory=list)
    skipped: int = 0


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _size(value: object) -> int:
    return len(_canonical(value).encode())


def tool_hash(
    name: str,
    title: str | None,
    description: str,
    input_schema: dict[str, Any],
    output_schema: dict[str, Any] | None,
    annotations: dict[str, Any],
) -> bytes:
    """Fingerprint of everything the model sees about a tool, including its description."""
    payload = _canonical([name, title, description, input_schema, output_schema, annotations])
    return hashlib.sha256(payload.encode()).digest()


def _valid_schema(schema: object) -> bool:
    if not isinstance(schema, dict):
        return False
    try:
        Draft202012Validator.check_schema(schema)
    except SchemaError:
        return False
    return True


def sanitize_tool(tool: types.Tool) -> DiscoveredTool | None:
    """Bound and validate one advertised tool. ``None``: not storable (counted as skipped)."""
    if not _TOOL_NAME.fullmatch(tool.name):
        return None
    schema = tool.input_schema
    if not _valid_schema(schema) or _size(schema) > MAX_SCHEMA_BYTES:
        return None
    output = tool.output_schema
    if output is not None and (not _valid_schema(output) or _size(output) > MAX_SCHEMA_BYTES):
        return None
    annotations: dict[str, Any] = {}
    if tool.annotations is not None:
        annotations = tool.annotations.model_dump(by_alias=True, exclude_none=True)
        if _size(annotations) > MAX_ANNOTATIONS_BYTES:
            annotations = {}
    title = (tool.title or None) if tool.title is None else tool.title[:MAX_TOOL_TITLE]
    description = _clean_text((tool.description or "")[:MAX_TOOL_DESCRIPTION])
    return DiscoveredTool(
        name=tool.name,
        title=_clean_text(title) if title else None,
        description=description,
        input_schema=schema,
        output_schema=output,
        annotations=annotations,
        schema_hash=tool_hash(tool.name, title, description, schema, output, annotations),
    )


_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def _clean_text(value: str) -> str:
    return _CONTROL.sub("", value)


async def discover_tools(
    target: ValidatedTarget, headers: Mapping[str, str], settings: Settings
) -> DiscoveryResult:
    """Connect, initialize and list tools (paginated, bounded by ``MCP_CLIENT_MAX_TOOLS``)."""
    total = settings.mcp_client_timeout_seconds * 3
    try:
        with anyio.fail_after(total):
            async with open_session(target, headers, settings) as session:
                client = session.client
                info = client.server_info
                result = DiscoveryResult(
                    protocol_version=client.protocol_version,
                    server_name=_clean_text(info.name)[:100] if info else None,
                    server_version=_clean_text(info.version)[:50]
                    if info and info.version
                    else None,
                )
                cursor: str | None = None
                seen: set[str] = set()
                for _ in range(MAX_LIST_PAGES):
                    try:
                        page = await client.list_tools(cursor=cursor)
                    except Exception as exc:  # noqa: BLE001 - classified into a stable code
                        raise McpClientError(
                            classify_failure(exc, session.incidents.code)
                        ) from None
                    for tool in page.tools:
                        if tool.name in seen:
                            result.skipped += 1
                            continue
                        seen.add(tool.name)
                        if len(result.tools) >= settings.mcp_client_max_tools:
                            result.skipped += 1
                            continue
                        stored = sanitize_tool(tool)
                        if stored is None:
                            result.skipped += 1
                        else:
                            result.tools.append(stored)
                    cursor = page.next_cursor
                    if not cursor:
                        break
                return result
    except TimeoutError:
        raise McpClientError("timeout") from None


# --------------------------------------------------------------------------- calling
@dataclass(slots=True)
class RemoteCallResult:
    is_error: bool
    text: str
    structured: Any
    blocks: int
    raw_bytes: int
    non_text_blocks: list[str] = field(default_factory=list)


async def call_remote_tool(
    target: ValidatedTarget,
    headers: Mapping[str, str],
    settings: Settings,
    name: str,
    arguments: dict[str, Any],
) -> RemoteCallResult:
    """One ``tools/call`` on a fresh pinned connection. Never retried."""
    total = settings.mcp_client_timeout_seconds * 2
    try:
        with anyio.fail_after(total):
            async with open_session(target, headers, settings) as session:
                try:
                    result = await session.client.call_tool(name, arguments)
                except Exception as exc:  # noqa: BLE001 - classified into a stable code
                    raise McpClientError(classify_failure(exc, session.incidents.code)) from None
    except TimeoutError:
        raise McpClientError("timeout") from None
    return _summarize(result)


def _summarize(result: types.CallToolResult) -> RemoteCallResult:
    texts: list[str] = []
    others: list[str] = []
    for block in result.content:
        if isinstance(block, types.TextContent):
            texts.append(_clean_text(block.text))
        else:
            others.append(str(getattr(block, "type", "unknown"))[:32])
    raw = result.model_dump(by_alias=True, mode="json", exclude_none=True)
    return RemoteCallResult(
        is_error=bool(result.is_error),
        text="\n".join(texts),
        structured=result.structured_content,
        blocks=len(result.content),
        raw_bytes=_size(raw),
        non_text_blocks=others,
    )
