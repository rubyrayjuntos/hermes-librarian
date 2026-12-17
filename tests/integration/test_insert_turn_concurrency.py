"""#228 investigation: concurrent Store.insert_turn against sequential controls.

Investigate-only. No schema or code change. Writes are synchronized so every call
starts together, and each scenario repeats to record a distribution. Rows are counted
in the database. Returned references are checked too. Replay identity (same op_id) is
kept separate from legitimate repetition (distinct op_id, same speech).

Design under test (Store.insert_turn): long content (>= 80 chars) is deduplicated by a
check-then-insert within a 10-minute window, scoped by session, role, owner and md5.
Same op_id is idempotent through ON CONFLICT on metadata->>'op_id'. Short content is
never deduplicated.
"""

from __future__ import annotations

import asyncio
import uuid

import pytest

pytestmark = pytest.mark.integration

N = 8
REPEATS = 5
LONG = "a fairly long turn that is well over the eighty character dedupe threshold, repeated"
SHORT = "short ack"


async def _gated_inserts(store, calls: list[dict]) -> list:
    gate = asyncio.Event()

    async def _one(kw):
        await gate.wait()
        return await store.insert_turn(**kw, include_inserted=True)

    tasks = [asyncio.create_task(_one(kw)) for kw in calls]
    await asyncio.sleep(0)  # all tasks reach the gate
    gate.set()
    return await asyncio.gather(*tasks)


def _call(owner: str, session: str, text: str, op_id: str) -> dict:
    return dict(
        session_id=session,
        agent_identity=owner,
        role="user",
        content=text,
        vec_literal=None,
        metadata={"op_id": op_id},
    )


async def _count(store, owner: str, text: str) -> int:
    async with store.pool.acquire() as conn:
        return int(
            await conn.fetchval(
                "SELECT count(*) FROM conversations WHERE agent_identity = $1 AND content = $2",
                owner,
                text,
            )
        )


async def test_control_same_op_id_concurrent_is_one_row(store, clean_hermes_test_db, migrated_db):
    owner, session, op = "k228-same-op", f"s-{uuid.uuid4().hex[:6]}", "op-same-1"
    results = await _gated_inserts(store, [_call(owner, session, LONG, op) for _ in range(N)])
    assert await _count(store, owner, LONG) == 1
    ids = {int(r[0]) for r in results if r[0] is not None}
    assert len(ids) == 1, "every caller must receive the same stored row id"
    assert sum(1 for r in results if r[1] is True) == 1, "exactly one caller inserted"


async def test_control_sequential_distinct_op_id_long_is_deduplicated(
    store, clean_hermes_test_db, migrated_db
):
    owner, session = "k228-seq-long", f"s-{uuid.uuid4().hex[:6]}"
    for i in range(N):
        await store.insert_turn(session, owner, "user", LONG, None, {"op_id": f"seq-{i}"})
    assert await _count(store, owner, LONG) == 1


async def test_control_short_distinct_op_id_concurrent_is_never_deduplicated(
    store, clean_hermes_test_db, migrated_db
):
    owner, session = "k228-short", f"s-{uuid.uuid4().hex[:6]}"
    await _gated_inserts(store, [_call(owner, session, SHORT, f"short-{i}") for i in range(N)])
    assert await _count(store, owner, SHORT) == N


async def test_distinct_owners_long_identical_text_are_never_merged(
    store, clean_hermes_test_db, migrated_db
):
    session = f"s-{uuid.uuid4().hex[:6]}"
    calls = [_call(f"k228-owner-{i}", session, LONG, f"own-{i}") for i in range(N)]
    await _gated_inserts(store, calls)
    for i in range(N):
        assert await _count(store, f"k228-owner-{i}", LONG) == 1


async def test_observed_concurrent_distinct_op_id_long_identical_text(
    store, clean_hermes_test_db, migrated_db
):
    """Observed, not pinned to one value. Records the row count per repeat for the report.
    Design says 1 (dedupe). Concurrent check-then-insert may yield more than 1. The invariant
    is only that rows are between 1 and N, and every returned reference is a stored row."""
    observed: list[int] = []
    for rep in range(REPEATS):
        owner, session = f"k228-race-{rep}", f"s-{uuid.uuid4().hex[:6]}"
        calls = [_call(owner, session, LONG, f"race-{rep}-{i}") for i in range(N)]
        results = await _gated_inserts(store, calls)
        n = await _count(store, owner, LONG)
        observed.append(n)
        stored = {int(r[0]) for r in results if r[0] is not None}
        async with store.pool.acquire() as conn:
            present = {
                int(r["id"])
                for r in await conn.fetch(
                    "SELECT id FROM conversations WHERE agent_identity = $1", owner
                )
            }
        assert stored <= present, "every returned reference must name a stored row"
        assert 1 <= n <= N
    print(f"\n#228 observed concurrent distinct-op long-text row counts per repeat: {observed}")
