"""lme_gap_ladder.py: rungs, prompts, paired deltas and the summary (no database, no network)."""
from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path

import pytest
from hypothesis import example, given, settings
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


def _dataset(counts):
    out = []
    for t, n in counts.items():
        out += [{"question_id": f"{t[:3]}{i}", "question_type": t} for i in range(n)]
    return out


@given(st.dictionaries(st.sampled_from(["multi-session", "temporal-reasoning", "knowledge-update",
                                        "single-session-user"]), st.integers(1, 60), min_size=1),
       st.integers(0, 200), st.integers(0, 200))
@example({"multi-session": 8, "temporal-reasoning": 42, "knowledge-update": 6, "single-session-user": 8}, 29, 29)
@settings(max_examples=150, deadline=None)
def test_subset_is_exact_nested_and_stratified(counts, n, m):
    ds = _dataset(counts)
    total = len(ds)
    a, b = gl.subset_ids(ds, min(n, m)), gl.subset_ids(ds, max(n, m))
    assert len(a) == min(min(n, m), total) and len(b) == min(max(n, m), total)
    assert a <= b
    # Each type's count is within 0.5 of c*x for the cut quantile x, so its gap from the
    # proportional share n*w (w = c/total, k types) is at most 0.5 + 0.5*w*(k - 2).
    # A flat "within 1" is not guaranteed once k >= 3 (CI found counts 8/42/6/8, n=29: 1.03).
    k = len(counts)
    for t, c in counts.items():
        got = sum(1 for q in ds if q["question_type"] == t and q["question_id"] in b)
        w = c / total
        assert abs(got - len(b) * w) <= 0.5 + 0.5 * w * (k - 2) + 1e-9
    assert gl.subset_ids(ds, None) == {q["question_id"] for q in ds}


def test_budget_counts_every_ladder_ledger_and_nothing_else(tmp_path, monkeypatch):
    import json

    monkeypatch.setattr(gl.lme_paths, "LEDGER_DIR", tmp_path)
    for name, usd in [("ladder_main", 5.0), ("judge_ladder_main", 0.3), ("ladder_oracle", 8.0), ("tiered_on", 99.0)]:
        (tmp_path / f"{name}.json").write_text(json.dumps({"total_usd": usd}))
    assert gl.ladder_spend() == 13.3
    assert gl.budget_room(1.12) and not gl.budget_room(1.13)  # stops at 14.92 - 0.50
    assert gl.BUDGET_USD == 14.92


def test_derived_verdicts_copy_only_reused_identical_answers(tmp_path, monkeypatch):
    import json

    (tmp_path / "t").mkdir()
    (tmp_path / "j").mkdir()
    monkeypatch.setattr(gl.lme_paths, "TRACE_DIR", tmp_path / "t")
    monkeypatch.setattr(gl.lme_paths, "JUDGE_DIR", tmp_path / "j")
    w = lambda d, name, rows: (tmp_path / d / f"{name}.jsonl").write_text(  # noqa: E731
        "".join(json.dumps(r) + "\n" for r in rows))
    w("t", "ladder_stack_w400_f8_qa", [{"question_id": "a", "derived_from": "span_w400_f8"},
                                  {"question_id": "b"}, {"question_id": "c", "derived_from": "span_w400_f8"}])
    w("j", "ladder_span_w400_f8", [{"question_id": "a", "label_correct": True, "question_type": "x"},
                              {"question_id": "b", "label_correct": False, "question_type": "x"}])
    assert gl.copy_derived_verdicts("stack_w400_f8_qa") == 1  # c has no source verdict yet; b was answered fresh
    assert gl.copy_derived_verdicts("stack_w400_f8_qa") == 0  # idempotent
    rows = gl._load_jsonl(tmp_path / "j" / "ladder_stack_w400_f8_qa.jsonl")
    assert rows["a"]["label_correct"] is True and rows["a"]["derived_from"] == "span_w400_f8"
    assert gl.copy_derived_verdicts("main") == 0


def test_schedule_order_and_refusal():
    order = [r for r, _n in gl.SCHEDULE]
    assert set(order) <= set(gl.RUNGS) and len(order) == len(set(order))
    assert order[0] == "main" and order.index("span_w400_f8") < order.index("stack_w400_f8_qa")
    for rung, _n in gl.SCHEDULE:
        twin = gl.RUNGS[rung].get("same_context_as") or gl.RUNGS[rung].get("reuse_from")
        if twin:
            assert order.index(twin) < order.index(rung)
    with pytest.raises(SystemExit, match="refusing"):
        gl.run_schedule(False)


def test_uncut_rungs_change_only_the_output_limit():
    for base in ("main", "span_w400_f8"):
        u = gl.RUNGS[f"{base}_uncut"]
        assert u["uncut_of"] == base and u["max_tokens"] == gl.UNCUT_MAX_TOKENS > gl.GEN_LENGTH
        drop = ("reference_trace", "reuse_from", "same_context_as", "max_tokens", "uncut_of")
        assert {k: v for k, v in u.items() if k not in drop} == {k: v for k, v in gl.RUNGS[base].items() if k not in drop}
    for _n, hi, lo, _d in gl.DECOMPOSITION:
        assert hi in gl.RUNGS and lo in gl.RUNGS


@given(st.integers(0, 600), st.text(max_size=20), st.booleans())
def test_output_capped_flags_limit_empty_and_failed(tokens, text, failed):
    row = {"completion_tokens": tokens, "hypothesis": text, "answer_failed": failed, "max_tokens": 500}
    assert gl.output_capped(row) == (failed or not text.strip() or tokens >= 500)


def test_output_limit_report_splits_accuracy():
    rows = {"a": {"completion_tokens": 500, "hypothesis": "x", "max_tokens": 500},
            "b": {"completion_tokens": 20, "hypothesis": "yes", "max_tokens": 500},
            "c": {"completion_tokens": 500, "hypothesis": "", "answer_failed": True, "max_tokens": 500}}
    judged = {"a": {"label_correct": False}, "b": {"label_correct": True}, "c": {"label_correct": False}}
    assert "accuracy_not_capped" not in gl.output_limit_report(rows, judged)  # never in the committed summary
    r = gl.output_limit_report(rows, judged, split=True)
    assert r["capped_or_empty"] == 2 and r["empty_or_failed"] == 1
    assert r["accuracy_capped"] == 0.0 and r["accuracy_not_capped"] == 1.0
    assert r["capped_median_tokens_not_in_reply"] >= 490  # 500 tokens billed, 1-token reply


def test_budget_override_moves_the_stop(tmp_path, monkeypatch):
    import json

    monkeypatch.setattr(gl.lme_paths, "LEDGER_DIR", tmp_path)
    (tmp_path / "ladder_main.json").write_text(json.dumps({"total_usd": 14.4}))
    assert not gl.budget_room(0.1) and gl.budget_room(0.1, 19.43)


def _fake_run():
    import random as _r

    rng = _r.Random(1)
    types = list(gl.TYPE_ABBR)
    answers, judged = {}, {}
    for rung in ("main", "span_w400_f8", "no_memory"):
        answers[rung], judged[rung] = {}, {}
        for i in range(60):
            q = f"q{i}"
            answers[rung][q] = {"question_id": q, "cost_usd": 0.005, "context_tokens": 900, "completion_tokens": 100,
                                "hypothesis": "x", "max_tokens": 500}
            judged[rung][q] = {"label_correct": rng.random() < {"main": 0.7, "span_w400_f8": 0.78, "no_memory": 0.1}[rung],
                               "question_type": types[i % len(types)], "cost_usd": 0.0004}
    return answers, judged


def test_by_type_flips_add_up_to_the_paired_totals():
    answers, judged = _fake_run()
    d = gl.summarize_rows(answers, judged)["decomposition"]["span_w400_f8_vs_main"]
    bt = d["by_type"]
    assert sum(v["gained"] for v in bt.values()) == d["gained"]
    assert sum(v["lost"] for v in bt.values()) == d["lost"]
    assert sum(v["questions"] for v in bt.values()) == d["questions"] == 60
    assert sum(v["correct"] - v["correct_minus"] for v in bt.values()) == d["gained"] - d["lost"]


def test_report_renders_every_rung_and_every_decision_from_the_json():
    answers, judged = _fake_run()
    doc = {"git_sha": "abc", "judge": gl.JUDGE, "result": gl.summarize_rows(answers, judged),
           "verification": {"blocks_vs_free_traces": {"main": {"reference_trace": "span_width_base.jsonl",
                                                              "compared": 60, "identical": 60}},
                            "shipped_default_vs_judged_w400_f8": {"compared": 60, "identical_injected_sha256": 60, "differ": 0}},
           "spend": {"ledgers": {"ladder_main": {"usd": 0.3, "calls": 60}}, "total_usd": 0.3}}
    md = gl.render_report(doc, "500_run/artifacts/committed/x.json")
    for rung in gl.RUNGS:
        assert f"`{rung}`" in md
    for name in doc["result"]["decomposition"]:
        assert name in md
    main = doc["result"]["rungs"]["main"]
    assert f"{main['correct']}/60" in md and "60 of 60 injected blocks" in md and "not measured yet" in md


def test_summarize_writes_verification_and_spend_and_passes_the_guard(tmp_path, monkeypatch):
    import json

    answers, judged = _fake_run()
    for d in ("t", "j", "l"):
        (tmp_path / d).mkdir()
    monkeypatch.setattr(gl.lme_paths, "TRACE_DIR", tmp_path / "t")
    monkeypatch.setattr(gl.lme_paths, "JUDGE_DIR", tmp_path / "j")
    monkeypatch.setattr(gl.lme_paths, "LEDGER_DIR", tmp_path / "l")
    for rung in answers:
        (tmp_path / "t" / f"ladder_{rung}.jsonl").write_text(
            "".join(json.dumps({**r, "context_sha256": "h" + q}) + "\n" for q, r in answers[rung].items()))
        (tmp_path / "j" / f"ladder_{rung}.jsonl").write_text(
            "".join(json.dumps({"question_id": q, **r}) + "\n" for q, r in judged[rung].items()))
    (tmp_path / "t" / "span_width_base.jsonl").write_text(
        "".join(json.dumps({"question_id": q, "injected_sha256": "h" + q}) + "\n" for q in answers["main"]))
    (tmp_path / "l" / "ladder_main.json").write_text(json.dumps({"total_usd": 0.3, "calls": 60}))
    out = tmp_path / "s.json"
    gl.summarize(out, "abc")
    doc = json.loads(out.read_text())
    assert doc["verification"]["blocks_vs_free_traces"]["main"] == {
        "reference_trace": "span_width_base.jsonl", "compared": 60, "identical": 60}
    assert doc["spend"]["total_usd"] == 0.3
    gl.report(out, tmp_path / "r.md")
    assert "60 of 60 injected blocks" in (tmp_path / "r.md").read_text()


def test_judge_copies_uncut_verdicts_without_crashing(tmp_path, monkeypatch, capsys):
    import json
    import sys as _sys
    import types

    (tmp_path / "t").mkdir()
    (tmp_path / "j").mkdir()
    (tmp_path / "l").mkdir()
    monkeypatch.setattr(gl.lme_paths, "TRACE_DIR", tmp_path / "t")
    monkeypatch.setattr(gl.lme_paths, "JUDGE_DIR", tmp_path / "j")
    monkeypatch.setattr(gl.lme_paths, "LEDGER_DIR", tmp_path / "l")
    (tmp_path / "t" / "ladder_main_uncut.jsonl").write_text(json.dumps({"question_id": "a", "derived_from": "main"}) + "\n")
    (tmp_path / "j" / "ladder_main.jsonl").write_text(json.dumps({"question_id": "a", "label_correct": True}) + "\n")
    calls = []
    monkeypatch.setitem(_sys.modules, "lme_judge", types.SimpleNamespace(_judge=lambda *a: calls.append(a)))
    gl.judge("main_uncut", 0.1, True)  # used to raise KeyError: 'reuse_from'
    assert "1 verdicts copied from main" in capsys.readouterr().out and len(calls) == 1
