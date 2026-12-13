"""lme_lexical_exit.py summary helpers (Sprint 5). No database, no dataset text."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "docs/evals/longmemeval/500_run/scripts"


def _load(monkeypatch, tmp_path):
    monkeypatch.setenv("LME_ARTIFACT_DIR", str(tmp_path / "artifacts"))
    data = tmp_path / "longmemeval_s_cleaned.json"
    data.write_text(json.dumps([]))
    monkeypatch.setenv("LME_DATASET_PATH", str(data))
    sys.modules.pop("lme_paths", None)
    monkeypatch.syspath_prepend(str(SCRIPTS))
    spec = importlib.util.spec_from_file_location("lme_lexical_exit_under_test", SCRIPTS / "lme_lexical_exit.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _row(qid, sha, recall, *, qtype="single-session-user", turns=(1,), ms=None, hits=None, tokens=100, cap=1000,
         foreign=0):
    return {"question_id": qid, "question_type": qtype, "injected_sha256": sha, "injected_chars": 10,
            "injected_tokens": tokens, "token_cap": cap, "injected_turn_ids": list(turns),
            "foreign_owner_turns": foreign, "evidence_session_recall": recall, "evidence_turn_recall": recall,
            "lexical_ms": ms, "lexical_hits": hits}


def test_phase_config_matches_the_flags(monkeypatch, tmp_path):
    m = _load(monkeypatch, tmp_path)
    assert m.phase_config("off") == {"lexical_arm": False, "lexical_match": "all", "recency_rrf": False}
    assert m.phase_config("lexical") == {"lexical_arm": True, "lexical_match": "all", "recency_rrf": False}
    assert m.phase_config("lexical_any")["lexical_match"] == "any"
    assert m.phase_config("recency") == {"lexical_arm": False, "lexical_match": "all", "recency_rrf": True}
    with pytest.raises(ValueError):
        m.phase_config("both")


def test_summary_counts_changes_recall_moves_cap_and_latency(monkeypatch, tmp_path):
    m = _load(monkeypatch, tmp_path)
    off = {"a": _row("a", "h1", 0.0), "b": _row("b", "h2", 1.0, qtype="temporal-reasoning")}
    lex = {"a": _row("a", "x1", 1.0, turns=(1, 9), ms=4.0, hits=3),
           "b": _row("b", "h2", 1.0, qtype="temporal-reasoning", ms=40.0, hits=0, tokens=1200)}
    ref = {"a": {"injected_sha256": "h1"}, "b": {"injected_sha256": "zz"}}
    s = m.summarize_rows({"off": off, "lexical": lex}, ref)
    assert s["off"]["reference_compared"] == 2 and s["off"]["reference_identical"] == 1
    assert s["lexical"]["changed_injection"] == 1
    assert s["lexical"]["changed_injection_by_type"] == {"single-session-user": 1}
    assert s["lexical"]["turn_recall_up_vs_off"] == 1 and s["lexical"]["turn_recall_down_vs_off"] == 0
    assert s["lexical"]["over_cap"] == 1
    assert s["lexical"]["lexical_ms"]["p95"] == 40.0 and s["lexical"]["lexical_ms"]["n"] == 2
    assert s["lexical"]["questions_with_lexical_hits"] == 1
    assert s["lexical"]["questions_with_lexical_only_turn_injected"] == 1
    assert s["recency"] == "not run" and s["lexical_any"] == "not run"
    assert "lexical_ms" not in s["off"]


def test_summary_sums_foreign_owner_turns(monkeypatch, tmp_path):
    m = _load(monkeypatch, tmp_path)
    s = m.summarize_rows({"off": {"a": _row("a", "h", 1.0, foreign=2)}}, {})
    assert s["off"]["foreign_owner_turns"] == 2


def test_run_argument_is_parsed(monkeypatch, tmp_path):
    m = _load(monkeypatch, tmp_path)
    seen = {}
    monkeypatch.setattr(m, "run", lambda phase, limit: seen.update(phase=phase, limit=limit))
    assert m.main(["run", "--phase", "lexical_any", "--limit", "3"]) == 0
    assert seen == {"phase": "lexical_any", "limit": 3}
