"""metrics.compute (STEWARDSHIP_METRICS §3, §7 step 2): pure, per-owner, and honest about n/a.

- golden: one owner's window, every captured metric worked out by hand;
- properties (spec): RET-1 in [0,1]; ratios in [0,1]; n/a when the input is absent; adding
  another owner's events never changes this owner's metrics;
- integrity: completeness below 0.99, or unknown, is degraded; deletes degrade erasure (ISO-F3).
"""
from __future__ import annotations

import datetime
import json

from hypothesis import given, settings
from hypothesis import strategies as st

from hermes_librarian.metrics import ISO_F3_REASON, SCHEMA, compute

T0 = datetime.datetime(2026, 12, 1, 9, 0, tzinfo=datetime.timezone.utc)


def _ev(owner, action, minutes=0, **meta):
    return {"owner": owner, "action": action, "meta": meta,
            "created_at": (T0 + datetime.timedelta(minutes=minutes)).isoformat()}


def _golden_events():
    a = "owner-a"
    return [
        _ev(a, "retain_admit", 1, new=True), _ev(a, "retain_admit", 2, new=True),
        _ev(a, "retain_admit", 3, new=True), _ev(a, "retain_admit", 4, new=False),
        _ev(a, "retain_drop", 5, reason="noise"), _ev(a, "retain_drop", 6, reason="non_primary_context"),
        _ev(a, "recall_expose", 7, tool="prefetch", outcome="ok", spans=1, chars=100,
            latency_ms=2.0, src=["1", "mem:7"]),
        _ev(a, "recall_expose", 8, tool="prefetch", outcome="", spans=3, chars=300,
            latency_ms=4.0, src=[]),
        _ev(a, "recall_expose", 9, tool="memory_get", chars=50, latency_ms=1.0, src=["2"]),
        _ev(a, "correct", 10, memory_action="replace", n_targets=1, matched=2),
        _ev(a, "delete", 11, memory_action="remove", n_targets=2),
        _ev("owner-a-other", "retain_admit", 12, new=True),  # other owner: must not leak in
        _ev(a, "audit", 13),                                   # control row: not a decision
    ]


def test_golden_window_matches_hand_computed_values():
    out = compute(_golden_events())
    assert out["schema"] == SCHEMA and out["buckets"] == "none"
    m = out["owners"]["owner-a"]["metrics"]
    assert m["RET-1"]["value"] == 3 / 5          # 3 admit(new) / (3 + 2 drops)
    assert m["RET-2"]["value"] == {"noise": 1, "non_primary_context": 1}
    assert m["RET-3"]["value"] == 1 / 4          # 1 duplicate / 4 admits
    assert m["RET-4"]["value"] == 1 / 4          # 1 correct / 4 admits
    assert m["REC-1"]["value"] == {"prefetch": 2, "memory_get": 1}
    assert m["REC-2"]["value"] == {"p50": 100, "p95": 300}
    assert m["REC-3"]["value"] == {"p50": 1, "p95": 3}
    assert m["REC-4"]["value"] == 0 / 2          # no timeout or error among 2 prefetches
    assert m["REC-5"]["value"] == 3 / 3          # {"1","mem:7","2"} exposed / 3 admitted
    assert m["PRV-1"]["value"] == 2 / 3          # 2 of 3 non-empty recalls carry src
    assert m["EFF-1"]["value"] == {"p50": 2.0, "p95": 4.0}
    assert m["EFF-2"]["value"] == m["REC-2"]["value"]
    assert m["ERA-1"]["value"] == 1 and m["ERA-1"]["n_targets"] == 2
    assert m["ERA-2"]["value"] is None and "reason" in m["ERA-2"]
    assert out["owners"]["owner-a"]["n_events"] == 11   # 4 admits, 2 drops, 3 recalls, correct, delete; audit excluded


def test_erasure_is_degraded_under_iso_f3_when_a_delete_is_in_the_window():
    er = compute(_golden_events())["owners"]["owner-a"]["erasure"]
    assert er["status"] == "degraded" and er["reason"] == ISO_F3_REASON
    assert er["excluded"] == ["legacy_manifold"]
    assert "conversations" in er["coverage"]


def test_no_deletes_means_no_erasure_claim_at_all():
    evs = [e for e in _golden_events() if e["action"] != "delete"]
    er = compute(evs)["owners"]["owner-a"]["erasure"]
    assert er["status"] == "n/a" and "excluded" not in er


def test_window_is_half_open_and_utc():
    evs = _golden_events()
    start = (T0 + datetime.timedelta(minutes=5)).isoformat()
    end = (T0 + datetime.timedelta(minutes=8)).isoformat()
    out = compute(evs, window=(start, end))
    assert out["owners"]["owner-a"]["n_events"] == 3  # minutes 5, 6, 7 (8 excluded)


def test_integrity_gate():
    assert compute([])["integrity"]["status"] == "degraded"  # unknown is not ok
    assert "unknown" in compute([], completeness=None)["integrity"]["reason"]
    assert compute([], completeness=0.98)["integrity"]["status"] == "degraded"
    assert compute([], completeness=0.995)["integrity"]["status"] == "ok"


def test_ratio_metrics_without_a_denominator_are_not_computed():
    out = compute([_ev("o", "recall_expose", 1, tool="memory_get", chars=10)])
    m = out["owners"]["o"]["metrics"]
    assert m["RET-1"]["value"] is None and m["RET-1"]["reason"]
    assert m["REC-4"]["value"] is None
    assert m["PRV-1"]["value"] == 0.0  # 1 recall with chars, no src: denominator present


def test_string_meta_from_the_database_is_accepted():
    row = _ev("o", "retain_admit", 1)
    row["meta"] = json.dumps({"new": True})
    assert compute([row])["owners"]["o"]["metrics"]["RET-1"]["value"] == 1.0


_owners = st.sampled_from(["a", "b", "c"])
_actions = st.sampled_from(["retain_admit", "retain_drop", "recall_expose", "delete", "correct"])


@st.composite
def _events(draw):
    owner = draw(_owners)
    action = draw(_actions)
    meta = {}
    if action == "retain_admit":
        meta["new"] = draw(st.booleans())
    if action == "retain_drop":
        meta["reason"] = draw(st.sampled_from(["noise", "non_primary_context"]))
    if action == "recall_expose":
        meta["tool"] = draw(st.sampled_from(["prefetch", "memory_get", "memory_search"]))
        meta["chars"] = draw(st.integers(min_value=0, max_value=5000))
        meta["spans"] = draw(st.integers(min_value=0, max_value=20))
        meta["outcome"] = draw(st.sampled_from(["ok", "empty", "timeout", "error", ""]))
        meta["src"] = draw(st.lists(st.sampled_from(["1", "mem:2", "doc:3"]), max_size=3))
        meta["latency_ms"] = draw(st.floats(min_value=0, max_value=1000, allow_nan=False))
    if action == "delete":
        meta["n_targets"] = draw(st.integers(min_value=0, max_value=5))
    return {"owner": owner, "action": action, "meta": meta,
            "created_at": (T0 + datetime.timedelta(minutes=draw(st.integers(0, 500)))).isoformat()}


@settings(max_examples=200, deadline=None)
@given(st.lists(_events(), max_size=60))
def test_ratios_stay_in_bounds_and_n_a_is_explicit(events):
    out = compute(events)
    for owner_block in out["owners"].values():
        for mid, metric in owner_block["metrics"].items():
            if mid.startswith(("RET-1", "RET-3", "RET-4", "REC-4", "PRV-1")):
                if metric["value"] is None:
                    assert "reason" in metric
                else:
                    assert 0.0 <= metric["value"] <= 1.0 or mid == "RET-4"  # RET-4 can exceed 1
            if metric["value"] is None:
                assert metric.get("reason")


@settings(max_examples=150, deadline=None)
@given(st.lists(_events(), max_size=40), st.lists(_events(), max_size=40))
def test_other_owners_never_change_an_owners_metrics(mine, others):
    mine = [dict(e, owner="a") for e in mine]
    others = [dict(e, owner="z") for e in others]  # owner "z" is outside a/b/c
    alone = compute(mine)["owners"].get("a")
    mixed = compute(mine + others)["owners"].get("a")
    assert alone == mixed
