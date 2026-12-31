"""M9 product routes through the REAL collab document service: capabilities, quick capture
and import, recent pages, and the sample workspace (create, restore, remove, isolation)."""

# ruff: noqa: F811
from __future__ import annotations

import asyncio
from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from pydantic import SecretStr

from devasya_api.core.config import Settings
from devasya_api.documents.client import HttpDocumentClient
from devasya_api.services.sample_content import SAMPLE_PAGES
from tests.integration.conftest import Api, World
from tests.integration.test_changesets_collab import Collab, collab  # noqa: F401

pytestmark = pytest.mark.integration


@pytest.fixture
def settings(collab: Collab) -> Settings:
    return Settings(
        _env_file=None,
        app_env="test",
        supabase_url="https://auth.devasya.test",
        collab_internal_url=collab.url,
        collab_internal_secret=SecretStr(collab.secret),
    )


def _ws(world: World) -> str:
    return str(world.ws_a)


async def _snapshot_texts(app: FastAPI, world: World, page_id: str) -> list[str]:
    client: HttpDocumentClient = app.state.document_client
    snap = await client.snapshot(
        user_id=world.a.user_id, workspace_id=world.ws_a, page_id=UUID(page_id)
    )
    return [b.text for b in snap.blocks]


# ------------------------------------------------------------------ capabilities
async def test_capabilities_report_real_availability(api: Api, world: World) -> None:
    r = await api.get(world.a, f"/workspaces/{_ws(world)}/capabilities")
    assert r.status_code == 200, r.text
    caps = r.json()
    assert caps["capture"] == {"available": True, "reason": None, "code": None, "setup": None}
    # The test settings have no LLM: Ask and agents say so instead of pretending.
    assert caps["ask"]["available"] is False
    assert caps["ask"]["code"] == "llm_not_configured"
    assert "LLM_PROVIDER" in caps["ask"]["setup"]
    assert "LLM_PROVIDER" not in caps["ask"]["reason"]
    assert caps["delegate"]["code"] == "llm_not_configured"
    assert caps["voice"]["available"] is False
    assert caps["semantic_search"]["code"] == "embeddings_disabled"
    assert caps["mcp_server"]["available"] is True


async def test_capabilities_for_viewer_and_outsider(api: Api, world: World) -> None:
    r = await api.get(world.viewer, f"/workspaces/{_ws(world)}/capabilities")
    assert r.json()["capture"]["code"] == "forbidden"
    r = await api.get(world.b, f"/workspaces/{_ws(world)}/capabilities")
    assert r.status_code == 404  # not a member: the workspace does not exist for them


async def test_capabilities_without_the_document_secret(
    app: FastAPI, api: Api, world: World
) -> None:
    app.state.document_client = HttpDocumentClient(
        Settings(_env_file=None, app_env="test", collab_internal_secret=None)
    )
    app.state._document_probe = None
    caps = (await api.get(world.a, f"/workspaces/{_ws(world)}/capabilities")).json()
    assert caps["capture"]["available"] is False
    assert caps["capture"]["code"] == "document_service_not_configured"
    assert "COLLAB_INTERNAL_SECRET" in caps["capture"]["setup"]
    r = await api.post(world.a, f"/workspaces/{_ws(world)}/captures", {"content": "hello"})
    assert r.status_code == 503
    assert r.json()["error"]["code"] == "capture_unavailable"


# ------------------------------------------------------------------ capture
async def test_text_capture_creates_a_page_with_the_exact_lines(
    app: FastAPI, api: Api, world: World
) -> None:
    r = await api.post(
        world.a,
        f"/workspaces/{_ws(world)}/captures",
        {"content": "Call Priya about the launch\n\n- not a list, just text", "format": "text"},
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["origin"] == "capture"
    assert body["title"] == "Call Priya about the launch"
    assert body["block_count"] == 2
    texts = await _snapshot_texts(app, world, body["page_id"])
    assert texts == ["Call Priya about the launch", "- not a list, just text"]
    page = (await api.get(world.a, f"/workspaces/{_ws(world)}/pages/{body['page_id']}")).json()
    assert page["origin"] == "capture"


async def test_markdown_file_import(app: FastAPI, api: Api, world: World) -> None:
    md = "# Pricing\n\n- Free tier\n- Pro tier\n\nWe decided on usage-based pricing."
    r = await api.post(
        world.a,
        f"/workspaces/{_ws(world)}/captures",
        {"content": md, "format": "markdown", "source": "file", "file_name": "pricing-notes.md"},
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["origin"] == "import"
    assert body["title"] == "pricing-notes"
    texts = await _snapshot_texts(app, world, body["page_id"])
    assert texts == ["Pricing", "Free tier", "Pro tier", "We decided on usage-based pricing."]


async def test_capture_validation_and_permissions(api: Api, world: World) -> None:
    path = f"/workspaces/{_ws(world)}/captures"
    r = await api.post(world.viewer, path, {"content": "nope"})
    assert r.status_code == 403
    r = await api.post(world.a, path, {"content": "   \n  "})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "invalid_content"
    r = await api.post(world.b, path, {"content": "not my workspace"})
    assert r.status_code == 404


async def test_capture_unreachable_collab_leaves_no_page_behind(
    app: FastAPI, api: Api, world: World
) -> None:
    app.state.document_client = HttpDocumentClient(
        Settings(
            _env_file=None,
            app_env="test",
            collab_internal_url="http://127.0.0.1:9",  # nothing listens here
            collab_internal_secret=SecretStr("x" * 40),
        )
    )
    app.state._document_probe = None
    before = (await api.get(world.a, f"/workspaces/{_ws(world)}/pages/recent")).json()["items"]
    r = await api.post(world.a, f"/workspaces/{_ws(world)}/captures", {"content": "lost?"})
    assert r.status_code == 503
    assert r.json()["error"]["code"] == "capture_unavailable"
    after = (await api.get(world.a, f"/workspaces/{_ws(world)}/pages/recent")).json()["items"]
    assert [p["id"] for p in after] == [p["id"] for p in before]


# ------------------------------------------------------------------ recent pages
async def test_recent_pages_order_origin_filter_and_isolation(api: Api, world: World) -> None:
    path = f"/workspaces/{_ws(world)}/captures"
    first = (await api.post(world.a, path, {"content": "First note"})).json()
    await asyncio.sleep(0.05)
    second = (await api.post(world.a, path, {"content": "Second note"})).json()
    recent = (await api.get(world.a, f"/workspaces/{_ws(world)}/pages/recent", limit=50)).json()
    ids = [p["id"] for p in recent["items"]]
    assert ids.index(second["page_id"]) < ids.index(first["page_id"])
    captured = (
        await api.get(world.a, f"/workspaces/{_ws(world)}/pages/recent", origin="capture")
    ).json()["items"]
    assert {p["origin"] for p in captured} == {"capture"}
    assert world.root_a["id"] not in [p["id"] for p in captured]
    r = await api.get(world.b, f"/workspaces/{_ws(world)}/pages/recent")
    assert r.status_code == 404


# ------------------------------------------------------------------ sample workspace
async def test_sample_workspace_is_separate_labelled_and_restorable(
    app: FastAPI, api: Api, world: World
) -> None:
    r = await api.post(world.b, "/me/sample-workspace")
    assert r.status_code == 201, r.text
    sample = r.json()
    assert sample["is_sample"] is True
    assert sample["is_personal"] is False
    assert sample["id"] != str(world.ws_b)
    assert "demo" in sample["name"].lower()

    pages = (
        await api.get(world.b, f"/workspaces/{sample['id']}/pages/recent", origin="sample")
    ).json()["items"]
    assert sorted(p["title"] for p in pages) == sorted(p.title for p in SAMPLE_PAGES)
    for page in pages:
        snap = await app.state.document_client.snapshot(
            user_id=world.b.user_id, workspace_id=UUID(sample["id"]), page_id=UUID(page["id"])
        )
        assert snap.blocks[0].text.startswith("Demo content:")
    # the user's own workspace got nothing
    own: list[dict[str, Any]] = (
        await api.get(world.b, f"/workspaces/{world.ws_b}/pages/recent", origin="sample")
    ).json()["items"]
    assert own == []

    again = await api.post(world.b, "/me/sample-workspace")
    assert again.status_code == 200
    assert again.json()["id"] == sample["id"]
    pages_again = (
        await api.get(world.b, f"/workspaces/{sample['id']}/pages/recent", origin="sample")
    ).json()["items"]
    assert len(pages_again) == len(SAMPLE_PAGES)  # not seeded twice

    boot = await api.bootstrap(world.b)
    assert any(w["id"] == sample["id"] and w["is_sample"] for w in boot["workspaces"])
    assert boot["default_workspace_id"] == str(world.ws_b)

    assert (await api.delete(world.b, f"/workspaces/{sample['id']}")).status_code == 204
    boot = await api.bootstrap(world.b)
    assert all(w["id"] != sample["id"] for w in boot["workspaces"])
    restored = await api.post(world.b, "/me/sample-workspace")
    assert restored.status_code == 200
    assert restored.json()["id"] == sample["id"]


async def test_only_sample_workspaces_can_be_removed(api: Api, world: World) -> None:
    r = await api.delete(world.a, f"/workspaces/{world.ws_a}")
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "not_sample_workspace"
    sample = (await api.post(world.a, "/me/sample-workspace")).json()
    assert (await api.delete(world.b, f"/workspaces/{sample['id']}")).status_code == 404
    boot = await api.bootstrap(world.a)
    assert any(w["id"] == str(world.ws_a) for w in boot["workspaces"])
