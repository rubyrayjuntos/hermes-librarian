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


def _decisions(db: FakeDB) -> list[dict]:
    """Decision rows only; boot, exit and gap rows are control rows (action 'audit')."""
    return [r for r in db.rows if r["action"] != "audit"]


def _control(db: FakeDB) -> list[dict]:
    return [r for r in db.rows if r["action"] == "audit"]


def _seed_marker(db: FakeDB, n: int, meta: dict) -> None:
    db.rows.append({"tenant_id": "local", "action": "audit", "meta": meta,
                    "chain_partition_id": "seed", "seq": n, "entry_hash": f"h{n}",
                    "event_id": f"seed-{n}", "id": len(db.rows) + 1})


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
    assert len(_decisions(db)) == 5
    await sink.aclose()


@pytest.mark.asyncio
async def test_queue_full_drop_is_a_gap():
    sink, _ = _sink(maxsize=2)
    _emit(sink, 4)  # seqs 1-2 queued, 3-4 dropped
    sink.start()
    r = await sink.barrier(timeout_s=5)
    assert r["state"] == "unsettled"
    assert r["reason"] == "seqs 3-4 queue full"  # consecutive drops are one range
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


def test_emit_failure_before_queueing_is_a_gap(monkeypatch) -> None:
    import hermes_librarian.decision_log as dl

    sink, _ = _sink()

    def boom(meta):
        raise RuntimeError("injected")

    monkeypatch.setattr(dl, "clean_meta_counted", boom)
    sink.emit("alice", "retain_drop", meta={"reason": "noise"})  # must not raise
    assert sink.counters["emit_errors"] == 1
    assert sink.snapshot()["emit_errors"] == 1
    # The call held seq 1 and never queued it, so the barrier must not settle over it.
    r = asyncio.run(sink.barrier(timeout_s=0.1))
    assert r["state"] == "unsettled" and r["reason"] == "seqs 1-1 emit failed"


@pytest.mark.asyncio
async def test_emit_failure_after_queueing_is_not_a_gap(monkeypatch) -> None:
    sink, db = _sink()

    def boom():
        raise RuntimeError("injected")

    monkeypatch.setattr(sink, "_check_emit_side", boom)
    sink.emit("alice", "retain_drop", meta={"reason": "noise"})  # queued, then fails
    assert sink.counters["emit_errors"] == 1
    sink.start()
    r = await sink.barrier(timeout_s=5)  # the queued decision is written, so it settles
    assert r["state"] == "settled" and r["written_seq"] == 1
    assert len(_decisions(db)) == 1
    await sink.aclose()


@pytest.mark.asyncio
async def test_cancelled_in_flight_batch_is_a_gap_even_if_later_writes_succeed() -> None:
    sink, db = _sink(batch=1)
    _emit(sink, 2)  # seq 1 and seq 2, one per batch
    real_append = sink._append
    calls = {"n": 0}

    async def cancel_first(items):
        calls["n"] += 1
        if calls["n"] == 1:
            raise asyncio.CancelledError()  # what aclose() does to a writer mid-append
        return await real_append(items)

    sink._append = cancel_first
    with pytest.raises(asyncio.CancelledError):
        await sink.flush_once()
    await sink.flush_once()  # the drain writes seq 2 and advances _written_seq past seq 1
    assert sink.counters["written"] == 1 and sink.counters["lost_on_error"] == 1
    r = await sink.barrier(timeout_s=0.1)
    assert r["state"] == "unsettled" and r["reason"] == "seqs 1-1 cancelled in flight"


# -- durable gap state (boot / exit markers, persisted gaps, history) --------------

@pytest.mark.asyncio
async def test_boot_and_clean_exit_markers_are_written():
    sink, db = _sink()
    _emit(sink, 2)
    sink.start()
    await sink.barrier(timeout_s=5)
    await sink.aclose()
    metas = [r["meta"] for r in _control(db)]
    assert metas[0].get("boot") == "start" and metas[0].get("pid") == sink._pid
    assert metas[-1].get("exit") == "clean"
    assert metas[-1]["issued"] == 2 and metas[-1]["written_seq"] == 2 and metas[-1]["gaps"] == 0


@pytest.mark.asyncio
async def test_persisted_gap_is_an_audit_row_and_stays_unsettled():
    sink, db = _sink(maxsize=2)
    _emit(sink, 4)  # seqs 1-2 queued, 3-4 dropped as one coalesced gap
    sink.start()
    r = await sink.barrier(timeout_s=5)
    assert r["state"] == "unsettled" and r["reason"] == "seqs 3-4 queue full"
    await sink.aclose()  # the writer persists gaps on its next pass and on close
    gap_rows = [x["meta"] for x in _control(db) if "gap_why" in x["meta"]]
    assert len(gap_rows) == 1
    assert {k: gap_rows[0][k] for k in ("gap_lo", "gap_hi", "gap_why")} == {
        "gap_lo": 3, "gap_hi": 4, "gap_why": "queue_full"}
    assert gap_rows[0]["pid"] == sink._pid
    assert sink.snapshot()["gaps_persisted"] == 1


@pytest.mark.asyncio
async def test_unclean_exit_of_a_dead_process_is_a_recorded_gap(monkeypatch):
    import hermes_librarian.decision_log as dl

    db = FakeDB()
    _seed_marker(db, 1, {"boot": "start", "pid": 4242})  # never got an exit
    monkeypatch.setattr(dl, "_pid_alive", lambda pid: False)
    sink, _ = _sink(db)
    sink.start()
    r = await sink.barrier(timeout_s=5)
    assert r["state"] == "unsettled" and r["reason"] == "history has 1 recorded gap(s)"
    metas = [x["meta"] for x in _control(db)]
    assert {"gap_why": "unclean_exit", "pid": 4242, "m": 1} in metas
    assert {"exit": "recovered", "pid": 4242, "m": 1} in metas
    await sink.aclose()


@pytest.mark.asyncio
async def test_live_other_process_is_not_treated_as_a_crash(monkeypatch):
    import hermes_librarian.decision_log as dl

    db = FakeDB()
    _seed_marker(db, 1, {"boot": "start", "pid": 4242})  # another profile, still running
    monkeypatch.setattr(dl, "_pid_alive", lambda pid: True)
    sink, _ = _sink(db)
    sink.start()
    r = await sink.barrier(timeout_s=5)
    assert r["state"] == "settled"
    assert not [x for x in _control(db) if "gap_why" in x["meta"]]
    await sink.aclose()


@pytest.mark.asyncio
async def test_previous_clean_exit_leaves_no_history_gap():
    db = FakeDB()
    _seed_marker(db, 1, {"boot": "start", "pid": 4242})
    _seed_marker(db, 2, {"exit": "clean", "pid": 4242})
    sink, _ = _sink(db)
    sink.start()
    r = await sink.barrier(timeout_s=5)
    assert r["state"] == "settled"
    await sink.aclose()


@pytest.mark.asyncio
async def test_history_is_unknown_when_the_boot_check_cannot_write():
    from tests.test_decision_log_sink import _sink as _failing_sink

    sink = _failing_sink(FakeDB(), fail=RuntimeError("db down"))
    sink.start()
    r = await sink.barrier(timeout_s=0.2)
    assert r["state"] == "unsettled"
    assert r["reason"] == "history unknown: boot check failed"
    await sink.aclose()


def test_drop_storm_is_one_gap_range_not_one_entry_per_drop():
    # min_window above the storm size: this test is about coalescing, not the breaker.
    sink, _ = _sink(maxsize=1, thresholds=Thresholds(min_window=10**6))
    _emit(sink, 1000)  # seq 1 queued; 2..1000 dropped
    assert len(sink._gaps) == 1
    assert sink._gaps[0] == (2, 1000, "queue full")
