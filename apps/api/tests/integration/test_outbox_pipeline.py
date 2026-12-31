# ruff: noqa: F811  (pytest fixtures imported from the shared harness are redefined as arguments)
"""Outbox relay and job behaviour against real Postgres and Redis."""

from __future__ import annotations

import asyncio
import uuid

import pytest
from arq.connections import ArqRedis
from arq.worker import Worker

from devasya_api.workers.events import Handler, HandlerContext, default_handlers
from devasya_api.workers.jobs import process_outbox_event
from devasya_api.workers.readiness import check_readiness
from devasya_api.workers.relay import RelayUnavailableError
from devasya_api.workers.settings import shutdown, startup

from .test_outbox_support import Harness, harness  # noqa: F401

pytestmark = pytest.mark.integration


class Counter:
    def __init__(self, *, fail_first: int = 0, always_fail: bool = False) -> None:
        self.calls = 0
        self.fail_first = fail_first
        self.always_fail = always_fail

    async def __call__(self, ctx: HandlerContext) -> None:
        self.calls += 1
        if self.always_fail or self.calls <= self.fail_first:
            raise RuntimeError("handler boom")


def _handlers(counter: Counter) -> dict[str, Handler]:
    return {k: counter for k in default_handlers()}


async def test_successful_processing_with_real_arq_worker(
    harness: Harness, capfd: pytest.CaptureFixture[str]
) -> None:
    event_id = await harness.insert_event()
    assert await harness.relay().poll_once() == 1
    claimed = await harness.state(event_id)
    assert claimed is not None
    assert claimed.claimed
    assert claimed.attempts == 1

    worker = Worker(
        functions=[process_outbox_event],
        queue_name=harness.settings.arq_queue_name,
        redis_pool=harness.redis,
        burst=True,
        handle_signals=False,
        keep_result=0,
        poll_delay=0.05,
        on_startup=startup,
        on_shutdown=shutdown,
        ctx={"settings": harness.settings, "relay_scope": [harness.workspace_id]},
    )
    try:
        await asyncio.wait_for(worker.main(), 20)
    finally:
        await worker.close()

    state = await harness.state(event_id)
    assert state is not None
    assert state.processed
    assert not state.dead_lettered
    assert not state.claimed
    assert state.receipts == 1
    assert state.last_error is None
    log_lines = [line for line in capfd.readouterr().err.splitlines() if str(event_id) in line]
    assert any('"message": "outbox event processed"' in line for line in log_lines)


async def test_handler_failure_is_retried_with_backoff(harness: Harness) -> None:
    counter = Counter(fail_first=1)
    event_id = await harness.insert_event()
    assert await harness.relay().poll_once() == 1
    outcome = await process_outbox_event(harness.job_ctx(_handlers(counter)), str(event_id))
    assert outcome == "retry_scheduled"

    state = await harness.state(event_id)
    assert state is not None
    assert not state.processed
    assert not state.dead_lettered
    assert not state.claimed
    assert state.available_in_future
    assert state.attempts == 1
    assert state.receipts == 0
    assert state.last_error == "RuntimeError: handler boom"

    await harness.make_due(event_id)
    assert await harness.relay().poll_once() == 1
    outcome = await process_outbox_event(harness.job_ctx(_handlers(counter)), str(event_id))
    assert outcome == "processed"
    state = await harness.state(event_id)
    assert state is not None
    assert state.processed
    assert state.attempts == 2
    assert state.receipts == 1
    assert counter.calls == 2


async def test_duplicate_delivery_has_one_receipt_and_one_side_effect(harness: Harness) -> None:
    counter = Counter()
    event_id = await harness.insert_event()
    await harness.relay().poll_once()
    ctx = harness.job_ctx(_handlers(counter))
    assert await process_outbox_event(ctx, str(event_id)) == "processed"
    assert await process_outbox_event(ctx, str(event_id)) == "already_finished"
    state = await harness.state(event_id)
    assert state is not None
    assert state.receipts == 1
    assert counter.calls == 1


async def test_existing_receipt_is_only_acknowledged(harness: Harness) -> None:
    counter = Counter()
    event_id = await harness.insert_event()
    await harness.relay().poll_once()
    async with harness.worker_sessions() as session, session.begin():
        from sqlalchemy import text

        await session.execute(
            text("INSERT INTO outbox_event_receipts (event_id, handler) VALUES (:i, :h)"),
            {"i": event_id, "h": "core.page.created"},
        )
    outcome = await process_outbox_event(harness.job_ctx(_handlers(counter)), str(event_id))
    assert outcome == "acknowledged_from_receipt"
    state = await harness.state(event_id)
    assert state is not None
    assert state.processed
    assert state.receipts == 1
    assert counter.calls == 0


async def test_worker_restart_reclaims_stale_claim(harness: Harness) -> None:
    event_id = await harness.insert_event()
    assert await harness.relay().poll_once() == 1
    # A second (restarted) relay must not take a live claim...
    assert await harness.relay().poll_once() == 0
    # ...but reclaims it once the lease has expired.
    await harness.update(event_id, "claimed_at = now() - interval '1 hour'")
    assert await harness.relay().poll_once() == 1
    state = await harness.state(event_id)
    assert state is not None
    assert state.claimed
    assert state.attempts == 2
    assert not state.processed
    assert await process_outbox_event(harness.job_ctx(), str(event_id)) == "processed"


async def test_redis_unavailable_marks_nothing_processed(harness: Harness) -> None:
    event_id = await harness.insert_event()
    dead_redis = ArqRedis(host="127.0.0.1", port=1)  # nothing listens here
    relay = harness.relay(dead_redis)
    with pytest.raises(RelayUnavailableError):
        await relay.poll_once()
    state = await harness.state(event_id)
    assert state is not None
    assert not state.processed
    assert not state.claimed
    assert state.attempts == 0

    stop = asyncio.Event()
    task = asyncio.create_task(relay.run(stop))
    await asyncio.sleep(0.4)
    stop.set()
    await asyncio.wait_for(task, 5)
    assert relay.health.consecutive_failures >= 1
    assert relay.health.last_error is not None
    readiness = await check_readiness(harness.worker_sessions, dead_redis, relay.health)
    assert not readiness.ready
    assert {"redis", "relay"} <= set(readiness.failing)
    state = await harness.state(event_id)
    assert state is not None
    assert not state.processed

    # Once Redis is back the same event flows through.
    assert await harness.relay().poll_once() == 1
    await dead_redis.aclose()


async def test_rolled_back_transaction_produces_no_event(harness: Harness) -> None:
    kept = await harness.insert_event()  # creates the tenant
    rolled_back = await harness.insert_event(commit=False)
    assert await harness.state(rolled_back) is None
    assert await harness.relay().poll_once() == 1  # only the committed one
    assert (await harness.state(kept)) is not None


async def test_concurrent_relays_never_claim_the_same_event(harness: Harness) -> None:
    ids = {await harness.insert_event() for _ in range(24)}
    settings = harness.settings.model_copy(update={"outbox_batch_size": 10})
    harness.settings = settings
    relays = [harness.relay() for _ in range(4)]
    seen: list[uuid.UUID] = []
    for _ in range(4):
        batches = await asyncio.gather(*(r._claim() for r in relays))
        for batch in batches:
            seen.extend(batch)
    assert len(seen) == len(set(seen)) == len(ids)
    assert set(seen) == ids


async def test_poison_event_is_dead_lettered_after_max_attempts(harness: Harness) -> None:
    counter = Counter(always_fail=True)
    event_id = await harness.insert_event()
    for attempt in range(1, harness.settings.outbox_max_attempts + 1):
        await harness.make_due(event_id)
        assert await harness.relay().poll_once() == 1
        outcome = await process_outbox_event(harness.job_ctx(_handlers(counter)), str(event_id))
        expected = (
            "dead_lettered"
            if attempt == harness.settings.outbox_max_attempts
            else "retry_scheduled"
        )
        assert outcome == expected
    state = await harness.state(event_id)
    assert state is not None
    assert state.dead_lettered
    assert not state.processed
    assert state.attempts == 3
    assert state.receipts == 0
    await harness.make_due(event_id)
    assert await harness.relay().poll_once() == 0


async def test_unknown_type_and_invalid_payload_are_dead_lettered_without_values(
    harness: Harness,
) -> None:
    unknown = await harness.insert_event("thing.happened")
    invalid = await harness.insert_event(
        "page.created", {"v": 1, "page_id": "SECRET-VALUE-123", "parent_page_id": None}
    )
    wrong_version = await harness.insert_event("page.created", {"v": 2, "page_id": "x"})
    assert await harness.relay().poll_once() == 3
    for event_id in (unknown, invalid, wrong_version):
        assert await process_outbox_event(harness.job_ctx(), str(event_id)) == "dead_lettered"
        state = await harness.state(event_id)
        assert state is not None
        assert state.dead_lettered
        assert not state.processed
        assert state.receipts == 0
        assert state.last_error is not None
        assert "SECRET" not in state.last_error
        assert len(state.last_error) <= 1000
    invalid_state = await harness.state(invalid)
    assert invalid_state is not None
    assert "page_id" in (invalid_state.last_error or "")
