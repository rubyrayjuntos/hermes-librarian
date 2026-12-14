"""Recall-first packing exit runner (no database)."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "docs/evals/longmemeval/500_run/scripts"))

import lme_recall_first_exit as rf  # noqa: E402


def test_phases_run_on_the_served_defaults():
    for p in rf.PHASES:
        c = rf.phase_config(p)
        assert (c["vector_k"], c["min_similarity"], c["retrieval_mode"]) == (12, 0.58, "vector")
        for key in ("lexical_arm", "recency_rrf", "quantity_aggregate", "adaptive_k", "question_routing", "hybrid_excerpts"):
            assert c[key] is False


def _e(full, down=0, p95=0.1, over=0, foreign=0):
    return {"completeness": {"gold_sessions_all_in_spans": full}, "prefetch_latency_s": {"p95": p95},
            "over_cap": over, "foreign_owner_turns": foreign, "turn_recall_spans_down_vs_off": down}


def test_select_best_ties_prefer_score_packing_then_tier_then_floor():
    assert rf.select_best({"a_score": _e(381), "b_tier": _e(381), "c_floor45": _e(381)})["selected"] == "a_score"
    assert rf.select_best({"a_score": _e(380), "b_tier": _e(381), "c_floor45": _e(381)})["selected"] == "b_tier"


def test_select_best_excludes_recall_regressions_cap_owner_and_latency():
    v = {"a_score": _e(400, down=1), "b_tier": _e(399, over=1), "c_floor45": _e(381)}
    assert rf.select_best(v)["selected"] == "c_floor45"
    v = {"a_score": _e(400, p95=0.31), "b_tier": _e(399, foreign=2)}
    assert rf.select_best(v)["selected"] is None


def _span(i, score):
    return {"id": str(i), "score": score}


def _fake(spans, **_kw):
    # two full-span slots by score order of the input; the rest are pointers
    full = [s for s in spans if not s.get("pointer_only")][:2]
    rest = [s for s in spans if s not in full]
    return "".join(f'<span id="{s["id"]}">' for s in full) + "".join(f'<pointer id="{s["id"]}">' for s in rest)


def test_tier_keeps_the_score_block_when_no_above_floor_span_is_displaced():
    render = rf.tiered(_fake)
    block = render([_span(1, 0.9), _span(2, 0.4)])
    assert rf.full_span_ids(block) == {"1", "2"}


def test_tier_demotes_below_floor_hits_to_pointers_when_they_would_displace():
    def bins(spans, **kw):  # a packer that puts the below-floor hit first (like a grounded bin)
        return _fake(sorted(spans, key=lambda s: s["score"] >= 0.58), **kw)
    render = rf.tiered(bins)
    block = render([_span(1, 0.9), _span(2, 0.8), _span(3, 0.4)])
    assert rf.full_span_ids(block) == {"1", "2"}
    assert '<pointer id="3">' in block


def test_full_span_ids_skip_neighbors():
    assert rf.full_span_ids('<span id="1" a="b"><span id="2" neighbor="true">') == {"1"}


def test_wrong_answer_completeness_counts_union_and_buckets():
    rows = {"q1": {"evidence_session_recall": 1.0, "evidence_session_recall_with_pointers": 1.0},
            "q2": {"evidence_session_recall": 0.5, "evidence_session_recall_with_pointers": 1.0}}
    fa = {"result": {"buckets": {"x": {"question_ids": ["q1", "q2"]}, "y": {"question_ids": ["q3"]}}}}
    out = rf.wrong_answer_completeness(rows, fa)
    assert (out["questions"], out["traced"], out["all_gold_in_spans"], out["all_gold_in_spans_or_pointers"]) == (3, 2, 1, 2)
    assert out["by_bucket"]["y"] == {"questions": 1, "traced": 0, "all_gold_in_spans": 0, "all_gold_in_spans_or_pointers": 0}


def test_completeness_moves_counts_gains_and_losses_against_old_main():
    old = {"q1": {"evidence_session_recall": 1.0, "evidence_session_recall_with_pointers": 1.0},
           "q2": {"evidence_session_recall": 0.5, "evidence_session_recall_with_pointers": 0.5}}
    new = {"q1": {"evidence_session_recall": 0.5, "evidence_session_recall_with_pointers": 1.0},
           "q2": {"evidence_session_recall": 1.0, "evidence_session_recall_with_pointers": 1.0}}
    m = rf.completeness_moves(new, old)
    assert (m["all_gold_in_spans_gained_vs_off"], m["all_gold_in_spans_lost_vs_off"]) == (1, 1)
    assert (m["all_gold_in_spans_or_pointers_gained_vs_off"], m["all_gold_in_spans_or_pointers_lost_vs_off"]) == (1, 0)
