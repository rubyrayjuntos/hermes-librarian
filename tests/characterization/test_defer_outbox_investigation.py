"""#227 investigation: outcome of _defer_outbox under successful, failed and lost-fence unclaims.

Investigate-only. No production change. Each test pins one observed behavior and its
negative control. Reporting (logs, ledger, counters) and actual retry state (durable_job
row, lease, attempts) are read separately. An invisible exception alone does not prove loss.
Integration tests on hermes_test. Replay uses min_age_s=0 because production waits 30 s.
"""

from __future__ import annotations

import asyncio
import logging

import pytest

pytestmark = pytest.mark.integration

LONG_USER = "user turn needs at least forty characters of real content for characterization"
LONG_ASSISTANT = "assistant turn also needs at least forty characters of real content here"


def _install_full_queue(p, monkeypatch, full: dict, seen: list[str]) -> None:
    real_put = p._put_nowait

    async def _gate(item):
        seen.append(str(item["op_id"]))
        if full["on"]:
            raise asyncio.QueueFull()
        await real_put(item)

    monkeypatch.setattr(p, "_put_nowait", _gate)


async def _rows(store, owner: str, op_ids: list[str]) -> list[dict]:
    async with store.pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT op_id, status, attempts, fence, claimed_by, "
            "lease_expires_at > now() AS lease_live FROM durable_job "
            "WHERE kind = 'capture' AND owner = $1 AND op_id = ANY($2::text[]) ORDER BY op_id",
            owner,
            op_ids,
        )
    return [dict(r) for r in rows]


async def _poll(predicate, timeout: float = 10.0) -> None:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while loop.time() < deadline:
        if await predicate():
            return
        await asyncio.sleep(0.05)
    raise AssertionError("condition not reached within timeout")


async def test_control_successful_unclaim_returns_row_to_pending_without_error(
    provider_factory,
    hermes_test_dsn,
    clean_hermes_test_db,
    migrated_db,
    monkeypatch,
    caplog,
    store,
):
    """Negative control: a successful unclaim releases the row for replay at once."""
    owner = "defer-control"
    p = provider_factory(hermes_test_dsn, owner)
    full, seen = {"on": True}, []
    _install_full_queue(p, monkeypatch, full, seen)
    try:
        with caplog.at_level("DEBUG"):
            p.sync_turn(LONG_USER, LONG_ASSISTANT, session_id=f"{owner}-s0")

            async def _pending():
                rows = await _rows(store, owner, seen)
                return len(rows) == 2 and all(r["status"] == "pending" for r in rows)

            await _poll(_pending)
        rows = await _rows(store, owner, seen)
        assert {r["attempts"] for r in rows} == {0}
        assert p._dropped_writes == 0
        # Observed: the synchronous enqueue path logs WARNING "enqueue failed" for every
        # QueueFull, even when the outbox recovers the write. No ERROR, and no other warning.
        warned = [r for r in caplog.records if r.levelno >= logging.WARNING]
        assert all(r.getMessage() == "enqueue failed" for r in warned)
        assert not [r for r in caplog.records if r.levelno >= logging.ERROR]
    finally:
        p.shutdown()


async def test_failed_unclaim_is_invisible_and_leaves_the_row_leased_until_lease_expiry(
    provider_factory,
    hermes_test_dsn,
    clean_hermes_test_db,
    migrated_db,
    monkeypatch,
    caplog,
    store,
):
    """Observed (#227). A raising outbox_unclaim is not reported: _defer_outbox does not
    keep the future, so the exception is not logged, not counted and not ledgered. The row
    stays leased by this worker until its lease expires. After expiry it is claimable and
    replays once, so no loss is shown here."""
    owner = "defer-failed-unclaim"
    p = provider_factory(hermes_test_dsn, owner)
    full, seen = {"on": True}, []
    _install_full_queue(p, monkeypatch, full, seen)

    async def _raise(*_a, **_k):
        raise RuntimeError("simulated unclaim failure")

    monkeypatch.setattr(p.store, "outbox_unclaim", _raise)
    try:
        with caplog.at_level("DEBUG"):
            p.sync_turn(LONG_USER, LONG_ASSISTANT, session_id=f"{owner}-s0")

            async def _leased():
                rows = await _rows(store, owner, seen)
                return len(rows) == 2 and all(r["status"] == "leased" for r in rows)

            await _poll(_leased)
            # Let the scheduled (failing) unclaim coroutines run to completion.
            await asyncio.sleep(0.3)
        # Reporting: nothing names the failed unclaim.
        assert not [r for r in caplog.records if "simulated unclaim failure" in r.getMessage()]
        assert not [
            r
            for r in caplog.records
            if r.levelno >= logging.WARNING and "defer" in r.getMessage().lower()
        ]
        assert p._dropped_writes == 0
        # Retry state: the rows are still held by this worker.
        rows = await _rows(store, owner, seen)
        assert all(r["claimed_by"] == p._outbox_owner and r["lease_live"] for r in rows)
    finally:
        p.shutdown()


async def test_lease_expiry_recovers_failed_unclaim_exactly_once(
    provider_factory,
    hermes_test_dsn,
    clean_hermes_test_db,
    migrated_db,
    monkeypatch,
    store,
):
    """Recovery path for the failed-unclaim state. Lease expiry is simulated by setting
    lease_expires_at into the past. Production waits CAPTURE_LEASE_S (600 s). Replay then
    claims each row once and writes it once."""
    owner = "defer-expiry-recover"
    p = provider_factory(hermes_test_dsn, owner)
    full, seen = {"on": True}, []
    _install_full_queue(p, monkeypatch, full, seen)

    async def _raise(*_a, **_k):
        raise RuntimeError("simulated unclaim failure")

    real_claim = p.store.outbox_claim_stale

    async def _claim_now(claimed_by, limit, **kwargs):
        kwargs["min_age_s"] = 0.0
        return await real_claim(claimed_by, limit, **kwargs)

    monkeypatch.setattr(p.store, "outbox_unclaim", _raise)
    monkeypatch.setattr(p.store, "outbox_claim_stale", _claim_now)
    try:
        p.sync_turn(LONG_USER, LONG_ASSISTANT, session_id=f"{owner}-s0")

        async def _leased():
            rows = await _rows(store, owner, seen)
            return len(rows) == 2 and all(r["status"] == "leased" for r in rows)

        await _poll(_leased)
        async with store.pool.acquire() as conn:
            await conn.execute(
                "UPDATE durable_job SET lease_expires_at = now() - interval '1 second' "
                "WHERE kind = 'capture' AND owner = $1",
                owner,
            )
        full["on"] = False
        assert p._run(p._replay_outbox()) == 2

        async def _settled():
            async with store.pool.acquire() as conn:
                n = await conn.fetchval(
                    "SELECT count(*) FROM conversations WHERE agent_identity = $1 "
                    "AND metadata->>'op_id' = ANY($2::text[])",
                    owner,
                    seen,
                )
            return n == 2

        await _poll(_settled)
        async with store.pool.acquire() as conn:
            counts = await conn.fetch(
                "SELECT metadata->>'op_id' AS op, count(*)::int AS n FROM conversations "
                "WHERE agent_identity = $1 AND metadata->>'op_id' = ANY($2::text[]) GROUP BY 1",
                owner,
                seen,
            )
        assert {r["op"]: r["n"] for r in counts} == {op: 1 for op in seen}
    finally:
        p.shutdown()


async def test_lost_fence_unclaim_is_refused_silently_and_the_new_owner_keeps_the_row(
    provider_factory,
    hermes_test_dsn,
    clean_hermes_test_db,
    migrated_db,
    monkeypatch,
    caplog,
    store,
):
    """Lost fence. The defer's unclaim is held back. Its lease expires, another worker
    claims the rows (fence 2), and only then does the stale unclaim (fence 1) land. It
    returns False. _defer_outbox ignores that result, so nothing is reported, and the
    new owner keeps its lease."""
    owner = "defer-lost-fence"
    p = provider_factory(hermes_test_dsn, owner)
    full, seen = {"on": True}, []
    _install_full_queue(p, monkeypatch, full, seen)
    release = {"go": False}
    results: list[bool] = []
    real_unclaim = p.store.outbox_unclaim

    async def _held_unclaim(jid, fence, error=None):
        while not release["go"]:
            await asyncio.sleep(0.02)
        ok = await real_unclaim(jid, fence, error)
        results.append(ok)
        return ok

    monkeypatch.setattr(p.store, "outbox_unclaim", _held_unclaim)
    try:
        with caplog.at_level("DEBUG"):
            p.sync_turn(LONG_USER, LONG_ASSISTANT, session_id=f"{owner}-s0")

            async def _leased():
                rows = await _rows(store, owner, seen)
                return len(rows) == 2 and all(r["status"] == "leased" for r in rows)

            await _poll(_leased)
            async with store.pool.acquire() as conn:
                await conn.execute(
                    "UPDATE durable_job SET lease_expires_at = now() - interval '1 second' "
                    "WHERE kind = 'capture' AND owner = $1",
                    owner,
                )
            taken = await store.outbox_claim_stale("other-worker-227", 2, min_age_s=0.0)
            assert len(taken) == 2
            release["go"] = True

            async def _answered():
                return len(results) == 2

            await _poll(_answered)
        assert results == [False, False], "stale-fence unclaims must be refused"
        assert p._dropped_writes == 0
        assert not [
            r
            for r in caplog.records
            if r.levelno >= logging.WARNING and "defer" in r.getMessage().lower()
        ]
        rows = await _rows(store, owner, seen)
        assert all(r["claimed_by"] == "other-worker-227" and r["lease_live"] for r in rows)
    finally:
        p.shutdown()
