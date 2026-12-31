"""V0/V1: captures and started tasks are recorded in the conversation they came from."""

# ruff: noqa: F811
from __future__ import annotations

from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI

from tests.integration.agent_support import AgentEnv, agent_env, settings  # noqa: F401
from tests.integration.conftest import Api, World

pytestmark = pytest.mark.integration


class _Queue:
    async def enqueue(self, run_id: UUID, attempts: int = 0) -> bool:
        return True

    async def on_run_decided(self, run_id: UUID) -> None:
        return None


@pytest.fixture
def queue(app: FastAPI, agent_env: AgentEnv) -> None:
    app.state.agent_queue = _Queue()
    app.state.llm_provider = agent_env.llm


def path(ws: UUID) -> str:
    return f"/workspaces/{ws}/conversations/actions"


async def test_capture_action_creates_a_conversation_with_both_messages(
    api: Api, world: World
) -> None:
    page_id = world.root_a["id"]
    r = await api.post(
        world.a,
        path(world.ws_a),
        {"text": "Save: the root note", "action": "capture", "page_id": page_id},
    )
    assert r.status_code == 201, r.text
    body: dict[str, Any] = r.json()
    assert body["user_message"]["content"] == "Save: the root note"
    assistant = body["assistant_message"]
    assert assistant["status"] == "completed"
    assert assistant["content"] == "Saved as a page: A root."
    assert assistant["metadata"] == {
        "kind": "action",
        "action": {"type": "capture", "page_id": page_id, "title": "A root"},
    }
    conversation_id = body["conversation_id"]

    # A second action reuses the conversation, and both turns are in its history.
    again = await api.post(
        world.a,
        path(world.ws_a),
        {
            "conversation_id": conversation_id,
            "text": "and this one",
            "action": "capture",
            "page_id": world.other_a["id"],
        },
    )
    assert again.status_code == 201, again.text
    assert again.json()["conversation_id"] == conversation_id
    detail = (
        await api.get(world.a, f"/workspaces/{world.ws_a}/conversations/{conversation_id}")
    ).json()
    assert [m["role"] for m in detail["messages"]] == ["user", "assistant", "user", "assistant"]
    assert detail["conversation"]["title"] == "Save: the root note"


async def test_task_action_links_the_run(api: Api, world: World, queue: None) -> None:
    run = await api.post(
        world.a, f"/workspaces/{world.ws_a}/agent/runs", {"request": "Update the A root page\nmore"}
    )
    assert run.status_code == 202, run.text
    run_id = run.json()["id"]
    r = await api.post(
        world.a,
        path(world.ws_a),
        {"text": "Update the A root page", "action": "task", "run_id": run_id},
    )
    assert r.status_code == 201, r.text
    meta = r.json()["assistant_message"]["metadata"]
    assert meta == {
        "kind": "action",
        "action": {"type": "task", "run_id": run_id, "title": "Update the A root page"},
    }


async def test_ids_from_other_workspaces_or_users_are_not_found(
    api: Api, world: World, queue: None
) -> None:
    # Bob's page, from Alice's workspace path: not found (RLS and the workspace filter).
    r = await api.post(
        world.a,
        path(world.ws_a),
        {"text": "x", "action": "capture", "page_id": world.page_b["id"]},
    )
    assert r.status_code == 404
    # A made-up page id.
    r = await api.post(
        world.a, path(world.ws_a), {"text": "x", "action": "capture", "page_id": str(uuid4())}
    )
    assert r.status_code == 404
    # Bob cannot record into Alice's workspace at all.
    r = await api.post(
        world.b,
        path(world.ws_a),
        {"text": "x", "action": "capture", "page_id": world.root_a["id"]},
    )
    assert r.status_code == 404
    # The editor's run is not Alice's to record.
    run = await api.post(
        world.editor, f"/workspaces/{world.ws_a}/agent/runs", {"request": "Tidy up"}
    )
    assert run.status_code == 202, run.text
    r = await api.post(
        world.a, path(world.ws_a), {"text": "x", "action": "task", "run_id": run.json()["id"]}
    )
    assert r.status_code == 404
    # Another user's conversation is not found either.
    mine = await api.post(
        world.a,
        path(world.ws_a),
        {"text": "x", "action": "capture", "page_id": world.root_a["id"]},
    )
    r = await api.post(
        world.editor,
        path(world.ws_a),
        {
            "conversation_id": mine.json()["conversation_id"],
            "text": "x",
            "action": "capture",
            "page_id": world.root_a["id"],
        },
    )
    assert r.status_code == 404


async def test_missing_target_and_unknown_fields_are_rejected(api: Api, world: World) -> None:
    r = await api.post(world.a, path(world.ws_a), {"text": "x", "action": "capture"})
    assert r.status_code == 422
    r = await api.post(world.a, path(world.ws_a), {"text": "x", "action": "task"})
    assert r.status_code == 422
    r = await api.post(
        world.a,
        path(world.ws_a),
        {"text": "x", "action": "capture", "page_id": world.root_a["id"], "content": "forged"},
    )
    assert r.status_code == 422


async def test_original_voice_transcript_is_kept_on_the_user_message(
    api: Api, world: World
) -> None:
    """M10: a corrected voice transcript keeps what was heard, only when it differs."""
    page_id = world.root_a["id"]
    r = await api.post(
        world.a,
        path(world.ws_a),
        {
            "text": "Save: call Anna on Friday",
            "original_text": "Save: call Ana on fried egg",
            "action": "capture",
            "page_id": page_id,
        },
    )
    assert r.status_code == 201, r.text
    body: dict[str, Any] = r.json()
    assert body["user_message"]["content"] == "Save: call Anna on Friday"
    assert body["user_message"]["metadata"] == {"original_text": "Save: call Ana on fried egg"}
    # The assistant line is unchanged: nothing the client sends becomes assistant content.
    assert body["assistant_message"]["content"] == "Saved as a page: A root."
    detail = (
        await api.get(world.a, f"/workspaces/{world.ws_a}/conversations/{body['conversation_id']}")
    ).json()
    assert detail["messages"][0]["metadata"] == {"original_text": "Save: call Ana on fried egg"}

    # Same words (or only surrounding spaces): nothing extra is stored.
    same = await api.post(
        world.a,
        path(world.ws_a),
        {
            "text": "Save: x",
            "original_text": "  Save: x ",
            "action": "capture",
            "page_id": page_id,
        },
    )
    assert same.status_code == 201, same.text
    assert same.json()["user_message"]["metadata"] == {}

    # The field is length-limited and may not be empty.
    for bad in ("", "y" * 2001):
        r = await api.post(
            world.a,
            path(world.ws_a),
            {"text": "Save: x", "original_text": bad, "action": "capture", "page_id": page_id},
        )
        assert r.status_code == 422, (len(bad), r.text)


async def test_a_viewer_cannot_record_a_save(api: Api, world: World) -> None:
    """A viewer can't capture, so a "Saved as a page" row from them would be false (M10 G1)."""
    r = await api.post(
        world.viewer,
        path(world.ws_a),
        {"text": "Save: x", "action": "capture", "page_id": world.root_a["id"]},
    )
    assert r.status_code == 403, r.text
    ok = await api.post(
        world.editor,
        path(world.ws_a),
        {"text": "Save: x", "action": "capture", "page_id": world.root_a["id"]},
    )
    assert ok.status_code == 201, ok.text
