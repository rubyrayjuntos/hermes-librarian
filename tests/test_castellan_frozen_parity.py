"""PR 7 frozen-fixture byte parity through the public API (#334, D4 #339).

The HM-00D.1 frozen fixtures (``tests/characterization/fixtures/``)
pin the legacy renderer's bytes. The characterization tests exercise
the legacy function directly; this module proves the *public core API*
surface (``castellan.packing.pack_injection``) reproduces those exact
bytes for the frozen fixture set, and matches the legacy renderer
argument-for-argument on both the characterization argument set and
the production argument set (8x400, token budget 1200).

#319 accepted exceptions do not apply here: they concern memory *tool
response fields* (``src``/``m``/``latency_ms``/``n_targets``), not
injection bytes. Injection bytes must be identical, no exceptions.
"""
from __future__ import annotations

import json
from pathlib import Path

from castellan.packing import pack_injection
from hermes_librarian.provider_helpers import format_span_injection

FIXTURES = Path(__file__).parent / "characterization" / "fixtures"


def _spans() -> list[dict]:
    return json.loads((FIXTURES / "synthetic_spans.json").read_text(encoding="utf-8"))


def _golden() -> bytes:
    return (FIXTURES / "span_render_default.golden.txt").read_bytes()


# The exact argument set the characterization golden was frozen with
# (provider default non-tiered path, token_budget=400).
CHARACTERIZATION_ARGS = dict(
    token_budget=400,
    full_span_cap=10**9,
    pointer_cap=0,
    pointer_token_budget=0,
)

# The production argument set: pack_injection's own defaults are the
# historical production defaults (8 full spans of 400 chars, 1200
# tokens, pointer cap 15 / 300). The legacy function's *signature*
# defaults (4x600) are not the production path; the provider passes
# 8x400 explicitly, so parity is asserted against those values.
PRODUCTION_ARGS = dict(
    token_budget=1200,
    full_span_cap=8,
    span_chars=400,
    pointer_cap=15,
    pointer_token_budget=300,
    pointer_promote=False,
    neighbor_body_chars=300,
)


def test_public_pack_matches_frozen_golden_bytes():
    rendered = pack_injection(_spans(), **CHARACTERIZATION_ARGS)
    assert rendered.encode("utf-8") == _golden()


def test_public_pack_matches_legacy_on_characterization_args():
    spans = _spans()
    assert pack_injection(spans, **CHARACTERIZATION_ARGS) == format_span_injection(
        spans, **CHARACTERIZATION_ARGS)


def test_public_pack_matches_legacy_on_production_args():
    spans = _spans()
    assert pack_injection(spans) == format_span_injection(spans, **PRODUCTION_ARGS)
    assert pack_injection(spans, **PRODUCTION_ARGS) == format_span_injection(
        spans, **PRODUCTION_ARGS)


def test_public_pack_is_deterministic_across_calls():
    first = pack_injection(_spans(), **CHARACTERIZATION_ARGS)
    for _ in range(5):
        assert pack_injection(_spans(), **CHARACTERIZATION_ARGS) == first


def test_public_pack_keeps_source_ids_in_input_order():
    out = pack_injection(_spans(), **CHARACTERIZATION_ARGS)
    assert out.index('id="101"') < out.index('id="102"')
