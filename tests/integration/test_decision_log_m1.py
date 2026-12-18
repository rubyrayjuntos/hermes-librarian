"""m1 meta against real Postgres: ``m``, bounded ``src``, ``latency_ms`` and ``n_targets``
survive the JSONB round trip, and the chain still verifies (no envelope change)."""
from __future__ import annotations

import uuid

import asyncpg
import pytest

from hermes_librarian.decision_log import DecisionSink, fetch_chain, verify_chain

pytestmark = [pytest.mark.store, pytest.mark.integration]


@pytest.mark.asyncio
async def test_m1_meta_round_trips_and_the_chain_verifies(migrated_db, db_pool):
    owner = f"dl-m1-{uuid.uuid4().hex[:8]}"
    sink = DecisionSink(lambda: asyncpg.connect(migrated_db), interval_s=0.0)
    sink.emit(owner, "recall_expose", None, {
        "tool": "prefetch", "chars": 12, "outcome": "ok", "spans": 2,
        "latency_ms": 3.5, "src": ["conv:1", "entry:2", "doc:3"],
    })
    sink.emit(owner, "delete", "memory_entry:notes",
              {"memory_action": "remove", "n_targets": 3})
    while sink.snapshot()["queued"]:
        await sink.flush_once()
    await sink.aclose()
    assert sink.counters["writer_errors"] == 0

    async with db_pool.acquire() as conn:
        rows = await fetch_chain(conn, owner)
    assert verify_chain(rows)["ok"], verify_chain(rows)
    recall, delete = rows[0]["meta"], rows[1]["meta"]
    assert recall["m"] == 1 and recall["latency_ms"] == 3.5
    assert recall["src"] == ["conv:1", "entry:2", "doc:3"]
    assert delete["m"] == 1 and delete["n_targets"] == 3
