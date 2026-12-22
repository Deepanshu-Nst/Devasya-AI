"""Central typed tool registry shared by the agent runtime, the Devasya MCP server and voice.

Contract: docs/architecture/m4-m5-integration-contract.md section 2 and
docs/architecture/agent-tools-and-permissions.md.

Every tool declares its input/output models, permission class, minimum workspace role,
timeout, idempotency behaviour and whether it needs approval. ``ToolRegistry.invoke`` is the
only way to run a tool: it validates input (unknown fields rejected), checks the caller's
origin, scopes and *current* role, enforces the timeout, validates the output, and writes a
``tool_invocations`` audit row. Handlers run with the initiating user's identity: they get a
``ToolContext`` whose ``tenant()`` opens an RLS transaction as that user, never anything
more privileged.

Administrative tools (members, invitations, roles, credentials) are never registered for the
``agent``, ``mcp_server`` or ``voice`` origins. There is no SQL, shell, file or environment
tool, and none may be added.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy import insert, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.sql import func

from devasya_api.core.config import Settings
from devasya_api.db.models import Membership, ToolInvocation
from devasya_api.db.rls import set_request_context
from devasya_api.domain.roles import Role

logger = logging.getLogger("devasya_api.tools")

Origin = Literal["agent", "mcp_server", "voice"]


class PermissionClass(StrEnum):
    """What a tool can do. Stored in ``tool_invocations.permission``."""

    READ = "read"
    WRITE = "write"  # prepares a changeset; never mutates workspace content directly
    EXTERNAL_READ = "external_read"
    EXTERNAL_WRITE = "external_write"  # external side effect: approval always required
    ADMIN = "admin"  # never exposed to agent / MCP / voice


class ToolInput(BaseModel):
    """Base for tool inputs: unknown fields are rejected, strings stripped."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ToolOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ChangesetRef(ToolOutput):
    """Output of every WRITE tool: a pending proposal, never an applied change."""

    changeset_id: UUID
    status: str
    operation_type: str
    page_id: UUID | None
    summary: str
    requires_approval: bool = True


_ROLE_RANK = {Role.VIEWER: 0, Role.EDITOR: 1, Role.OWNER: 2}


@dataclass(slots=True)
class ToolContext:
    """Identity and dependencies for one tool call. Built only from verified identity."""

    user_id: UUID
    workspace_id: UUID
    origin: Origin
    session_factory: async_sessionmaker[AsyncSession]
    settings: Settings
    run_id: UUID | None = None
    mcp_token_id: UUID | None = None
    # MCP token scopes ("read", "propose"); None = not scope-limited (agent / voice).
    scopes: frozenset[str] | None = None
    # Idempotency key for this call (agent: f"{run_id}:{step}:{call}"); retries reuse it.
    idempotency_key: str | None = None
    # Shared services (retriever, embedder, reranker, LLM, document client, ...).
    services: Mapping[str, Any] = field(default_factory=dict)

    @asynccontextmanager
    async def tenant(self) -> AsyncIterator[AsyncSession]:
        """One RLS transaction as the initiating user (``devasya_app``)."""
        async with self.session_factory() as session, session.begin():
            await set_request_context(session, self.user_id)
            yield session

    def service(self, name: str) -> Any:
        try:
            return self.services[name]
        except KeyError as exc:
            raise ToolError("service_unavailable", f"{name} is not configured") from exc


class ToolError(Exception):
    """Expected tool failure with a stable, client-safe code."""

    def __init__(self, code: str, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable


Handler = Callable[[ToolContext, Any], Awaitable[ToolOutput]]


@dataclass(frozen=True, slots=True)
class ToolSpec[InT: ToolInput, OutT: ToolOutput]:
    name: str
    description: str
    input_model: type[InT]
    output_model: type[OutT]
    permission: PermissionClass
    handler: Callable[[ToolContext, InT], Awaitable[OutT]]
    min_role: Role = Role.VIEWER
    timeout_seconds: float = 20.0
    # True: calling twice with the same input has no additional effect (reads; changeset
    # proposals keyed by the idempotency key). False: never retried automatically.
    idempotent: bool = True
    requires_approval: bool = False
    origins: frozenset[Origin] = frozenset({"agent", "mcp_server", "voice"})
    # MCP scope needed ("read" or "propose").
    mcp_scope: Literal["read", "propose"] = "read"

    def input_schema(self) -> dict[str, Any]:
        return self.input_model.model_json_schema()

    def output_schema(self) -> dict[str, Any]:
        return self.output_model.model_json_schema()


class ToolResult(BaseModel):
    """What ``invoke`` returns. ``output`` is validated against the tool's output model."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    tool: str
    ok: bool
    output: dict[str, Any] | None = None
    error_code: str | None = None
    error_message: str | None = None
    retryable: bool = False
    changeset_id: UUID | None = None
    invocation_id: UUID | None = None
    duration_ms: float = 0.0
    reused: bool = False


def summarize_arguments(arguments: Mapping[str, Any], limit: int = 200) -> dict[str, Any]:
    """Audit-safe argument summary: short scalars kept, long text replaced by length + hash."""
    summary: dict[str, Any] = {}
    for key, value in list(arguments.items())[:30]:
        short_text = isinstance(value, str) and len(value) <= limit and key not in _TEXT_KEYS
        if value is None or isinstance(value, bool | int | float) or short_text:
            summary[key] = value
        else:
            raw = json.dumps(value, default=str, sort_keys=True)
            summary[key] = {
                "chars": len(raw),
                "sha256": hashlib.sha256(raw.encode()).hexdigest()[:16],
            }
    return summary


# Fields that may carry private workspace content: never stored verbatim in the audit log.
_TEXT_KEYS = frozenset({"text", "content", "content_markdown", "body", "blocks", "operations"})


class ToolRegistry:
    """Name -> spec. Built once per process; immutable after ``freeze``."""

    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec[Any, Any]] = {}
        self._frozen = False

    def register(self, spec: ToolSpec[Any, Any]) -> None:
        if self._frozen:
            raise RuntimeError("tool registry is frozen")
        if spec.name in self._tools:
            raise ValueError(f"duplicate tool {spec.name}")
        if spec.permission is PermissionClass.ADMIN and spec.origins:
            raise ValueError("administrative tools cannot be exposed to agent/MCP/voice")
        if spec.permission in (PermissionClass.WRITE, PermissionClass.EXTERNAL_WRITE) and not (
            spec.requires_approval
        ):
            raise ValueError(f"{spec.name}: write tools must require approval")
        if spec.permission is PermissionClass.WRITE and spec.min_role is Role.VIEWER:
            raise ValueError(f"{spec.name}: write tools need at least the editor role")
        self._tools[spec.name] = spec

    def freeze(self) -> ToolRegistry:
        self._frozen = True
        return self

    def get(self, name: str) -> ToolSpec[Any, Any] | None:
        return self._tools.get(name)

    def names(self) -> list[str]:
        return sorted(self._tools)

    def available(
        self, origin: Origin, role: Role | None, scopes: Iterable[str] | None = None
    ) -> list[ToolSpec[Any, Any]]:
        """Tools this caller may see: origin allowed, role sufficient, MCP scope held."""
        held = None if scopes is None else frozenset(scopes)
        out = []
        for spec in self._tools.values():
            if origin not in spec.origins or role is None:
                continue
            if _ROLE_RANK[role] < _ROLE_RANK[spec.min_role]:
                continue
            if held is not None and spec.mcp_scope not in held:
                continue
            out.append(spec)
        return sorted(out, key=lambda s: s.name)

    async def current_role(self, ctx: ToolContext) -> Role | None:
        """The caller's role *now* (membership may have changed since the run started)."""
        async with ctx.tenant() as session:
            value = (
                await session.execute(
                    select(Membership.role).where(
                        Membership.workspace_id == ctx.workspace_id,
                        Membership.user_id == ctx.user_id,
                    )
                )
            ).scalar_one_or_none()
        return None if value is None else Role(value)

    async def invoke(self, ctx: ToolContext, name: str, arguments: Mapping[str, Any]) -> ToolResult:
        """Validate, authorize, run with a timeout, validate output, audit. Never raises for
        expected failures: they become ``ToolResult(ok=False, error_code=...)``."""
        started = time.perf_counter()
        spec = self._tools.get(name)
        if spec is None:
            return ToolResult(
                tool=name, ok=False, error_code="unknown_tool", error_message="No such tool."
            )
        if ctx.origin not in spec.origins:
            return await self._denied(ctx, spec, arguments, "tool_not_available", started)
        if ctx.scopes is not None and spec.mcp_scope not in ctx.scopes:
            return await self._denied(ctx, spec, arguments, "insufficient_scope", started)
        role = await self.current_role(ctx)
        if role is None:
            # Not (or no longer) a member: indistinguishable from a missing workspace.
            return ToolResult(
                tool=name, ok=False, error_code="not_found", error_message="Workspace not found."
            )
        if _ROLE_RANK[role] < _ROLE_RANK[spec.min_role]:
            return await self._denied(ctx, spec, arguments, "forbidden", started)
        try:
            parsed = spec.input_model.model_validate(dict(arguments))
        except ValidationError as exc:
            return ToolResult(
                tool=name,
                ok=False,
                error_code="invalid_arguments",
                error_message=_validation_message(exc),
            )

        reused = await self._reuse(ctx, spec)
        if reused is not None:
            return reused

        invocation_id = await self._start(ctx, spec, arguments)
        try:
            async with asyncio.timeout(spec.timeout_seconds):
                output = await spec.handler(ctx, parsed)
            validated = spec.output_model.model_validate(
                output.model_dump() if isinstance(output, BaseModel) else output
            )
        except TimeoutError:
            return await self._finish(
                ctx,
                spec,
                invocation_id,
                started,
                error=("tool_timeout", "The tool did not finish in time.", spec.idempotent),
            )
        except ToolError as exc:
            return await self._finish(
                ctx,
                spec,
                invocation_id,
                started,
                error=(exc.code, exc.message, exc.retryable and spec.idempotent),
            )
        except ValidationError:
            logger.warning("tool output failed validation", extra={"tool": name})
            return await self._finish(
                ctx,
                spec,
                invocation_id,
                started,
                error=("invalid_tool_output", "The tool returned malformed output.", False),
            )
        except Exception as exc:  # noqa: BLE001 - recorded as a failed invocation
            # Class only: exception messages may quote workspace content.
            logger.warning("tool failed", extra={"tool": name, "error_class": type(exc).__name__})
            return await self._finish(
                ctx,
                spec,
                invocation_id,
                started,
                error=("tool_failed", "The tool failed.", spec.idempotent),
            )
        return await self._finish(ctx, spec, invocation_id, started, output=validated)

    # ------------------------------------------------------------------ audit helpers
    async def _reuse(self, ctx: ToolContext, spec: ToolSpec[Any, Any]) -> ToolResult | None:
        """A retried proposal with the same idempotency key returns the recorded changeset
        reference instead of proposing twice. Reads are simply re-run (they are idempotent
        and their content is never stored in the audit log)."""
        if ctx.idempotency_key is None or spec.permission in _READS:
            return None
        async with ctx.tenant() as session:
            row = (
                await session.execute(
                    select(ToolInvocation).where(
                        ToolInvocation.workspace_id == ctx.workspace_id,
                        ToolInvocation.idempotency_key == ctx.idempotency_key,
                    )
                )
            ).scalar_one_or_none()
        if row is None or row.status not in ("succeeded", "awaiting_approval"):
            return None
        if row.tool_name != spec.name:
            return ToolResult(
                tool=spec.name,
                ok=False,
                error_code="idempotency_conflict",
                error_message="Idempotency key reused for a different tool.",
            )
        return ToolResult(
            tool=spec.name,
            ok=True,
            output=row.result_summary.get("output"),
            changeset_id=row.changeset_id,
            invocation_id=row.id,
            reused=True,
        )

    async def _start(
        self, ctx: ToolContext, spec: ToolSpec[Any, Any], arguments: Mapping[str, Any]
    ) -> UUID | None:
        values = {
            "workspace_id": ctx.workspace_id,
            "user_id": ctx.user_id,
            "run_id": ctx.run_id,
            "mcp_token_id": ctx.mcp_token_id,
            "origin": ctx.origin,
            "tool_name": spec.name,
            "permission": spec.permission.value,
            "idempotency_key": ctx.idempotency_key,
            "status": "started",
            "arguments": summarize_arguments(arguments),
        }
        try:
            async with ctx.tenant() as session:
                return (
                    await session.execute(
                        insert(ToolInvocation).values(**values).returning(ToolInvocation.id)
                    )
                ).scalar_one()
        except IntegrityError:
            # A previous attempt with this key failed or is still marked started: retry it
            # under a fresh audit row (the key stays on the original row).
            values["idempotency_key"] = None
            async with ctx.tenant() as session:
                return (
                    await session.execute(
                        insert(ToolInvocation).values(**values).returning(ToolInvocation.id)
                    )
                ).scalar_one()

    async def _finish(
        self,
        ctx: ToolContext,
        spec: ToolSpec[Any, Any],
        invocation_id: UUID | None,
        started: float,
        *,
        output: BaseModel | None = None,
        error: tuple[str, str, bool] | None = None,
    ) -> ToolResult:
        duration = round((time.perf_counter() - started) * 1000, 1)
        changeset_id = getattr(output, "changeset_id", None) if output is not None else None
        dumped = output.model_dump(mode="json") if output is not None else None
        status = (
            "failed"
            if error
            else ("awaiting_approval" if changeset_id is not None else "succeeded")
        )
        if invocation_id is not None:
            summary: dict[str, Any] = {}
            if dumped is not None:
                # Reads: shape only (workspace content never goes into the audit log).
                summary = (
                    {"shape": _shape(dumped)}
                    if spec.permission in _READS
                    else {"output": _bounded(dumped)}
                )
            async with ctx.tenant() as session:
                await session.execute(
                    update(ToolInvocation)
                    .where(ToolInvocation.id == invocation_id)
                    .values(
                        status=status,
                        error_code=error[0] if error else None,
                        result_summary=summary,
                        duration_ms=int(duration),
                        changeset_id=changeset_id,
                        completed_at=func.now(),
                    )
                )
        if error is not None:
            return ToolResult(
                tool=spec.name,
                ok=False,
                error_code=error[0],
                error_message=error[1],
                retryable=error[2],
                invocation_id=invocation_id,
                duration_ms=duration,
            )
        return ToolResult(
            tool=spec.name,
            ok=True,
            output=dumped,
            changeset_id=changeset_id,
            invocation_id=invocation_id,
            duration_ms=duration,
        )

    async def _denied(
        self,
        ctx: ToolContext,
        spec: ToolSpec[Any, Any],
        arguments: Mapping[str, Any],
        code: str,
        started: float,
    ) -> ToolResult:
        try:
            async with ctx.tenant() as session:
                await session.execute(
                    insert(ToolInvocation).values(
                        workspace_id=ctx.workspace_id,
                        user_id=ctx.user_id,
                        run_id=ctx.run_id,
                        mcp_token_id=ctx.mcp_token_id,
                        origin=ctx.origin,
                        tool_name=spec.name,
                        permission=spec.permission.value,
                        status="denied",
                        error_code=code,
                        arguments=summarize_arguments(arguments),
                        completed_at=func.now(),
                    )
                )
        except Exception:  # noqa: BLE001 - a non-member cannot be audited under RLS
            logger.info("denied tool call not audited", extra={"tool": spec.name})
        return ToolResult(
            tool=spec.name,
            ok=False,
            error_code=code,
            error_message="This tool is not permitted for this caller.",
            duration_ms=round((time.perf_counter() - started) * 1000, 1),
        )


_READS = frozenset({PermissionClass.READ, PermissionClass.EXTERNAL_READ})


def _shape(value: dict[str, Any]) -> dict[str, Any]:
    """Keys and list lengths of an output, without values."""
    return {
        k: (len(v) if isinstance(v, list | dict | str) else type(v).__name__)
        for k, v in list(value.items())[:30]
    }


def _bounded(value: dict[str, Any], limit: int = 6000) -> dict[str, Any]:
    """Keep audit rows small: large outputs are replaced by a size marker."""
    raw = json.dumps(value, default=str)
    if len(raw) <= limit:
        return value
    return {"truncated": True, "chars": len(raw)}


def _validation_message(exc: ValidationError) -> str:
    parts = []
    for err in exc.errors()[:5]:
        loc = ".".join(str(p) for p in err["loc"])
        parts.append(f"{loc}: {err['msg']}")
    return "; ".join(parts)[:500]
