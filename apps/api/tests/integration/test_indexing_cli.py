# ruff: noqa: F811  (fixtures imported from the shared harness are redefined as arguments)
"""``python -m devasya_api.cli.index`` against real Postgres as devasya_worker."""

from __future__ import annotations

import json
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import text

from devasya_api.cli.index import build_parser, dead_letters, health, rebuild
from tests.integration.knowledge_support import (
    KnowledgeEnv,
    kenv,  # noqa: F401
    seed_corpus,
)

pytestmark = pytest.mark.integration


async def _events(env: KnowledgeEnv, workspace_id: Any) -> list[dict[str, Any]]:
    async with env.worker_sessions() as s:
        rows = await s.execute(
            text(
                "SELECT aggregate_id, payload, actor_user_id FROM outbox_events "
                "WHERE workspace_id = :w AND event_type = 'page.index.requested'"
            ),
            {"w": workspace_id},
        )
        return [dict(r._mapping) for r in rows]


def test_scope_is_mandatory() -> None:
    parser = build_parser()
    with pytest.raises(SystemExit):
        parser.parse_args(["rebuild"])
    with pytest.raises(SystemExit):
        parser.parse_args(["rebuild", "--page", str(uuid4())])


async def test_rebuild_queues_events_for_the_scope_only(
    kenv: KnowledgeEnv, make_actor: Any
) -> None:
    c = await seed_corpus(kenv, make_actor)
    out = await rebuild(kenv.worker_engine, c.a.workspace_id, None)
    assert out["requested_pages"] == 3
    events = await _events(kenv, c.a.workspace_id)
    assert {e["aggregate_id"] for e in events} == set(c.a.pages.values())
    assert all(e["actor_user_id"] is None for e in events)
    assert all(e["payload"]["reason"] == "rebuild" and e["payload"]["v"] == 1 for e in events)
    assert await _events(kenv, c.b.workspace_id) == []  # other workspace untouched

    one = await rebuild(kenv.worker_engine, c.b.workspace_id, c.b.pages["Zebra plans"])
    assert one["requested_pages"] == 1


async def test_rebuild_rejects_pages_outside_the_workspace_and_skips_archived(
    kenv: KnowledgeEnv, make_actor: Any
) -> None:
    c = await seed_corpus(kenv, make_actor)
    with pytest.raises(LookupError):
        await rebuild(kenv.worker_engine, c.a.workspace_id, c.b.pages["Zebra plans"])
    assert await _events(kenv, c.a.workspace_id) == []
    await kenv.archive_page(c.a, "Budget")
    out = await rebuild(kenv.worker_engine, c.a.workspace_id, None)
    assert out["requested_pages"] == 2


async def test_rebuilt_events_are_handled_without_duplicates(
    kenv: KnowledgeEnv, make_actor: Any
) -> None:
    c = await seed_corpus(kenv, make_actor)
    await rebuild(kenv.worker_engine, c.a.workspace_id, None)
    await kenv.index_all(c.a)
    assert len(await kenv.embeddings(c.a.pages["Search architecture"])) == 4
    assert (await kenv.status(c.a.pages["Search architecture"]))["status"] == "indexed"


async def test_health_and_dead_letters_expose_no_text(kenv: KnowledgeEnv, make_actor: Any) -> None:
    c = await seed_corpus(kenv, make_actor)
    await kenv.project(c.a, "Budget", [])  # pending status, no events needed
    report = await health(kenv.worker_engine, c.a.workspace_id)
    assert report["status_counts"] == {"indexed": 2, "pending": 1}
    assert report["oldest_pending_age_seconds"] >= 0
    assert report["dead_letters"] == 0

    # Dead-letter an indexing event by failing it until attempts are exhausted.
    t = await kenv.tenant(make_actor("Dee"), {"Doc": []})
    event = await kenv.project(
        t,
        "Doc",
        [
            __import__("tests.integration.knowledge_support", fromlist=["BlockSpec"]).BlockSpec(
                "d", "secret words"
            )
        ],
    )
    async with kenv.worker_sessions() as s, s.begin():
        await s.execute(
            text(
                "UPDATE outbox_events SET dead_lettered_at = now(), attempts = 3, "
                "last_error = 'RuntimeError: contains secret words' WHERE id = :i"
            ),
            {"i": event},
        )
    listing = await dead_letters(kenv.worker_engine, 500)
    mine = [d for d in listing["dead_letters"] if d["event_id"] == str(event)]
    assert mine == [
        {
            "event_id": str(event),
            "workspace_id": str(t.workspace_id),
            "event_type": "page.projection.updated",
            "error_class": "RuntimeError",
            "attempts": 3,
            "dead_lettered_at": mine[0]["dead_lettered_at"],
        }
    ]
    scoped = await health(kenv.worker_engine, t.workspace_id)
    assert scoped["dead_letters"] == 1
    assert "secret" not in json.dumps(listing) + json.dumps(scoped)
