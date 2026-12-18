"""DecisionSink safety valves (feasibility report §14), against an in-memory fake DB.

- emit never raises and never blocks; a full queue drops and counts;
- the writer chains entries per owner, across batches and across several sinks
  (processes) sharing one database, and every chain verifies;
- writer errors are contained, counted, and trip the breaker after N in a row;
- drop rate, writer lag, emit time and log size each trip the breaker;
- a tripped sink is a no-op.
"""
from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from hermes_librarian.decision_log import (
    _GAP_COUNT_SQL,
    _LAST_GAP_ID_SQL,
    _MARKERS_SQL,
    COLUMNS,
    DecisionSink,
    Thresholds,
    verify_chain,
)


class FakeDB:
    """Shared state for several FakeConn: rows plus per-owner advisory locks."""

    def __init__(self, size: int = 0):
        self.rows: list[dict] = []
        self.locks: dict[str, asyncio.Lock] = {}
        self.size = size


class FakeConn:
    def __init__(self, db: FakeDB, fail: Exception | None = None):
        self.db = db
        self.fail = fail
        self.held: list[asyncio.Lock] = []
        self.pending: list[dict] = []
        self.closed = False

    @asynccontextmanager
    async def transaction(self):
        self.pending = []
        try:
            yield
            # UNIQUE (chain_partition_id, seq) and UNIQUE (event_id), as in V28.
            keys = {(r["chain_partition_id"], r["seq"]) for r in self.db.rows}
            events = {r["event_id"] for r in self.db.rows}
            for r in self.pending:
                assert (r["chain_partition_id"], r["seq"]) not in keys, "chain fork"
                assert r["event_id"] not in events, "duplicate event_id"
                keys.add((r["chain_partition_id"], r["seq"]))
                events.add(r["event_id"])
            self.db.rows.extend(self.pending)
        finally:
            for lock in self.held:
                lock.release()
            self.held = []
            self.pending = []

    async def execute(self, sql, *args):
        if self.fail is not None:
            raise self.fail
        assert "pg_advisory_xact_lock" in sql
        lock = self.db.locks.setdefault(args[0], asyncio.Lock())
        await lock.acquire()
        self.held.append(lock)
        await asyncio.sleep(0)  # let another writer try to interleave

    async def fetchrow(self, sql, part):
        mine = [r for r in self.db.rows if r["chain_partition_id"] == part]
        if not mine:
            return None
        last = max(mine, key=lambda r: r["seq"])
        return {"seq": last["seq"], "entry_hash": last["entry_hash"]}

    async def executemany(self, sql, rows):
        await asyncio.sleep(0)
        for values in rows:
            assert len(values) == len(COLUMNS)
            row = dict(zip(COLUMNS, values))
            row["meta"] = json.loads(row["meta"])
            row["id"] = len(self.db.rows) + len(self.pending) + 1  # bigserial stand-in
            self.pending.append(row)

    async def fetchval(self, sql, *args):
        acks = [int(r["meta"]["ack_through"]) for r in self.db.rows
                if r["action"] == "audit" and "ack" in r["meta"]]
        threshold = max(acks, default=0)
        if sql == _GAP_COUNT_SQL:
            return sum(1 for r in self.db.rows
                       if r["action"] == "audit" and "gap_why" in r["meta"]
                       and r.get("id", 0) > threshold)
        if sql == _LAST_GAP_ID_SQL:
            return max((r.get("id", 0) for r in self.db.rows
                        if r["action"] == "audit" and "gap_why" in r["meta"]), default=0)
        return self.db.size

    async def fetch(self, sql, *args):
        assert sql == _MARKERS_SQL
        return [{"meta": r["meta"]} for r in self.db.rows
                if r["action"] == "audit" and ("boot" in r["meta"] or "exit" in r["meta"])]

    async def close(self):
        self.closed = True


def _sink(db: FakeDB, **kw):
    fail = kw.pop("fail", None)

    async def connect():
        return FakeConn(db, fail)

    return DecisionSink(connect, interval_s=0.0, **kw)


def _chains(db: FakeDB) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for r in sorted(db.rows, key=lambda r: (r["owner"], r["seq"])):
        out.setdefault(r["owner"], []).append(r)
    return out


def test_emit_never_raises_on_bad_input():
    sink = _sink(FakeDB())
    sink.emit("", "recall_expose")            # no owner
    sink.emit("o", "not_an_action")           # unknown action
    sink.emit("o", "recall_expose", object(), {"x": object(), 1: 2, "ok": 1})
    assert sink.counters["enqueued"] == 1
    assert sink.counters["dropped"] == 0


def test_full_queue_drops_and_counts_without_blocking():
    sink = _sink(FakeDB(), maxsize=3, thresholds=Thresholds(min_window=10_000))
    for _ in range(10):
        sink.emit("o", "recall_expose")
    assert sink.counters["enqueued"] == 3
    assert sink.counters["dropped"] == 7
    assert sink.enabled  # below min_window: not judged yet


def test_sustained_drops_trip_the_breaker():
    sink = _sink(FakeDB(), maxsize=1, thresholds=Thresholds(min_window=200))
    for _ in range(400):
        sink.emit("o", "recall_expose")
    assert not sink.enabled
    assert "queue drops" in sink.trip_reason
    before = dict(sink.counters)
    sink.emit("o", "recall_expose")
    assert sink.counters == before  # tripped sink is a no-op
    assert sink.snapshot()["queued"] == 0


def test_slow_emit_trips_the_breaker():
    sink = _sink(FakeDB(), thresholds=Thresholds(min_window=200, emit_p95_ms=-1.0))
    for _ in range(250):
        sink.emit("o", "recall_expose")
    assert not sink.enabled
    assert "emit p95" in sink.trip_reason


@pytest.mark.asyncio
async def test_writer_chains_per_owner_across_batches():
    db = FakeDB()
    sink = _sink(db, batch=3)
    for i in range(10):
        sink.emit("alice" if i % 2 else "bob", "retain_admit", i, {"n": i})
    while sink.snapshot()["queued"]:
        await sink.flush_once()
    assert sink.counters["written"] == 10
    chains = _chains(db)
    assert set(chains) == {"alice", "bob"}
    for rows in chains.values():
        assert verify_chain(rows)["ok"]
        assert all(r["policy_id"] == "allow_all/1" and r["payload_hash"] is None for r in rows)


@given(st.lists(st.tuples(st.integers(0, 2), st.sampled_from(["a", "b", "c"])),
                min_size=1, max_size=60))
@settings(max_examples=40, deadline=None)
def test_concurrent_sinks_on_one_db_keep_every_chain_linear(plan):
    """Several processes (Hermes + MCP) appending for the same owners at once."""

    async def run():
        db = FakeDB()
        sinks = [_sink(db, batch=4, principal=f"p{i}") for i in range(3)]
        for which, owner in plan:
            sinks[which].emit(owner, "recall_expose")

        async def drain(s):
            while s.snapshot()["queued"]:
                await s.flush_once()

        await asyncio.gather(*(drain(s) for s in sinks))
        return db

    db = asyncio.run(run())
    assert len(db.rows) == len(plan)
    for rows in _chains(db).values():
        assert verify_chain(rows)["ok"]


@pytest.mark.asyncio
async def test_writer_errors_are_contained_then_trip():
    sink = _sink(FakeDB(), fail=RuntimeError("db down"), thresholds=Thresholds(consecutive_errors=3))
    for attempt in range(1, 4):
        sink.emit("o", "recall_expose")
        assert await sink.flush_once() == 0  # never raises
        assert sink.counters["writer_errors"] == attempt
    assert not sink.enabled
    assert "writer errors" in sink.trip_reason
    assert sink.counters["lost_on_error"] == 3


@pytest.mark.asyncio
async def test_a_success_resets_the_error_streak():
    db = FakeDB()
    calls = {"n": 0}

    async def connect():
        calls["n"] += 1
        return FakeConn(db, RuntimeError("blip") if calls["n"] == 1 else None)

    sink = DecisionSink(connect, interval_s=0.0, thresholds=Thresholds(consecutive_errors=2))
    sink.emit("o", "recall_expose")
    await sink.flush_once()
    sink.emit("o", "recall_expose")
    assert await sink.flush_once() == 1
    assert sink.counters["consecutive_errors"] == 0
    assert sink.enabled


@pytest.mark.asyncio
async def test_writer_lag_trips_the_breaker():
    now = {"t": 0.0}
    sink = DecisionSink(lambda: _connect(FakeDB()), interval_s=0.0,
                        thresholds=Thresholds(max_lag_s=5.0), clock=lambda: now["t"])
    sink.emit("o", "recall_expose")
    now["t"] = 10.0
    await sink.flush_once()
    assert not sink.enabled
    assert "lag" in sink.trip_reason


async def _connect(db):
    return FakeConn(db)


@pytest.mark.asyncio
async def test_log_size_cap_trips_and_warns():
    sink = _sink(FakeDB(size=900), thresholds=Thresholds(max_bytes=1000, size_check_s=0.0))
    await sink.flush_once()
    assert sink.enabled and sink.size_warned and sink.log_bytes == 900
    big = _sink(FakeDB(size=2000), thresholds=Thresholds(max_bytes=1000, size_check_s=0.0))
    await big.flush_once()
    assert not big.enabled
    assert "cap" in big.trip_reason


@pytest.mark.asyncio
async def test_background_task_writes_and_aclose_flushes():
    db = FakeDB()
    sink = _sink(db)
    sink.start()
    sink.emit("o", "retain_drop", None, {"reason": "noise"})
    for _ in range(50):
        if db.rows:
            break
        await asyncio.sleep(0.01)
    sink.emit("o", "recall_expose")
    await sink.aclose()
    assert len([r for r in db.rows if r["action"] != "audit"]) == 2
    assert verify_chain(_chains(db)["o"])["ok"]


def test_snapshot_has_no_content_fields():
    sink = _sink(FakeDB())
    sink.emit("o", "recall_expose", None, {"chars": 10})
    snap = sink.snapshot()
    assert snap["enabled"] and snap["queued"] == 1 and snap["policy_id"] == "allow_all/1"
    assert json.dumps(snap)  # plain JSON


@pytest.mark.asyncio
async def test_aclose_flushes_every_queued_batch():
    """Codex review on PR 212: more than one batch queued at close must all be written."""
    db = FakeDB()
    sink = _sink(db, batch=200)
    for i in range(201):
        sink.emit("o", "recall_expose", i)
    await sink.aclose(timeout_s=5.0)
    assert len([r for r in db.rows if r["action"] != "audit"]) == 201  # plus boot/exit rows
    assert verify_chain(_chains(db)["o"])["ok"]


@pytest.mark.asyncio
async def test_aclose_gives_up_on_a_failing_writer_without_spinning():
    sink = _sink(FakeDB(), fail=RuntimeError("down"), batch=2)
    for _ in range(10):
        sink.emit("o", "recall_expose")
    await sink.aclose(timeout_s=1.0)
    assert sink.counters["writer_errors"] == 1
