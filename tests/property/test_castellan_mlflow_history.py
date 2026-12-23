"""Unit tests for scripts/castellan_mlflow_history.py (no server needed)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "castellan_mlflow_history.py"


@pytest.fixture(scope="module")
def hist():
    spec = importlib.util.spec_from_file_location("castellan_mlflow_history", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_projected_metrics_are_relabelled_as_projections(hist):
    assert hist.relabel_metric("projected_sonnet_accuracy") == "projection_not_measured_sonnet_accuracy"
    assert hist.relabel_metric("projected_gpt4o_accuracy") == "projection_not_measured_gpt4o_accuracy"
    assert hist.relabel_metric("mean_recall_at_8") == "mean_recall_at_8"


def test_latency_definitions_match_paired_evidence(hist):
    values = [float(i) for i in range(1, 501)]
    assert hist.latency_p50(values) == 250.5
    assert hist.latency_p95(values) == 476.0


def _record(qid, recall, latency, match=True, valid=True):
    arm = {
        "sha256": "a" * 64,
        "ordered_ids": [1, 2],
        "status": "ok",
        "route": None,
        "recall_count": 2,
        "recall_src": ["1", "2"],
        "latency_ms": latency,
        "metrics": {"recall_at_k": recall, "ndcg_at_k": 0.5, "mrr": 1.0, "window_hit": "not_measured"},
        "all_refs_owner_resolved": True,
    }
    return {
        "question_id": qid,
        "question_type": "multi-session",
        "legacy": dict(arm),
        "core": dict(arm),
        "match": {"sha256": match},
        "valid": valid,
    }


def test_summary_excludes_not_measured_rows_and_reports_denominator(hist):
    records = [_record("q1", 1.0, 10.0), _record("q2", "not_measured", 20.0), _record("q3", 0.0, 30.0)]
    s = hist.summarize_arm(records, "legacy")
    assert s["mean_recall_at_8"] == 0.5
    assert s["recall_at_8_measurable_n"] == 2
    assert s["questions"] == 3
    assert "window_hit_rate" not in s


def test_paired_counts_require_valid_and_every_match(hist):
    records = [_record("q1", 1.0, 1.0), _record("q2", 1.0, 1.0, match=False),
               _record("q3", 1.0, 1.0, valid=False)]
    assert hist.paired_counts(records) == (1, 3)


def test_per_question_rows_hold_ids_hashes_and_scores_only(hist):
    rows = hist.per_question_rows([_record("q1", 1.0, 1.0)], ("legacy", "core"))
    assert rows[0]["question_id"] == "q1"
    assert rows[0]["legacy_sha256"] == "a" * 64
    assert rows[0]["core_recall_at_k"] == 1.0
    assert rows[0]["exact_match"] is True
    assert "recall_src" not in " ".join(rows[0])


def test_refuses_tokyo_eye_port_as_target(hist):
    with pytest.raises(SystemExit):
        hist.main(["--target-uri", "http://127.0.0.1:5000", "--dry-run"])
