"""The packer budgets with the real token count (fix after Sprint 5's free exit run).

format_span_injection used to estimate every tag as len(tag)//4 + 20 tokens.
Dense text (CJK, digits, code) costs far more real tokens per character, so a
block could land over injection_token_cap (5 of 500 LongMemEval blocks, max
1741 tokens against a 1080 cap). The renderer now re-packs under a shrinking
budget until count_tokens(block) fits, using the same measure as the cap.
Blocks that already fit are returned untouched (byte-identical).
"""
from __future__ import annotations

import pytest

from hermes_librarian import provider_helpers as ph
from hermes_librarian.config import HermesLibrarianConfig
from hermes_librarian.provider import HermesLibrarianMemoryProvider
from hermes_librarian.provider_helpers import format_span_injection
from hermes_librarian.tokens import count_tokens, injection_token_cap

CAP = 1080
DENSE = "語彙検索の試験 " * 120  # about 1 token per character
PLAIN = "We rode Space Mountain twice and then had lunch near the castle. " * 12


def _spans(body: str, n: int = 12):
    return [{
        "id": str(i), "src": "conversation", "ref": f"conv_{i}", "turn_id": i,
        "content": f"{body} {i}", "score": 0.9 - i * 0.01, "speaker": "user",
        "session_id": "s1", "created_at": "2026-09-02T16:35:00+00:00",
    } for i in range(1, n + 1)]


def _render(spans, budget=CAP, **kw):
    kw.setdefault("full_span_cap", 4)
    kw.setdefault("pointer_cap", 15)
    kw.setdefault("pointer_token_budget", 300)
    return format_span_injection(spans, token_budget=budget, **kw)


def test_dense_text_used_to_overrun_the_budget():
    # The single pass is the old behavior; it must really overrun, or this file tests nothing.
    one_pass = ph._pack_span_injection(
        _spans(DENSE), token_budget=CAP, neighbor_body_chars=300, full_span_cap=4,
        pointer_cap=15, pointer_token_budget=300)
    assert count_tokens(one_pass) > CAP


def test_dense_block_fits_the_budget_with_tags_and_wrapper_counted():
    block = _render(_spans(DENSE))
    assert block.startswith("<memory>")
    assert 0 < count_tokens(block) <= CAP


def test_untiered_defaults_fit_too():
    block = _render(_spans(DENSE), full_span_cap=10**9, pointer_cap=0, pointer_token_budget=0)
    assert count_tokens(block) <= CAP


@pytest.mark.parametrize("budget", [200, 400, 700, 1080, 1200])
def test_every_budget_is_respected(budget):
    assert count_tokens(_render(_spans(DENSE), budget)) <= budget


def test_a_block_that_already_fits_is_untouched():
    spans = _spans(PLAIN)
    kw = dict(token_budget=CAP, neighbor_body_chars=300, full_span_cap=4, pointer_cap=15,
              pointer_token_budget=300)
    one_pass = ph._pack_span_injection(spans, **kw)
    assert count_tokens(one_pass) <= CAP
    assert format_span_injection(spans, **kw) == one_pass


def test_mixed_dense_and_plain_keeps_the_strongest_span():
    spans = _spans(PLAIN, 3) + _spans(DENSE, 9)[3:]
    block = _render(spans)
    assert count_tokens(block) <= CAP
    assert 'id="conv_1"' in block or 'id="1"' in block  # top-ranked span survives the re-pack


def test_impossible_budget_returns_empty_not_an_overrun():
    assert count_tokens(_render(_spans(DENSE), 5)) <= 5


def test_a_single_span_too_long_to_fit_is_shortened_not_dropped():
    # One dense span alone is ~1150 real tokens, over a 1080 cap.
    one = _spans(DENSE, 1)
    block = _render(one, full_span_cap=10**9, pointer_cap=0, pointer_token_budget=0)
    assert block and count_tokens(block) <= CAP
    assert "語彙検索の試験" in block


def test_empty_input_is_still_empty():
    assert _render([]) == ""


# ---- through prefetch, flags off -------------------------------------------

class _Store:
    def __init__(self, body):
        self.body = body

    async def vector_search(self, _literal, _k, *, agent_identity=None):
        return [{"id": str(i), "src": "conversation", "similarity": 0.9 - i * 0.01,
                 "content": f"{self.body} {i}", "embedding": "[1,0]", "session_id": "s1",
                 "ts": "2026-09-02T16:35:00+00:00"} for i in range(1, 9)]

    async def passports_for_conversations(self, _ids):
        return []


class _Embedder:
    async def embed_text(self, _t, *, as_query: bool = False):
        return [1.0, 0.0]


def _provider(body):
    p = HermesLibrarianMemoryProvider.__new__(HermesLibrarianMemoryProvider)
    p.store, p.pool, p.embedder = _Store(body), None, _Embedder()
    p.config = HermesLibrarianConfig(embed_dim=2, min_similarity=0.5)
    p._agent_identity = "agent-a"
    p._last_recall_count = 0
    p._recent_topics, p._recent_turns = [], []
    return p


@pytest.mark.parametrize("tiered", [True, False])
async def test_prefetch_with_default_flags_fits_the_cap_on_dense_text(tiered):
    p = _provider(DENSE)
    p.config.tiered_injection = tiered
    out = await p._aprefetch("Where did we go?")
    assert out
    assert count_tokens(out) <= injection_token_cap(p.config.max_tokens)


async def test_prefetch_on_plain_text_is_unchanged_by_the_guard():
    p = _provider(PLAIN)
    out = await p._aprefetch("Where did we go?")
    assert out and count_tokens(out) <= injection_token_cap(p.config.max_tokens)


def test_one_budget_mechanism_lives_in_the_renderer():
    # Sprint 5 added a provider-side re-pack for the flags-on path. The renderer now
    # measures the real token count itself, so that second mechanism is gone.
    import inspect

    from hermes_librarian import provider

    src = inspect.getsource(provider)
    assert "_fit_block_to_cap" not in src
    assert not hasattr(HermesLibrarianMemoryProvider, "_fit_block_to_cap")
