"""CAP-027/CAP-030: differential properties of the extracted retrieval deps.

Generated values test the pure algorithms against the unchanged legacy
implementations, not simulated runtime/storage. The real-store lexical SQL
is compared separately in tests/integration/test_castellan_lexical.py.
"""
from __future__ import annotations

import copy
import datetime as dt
import math

from hypothesis import example, given, settings
from hypothesis import strategies as st

from castellan import _adaptive as core_adaptive
from castellan import _fusion as core_fusion
from castellan import _lexical as core_lexical
from hermes_librarian import adaptive as legacy_adaptive
from hermes_librarian import fusion as legacy_fusion
from hermes_librarian import lexical as legacy_lexical

IDS = st.sampled_from(["1", "2", "3", "conv_1", "conv_2", "mem_7", "", None, 5])
SRCS = st.sampled_from(["conversation", "memory_entry", "doc_chunk", None])
TS = st.one_of(
    st.none(),
    st.sampled_from([
        "2026-11-01T10:00:00+00:00",
        "2026-11-01T12:00:00+02:00",
        "2026-12-01T09:30:00",
        "not-a-timestamp",
        "",
    ]),
    st.datetimes(
        min_value=dt.datetime(2020, 1, 1),
        max_value=dt.datetime(2030, 1, 1),
        timezones=st.one_of(st.none(), st.just(dt.timezone.utc)),
    ),
)


@st.composite
def seeds(draw, max_size=12):
    out = []
    for _ in range(draw(st.integers(0, max_size))):
        seed = {"id": draw(IDS), "src": draw(SRCS),
                "content": draw(st.text(max_size=40))}
        stamp = draw(TS)
        if draw(st.booleans()):
            seed["ts"] = stamp
        else:
            seed["created_at"] = stamp
        if draw(st.booleans()):
            seed["similarity"] = draw(st.floats(0, 1, allow_nan=False))
        out.append(seed)
    return out


def test_constants_match_legacy():
    assert core_lexical.RRF_K == legacy_lexical.RRF_K == 60
    assert core_lexical.LEXICAL_MATCHES == legacy_lexical.LEXICAL_MATCHES == ("all", "any")
    assert core_lexical.TSV_EXPR == legacy_lexical.TSV_EXPR
    assert core_adaptive.ADAPTIVE_RULES == legacy_adaptive.ADAPTIVE_RULES == ("gap", "sessions")


@settings(max_examples=200, deadline=None)
@given(mode=st.one_of(st.none(), st.sampled_from(
    ["all", "any", "ALL", "Any", " any", "any ", "", "bogus"])))
def test_tsquery_sql_matches_legacy(mode):
    assert core_lexical.tsquery_sql(mode) == legacy_lexical.tsquery_sql(mode)


@settings(max_examples=200, deadline=None)
@given(items=seeds())
def test_seed_and_ts_keys_match_legacy(items):
    for seed in items:
        assert core_lexical.seed_key(seed) == legacy_lexical.seed_key(seed)
        assert core_lexical._ts_key(seed) == legacy_lexical._ts_key(seed)


@settings(max_examples=200, deadline=None)
@example(rankings=[["a"], ["a"], ["a"]], k=4)
@given(rankings=st.lists(
           st.lists(st.sampled_from(["a", "b", "c", "d", "e"]), max_size=10),
           max_size=4),
       k=st.one_of(st.just(60), st.integers(0, 200)))
def test_rrf_matches_legacy(rankings, k):
    assert core_fusion.rrf_scores(rankings, k=k) == legacy_fusion.rrf_scores(rankings, k=k)
    assert core_fusion.rrf(rankings, k=k) == legacy_fusion.rrf(rankings, k=k)
    scores = core_fusion.rrf_scores(rankings, k=k)
    entries = sum(len(ranking) for ranking in rankings)
    assert all(
        0 < score <= math.nextafter(entries / (k + 1), math.inf)
        for score in scores.values()
    )


@settings(max_examples=200, deadline=None)
@given(vector=seeds(), lexical=seeds(), recency=st.booleans(),
       k=st.one_of(st.just(60), st.integers(0, 200)))
def test_fuse_seeds_matches_legacy_and_never_mutates(vector, lexical, recency, k):
    before = copy.deepcopy((vector, lexical))
    expected = legacy_lexical.fuse_seeds(vector, lexical, recency=recency, k=k)
    actual = core_lexical.fuse_seeds(vector, lexical, recency=recency, k=k)
    assert actual == expected
    assert (vector, lexical) == before
    keys = [core_lexical.seed_key(s) for s in actual]
    assert len(keys) == len(set(keys))
    assert all(s["rank_score"] > 0 for s in actual)
    vector_keys = {core_lexical.seed_key(s) for s in vector}
    for seed in actual:
        if core_lexical.seed_key(seed) in vector_keys:
            assert "lexical" not in seed


@settings(max_examples=200, deadline=None)
@given(sims=st.lists(st.floats(-1, 1, allow_nan=False, allow_infinity=False),
                      max_size=60),
       k=st.integers(0, 60), k_max=st.integers(0, 80))
def test_gap_depth_matches_legacy_and_bounds(sims, k, k_max):
    actual = core_adaptive.gap_depth(sims, k=k, k_max=k_max)
    assert actual == legacy_adaptive.gap_depth(sims, k=k, k_max=k_max)
    if k >= 1:
        assert min(len(sims), k) <= actual <= min(len(sims), max(k_max, k))


@settings(max_examples=200, deadline=None)
@given(sessions=st.lists(
           st.one_of(st.none(), st.sampled_from(["s1", "s2", "s3", "s4"])),
           max_size=60),
       k=st.integers(0, 60), k_max=st.integers(0, 80))
def test_sessions_depth_matches_legacy_and_bounds(sessions, k, k_max):
    actual = core_adaptive.sessions_depth(sessions, k=k, k_max=k_max)
    assert actual == legacy_adaptive.sessions_depth(sessions, k=k, k_max=k_max)
    if k >= 1:
        assert min(len(sessions), k) <= actual <= min(len(sessions), max(k_max, k))
