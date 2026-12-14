"""lme_adaptive_judged_summary.py (Sprint 7): counts only, no database, no text."""
from __future__ import annotations

import importlib.util
from pathlib import Path

PATH = Path(__file__).resolve().parents[1] / "docs/evals/longmemeval/500_run/scripts/lme_adaptive_judged_summary.py"


def _mod():
    spec = importlib.util.spec_from_file_location("judged_summary_under_test", PATH)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _j(q, t, ok):
    return {"question_id": q, "question_type": t, "label_correct": ok, "judge_model": "j"}


def test_flips_net_by_type_and_pointer_attribution():
    m = _mod()
    off = {"a": _j("a", "x", True), "b": _j("b", "x", False), "c": _j("c", "y", True), "d": _j("d", "y", True)}
    on = {"a": _j("a", "x", False), "b": _j("b", "x", True), "c": _j("c", "y", True), "d": _j("d", "y", True)}
    trace = {q: {"injected_sha256": q} for q in off}
    ex_on = {q: {"injected_sha256": q, "pointer_turn_ids": [1, 2], "injected_turn_ids": []} for q in off}
    ex_off = {q: {"pointer_turn_ids": [1], "injected_turn_ids": []} for q in off}
    ex_off["a"]["pointer_turn_ids"] = [1, 2]  # a: no new pointers
    r = m.summarize(["a", "b", "c", "d"], off, on, trace, ex_on, ex_off)
    assert (r["flag_off_correct"], r["flag_on_correct"], r["net_change"]) == (3, 3, 0)
    assert r["flips"] == {"off_wrong_on_right": 1, "off_right_on_wrong": 1}
    assert r["by_type"]["x"]["net"] == 0 and r["by_type"]["y"]["questions"] == 2
    assert r["injection_matches_free_exit_trace"] == 4
    assert r["right_to_wrong_flips_without_new_pointers"] == 1
    assert r["off_wrong_on_right_with_new_pointers"] == 1
    assert "hypothesis" not in str(r)


def test_questions_missing_either_judgment_are_not_counted():
    m = _mod()
    r = m.summarize(["a", "b"], {"a": _j("a", "x", True)}, {"a": _j("a", "x", True)}, {}, {}, {})
    assert r["questions"] == 1
