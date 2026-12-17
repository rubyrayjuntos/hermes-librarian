"""HM-00D.1 characterization: write-path outcomes under QueueFull (integration).

Deterministic QueueFull is forced by replacing provider._put_nowait, so the
result does not depend on machine timing. The timing-dependent reproduction of
issue #119 remains in tests/integration/test_queue_full_drop_bug.py and is not
modified here.
"""
from __future__ import annotations

import asyncio
import logging
import time

import pytest

from tests.characterization._fakes import RaisingEmbedder

pytestmark = pytest.mark.integration

LONG_USER = "user turn needs at least forty characters of real content for characterization"
LONG_ASSISTANT = "assistant turn also needs at least forty characters of real content here"




def _wait_until(predicate, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.02)
    raise AssertionError("condition not reached within timeout")


async def _row_count(store, owner: str) -> int:
    async with store.pool.acquire() as conn:
        return int(await conn.fetchval(
            "SELECT count(*) FROM conversations WHERE agent_identity = $1", owner))


async def test_queue_full_without_outbox_drop_is_counted_and_logged_at_error(provider_factory,
    hermes_test_dsn, clean_hermes_test_db, migrated_db, monkeypatch, caplog, store,
):
    """#119 (fixed here). Previously pinned as a WARNING-only reproduction.

    Historical snapshot (HM-00D.1, before this change): with the outbox unavailable
    and the queue full, the drop was counted and logged at WARNING only.

    Current invariant: the drop is still counted (_dropped_writes), the turn is not
    persisted in this process, and the drop is reported at ERROR. The record names
    each lost op_id and the outbox state, and it never contains turn content. This
    is a loud error, not durable custody.
    """
    owner = "characterization-drop"
    p = provider_factory(hermes_test_dsn, owner)
    try:
        async def _full(item):
            raise asyncio.QueueFull()

        def _outbox_unavailable(*_a, **_k):
            raise TimeoutError("outbox starved")

        monkeypatch.setattr(p, "_put_nowait", _full)
        monkeypatch.setattr(p.store, "outbox_add", _outbox_unavailable)

        with caplog.at_level("INFO"):
            p.sync_turn(LONG_USER, LONG_ASSISTANT, session_id=f"{owner}-s0")  # must not raise
            _wait_until(lambda: p._dropped_writes >= 2)

        # sync_turn enqueues one item per span (user + assistant), so one
        # turn with both roles yields two drops when the queue is full.
        assert p._dropped_writes == 2
        drops = [r for r in caplog.records if "write queue full" in r.getMessage()]
        assert len(drops) == 2
        assert all(r.levelno >= logging.ERROR for r in drops)
        assert not any(LONG_USER in r.getMessage() or LONG_ASSISTANT in r.getMessage()
                       for r in caplog.records), "a drop must not log turn content"
    finally:
        p.shutdown()
    # Verified after shutdown so no in-flight write can land late.
    assert await _row_count(store, owner) == 0


async def test_queue_full_with_outbox_available_defers_instead_of_dropping(provider_factory, 
    hermes_test_dsn, clean_hermes_test_db, migrated_db, monkeypatch, store,
):
    """COMPATIBILITY (durable outbox, V16). Observed: when the outbox row was
    recorded, QueueFull hands the row back via outbox_unclaim and nothing is
    counted as dropped."""
    owner = "characterization-defer"
    p = provider_factory(hermes_test_dsn, owner)
    calls: list[tuple] = []
    try:
        async def _full(item):
            raise asyncio.QueueFull()

        original_unclaim = p.store.outbox_unclaim

        async def _recording_unclaim(*args, **kwargs):
            calls.append((args, kwargs))
            return await original_unclaim(*args, **kwargs)

        monkeypatch.setattr(p, "_put_nowait", _full)
        monkeypatch.setattr(p.store, "outbox_unclaim", _recording_unclaim)

        p.sync_turn(LONG_USER, LONG_ASSISTANT, session_id=f"{owner}-s0")
        _wait_until(lambda: len(calls) >= 1)

        assert p._dropped_writes == 0
        (args, _kwargs) = calls[0]
        assert args[2] == "queue full"
    finally:
        p.shutdown()


def _settle(predicate, timeout: float = 3.0) -> bool:
    """Non-raising wait: the xfail test must not depend on the defect's timing."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return predicate()


async def test_no_silent_loss_when_queue_full_and_outbox_unavailable(provider_factory,
    hermes_test_dsn, clean_hermes_test_db, migrated_db, monkeypatch, caplog, store,
):
    """Desired invariant (integrity, not current behavior): each enqueued turn is
    either persisted, or its loss is reported at ERROR level in a record that names
    that turn's op_id. That is an attributable write-loss failure. An unrelated
    ERROR does not satisfy this, and a WARNING-only drop violates it."""
    owner = "characterization-no-silent-loss"
    p = provider_factory(hermes_test_dsn, owner)
    enqueued: list[dict] = []

    async def _full(item):
        enqueued.append(item)
        raise asyncio.QueueFull()

    def _outbox_unavailable(*_a, **_k):
        raise TimeoutError("outbox starved")

    monkeypatch.setattr(p, "_put_nowait", _full)
    monkeypatch.setattr(p.store, "outbox_add", _outbox_unavailable)
    try:
        with caplog.at_level("INFO"):
            p.sync_turn(LONG_USER, LONG_ASSISTANT, session_id=f"{owner}-s0")
            _settle(lambda: p._dropped_writes >= 2)
    finally:
        p.shutdown()
    op_ids = {str(item["op_id"]) for item in enqueued}
    assert len(op_ids) == 2, "the turn did not reach the queue; the invariant cannot be checked"
    async with store.pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT metadata->>'op_id' AS op FROM conversations WHERE agent_identity = $1",
            owner)
    persisted_ops = {r["op"] for r in rows}
    # Per op: either it is in the database, or an ERROR record names that op_id.
    named = {
        op
        for r in caplog.records
        if r.levelno >= logging.ERROR
        for op in op_ids
        if op in r.getMessage()
    }
    unaccounted = op_ids - persisted_ops - named
    assert not unaccounted, f"write loss with no attributable ERROR for op_id(s): {unaccounted}"


def _drain_writes(p) -> None:
    fut = asyncio.run_coroutine_threadsafe(p._write_queue.join(), p._loop)
    fut.result(timeout=30)


async def _turn_rows(p, owner: str) -> list[tuple]:
    async with p.pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT role, embedding IS NULL AS no_vec, drain_status FROM conversations "
            "WHERE agent_identity = $1 ORDER BY id",
            owner,
        )
    return [(r["role"], r["no_vec"], r["drain_status"]) for r in rows]


def test_turn_embedding_failure_persists_null_vector_with_embed_null_status(provider_factory, 
    hermes_test_dsn, clean_hermes_test_db, migrated_db, monkeypatch,
):
    """Spec L2 (HERMES_MEMORY_SPEC.md ~L134): an embedding failure is a NULL vector
    that is first-class, the SQL insert still happens, and drain_status is
    'embed_null'. Provider-level: the embedder fails inside _awrite_turn."""
    owner = "characterization-embed-null"
    p = provider_factory(hermes_test_dsn, owner)
    try:
        p.embedder = RaisingEmbedder()
        p.sync_turn(LONG_USER, LONG_ASSISTANT, session_id=f"{owner}-s0")
        _drain_writes(p)
        rows = p._run(_turn_rows(p, owner))
    finally:
        p.shutdown()
    assert rows == [("user", True, "embed_null"), ("assistant", True, "embed_null")]
