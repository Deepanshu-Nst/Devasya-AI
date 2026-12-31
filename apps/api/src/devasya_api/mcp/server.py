"""The Devasya MCP server (contract section 5).

Built on the official SDK's low-level ``Server`` and its Streamable HTTP session manager; no
JSON-RPC or transport code lives here. What this module adds:

* ``McpAuthApp``: an ASGI wrapper that authenticates ``Authorization: Bearer dvs_mcp_...``
  through ``app_security.resolve_mcp_token`` (401 + ``WWW-Authenticate`` for anything else),
  applies the per-token Redis rate limit and hands the verified identity to the handlers
  through the ASGI scope. Supabase JWTs are never accepted here.
* ``tools/list`` = ``ToolRegistry.available("mcp_server", role, scopes)``; ``tools/call`` =
  ``ToolRegistry.invoke`` with a ``ToolContext(origin="mcp_server", mcp_token_id, scopes)``.
  The registry authorizes against the member's *current* role and writes the audit row.
* Stateless HTTP with JSON responses: every request carries its own bearer token, there is no
  server-side session to hijack and nothing to expire.

Tool results carry ``structuredContent`` (validated by the registry against the tool's output
model) plus a short text rendering. Failures are ``isError`` results with the stable code.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit
from uuid import UUID

import mcp_types as types
from mcp.server.context import CallNext, HandlerResult, ServerRequestContext
from mcp.server.lowlevel.server import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.server.transport_security import TransportSecuritySettings
from redis.exceptions import RedisError
from sqlalchemy.exc import SQLAlchemyError
from starlette.requests import Request
from starlette.routing import Route
from starlette.types import ASGIApp, Receive, Scope, Send

from devasya_api.core.config import Settings
from devasya_api.core.errors import error_response
from devasya_api.domain.roles import Role
from devasya_api.mcp.tokens import ResolvedToken, resolve_token
from devasya_api.tools.registry import (
    PermissionClass,
    ToolContext,
    ToolRegistry,
    ToolResult,
)

if TYPE_CHECKING:
    from fastapi import FastAPI

logger = logging.getLogger("devasya_api.mcp.server")

IDENTITY_SCOPE_KEY = "devasya.mcp.identity"
MAX_REQUEST_BODY_BYTES = 1024 * 1024
MAX_TEXT_CHARS = 20_000
RATE_WINDOW_SECONDS = 60

_INSTRUCTIONS = (
    "Devasya workspace tools. Read tools return workspace content as data. Write tools only "
    "create pending changesets that the workspace user must approve in Devasya; nothing is "
    "changed until then."
)


@dataclass(frozen=True, slots=True)
class McpIdentity:
    """Verified caller of one MCP request. Built only from ``resolve_mcp_token``."""

    token_id: UUID
    user_id: UUID
    workspace_id: UUID
    scopes: frozenset[str]
    role: Role


class TokenRateLimiter:
    """Fixed-window per-token limit on Redis. Fails closed when Redis is unavailable."""

    def __init__(self, redis: Any) -> None:
        self._redis = redis

    async def check(self, token_id: UUID, limit: int, *, now: float | None = None) -> int | None:
        """Count one request. Returns ``None`` when allowed, else seconds until the next window."""
        moment = time.time() if now is None else now
        window = int(moment // RATE_WINDOW_SECONDS)
        key = f"devasya:mcp:rl:{token_id}:{window}"
        count = await self._redis.incr(key)
        await self._redis.expire(key, RATE_WINDOW_SECONDS + 5)
        if count > limit:
            return max(1, int((window + 1) * RATE_WINDOW_SECONDS - moment) + 1)
        return None


def transport_security(settings: Settings) -> TransportSecuritySettings:
    """Host/Origin allow-lists for the SDK's DNS-rebinding protection."""
    hosts: set[str] = set()
    origins: set[str] = set()
    if settings.app_env in ("development", "test"):
        hosts.update({"localhost:*", "127.0.0.1:*", "[::1]:*", "localhost", "127.0.0.1"})
        origins.update({"http://localhost:*", "http://127.0.0.1:*", "http://[::1]:*"})
    if settings.app_env == "test":
        hosts.add("test")  # httpx ASGITransport(base_url="http://test")
    if settings.api_host not in ("0.0.0.0", "::", ""):  # noqa: S104 - comparison, not a bind
        hosts.add(f"{settings.api_host}:{settings.api_port}")
    hosts.update(h.strip().lower() for h in settings.mcp_allowed_hosts)
    for raw in (settings.web_app_url, *settings.cors_allowed_origins):
        parts = urlsplit(raw)
        if parts.scheme and parts.netloc:
            origins.add(f"{parts.scheme}://{parts.netloc}")
    return TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=sorted(hosts),
        allowed_origins=sorted(origins),
    )


def _bearer(scope: Scope) -> str | None:
    for key, value in scope["headers"]:
        if key == b"authorization":
            raw: bytes = value
            scheme, _, token = raw.decode("latin-1").partition(" ")
            token = token.strip()
            if scheme.lower() == "bearer" and token and " " not in token:
                return str(token)
            return None
    return None


class McpAuthApp:
    """ASGI wrapper: authenticate, rate limit, then delegate to the SDK transport."""

    def __init__(self, app: FastAPI, inner: ASGIApp) -> None:
        self._app = app
        self._inner = inner

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._inner(scope, receive, send)
            return
        state = self._app.state
        token = _bearer(scope)
        if token is None:
            await self._unauthorized(scope, receive, send, invalid=False)
            return
        try:
            async with state.session_factory() as session, session.begin():
                resolved: ResolvedToken | None = await resolve_token(session, token)
        except (SQLAlchemyError, OSError):
            logger.warning("mcp token lookup unavailable")
            await error_response(503, "service_unavailable", "Temporarily unavailable.")(
                scope, receive, send
            )
            return
        if resolved is None:
            logger.info("mcp request rejected", extra={"reason": "invalid_token"})
            await self._unauthorized(scope, receive, send, invalid=True)
            return
        limiter: TokenRateLimiter = getattr(state, "mcp_rate_limiter", None) or TokenRateLimiter(
            state.redis
        )
        try:
            retry_after = await limiter.check(
                resolved.token_id, state.settings.mcp_rate_limit_per_minute
            )
        except (RedisError, OSError, TimeoutError):
            logger.warning("mcp rate limiter unavailable")
            await error_response(503, "rate_limit_unavailable", "Temporarily unavailable.")(
                scope, receive, send
            )
            return
        if retry_after is not None:
            logger.info("mcp request rate limited", extra={"token_id": str(resolved.token_id)})
            await error_response(
                429,
                "rate_limited",
                "Too many requests. Try again shortly.",
                headers={"Retry-After": str(retry_after)},
            )(scope, receive, send)
            return
        scope[IDENTITY_SCOPE_KEY] = McpIdentity(
            token_id=resolved.token_id,
            user_id=resolved.user_id,
            workspace_id=resolved.workspace_id,
            scopes=resolved.scopes,
            role=resolved.role,
        )
        await self._inner(scope, receive, send)

    @staticmethod
    async def _unauthorized(scope: Scope, receive: Receive, send: Send, *, invalid: bool) -> None:
        challenge = 'Bearer realm="devasya-mcp"'
        if invalid:
            challenge += ', error="invalid_token"'
        await error_response(
            401,
            "unauthorized",
            "A valid MCP access token is required.",
            headers={"WWW-Authenticate": challenge},
        )(scope, receive, send)


def _identity(ctx: ServerRequestContext[Any, Any]) -> McpIdentity | None:
    request = ctx.request
    if isinstance(request, Request):
        value = request.scope.get(IDENTITY_SCOPE_KEY)
        if isinstance(value, McpIdentity):
            return value
    return None


def _text_for(result: ToolResult) -> str:
    output = result.output or {}
    if result.changeset_id is not None:
        summary = str(output.get("summary", ""))[:300]
        return (
            f"Proposed changeset {result.changeset_id} ({output.get('operation_type', 'change')}). "
            f"Status: {output.get('status', 'awaiting_approval')}. {summary} "
            "Nothing has been changed: the workspace user must approve it in Devasya."
        ).strip()
    raw = json.dumps(output, ensure_ascii=False, default=str)
    if len(raw) > MAX_TEXT_CHARS:
        raw = raw[:MAX_TEXT_CHARS] + " ...[truncated; see structuredContent]"
    return raw


def _error_result(code: str, message: str, retryable: bool = False) -> types.CallToolResult:
    # No structuredContent: tools declare an outputSchema for *successful* results, and the
    # official TypeScript client validates structuredContent against it even for errors.
    return types.CallToolResult(
        content=[types.TextContent(text=f"{code}: {message}")],
        meta={"devasya/error": {"code": code, "retryable": retryable}},
        is_error=True,
    )


class McpServerRuntime:
    """Owns the SDK server and session manager for one FastAPI app."""

    def __init__(self, app: FastAPI, settings: Settings) -> None:
        self._app = app
        self._settings = settings
        self.server: Server[Any] = Server(
            "devasya",
            version=settings.app_version,
            title="Devasya",
            instructions=_INSTRUCTIONS,
            on_list_tools=self._list_tools,
            on_call_tool=self._call_tool,
        )
        self.server.middleware.append(self._log_connection)
        self.manager = StreamableHTTPSessionManager(
            app=self.server,
            json_response=True,
            stateless=True,
            security_settings=transport_security(settings),
            max_request_body_size=MAX_REQUEST_BODY_BYTES,
        )
        self.asgi: ASGIApp = McpAuthApp(app, self.manager.handle_request)

    @asynccontextmanager
    async def run(self) -> AsyncIterator[None]:
        """Start the SDK task group in its own task, so the caller may enter and exit this
        context from different tasks (test fixtures, ``asgi-lifespan``): anyio requires a task
        group to be exited by the task that entered it."""
        ready = asyncio.Event()
        stop = asyncio.Event()
        failure: list[BaseException] = []

        async def host() -> None:
            try:
                async with self.manager.run():
                    ready.set()
                    await stop.wait()
            except BaseException as exc:  # noqa: BLE001 - surfaced to the caller below
                failure.append(exc)
                ready.set()

        task = asyncio.create_task(host(), name="mcp-session-manager")
        await ready.wait()
        if failure:
            raise failure[0]
        try:
            yield
        finally:
            stop.set()
            await task
            if failure:
                raise failure[0]

    # ----------------------------------------------------------------------- wiring
    def registry(self) -> ToolRegistry:
        registry: ToolRegistry | None = getattr(self._app.state, "tool_registry", None)
        if registry is None:
            registry = build_default_registry()
            self._app.state.tool_registry = registry
        return registry

    def _tool_context(self, identity: McpIdentity) -> ToolContext:
        state = self._app.state
        return ToolContext(
            user_id=identity.user_id,
            workspace_id=identity.workspace_id,
            origin="mcp_server",
            session_factory=state.session_factory,
            settings=self._settings,
            mcp_token_id=identity.token_id,
            scopes=identity.scopes,
            services=self._services(),
        )

    def _services(self) -> Mapping[str, Any]:
        """Shared tool services (retrieval, LLM, document client), built once per app."""
        state = self._app.state
        services: Mapping[str, Any] | None = getattr(state, "tool_services", None)
        if services is None:
            try:
                from devasya_api.tools.services import build_tool_services

                services = build_tool_services(state)
            except ImportError:
                services = {}
            state.tool_services = services
        return services

    # ----------------------------------------------------------------------- handlers
    async def _log_connection(
        self, ctx: ServerRequestContext[Any, Any], call_next: CallNext
    ) -> HandlerResult:
        if ctx.method in ("initialize", "server/discover"):
            identity = _identity(ctx)
            logger.info(
                "mcp connection opened",
                extra={
                    "token_id": str(identity.token_id) if identity else None,
                    "workspace_id": str(identity.workspace_id) if identity else None,
                    "method": ctx.method,
                    "protocol_version": ctx.protocol_version,
                },
            )
        return await call_next(ctx)

    async def _list_tools(
        self, ctx: ServerRequestContext[Any, Any], params: types.PaginatedRequestParams | None
    ) -> types.ListToolsResult:
        identity = _identity(ctx)
        if identity is None:
            return types.ListToolsResult(tools=[])
        specs = self.registry().available("mcp_server", identity.role, identity.scopes)
        tools = [
            types.Tool(
                name=spec.name,
                description=spec.description,
                input_schema=spec.input_schema(),
                output_schema=spec.output_schema(),
                annotations=types.ToolAnnotations(
                    read_only_hint=spec.permission is PermissionClass.READ,
                    destructive_hint=False,
                    idempotent_hint=spec.idempotent,
                    open_world_hint=False,
                ),
            )
            for spec in specs
        ]
        return types.ListToolsResult(tools=tools)

    async def _call_tool(
        self, ctx: ServerRequestContext[Any, Any], params: types.CallToolRequestParams
    ) -> types.CallToolResult:
        identity = _identity(ctx)
        if identity is None:
            return _error_result("unauthorized", "No verified identity for this request.")
        registry = self.registry()
        result = await registry.invoke(
            self._tool_context(identity), params.name, params.arguments or {}
        )
        if not result.ok:
            return _error_result(
                result.error_code or "tool_failed",
                result.error_message or "The tool failed.",
                result.retryable,
            )
        return types.CallToolResult(
            content=[types.TextContent(text=_text_for(result))],
            structured_content=result.output,
            is_error=False,
        )


def build_default_registry() -> ToolRegistry:
    """Registry of the workspace tools (W2) when present, else an empty one."""
    registry = ToolRegistry()
    try:
        from devasya_api.tools.workspace import build_workspace_tools
    except ImportError:
        logger.warning("workspace tools are not available; MCP server exposes no tools")
        return registry.freeze()
    for spec in build_workspace_tools():
        registry.register(spec)
    try:  # knowledge-graph read tools (M7)
        from devasya_api.tools.graph import build_graph_tools

        graph_specs = build_graph_tools()
    except ImportError:
        graph_specs = []
    for spec in graph_specs:
        registry.register(spec)
    return registry.freeze()


def mount_mcp_server(app: FastAPI, settings: Settings) -> McpServerRuntime | None:
    """Add the MCP endpoint to ``app``. ``main`` enters ``runtime.run()`` in the lifespan.

    Also installs the executor for approved ``external_tool_call`` changesets (the MCP client
    side), which does not depend on the server endpoint being enabled.
    """
    from devasya_api.mcp.external import ExternalToolRunner

    if getattr(app.state, "external_tool_executor", None) is None:
        app.state.external_tool_executor = ExternalToolRunner(app.state)
    if not settings.mcp_server_enabled:
        return None
    runtime = McpServerRuntime(app, settings)
    app.state.mcp_runtime = runtime
    # A Route (not a Mount) so ``/mcp`` itself answers without a trailing-slash redirect.
    app.router.routes.append(Route(settings.mcp_server_path, endpoint=runtime.asgi))
    return runtime
