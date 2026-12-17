"""Hypothesis properties for the HM-00E.1a offline harness (#235). Database-independent.

Generated inputs check invariants across many seeds and sizes. Deterministic witnesses
live in tests/evals/test_custody_harness.py. Generator reach is not correctness.
"""

from __future__ import annotations

import copy
import sys
from decimal import Decimal
from pathlib import Path

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

HARNESS = Path(__file__).resolve().parents[2] / "docs" / "evals" / "custody" / "harness"
sys.path.insert(0, str(HARNESS))

from custody_harness import budget  # noqa: E402
from custody_harness.checker import FAIL, PASS, evaluate  # noqa: E402
from custody_harness.fixtures import clean_log  # noqa: E402
from custody_harness.generator import BYTE_LANES, generate_writes  # noqa: E402

_SETTINGS = settings(
    max_examples=120,
    deadline=None,
    derandomize=True,
    database=None,
    suppress_health_check=[HealthCheck.too_slow],
)

_seeds = st.text(
    alphabet=st.characters(min_codepoint=48, max_codepoint=122), min_size=1, max_size=32
)
_even_counts = st.integers(min_value=2, max_value=12).map(lambda n: n * 2)


@_SETTINGS
@given(seed=_seeds, index=st.integers(min_value=0, max_value=200), lane=st.sampled_from(BYTE_LANES))
def test_generated_text_has_exact_declared_utf8_length(seed, index, lane):
    from custody_harness.generator import build_text

    assert len(build_text(seed, index, lane).encode("utf-8")) == lane


@_SETTINGS
@given(seed=_seeds, writes=_even_counts)
def test_generated_workload_is_unique_and_balanced(seed, writes):
    generated = generate_writes(seed, writes)
    assert len({w["key"] for w in generated}) == writes
    assert len({w["text"] for w in generated}) == writes
    assert sum(w["lane_bytes"] == 256 for w in generated) == writes // 2


@_SETTINGS
@given(seed=_seeds, writes=_even_counts, victim=st.integers(min_value=0, max_value=10))
def test_checker_catches_any_single_lost_acknowledged_write(seed, writes, victim):
    generated = generate_writes(seed, writes)
    victim = victim % writes
    log = clean_log(generated)
    log["canonical"] = [c for c in log["canonical"] if c["ref"] != f"c{victim}"]
    result = evaluate(log)
    assert result["verdict"] == FAIL
    failing = {c["name"] for c in result["checks"] if c["status"] == FAIL}
    assert "lost_acknowledged_write" in failing


@_SETTINGS
@given(seed=_seeds, writes=_even_counts, victim=st.integers(min_value=0, max_value=10))
def test_checker_catches_any_duplicate_canonical_row(seed, writes, victim):
    generated = generate_writes(seed, writes)
    victim = victim % writes
    log = clean_log(generated)
    original = next(c for c in log["canonical"] if c["ref"] == f"c{victim}")
    log["canonical"].append({**copy.deepcopy(original), "ref": f"dup{victim}"})
    result = evaluate(log)
    assert result["verdict"] == FAIL
    failing = {c["name"] for c in result["checks"] if c["status"] == FAIL}
    assert "duplicate_canonical" in failing


@_SETTINGS
@given(seed=_seeds, writes=_even_counts)
def test_clean_generated_log_always_passes(seed, writes):
    assert evaluate(clean_log(generate_writes(seed, writes)))["verdict"] == PASS


@_SETTINGS
@given(seed=_seeds, writes=_even_counts)
def test_unrecorded_operations_never_pass(seed, writes):
    log = clean_log(generate_writes(seed, writes))
    log["recorded_ops"] = log["expected_ops"] - 1
    assert evaluate(log)["verdict"] == FAIL


_latency = st.decimals(min_value=Decimal("0"), max_value=Decimal("20"), places=3, allow_nan=False)


@_SETTINGS
@given(added=_latency, conc=st.sampled_from([1, 8]))
def test_p95_tolerance_passes_exactly_when_within_limit(added, conc):
    limit = budget.P95_ADDED_LIMIT_MS[conc]
    assert (budget.p95_added_latency(conc, added) == PASS) == (added <= limit)


@_SETTINGS
@given(
    values=st.lists(st.integers(min_value=0, max_value=10_000), min_size=1, max_size=50),
    p=st.integers(min_value=1, max_value=100),
)
def test_nearest_rank_is_a_member_and_monotone_in_percentile(values, p):
    decimals = [Decimal(v) for v in values]
    chosen = budget.nearest_rank(decimals, p)
    assert chosen in decimals
    if p < 100:
        assert budget.nearest_rank(decimals, p) <= budget.nearest_rank(decimals, p + 1)
