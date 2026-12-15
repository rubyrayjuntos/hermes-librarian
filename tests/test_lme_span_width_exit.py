"""lme_span_width_exit.py: eval-only width wrapper, summary and the preregistered rule (no database)."""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "docs/evals/longmemeval/500_run/scripts"))

import lme_span_width_exit as sw  # noqa: E402

import hermes_librarian.provider_helpers as ph  # noqa: E402
from hermes_librarian.config import HermesLibrarianConfig  # noqa: E402

Q = "Which bike shop did I visit after the lake trip?"
BODY = re.compile(r'<span id="(\d+)"[^>]*>(.*?)</span>', re.S)


def _spans(n=10, chars=1500):
    out = []
    for i in range(1, n + 1):
        text = ("filler words about the weekend " * 60)[:chars // 2] + " bike shop lake trip " + ("more " * 200)
        out.append({"score": 0.9 - 0.01 * i, "content": text[:chars], "speaker": "user", "turn_id": i,
                    "id": str(i), "session_id": f"s{i % 3}", "created_at": "2026-09-02T16:35:00+00:00",
                    "prev": {"turn_id": 100 + i, "role": "assistant", "content": "x" * 900}})
    return out


def _render(cap=4):
    return ph.format_span_injection(_spans(), token_budget=1080, full_span_cap=cap, match_query=Q)


def test_width_600_is_byte_identical():
    plain = _render()
    with sw.span_width(600):
        wrapped = _render()
    assert wrapped == plain


@pytest.mark.parametrize("width", [300, 400, 450])
def test_width_shortens_full_spans_only_and_restores(width):
    original = ph._span_tag
    with sw.span_width(width):
        block = _render(cap=8)
        assert ph._span_tag is not original
    assert ph._span_tag is original
    full = [b for tag, b in re.findall(r'(<span [^>]*>)(.*?)</span>', block, re.S) if 'neighbor="true"' not in tag]
    assert full and all(len(b.lstrip("…")) <= width for b in full)
    neigh = [b for tag, b in re.findall(r'(<span [^>]*>)(.*?)</span>', block, re.S) if 'neighbor="true"' in tag]
    assert all(len(b) <= 300 for b in neigh)


def test_width_300_fits_more_full_spans_under_the_cap():
    from hermes_librarian.tokens import count_tokens

    base = _render(cap=4)
    with sw.span_width(300):
        more = _render(cap=8)
    n = lambda blk: len([t for t in re.findall(r"<span [^>]*>", blk) if 'neighbor="true"' not in t])  # noqa: E731
    assert n(more) > n(base)
    assert count_tokens(more) <= 1080


def test_phase_flags_are_main_plus_full_span_cap():
    base = sw.phase_flags("base")
    assert base["span_window"] == "match" and base["full_span_cap"] == 4
    assert base["vector_k"] == 12 and base["max_tokens"] == 1200 and base["adaptive_k"] is False
    assert sw.phase_flags("w300_f8")["full_span_cap"] == 8
    for arm, spec in sw.ARMS.items():  # every arm is main plus width and full_span_cap, nothing else
        assert set(spec) == {"width", "full_span_cap"} and 300 <= spec["width"] <= 600
        assert sw.phase_flags(arm) == {**base, "full_span_cap": spec["full_span_cap"]}
    # Defaults since 2026-12-15 (Ray): 8 spans of 400. The exit pins every arm's width and full_span_cap,
    # so its arms do not depend on the defaults.
    assert HermesLibrarianConfig().full_span_cap == 8 and HermesLibrarianConfig().span_chars == 400
    assert HermesLibrarianConfig().span_window == "match"


def _row(qid, qtype, recall, win=1, tokens=900, lat=0.1, ptr_recall=None):
    return {"question_id": qid, "question_type": qtype, "evidence_turn_recall": recall,
            "evidence_turn_recall_with_pointers": ptr_recall if ptr_recall is not None else recall,
            "gold_answer_in_rendered_window": win, "injected_tokens": tokens, "token_cap": 1080,
            "injected_chars": 100, "foreign_owner_turns": 0, "prefetch_latency_s": lat,
            "full_span_ids": [1, 2, 3, 4], "pointer_turn_ids": []}


def _traces(gain=12, lose=0):
    base = {f"q{i}": _row(f"q{i}", "multi-session", 0.5) for i in range(30)}
    base["p1"] = _row("p1", "single-session-assistant", 1.0)
    arm = {q: dict(r) for q, r in base.items()}
    for i in range(gain):
        arm[f"q{i}"]["evidence_turn_recall"] = 1.0
    for i in range(lose):
        arm["p1"]["evidence_turn_recall"] = 0.0
    return base, arm


def test_rule_passes_a_clean_gain():
    base, arm = _traces(gain=12)
    out = sw.summarize_rows({"base": base, "w300_f8": arm}, ["p1"])
    v = out["phases"]["w300_f8"]["verdict"]
    assert v["passes"], v
    assert out["phases"]["w300_f4"] == "not run"


def test_rule_fails_below_plus_ten_net():
    base, arm = _traces(gain=9)
    v = sw.summarize_rows({"base": base, "w300_f8": arm}, ["p1"])["phases"]["w300_f8"]["verdict"]
    assert not v["checks"]["r1_all_gold_turns_net"]["pass"] and not v["passes"]


def test_rule_fails_on_a_type_drop_over_0_01():
    base, arm = _traces(gain=12, lose=1)
    v = sw.summarize_rows({"base": base, "w300_f8": arm}, ["p1"])["phases"]["w300_f8"]["verdict"]
    assert not v["checks"]["r2_type_drop"]["pass"]


def test_rule_fails_when_answers_leave_the_window():
    base, arm = _traces(gain=12)
    for q in ("q20", "q21", "q22"):
        arm[q]["gold_answer_in_rendered_window"] = 0
    arm["p1"]["gold_answer_in_rendered_window"] = 0
    v = sw.summarize_rows({"base": base, "w300_f8": arm}, ["p1"])["phases"]["w300_f8"]["verdict"]
    assert not v["checks"]["r3_all_lost"]["pass"] and not v["checks"]["r3_past_window"]["pass"]


def test_rule_fails_on_hygiene_and_latency():
    base, arm = _traces(gain=12)
    arm["q0"]["injected_tokens"] = 1081
    for r in arm.values():
        r["prefetch_latency_s"] = 0.2
    v = sw.summarize_rows({"base": base, "w300_f8": arm}, ["p1"])["phases"]["w300_f8"]["verdict"]
    assert not v["checks"]["r4_hygiene"]["pass"] and not v["checks"]["r4_p95"]["pass"]


def test_committed_files_refuse_dataset_fields():
    sw.assert_aggregate_only({"phases": {"base": {"summary": {"questions": 3}}}, "ids": ["q1"]})
    for bad in ({"gold_sessions": ["s1"]}, {"candidates": [{"turn_id": 1}]}, {"question": "what did I"},
                {"content": "turn text"}, {"owner": "abc"}):
        with pytest.raises(ValueError):
            sw.assert_aggregate_only({"x": [bad]})
    sw.assert_aggregate_only({"definitions": {"candidates": "the seeds prefetch hands to the packer"}})


def test_committed_session_diversity_file_passes_the_guard():
    import json

    path = (Path(__file__).resolve().parents[1]
            / "docs/evals/longmemeval/500_run/artifacts/committed/2026-12-15-session-diversity-candidates.json")
    sw.assert_aggregate_only(json.loads(path.read_text()))


def test_run_refuses_a_non_eval_dsn_before_connecting(monkeypatch):
    import hermes_librarian.config as hc

    cfg = HermesLibrarianConfig()
    cfg.dsn = "postgresql://u@127.0.0.1:5432/hermes_memory"
    monkeypatch.setattr(hc, "load_config", lambda *a, **k: cfg)
    with pytest.raises(SystemExit, match="refusing"):
        sw.run("base", 1)


def _round1():
    import json

    path = Path(__file__).resolve().parents[1] / (
        "docs/evals/longmemeval/500_run/artifacts/committed/2026-12-15-span-width-exit.json")
    phases = json.loads(path.read_text())["result"]["phases"]
    return {k: v["summary"] for k, v in phases.items()}


def test_preference_exemption_is_narrow():
    s = _round1()
    base = s["base"]
    # Round 1's w300_f8 dropped preference by 0.0222: allowed by the amendment, r3 still fails it.
    v = sw.verdict(s["w300_f8"], base)
    assert v["checks"]["r2_type_drop"]["pass"] and not v["checks"]["r3_all_lost"]["pass"] and not v["passes"]
    for typ, drop, ok in [("single-session-preference", 0.049, True), ("single-session-preference", 0.051, False),
                          ("multi-session", 0.011, False), ("temporal-reasoning", 0.011, False)]:
        arm = {**s["w300_f8"], "mean_turn_recall_spans_by_type": {
            **base["mean_turn_recall_spans_by_type"], typ: base["mean_turn_recall_spans_by_type"][typ] - drop}}
        assert sw.verdict(arm, base)["checks"]["r2_type_drop"]["pass"] is ok, (typ, drop)
    assert set(sw.RULE["r2_type_drop_exempt"]) == {"single-session-preference"}


def test_default_flags_leave_width_and_span_count_to_the_config():
    f = sw.default_flags()
    assert "full_span_cap" not in f and "span_chars" not in f
    assert {k: v for k, v in sw.phase_flags("base").items() if k != "full_span_cap"} == f


def test_compare_sha_counts_identical_and_differing_blocks():
    a = {"q1": {"injected_sha256": "x"}, "q2": {"injected_sha256": "y"}, "q3": {"injected_sha256": "z"}}
    b = {"q1": {"injected_sha256": "x"}, "q2": {"injected_sha256": "n"}}
    assert sw.compare_sha(a, b) == {"compared": 2, "identical_injected_sha256": 1, "differ": 1}


def test_default_check_refuses_a_non_eval_dsn(monkeypatch):
    import hermes_librarian.config as hc

    cfg = HermesLibrarianConfig()
    cfg.dsn = "postgresql://u@127.0.0.1:5432/hermes_memory"
    monkeypatch.setattr(hc, "load_config", lambda *a, **k: cfg)
    with pytest.raises(SystemExit, match="refusing"):
        sw.default_check(1)


def test_wrapper_overrides_any_configured_width():
    q = "Which bike shop did I visit after the lake trip?"
    with sw.span_width(600):
        a = ph.format_span_injection(_spans(), token_budget=1080, full_span_cap=4, match_query=q, span_chars=400)
    b = ph.format_span_injection(_spans(), token_budget=1080, full_span_cap=4, match_query=q)
    assert a == b  # the arm's width wins over span_chars, so exit arms do not move with the defaults
