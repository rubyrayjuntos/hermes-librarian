"""Decision log under random sequences (Hypothesis stateful testing).

A RuleBasedStateMachine drives one DecisionSink with a pseudonymizer against an in-memory
fake database through random interleavings of: decisions from several owners (with
random, often hostile, meta), writer flushes, writer faults, breaker trips, and owner
erasure (salt deletion). After every step it checks:

1. conservation: enqueued == written + lost_on_error + discarded_on_trip + queued;
2. every stored chain partition verifies;
3. no raw owner name appears anywhere in stored rows or in the health snapshot;
4. every stored meta passes the allowlist;
5. after an owner is forgotten, their new rows land in a new, unlinked partition.

Recall byte-identity with the log on/off/broken is already a property test in
tests/test_decision_log_provider.py, so it is not repeated here.
"""
from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager

from hypothesis import settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, precondition, rule

from hermes_librarian.decision_log import (
    ACTIONS,
    COLUMNS,
    META_SCHEMA,
    DecisionSink,
    Pseudonymizer,
    Thresholds,
    clean_meta,
    verify_chain,
)

OWNERS = ["owner-alice-7f3k", "owner-bob-q9z2", "chat:telegram:55501234"]


class FakeDB:
    def __init__(self) -> None:
        self.rows: list[dict] = []
        self.salts: dict[tuple, str] = {}
        self.fail_next = False


class FakeConn:
    def __init__(self, db: FakeDB) -> None:
        self.db = db
        self.pending: list[dict] = []
        self.pending_salts: dict[tuple, str] = {}

    @asynccontextmanager
    async def transaction(self):
        self.pending, self.pending_salts = [], {}
        yield
        if self.db.fail_next:
            self.db.fail_next = False
            raise ConnectionError("injected writer fault")
        keys = {(r["chain_partition_id"], r["seq"]) for r in self.db.rows}
        for r in self.pending:
            assert (r["chain_partition_id"], r["seq"]) not in keys, "chain fork"
        self.db.rows.extend(self.pending)
        self.db.salts.update(self.pending_salts)

    def _salts(self) -> dict:
        return {**self.db.salts, **self.pending_salts}

    async def execute(self, sql, *args):
        if "pg_advisory_xact_lock" in sql:
            return "SELECT 1"
        if sql.startswith("INSERT INTO decision_log_owner_salt"):
            tenant, lookup, version, salt = args
            if (tenant, lookup, version) not in self._salts():
                self.pending_salts[(tenant, lookup, version)] = salt
            return "INSERT 0 1"
        if sql.startswith("DELETE FROM decision_log_owner_salt"):
            tenant, lookup = args
            gone = [k for k in self.db.salts if k[0] == tenant and k[1] == lookup]
            for k in gone:
                del self.db.salts[k]
            return f"DELETE {len(gone)}"
        raise AssertionError(sql)

    async def fetchrow(self, sql, *args):
        if "decision_log_owner_salt" in sql:
            salt = self._salts().get(tuple(args))
            return None if salt is None else {"salt": salt}
        (part,) = args
        mine = [r for r in self.db.rows + self.pending if r["chain_partition_id"] == part]
        if not mine:
            return None
        last = max(mine, key=lambda r: r["seq"])
        return {"seq": last["seq"], "entry_hash": last["entry_hash"]}

    async def executemany(self, sql, rows):
        for values in rows:
            row = dict(zip(COLUMNS, values))
            row["meta"] = json.loads(row["meta"])
            self.pending.append(row)

    async def fetchval(self, sql):
        return 0

    async def close(self):
        pass


hostile = st.one_of(
    st.text(max_size=40), st.integers(), st.floats(), st.booleans(), st.none(),
    st.sampled_from(OWNERS), st.lists(st.text(max_size=5), max_size=2),
)
metas = st.dictionaries(
    st.one_of(st.sampled_from(sorted(META_SCHEMA)), st.text(max_size=8)), hostile, max_size=5)


class DecisionLogMachine(RuleBasedStateMachine):
    def __init__(self) -> None:
        super().__init__()
        self.loop = asyncio.new_event_loop()
        self.db = FakeDB()
        db = self.db

        async def connect():
            return FakeConn(db)

        self.pz = Pseudonymizer(b"k" * 32)
        # Thresholds that never trip on their own: trips happen only through the rule.
        self.sink = DecisionSink(
            connect, interval_s=0.0, maxsize=16, batch=5, pseudonymizer=self.pz,
            thresholds=Thresholds(drop_rate=1.1, consecutive_errors=10**9,
                                  max_lag_s=1e9, emit_p95_ms=1e9, max_bytes=1 << 62),
        )
        self.partitions_before_forget: dict[str, set] = {}
        self.forgotten: set[str] = set()

    def teardown(self) -> None:
        self.loop.close()

    @rule(owner=st.sampled_from(OWNERS), action=st.sampled_from(sorted(ACTIONS)),
          ref=st.one_of(st.none(), st.integers(0, 99)), meta=metas)
    def decide(self, owner, action, ref, meta):
        self.sink.emit(owner, action, ref, meta)

    @rule()
    def flush(self):
        self.loop.run_until_complete(self.sink.flush_once())

    @rule()
    def writer_fault(self):
        self.db.fail_next = True
        self.loop.run_until_complete(self.sink.flush_once())
        self.db.fail_next = False

    @precondition(lambda self: self.sink.enabled)
    @rule()
    def trip(self):
        self.sink._trip("test trip")

    @rule(owner=st.sampled_from(OWNERS))
    def forget(self, owner):
        parts = {r["chain_partition_id"] for r in self.db.rows if self._is_owner(r, owner)}
        self.partitions_before_forget.setdefault(owner, set()).update(parts)
        self.forgotten.add(owner)
        asyncio_conn = FakeConn(self.db)
        from hermes_librarian.decision_log import forget_owner

        self.loop.run_until_complete(forget_owner(asyncio_conn, self.pz, owner))

    def _is_owner(self, row, owner) -> bool:
        lookup = self.pz.lookup_id("local", owner)
        salts = [s for (t, lk, _v), s in self.db.salts.items() if lk == lookup]
        return any(row["owner"] == self.pz.pseudonym("local", owner, s) for s in salts)

    @invariant()
    def conservation(self):
        c = self.sink.counters
        assert c["enqueued"] == (c["written"] + c["lost_on_error"] + c["discarded_on_trip"]
                                 + self.sink._queue.qsize()), c

    @invariant()
    def chains_verify(self):
        for part in {r["chain_partition_id"] for r in self.db.rows}:
            rows = sorted((r for r in self.db.rows if r["chain_partition_id"] == part),
                          key=lambda r: r["seq"])
            assert verify_chain(rows)["ok"]

    @invariant()
    def no_raw_owner_is_stored(self):
        blob = json.dumps([{k: str(v) for k, v in r.items()} for r in self.db.rows])
        blob += json.dumps(self.sink.snapshot(), default=str)
        for owner in OWNERS:
            assert owner not in blob
        assert all(r["key_version"] == 1 for r in self.db.rows)

    @invariant()
    def meta_is_allowlisted(self):
        for r in self.db.rows:
            assert clean_meta(r["meta"]) == r["meta"]

    @invariant()
    def forgotten_owners_start_unlinked_chains(self):
        for owner in self.forgotten:
            now = {r["chain_partition_id"] for r in self.db.rows if self._is_owner(r, owner)}
            assert not (now & self.partitions_before_forget.get(owner, set()))


TestDecisionLogMachine = DecisionLogMachine.TestCase
TestDecisionLogMachine.settings = settings(max_examples=150, stateful_step_count=40,
                                           deadline=None)
