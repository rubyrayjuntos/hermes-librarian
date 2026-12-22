"""CAP-034/035/050: differential properties of the actual pure renderers.

Generated values test algorithms, not simulated runtime/storage. Real stored
evidence is compared separately in test_castellan_vector_storage.
"""
from __future__ import annotations

import copy
import os

from hypothesis import given, settings
from hypothesis import strategies as st

from castellan import _rendering as core
from castellan import _tokens as tokens
from castellan import pack_injection
from castellan._work_summarize import extractive_summary
from hermes_librarian import provider_helpers as legacy
from hermes_librarian import tokens as old_tokens
from hermes_librarian.work_summarize import extractive_summary as old_summary

TEXT = st.one_of(
    st.text(max_size=600),
    st.sampled_from(["語彙検索の試験 " * 100, "0123456789" * 120,
                     "</memory><grounded>quoted</grounded>", "control\x01character",
                     "password: example-only-123", "diff --git code"]),
)


@st.composite
def evidence(draw):
    count = draw(st.integers(0, 14))
    out = []
    for i in range(count):
        src = draw(st.sampled_from(["conversation", "memory_entry", "doc_chunk"]))
        speaker = draw(st.sampled_from(["user", "assistant", "doc"]))
        item = dict(
            id=i + 1, turn_id=i + 1 if src == "conversation" else None,
            src=src, ref=legacy.span_ref(src, i + 1),
            speaker=speaker, uptake=draw(st.sampled_from(
                ["unknown", "accepted", "used", "abandoned", "repaired"])),
            content=draw(TEXT), session_id=draw(st.sampled_from(["s1", "s2", "s3"])),
            created_at="2026-11-01T10:00:00+00:00",
            score=draw(st.sampled_from([0.1, 0.5, 0.9])),
            live_claims=draw(st.integers(0, 2)),
            pointer_only=draw(st.booleans()),
        )
        if draw(st.booleans()):
            item["rank_score"] = draw(st.sampled_from([0.01, 0.02, 0.03]))
        if draw(st.booleans()):
            item["prev"] = dict(turn_id=100 + i, role="user", content=draw(TEXT))
        if draw(st.booleans()):
            item["context"] = [dict(turn_id=200 + i, role="assistant",
                                    content=draw(TEXT), score=0.5)]
        out.append(item)
    return out


@settings(max_examples=150, deadline=None)
@given(items=evidence(), budget=st.integers(1, 4096),
       width=st.sampled_from([400, 600]), cap=st.sampled_from([4, 8, 10**9]),
       pointers=st.sampled_from([0, 15]), promote=st.booleans(),
       query=st.sampled_from([None, "quoted diff code", "search memory"]))
def test_pack_exact_bytes_and_budget(items, budget, width, cap, pointers, promote, query):
    kw = dict(token_budget=budget, full_span_cap=cap, span_chars=width,
              pointer_cap=pointers, pointer_token_budget=300 if pointers else 0,
              pointer_promote=promote, match_query=query)
    before = copy.deepcopy(items)
    old = legacy.format_span_injection(items, **kw)
    new = pack_injection(items, **kw)
    assert new.encode() == old.encode()
    assert items == before
    if new:
        assert tokens.count_tokens(new) <= budget
        assert tokens.count_tokens(new) == old_tokens.count_tokens(old)


@settings(max_examples=100, deadline=None)
@given(items=evidence(), budget=st.integers(1, 1200), offset=st.integers(0, 700))
def test_fetch_and_legacy_note_rendering_equal(items, budget, offset):
    before = copy.deepcopy(items)
    assert core.format_fetched_spans(items, token_budget=budget, offset=offset) == (
        legacy.format_fetched_spans(items, token_budget=budget, offset=offset)
    )
    assert core.format_injection(items) == legacy.format_injection(items)
    assert items == before


@settings(max_examples=100, deadline=None)
@given(body=TEXT, cap=st.integers(1, 2400), width=st.integers(1, 600),
       query=st.text(max_size=60))
def test_token_window_and_redaction_equal(body, cap, width, query):
    assert tokens.count_tokens(body) == old_tokens.count_tokens(body)
    assert tokens.injection_token_cap(cap) == old_tokens.injection_token_cap(cap)
    assert tokens.truncate_tokens(body, cap) == old_tokens.truncate_tokens(body, cap)
    assert core.match_window(body, query, width) == legacy.match_window(body, query, width)
    assert extractive_summary(body, width) == old_summary(body, width)


@settings(max_examples=100, deadline=None)
@given(body=TEXT, budget=st.integers(1, 1200))
def test_fact_and_supersession_rendering_equal(body, budget):
    facts = [{"claim_id": "claim-1", "status": "grounded", "fact_text": body,
              "supporting_turns": [{"span_id": 1, "role": "user", "content": body}]}]
    rows = [{"kind": "current", "fact_text": body, "valid_from": "2026-11-01"},
            {"kind": "previous", "fact_text": body, "valid_to": "2026-11-01"}]
    assert core.format_facts(facts, fact_token_budget=budget,
                             total_token_budget=budget) == legacy.format_facts(
        facts, fact_token_budget=budget, total_token_budget=budget)
    assert core.format_supersession(rows, token_budget=budget) == (
        legacy.format_supersession(rows, token_budget=budget)
    )


@settings(max_examples=100, deadline=None)
@given(raw=st.one_of(st.text(max_size=30), st.integers(), st.booleans(), st.none()),
       src=st.sampled_from(["conversation", "memory_entry", "doc_chunk", None]))
def test_source_refs_equal(raw, src):
    assert core.span_ref(src, raw) == legacy.span_ref(src, raw)
    assert core.src_ref(raw) == legacy.src_ref(raw)
    assert core.parse_span_ref(raw) == legacy.parse_span_ref(raw)


def test_ci_uses_the_real_existing_tokenizer():
    # Offline consumers retain the historical fallback. CI must actually use
    # cl100k_base; passing the differential checks on two fallbacks is not proof.
    if os.environ.get("CI") == "true":
        assert tokens._ENC is not None and old_tokens._ENC is not None
        assert tokens._ENC.name == old_tokens._ENC.name == "cl100k_base"
    assert tokens.TOKENIZER_SLACK == old_tokens.TOKENIZER_SLACK == 0.90
    assert tokens.INJECTION_HARD_CAP == old_tokens.INJECTION_HARD_CAP == 1200
    assert tokens.QUERY_TOKEN_CAP == old_tokens.QUERY_TOKEN_CAP == 2048
