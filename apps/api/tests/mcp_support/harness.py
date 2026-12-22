"""Shared helpers for the MCP integration tests.

``build_fake_registry`` builds a registry of FAKE tools (labelled as such): the real workspace
tools are W2's. What is real here is everything on the MCP path: the SDK transport and
protocol, the bearer-token resolution in Postgres, the registry authorization and audit rows.
"""

from __future__ import annotations

import asyncio
import hashlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any
from uuid import UUID, uuid4

import httpx2
import uvicorn
from fastapi import FastAPI
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from pydantic import Field
from sqlalchemy import text

from devasya_api.domain.roles import Role
from devasya_api.tools.registry import (
    ChangesetRef,
    PermissionClass,
    ToolContext,
    ToolInput,
    ToolOutput,
    ToolRegistry,
    ToolSpec,
)
from tests.integration.conftest import Actor, Api
from tests.mcp_support.process import free_port


class WhoamiInput(ToolInput):
    pass


class WhoamiOutput(ToolOutput):
    user_id: UUID
    workspace_id: UUID
    origin: str
    scopes: list[str]
    mcp_token_id: UUID | None


class SearchDemoInput(ToolInput):
    query: str = Field(min_length=1, max_length=200)


class SearchDemoOutput(ToolOutput):
    results: list[str]


class ProposeNoteInput(ToolInput):
    title: str = Field(min_length=1, max_length=100)


async def _whoami(ctx: ToolContext, params: WhoamiInput) -> WhoamiOutput:
    return WhoamiOutput(
        user_id=ctx.user_id,
        workspace_id=ctx.workspace_id,
        origin=ctx.origin,
        scopes=sorted(ctx.scopes or []),
        mcp_token_id=ctx.mcp_token_id,
    )


async def _search(ctx: ToolContext, params: SearchDemoInput) -> SearchDemoOutput:
    return SearchDemoOutput(results=[f"FAKE result for {params.query}"])


async def _propose(ctx: ToolContext, params: ProposeNoteInput) -> ChangesetRef:
    # FAKE tool body: stores a minimal pending changeset row (W2's real write tools store the
    # full operations and preview). The row is real, so the audit FK and RLS are exercised.
    changeset_id = uuid4()
    summary = f"Create page {params.title}"
    async with ctx.tenant() as session:
        await session.execute(
            text(
                "INSERT INTO changesets (id, workspace_id, actor_user_id, origin, "
                "operation_type, status, summary) VALUES (:id, :w, :u, 'mcp', 'create_page', "
                "'awaiting_approval', :s)"
            ),
            {"id": changeset_id, "w": ctx.workspace_id, "u": ctx.user_id, "s": summary},
        )
    return ChangesetRef(
        changeset_id=changeset_id,
        status="awaiting_approval",
        operation_type="create_page",
        page_id=None,
        summary=summary,
    )


def build_fake_registry() -> ToolRegistry:
    registry = ToolRegistry()
    registry.register(
        ToolSpec(
            name="whoami",
            description="FAKE read tool: reports the identity the server derived.",
            input_model=WhoamiInput,
            output_model=WhoamiOutput,
            permission=PermissionClass.READ,
            handler=_whoami,
        )
    )
    registry.register(
        ToolSpec(
            name="search_demo",
            description="FAKE read tool.",
            input_model=SearchDemoInput,
            output_model=SearchDemoOutput,
            permission=PermissionClass.READ,
            handler=_search,
        )
    )
    registry.register(
        ToolSpec(
            name="propose_note",
            description="FAKE write tool: returns a pending changeset reference.",
            input_model=ProposeNoteInput,
            output_model=ChangesetRef,
            permission=PermissionClass.WRITE,
            handler=_propose,
            min_role=Role.EDITOR,
            requires_approval=True,
            mcp_scope="propose",
        )
    )
    registry.register(
        ToolSpec(
            name="agent_only",
            description="FAKE: never exposed on MCP.",
            input_model=WhoamiInput,
            output_model=WhoamiOutput,
            permission=PermissionClass.READ,
            handler=_whoami,
            origins=frozenset({"agent"}),
        )
    )
    return registry.freeze()


@asynccontextmanager
async def app_lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Run the app lifespan inside ONE dedicated task.

    The MCP session manager owns an anyio task group, which must be entered and exited by the
    same task. pytest-asyncio runs fixture setup and teardown in different tasks, so the
    lifespan lives in its own task here (as it does under uvicorn).
    """
    started = asyncio.Event()
    stop = asyncio.Event()
    failure: list[BaseException] = []

    async def run() -> None:
        try:
            async with app.router.lifespan_context(app):
                started.set()
                await stop.wait()
        except BaseException as exc:  # noqa: BLE001 - re-raised to the fixture below
            failure.append(exc)
            started.set()

    task = asyncio.create_task(run())
    await started.wait()
    if failure:
        raise failure[0]
    try:
        yield
    finally:
        stop.set()
        await task
        if failure:
            raise failure[0]


@asynccontextmanager
async def serve(app: FastAPI) -> AsyncIterator[str]:
    """Serve ``app`` over real HTTP with uvicorn on a free loopback port (same event loop)."""
    port = free_port()
    config = uvicorn.Config(
        app, host="127.0.0.1", port=port, log_level="warning", lifespan="off", access_log=False
    )
    server = uvicorn.Server(config)
    task = asyncio.create_task(server.serve())
    for _ in range(200):
        if server.started:
            break
        await asyncio.sleep(0.02)
    else:
        raise RuntimeError("uvicorn did not start")
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        await task


async def mint_token(
    api: Api, actor: Actor, workspace_id: UUID, scopes: list[str], name: str = "interop"
) -> tuple[str, dict[str, Any]]:
    response = await api.post(
        actor, f"/workspaces/{workspace_id}/mcp/tokens", {"name": name, "scopes": scopes}
    )
    assert response.status_code == 201, response.text
    body = response.json()
    return str(body["secret"]), dict(body["token"])


def token_hash(secret: str) -> bytes:
    return hashlib.sha256(secret.encode()).digest()


@asynccontextmanager
async def python_client(url: str, token: str | None) -> AsyncIterator[Client]:
    """The official Python SDK client with a bearer header (real HTTP)."""
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    async with (
        httpx2.AsyncClient(headers=headers, timeout=httpx2.Timeout(20.0)) as http,
        Client(streamable_http_client(url, http_client=http)) as client,
    ):
        yield client
