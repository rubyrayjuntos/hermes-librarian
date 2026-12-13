"""lme_cap_exit.py comparison helpers. No database, no dataset text."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "docs/evals/longmemeval/500_run/scripts"


def _load(monkeypatch, tmp_path):
    monkeypatch.setenv("LME_ARTIFACT_DIR", str(tmp_path / "artifacts"))
    data = tmp_path / "d.json"
    data.write_text(json.dumps([]))
    monkeypatch.setenv("LME_DATASET_PATH", str(data))
    sys.modules.pop("lme_paths", None)
    monkeypatch.syspath_prepend(str(SCRIPTS))
    spec = importlib.util.spec_from_file_location("lme_cap_exit_under_test", SCRIPTS / "lme_cap_exit.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _row(qid, sha, tokens, sess, turn, *, cap=1080, turns=(1, 2), foreign=0, chars=10):
    return {"question_id": qid, "question_type": "multi-session", "injected_sha256": sha,
            "injected_tokens": tokens, "token_cap": cap, "injected_turn_ids": list(turns),
            "evidence_session_recall": sess, "evidence_turn_recall": turn,
            "foreign_owner_turns": foreign, "injected_chars": chars}


def test_compare_counts_over_cap_identical_under_cap_and_changed(monkeypatch, tmp_path):
    m = _load(monkeypatch, tmp_path)
    before = {"a": _row("a", "h1", 900, 1.0, 1.0), "b": _row("b", "h2", 1700, 1.0, 0.5),
              "c": _row("c", "h3", 1000, 0.0, 0.0)}
    after = {"a": _row("a", "h1", 900, 1.0, 1.0), "b": _row("b", "x2", 1070, 1.0, 0.5, turns=(1,)),
             "c": _row("c", "h3", 1000, 0.0, 0.0)}
    r = m.compare(before, after)
    assert (r["over_cap_before"], r["over_cap_after"]) == (1, 0)
    assert (r["under_cap_before"], r["under_cap_before_identical_after"]) == (2, 2)
    assert (r["changed_blocks"], r["changed_blocks_were_over_cap"], r["changed_blocks_were_under_cap"]) == (1, 1, 0)
    assert r["changed"][0]["tokens_before"] == 1700 and r["changed"][0]["tokens_after"] == 1070
    assert r["changed"][0]["turns_injected_before"] == 2 and r["changed"][0]["turns_injected_after"] == 1
    assert r["completeness_changed_only_before"]["mean_turn_recall"] == 0.5
    assert r["max_injected_tokens_before"] == 1700 and r["max_injected_tokens_after"] == 1070


def test_compare_flags_an_under_cap_block_that_changed(monkeypatch, tmp_path):
    m = _load(monkeypatch, tmp_path)
    before = {"a": _row("a", "h1", 900, 1.0, 1.0)}
    after = {"a": _row("a", "zz", 800, 1.0, 1.0)}
    r = m.compare(before, after)
    assert r["under_cap_before_identical_after"] == 0 and r["changed_blocks_were_under_cap"] == 1


def test_main_parses_run(monkeypatch, tmp_path):
    m = _load(monkeypatch, tmp_path)
    seen = {}
    monkeypatch.setattr(m, "run", lambda limit: seen.update(limit=limit))
    assert m.main(["run", "--limit", "4"]) == 0 and seen == {"limit": 4}
