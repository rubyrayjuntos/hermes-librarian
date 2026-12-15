"""Phase 0 publishing: per-question LongMemEval file (no database, no model calls)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "docs/evals/longmemeval/500_run/scripts"))
sys.path.insert(0, str(ROOT))

import lme_publish_results as pub  # noqa: E402
from scripts.eval_sweep_arms import BASELINE_ARM, build_arm_summary  # noqa: E402

SECRET = "PRIVATE-TEXT-MARKER"

qids = st.from_regex(r"[a-z0-9]{6,10}(_abs)?", fullmatch=True)
nums = st.floats(min_value=0, max_value=10_000, allow_nan=False, allow_infinity=False)
recall = st.sampled_from([0.0, 0.25, 0.5, 0.75, 1.0])


@st.composite
def runs(draw):
    """A complete run: every trace row is judged, except failed answers, which may be either."""
    ids = draw(st.lists(qids, min_size=1, max_size=40, unique=True))
    traces, judged = [], []
    for qid in ids:
        failed = draw(st.booleans()) and draw(st.booleans())
        qtype = draw(st.sampled_from(pub.QUESTION_TYPES))
        trace = {
            "question_id": qid, "question_type": qtype,
            "hypothesis": f"{SECRET} answer {draw(st.text(max_size=20))}",
            "injected_text": f"{SECRET} haystack",
            "content": SECRET,
            "prompt_tokens": draw(st.integers(0, 5000)),
            "completion_tokens": draw(st.integers(0, 500)),
            "cost_usd": draw(nums),
            "lookup_latency_s": draw(nums),
            "injected_tokens_est": draw(nums),
            "injected_sha256": "a" * 64,
            "evidence_session_recall": draw(recall),
            "evidence_turn_recall": draw(recall),
            "spans_injected": draw(st.integers(0, 12)),
            "sessions_injected": draw(st.integers(0, 6)),
            "answer_failed": failed,
        }
        traces.append(trace)
        if failed and draw(st.booleans()):
            continue  # failed and never judged: still scored, as wrong
        judged.append({
            "question_id": qid, "question_type": qtype, "judge_model": "openai/gpt-4o-2024-08-06",
            "judge_verdict_raw": f"{SECRET} yes", "question": SECRET, "answer": SECRET,
            "label_correct": draw(st.booleans()), "answer_failed": failed,
            "prompt_tokens": draw(st.integers(0, 900)), "completion_tokens": 1, "cost_usd": draw(nums),
        })
    return traces, judged


@settings(max_examples=150, suppress_health_check=[HealthCheck.too_slow])
@given(runs())
def test_published_rows_carry_no_text(run):
    traces, judged = run
    rows = pub.join_rows(judged, traces)
    doc = pub.build_document(rows, {"run_id": "t"})
    assert SECRET not in json.dumps(doc)
    for row in rows:
        assert tuple(row) == pub.ROW_KEYS
        assert pub.validate_row(row) == []


@settings(max_examples=150, suppress_health_check=[HealthCheck.too_slow])
@given(runs())
def test_summary_recomputes_from_rows(run):
    traces, judged = run
    rows = pub.join_rows(judged, traces)
    s = pub.summarize(rows)
    assert s["questions"] == len(traces)
    assert s["correct"] == sum(r["correct"] for r in rows)
    assert sum(v["n"] for v in s["by_question_type"].values()) == s["questions"]
    assert sum(v["correct"] for v in s["by_question_type"].values()) == s["correct"]
    assert all(not r["correct"] for r in rows if r["answer_failed"])
    lo, hi = s["accuracy_ci95_bootstrap"]
    assert 0.0 <= lo <= hi <= 1.0
    # Round trip through JSON is what check compares.
    doc = json.loads(json.dumps(pub.build_document(rows, {})))
    assert json.loads(json.dumps(pub.summarize(doc["questions"]))) == doc["summary"]


@settings(max_examples=150, suppress_health_check=[HealthCheck.too_slow])
@given(runs())
def test_matches_the_harness_summary(run):
    """The per-question file reproduces eval_sweep_arms.build_arm_summary on the same run."""
    traces, judged = run
    arm = build_arm_summary("baseline", BASELINE_ARM, traces, judged, full_span_cap=4, pointer_cap=15)
    s = pub.summarize(pub.join_rows(judged, traces))
    assert pub.compare_with_arm(s, arm) == []


def test_bootstrap_is_deterministic_and_brackets_the_mean():
    outcomes = [True] * 331 + [False] * 169
    a = pub.bootstrap_ci(outcomes)
    assert a == pub.bootstrap_ci(outcomes)
    assert a[0] < 0.662 < a[1]
    assert 0.06 < a[1] - a[0] < 0.10  # about +-4 points at n=500


def test_free_text_and_unknown_keys_are_refused():
    row = pub.build_row({"question_id": "q1", "question_type": "multi-session", "label_correct": True,
                         "judge_model": "x y z with spaces"}, None)
    assert row["judge_model"] is None
    row["judge_model"] = "some free text answer"
    row["extra"] = 1
    problems = pub.validate_row(row)
    assert any("free text" in p for p in problems)
    assert any("allow-list" in p for p in problems)


def test_bad_question_ids_are_refused():
    import pytest

    with pytest.raises(ValueError):
        pub.build_row({"question_id": "has spaces and text", "question_type": "multi-session"}, None)


def test_check_round_trip(tmp_path):
    traces = [{"question_id": "q1", "evidence_session_recall": 1.0, "cost_usd": 0.1,
               "prompt_tokens": 1, "completion_tokens": 1, "lookup_latency_s": 0.1}]
    judged = [{"question_id": "q1", "question_type": "single-session-user", "label_correct": True,
               "cost_usd": 0.01, "judge_model": "openai/gpt-4o-2024-08-06"}]
    path = tmp_path / "r.json"
    path.write_text(json.dumps(pub.build_document(pub.join_rows(judged, traces), {"run_id": "r"})))
    assert pub.main(["check", str(path)]) == 0
    doc = json.loads(path.read_text())
    doc["questions"][0]["correct"] = False
    path.write_text(json.dumps(doc))
    assert pub.main(["check", str(path)]) == 1
