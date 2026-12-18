"""m1 meta (STEWARDSHIP_METRICS §7 step 1): ``m`` on every event, ``src`` as a bounded list of
local row refs, ``latency_ms`` on recall, ``n_targets`` on delete. Meta-only; no migration.

Property tests: src is bounded and never carries content; every emitted row carries m;
recall output is unchanged by the log (covered in test_decision_log_provider).
"""
from __future__ import annotations

import asyncio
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

_SRC = re.compile(r"^(conv|entry|doc):[0-9]{1,18}$")


@pytest.mark.parametrize("span, expected", [
    ("5", "conv:5"),
    ("mem:5", "entry:5"),
    ("doc:9", "doc:9"),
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
    st.from_regex(r"^(conv|entry|doc):[0-9]{1,12}$", fullmatch=True),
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
    assert "src" not in clean_meta({"src": [f"conv:{i}" for i in range(SRC_REF_MAX + 1)]})
    assert "src" not in clean_meta({"src": ["conv:1", "the user said hello"]})
    assert "src" not in clean_meta({"src": "conv:1"})  # must be a list


def test_latency_is_a_single_float_and_counts_are_ints():
    assert clean_meta({"latency_ms": 1.23456})["latency_ms"] == 1.235
    assert "latency_ms" not in clean_meta({"latency_ms": {"embed": 1.0}})  # no per-stage dict
    assert clean_meta({"n_targets": 3})["n_targets"] == 3


@pytest.mark.asyncio
async def test_every_written_row_carries_the_schema_version():
    db = FakeDB()
    sink = _sink(db)
    sink.emit("o", "retain_drop", None, {"reason": "noise"})
    sink.emit("o", "recall_expose", None, {"tool": "prefetch", "src": ["conv:1"],
                                           "latency_ms": 2.5})
    await sink.aclose()
    decisions = [r for r in db.rows if r["action"] != "audit"]
    assert len(decisions) == 2
    assert all(r["meta"]["m"] == SCHEMA_VERSION == 1 for r in db.rows)
    recall = [r for r in decisions if r["action"] == "recall_expose"][0]
    assert recall["meta"]["src"] == ["conv:1"] and recall["meta"]["latency_ms"] == 2.5


def test_prefetch_records_latency_and_the_refs_it_injected():
    rows = [_row(1, "alpha note"), _row(2, "beta note")]
    rec = _RecordingSink()
    _provider(rows, sink=rec).prefetch("alpha")
    meta = rec.calls[-1][3]
    assert isinstance(meta["latency_ms"], float) and meta["latency_ms"] >= 0.0
    assert meta["src"] and all(_SRC.match(x) for x in meta["src"])
    assert set(meta["src"]) <= {"conv:1", "conv:2"}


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
