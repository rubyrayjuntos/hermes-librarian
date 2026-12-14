"""Sprint 8: failure-analysis classification and summary (no database)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "docs/evals/longmemeval/500_run/scripts"))

import lme_failure_analysis as fa  # noqa: E402


def _probe(*sessions):
    return {"gold_sessions": list(sessions)}


def test_correct_answers_get_no_bucket():
    assert fa.classify({"injected_chars": 10}, None, True, True) is None


def test_empty_injection_comes_first():
    assert fa.classify({"injected_chars": 0}, None, False, True) == "empty_injection"
    assert fa.classify({"injected_chars": 0}, {"top12_at_or_above_floor": 0}, False, False) == "empty_injection_nothing_above_floor"
    assert fa.classify({"injected_chars": 0}, {"top12_at_or_above_floor": 2}, False, False) == "empty_injection"


def test_judge_disagreement_when_the_mini_judge_says_correct():
    assert fa.classify({"injected_chars": 5, "evidence_session_recall": 0.5}, None, False, True) == "judge_disagreement"


def test_retrieval_bucket_names_the_worst_missing_session():
    tr = {"injected_chars": 5, "evidence_session_recall": 0.0}
    below = {"rank": 3, "sim": 0.51, "embedded_turns": 4, "in_spans": False, "in_pointers": False}
    deep = {"rank": 90, "sim": 0.3, "embedded_turns": 4, "in_spans": False, "in_pointers": False}
    found = {"rank": 1, "sim": 0.7, "embedded_turns": 4, "in_spans": True, "in_pointers": False}
    assert fa.classify(tr, _probe(below, found), False, False) == "gold_session_top12_below_floor"
    assert fa.classify(tr, _probe(below, deep), False, False) == "gold_session_rank_gt_48"


def test_session_reasons():
    assert fa.session_reason({"rank": 5, "sim": 0.6, "embedded_turns": 1}) == "gold_session_top12_packed_out"
    assert fa.session_reason({"rank": 20, "sim": 0.6, "embedded_turns": 1}) == "gold_session_rank_13_48"
    assert fa.session_reason({"rank": 2, "sim": 0.6, "embedded_turns": 1, "in_pointers": True}) == "gold_session_pointer_only"
    assert fa.session_reason({"rank": None, "sim": None, "embedded_turns": 0}) == "gold_session_not_embedded"


def test_turn_missing_and_reader_buckets():
    assert fa.classify({"injected_chars": 5, "evidence_session_recall": 1.0, "evidence_turn_recall": 0.5},
                       None, False, False) == "gold_session_present_gold_turn_missing"
    assert fa.classify({"injected_chars": 5, "evidence_session_recall": 1.0, "evidence_turn_recall": 1.0},
                       None, False, False) == "evidence_injected_answered_wrong"
    assert fa.classify({"injected_chars": 5, "evidence_session_recall": 1.0, "evidence_turn_recall": None},
                       None, False, False) == "evidence_injected_answered_wrong"


def test_oracle_complete_needs_every_gold_session_within_k_and_floor():
    p = _probe({"rank": 3, "sim": 0.6}, {"rank": 30, "sim": 0.5})
    assert not fa.oracle_complete(p, 12, 0.0)
    assert fa.oracle_complete(p, 48, 0.5)
    assert not fa.oracle_complete(p, 48, 0.55)
    assert not fa.oracle_complete({"gold_sessions": []}, 48, 0.0)


def test_summary_counts_buckets_and_carries_no_text():
    traces = {"a": {"injected_chars": 5, "evidence_session_recall": 1.0, "evidence_turn_recall": 1.0, "injected_sha256": "x"},
              "b": {"injected_chars": 0, "evidence_session_recall": 0.0, "injected_sha256": "y"},
              "c": {"injected_chars": 5, "evidence_session_recall": 1.0, "evidence_turn_recall": 1.0, "injected_sha256": "z"}}
    head = {"a": {"label_correct": False, "question_type": "multi-session"},
            "b": {"label_correct": False, "question_type": "temporal-reasoning"},
            "c": {"label_correct": True, "question_type": "multi-session"}}
    mini = {q: {"label_correct": v["label_correct"]} for q, v in head.items()}
    out = fa.summarize_rows(traces, {"a": {"injected_sha256": "x", "gold_sessions": [{"rank": 1, "sim": 0.9}]}}, head, mini)
    assert out["wrong_headline"] == 2
    assert out["buckets"]["empty_injection"]["count"] == 1
    assert out["buckets"]["evidence_injected_answered_wrong"]["by_reader_subtype"] == {"multi-session aggregation": 1}
    assert out["probe_prefetch_identical_to_baseline"] == 1
    assert out["p_correct_given_all_gold_sessions_injected_by_type"]["multi-session"] == 0.5
    text = json.dumps(out)
    for banned in ("hypothesis", "question\"", "content", "answer\""):
        assert banned not in text
