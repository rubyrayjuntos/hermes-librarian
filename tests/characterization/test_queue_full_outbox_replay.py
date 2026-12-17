"""#119 invariants: queue-full recovery through the durable outbox (integration).

Deterministic QueueFull is forced by gating provider._put_nowait. Replay is driven by
calling _replay_outbox directly. Claims use min_age_s=0 because production waits 30 s
before claiming a fresh row. Every check reads the database independently of the
provider's counters.
"""
from __future__ import annotations

import asyncio
import logging

import pytest

pytestmark = pytest.mark.integration

LONG_USER = "user turn needs at least forty characters of real content for characterization"
LONG_ASSISTANT = "assistant turn also needs at least forty characters of real content here"
ERROR = logging.ERROR


def _drain(p) -> None:
    asyncio.run_coroutine_threadsafe(p._write_queue.join(), p._loop).result(timeout=30)


async def _poll(predicate, timeout: float = 15.0) -> None:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while loop.time() < deadline:
        if await predicate():
            return
        await asyncio.sleep(0.05)
    raise AssertionError("condition not reached within timeout")


async def _turn_counts(store, owner: str, op_ids: list[str]) -> dict[str, int]:
    async with store.pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT metadata->>'op_id' AS op, count(*)::int AS n FROM conversations "
            "WHERE agent_identity = $1 AND metadata->>'op_id' = ANY($2::text[]) GROUP BY 1",
            owner, op_ids)
    counts = {op: 0 for op in op_ids}
    counts.update({r["op"]: int(r["n"]) for r in rows})
    return counts


async def _outbox_statuses(store, owner: str, op_ids: list[str]) -> dict[str, str]:
    async with store.pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT op_id, status FROM durable_job WHERE kind = 'capture' AND owner = $1 "
            "AND op_id = ANY($2::text[])", owner, op_ids)
    return {r["op_id"]: r["status"] for r in rows}


def _install_gate(p, monkeypatch, full: dict, seen: list[str]) -> None:
    real_put = p._put_nowait

    async def _gate(item):
        seen.append(str(item["op_id"]))
        if full["on"]:
            raise asyncio.QueueFull()
        await real_put(item)

    monkeypatch.setattr(p, "_put_nowait", _gate)


def _allow_immediate_claims(p, monkeypatch) -> None:
    real_claim = p.store.outbox_claim_stale

    async def _claim_now(claimed_by, limit, **kwargs):
        kwargs["min_age_s"] = 0.0
        return await real_claim(claimed_by, limit, **kwargs)

    monkeypatch.setattr(p.store, "outbox_claim_stale", _claim_now)


async def test_queue_full_with_confirmed_outbox_replays_exactly_once(provider_factory,
    hermes_test_dsn, clean_hermes_test_db, migrated_db, monkeypatch, store,
):
    owner = "replay-once"
    p = provider_factory(hermes_test_dsn, owner)
    full = {"on": True}
    seen: list[str] = []
    _install_gate(p, monkeypatch, full, seen)
    _allow_immediate_claims(p, monkeypatch)
    try:
        p.sync_turn(LONG_USER, LONG_ASSISTANT, session_id=f"{owner}-s0")
        await _poll(lambda: _all_pending(store, owner, seen))
        assert p._dropped_writes == 0, "a confirmed outbox row must never count as dropped"
        assert all(v == 0 for v in (await _turn_counts(store, owner, seen)).values())

        full["on"] = False
        queued = p._run(p._replay_outbox())
        assert queued == 2
        _drain(p)
        assert p._run(p._replay_outbox()) == 0, "a second replay must find nothing to claim"
    finally:
        p.shutdown()

    assert await _turn_counts(store, owner, seen) == {op: 1 for op in seen}
    assert await _outbox_statuses(store, owner, seen) == {}
    assert p._dropped_writes == 0


async def _all_pending(store, owner: str, op_ids: list[str]) -> bool:
    statuses = await _outbox_statuses(store, owner, op_ids)
    return len(op_ids) == 2 and all(statuses.get(op) == "pending" for op in op_ids)


@pytest.mark.parametrize("exc_type", [TimeoutError, ConnectionResetError])
async def test_lost_response_after_outbox_commit_is_recovered_not_lost(exc_type, provider_factory,
    hermes_test_dsn, clean_hermes_test_db, migrated_db, monkeypatch, caplog, store,
):
    """Uncertain late commit: the outbox insert lands, but the caller sees a timeout.

    The drop is reported at ERROR and labelled unconfirmed, because a record may still
    exist. The outbox row is then replayed exactly once after its claim is released,
    as shutdown does. That is recovery, and it is not confirmed loss.
    """
    owner = "replay-late-commit"
    p = provider_factory(hermes_test_dsn, owner)
    full = {"on": True}
    seen: list[str] = []
    _install_gate(p, monkeypatch, full, seen)
    _allow_immediate_claims(p, monkeypatch)
    real_add = p.store.outbox_add

    async def _commit_then_timeout(*args, **kwargs):
        await real_add(*args, **kwargs)
        raise exc_type("simulated: commit landed, but the caller never got the response")

    monkeypatch.setattr(p.store, "outbox_add", _commit_then_timeout)
    try:
        with caplog.at_level("INFO"):
            p.sync_turn(LONG_USER, LONG_ASSISTANT, session_id=f"{owner}-s0")
            await _poll(lambda: _all_leased(store, owner, seen))
            await _poll(lambda: _dropped_is(p, 2))
        errors = [r for r in caplog.records if r.levelno >= ERROR]
        assert len(errors) == 2
        assert all("outbox=unconfirmed" in r.getMessage() for r in errors)
        # Exactly one op_id per ERROR, and every enqueued op named once.
        named = [[op for op in seen if op in r.getMessage()] for r in errors]
        assert all(len(ops) == 1 for ops in named)
        assert sorted(ops[0] for ops in named) == sorted(seen)

        # Shutdown releases this worker's claims. Without that the row stays leased
        # until its lease expires.
        assert p._run(p.store.outbox_release(p._outbox_owner)) == 2
        full["on"] = False
        assert p._run(p._replay_outbox()) == 2
        _drain(p)
    finally:
        p.shutdown()

    assert await _turn_counts(store, owner, seen) == {op: 1 for op in seen}
    assert await _outbox_statuses(store, owner, seen) == {}


async def _dropped_is(p, n: int) -> bool:
    return p._dropped_writes == n


async def _all_leased(store, owner: str, op_ids: list[str]) -> bool:
    statuses = await _outbox_statuses(store, owner, op_ids)
    return len(op_ids) == 2 and all(statuses.get(op) == "leased" for op in op_ids)


async def test_outbox_unavailable_without_queue_pressure_persists_without_error(provider_factory,
    hermes_test_dsn, clean_hermes_test_db, migrated_db, monkeypatch, caplog, store,
):
    """Negative control: no queue pressure means no drop and no ERROR, even when
    the outbox record is unavailable."""
    owner = "replay-control"
    p = provider_factory(hermes_test_dsn, owner)
    seen: list[str] = []
    full = {"on": False}
    _install_gate(p, monkeypatch, full, seen)

    async def _unavailable(*_a, **_k):
        raise TimeoutError("outbox starved")

    monkeypatch.setattr(p.store, "outbox_add", _unavailable)
    try:
        with caplog.at_level("INFO"):
            p.sync_turn(LONG_USER, LONG_ASSISTANT, session_id=f"{owner}-s0")
            _drain(p)
    finally:
        p.shutdown()
    assert p._dropped_writes == 0
    assert await _turn_counts(store, owner, seen) == {op: 1 for op in seen}
    assert not [r for r in caplog.records if r.levelno >= ERROR]


async def test_definitive_outbox_unavailability_is_attributed_and_leaves_no_rows(provider_factory,
    hermes_test_dsn, clean_hermes_test_db, migrated_db, monkeypatch, caplog, store,
):
    """outbox_add fails before any insert, and the queue is full.

    Each drop is an ERROR that names its own op_id, and it is labelled unconfirmed
    because the attempt cannot be distinguished from a lost response. Independent
    database checks confirm that nothing was written, and replay has nothing to claim.
    """
    owner = "replay-definitive-unavailable"
    p = provider_factory(hermes_test_dsn, owner)
    full = {"on": True}
    seen: list[str] = []
    _install_gate(p, monkeypatch, full, seen)

    async def _refused(*_a, **_k):
        raise ConnectionRefusedError("outbox refused before any insert")

    monkeypatch.setattr(p.store, "outbox_add", _refused)
    try:
        with caplog.at_level("INFO"):
            p.sync_turn(LONG_USER, LONG_ASSISTANT, session_id=f"{owner}-s0")
            await _poll(lambda: _dropped_is(p, 2))
        errors = [r for r in caplog.records if r.levelno >= ERROR]
        named = [[op for op in seen if op in r.getMessage()] for r in errors]
        assert len(errors) == 2
        assert all(len(ops) == 1 for ops in named)
        assert sorted(ops[0] for ops in named) == sorted(seen)
        assert all("outbox=unconfirmed" in r.getMessage() for r in errors)
        assert p._run(p._replay_outbox()) == 0
    finally:
        p.shutdown()

    # Independent of the provider's counters: nothing reached either table.
    assert await _turn_counts(store, owner, seen) == {op: 0 for op in seen}
    assert await _outbox_statuses(store, owner, seen) == {}
