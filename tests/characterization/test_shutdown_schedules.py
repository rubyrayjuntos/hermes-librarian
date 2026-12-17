"""#226 shutdown schedules: idle, in-flight at deadline, and no abandoned acknowledged work.

Integration tests on hermes_test. The drain deadline is shortened with monkeypatch so a
timeout is deterministic. The embedder is slowed so writes are still in flight when the
deadline hits. Every acknowledged write must end up either persisted or held by the
outbox. Neither is a pass on its own.
"""

from __future__ import annotations

import asyncio
import time

import pytest

import castellan_hermes.provider as provider_module

pytestmark = pytest.mark.integration

LONG_USER = "user turn needs at least forty characters of real content for characterization"
LONG_ASSISTANT = "assistant turn also needs at least forty characters of real content here"


async def _persisted_ops(store, owner: str) -> set[str]:
    async with store.pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT metadata->>'op_id' AS op FROM conversations WHERE agent_identity = $1", owner
        )
    return {r["op"] for r in rows if r["op"]}


async def _outbox_ops(store, owner: str) -> dict[str, str]:
    async with store.pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT op_id, status FROM durable_job WHERE kind = 'capture' AND owner = $1", owner
        )
    return {r["op_id"]: r["status"] for r in rows}


async def test_idle_queue_shutdown_closes_everything_quietly(
    provider_factory,
    hermes_test_dsn,
    clean_hermes_test_db,
    migrated_db,
    caplog,
):
    p = provider_factory(hermes_test_dsn, "shutdown-idle")
    drain = p._drain_task
    with caplog.at_level("WARNING"):
        started = time.monotonic()
        p.shutdown()
        elapsed = time.monotonic() - started
    assert elapsed < 2.0
    assert drain.done()
    assert p.pool is None
    assert p._loop is not None and not p._loop.is_running()
    assert not [r for r in caplog.records if "still busy" in r.getMessage()]


async def test_drain_timeout_with_in_flight_writes_keeps_every_acknowledged_write(
    provider_factory,
    hermes_test_dsn,
    clean_hermes_test_db,
    migrated_db,
    monkeypatch,
    store,
):
    owner = "shutdown-in-flight"
    p = provider_factory(hermes_test_dsn, owner)
    seen: list[str] = []
    real_put = p._put_nowait

    async def _record(item):
        seen.append(str(item["op_id"]))
        await real_put(item)

    monkeypatch.setattr(p, "_put_nowait", _record)
    real_embed = p.embedder.embed_text

    async def _slow_embed(text):
        await asyncio.sleep(3.0)  # keeps writes in flight past the shortened deadline
        return await real_embed(text)

    monkeypatch.setattr(p.embedder, "embed_text", _slow_embed)
    monkeypatch.setattr(provider_module, "SHUTDOWN_DRAIN_S", 0.5)
    for i in range(3):
        p.sync_turn(f"{LONG_USER} {i}", f"{LONG_ASSISTANT} {i}", session_id=f"{owner}-s0")
    # Wait until every enqueued op has been handed to the queue (two per turn), so the
    # shutdown below catches all six while the slowed writes are still in flight.
    deadline = time.monotonic() + 5.0
    while len(seen) < 6 and time.monotonic() < deadline:
        await asyncio.sleep(0.02)
    assert len(seen) == 6, f"expected six enqueued ops, saw {len(seen)}"

    drain = p._drain_task
    loop = p._loop
    started = time.monotonic()
    p.shutdown()
    elapsed = time.monotonic() - started

    assert elapsed < 4.0, "shutdown must respect its deadline, not wait for slow writes"
    assert drain.done()
    assert p.pool is None
    assert loop is not None and not loop.is_running()

    persisted = await _persisted_ops(store, owner)
    held = await _outbox_ops(store, owner)
    assert len(set(seen)) == 6, "every enqueued op must have a distinct op_id"
    for op in seen:
        assert op in persisted or op in held, (
            f"acknowledged write {op} is neither persisted nor held"
        )
    # Claims are released on timeout, so any held row is replayable now.
    assert all(
        status == "pending" for op, status in held.items() if op in seen and op not in persisted
    )

    # Recovery: a second provider on the same owner replays the held rows. Claims use
    # min_age 0 because production waits 30 s before claiming a fresh row.
    p2 = provider_factory(hermes_test_dsn, owner)
    real_claim = p2.store.outbox_claim_stale

    async def _claim_now(claimed_by, limit, **kwargs):
        kwargs["min_age_s"] = 0.0
        return await real_claim(claimed_by, limit, **kwargs)

    monkeypatch.setattr(p2.store, "outbox_claim_stale", _claim_now)
    try:
        p2._run(p2._replay_outbox())
        asyncio.run_coroutine_threadsafe(p2._write_queue.join(), p2._loop).result(timeout=30)
    finally:
        p2.shutdown()

    # Exact accounting, read from the database: every enqueued op appears exactly once,
    # with no duplicates, no omissions, and no leftover outbox rows.
    async with store.pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT metadata->>'op_id' AS op, count(*)::int AS n FROM conversations "
            "WHERE agent_identity = $1 AND metadata->>'op_id' = ANY($2::text[]) GROUP BY 1",
            owner, seen,
        )
    counts = {op: 0 for op in seen}
    counts.update({r["op"]: int(r["n"]) for r in rows})
    assert counts == {op: 1 for op in seen}
    assert await _outbox_ops(store, owner) == {}
