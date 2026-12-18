"""Evidence barrier for the decision sink (castellan v0.1 ``flush``), process-wide MVP.

- an empty sink and a drained sink are ``settled`` at their watermark;
- a queue-full drop, a trip discard or a failed batch is a gap: ``unsettled``;
- a disabled sink is ``unsettled`` at once; a timeout is ``unsettled`` and keeps queued work;
- ``settled`` iff nothing was dropped (property over random sizes).
"""
from __future__ import annotations

import asyncio

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from hermes_librarian.decision_log import DecisionSink, Thresholds
from tests.test_decision_log_sink import FakeConn, FakeDB, _connect


def _sink(db: FakeDB | None = None, **kw) -> tuple[DecisionSink, FakeDB]:
    db = db or FakeDB()

    async def connect():
        return await _connect(db)

    return DecisionSink(connect, interval_s=0.0, **kw), db


def _emit(sink: DecisionSink, n: int) -> None:
    for _ in range(n):
        sink.emit("alice", "retain_drop", meta={"reason": "noise", "role": "user"})


@pytest.mark.asyncio
async def test_empty_sink_is_settled_at_zero():
    sink, _ = _sink()
    r = await sink.barrier(timeout_s=0.5)
    assert r == {"state": "settled", "reason": "", "watermark": 0, "written_seq": 0}


@pytest.mark.asyncio
async def test_barrier_settles_once_the_writer_drains():
    sink, db = _sink()
    _emit(sink, 5)
    sink.start()
    r = await sink.barrier(timeout_s=5)
    assert r["state"] == "settled"
    assert r["watermark"] == 5 and r["written_seq"] == 5
    assert len(db.rows) == 5
    await sink.aclose()


@pytest.mark.asyncio
async def test_queue_full_drop_is_a_gap():
    sink, _ = _sink(maxsize=2)
    _emit(sink, 4)  # seqs 1-2 queued, 3-4 dropped
    sink.start()
    r = await sink.barrier(timeout_s=5)
    assert r["state"] == "unsettled"
    assert r["reason"] == "seqs 3-3 queue full"
    assert r["watermark"] == 4
    await sink.aclose()


@pytest.mark.asyncio
async def test_trip_discards_are_a_gap_and_return_at_once():
    sink, _ = _sink()
    _emit(sink, 3)
    sink._trip("test trip")
    r = await asyncio.wait_for(sink.barrier(timeout_s=30), timeout=2)
    assert r["state"] == "unsettled"
    assert "capture off" in r["reason"]
    assert sink.counters["discarded_on_trip"] == 3
    assert sink.snapshot()["gaps"] == 1


@pytest.mark.asyncio
async def test_timeout_is_unsettled_and_keeps_queued_work():
    sink, _ = _sink()
    _emit(sink, 3)  # writer not started
    r = await sink.barrier(timeout_s=0.1)
    assert r["state"] == "unsettled" and r["reason"] == "timeout"
    assert sink.snapshot()["queued"] == 3
    assert sink.enabled and sink.counters["discarded_on_trip"] == 0


@pytest.mark.asyncio
async def test_failed_batch_is_a_gap():
    db = FakeDB()

    async def connect():
        return FakeConn(db, RuntimeError("boom"))

    sink = DecisionSink(connect, interval_s=0.0, thresholds=Thresholds(consecutive_errors=99))
    _emit(sink, 2)
    sink.start()
    r = await sink.barrier(timeout_s=5)
    assert r["state"] == "unsettled"
    assert r["reason"] == "seqs 1-2 lost on writer error"
    assert db.rows == []
    await sink.aclose()


@settings(max_examples=60, deadline=None)
@given(n=st.integers(min_value=0, max_value=12), maxsize=st.integers(min_value=1, max_value=12))
def test_settled_iff_nothing_was_dropped(n: int, maxsize: int) -> None:
    async def run():
        sink, _ = _sink(maxsize=maxsize)
        _emit(sink, n)  # all emits happen before the writer starts, so drops = max(0, n - maxsize)
        sink.start()
        r = await sink.barrier(timeout_s=5)
        dropped = sink.counters["dropped"]
        await sink.aclose()
        return r, dropped

    r, dropped = asyncio.run(run())
    assert dropped == max(0, n - maxsize)
    if dropped:
        assert r["state"] == "unsettled"
    else:
        assert r["state"] == "settled" and r["watermark"] == n


def test_emit_internal_failure_is_counted_not_raised(monkeypatch) -> None:
    import hermes_librarian.decision_log as dl

    sink, _ = _sink()

    def boom(meta):
        raise RuntimeError("injected")

    monkeypatch.setattr(dl, "clean_meta_counted", boom)
    sink.emit("alice", "retain_drop", meta={"reason": "noise"})  # must not raise
    assert sink.counters["emit_errors"] == 1
    assert sink.snapshot()["emit_errors"] == 1
