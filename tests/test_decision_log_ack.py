"""Gap acknowledgement (STEWARDSHIP_METRICS §7 gap-ack). One explicit ``ack`` audit row covers
every gap row up to its ``ack_through`` id; later gaps still count.

- a recorded history gap keeps a fresh sink unsettled until acknowledged, then it settles;
- an acknowledge with nothing to cover writes nothing;
- a running sink clears its own persisted gaps, so a dropped tail settles after the ack;
- a gap that could not be persisted is not acknowledged (it is not in the log);
- property: after an ack, exactly the gap rows written later are counted.
"""
from __future__ import annotations

import asyncio

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from hermes_librarian.decision_log import DecisionSink, acknowledge_history
from tests.test_decision_log_barrier import _control, _emit, _seed_marker, _sink
from tests.test_decision_log_sink import FakeConn, FakeDB, _connect

DEAD_PID = 4194301  # above the default Linux pid_max; never alive


def _connect_to(db: FakeDB):
    async def connect():
        return await _connect(db)

    return connect


async def _wait_written(sink: DecisionSink, n: int) -> None:
    for _ in range(400):
        if sink.counters["written"] >= n:
            return
        await asyncio.sleep(0.01)
    raise AssertionError(f"writer did not reach {n} written")


@pytest.mark.asyncio
async def test_history_gap_blocks_until_acknowledged_then_settles():
    db = FakeDB()
    _seed_marker(db, 1, {"boot": "start", "pid": DEAD_PID})  # a crashed earlier process
    sink, _ = _sink(db)
    sink.start()
    r = await sink.barrier(timeout_s=5)
    assert r["state"] == "unsettled" and r["reason"] == "history has 1 recorded gap(s)"
    await sink.aclose()

    through = await acknowledge_history(_connect_to(db))
    assert through > 0
    assert [r["meta"] for r in _control(db) if "ack" in r["meta"]] == [
        {"ack": "gap", "ack_through": through, "m": 1}]

    fresh, _ = _sink(db)
    fresh.start()
    r = await fresh.barrier(timeout_s=5)
    assert r["state"] == "settled", r
    await fresh.aclose()


@pytest.mark.asyncio
async def test_ack_with_nothing_to_cover_writes_nothing():
    db = FakeDB()
    assert await acknowledge_history(_connect_to(db)) == 0
    assert db.rows == []


@pytest.mark.asyncio
async def test_running_sink_clears_its_persisted_gap_and_settles_after_ack():
    sink, db = _sink(maxsize=2)
    _emit(sink, 4)  # seqs 1-2 queued, 3-4 dropped at the tail
    sink.start()
    await _wait_written(sink, 2)
    r = await sink.barrier(timeout_s=5)
    assert r["state"] == "unsettled" and r["reason"] == "seqs 3-4 queue full"

    through = await sink.acknowledge_gaps()
    assert through > 0
    assert sink._gaps == []  # the persisted gap is cleared in process too
    r = await sink.barrier(timeout_s=2)
    assert r["state"] == "settled", r  # a dropped tail is not waited for once acknowledged
    assert r["watermark"] == 4 and r["written_seq"] == 2
    await sink.aclose()


@pytest.mark.asyncio
async def test_gap_that_cannot_be_persisted_is_not_acknowledged():
    db = FakeDB()
    failing = RuntimeError("log unavailable")

    async def connect():
        return FakeConn(db, failing)

    sink = DecisionSink(connect, interval_s=0.0, maxsize=2)
    _emit(sink, 4)  # not started: nothing writes; the gap stays in memory only
    assert await sink.acknowledge_gaps() == 0
    assert sink._gaps == [(3, 4, "queue full")]
    assert [r for r in db.rows if "ack" in r["meta"]] == []
    r = await sink.barrier(timeout_s=0.1)
    assert r["state"] == "unsettled" and r["reason"] == "seqs 3-4 queue full"


@settings(max_examples=40, deadline=None)
@given(before=st.integers(min_value=0, max_value=6), after=st.integers(min_value=0, max_value=6))
def test_after_an_ack_only_later_gap_rows_are_counted(before, after):
    async def run() -> int:
        db = FakeDB()
        for _ in range(before):
            _seed_marker(db, len(db.rows) + 1, {"gap_why": "queue_full", "gap_lo": 1,
                                               "gap_hi": 1, "pid": 1})
        if before:
            await acknowledge_history(_connect_to(db))
        for _ in range(after):
            _seed_marker(db, len(db.rows) + 1, {"gap_why": "emit_failed", "gap_lo": 1,
                                               "gap_hi": 1, "pid": 1})
        sink, _ = _sink(db)
        sink.start()
        r = await sink.barrier(timeout_s=5)
        await sink.aclose()
        return _history_count(r)

    def _history_count(r: dict) -> int:
        if r["state"] == "settled":
            return 0
        return int(r["reason"].split()[2])  # "history has N recorded gap(s)"

    assert asyncio.run(run()) == after
