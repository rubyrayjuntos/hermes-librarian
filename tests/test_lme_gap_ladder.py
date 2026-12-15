"""lme_gap_ladder.py: rungs, prompts, paired deltas and the summary (no database, no network)."""
from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

SCRIPTS = Path(__file__).resolve().parents[1] / "docs/evals/longmemeval/500_run/scripts"
sys.path.insert(0, str(SCRIPTS))

import lme_gap_ladder as gl  # noqa: E402


def _q(qid="q1", gold=("s2",), qtype="multi-session"):
    sessions = {"s1": [{"role": "user", "content": "I like tea"}],
                "s2": [{"role": "user", "content": " I bought a red bike "}, {"role": "assistant", "content": "Nice!"}],
                "s3": [{"role": "user", "content": "Went to Lisbon"}]}
    return {"question_id": qid, "question_type": qtype, "question": "What bike did I buy?",
            "question_date": "2023/05/30 (Tue) 10:00", "answer": "a red bike",
            "answer_session_ids": list(gold), "haystack_session_ids": list(sessions),
            "haystack_dates": ["2023/05/01", "2023/05/02", "2023/05/03"],
            "haystack_sessions": list(sessions.values())}


def test_oracle_context_matches_lme_generate_full_context_on_gold_sessions(tmp_path, monkeypatch):
    """The oracle rung renders exactly what lme_generate's full_context renders, restricted to gold."""
    q = _q(gold=("s1", "s3"))
    ds = tmp_path / "ds.json"
    ds.write_text(json.dumps([q]))
    monkeypatch.setenv("LME_DATASET_PATH", str(ds))
    lg = importlib.import_module("lme_generate")
    keep = [i for i, s in enumerate(q["haystack_session_ids"]) if s in q["answer_session_ids"]]
    gold_q = dict(q, haystack_dates=[q["haystack_dates"][i] for i in keep],
                  haystack_sessions=[q["haystack_sessions"][i] for i in keep])
    assert gl.build_prompt("oracle", q)[0] == lg.build_full_context_prompt(gold_q)
    assert "red bike" not in gl.oracle_context(q) and "Lisbon" in gl.oracle_context(q)


def test_prompts_per_rung():
    q = _q()
    assert gl.build_prompt("no_memory", q) == (q["question"], "")
    p, ctx = gl.build_prompt("main", q, "<memory>x</memory>")
    assert ctx == "<memory>x</memory>" and p.endswith("Question: What bike did I buy?\nAnswer:")
    with pytest.raises(ValueError):
        gl.build_prompt("main", q)
    assert gl.build_prompt("oracle_gpt4o", q) == gl.build_prompt("oracle", q)


def test_rungs_change_one_thing_each():
    r = gl.RUNGS
    assert r["main"]["reader"] == r["cap_4000"]["reader"] == r["oracle"]["reader"] == r["no_memory"]["reader"]
    def strip(d):
        return {k: v for k, v in d.items() if k not in ("reader", "same_context_as")}

    assert strip(r["main_gpt4o"]) == strip(r["main"]) and r["main_gpt4o"]["reader"] != r["main"]["reader"]
    assert strip(r["oracle_gpt4o"]) == strip(r["oracle"]) and r["oracle_gpt4o"]["reader"] != r["oracle"]["reader"]
    for _name, hi, lo, _d in gl.DECOMPOSITION:
        assert hi in r and lo in r
    assert gl.JUDGE == "openai/gpt-4o-2024-08-06"


def test_plan_is_ordered_and_free():
    rows = gl.plan_rows([_q(f"q{i}") for i in range(10)])
    assert set(rows) == set(gl.RUNGS)
    assert rows["no_memory"]["answer_usd_typical"] < rows["main"]["answer_usd_typical"] < rows["cap_4000"]["answer_usd_typical"]
    assert all(r["answer_usd_upper"] >= r["answer_usd_typical"] for r in rows.values())


@pytest.mark.parametrize("cmd", [["answer", "--rung", "main", "--max-usd", "1"],
                                 ["judge", "--rung", "main", "--max-usd", "1"]])
def test_spending_commands_refuse_without_confirmation(cmd):
    with pytest.raises(SystemExit, match="refusing"):
        gl.main(cmd)


_labels = st.dictionaries(st.sampled_from([f"q{i}" for i in range(40)]), st.booleans(), min_size=1)


@settings(max_examples=150, deadline=None)
@given(_labels, _labels)
def test_paired_delta_is_the_mean_difference_with_an_interval_around_it(a, b):
    d = gl.paired_delta(a, b, iters=300)
    common = set(a) & set(b)
    if not common:
        assert d["delta"] is None
        return
    exact = (sum(a[q] for q in common) - sum(b[q] for q in common)) / len(common)
    assert d["delta"] == round(exact, 4)
    assert d["ci95"][0] <= d["delta"] + 1e-9 and d["delta"] - 1e-9 <= d["ci95"][1]
    assert d["gained"] - d["lost"] == sum(a[q] for q in common) - sum(b[q] for q in common)
    assert gl.paired_delta(b, a, iters=300)["delta"] == -d["delta"] or d["delta"] == 0


def _judged(rung_correct: dict, qtype="multi-session"):
    return {q: {"question_id": q, "question_type": qtype, "label_correct": v} for q, v in rung_correct.items()}


def _answers(qids, cost=0.004, sha="h", tokens=900):
    return {q: {"question_id": q, "cost_usd": cost, "context_tokens": tokens, "prompt_tokens": tokens + 60,
                "context_sha256": sha, "lookup_latency_s": 0.1} for q in qids}


def test_summary_decomposes_and_marks_missing_rungs():
    qs = [f"q{i}" for i in range(10)]
    judged = {"main": _judged({q: i < 6 for i, q in enumerate(qs)}),
              "no_memory": _judged({q: i < 1 for i, q in enumerate(qs)}),
              "main_gpt4o": _judged({q: i < 7 for i, q in enumerate(qs)})}
    answers = {"main": _answers(qs), "no_memory": _answers(qs, tokens=0), "main_gpt4o": _answers(qs)}
    out = gl.summarize_rows(answers, judged)
    assert out["rungs"]["main"]["accuracy"] == 0.6 and out["rungs"]["oracle"] == "not run"
    assert out["decomposition"]["memory_value"]["delta"] == 0.5
    assert out["decomposition"]["reader_on_hermes_blocks"]["delta"] == 0.1
    assert out["decomposition"]["token_budget"]["delta"] == "not measured yet"
    assert out["rungs"]["main_gpt4o"]["same_context_as_twin"] == {"compared": 10, "identical_context_sha256": 10}
    assert out["rungs"]["main"]["answer_usd_per_question"] == 0.004
    assert out["external"]["ingest_llm_estimate"]["status"] == "external estimate"


def test_summary_is_aggregate_only():
    from lme_span_width_exit import assert_aggregate_only

    qs = [f"q{i}" for i in range(5)]
    out = gl.summarize_rows({"main": _answers(qs)}, {"main": _judged({q: True for q in qs})})
    assert_aggregate_only(out)
    text = json.dumps(out)
    assert "hypothesis" not in text and "red bike" not in text


def test_span_rung_is_main_plus_width_and_spans_only():
    r = gl.RUNGS
    drop = ("span", "reference_trace")
    assert {k: v for k, v in r["span_w400_f8"].items() if k not in drop} == \
        {k: v for k, v in r["main"].items() if k not in drop}
    assert r["span_w400_f8"]["span"] == {"width": 400, "full_span_cap": 8}
    assert r["main"]["reference_trace"] == r["main_gpt4o"]["reference_trace"] == "span_width_base.jsonl"


def test_block_guard_refuses_a_block_that_differs_from_the_free_trace(tmp_path, monkeypatch):
    import hashlib
    import json

    monkeypatch.setattr(gl.lme_paths, "TRACE_DIR", tmp_path)
    with pytest.raises(SystemExit):  # missing reference trace: refuse before any spend
        gl.reference_hashes("span_w400_f8")
    block = "<memory>x</memory>"
    (tmp_path / "span_width_w400_f8.jsonl").write_text(
        json.dumps({"question_id": "q1", "injected_sha256": hashlib.sha256(block.encode()).hexdigest()}) + "\n")
    ref = gl.reference_hashes("span_w400_f8")
    assert gl.block_matches(ref, "q1", block)
    assert not gl.block_matches(ref, "q1", block + " ")
    assert not gl.block_matches(ref, "q2", block)
    assert gl.reference_hashes("oracle") is None and gl.block_matches(None, "q1", "anything")
