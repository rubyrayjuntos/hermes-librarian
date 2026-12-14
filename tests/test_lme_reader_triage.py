"""Sprint 8b reader triage (trace-only, no model calls, no database)."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "docs/evals/longmemeval/500_run/scripts"))

import lme_reader_triage as rt  # noqa: E402


def test_answer_location_exact_and_token_overlap():
    body = "x" * 700 + " the answer is Blue Heron Lodge."
    loc = rt.answer_location("Blue Heron Lodge", body)
    assert loc["exact_offset"] == body.index("Blue")
    assert loc["in_window"] is False and loc["in_full"] is True
    short = "We stayed at the Blue Heron Lodge last year."
    assert rt.answer_location("Blue Heron Lodge", short)["in_window"] is True
    fuzzy = "y" * 650 + " heron lodge near the blue lake"
    f = rt.answer_location("the Blue Heron Lodge", fuzzy)
    assert f["exact_offset"] is None and f["in_window"] is False and f["in_full"] is True
    assert rt.answer_location("Kyoto", "nothing here")["in_full"] is False


def _gt(in_spans=True, in_pointers=False):
    return {"found": True, "in_spans": in_spans, "in_pointers": in_pointers}


def test_priority_pointer_then_truncation_then_unconfirmed_then_type():
    g = [{"role": "assistant", "loc": {"in_window": True, "in_full": True}}]
    assert rt.classify("single-session-assistant", [_gt(False, True)], g) == "gold_turn_pointer_only"
    gt = [{"role": "assistant", "loc": {"in_window": False, "in_full": True}}]
    assert rt.classify("single-session-assistant", [_gt()], gt) == "answer_past_600_char_span_window"
    assert rt.classify("single-session-assistant", [_gt()], g) == "assistant_evidence_in_unconfirmed_bin"
    u = [{"role": "user", "loc": {"in_window": True, "in_full": True}}]
    assert rt.classify("knowledge-update", [_gt()], u) == "update_reasoning_latest_value"
    assert rt.classify("temporal-reasoning", [_gt()], u) == "temporal_reasoning"
    assert rt.classify("multi-session", [_gt()], u) == "multi_hop_aggregation"
    assert rt.classify("single-session-preference", [_gt()], u) == "preference_application"
    assert rt.classify("single-session-user", [_gt()], u) == "evidence_visible_cause_not_determinable"
    nf = [{"role": "user", "loc": {"in_window": False, "in_full": False}}]
    assert rt.classify("single-session-user", [_gt()], nf) == "answer_not_literal_in_gold_turn"


def test_summary_names_the_top_cause_and_counts():
    rows = [{"question_id": "a", "category": "x", "question_type": "t"},
            {"question_id": "b", "category": "x", "question_type": "t"},
            {"question_id": "c", "category": "y", "question_type": "u"}]
    s = rt.summarize(rows)
    assert s["top_cause"] == "x" and s["counts"] == {"x": 2, "y": 1} and s["questions"] == 3
    assert s["by_type"]["t"] == {"x": 2}
