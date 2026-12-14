"""Sprint 9 packer vs flower runner (no database)."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "docs/evals/longmemeval/500_run/scripts"))

import lme_sprint9_exit as s9  # noqa: E402


def _row(qid, qtype="multi-session", s=1.0, t=1.0, **kw):
    r = {"question_id": qid, "question_type": qtype, "injected_sha256": qid, "injected_chars": 10,
         "injected_tokens": 900, "token_cap": 1080, "injected_turn_ids": [1], "full_span_ids": [1],
         "neighbor_span_ids": [], "pointer_turn_ids": [], "foreign_owner_turns": 0,
         "evidence_session_recall": s, "evidence_turn_recall": t, "evidence_session_recall_with_pointers": s,
         "evidence_turn_recall_with_pointers": t, "prefetch_latency_s": 0.5, "prefetch_timed_out": False}
    r.update(kw)
    return r


def test_every_phase_is_served_recall_first_with_only_its_flags():
    base = s9.phase_config("base")
    assert (base["vector_k"], base["min_similarity"], base["max_tokens"], base["retrieval_mode"]) == (12, 0.58, 1200, "vector")
    assert (base["neighbor_radius"], base["neighbor_source"], base["pointer_promote"], base["span_window"]) == (1, "sql", False, "head")
    for phase in s9.SINGLE[1:]:
        cfg = s9.phase_config(phase)
        changed = {k for k in cfg if cfg[k] != base[k]}
        assert changed == set(s9.ARM_FLAGS[phase]) - {k for k, v in s9.ARM_FLAGS[phase].items() if base[k] == v}
    assert s9.arm_flags("flower_next_k2") == {"neighbor_source": "flower", "neighbor_radius": 2}
    assert s9.arm_flags("sql_next_k2") == {"neighbor_source": "sql", "neighbor_radius": 2}


def test_combos_merge_their_arms(monkeypatch):
    monkeypatch.setattr(s9, "COMBOS", {"combo_x": ("sql_next_k2", "match_window")})
    assert s9.arm_flags("combo_x") == {"neighbor_source": "sql", "neighbor_radius": 2, "span_window": "match"}
    assert "combo_x" in s9.phases()


def test_split_spans_separates_full_and_neighbour_ids():
    block = ('<span id="5" speaker="user" when="x" uptake="u">a</span>'
             '<span id="6" speaker="assistant" when="x" uptake="u" neighbor="true">b</span>'
             '<span paste="true" id="7" speaker="user">c</span>')
    full, neigh = s9.split_spans(block)
    assert neigh == [6] and 5 in full


def test_gold_window_flags_use_the_rendered_window():
    filler = "lorem ipsum dolor sit amet " * 40
    content = filler + "My sister's name is Penelope."
    q = {"question": "What is my sister's name?", "answer": "Penelope",
         "haystack_sessions": [[{"role": "user", "content": content, "has_answer": True}]]}
    prefixes = {content[:120]}
    assert s9.gold_window_flags(q, prefixes, match=False) == {"gold_full_span_turns": 1, "gold_answer_in_rendered_window": 0}
    assert s9.gold_window_flags(q, prefixes, match=True) == {"gold_full_span_turns": 1, "gold_answer_in_rendered_window": 1}
    assert s9.gold_window_flags(q, set(), match=True) == {"gold_full_span_turns": 0, "gold_answer_in_rendered_window": 0}


def test_summary_subsets_and_falsification():
    base = {"a": _row("a", "temporal-reasoning", s=0.5, t=0.0), "b": _row("b"), "c": _row("c", t=0.5)}
    better = {"a": _row("a", "temporal-reasoning", s=1.0, t=1.0), "b": _row("b"), "c": _row("c", t=0.5)}
    traces = {"base": base, "flower_next_k2": better, "sql_next_k2": base, "pointer_promote": base, "match_window": base}
    failure = {"result": {"buckets": {"gold_session_present_gold_turn_missing": {"question_ids": ["a", "c"]}}}}
    triage = {"questions": [{"question_id": "c", "category": "answer_past_600_char_span_window"}]}
    out = s9.summarize_rows(traces, failure, triage)
    assert out["subset_sizes"] == {"present_session_missing_turn": 2, "temporal_residual": 1,
                                   "multi_session_residual": 0, "answer_past_window": 1}
    sub = out["phases"]["flower_next_k2"]["subsets"]["present_session_missing_turn"]
    assert (sub["turn_recall_up_vs_base"], sub["turn_recall_down_vs_base"], sub["all_gold_turns_in_spans"]) == (1, 0, 1)
    v = s9.verdict(out)
    assert v["flower_wins"] is True
    traces["sql_next_k2"] = better
    assert s9.verdict(s9.summarize_rows(traces, failure, triage))["flower_wins"] is False


def test_verdict_rejects_over_cap_and_reports_not_run():
    base = {"a": _row("a", t=0.0)}
    flower = {"a": _row("a", t=1.0, injected_tokens=1200)}
    traces = {"base": base, "flower_next_k2": flower, "sql_next_k2": base, "pointer_promote": base, "match_window": base}
    out = s9.summarize_rows(traces, {}, {})
    assert out["phases"]["flower_next_k2"]["over_cap"] == 1
    assert s9.verdict(out)["flower_wins"] is False
    assert s9.verdict(s9.summarize_rows({"base": base}, {}, {}))["flower_wins"] is None


def test_combos_are_the_chosen_two_and_use_the_sql_window():
    assert set(s9.COMBOS) == {"combo_sqlk2_window", "combo_sqlk2_promote_window"}
    assert s9.arm_flags("combo_sqlk2_promote_window") == {
        "neighbor_source": "sql", "neighbor_radius": 2, "pointer_promote": True, "span_window": "match"}
    assert len(s9.COMBOS) <= 2


def test_crowding_check_counts_losses_before_and_after_the_fix():
    c1080 = {"a": _row("a", t=1.0), "b": _row("b", t=0.5)}
    before = {"a": _row("a", t=0.5), "b": _row("b", t=1.0)}
    after = {"a": _row("a", t=1.0), "b": _row("b", t=1.0)}
    out = s9.crowding_check(c1080, before, after)
    assert out["before_fix"]["turn_recall_down_vs_cap_1080"] == 1
    assert (out["after_fix"]["turn_recall_down_vs_cap_1080"], out["after_fix"]["turn_recall_up_vs_cap_1080"]) == (0, 1)
