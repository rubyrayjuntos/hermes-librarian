"""G5 live-eval report: owner-free, session-id-free aggregates only.

No database needed: these cover the pure summarising code and the committed
report file (data-hygiene rule: no owner ids, raw text, embeddings or model answers).
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from scripts.eval_work_capture import build_report, over_split_summary

REPO = Path(__file__).resolve().parents[1]
REPORT = REPO / "docs" / "evals" / "g5_live_eval_report.json"


def test_over_split_summary_keeps_counts_not_session_ids():
    items = {"sess-a": 5, "sess-b": 25, "sess-c": 40}
    counts, share = over_split_summary(items, threshold=20)
    assert counts == [40, 25]
    assert share == round(65 / 70, 4)


def test_over_split_summary_empty():
    assert over_split_summary({}, threshold=20) == ([], 0.0)


def test_build_report_has_no_owner_or_session_ids():
    metrics = {"n_work_items_produced": 3, "over_split_session_item_counts": [30]}
    report = build_report(wiped={"work_item": 1}, finished=2, metrics=metrics)
    assert "owner" not in report
    assert report["n_work_items_produced"] == 3
    assert "dummy vector" in report["note_on_embeddings"]


def test_committed_report_is_owner_free_aggregates_only():
    report = json.loads(REPORT.read_text())
    assert "owner" not in report
    blob = json.dumps(report)
    # no session ids (timestamped or hashed), no embedding vectors, no long free text
    assert not re.search(r"\d{8}_\d{6}_[0-9a-f]+", blob)
    assert "local-" not in blob
    assert "embedding" not in {k.lower() for k in report}
    assert all(len(v) < 400 for v in report.values() if isinstance(v, str))
    assert isinstance(report["over_split_session_item_counts"], list)
    assert report["over_split_session_item_counts"] == sorted(
        report["over_split_session_item_counts"], reverse=True)
