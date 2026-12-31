"""Apply and undo through the REAL collab document service (no fake).

The fixture uses ``COLLAB_INTERNAL_URL`` / ``COLLAB_INTERNAL_SECRET`` when both are set;
otherwise it starts collab itself (``pnpm --filter @devasya/collab exec tsx src/index.ts``,
the same way ``apps/web/playwright.config.ts`` does) on a free port with a test-only secret
and stops it afterwards. The test skips, with the reason, only when collab cannot be started
or does not become healthy. Rich content (inline formatting) is seeded through collab's own
store path with ``support/seed_document.ts``.
"""

from __future__ import annotations

import asyncio
import os
import shutil
import signal
import socket
import subprocess
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx
import pytest
from fastapi import FastAPI
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from devasya_api.core.config import Settings
from devasya_api.documents.client import HttpDocumentClient
from devasya_api.documents.models import ApplyResult, Snapshot
from devasya_api.services.changesets import ChangesetService
from devasya_api.tools.registry import ToolRegistry
from devasya_api.tools.workspace import build_workspace_tools
from tests.integration.changeset_support import CsEnv, set_role
from tests.integration.conftest import COLLAB_DATABASE_URL, Actor, Api, World

pytestmark = pytest.mark.integration

REPO = Path(__file__).resolve().parents[4]
SEED_SCRIPT = Path(__file__).resolve().parent / "support" / "seed_document.ts"
TEST_SECRET = "test-only-collab-internal-secret-0123456789abcdef"  # noqa: S105 - local test value


@dataclass
class Collab:
    url: str
    secret: str
    database_url: str


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _collab_env(extra: dict[str, str]) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "NODE_PATH")}
    env.update(extra)
    return env


@pytest.fixture(scope="module")
def collab() -> Iterator[Collab]:
    database_url = COLLAB_DATABASE_URL.replace("postgresql+asyncpg://", "postgres://")
    url, secret = os.environ.get("COLLAB_INTERNAL_URL"), os.environ.get("COLLAB_INTERNAL_SECRET")
    if url and secret and len(secret) >= 32:
        yield Collab(url.rstrip("/"), secret, database_url)
        return
    if shutil.which("pnpm") is None:
        pytest.skip("pnpm is not installed: cannot start the local collab service")
    port = _free_port()
    process = subprocess.Popen(
        ["pnpm", "--filter", "@devasya/collab", "exec", "tsx", "src/index.ts"],  # noqa: S607
        cwd=REPO,
        env=_collab_env(
            {
                "COLLAB_AUTH_MODE": "supabase",
                "SUPABASE_URL": "https://auth.devasya.test",
                "COLLAB_DATABASE_URL": database_url,
                "COLLAB_PORT": str(port),
                "COLLAB_INTERNAL_SECRET": TEST_SECRET,
            }
        ),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,  # pnpm spawns tsx/node: stop the whole group
    )
    base = f"http://127.0.0.1:{port}"
    try:
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            if process.poll() is not None:
                pytest.skip("collab exited during startup")
            try:
                if httpx.get(f"{base}/health", timeout=1).status_code == 200:
                    break
            except httpx.HTTPError:
                time.sleep(0.5)
        else:
            pytest.skip("collab did not become healthy within 90 s")
        yield Collab(base, TEST_SECRET, database_url)
    finally:
        _stop(process)


def _stop(process: subprocess.Popen[bytes]) -> None:
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(process.pid, sig)
        except ProcessLookupError:
            return
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            continue
        return


@dataclass
class Recording:
    """Delegates to the real HTTP client and remembers every apply call and result."""

    inner: HttpDocumentClient
    applied: list[tuple[list[dict[str, Any]], ApplyResult]] = field(default_factory=list)

    async def snapshot(self, *, user_id: UUID, workspace_id: UUID, page_id: UUID) -> Snapshot:
        return await self.inner.snapshot(
            user_id=user_id, workspace_id=workspace_id, page_id=page_id
        )

    async def apply(self, **kwargs: Any) -> ApplyResult:
        result = await self.inner.apply(**kwargs)
        self.applied.append((kwargs["operations"], result))
        return result


@dataclass
class Real:
    env: CsEnv
    client: Recording
    actor: Actor
    owner: Actor
    collab_engine: AsyncEngine
    as_user: Any
    collab: Collab

    @property
    def ws(self) -> UUID:
        return self.env.ws

    async def page(self, fixture: str | None = "inline", title: str = "Real page") -> UUID:
        page = await self.env.api.create_page(self.owner, self.ws, title=title)
        page_id = UUID(page["id"])
        if fixture is not None:
            name = f"workspace/{self.ws}/page/{page_id}"
            proc = await asyncio.create_subprocess_exec(
                "pnpm",
                "--filter",
                "@devasya/collab",
                "exec",
                "tsx",
                str(SEED_SCRIPT),
                name,
                fixture,
                cwd=REPO,
                env=_collab_env({"COLLAB_DATABASE_URL": self.collab.database_url}),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
            out, _ = await proc.communicate()
            assert proc.returncode == 0, out.decode()[-500:]
        return page_id

    async def snapshot(self, page_id: UUID) -> Snapshot:
        return await self.client.snapshot(
            user_id=self.owner.user_id, workspace_id=self.ws, page_id=page_id
        )

    async def block(self, page_id: UUID, block_id: str) -> Any:
        snap = await self.snapshot(page_id)
        return next(b for b in snap.blocks if b.block_id == block_id)

    async def propose_edit(
        self, page_id: UUID, block_id: str, new_text: str, actor: Actor | None = None
    ) -> UUID:
        block = await self.block(page_id, block_id)
        result = await self.env.registry.invoke(
            self.env.ctx(actor or self.actor),
            "prepare_page_changes",
            {
                "page_id": str(page_id),
                "operations": [
                    {
                        "op": "update_block",
                        "block_id": block_id,
                        "expected_fingerprint": block.fingerprint,
                        "block": {"text": new_text},
                    }
                ],
            },
        )
        assert result.ok, result.error_message
        assert result.changeset_id is not None
        return result.changeset_id

    async def db_inverse(self, changeset_id: UUID) -> Any:
        async with self.as_user(self.actor.user_id) as s:
            return (
                await s.execute(
                    text("SELECT inverse_operations FROM changesets WHERE id = :i"),
                    {"i": changeset_id},
                )
            ).scalar_one()

    async def projection_texts(self, page_id: UUID) -> list[str]:
        async with self.as_user(self.owner.user_id) as s:
            rows = await s.execute(
                text("SELECT text FROM blocks WHERE page_id = :p ORDER BY ordinal"), {"p": page_id}
            )
            return [r.text for r in rows]

    async def version(self, page_id: UUID) -> int:
        async with self.collab_engine.connect() as conn:
            value = (
                await conn.execute(
                    text("SELECT version FROM page_documents WHERE page_id = :p"), {"p": page_id}
                )
            ).scalar_one()
        return int(value)


@pytest.fixture
async def real(
    collab: Collab,
    app: FastAPI,
    api: Api,
    world: World,
    settings: Settings,
    collab_engine: AsyncEngine,
    as_user: Any,
) -> Real:
    cfg = settings.model_copy(
        update={
            "collab_internal_url": collab.url,
            "collab_internal_secret": SecretStr(collab.secret),
        }
    )
    recording = Recording(HttpDocumentClient(cfg))
    app.state.changeset_service = ChangesetService(
        session_factory=app.state.session_factory, settings=cfg, documents=recording
    )
    registry = ToolRegistry()
    for spec in build_workspace_tools():
        registry.register(spec)
    env = CsEnv(app, api, world, cfg, recording, app.state.changeset_service, registry.freeze(), [])  # type: ignore[arg-type]
    return Real(env, recording, world.editor, world.a, collab_engine, as_user, collab)


async def test_edit_approve_projection_outbox_and_inverse_round_trip(
    real: Real, outbox: Any
) -> None:
    page = await real.page()
    before = await real.snapshot(page)
    start_version = await real.version(page)
    cid = await real.propose_edit(page, "br", "line one edited")
    detail = await real.env.detail(real.actor, cid)
    assert detail["status"] == "awaiting_approval"
    assert detail["source_revision"] == before.revision
    assert detail["preview"]["diff"][0]["kind"] in ("changed", "unchanged")
    done = await real.env.decide(real.actor, cid, "approve")
    assert done["status"] == "applied"
    assert done["resulting_revision"] == await real.version(page) > start_version
    assert (await real.block(page, "br")).text == "line one edited"
    # Projection (blocks) and outbox were produced by collab's normal store path.
    assert "line one edited" in await real.projection_texts(page)
    events = [e for e in await outbox(real.ws) if e["aggregate_id"] == page]
    assert [e["event_type"] for e in events].count("page.projection.updated") >= 2
    # inverse_operations from collab are stored unchanged and are restore ops.
    _, result = real.client.applied[-1]
    assert result.inverse_operations
    assert all(op["op"] == "restore" for op in result.inverse_operations)
    assert await real.db_inverse(cid) == result.inverse_operations
    # Clients never see restore payloads.
    assert all(
        set(op) <= {"op", "block_id"}
        for op in (await real.env.detail(real.actor, cid))["operations"]
        if op["op"] == "restore"
    )
    # ... and undo sends exactly the stored operations back to collab.
    undone = await real.env.api.post(real.actor, real.env.url(cid, "undo"))
    assert undone.status_code == 201, undone.text
    sent, undo_result = real.client.applied[-1]
    assert sent == result.inverse_operations
    assert undo_result.status == "applied"
    assert '"data"' not in undone.text


async def test_undo_restores_inline_formatting(real: Real) -> None:
    page = await real.page()
    original = await real.block(page, "m1")
    assert original.rich
    cid = await real.propose_edit(page, "m1", "Plain text only")
    assert (await real.env.decide(real.actor, cid, "approve"))["status"] == "applied"
    edited = await real.block(page, "m1")
    assert edited.text == "Plain text only"
    assert edited.fingerprint != original.fingerprint
    undone = await real.env.api.post(real.actor, real.env.url(cid, "undo"))
    assert undone.status_code == 201, undone.text
    restored = await real.block(page, "m1")
    assert restored.text == original.text
    assert restored.fingerprint == original.fingerprint  # marks included


async def test_reject_changes_nothing(real: Real) -> None:
    page = await real.page()
    before = await real.snapshot(page)
    cid = await real.propose_edit(page, "u2", "never applied")
    rejected = await real.env.decide(real.actor, cid, "reject")
    assert rejected["status"] == "rejected"
    after = await real.snapshot(page)
    assert [b.fingerprint for b in after.blocks] == [b.fingerprint for b in before.blocks]
    assert real.client.applied == []


async def test_conflict_after_a_concurrent_edit_of_the_same_block(real: Real) -> None:
    page = await real.page()
    first = await real.propose_edit(page, "u2", "first edit")
    second = await real.propose_edit(page, "u2", "second edit")
    assert (await real.env.decide(real.actor, first, "approve"))["status"] == "applied"
    done = await real.env.decide(real.actor, second, "approve")
    assert done["status"] == "conflicted"
    assert done["conflict"]["conflicts"][0]["block_id"] == "u2"
    assert done["conflict"]["conflicts"][0]["reason"] == "changed"
    assert (await real.block(page, "u2")).text == "first edit"


async def test_undo_conflicts_after_a_later_edit_of_the_same_block(real: Real) -> None:
    page = await real.page()
    first = await real.propose_edit(page, "u2", "agent edit")
    await real.env.decide(real.actor, first, "approve")
    later = await real.propose_edit(page, "u2", "human-ish later edit")
    await real.env.decide(real.actor, later, "approve")
    r = await real.env.api.post(real.actor, real.env.url(first, "undo"))
    assert r.status_code == 409, r.text
    assert r.json()["error"]["code"] == "undo_conflict"
    assert (await real.block(page, "u2")).text == "human-ish later edit"
    original = await real.env.detail(real.actor, first)
    assert original["status"] == "applied"
    assert original["reverted_by_changeset_id"] is None


async def test_unrelated_block_edited_between_apply_and_undo_survives(real: Real) -> None:
    page = await real.page()
    first = await real.propose_edit(page, "m1", "agent edit of m1")
    await real.env.decide(real.actor, first, "approve")
    other = await real.propose_edit(page, "u2", "edit of an unrelated block")
    await real.env.decide(real.actor, other, "approve")
    r = await real.env.api.post(real.actor, real.env.url(first, "undo"))
    assert r.status_code == 201, r.text
    assert (await real.block(page, "u2")).text == "edit of an unrelated block"
    assert (await real.block(page, "m1")).text != "agent edit of m1"


async def test_create_page_and_undo_through_real_collab(real: Real) -> None:
    result = await real.env.registry.invoke(
        real.env.ctx(real.actor),
        "create_page",
        {"title": "Created by agent", "content_markdown": "# Plan\n\n- one\n- two"},
    )
    assert result.ok, result.error_message
    assert result.output is not None
    cid = UUID(result.output["changeset_id"])
    page = UUID(result.output["page_id"])
    done = await real.env.decide(real.actor, cid, "approve")
    assert done["status"] == "applied", done
    snap = await real.snapshot(page)
    assert [b.text for b in snap.blocks if b.text] == ["Plan", "one", "two"]
    assert "Plan" in await real.projection_texts(page)
    undone = await real.env.api.post(real.actor, real.env.url(cid, "undo"))
    assert undone.status_code == 201, undone.text
    gone = await real.env.api.get(real.owner, f"/workspaces/{real.ws}/pages/{page}")
    assert gone.status_code == 404


async def test_archive_and_restore_and_apply_on_archived_page(real: Real) -> None:
    page = await real.page()
    edit = await real.propose_edit(page, "br", "edit that will arrive too late")
    archive = await real.env.registry.invoke(
        real.env.ctx(real.actor), "archive_page", {"page_id": str(page)}
    )
    assert archive.ok
    assert archive.changeset_id is not None
    aid = archive.changeset_id
    assert (await real.env.decide(real.actor, aid, "approve"))["status"] == "applied"
    gone = await real.env.api.get(real.owner, f"/workspaces/{real.ws}/pages/{page}")
    assert gone.status_code == 404
    late = await real.env.decide(real.actor, edit, "approve")
    assert late["status"] == "failed"
    assert late["error_code"] == "page_archived"
    undone = await real.env.api.post(real.actor, real.env.url(aid, "undo"))
    assert undone.status_code == 201, undone.text
    back = await real.env.api.get(real.owner, f"/workspaces/{real.ws}/pages/{page}")
    assert back.status_code == 200
    again = await real.env.decide(real.actor, edit, "approve")
    assert again["status"] == "applied"
    assert (await real.block(page, "br")).text == "edit that will arrive too late"


async def test_viewer_is_refused_by_collab_and_service(real: Real) -> None:
    page = await real.page()
    cid = await real.propose_edit(page, "br", "viewer cannot")
    await set_role(real.as_user, real.owner, real.ws, real.actor, "viewer")
    r = await real.env.api.post(real.actor, real.env.url(cid, "approve"))
    assert r.status_code == 403
    assert (await real.block(page, "br")).text != "viewer cannot"
