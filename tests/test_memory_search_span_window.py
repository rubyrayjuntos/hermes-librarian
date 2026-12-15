"""v1.7.1: memory_search renders full spans with the same span_chars / span_window
rules as the prefetch block (it used to cut the first 600 characters)."""
import html
import json
import re

import pytest

from hermes_librarian.config import HermesLibrarianConfig
from hermes_librarian.provider import HermesLibrarianMemoryProvider
from hermes_librarian.provider_helpers import format_span_injection
from hermes_librarian.tokens import injection_token_cap

QUERY = "Lisbon tram Alfama"
# The match sits well past the first 600 characters of the turn.
LONG = ("opening filler " * 60) + "the Lisbon tram 28 runs through Alfama " + ("tail filler " * 60)
SHORT = "a short turn about the Lisbon tram"
SPAN = re.compile(r"<span id=\"[^\"]*\"[^>]*>(.*?)</span>", re.S)


class _Store:
    async def vector_search(self, _literal, k, *, agent_identity=None):
        return [
            {"id": "1", "src": "conversation", "similarity": 0.9, "content": LONG,
             "ts": "2026-09-02T16:35:00+00:00"},
            {"id": "2", "src": "conversation", "similarity": 0.8, "content": SHORT,
             "ts": "2026-09-02T16:36:00+00:00"},
        ]

    async def conversations_by_ids(self, ids, agent_identity=None):
        return [{"id": str(i), "role": "user", "agent_identity": "agent-a"} for i in ids]


class _Embedder:
    async def embed_text(self, _text, *, as_query: bool = False):
        return [1.0, 0.0]


def _provider(**cfg):
    p = HermesLibrarianMemoryProvider.__new__(HermesLibrarianMemoryProvider)
    p.store = _Store()
    p.pool = None
    p.embedder = _Embedder()
    p.config = HermesLibrarianConfig(embed_dim=2, tiered_injection=True, **cfg)
    p._agent_identity = "agent-a"
    p._last_recall_count = 0
    p._recent_topics = []
    p._recent_turns = []
    p._loop = None
    return p


def _bodies(block):
    return [html.unescape(b) for b in SPAN.findall(block)]


def _search(**cfg):
    out = json.loads(_provider(**cfg).handle_tool_call("memory_search", {"query": QUERY, "k": 2}))
    return out["result"]


def _prefetch_style(query, **cfg):
    """What the prefetch path passes for the same config (provider.py render_excerpts)."""
    c = HermesLibrarianConfig(embed_dim=2, tiered_injection=True, **cfg)
    items = [
        {"turn_id": t, "id": str(t), "src": "conversation", "score": s, "speaker": "user",
         "uptake": "unknown", "content": body, "created_at": ts}
        for t, s, body, ts in (
            (1, 0.9, LONG, "2026-09-02T16:35:00+00:00"),
            (2, 0.8, SHORT, "2026-09-02T16:36:00+00:00"),
        )
    ]
    return format_span_injection(
        items, token_budget=injection_token_cap(c.max_tokens),
        full_span_cap=c.full_span_cap, pointer_cap=c.pointer_cap,
        pointer_token_budget=c.pointer_token_budget,
        match_query=(query if c.span_window == "match" else None),
        span_chars=c.span_chars,
    )


def test_defaults_are_eight_spans_of_400_with_match_window():
    c = HermesLibrarianConfig()
    assert (c.full_span_cap, c.span_chars, c.span_window) == (8, 400, "match")


def test_memory_search_default_window_is_span_chars_around_the_match():
    bodies = _bodies(_search())
    long_body = bodies[0]
    assert long_body.startswith("\u2026"), long_body[:80]
    assert len(long_body) - 1 == 400
    assert "Lisbon tram 28 runs through Alfama" in long_body


@pytest.mark.parametrize("span_chars", [250, 600])
def test_memory_search_window_follows_non_default_span_chars(span_chars):
    bodies = _bodies(_search(span_chars=span_chars))
    long_body = bodies[0]
    assert long_body.startswith("\u2026"), long_body[:80]
    assert len(long_body) - 1 == span_chars
    assert "Lisbon tram 28 runs through Alfama" in long_body


def test_memory_search_head_window_is_the_first_span_chars():
    long_body = _bodies(_search(span_window="head"))[0]
    assert not long_body.startswith("\u2026")
    assert long_body == LONG[:400]
    assert "Lisbon tram 28" not in long_body


def test_memory_search_head_window_follows_non_default_span_chars():
    assert _bodies(_search(span_window="head", span_chars=600))[0] == LONG[:600]


@pytest.mark.parametrize("cfg", [
    {},
    {"span_chars": 250},
    {"span_chars": 600},
    {"span_window": "head"},
    {"span_window": "head", "span_chars": 600},
])
def test_memory_search_matches_the_prefetch_rendering_for_the_same_config(cfg):
    assert _search(**cfg) == _prefetch_style(QUERY, **cfg)
