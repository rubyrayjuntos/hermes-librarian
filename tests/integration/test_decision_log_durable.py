"""Durable gap state against real Postgres (spec STEWARDSHIP_METRICS §4, §7 step 1).

- boot and clean-exit markers, and a persisted gap, land as audit rows that the chain verifies;
- a real process that dies without closing its sink is recorded as an unclean exit on the
  next boot, and the barrier stays unsettled for that history.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap

import asyncpg
import pytest

from hermes_librarian.decision_log import DecisionSink, fetch_chain, verify_chain

pytestmark = [pytest.mark.store, pytest.mark.integration]


def _meta(row) -> dict:
    m = row["meta"]  # asyncpg returns jsonb as text without a codec
    return json.loads(m) if isinstance(m, str) else dict(m)


def _sink(dsn: str, **kw) -> DecisionSink:
    return DecisionSink(lambda: asyncpg.connect(dsn), interval_s=0.0, **kw)


@pytest.mark.asyncio
async def test_markers_and_gap_are_durable_and_the_chain_verifies(migrated_db, db_pool):
    sink = _sink(migrated_db, maxsize=2)
    for _ in range(4):  # seq 1-2 queued, 3-4 dropped as one gap
        sink.emit("dl-durable", "retain_drop", None, {"reason": "noise"})
    sink.start()
    r = await sink.barrier(timeout_s=10)
    assert r["state"] == "unsettled" and r["reason"] == "seqs 3-4 queue full"
    await sink.aclose()

    async with db_pool.acquire() as conn:
        mine = await conn.fetch(
            "SELECT meta FROM decision_log WHERE action = 'audit' AND meta->>'pid' = $1 "
            "ORDER BY id", str(sink._pid))
        chain = await fetch_chain(conn, "_sink")
    metas = [_meta(r) for r in mine]
    assert metas[0]["boot"] == "start"
    assert {"gap_lo": 3, "gap_hi": 4, "gap_why": "queue_full"} in [
        {k: m[k] for k in ("gap_lo", "gap_hi", "gap_why")} for m in metas if "gap_why" in m]
    assert metas[-1]["exit"] == "clean"
    assert verify_chain(chain)["ok"], verify_chain(chain)


@pytest.mark.asyncio
async def test_a_process_that_dies_without_closing_is_an_unclean_exit(migrated_db, db_pool):
    # A real child process boots its sink and exits without aclose(): an unclean exit.
    script = textwrap.dedent(f"""
        import asyncio, os, asyncpg
        from hermes_librarian.decision_log import DecisionSink
        async def main():
            sink = DecisionSink(lambda: asyncpg.connect({migrated_db!r}), interval_s=0.0)
            sink.start()
            await asyncio.sleep(1.0)  # boot marker written
            print(sink._pid, flush=True)
            os._exit(0)              # no aclose: the exit marker is never written
        asyncio.run(main())
    """)
    env = dict(os.environ)
    child = subprocess.run([sys.executable, "-c", script], env=env,
                           capture_output=True, text=True, timeout=60)
    assert child.returncode == 0, child.stderr
    dead_pid = int(child.stdout.strip().splitlines()[-1])

    sink = _sink(migrated_db)
    sink.start()
    r = await sink.barrier(timeout_s=10)
    assert r["state"] == "unsettled"
    assert r["reason"].startswith("history has ") and r["reason"].endswith("recorded gap(s)")
    async with db_pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT meta FROM decision_log WHERE action = 'audit' AND meta->>'pid' = $1 "
            "ORDER BY id", str(dead_pid))
    kinds = [_meta(r) for r in rows]
    assert {"gap_why": "unclean_exit", "pid": dead_pid, "m": 1} in kinds
    assert {"exit": "recovered", "pid": dead_pid, "m": 1} in kinds
    await sink.aclose()
