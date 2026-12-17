"""#227: outcome of _defer_outbox under successful, failed, stale-fence and scheduling-failure
unclaims. The corrective change makes every outcome observable: a failure is an ERROR and one
counter increment, a stale fence is INFO and a separate counter, and success is silent. Retry
state (durable_job row, lease, attempts) is still read separately from reporting.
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
        assert p._failed_defers == 0 and p._stale_defers == 0
        # Observed: the synchronous enqueue path logs WARNING "enqueue failed" for every
        # QueueFull, even when the outbox recovers the write. No ERROR, and no other warning.
        warned = [r for r in caplog.records if r.levelno >= logging.WARNING]
        assert all(r.getMessage() == "enqueue failed" for r in warned)
        assert not [r for r in caplog.records if r.levelno >= logging.ERROR]
    finally:
        p.shutdown()


async def test_failed_unclaim_is_reported_once_per_failure_and_the_row_stays_leased(
    provider_factory,
    hermes_test_dsn,
    clean_hermes_test_db,
    migrated_db,
    monkeypatch,
    caplog,
    store,
):
    """#227 corrective. A raising outbox_unclaim is observed by the done callback: one ERROR
    per failure that names its outbox id and fence and the exception type (not the message),
    and one counter increment per failure. Retry state is unchanged: the row stays leased by
    this worker until its lease expires."""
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
            await _poll(lambda: _failures_are(p, 2))
        rows = await _rows(store, owner, seen)
        errors = [r for r in caplog.records if r.levelno >= logging.ERROR]
        assert len(errors) == 2, "exactly one ERROR per failed unclaim"
        assert all("error=RuntimeError" in r.getMessage() for r in errors)
        assert all("simulated unclaim failure" not in r.getMessage() for r in errors)
        named = sorted(r["op_id"] for r in rows)
        assert named == sorted(seen)
        assert p._failed_defers == 2
        assert p._stale_defers == 0
        assert p._dropped_writes == 0
        # Retry state preserved: still held by this worker, lease still live.
        assert all(r["claimed_by"] == p._outbox_owner and r["lease_live"] for r in rows)
    finally:
        p.shutdown()


async def _failures_are(p, n: int) -> bool:
    return p._failed_defers == n


async def test_schedule_failure_is_counted_and_the_coroutine_is_closed(
    provider_factory,
    hermes_test_dsn,
    clean_hermes_test_db,
    migrated_db,
    monkeypatch,
    caplog,
):
    """#227 corrective. If the unclaim cannot even be scheduled (loop closed or refused),
    it is an operational failure: one ERROR and one counter increment per attempt, and the
    never-awaited coroutine is closed so no warning is raised."""
    owner = "defer-schedule-failure"
    p = provider_factory(hermes_test_dsn, owner)
    real_rct = asyncio.run_coroutine_threadsafe

    def _refuse(coro, loop):
        if asyncio.iscoroutine(coro) and coro.cr_code.co_name == "outbox_unclaim":
            raise RuntimeError("simulated scheduling refusal")
        return real_rct(coro, loop)

    import hermes_librarian.provider as provider_module
    monkeypatch.setattr(provider_module.asyncio, "run_coroutine_threadsafe", _refuse)
    try:
        with caplog.at_level("DEBUG"):
            p._defer_outbox(111, 1, "queue full")
            p._defer_outbox(222, 1, "queue full")
    finally:
        p.shutdown()
    errors = [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert len(errors) == 2
    assert all("stage=schedule" in r.getMessage() for r in errors)
    named = sorted(i for r in errors for i in (111, 222) if f"id={i} " in r.getMessage())
    assert named == [111, 222], "each ERROR names its own outbox id"
    assert p._failed_defers == 2
    assert not [r for r in caplog.records if "never awaited" in r.getMessage()]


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
        # Stale ownership is not a failure: no ERROR or WARNING, and its own counter.
        assert p._failed_defers == 0
        assert p._stale_defers == 2
        assert not [r for r in caplog.records if r.levelno >= logging.WARNING
                    and "defer" in r.getMessage().lower()]
        rows = await _rows(store, owner, seen)
        assert all(r["claimed_by"] == "other-worker-227" and r["lease_live"] for r in rows)
    finally:
        p.shutdown()
