"""lme_adaptive_exit.py summary helpers (Sprint 7). No database, no dataset text."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "docs/evals/longmemeval/500_run/scripts"


def _load(monkeypatch, tmp_path):
    monkeypatch.setenv("LME_ARTIFACT_DIR", str(tmp_path / "artifacts"))
    data = tmp_path / "longmemeval_s_cleaned.json"
    data.write_text(json.dumps([]))
    monkeypatch.setenv("LME_DATASET_PATH", str(data))
    sys.modules.pop("lme_paths", None)
    monkeypatch.syspath_prepend(str(SCRIPTS))
    spec = importlib.util.spec_from_file_location("lme_adaptive_exit_under_test", SCRIPTS / "lme_adaptive_exit.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _row(qid, sha, recall, *, precall=None, spans=(1,), ptrs=(), tokens=100, cap=1080, depth=None, tail=None):
    return {"question_id": qid, "question_type": "multi-session", "injected_sha256": sha,
            "injected_chars": 10, "injected_tokens": tokens, "token_cap": cap,
            "injected_turn_ids": list(spans), "pointer_turn_ids": list(ptrs), "foreign_owner_turns": 0,
            "evidence_session_recall": 1.0 if recall == 1.0 else 0.0, "evidence_turn_recall": recall,
            "evidence_session_recall_with_pointers": 1.0 if (precall or recall) == 1.0 else 0.0,
            "evidence_turn_recall_with_pointers": recall if precall is None else precall,
            "adaptive_depth": depth, "adaptive_tail": tail, "prefetch_latency_s": 0.1}


def test_phase_configs(monkeypatch, tmp_path):
    m = _load(monkeypatch, tmp_path)
    assert m.PHASES == ("off", "adaptive_gap", "adaptive_sessions", "k48_floor_off")
    for phase in m.PHASES:
        cfg = m.phase_config(phase)
        assert cfg["quantity_aggregate"] is False and cfg["retrieval_mode"] == "vector"
    assert m.phase_config("off")["adaptive_k"] is False
    assert m.phase_config("adaptive_gap")["adaptive_k_rule"] == "gap"
    assert m.phase_config("adaptive_sessions")["adaptive_k_rule"] == "sessions"
    diag = m.phase_config("k48_floor_off")
    assert (diag["adaptive_k"], diag["vector_k"], diag["min_similarity"]) == (False, 48, 0.0)
    assert m.phase_config("adaptive_gap")["min_similarity"] == 0.58


def test_summary_counts_pointer_coverage_and_changes(monkeypatch, tmp_path):
    m = _load(monkeypatch, tmp_path)
    off = {"a": _row("a", "x", 0.5), "b": _row("b", "y", 1.0)}
    gap = {"a": _row("a", "x2", 0.5, precall=1.0, ptrs=(9,), depth=48, tail=3),
           "b": _row("b", "y", 1.0, depth=12, tail=0, tokens=1081)}
    out = m.summarize_rows({"off": off, "adaptive_gap": gap}, {"a": {"injected_sha256": "x"}})
    assert out["off"]["reference_identical"] == 1
    g = out["adaptive_gap"]
    assert g["changed_injection"] == 1 and g["changed_full_span_id_sets"] == 0
    assert g["turn_recall_spans_or_pointers_up_vs_off"] == 1 and g["turn_recall_spans_up_vs_off"] == 0
    assert g["completeness"]["gold_session_coverage_spans_or_pointers"] == 1.0
    assert g["completeness"]["gold_session_coverage_spans"] == 0.5
    assert g["over_cap"] == 1 and g["pointers_not_in_off_block"] == 1
    assert g["adaptive_depth_histogram"] == {"12": 1, "48": 1}
    assert g["adaptive_tail"]["questions_with_tail"] == 1
    assert out["k48_floor_off"] == "not run"


def test_span_order_only_change_is_not_a_set_change(monkeypatch, tmp_path):
    m = _load(monkeypatch, tmp_path)
    off = {"a": _row("a", "x", 0.5, spans=(1, 2, 3))}
    gap = {"a": _row("a", "x2", 0.5, spans=(1, 3, 2), depth=48, tail=3)}
    out = m.summarize_rows({"off": off, "adaptive_gap": gap}, {}, {"a": {"injected_sha256": "x"}})
    g = out["adaptive_gap"]
    assert (g["changed_full_span_id_sets"], g["changed_full_span_id_order"]) == (0, 1)
    assert out["off"]["main_trace_identical"] == 1
