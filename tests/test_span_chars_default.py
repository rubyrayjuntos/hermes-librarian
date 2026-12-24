"""span_chars / full_span_cap defaults (Ray, 2026-12-15): 8 full spans of a 400-character window.

Judged evidence: docs/archive/superpowers/specs/2026-12-15-span-width-design.md. span_chars 600 with
full_span_cap 4 must reproduce the earlier rendering byte for byte.
"""
from __future__ import annotations

import re

from hypothesis import given, settings
from hypothesis import strategies as st
from test_sprint9_packer_flower import _s9_yaml

from hermes_librarian.config import HermesLibrarianConfig
from hermes_librarian.provider_helpers import format_span_injection
from hermes_librarian.tokens import count_tokens

Q = "Which bike shop did I visit after the lake trip?"
FULL = re.compile(r'(<span [^>]*>)(.*?)</span>', re.S)


def _spans(n=12, chars=1500, seed=0):
    out = []
    for i in range(1, n + 1):
        text = (f"filler {seed} words about the weekend " * 60)[:chars // 2] + " bike shop lake trip " + ("more " * 200)
        out.append({"score": 0.9 - 0.01 * i, "content": text[:chars], "speaker": "user", "turn_id": i,
                    "id": str(i), "session_id": f"s{i % 3}", "created_at": "2026-09-02T16:35:00+00:00",
                    "prev": {"turn_id": 100 + i, "role": "assistant", "content": "x" * 900}})
    return out


def test_defaults_are_eight_spans_of_400():
    c = HermesLibrarianConfig()
    assert (c.full_span_cap, c.span_chars) == (8, 400)


def test_yaml_restores_the_earlier_rendering(tmp_path, monkeypatch):
    cfg = _s9_yaml(tmp_path, monkeypatch, "  full_span_cap: 4\n  span_chars: 600\n")
    assert (cfg.full_span_cap, cfg.span_chars) == (4, 600)


def test_span_chars_600_is_byte_identical_to_the_earlier_renderer():
    for cap in (4, 8):
        assert format_span_injection(_spans(), token_budget=1080, full_span_cap=cap, match_query=Q) == \
            format_span_injection(_spans(), token_budget=1080, full_span_cap=cap, match_query=Q, span_chars=600)


@given(st.integers(100, 1200), st.integers(1, 12), st.integers(0, 3), st.booleans())
@settings(max_examples=60, deadline=None)
def test_full_spans_respect_span_chars_and_the_cap(span_chars, cap, seed, match):
    block = format_span_injection(_spans(seed=seed), token_budget=1080, full_span_cap=cap,
                                  match_query=Q if match else None, span_chars=span_chars)
    assert count_tokens(block) <= 1080
    full = [body for tag, body in FULL.findall(block) if 'neighbor="true"' not in tag]
    assert len(full) <= cap
    assert all(len(b.lstrip("…")) <= span_chars for b in full)


def test_400_by_8_fits_more_full_spans_than_600_by_4():
    n = lambda b: len([t for t, _ in FULL.findall(b) if 'neighbor="true"' not in t])  # noqa: E731
    old = format_span_injection(_spans(), token_budget=1080, full_span_cap=4, match_query=Q, span_chars=600)
    new = format_span_injection(_spans(), token_budget=1080, full_span_cap=8, match_query=Q, span_chars=400)
    assert n(new) > n(old)
