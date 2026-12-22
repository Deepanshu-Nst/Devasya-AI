# ruff: noqa: F811, PT018
"""The Devasya MCP server serving W2's REAL workspace tools, over real HTTP.

Real: SDK server and clients (Python and TypeScript), bearer tokens, the registry, the
workspace tools (hybrid retrieval over indexed content, page reads, changeset proposals and
``inspect_changeset``), PostgreSQL with RLS. The only stand-in is ``FakeDocuments``, an
in-memory replacement for the collab document service used for block snapshots (the real
service is exercised in ``test_changesets_collab.py`` and the Playwright scenario).
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any
from uuid import uuid4

import pytest
from fastapi import FastAPI
from sqlalchemy import text

from devasya_api.auth.dependencies import build_auth_verifier
from devasya_api.core.config import Settings
from devasya_api.main import create_app
from devasya_api.tools.services import build_tool_services
from tests.integration.changeset_support import FakeDocuments
from tests.integration.conftest import Actor
from tests.integration.knowledge_support import (
    Corpus,
    KnowledgeEnv,
    kenv,  # noqa: F401
    seed_corpus,
)
from tests.integration.test_mcp_typescript_interop import CLIENT_SCRIPT, requires_node, run_node
from tests.mcp_support.harness import app_lifespan, mint_token, python_client, serve
from tests.unit.jwt_support import JwksServer, SigningKey

pytestmark = pytest.mark.integration

READ_TOOLS = {
    "search_workspace",
    "list_pages",
    "get_page",
    "get_page_blocks",
    "get_citations",
    "search_conversations",
    "summarize_material",
    "inspect_changeset",
    # M7 knowledge graph read tools
    "graph_search",
    "graph_neighbors",
}
WRITE_TOOLS = {
    "create_page",
    "prepare_page_changes",
    "append_to_page",
    "rename_page",
    "move_page",
    "archive_page",
}


@pytest.fixture
async def app(settings: Settings, signing_key: SigningKey) -> AsyncIterator[FastAPI]:
    application = create_app(settings)
    application.state.auth_verifier = build_auth_verifier(
        settings, fetcher=JwksServer([signing_key])
    )
    async with app_lifespan(application):
        yield application


class Env:
    def __init__(
        self,
        kenv: KnowledgeEnv,
        corpus: Corpus,
        docs: FakeDocuments,
        base: str,
        editor: Actor,
        as_user: Any,
    ) -> None:
        self.as_user = as_user
        self.kenv = kenv
        self.corpus = corpus
        self.docs = docs
        self.url = f"{base}/mcp"
        self.editor = editor
        self.owner = corpus.a.owner
        self.ws = corpus.a.workspace_id
        self.page = corpus.a.pages["Search architecture"]
        self.foreign_page = corpus.b.pages["Zebra plans"]

    async def changesets(self) -> list[tuple[str, str]]:
        """(status, origin) of the editor's changesets in the workspace (RLS: own only)."""
        async with self.as_user(self.editor.user_id) as s:
            rows = await s.execute(
                text(
                    "SELECT status, origin FROM changesets WHERE workspace_id = :w "
                    "ORDER BY created_at"
                ),
                {"w": self.ws},
            )
            return [(r.status, r.origin) for r in rows]

    async def token(self, actor: Actor, scopes: list[str]) -> str:
        secret, _ = await mint_token(self.kenv.api, actor, self.ws, scopes)
        return secret


@pytest.fixture
async def env(
    app: FastAPI, kenv: KnowledgeEnv, make_actor: Any, as_user: Any
) -> AsyncIterator[Env]:
    corpus = await seed_corpus(kenv, make_actor)
    editor = make_actor("Eddie")
    await kenv.api.bootstrap(editor)
    async with as_user(corpus.a.owner.user_id) as s:
        await s.execute(
            text("INSERT INTO memberships (workspace_id, user_id, role) VALUES (:w, :u, 'editor')"),
            {"w": corpus.a.workspace_id, "u": editor.user_id},
        )
    docs = FakeDocuments()
    page = corpus.a.pages["Search architecture"]
    docs.seed(page, [("s0", "Hybrid retrieval"), ("s1", "Reciprocal rank fusion merges rankings.")])
    app.state.document_client = docs
    app.state.tool_services = build_tool_services(app.state, documents=docs)
    async with serve(app) as base:
        yield Env(kenv, corpus, docs, base, editor, as_user)


def err(result: Any) -> str:
    code = str(result.meta["devasya/error"]["code"])
    assert getattr(result.content[0], "text", "").startswith(f"{code}: ")
    return code


# ----------------------------------------------------------------------------- read tools
async def test_read_scope_lists_exactly_the_read_tools_and_reads_seeded_content(
    env: Env,
) -> None:
    secret = await env.token(env.owner, ["read"])
    async with python_client(env.url, secret) as client:
        names = {t.name for t in (await client.list_tools()).tools}
        assert names == READ_TOOLS
        print("MCP tools (read scope):", sorted(names))

        found = await client.call_tool(
            "search_workspace", {"query": "reciprocal rank fusion", "top_k": 5}
        )
        assert not found.is_error, found.content
        hits = found.structured_content["results"]
        assert hits and hits[0]["page_title"] == "Search architecture"
        assert hits[0]["page_id"] == str(env.page)
        assert not {h["page_id"] for h in hits} & {str(p) for p in env.corpus.b.pages.values()}

        listing = await client.call_tool("list_pages", {"limit": 10})
        titles = {p["title"] for p in listing.structured_content["pages"]}
        assert titles == {"Search architecture", "Cooking notes", "Budget"}

        page = await client.call_tool("get_page", {"page_id": str(env.page)})
        assert "Reciprocal rank fusion" in page.structured_content["text"]
        assert page.structured_content["block_count"] == 4

        blocks = await client.call_tool("get_page_blocks", {"page_id": str(env.page)})
        assert [b["block_id"] for b in blocks.structured_content["blocks"]] == ["s0", "s1"]
        assert blocks.structured_content["blocks"][1]["fingerprint"]


async def test_read_scope_cannot_see_or_call_write_tools(env: Env) -> None:
    secret = await env.token(env.editor, ["read"])  # an editor, but a read-only token
    async with python_client(env.url, secret) as client:
        assert not ({t.name for t in (await client.list_tools()).tools} & WRITE_TOOLS)
        for name, args in (
            ("create_page", {"title": "Nope"}),
            ("rename_page", {"page_id": str(env.page), "title": "Nope"}),
            ("archive_page", {"page_id": str(env.page)}),
        ):
            result = await client.call_tool(name, args)
            assert result.is_error and err(result) == "insufficient_scope", name
    assert await env.changesets() == []


# ----------------------------------------------------------------------------- write tools
async def test_propose_scope_creates_pending_changesets_that_inspect_shows(env: Env) -> None:
    secret = await env.token(env.editor, ["read", "propose"])
    async with python_client(env.url, secret) as client:
        names = {t.name for t in (await client.list_tools()).tools}
        assert names == READ_TOOLS | WRITE_TOOLS

        created = await client.call_tool(
            "create_page",
            {"title": "Meeting notes", "content_markdown": "# Agenda\n- budget\n- roadmap"},
        )
        assert not created.is_error, created.content
        ref = created.structured_content
        assert ref["status"] == "awaiting_approval" and ref["requires_approval"] is True
        assert ref["operation_type"] == "create_page"
        assert "Nothing has been changed" in getattr(created.content[0], "text", "")

        inspected = await client.call_tool(
            "inspect_changeset", {"changeset_id": ref["changeset_id"]}
        )
        assert not inspected.is_error
        detail = inspected.structured_content
        assert detail["status"] == "awaiting_approval" and detail["operation_type"] == "create_page"
        assert detail["diff"] and detail["conflict"] is None

        blocks = (
            await client.call_tool("get_page_blocks", {"page_id": str(env.page)})
        ).structured_content["blocks"]
        edit = await client.call_tool(
            "prepare_page_changes",
            {
                "page_id": str(env.page),
                "summary": "Fix wording",
                "operations": [
                    {
                        "op": "update_block",
                        "block_id": blocks[1]["block_id"],
                        "expected_fingerprint": blocks[1]["fingerprint"],
                        "block": {"text": "Reciprocal rank fusion merges the two rankings."},
                    }
                ],
            },
        )
        assert not edit.is_error, edit.content
        assert edit.structured_content["operation_type"] == "edit_page"
        assert edit.structured_content["status"] == "awaiting_approval"
        detail = (
            await client.call_tool(
                "inspect_changeset", {"changeset_id": edit.structured_content["changeset_id"]}
            )
        ).structured_content
        assert any(d.get("kind") == "changed" for d in detail["diff"])

    # Nothing was applied: the document and the page list are unchanged.
    assert env.docs.texts(env.page)[1] == "Reciprocal rank fusion merges rankings."
    assert await env.changesets() == [("awaiting_approval", "mcp")] * 2


async def test_invalid_write_arguments_do_not_create_changesets(env: Env) -> None:
    secret = await env.token(env.editor, ["read", "propose"])
    async with python_client(env.url, secret) as client:
        for args in ({}, {"title": ""}, {"title": "x", "workspace_id": str(env.ws)}):
            result = await client.call_tool("create_page", args)
            assert result.is_error and err(result) == "invalid_arguments"
        stale = await client.call_tool(
            "prepare_page_changes",
            {
                "page_id": str(env.page),
                "operations": [
                    {
                        "op": "update_block",
                        "block_id": "s1",
                        "expected_fingerprint": "deadbeefdeadbeef",
                        "block": {"text": "x"},
                    }
                ],
            },
        )
        assert stale.is_error  # a wrong fingerprint is refused, not proposed
    assert await env.changesets() == []


# ----------------------------------------------------------------------------- isolation
async def test_ids_from_another_workspace_are_not_found(env: Env) -> None:
    secret = await env.token(env.editor, ["read", "propose"])
    async with python_client(env.url, secret) as client:
        for name, args in (
            ("get_page", {"page_id": str(env.foreign_page)}),
            ("get_page_blocks", {"page_id": str(env.foreign_page)}),
            ("rename_page", {"page_id": str(env.foreign_page), "title": "Hijack"}),
            ("archive_page", {"page_id": str(env.foreign_page)}),
            (
                "create_page",
                {"title": "Under foreign parent", "parent_page_id": str(env.foreign_page)},
            ),
            ("inspect_changeset", {"changeset_id": str(uuid4())}),
        ):
            result = await client.call_tool(name, args)
            assert result.is_error and err(result) == "not_found", (name, result.content)
        foreign_filter = await client.call_tool(
            "search_workspace", {"query": "zebra", "page_ids": [str(env.foreign_page)]}
        )
        assert foreign_filter.is_error and err(foreign_filter) == "invalid_page_ids"
        mine = await client.call_tool("search_workspace", {"query": "zebra migration secret"})
        assert all("zebra" not in h["excerpt"].lower() for h in mine.structured_content["results"])


async def test_another_users_changeset_cannot_be_inspected(env: Env) -> None:
    """Changesets are private to their actor: the owner cannot read the editor's proposal."""
    editor_secret = await env.token(env.editor, ["read", "propose"])
    owner_secret = await env.token(env.owner, ["read"])
    async with python_client(env.url, editor_secret) as client:
        ref = (await client.call_tool("create_page", {"title": "Mine"})).structured_content
    async with python_client(env.url, owner_secret) as client:
        result = await client.call_tool("inspect_changeset", {"changeset_id": ref["changeset_id"]})
        assert result.is_error and err(result) == "not_found"


# ----------------------------------------------------------------------------- TypeScript SDK
@requires_node
async def test_typescript_client_uses_the_real_tools(env: Env) -> None:
    secret = await env.token(env.editor, ["read", "propose"])
    read_only = await env.token(env.editor, ["read"])
    report = await run_node(
        CLIENT_SCRIPT,
        "--url",
        env.url,
        "--token",
        secret,
        "--call",
        'search_workspace={"query":"reciprocal rank fusion","top_k":3}',
        "--call",
        "list_pages={}",
        "--call",
        f'get_page={{"page_id":"{env.page}"}}',
        "--call",
        f'get_page_blocks={{"page_id":"{env.page}"}}',
        "--call",
        'create_page={"title":"From TypeScript","content_markdown":"hello"}',
        "--call",
        f'get_page={{"page_id":"{env.foreign_page}"}}',
    )
    print("TS client tools:", report["tools"], "protocol", report["protocolVersion"])
    assert set(report["tools"]) == READ_TOOLS | WRITE_TOOLS
    search, listing, page, blocks, created, foreign = report["calls"]
    assert search["isError"] is False
    assert search["structuredContent"]["results"][0]["page_title"] == "Search architecture"
    assert {p["title"] for p in listing["structuredContent"]["pages"]} == {
        "Search architecture",
        "Cooking notes",
        "Budget",
    }
    assert "Reciprocal rank fusion" in page["structuredContent"]["text"]
    assert [b["block_id"] for b in blocks["structuredContent"]["blocks"]] == ["s0", "s1"]
    assert created["structuredContent"]["status"] == "awaiting_approval"
    assert foreign["isError"] is True and "not_found" in foreign["text"]

    inspected = await run_node(
        CLIENT_SCRIPT,
        "--url",
        env.url,
        "--token",
        secret,
        "--call",
        "inspect_changeset="
        + json.dumps({"changeset_id": created["structuredContent"]["changeset_id"]}),
    )
    assert inspected["calls"][0]["structuredContent"]["status"] == "awaiting_approval"

    ro = await run_node(
        CLIENT_SCRIPT, "--url", env.url, "--token", read_only, "--call", 'create_page={"title":"x"}'
    )
    assert set(ro["tools"]) == READ_TOOLS
    assert ro["calls"][0]["isError"] is True and "insufficient_scope" in ro["calls"][0]["text"]
