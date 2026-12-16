"""V28 decision_log against real Postgres (feasibility report §14).

- the writer's rows survive the JSONB / timestamptz round trip and verify;
- two sinks (two processes) appending for one owner keep one linear chain;
- UPDATE, DELETE and TRUNCATE are refused; a forked seq is refused.

Each test uses its own owner, because the table refuses TRUNCATE by design.
"""
from __future__ import annotations

import asyncio
import uuid

import asyncpg
import pytest

from hermes_librarian.decision_log import DecisionSink, Scope, fetch_chain, verify_chain

pytestmark = [pytest.mark.store, pytest.mark.integration]


def _sink(dsn: str, **kw) -> DecisionSink:
    return DecisionSink(lambda: asyncpg.connect(dsn), interval_s=0.0, **kw)


async def _drain(sink: DecisionSink) -> None:
    while sink.snapshot()["queued"]:
        await sink.flush_once()


@pytest.mark.asyncio
async def test_rows_round_trip_and_verify(migrated_db, db_pool):
    owner = f"dl-{uuid.uuid4().hex[:8]}"
    sink = _sink(migrated_db, batch=4)
    for i in range(9):
        sink.emit(owner, "recall_expose" if i % 3 else "retain_admit", i,
                  {"chars": i * 10, "ratio": i / 7, "tool": "prefetch", "ok": True})
    await _drain(sink)
    await sink.aclose()
    assert sink.counters["written"] == 9 and sink.counters["writer_errors"] == 0
    async with db_pool.acquire() as conn:
        rows = await fetch_chain(conn, owner)
    assert [r["seq"] for r in rows] == list(range(1, 10))
    assert verify_chain(rows)["ok"], verify_chain(rows)


@pytest.mark.asyncio
async def test_two_writers_one_owner_one_chain(migrated_db, db_pool):
    owner = f"dl-{uuid.uuid4().hex[:8]}"
    hermes = _sink(migrated_db, batch=3, principal="hermes")
    mcp = _sink(migrated_db, batch=3, principal="mcp")
    for i in range(30):
        (hermes if i % 2 else mcp).emit(owner, "recall_expose", i)
    await asyncio.gather(_drain(hermes), _drain(mcp))
    await asyncio.gather(hermes.aclose(), mcp.aclose())
    async with db_pool.acquire() as conn:
        rows = await fetch_chain(conn, owner)
    assert len(rows) == 30
    assert verify_chain(rows)["ok"]
    assert {r["principal"] for r in rows} == {"hermes", "mcp"}


@pytest.mark.asyncio
async def test_log_is_append_only(migrated_db, db_pool):
    owner = f"dl-{uuid.uuid4().hex[:8]}"
    sink = _sink(migrated_db)
    sink.emit(owner, "delete", "memory_entry:user")
    await _drain(sink)
    await sink.aclose()
    async with db_pool.acquire() as conn:
        for stmt in (
            "UPDATE decision_log SET action = 'audit' WHERE owner = $1",
            "DELETE FROM decision_log WHERE owner = $1",
        ):
            with pytest.raises(asyncpg.RaiseError, match="append-only"):
                await conn.execute(stmt, owner)
        with pytest.raises(asyncpg.RaiseError, match="append-only"):
            await conn.execute("TRUNCATE decision_log")
        part = Scope.personal(owner).partition_id
        with pytest.raises(asyncpg.UniqueViolationError):
            await conn.execute(
                "INSERT INTO decision_log (owner, scope_id, chain_partition_id, event_id, seq,"
                " action, created_at, prev_hash, entry_hash)"
                " VALUES ($1, $1, $2, gen_random_uuid(), 1, 'audit', now(), NULL, 'fork')",
                owner, part)
        row = await conn.fetchrow(
            "SELECT tenant_id, scope_kind, scope_id, subject_id, key_version, anchor_epoch"
            " FROM decision_log WHERE owner = $1", owner)
        assert dict(row) == {"tenant_id": "local", "scope_kind": "personal", "scope_id": owner,
                             "subject_id": None, "key_version": None, "anchor_epoch": None}
        assert await conn.fetchval("SELECT count(*) FROM decision_log WHERE owner = $1", owner) == 1


@pytest.mark.asyncio
async def test_key_version_cannot_be_updated_in_place(migrated_db, db_pool):
    """Spec STEWARDSHIP_METRICS §11 rule 4: existing rows are never backfilled with a
    key_version; the trigger refuses it, and verification would catch it anyway."""
    owner = f"dl-{uuid.uuid4().hex[:8]}"
    sink = _sink(migrated_db)
    sink.emit(owner, "retain_admit", 1)
    await _drain(sink)
    await sink.aclose()
    async with db_pool.acquire() as conn:
        with pytest.raises(asyncpg.RaiseError, match="append-only"):
            await conn.execute("UPDATE decision_log SET key_version = 1 WHERE owner = $1", owner)
        rows = await fetch_chain(conn, owner)
    assert rows[0]["key_version"] is None
    assert verify_chain(rows)["ok"]
    assert not verify_chain([{**rows[0], "key_version": 1}])["ok"]
