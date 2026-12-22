"""CAP-032: differential properties of the extracted prefetch helpers.

Generated seeds/topics/settings test the pure helpers and the settings
binding against the unchanged legacy provider/config. The orchestration
itself is covered by the matched real-store flag-matrix integration
test; provider/config wiring stays legacy.
"""
from __future__ import annotations

import dataclasses

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from castellan import _prefetch as core
from hermes_librarian import provider as legacy_provider
from hermes_librarian.config import HermesLibrarianConfig
from hermes_librarian.provider import HermesLibrarianMemoryProvider

WORDS = st.sampled_from([
    "bike", "lake", "coffee", "zyzzogeton", "budget", "secret", "password",
    "api_key", "turn", "alpha", "beta", "gamma", "delta", "x", "",
])
TEXT = st.lists(WORDS, max_size=30).map(" ".join)


def _legacy(**cfg):
    p = HermesLibrarianMemoryProvider.__new__(HermesLibrarianMemoryProvider)
    p.config = HermesLibrarianConfig(**cfg)
    p._recent_topics = []
    p._recent_turns = []
    p.last_adaptive = None
    return p


def _seed(i, sim, session, content):
    return {"id": str(i), "src": "conversation", "similarity": sim,
            "content": content, "session_id": session,
            "ts": "2026-01-01T00:00:00+00:00"}


SEEDS = st.lists(
    st.builds(_seed, st.integers(0, 999),
              st.floats(0.0, 1.0, allow_nan=False),
              st.sampled_from(["s1", "s2", "s3", None]), TEXT),
    max_size=20)


@given(SEEDS, st.sampled_from([100, 300, 1200, 4000]))
@settings(max_examples=200)
def test_budget_seeds_matches_legacy(seeds, max_tokens):
    legacy = _legacy(max_tokens=max_tokens)
    actual = core._budget_seeds(
        core._PrefetchSettings(max_tokens=max_tokens), [dict(s) for s in seeds])
    expected = legacy._budget_seeds([dict(s) for s in seeds])
    assert actual == expected


@given(SEEDS, st.sampled_from(["gap", "sessions", "bogus"]),
       st.integers(1, 6), st.integers(1, 20))
@settings(max_examples=200)
def test_adaptive_split_matches_legacy(seeds, rule, vector_k, k_max):
    legacy = _legacy(vector_k=vector_k, adaptive_k_max=k_max,
                     adaptive_k_rule=rule if rule in ("gap", "sessions") else "gap")
    # Legacy provider reads the raw config value; an unknown rule falls
    # into the gap branch. Mirror that raw value on the legacy side.
    legacy.config.adaptive_k_rule = rule
    diag = core._Diagnostics()
    actual_seeds, actual_tail = core._adaptive_split(
        core._PrefetchSettings(vector_k=vector_k, adaptive_k_max=k_max,
                               adaptive_k_rule=rule),
        diag, [dict(s) for s in seeds])
    expected_seeds, expected_tail = legacy._adaptive_split(
        [dict(s) for s in seeds])
    assert actual_seeds == expected_seeds
    assert actual_tail == expected_tail
    assert diag.last_adaptive == legacy.last_adaptive


@given(SEEDS, SEEDS)
@settings(max_examples=200)
def test_adaptive_tail_payload_matches_legacy(tail, selected):
    actual = core._adaptive_tail_payload(
        [dict(s) for s in tail], [dict(s) for s in selected])
    expected = HermesLibrarianMemoryProvider._adaptive_tail_payload(
        [dict(s) for s in tail], [dict(s) for s in selected])
    assert actual == expected


@given(TEXT, st.lists(TEXT, max_size=8), st.lists(TEXT, max_size=6))
@settings(max_examples=200)
def test_enrich_query_matches_legacy(query, topics, turns):
    legacy = _legacy()
    legacy._recent_topics = list(topics)
    legacy._recent_turns = list(turns)
    assert core._enrich_query(query, topics, turns) == legacy._enrich_query(query)


def test_settings_defaults_pin_legacy_config_defaults():
    cfg = HermesLibrarianConfig()
    actual = core._PrefetchSettings()
    for f in dataclasses.fields(actual):
        assert getattr(actual, f.name) == getattr(cfg, f.name), f.name


@given(st.sampled_from(["vector", "shadow", "hybrid", " VECTOR ", "bogus", ""]),
       st.sampled_from(["all", "any", "bogus"]),
       st.sampled_from(["gap", "sessions", "bogus"]),
       st.sampled_from(["sql", "flower", "bogus"]),
       st.sampled_from(["head", "match", "bogus"]),
       st.integers(-3, 5))
@settings(max_examples=200)
def test_settings_validation_matches_legacy_semantics(
        mode, match, rule, source, window, radius):
    if mode.strip().lower() not in ("vector", "shadow", "hybrid"):
        with pytest.raises(ValueError, match="retrieval_mode"):
            core._PrefetchSettings(retrieval_mode=mode)
        return
    s = core._PrefetchSettings(
        retrieval_mode=mode, lexical_match=match, adaptive_k_rule=rule,
        neighbor_source=source, span_window=window, neighbor_radius=radius)
    assert s.retrieval_mode == mode.strip().lower()
    assert s.lexical_match == (match if match in ("all", "any") else "all")
    assert s.adaptive_k_rule == (rule if rule in ("gap", "sessions") else "gap")
    assert s.neighbor_source == (source if source in ("sql", "flower") else "sql")
    assert s.span_window == (window if window in ("head", "match") else "match")
    assert s.neighbor_radius == max(1, radius)


def test_prefetch_constants_match_legacy():
    assert core.SECRET_RE.pattern == legacy_provider.SECRET_RE.pattern
    assert core.SECRET_RE.flags == legacy_provider.SECRET_RE.flags
    assert core.SRC_REF_MAX == legacy_provider.SRC_REF_MAX
    assert core.ROUTED_LEXICAL == legacy_provider.ROUTED_LEXICAL
