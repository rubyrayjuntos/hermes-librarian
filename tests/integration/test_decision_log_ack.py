"""Gap acknowledgement against real Postgres (STEWARDSHIP_METRICS §7, gap-ack).

A real child process dies without closing its sink (unclean exit). The next sink's barrier is
unsettled for that history. One explicit acknowledge writes an ``ack`` audit row; the barrier then
settles, the chain still verifies, and a later crash is counted again.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap

import asyncpg
import pytest

from hermes_librarian.decision_log import (
    DecisionSink,
    acknowledge_history,
    fetch_chain,
    verify_chain,
)

pytestmark = [pytest.mark.store, pytest.mark.integration]


def _meta(row) -> dict:
    m = row["meta"]
    return json.loads(m) if isinstance(m, str) else dict(m)


def _sink(dsn: str) -> DecisionSink:
    return DecisionSink(lambda: asyncpg.connect(dsn), interval_s=0.0)


def _crash_child(dsn: str) -> int:
    """Boot a sink in a child process and exit without aclose(). Returns the child's pid."""
    script = textwrap.dedent(f"""
        import asyncio, os, asyncpg
        from hermes_librarian.decision_log import DecisionSink
        async def main():
            sink = DecisionSink(lambda: asyncpg.connect({dsn!r}), interval_s=0.0)
            sink.start()
            await asyncio.sleep(1.0)  # boot marker written
            print(sink._pid, flush=True)
            os._exit(0)
        asyncio.run(main())
    """)
    child = subprocess.run([sys.executable, "-c", script], env=dict(os.environ),
                           capture_output=True, text=True, timeout=60)
    assert child.returncode == 0, child.stderr
    return int(child.stdout.strip().splitlines()[-1])


@pytest.mark.asyncio
async def test_ack_settles_the_history_and_the_chain_still_verifies(migrated_db, db_pool):
    dead_pid = _crash_child(migrated_db)

    first = _sink(migrated_db)
    first.start()
    r = await first.barrier(timeout_s=10)
    assert r["state"] == "unsettled" and r["reason"].startswith("history has ")
    await first.aclose()

    through = await acknowledge_history(lambda: asyncpg.connect(migrated_db))
    assert through > 0

    fresh = _sink(migrated_db)
    fresh.start()
    r = await fresh.barrier(timeout_s=10)
    assert r["state"] == "settled", r
    await fresh.aclose()

    async with db_pool.acquire() as conn:
        acks = [_meta(row) for row in await conn.fetch(
            "SELECT meta FROM decision_log WHERE action = 'audit' AND meta ? 'ack' ORDER BY id")]
        chain = await fetch_chain(conn, "_sink")
    assert acks and acks[-1] == {"ack": "gap", "ack_through": through, "m": 1}
    assert verify_chain(chain)["ok"], verify_chain(chain)
    assert dead_pid > 0


@pytest.mark.asyncio
async def test_a_crash_after_an_ack_is_counted_again(migrated_db, db_pool):
    await acknowledge_history(lambda: asyncpg.connect(migrated_db))  # clear earlier history
    _crash_child(migrated_db)

    sink = _sink(migrated_db)
    sink.start()
    r = await sink.barrier(timeout_s=10)
    assert r["state"] == "unsettled" and r["reason"] == "history has 1 recorded gap(s)"
    await sink.aclose()
