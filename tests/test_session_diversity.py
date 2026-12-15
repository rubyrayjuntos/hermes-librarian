"""Session-diverse candidates in prefetch (config session_diversity, off by default).

No database: the fake store and provider of tests/test_adaptive_k.py. Off keeps today's bytes and
asks for vector_k. On asks once for session_diversity_pool hits and renders only ids from the
diverse head of vector_k, inside the same cap.
"""
from __future__ import annotations

import re

from test_adaptive_k import Q, _linear, _provider, _Store

from hermes_memory.config import CONFIG_SCHEMA_FIELDS, HybridAgeConfig
from hermes_memory.diversify import session_diverse_order
from hermes_memory.tokens import count_tokens, injection_token_cap

SPAN = re.compile(r'<span[^>]*\bid="(\d+)"')
PTR = re.compile(r'<pointer[^>]*\bid="(\d+)"')

# Ranks 1-12 all from session "a"; ranks 13-48 one session each.
CLUSTERED = ["a"] * 12 + [f"s{i}" for i in range(13, 49)]


def _ids(block: str) -> set[str]:
    return set(SPAN.findall(block)) | set(PTR.findall(block))


def test_defaults_off():
    cfg = HybridAgeConfig()
    assert cfg.session_diversity is False
    assert cfg.session_diversity_per_session == 2
    assert cfg.session_diversity_pool == 48
    by_key = {f["key"]: f for f in CONFIG_SCHEMA_FIELDS}
    assert by_key["session_diversity"]["default"] is False
    assert by_key["session_diversity_per_session"]["default"] == 2
    assert by_key["session_diversity_pool"]["default"] == 48


async def test_flag_off_keeps_the_query_and_the_bytes():
    store = _Store(_linear(sessions=CLUSTERED))
    off = await _provider(store)._aprefetch(Q)
    assert store.calls == [{"k": 12, "owner": "agent-a"}]
    base = await _provider(_Store(_linear(12, sessions=CLUSTERED)))._aprefetch(Q)
    assert off == base


async def test_flag_on_one_pool_query_and_only_head_ids_render():
    store = _Store(_linear(sessions=CLUSTERED))
    p = _provider(store, session_diversity=True)
    on = await p._aprefetch(Q)
    assert store.calls == [{"k": 48, "owner": "agent-a"}]
    head = {str(i + 1) for i in session_diverse_order(CLUSTERED, k=12, per_session=2)[:12]}
    assert head == {"1", "2"} | {str(i) for i in range(13, 23)}
    rendered = _ids(on)
    assert rendered and rendered <= head
    assert count_tokens(on) <= injection_token_cap(p.config.max_tokens)


async def test_flag_on_is_identity_when_sessions_are_already_diverse():
    rows = _linear()  # every rank its own session
    off = await _provider(_Store(rows))._aprefetch(Q)
    on = await _provider(_Store(rows), session_diversity=True)._aprefetch(Q)
    assert on == off


async def test_per_session_at_or_above_k_is_identity():
    rows = _linear(sessions=CLUSTERED)
    off = await _provider(_Store(rows))._aprefetch(Q)
    on = await _provider(_Store(rows), session_diversity=True, session_diversity_per_session=12)._aprefetch(Q)
    assert on == off


async def test_hybrid_mode_is_inert():
    rows = _linear(sessions=CLUSTERED)
    off = await _provider(_Store(rows), retrieval_mode="hybrid", hybrid_excerpts=True)._aprefetch(Q)
    store = _Store(rows)
    on = await _provider(store, retrieval_mode="hybrid", hybrid_excerpts=True,
                         session_diversity=True)._aprefetch(Q)
    assert on == off
