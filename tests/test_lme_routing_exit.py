"""lme_routing_exit.py summary helpers (Sprint 6). No database, no dataset text."""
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
    spec = importlib.util.spec_from_file_location("lme_routing_exit_under_test", SCRIPTS / "lme_routing_exit.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _row(qid, sha, recall, *, route=None, latest=False, gold=None, tokens=100, cap=1000, turns=(1,)):
    return {"question_id": qid, "question_type": "single-session-user", "injected_sha256": sha,
            "injected_chars": 10, "injected_tokens": tokens, "token_cap": cap, "injected_turn_ids": list(turns),
            "foreign_owner_turns": 0, "evidence_session_recall": 1.0, "evidence_turn_recall": recall,
            "route": route, "latest_block": latest, "latest_block_has_gold": gold, "has_facts_block": False,
            "lookup_latency_s": 0.1, "router_ms": 0.2, "lexical_ms": None}


def test_phase_configs_never_turn_on_quantity_aggregate(monkeypatch, tmp_path):
    m = _load(monkeypatch, tmp_path)
    for phase in m.PHASES:
        assert m.phase_config(phase)["quantity_aggregate"] is False
    assert m.phase_config("off")["question_routing"] is False
    assert m.phase_config("routing")["question_routing"] is True
    assert m.phase_config("hybrid_before")["hybrid_excerpts"] is False
    assert m.phase_config("hybrid_fourth")["lexical_arm"] is True


def test_summary_counts_lookup_identity_and_latest_gold(monkeypatch, tmp_path):
    m = _load(monkeypatch, tmp_path)
    off = {"a": _row("a", "x", 0.5), "b": _row("b", "y", 0.5), "c": _row("c", "z", 0.0)}
    routing = {"a": _row("a", "x", 0.5, route="lookup"), "b": _row("b", "y2", 1.0, route="count"),
               "c": _row("c", "z2", 0.0, route="latest", latest=True, gold=False, tokens=1001)}
    out = m.summarize_rows({"off": off, "routing": routing}, {}, {"a": "lookup", "b": "count", "c": "latest"})
    r = out["routing"]
    assert (r["router_lookup_questions"], r["router_lookup_identical_to_off"]) == (1, 1)
    assert r["changed_injection"] == 2 and r["turn_recall_up_vs_off"] == 1
    assert r["over_cap"] == 1
    assert r["latest_block"] == {"router_latest_questions": 1, "injected": 1, "gold_answer_in_block": 0,
                                 "injected_but_wrong_gold_alternates": 1}
    assert r["by_labeled_route"]["count"]["turn_recall_up_vs_off"] == 1
    assert out["hybrid_before"] == "not run"


def test_aggregate_targeting_scores_lines_against_labels(monkeypatch, tmp_path):
    m = _load(monkeypatch, tmp_path)
    routed = [{"question_id": "a", "aggregate_nonempty": True, "sql_match_gold_alternates": True},
              {"question_id": "b", "aggregate_nonempty": True, "sql_match_gold_alternates": False},
              {"question_id": "c", "aggregate_nonempty": False, "sql_match_gold_alternates": False}]
    out = m.aggregate_targeting(routed, {"a": "count", "b": "lookup", "c": "sum", "d": "latest", "e": "lookup"})
    assert out["questions_with_aggregate_line"] == 2
    assert out["line_on_labeled_aggregate"] == 1 and out["line_on_labeled_lookup"] == 1
    assert out["labeled_aggregate_questions"] == 3 and out["labeled_aggregate_without_line"] == 2
    assert out["line_injected_but_wrong_gold_alternates"] == 1
