import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bot" / "lib"))

from retrieval_metrics import NOT_MEASURED, score_retrieval, summarize_scores  # noqa: E402


def _question(answer="violet"):
    return {
        "answer": answer,
        "haystack_session_ids": ["session-a", "session-b"],
        "haystack_sessions": [
            [{"content": "The code word is violet.", "has_answer": True}],
            [{"content": "This is irrelevant.", "has_answer": False}],
        ],
    }


def _rows():
    return [
        {
            "id": 1,
            "agent_identity": "owner",
            "session_id": "owner:session-a",
            "content": "The code word is violet.",
        },
        {
            "id": 2,
            "agent_identity": "owner",
            "session_id": "owner:session-b",
            "content": "This is irrelevant.",
        },
    ]


def test_scores_rank_and_answer_window_without_a_model_call():
    score = score_retrieval(
        _question(),
        '<span id="2">This is irrelevant.</span><span id="1">The code word is violet.</span>',
        _rows(),
        "owner",
    )
    assert score["recall_at_k"] == 1.0
    assert score["mrr"] == 0.5
    assert score["ndcg_at_k"] == pytest.approx(1 / 1.584962500721156)
    assert score["window_hit"] is True


def test_window_hit_detects_answer_truncation_and_unknown_answers_are_not_measured():
    truncated = score_retrieval(
        _question(), '<span id="1">The code word is...</span>', _rows(), "owner"
    )
    assert truncated["recall_at_k"] == 1.0
    assert truncated["window_hit"] is False

    unavailable = score_retrieval(
        _question(answer=None), '<span id="1">The code word is violet.</span>', _rows(), "owner"
    )
    assert unavailable["window_hit"] == NOT_MEASURED


def test_summary_excludes_not_measured_rows_from_metric_denominators():
    summary = summarize_scores([
        {"recall_at_k": 1.0, "ndcg_at_k": 1.0, "mrr": 1.0, "window_hit": True},
        {
            "recall_at_k": NOT_MEASURED,
            "ndcg_at_k": NOT_MEASURED,
            "mrr": 0.0,
            "window_hit": NOT_MEASURED,
        },
    ])
    assert summary["mean_recall_at_k"] == 1.0
    assert summary["mean_mrr"] == 0.5
    assert summary["window_hit_rate"] == 1.0
    assert summary["window_hit_measurable_questions"] == 1
