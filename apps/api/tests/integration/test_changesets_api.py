# ruff: noqa: F811  (fixtures imported from the shared harness are redefined as arguments)
"""Changesets on real Postgres: propose, decide, apply, undo, RLS and audit.

The collab document service is the labelled FAKE in ``changeset_support`` (deterministic,
contract-shaped). Everything else (RLS roles, services.pages, tool registry) is real.
"""

from __future__ import annotations

import json
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text

from devasya_api.core.errors import ForbiddenError, NotFoundError
from devasya_api.domain.changesets import ChangesetPreview
from devasya_api.services.changesets import Proposal, propose
from tests.integration.changeset_support import (
    OPAQUE_STATE,
    CsEnv,
    RecordingExecutor,
    cs_env,  # noqa: F401
    fake_docs,  # noqa: F401
    set_role,
)

pytestmark = pytest.mark.integration


# ------------------------------------------------------------------ propose
async def test_propose_stores_pending_changeset_with_preview(cs_env: CsEnv) -> None:
    w = cs_env.world
    cid = await cs_env.propose_update(w.editor, "b2", "Beta v2")
    detail = await cs_env.detail(w.editor, cid)
    assert detail["status"] == "awaiting_approval"
    assert detail["operation_type"] == "edit_page"
    assert detail["origin"] == "agent"
    assert detail["page_id"] == str(cs_env.page)
    assert detail["page_title"] == "A root"
    assert detail["source_revision"] == cs_env.docs.doc(cs_env.page)["revision"]
    assert detail["resulting_revision"] is None
    changed = [e for e in detail["preview"]["diff"] if e["kind"] == "changed"]
    assert changed[0]["before"]["text"] == "Beta"
    assert changed[0]["after"]["text"] == "Beta v2"
    assert cs_env.event_names(detail) == ["proposed"]
    # Proposing never touches the document.
    assert cs_env.docs.texts(cs_env.page) == ["Alpha", "Beta", "Gamma"]
    assert cs_env.docs.apply_calls == 0


async def test_append_markdown_preview_and_new_block_ids(cs_env: CsEnv) -> None:
    w = cs_env.world
    cid = await cs_env.propose_append(w.editor, "# Heading\n\n- one\n- two")
    detail = await cs_env.detail(w.editor, cid)
    added = [e["after"] for e in detail["preview"]["diff"] if e["kind"] == "added"]
    assert [(b["type"], b["text"]) for b in added] == [
        ("heading", "Heading"),
        ("bulletListItem", "one"),
        ("bulletListItem", "two"),
    ]
    ids = [op["blocks"][0]["id"] for op in detail["operations"]]
    assert all(UUID(i).version == 4 for i in ids)


async def test_agent_cannot_choose_ids_of_inserted_blocks(cs_env: CsEnv) -> None:
    w = cs_env.world
    result = await cs_env.invoke(
        w.editor,
        "prepare_page_changes",
        {
            "page_id": str(cs_env.page),
            "operations": [
                {
                    "op": "insert_blocks",
                    "position": {"at": "end"},
                    "blocks": [{"id": "b1", "type": "paragraph", "text": "collides"}],
                }
            ],
        },
    )
    assert result.ok, result.error_message
    detail = await cs_env.detail(w.editor, UUID(str(result.changeset_id)))
    assert detail["operations"][0]["blocks"][0]["id"] != "b1"


async def test_stale_proposal_is_refused_with_a_reason(cs_env: CsEnv) -> None:
    w = cs_env.world
    result = await cs_env.invoke(
        w.editor,
        "prepare_page_changes",
        {
            "page_id": str(cs_env.page),
            "operations": [
                {"op": "delete_block", "block_id": "b1", "expected_fingerprint": "00000000"}
            ],
        },
    )
    assert not result.ok
    assert result.error_code == "stale_blocks"


async def test_viewer_cannot_propose(cs_env: CsEnv) -> None:
    w = cs_env.world
    denied = await cs_env.invoke(
        w.viewer, "append_to_page", {"page_id": str(cs_env.page), "content_markdown": "x"}
    )
    assert not denied.ok
    assert denied.error_code == "forbidden"
    # Even bypassing the registry, the service and RLS refuse a viewer.
    with pytest.raises(ForbiddenError):
        await propose(
            cs_env.app.state.session_factory,
            Proposal(
                workspace_id=cs_env.ws,
                user_id=w.viewer.user_id,
                origin="agent",
                operation_type="rename_page",
                page_id=cs_env.page,
                operations=[],
                summary="x",
                preview=ChangesetPreview(),
            ),
        )
    r = await cs_env.api.get(w.viewer, f"/workspaces/{cs_env.ws}/changesets")
    assert r.json()["items"] == []


async def test_non_member_gets_404_everywhere(cs_env: CsEnv) -> None:
    w = cs_env.world
    cid = await cs_env.propose_append(w.editor)
    for method, action in (("get", ""), ("post", "approve"), ("post", "reject"), ("post", "undo")):
        url = cs_env.url(cid, action)
        r = await cs_env.api.get(w.b, url) if method == "get" else await cs_env.api.post(w.b, url)
        assert r.status_code == 404, (action, r.text)
    listing = await cs_env.api.get(w.b, f"/workspaces/{cs_env.ws}/changesets")
    assert listing.status_code == 404
    with pytest.raises(NotFoundError):
        await propose(
            cs_env.app.state.session_factory,
            Proposal(
                workspace_id=cs_env.ws,
                user_id=w.b.user_id,
                origin="agent",
                operation_type="rename_page",
                page_id=cs_env.page,
                operations=[],
                summary="x",
                preview=ChangesetPreview(),
            ),
        )
    assert cs_env.docs.apply_calls == 0


async def test_changesets_are_private_to_their_actor(cs_env: CsEnv) -> None:
    w = cs_env.world
    cid = await cs_env.propose_append(w.editor)
    # The workspace owner is a member, but the changeset belongs to the editor.
    assert (await cs_env.api.get(w.a, cs_env.url(cid))).status_code == 404
    assert (await cs_env.api.post(w.a, cs_env.url(cid, "approve"))).status_code == 404
    listing = await cs_env.api.get(w.a, f"/workspaces/{cs_env.ws}/changesets")
    assert listing.json()["items"] == []
    own = await cs_env.api.get(w.editor, f"/workspaces/{cs_env.ws}/changesets")
    assert [i["id"] for i in own.json()["items"]] == [str(cid)]
    assert cs_env.docs.texts(cs_env.page) == ["Alpha", "Beta", "Gamma"]


async def test_propose_is_idempotent_per_key(cs_env: CsEnv) -> None:
    w = cs_env.world
    first = await cs_env.invoke(
        w.editor,
        "append_to_page",
        {"page_id": str(cs_env.page), "content_markdown": "once"},
        key="run1:step1:call1",
    )
    again = await cs_env.invoke(
        w.editor,
        "append_to_page",
        {"page_id": str(cs_env.page), "content_markdown": "once"},
        key="run1:step1:call1",
    )
    assert first.ok
    assert again.ok
    assert again.reused
    assert first.changeset_id == again.changeset_id
    # The service-level key (registry bypassed) also returns the same changeset.
    proposal = Proposal(
        workspace_id=cs_env.ws,
        user_id=w.editor.user_id,
        origin="agent",
        operation_type="edit_page",
        page_id=cs_env.page,
        operations=[],
        summary="x",
        preview=ChangesetPreview(),
        idempotency_key="run1:step1:call1",
    )
    row = await propose(cs_env.app.state.session_factory, proposal)
    assert row.id == first.changeset_id
    listing = await cs_env.api.get(w.editor, f"/workspaces/{cs_env.ws}/changesets")
    assert len(listing.json()["items"]) == 1


# ------------------------------------------------------------------ approve / reject
async def test_approve_applies_once_and_is_idempotent(cs_env: CsEnv) -> None:
    w = cs_env.world
    cid = await cs_env.propose_update(w.editor, "b2", "Beta v2")
    done = await cs_env.decide(w.editor, cid, "approve")
    assert done["status"] == "applied"
    assert done["resulting_revision"] == cs_env.docs.doc(cs_env.page)["revision"]
    assert done["approved_at"]
    assert done["applied_at"]
    assert cs_env.event_names(done) == ["proposed", "approved", "apply_started", "applied"]
    assert cs_env.docs.texts(cs_env.page) == ["Alpha", "Beta v2", "Gamma"]
    again = await cs_env.decide(w.editor, cid, "approve")
    assert again["status"] == "applied"
    assert cs_env.event_names(again) == cs_env.event_names(done)
    assert cs_env.docs.apply_calls == 1


async def test_concurrent_approves_apply_once(cs_env: CsEnv) -> None:
    import asyncio

    w = cs_env.world
    cid = await cs_env.propose_update(w.editor, "b1", "Alpha v2")
    responses = await asyncio.gather(
        *(cs_env.api.post(w.editor, cs_env.url(cid, "approve")) for _ in range(4))
    )
    assert [r.status_code for r in responses] == [200] * 4
    assert {r.json()["status"] for r in responses} == {"applied"}
    assert cs_env.docs.texts(cs_env.page)[0] == "Alpha v2"
    detail = await cs_env.detail(w.editor, cid)
    assert cs_env.event_names(detail).count("applied") == 1


async def test_reject_then_approve_is_invalid_state(cs_env: CsEnv) -> None:
    w = cs_env.world
    cid = await cs_env.propose_append(w.editor)
    rejected = await cs_env.decide(w.editor, cid, "reject")
    assert rejected["status"] == "rejected"
    assert cs_env.event_names(rejected) == ["proposed", "rejected"]
    again = await cs_env.decide(w.editor, cid, "reject")
    assert again["status"] == "rejected"
    refused = await cs_env.api.post(w.editor, cs_env.url(cid, "approve"))
    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "invalid_state"
    assert cs_env.docs.apply_calls == 0


async def test_applied_changeset_cannot_be_rejected(cs_env: CsEnv) -> None:
    w = cs_env.world
    cid = await cs_env.propose_append(w.editor)
    await cs_env.decide(w.editor, cid, "approve")
    r = await cs_env.api.post(w.editor, cs_env.url(cid, "reject"))
    assert r.status_code == 409


async def test_demoted_actor_cannot_decide(cs_env: CsEnv, as_user: Any) -> None:
    w = cs_env.world
    cid = await cs_env.propose_append(w.editor)
    await set_role(as_user, w.a, cs_env.ws, w.editor, "viewer")
    for action in ("approve", "reject", "undo"):
        r = await cs_env.api.post(w.editor, cs_env.url(cid, action))
        assert r.status_code == 403, (action, r.text)
    assert cs_env.docs.apply_calls == 0
    # Reading their own proposal stays possible.
    assert (await cs_env.detail(w.editor, cid))["status"] == "awaiting_approval"


async def test_conflict_when_the_block_changed_after_the_proposal(cs_env: CsEnv) -> None:
    w = cs_env.world
    cid = await cs_env.propose_update(w.editor, "b2", "Beta v2")
    cs_env.docs.edit_behind_the_back(cs_env.page, "b2", "Someone typed here")
    done = await cs_env.decide(w.editor, cid, "approve")
    assert done["status"] == "conflicted"
    assert done["conflict"]["conflicts"][0]["reason"] == "changed"
    assert done["conflict"]["conflicts"][0]["block_id"] == "b2"
    assert cs_env.docs.texts(cs_env.page) == ["Alpha", "Someone typed here", "Gamma"]
    assert cs_env.event_names(done)[-1] == "conflicted"
    again = await cs_env.api.post(w.editor, cs_env.url(cid, "approve"))
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "invalid_state"


async def test_unrelated_concurrent_edit_is_not_a_conflict(cs_env: CsEnv) -> None:
    w = cs_env.world
    cid = await cs_env.propose_update(w.editor, "b2", "Beta v2")
    cs_env.docs.edit_behind_the_back(cs_env.page, "b3", "Gamma edited elsewhere")
    done = await cs_env.decide(w.editor, cid, "approve")
    assert done["status"] == "applied"
    assert cs_env.docs.texts(cs_env.page) == ["Alpha", "Beta v2", "Gamma edited elsewhere"]


async def test_document_service_down_keeps_approved_and_allows_retry(cs_env: CsEnv) -> None:
    w = cs_env.world
    cid = await cs_env.propose_update(w.editor, "b1", "Alpha v2")
    cs_env.docs.down = True
    r = await cs_env.api.post(w.editor, cs_env.url(cid, "approve"))
    assert r.status_code == 503
    assert r.json()["error"]["code"] == "document_service_unavailable"
    detail = await cs_env.detail(w.editor, cid)
    assert detail["status"] == "approved"
    assert "apply_failed" in cs_env.event_names(detail)
    cs_env.docs.down = False
    done = await cs_env.decide(w.editor, cid, "approve")
    assert done["status"] == "applied"
    assert cs_env.docs.texts(cs_env.page)[0] == "Alpha v2"


async def test_proposing_without_a_document_service_is_503(cs_env: CsEnv) -> None:
    w = cs_env.world
    cs_env.docs.down = True
    result = await cs_env.invoke(
        w.editor, "append_to_page", {"page_id": str(cs_env.page), "content_markdown": "x"}
    )
    assert not result.ok
    assert result.error_code == "document_service_unavailable"
    assert result.retryable


# ------------------------------------------------------------------ undo
async def test_undo_restores_content_and_marks_original_reverted(cs_env: CsEnv) -> None:
    w = cs_env.world
    cid = await cs_env.propose_update(w.editor, "b2", "Beta v2")
    await cs_env.decide(w.editor, cid, "approve")
    r = await cs_env.api.post(w.editor, cs_env.url(cid, "undo"))
    assert r.status_code == 201, r.text
    body = r.json()
    assert OPAQUE_STATE not in r.text
    assert body["revert"]["operation_type"] == "revert"
    assert body["revert"]["status"] == "applied"
    assert body["revert"]["reverts_changeset_id"] == str(cid)
    assert body["original"]["status"] == "reverted"
    assert body["original"]["reverted_by_changeset_id"] == body["revert"]["id"]
    assert body["original"]["reverted_at"]
    assert cs_env.docs.texts(cs_env.page) == ["Alpha", "Beta", "Gamma"]
    assert "reverted" in cs_env.event_names(body["original"])
    # The stored restore payload is opaque to clients.
    assert body["revert"]["operations"] == [{"op": "restore", "block_id": "b2"}]
    again = await cs_env.api.post(w.editor, cs_env.url(cid, "undo"))
    assert again.status_code == 409


async def test_undo_conflicts_when_the_block_was_edited_after_apply(cs_env: CsEnv) -> None:
    w = cs_env.world
    cid = await cs_env.propose_update(w.editor, "b2", "Beta v2")
    await cs_env.decide(w.editor, cid, "approve")
    cs_env.docs.edit_behind_the_back(cs_env.page, "b2", "Edited after the agent")
    r = await cs_env.api.post(w.editor, cs_env.url(cid, "undo"))
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "undo_conflict"
    assert OPAQUE_STATE not in r.text
    assert cs_env.docs.texts(cs_env.page)[1] == "Edited after the agent"
    original = await cs_env.detail(w.editor, cid)
    assert original["status"] == "applied"
    assert original["reverted_by_changeset_id"] is None


async def test_undo_of_pending_or_revert_changeset_is_refused(cs_env: CsEnv) -> None:
    w = cs_env.world
    pending = await cs_env.propose_append(w.editor)
    assert (await cs_env.api.post(w.editor, cs_env.url(pending, "undo"))).status_code == 409
    cid = await cs_env.propose_update(w.editor, "b1", "Alpha v2")
    await cs_env.decide(w.editor, cid, "approve")
    undone = (await cs_env.api.post(w.editor, cs_env.url(cid, "undo"))).json()
    revert_id = undone["revert"]["id"]
    again = await cs_env.api.post(w.editor, cs_env.url(revert_id, "undo"))
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "not_undoable"


async def test_undo_with_document_service_down_leaves_original_undoable(cs_env: CsEnv) -> None:
    w = cs_env.world
    cid = await cs_env.propose_update(w.editor, "b1", "Alpha v2")
    await cs_env.decide(w.editor, cid, "approve")
    cs_env.docs.down = True
    r = await cs_env.api.post(w.editor, cs_env.url(cid, "undo"))
    assert r.status_code == 503
    cs_env.docs.down = False
    assert (await cs_env.api.post(w.editor, cs_env.url(cid, "undo"))).status_code == 201
    assert cs_env.docs.texts(cs_env.page)[0] == "Alpha"


# ------------------------------------------------------------------ page operations
async def test_create_page_with_content_applies_and_undoes(cs_env: CsEnv) -> None:
    w = cs_env.world
    result = await cs_env.invoke(
        w.editor,
        "create_page",
        {"title": "Agent page", "content_markdown": "# Plan\n\n- step one"},
    )
    assert result.ok, result.error_message
    assert result.output is not None
    cid = UUID(result.output["changeset_id"])
    page_id = UUID(result.output["page_id"])
    gone = await cs_env.api.get(w.editor, f"/workspaces/{cs_env.ws}/pages/{page_id}")
    assert gone.status_code == 404  # nothing exists before approval
    done = await cs_env.decide(w.editor, cid, "approve")
    assert done["status"] == "applied"
    page = await cs_env.api.get(w.editor, f"/workspaces/{cs_env.ws}/pages/{page_id}")
    assert page.status_code == 200
    assert page.json()["title"] == "Agent page"
    assert cs_env.docs.texts(page_id) == ["Plan", "step one"]
    undone = await cs_env.api.post(w.editor, cs_env.url(cid, "undo"))
    assert undone.status_code == 201, undone.text
    assert (
        await cs_env.api.get(w.editor, f"/workspaces/{cs_env.ws}/pages/{page_id}")
    ).status_code == 404


async def test_rename_and_move_apply_and_undo(cs_env: CsEnv) -> None:
    w = cs_env.world
    child = UUID(w.child_a["id"])
    other = UUID(w.other_a["id"])
    page_url = f"/workspaces/{cs_env.ws}/pages/{child}"

    rename = await cs_env.invoke(
        w.editor, "rename_page", {"page_id": str(child), "title": "Renamed child"}
    )
    assert rename.ok
    rid = rename.changeset_id
    assert rid is not None
    assert (await cs_env.api.get(w.editor, page_url)).json()["title"] == "A child"
    assert (await cs_env.decide(w.editor, rid, "approve"))["status"] == "applied"
    assert (await cs_env.api.get(w.editor, page_url)).json()["title"] == "Renamed child"
    assert (await cs_env.api.post(w.editor, cs_env.url(rid, "undo"))).status_code == 201
    assert (await cs_env.api.get(w.editor, page_url)).json()["title"] == "A child"

    move = await cs_env.invoke(
        w.editor, "move_page", {"page_id": str(child), "new_parent_page_id": str(other)}
    )
    assert move.ok
    mid = move.changeset_id
    assert mid is not None
    assert (await cs_env.decide(w.editor, mid, "approve"))["status"] == "applied"
    assert (await cs_env.api.get(w.editor, page_url)).json()["parent_page_id"] == str(other)
    assert (await cs_env.api.post(w.editor, cs_env.url(mid, "undo"))).status_code == 201
    assert (await cs_env.api.get(w.editor, page_url)).json()["parent_page_id"] == w.root_a["id"]


async def test_move_below_own_descendant_is_refused(cs_env: CsEnv) -> None:
    w = cs_env.world
    result = await cs_env.invoke(
        w.editor,
        "move_page",
        {"page_id": w.root_a["id"], "new_parent_page_id": w.child_a["id"]},
    )
    assert not result.ok
    assert result.error_code == "invalid_parent"


async def test_archive_and_undo_restore_the_subtree(cs_env: CsEnv) -> None:
    w = cs_env.world
    root, child = w.root_a["id"], w.child_a["id"]
    result = await cs_env.invoke(w.editor, "archive_page", {"page_id": root})
    assert result.ok
    cid = result.changeset_id
    assert cid is not None
    detail = await cs_env.detail(w.editor, cid)
    assert "1 sub-pages" in detail["summary"]
    assert (await cs_env.decide(w.editor, cid, "approve"))["status"] == "applied"
    for page in (root, child):
        r = await cs_env.api.get(w.editor, f"/workspaces/{cs_env.ws}/pages/{page}")
        assert r.status_code == 404
    undone = await cs_env.api.post(w.editor, cs_env.url(cid, "undo"))
    assert undone.status_code == 201, undone.text
    for page in (root, child):
        r = await cs_env.api.get(w.editor, f"/workspaces/{cs_env.ws}/pages/{page}")
        assert r.status_code == 200
    child_body = (await cs_env.api.get(w.editor, f"/workspaces/{cs_env.ws}/pages/{child}")).json()
    assert child_body["parent_page_id"] == root


async def test_page_operation_failing_marks_failed_and_rolls_back(cs_env: CsEnv) -> None:
    w = cs_env.world
    child = w.child_a["id"]
    result = await cs_env.invoke(w.editor, "archive_page", {"page_id": child})
    assert result.ok
    cid = result.changeset_id
    assert cid is not None
    # The owner archives the page first, so the approval cannot apply.
    r = await cs_env.api.delete(w.a, f"/workspaces/{cs_env.ws}/pages/{child}")
    assert r.status_code == 204
    done = await cs_env.decide(w.editor, cid, "approve")
    assert done["status"] == "failed"
    assert done["error_code"] == "not_found"
    assert cs_env.event_names(done)[-1] == "apply_failed"


# ------------------------------------------------------------------ agent run resume
async def test_last_decision_of_a_run_requests_resume(cs_env: CsEnv, as_user: Any) -> None:
    w = cs_env.world
    run_id = uuid4()
    async with as_user(w.editor.user_id) as s:
        await s.execute(
            text(
                "INSERT INTO agent_runs (id, workspace_id, user_id, request, thread_id) "
                "VALUES (:id, :w, :u, 'test run', :t)"
            ),
            {"id": run_id, "w": cs_env.ws, "u": w.editor.user_id, "t": str(run_id)},
        )
    first = await cs_env.propose_append(w.editor, "one", run_id=run_id, key="run:a:1")
    second = await cs_env.propose_append(w.editor, "two", run_id=run_id, key="run:a:2")

    async def resume_flag() -> object:
        async with as_user(w.editor.user_id) as s:
            return (
                await s.execute(
                    text("SELECT resume_requested_at FROM agent_runs WHERE id = :i"),
                    {"i": run_id},
                )
            ).scalar_one()

    await cs_env.decide(w.editor, first, "approve")
    assert cs_env.decided_runs == []
    assert await resume_flag() is None
    listing = await cs_env.api.get(
        w.editor, f"/workspaces/{cs_env.ws}/changesets", run_id=str(run_id), status="applied"
    )
    assert [i["id"] for i in listing.json()["items"]] == [str(first)]
    await cs_env.decide(w.editor, second, "reject")
    assert cs_env.decided_runs == [run_id]
    assert await resume_flag() is not None


# ------------------------------------------------------------------ external tools
async def _external(cs_env: CsEnv) -> UUID:
    row = await propose(
        cs_env.app.state.session_factory,
        Proposal(
            workspace_id=cs_env.ws,
            user_id=cs_env.world.editor.user_id,
            origin="agent",
            operation_type="external_tool_call",
            page_id=None,
            operations=[{"tool": "mcp:crm:create_ticket", "arguments": {"title": "t"}}],
            summary="Create a ticket",
            preview=ChangesetPreview(page_title=""),
        ),
    )
    return row.id


async def test_external_tool_call_without_executor_is_503(cs_env: CsEnv) -> None:
    w = cs_env.world
    cid = await _external(cs_env)
    r = await cs_env.api.post(w.editor, cs_env.url(cid, "approve"))
    assert r.status_code == 503
    assert r.json()["error"]["code"] == "external_tools_unavailable"
    assert (await cs_env.detail(w.editor, cid))["status"] == "awaiting_approval"


async def test_external_tool_call_runs_once_after_approval(cs_env: CsEnv) -> None:
    w = cs_env.world
    executor = RecordingExecutor()
    cs_env.service.external_executor = executor
    cid = await _external(cs_env)
    assert executor.calls == []
    done = await cs_env.decide(w.editor, cid, "approve")
    assert done["status"] == "applied"
    assert executor.calls == [
        {
            "tool": "mcp:crm:create_ticket",
            "arguments": {"title": "t"},
            "changeset_id": cid,
        }
    ]
    await cs_env.decide(w.editor, cid, "approve")
    assert len(executor.calls) == 1


async def test_failed_external_call_is_never_retried(cs_env: CsEnv) -> None:
    w = cs_env.world
    executor = RecordingExecutor(fail=True)
    cs_env.service.external_executor = executor
    cid = await _external(cs_env)
    done = await cs_env.decide(w.editor, cid, "approve")
    assert done["status"] == "failed"
    assert done["error_code"] == "external_call_failed"
    again = await cs_env.api.post(w.editor, cs_env.url(cid, "approve"))
    assert again.status_code == 409
    assert len(executor.calls) == 1
    assert "exploded" not in json.dumps(done)


# ------------------------------------------------------------------ audit
async def test_audit_rows_for_tools_and_events(cs_env: CsEnv, as_user: Any) -> None:
    w = cs_env.world
    cid = await cs_env.propose_update(w.editor, "b1", "Alpha v2", key="audit:key:0001")
    denied = await cs_env.invoke(
        w.viewer, "rename_page", {"page_id": str(cs_env.page), "title": "nope"}
    )
    assert denied.error_code == "forbidden"
    await cs_env.decide(w.editor, cid, "approve")
    undone = await cs_env.api.post(w.editor, cs_env.url(cid, "undo"))
    assert undone.status_code == 201
    async with as_user(w.editor.user_id) as s:
        rows = (
            await s.execute(
                text(
                    "SELECT tool_name, status, changeset_id, origin FROM tool_invocations "
                    "WHERE user_id = :u AND workspace_id = :w"
                ),
                {"u": w.editor.user_id, "w": cs_env.ws},
            )
        ).all()
    assert [(r.tool_name, r.status, r.changeset_id) for r in rows] == [
        ("prepare_page_changes", "awaiting_approval", cid)
    ]
    async with as_user(w.viewer.user_id) as s:
        denied_rows = (
            await s.execute(
                text(
                    "SELECT status, error_code FROM tool_invocations "
                    "WHERE user_id = :u AND workspace_id = :w"
                ),
                {"u": w.viewer.user_id, "w": cs_env.ws},
            )
        ).all()
    assert [(r.status, r.error_code) for r in denied_rows] == [("denied", "forbidden")]
    original = await cs_env.detail(w.editor, cid)
    assert cs_env.event_names(original) == [
        "proposed",
        "approved",
        "apply_started",
        "applied",
        "undo_requested",
        "reverted",
    ]
    revert = await cs_env.detail(w.editor, UUID(undone.json()["revert"]["id"]))
    assert cs_env.event_names(revert) == ["proposed", "approved", "apply_started", "applied"]


async def test_audit_arguments_do_not_store_document_text(cs_env: CsEnv, as_user: Any) -> None:
    w = cs_env.world
    secret = "CONFIDENTIAL-PARAGRAPH-TEXT"  # noqa: S105 - marker text, not a credential
    await cs_env.propose_append(w.editor, secret)
    async with as_user(w.editor.user_id) as s:
        stored = (
            await s.execute(
                text("SELECT arguments::text FROM tool_invocations WHERE user_id = :u"),
                {"u": w.editor.user_id},
            )
        ).scalar_one()
    assert secret not in stored
