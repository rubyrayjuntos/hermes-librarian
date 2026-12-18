"""m1 meta (STEWARDSHIP_METRICS §7 step 1): ``m`` on every event, ``src`` as a bounded list of
local row refs, ``latency_ms`` on recall, ``n_targets`` on delete. Meta-only; no migration.

Property tests: src is bounded and never carries content; every emitted row carries m;
recall output is unchanged by the log (covered in test_decision_log_provider).
"""
from __future__ import annotations

import asyncio
import json
import re

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from hermes_librarian.decision_log import (
    SCHEMA_VERSION,
    SRC_REF_MAX,
    clean_meta,
)
from hermes_librarian.provider_helpers import src_ref
from tests.test_decision_log_provider import _provider, _RecordingSink, _row
from tests.test_decision_log_sink import FakeDB, _sink

_SRC = re.compile(r"^([0-9]{1,18}|mem:[0-9]{1,18}|doc:[0-9]{1,18})$")


@pytest.mark.parametrize("span, expected", [
    ("5", "5"),
    ("mem:5", "mem:5"),
    ("doc:9", "doc:9"),
    ("conv:5", None),       # not a span form: memory_get would not resolve it
    ("entry:5", None),
    ("conv_7", None),       # not a span form the recall path produces
    ("mem:-1", None),
    ("doc:", None),
    ("hello world", None),
    ("", None),
    (None, None),
])
def test_src_ref_maps_span_refs_to_the_spec_form(span, expected):
    assert src_ref(span) == expected


@given(st.lists(st.one_of(
    st.from_regex(r"^([0-9]{1,12}|mem:[0-9]{1,12}|doc:[0-9]{1,12})$", fullmatch=True),
    st.text(max_size=40)), max_size=40))
@settings(max_examples=200, deadline=None)
def test_src_is_bounded_and_holds_only_ref_shaped_strings(refs):
    out = clean_meta({"src": refs}).get("src")
    if all(_SRC.match(r) for r in refs) and len(refs) <= SRC_REF_MAX:
        assert out == refs
    else:
        assert out is None  # a whole list is kept or dropped, never partly filtered
    if out is not None:
        assert len(out) <= SRC_REF_MAX and all(_SRC.match(r) for r in out)


def test_src_over_the_bound_or_with_content_is_dropped():
    assert "src" not in clean_meta({"src": [str(i) for i in range(SRC_REF_MAX + 1)]})
    assert "src" not in clean_meta({"src": ["1", "the user said hello"]})
    assert "src" not in clean_meta({"src": "1"})  # must be a list
    assert "src" not in clean_meta({"src": ["conv:1"]})  # the old form is not a span ref


def test_latency_is_a_single_float_and_counts_are_ints():
    assert clean_meta({"latency_ms": 1.23456})["latency_ms"] == 1.235
    assert "latency_ms" not in clean_meta({"latency_ms": {"embed": 1.0}})  # no per-stage dict
    assert clean_meta({"n_targets": 3})["n_targets"] == 3


@pytest.mark.asyncio
async def test_every_written_row_carries_the_schema_version():
    db = FakeDB()
    sink = _sink(db)
    sink.emit("o", "retain_drop", None, {"reason": "noise"})
    sink.emit("o", "recall_expose", None, {"tool": "prefetch", "src": ["1"],
                                           "latency_ms": 2.5})
    await sink.aclose()
    decisions = [r for r in db.rows if r["action"] != "audit"]
    assert len(decisions) == 2
    assert all(r["meta"]["m"] == SCHEMA_VERSION == 1 for r in db.rows)
    recall = [r for r in decisions if r["action"] == "recall_expose"][0]
    assert recall["meta"]["src"] == ["1"] and recall["meta"]["latency_ms"] == 2.5


def test_prefetch_records_latency_and_the_refs_it_injected():
    rows = [_row(1, "alpha note"), _row(2, "beta note")]
    rec = _RecordingSink()
    _provider(rows, sink=rec).prefetch("alpha")
    meta = rec.calls[-1][3]
    assert isinstance(meta["latency_ms"], float) and meta["latency_ms"] >= 0.0
    assert meta["src"] and all(_SRC.match(x) for x in meta["src"])
    assert set(meta["src"]) <= {"1", "2"}


def test_prefetch_with_no_hits_records_an_empty_src():
    rec = _RecordingSink()
    _provider([], sink=rec).prefetch("nothing here")
    assert rec.calls[-1][3]["src"] == []


@pytest.mark.asyncio
async def test_remove_memory_entries_returns_the_rows_removed():
    from hermes_librarian.store import Store as _Real

    class _Conn:
        async def execute(self, sql, *args):
            return "DELETE 3"

    class _Acquire:
        async def __aenter__(self):
            return _Conn()

        async def __aexit__(self, *exc):
            return False

    class _Pool:
        def acquire(self):
            return _Acquire()

    store = _Real.__new__(_Real)
    store.pool = _Pool()
    assert await store.remove_memory_entries("agent", "memory", "x") == 3
    assert asyncio.iscoroutinefunction(_Real.remove_memory_entries)


# ---- m1 completion: src on memory_get / memory_search, n_targets on correct -------------

class _MemStore:
    """Records the write; replace reports how many rows matched (0 = inserted)."""

    def __init__(self, matched: int):
        self.matched = matched
        self.calls: list[str] = []

    async def replace_memory_entries(self, agent, target, old, content, vec, meta=None):
        self.calls.append("replace")
        from hermes_librarian.store import ReplaceOutcome
        if self.matched >= 2:
            return ReplaceOutcome(updated=0, matched=self.matched, result="rejected")
        if self.matched == 0:
            return ReplaceOutcome(updated=0, matched=0, result="inserted")
        return ReplaceOutcome(updated=1, matched=1, result="applied")

    async def upsert_memory_entry(self, agent, target, content, vec, meta=None):
        self.calls.append("upsert")


def _memory_item(action: str, old_text: str | None) -> dict:
    metadata = {"old_text": old_text} if old_text else {}
    return {"type": "memory", "action": action, "target": "memory", "content": "new fact",
            "metadata": metadata, "agent_identity": "agent-a"}


@pytest.mark.asyncio
async def test_correct_refused_when_ambiguous_records_zero_targets():
    from tests.test_decision_log_provider import _provider as _p
    rec = _RecordingSink()
    p = _p([], sink=rec)
    p.store = _MemStore(matched=2)
    await p._awrite_item(_memory_item("replace", "old fact"))
    [(_, action, _t, meta)] = rec.calls
    # two rows matched and none was exact: refused, nothing rewritten, and the decision says so
    assert action == "correct" and meta["n_targets"] == 0 and meta["matched"] == 2
    assert meta["replace"] == "rejected"


@pytest.mark.asyncio
async def test_a_single_match_correct_records_one_target_applied():
    from tests.test_decision_log_provider import _provider as _p
    rec = _RecordingSink()
    p = _p([], sink=rec)
    p.store = _MemStore(matched=1)
    await p._awrite_item(_memory_item("replace", "old fact"))
    meta = rec.calls[-1][3]
    assert meta["n_targets"] == 1 and meta["matched"] == 1 and meta["replace"] == "applied"


@pytest.mark.asyncio
async def test_correct_that_matched_nothing_records_zero_targets():
    from tests.test_decision_log_provider import _provider as _p
    rec = _RecordingSink()
    p = _p([], sink=rec)
    p.store = _MemStore(matched=0)
    await p._awrite_item(_memory_item("replace", "absent"))
    assert rec.calls[-1][3]["n_targets"] == 0 and rec.calls[-1][3]["matched"] == 0


@pytest.mark.asyncio
async def test_correct_without_old_text_is_a_plain_insert_with_zero_targets():
    from tests.test_decision_log_provider import _provider as _p
    rec = _RecordingSink()
    p = _p([], sink=rec)
    store = _MemStore(matched=0)
    p.store = store
    await p._awrite_item(_memory_item("replace", None))
    assert store.calls == ["upsert"]
    assert rec.calls[-1][3]["n_targets"] == 0 and rec.calls[-1][3]["matched"] == 0


def test_memory_search_records_the_src_of_the_hits_it_returned():
    async def seeds(_query, _k):
        return None, [
            {"id": "1", "src": "conversation", "content": "alpha", "ts": "2026-12-01",
             "similarity": 0.9},
            {"id": "7", "src": "memory_entry", "content": "beta", "ts": "2026-12-01",
             "similarity": 0.8},
        ]

    rec = _RecordingSink()
    p = _provider([], sink=rec, tiered_injection=True)
    p._memory_tool_calls_this_turn = 0
    p._aembed_and_search = seeds

    async def no_overlays(_items):
        return None

    p._aspan_overlays = no_overlays
    p.handle_tool_call("memory_search", {"query": "x", "k": 3})
    meta = rec.calls[-1][3]
    assert meta["tool"] == "memory_search" and meta["src"] == ["1", "mem:7"]
    assert isinstance(meta["latency_ms"], float)


class _GetStore:
    async def conversations_by_ids(self, ids, agent_identity=None):
        return [{"id": i, "role": "user", "ts": "2026-12-01", "content": "alpha"}
                for i in ids if i == 1]

    async def memory_entries_by_ids(self, ids, agent_identity=None):
        return [{"id": i, "created_at": "2026-12-01", "content": "beta"}
                for i in ids if i == 7]


def test_memory_get_records_only_the_src_of_bodies_it_found():
    rec = _RecordingSink()
    p = _provider([], sink=rec, tiered_injection=True)
    p._memory_tool_calls_this_turn = 0
    p.store = _GetStore()

    async def no_overlays(_items):
        return None

    p._aspan_overlays = no_overlays
    p.handle_tool_call("memory_get", {"ids": ["1", "mem:7", "99"]})
    meta = rec.calls[-1][3]
    assert meta["tool"] == "memory_get" and meta["src"] == ["1", "mem:7"]


def test_a_later_memory_call_does_not_inherit_an_earlier_src():
    rec = _RecordingSink()
    p = _provider([], sink=rec, tiered_injection=True)
    p._memory_tool_calls_this_turn = 0
    p._last_recall_src = ["9"]  # left over from some earlier recall

    async def fake_get(ids, offset=0):
        return json.dumps({"result": "no matches"})

    p._amemory_get = fake_get
    p.handle_tool_call("memory_get", {"ids": ["404"]})
    assert rec.calls[-1][3]["src"] == []
