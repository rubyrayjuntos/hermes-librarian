"""Route agreement scorer (Sprint 6 exit row 1): router route vs a frozen label file."""
from __future__ import annotations

import json

import pytest
from scripts.route_agreement import agreement, normalize_route, score_files

ROUTES = ("count", "sum", "date_diff", "latest", "lookup")


def test_normalize_folds_sum_kinds():
    assert normalize_route("sum_money") == "sum"
    assert normalize_route("sum_duration") == "sum"
    assert normalize_route("lookup") == "lookup"
    with pytest.raises(ValueError):
        normalize_route("banana")


def test_agreement_counts_confusion_precision_and_recall():
    router = {"a": "count", "b": "lookup", "c": "lookup", "d": "latest"}
    labels = {"a": "count", "b": "count", "c": "lookup", "d": "lookup"}
    out = agreement(router, labels)
    assert out["questions"] == 4
    assert out["agree"] == 2
    assert out["agreement"] == 0.5
    assert out["confusion"]["count"]["count"] == 1  # confusion[label][router]
    assert out["confusion"]["count"]["lookup"] == 1
    assert out["confusion"]["lookup"]["latest"] == 1
    assert out["per_route"]["count"] == {"labeled": 2, "routed": 1, "agree": 1, "precision": 1.0, "recall": 0.5}
    assert out["per_route"]["latest"]["precision"] == 0.0
    assert out["per_route"]["sum"] == {"labeled": 0, "routed": 0, "agree": 0, "precision": None, "recall": None}
    assert [d["question_id"] for d in out["disagreements"]] == ["b", "d"]
    assert out["disagreements"][0] == {"question_id": "b", "router": "lookup", "label": "count"}


def test_agreement_requires_the_same_question_set():
    with pytest.raises(ValueError):
        agreement({"a": "count"}, {"a": "count", "b": "lookup"})


def test_score_files_reads_the_frozen_label_file_and_records_its_rubric(tmp_path):
    labels = {"rubric_version": "r1", "labels": [{"question_id": "q1", "route": "count"},
                                                  {"question_id": "q2", "route": "lookup"}]}
    lp = tmp_path / "labels.json"
    lp.write_text(json.dumps(labels))
    dp = tmp_path / "ds.json"
    dp.write_text(json.dumps([{"question_id": "q1", "question": "How many times did I bake cookies?"},
                              {"question_id": "q2", "question": "What degree did I graduate with?"}]))
    out = score_files(lp, dp)
    assert out["rubric_version"] == "r1"
    assert out["agree"] == 2
    assert "question" not in json.dumps(out["disagreements"])  # ids and routes only
