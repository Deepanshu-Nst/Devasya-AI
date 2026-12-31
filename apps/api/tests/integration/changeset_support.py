"""Harness for the changeset / tool integration tests (real Postgres, RLS, real services).

``FakeDocuments`` is a deterministic in-memory FAKE of the collab document service. It follows
the contract (section 3): fingerprint preconditions checked before any mutation, one atomic
apply, idempotency by changeset id, inverse operations that carry the fingerprints of the
applied state. It is not the real service; ``test_changesets_collab.py`` runs against that.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from sqlalchemy import text

from devasya_api.core.config import Settings
from devasya_api.documents.client import DocumentServiceUnavailableError
from devasya_api.documents.models import ApplyConflict, ApplyResult, Snapshot, SnapshotBlock
from devasya_api.services.changesets import ChangesetService
from devasya_api.tools.registry import Origin, ToolContext, ToolRegistry, ToolResult
from devasya_api.tools.services import build_tool_services
from devasya_api.tools.workspace import build_workspace_tools
from tests.integration.conftest import Actor, Api, World

OPAQUE_STATE = "OPAQUE-YJS-STATE-MUST-NEVER-LEAK"


def fingerprint(block: dict[str, Any]) -> str:
    raw = json.dumps([block["type"], block["text"], block.get("props") or {}], sort_keys=True)
    return hashlib.sha256(raw.encode()).hexdigest()


class FakeDocuments:
    """FAKE collab document service (see module docstring)."""

    def __init__(self) -> None:
        self.docs: dict[UUID, dict[str, Any]] = {}
        self.memo: dict[tuple[UUID, UUID], tuple[int, list[dict[str, Any]]]] = {}
        self.down = False
        self.apply_calls = 0
        self.snapshot_calls = 0

    # -- test helpers ---------------------------------------------------------------
    def doc(self, page_id: UUID) -> dict[str, Any]:
        return self.docs.setdefault(page_id, {"revision": 0, "blocks": []})

    def seed(self, page_id: UUID, blocks: list[tuple[str, str]]) -> None:
        self.docs[page_id] = {
            "revision": 1,
            "blocks": [
                {"block_id": bid, "type": "paragraph", "text": txt, "props": {}}
                for bid, txt in blocks
            ],
        }

    def texts(self, page_id: UUID) -> list[str]:
        return [b["text"] for b in self.doc(page_id)["blocks"]]

    def ids(self, page_id: UUID) -> list[str]:
        return [b["block_id"] for b in self.doc(page_id)["blocks"]]

    def edit_behind_the_back(self, page_id: UUID, block_id: str, new_text: str) -> None:
        doc = self.doc(page_id)
        for block in doc["blocks"]:
            if block["block_id"] == block_id:
                block["text"] = new_text
        doc["revision"] += 1

    def fp(self, page_id: UUID, block_id: str) -> str:
        return next(
            fingerprint(b) for b in self.doc(page_id)["blocks"] if b["block_id"] == block_id
        )

    # -- DocumentService --------------------------------------------------------------
    async def snapshot(self, *, user_id: UUID, workspace_id: UUID, page_id: UUID) -> Snapshot:
        if self.down:
            raise DocumentServiceUnavailableError
        self.snapshot_calls += 1
        doc = self.doc(page_id)
        return Snapshot(
            revision=doc["revision"],
            blocks=[
                SnapshotBlock(
                    block_id=b["block_id"],
                    type=b["type"],
                    text=b["text"],
                    props=b.get("props") or {},
                    depth=0,
                    parent_block_id=None,
                    fingerprint=fingerprint(b),
                )
                for b in doc["blocks"]
            ],
        )

    async def apply(
        self,
        *,
        user_id: UUID,
        workspace_id: UUID,
        page_id: UUID,
        changeset_id: UUID,
        source_revision: int,
        operations: list[dict[str, Any]],
    ) -> ApplyResult:
        if self.down:
            raise DocumentServiceUnavailableError
        self.apply_calls += 1
        remembered = self.memo.get((page_id, changeset_id))
        if remembered is not None:
            return ApplyResult(
                status="already_applied", revision=remembered[0], inverse_operations=remembered[1]
            )
        doc = self.doc(page_id)
        blocks = [dict(b) for b in doc["blocks"]]
        inverse: list[dict[str, Any]] = []

        def find(block_id: str) -> int | None:
            return next((i for i, b in enumerate(blocks) if b["block_id"] == block_id), None)

        def conflict(index: int, block_id: str | None, reason: str) -> ApplyResult:
            return ApplyResult(
                status="conflict",
                revision=doc["revision"],
                conflicts=[ApplyConflict(index=index, block_id=block_id, reason=reason)],
            )

        for index, op in enumerate(operations):
            kind = op["op"]
            if kind == "insert_blocks":
                position = op["position"]
                if "after_block_id" in position or "before_block_id" in position:
                    anchor = position.get("after_block_id") or position.get("before_block_id")
                    where = find(anchor)
                    if where is None:
                        return conflict(index, anchor, "anchor_missing")
                    at = where + 1 if "after_block_id" in position else where
                else:
                    at = 0 if position["at"] == "start" else len(blocks)
                for spec in op["blocks"]:
                    if find(spec["id"]) is not None:
                        return conflict(index, spec["id"], "duplicate_id")
                    new = {
                        "block_id": spec["id"],
                        "type": spec["type"],
                        "text": spec.get("text", ""),
                        "props": spec.get("props") or {},
                    }
                    blocks.insert(at, new)
                    at += 1
                    inverse.append(
                        {
                            "op": "restore",
                            "action": "remove",
                            "block_id": spec["id"],
                            "expected_fingerprint": fingerprint(new),
                            "state": OPAQUE_STATE,
                        }
                    )
            elif kind in ("update_block", "delete_block"):
                where = find(op["block_id"])
                if where is None:
                    return conflict(index, op["block_id"], "missing")
                if fingerprint(blocks[where]) != op["expected_fingerprint"]:
                    return conflict(index, op["block_id"], "changed")
                previous = dict(blocks[where])
                if kind == "update_block":
                    patch = op["block"]
                    blocks[where] = {
                        **previous,
                        "text": patch["text"],
                        "type": patch.get("type") or previous["type"],
                    }
                    inverse.append(
                        {
                            "op": "restore",
                            "action": "set",
                            "block_id": op["block_id"],
                            "expected_fingerprint": fingerprint(blocks[where]),
                            "previous": previous,
                            "state": OPAQUE_STATE,
                        }
                    )
                else:
                    blocks.pop(where)
                    inverse.append(
                        {
                            "op": "restore",
                            "action": "insert",
                            "block_id": op["block_id"],
                            "after_block_id": blocks[where - 1]["block_id"] if where else None,
                            "previous": previous,
                            "state": OPAQUE_STATE,
                        }
                    )
            elif kind == "restore":
                result = self._restore(blocks, op, index)
                if result is not None:
                    return result
            else:
                return conflict(index, None, "invalid")
        doc["blocks"] = blocks
        doc["revision"] += 1
        inverse.reverse()
        self.memo[(page_id, changeset_id)] = (doc["revision"], inverse)
        return ApplyResult(status="applied", revision=doc["revision"], inverse_operations=inverse)

    def _restore(
        self, blocks: list[dict[str, Any]], op: dict[str, Any], index: int
    ) -> ApplyResult | None:
        def find(block_id: str) -> int | None:
            return next((i for i, b in enumerate(blocks) if b["block_id"] == block_id), None)

        where = find(op["block_id"])
        action = op["action"]
        if action in ("remove", "set"):
            if where is None:
                return self._conflict(index, op["block_id"], "missing")
            if fingerprint(blocks[where]) != op["expected_fingerprint"]:
                return self._conflict(index, op["block_id"], "changed")
            if action == "remove":
                blocks.pop(where)
            else:
                blocks[where] = dict(op["previous"])
        else:
            if where is not None:
                return self._conflict(index, op["block_id"], "duplicate_id")
            after = op.get("after_block_id")
            at = 0
            if after is not None:
                anchor = find(after)
                if anchor is None:
                    return self._conflict(index, after, "anchor_missing")
                at = anchor + 1
            blocks.insert(at, dict(op["previous"]))
        return None

    @staticmethod
    def _conflict(index: int, block_id: str | None, reason: str) -> ApplyResult:
        return ApplyResult(
            status="conflict",
            conflicts=[ApplyConflict(index=index, block_id=block_id, reason=reason)],
        )


@dataclass
class RecordingExecutor:
    """FAKE external tool executor: records calls, optionally fails."""

    calls: list[dict[str, Any]] = field(default_factory=list)
    fail: bool = False

    async def __call__(
        self,
        *,
        user_id: UUID,
        workspace_id: UUID,
        changeset_id: UUID,
        tool: str,
        arguments: dict[str, Any],
    ) -> None:
        self.calls.append({"tool": tool, "arguments": arguments, "changeset_id": changeset_id})
        if self.fail:
            raise RuntimeError("external server exploded")


@dataclass
class CsEnv:
    app: FastAPI
    api: Api
    world: World
    settings: Settings
    docs: FakeDocuments
    service: ChangesetService
    registry: ToolRegistry
    decided_runs: list[UUID]

    @property
    def ws(self) -> UUID:
        return self.world.ws_a

    @property
    def page(self) -> UUID:
        return UUID(self.world.root_a["id"])

    def ctx(
        self,
        actor: Actor,
        *,
        origin: Origin = "agent",
        run_id: UUID | None = None,
        key: str | None = None,
        scopes: frozenset[str] | None = None,
        workspace_id: UUID | None = None,
    ) -> ToolContext:
        return ToolContext(
            user_id=actor.user_id,
            workspace_id=workspace_id or self.ws,
            origin=origin,
            session_factory=self.app.state.session_factory,
            settings=self.settings,
            run_id=run_id,
            idempotency_key=key,
            scopes=scopes,
            services=build_tool_services(self.settings, documents=self.docs),
        )

    async def invoke(self, actor: Actor, tool: str, args: dict[str, Any], **ctx: Any) -> ToolResult:
        return await self.registry.invoke(self.ctx(actor, **ctx), tool, args)

    async def propose_append(self, actor: Actor, text: str = "New paragraph", **ctx: Any) -> UUID:
        result = await self.invoke(
            actor,
            "append_to_page",
            {"page_id": str(self.page), "content_markdown": text},
            **ctx,
        )
        assert result.ok, result.error_message
        assert result.output is not None
        return UUID(result.output["changeset_id"])

    async def propose_update(self, actor: Actor, block_id: str, new_text: str, **ctx: Any) -> UUID:
        result = await self.invoke(
            actor,
            "prepare_page_changes",
            {
                "page_id": str(self.page),
                "operations": [
                    {
                        "op": "update_block",
                        "block_id": block_id,
                        "expected_fingerprint": self.docs.fp(self.page, block_id),
                        "block": {"text": new_text},
                    }
                ],
                "summary": "edit",
            },
            **ctx,
        )
        assert result.ok, result.error_message
        assert result.output is not None
        return UUID(result.output["changeset_id"])

    def url(self, changeset_id: UUID | str, action: str = "") -> str:
        suffix = f"/{action}" if action else ""
        return f"/workspaces/{self.ws}/changesets/{changeset_id}{suffix}"

    async def detail(self, actor: Actor, changeset_id: UUID) -> dict[str, Any]:
        r = await self.api.get(actor, self.url(changeset_id))
        assert r.status_code == 200, r.text
        body: dict[str, Any] = r.json()
        return body

    async def decide(
        self, actor: Actor, changeset_id: UUID, action: str, expect: int = 200
    ) -> dict[str, Any]:
        r = await self.api.post(actor, self.url(changeset_id, action))
        assert r.status_code == expect, r.text
        body: dict[str, Any] = r.json()
        return body

    def event_names(self, detail: dict[str, Any]) -> list[str]:
        return [e["event"] for e in detail["events"]]


@pytest.fixture
def fake_docs() -> FakeDocuments:
    return FakeDocuments()


@pytest.fixture
def cs_env(
    app: FastAPI, api: Api, world: World, settings: Settings, fake_docs: FakeDocuments
) -> CsEnv:
    decided: list[UUID] = []

    async def on_run_decided(run_id: UUID) -> None:
        decided.append(run_id)

    service = ChangesetService(
        session_factory=app.state.session_factory,
        settings=settings,
        documents=fake_docs,
        on_run_decided=on_run_decided,
    )
    app.state.changeset_service = service
    registry = ToolRegistry()
    for spec in build_workspace_tools():
        registry.register(spec)
    fake_docs.seed(UUID(world.root_a["id"]), [("b1", "Alpha"), ("b2", "Beta"), ("b3", "Gamma")])
    return CsEnv(app, api, world, settings, fake_docs, service, registry.freeze(), decided)


async def set_role(
    as_user: Callable[..., Any], owner: Actor, ws: UUID, member: Actor, role: str
) -> None:
    async with as_user(owner.user_id) as s:
        await s.execute(
            text("UPDATE memberships SET role = :r WHERE workspace_id = :w AND user_id = :u"),
            {"r": role, "w": ws, "u": member.user_id},
        )
