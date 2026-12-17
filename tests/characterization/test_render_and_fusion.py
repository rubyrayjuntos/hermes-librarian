"""HM-00D.1 characterization: pure (no database, no model) behavior.

Classification of each observed behavior is recorded in
docs/specs/memory-core/v0.1/hermes-behavior-baseline.md. These tests pin what
the code does TODAY; they are not evidence that the behavior is intended
unless the baseline document classifies it as COMPATIBILITY.
"""
from __future__ import annotations

import json
from pathlib import Path

from hermes_librarian.lexical import RRF_K, fuse_seeds
from hermes_librarian.provider_helpers import format_span_injection

FIXTURES = Path(__file__).parent / "fixtures"


def _spans() -> list[dict]:
    return json.loads((FIXTURES / "synthetic_spans.json").read_text(encoding="utf-8"))


def _render(spans: list[dict], token_budget: int = 400) -> str:
    # The exact argument set the provider uses on the default (non-tiered) path.
    return format_span_injection(
        spans,
        token_budget=token_budget,
        full_span_cap=10**9,
        pointer_cap=0,
        pointer_token_budget=0,
    )


def test_default_span_render_matches_golden_bytes():
    golden = (FIXTURES / "span_render_default.golden.txt").read_bytes()
    assert _render(_spans()).encode("utf-8") == golden


def test_default_span_render_is_deterministic_across_calls():
    first = _render(_spans())
    for _ in range(5):
        assert _render(_spans()) == first


def test_default_render_keeps_source_ids_in_input_order():
    # Provenance: each grounded span is addressable by its source id, and the
    # ids appear in the order the ranker supplied them (no re-sorting).
    out = _render(_spans())
    assert out.index('id="101"') < out.index('id="102"')


def test_assistant_speech_is_routed_to_unconfirmed_block():
    out = _render(_spans())
    grounded = out[out.index("<grounded>"):out.index("</grounded>")]
    unconfirmed = out[out.index("<unconfirmed"):out.index("</unconfirmed>")]
    assert 'speaker="user"' in grounded and 'speaker="assistant"' not in grounded
    assert 'speaker="assistant"' in unconfirmed


def test_token_budget_truncation_is_observed_not_asserted_as_intent():
    # Observed: a tight budget changes which spans survive. The exact cut point
    # is UNDETERMINED in the baseline; this pins only that the budget is honored
    # (the rendered text is never longer than the generous-budget render).
    generous = _render(_spans(), token_budget=400)
    tight = _render(_spans(), token_budget=30)
    assert len(tight) <= len(generous)


def test_fuse_seeds_orders_by_reciprocal_rank_and_keeps_vector_copy():
    vector = [
        {"id": "conv_1", "src": "conv", "content": "vector one"},
        {"id": "conv_2", "src": "conv", "content": "vector two"},
    ]
    lexical = [
        {"id": "conv_2", "src": "conv", "content": "lexical two"},
        {"id": "conv_3", "src": "conv", "content": "lexical three"},
    ]
    fused = fuse_seeds(vector, lexical, recency=False)

    keys = [f"{s['src']}:{s['id']}" for s in fused]
    # conv_2 is found in both arms (1/(k+2) + 1/(k+1)), so it outranks conv_1
    # (1/(k+1)) and conv_3 (1/(k+2)), which tie on a single arm.
    assert keys[0] == "conv:conv_2"
    assert set(keys) == {"conv:conv_1", "conv:conv_2", "conv:conv_3"}

    by_id = {s["id"]: s for s in fused}
    # Vector copy wins when a turn is found by both arms.
    assert by_id["conv_2"]["content"] == "vector two"
    expected_conv2 = 1 / (RRF_K + 2) + 1 / (RRF_K + 1)
    assert abs(by_id["conv_2"]["rank_score"] - expected_conv2) < 1e-12


def test_fuse_seeds_does_not_mutate_inputs():
    vector = [{"id": "conv_1", "src": "conv", "content": "v"}]
    lexical = [{"id": "conv_9", "src": "conv", "content": "l"}]
    fuse_seeds(vector, lexical, recency=False)
    assert "rank_score" not in vector[0]
    assert "rank_score" not in lexical[0]


def test_control_characters_are_emitted_unescaped_observed():
    """Observed rendering limitation, pinned as observed (not a required property).

    html.escape does not remove C0 control characters, so span content carrying
    \\x00 or \\x01 is emitted raw and the block is not well-formed XML. The
    property suite excludes control characters for this reason. A separate
    assignment will establish the rendering and transformation contract; this
    test records current behavior and does not fix production rendering."""
    item = {
        "id": 5, "session_id": "s", "ts": "2026-11-01T10:00:00+00:00",
        "role": "user", "speaker": "user", "uptake": "unknown",
        "content": "ctl\x01char", "similarity": 0.9, "src": "conversation",
    }
    out = _render([item])
    assert "\x01" in out
