"""Sprint 8b free cap sweep runner (no database)."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "docs/evals/longmemeval/500_run/scripts"))

import lme_cap_sweep_exit as cs  # noqa: E402


def test_phases_are_the_served_cap_and_two_raised_caps():
    assert cs.PHASES == ("cap_1080", "cap_2000", "cap_4000")
    assert cs.CAPS == {"cap_1080": 1080, "cap_2000": 2000, "cap_4000": 4000}


def test_phase_config_is_recall_first_main_with_only_max_tokens_changed():
    base = cs.phase_config("cap_1080")
    assert (base["vector_k"], base["min_similarity"], base["retrieval_mode"], base["max_tokens"]) == (12, 0.58, "vector", 1200)
    for key in ("lexical_arm", "recency_rrf", "quantity_aggregate", "adaptive_k", "question_routing", "hybrid_excerpts"):
        assert base[key] is False
    for p in ("cap_2000", "cap_4000"):
        c = cs.phase_config(p)
        assert {k: v for k, v in c.items() if k != "max_tokens"} == {k: v for k, v in base.items() if k != "max_tokens"}


def test_install_cap_gives_the_exact_cap_and_restores_the_default():
    from hermes_librarian import tokens

    restore = cs.install_cap("cap_2000")
    try:
        assert tokens.injection_token_cap(cs.phase_config("cap_2000")["max_tokens"]) == 2000
    finally:
        restore()
    assert tokens.injection_token_cap(1200) == 1080
    assert tokens.injection_token_cap(cs.phase_config("cap_4000")["max_tokens"]) == 1080
    noop = cs.install_cap("cap_1080")
    noop()
    assert tokens.injection_token_cap(1200) == 1080


def _row(q, s, sp=None, t=1.0, tok=500, cap=1080, qt="temporal-reasoning", lat=0.1, sha="x"):
    return {"question_id": q, "question_type": qt, "injected_sha256": sha, "injected_chars": 10 if tok else 0,
            "injected_tokens": tok, "token_cap": cap, "injected_turn_ids": [1], "pointer_turn_ids": [],
            "foreign_owner_turns": 0, "evidence_session_recall": s,
            "evidence_session_recall_with_pointers": s if sp is None else sp,
            "evidence_turn_recall": t, "evidence_turn_recall_with_pointers": t, "prefetch_latency_s": lat}


def test_summarize_counts_over_cap_against_each_arms_own_cap_and_compares_with_1080():
    phases = {
        "cap_1080": {"a": _row("a", 0.5, t=0.5), "b": _row("b", 1.0)},
        "cap_2000": {"a": _row("a", 1.0, tok=1900, cap=2000, sha="y"), "b": _row("b", 1.0)},
        "cap_4000": {"a": _row("a", 1.0, tok=4100, cap=4000, sha="z"), "b": _row("b", 1.0)},
    }
    fa = {"result": {"buckets": {"x": {"question_ids": ["a"]}}}}
    out = cs.summarize_rows(phases, fa)
    assert out["cap_1080"]["completeness"]["gold_sessions_all_in_spans"] == 1
    assert out["cap_2000"]["completeness"]["gold_sessions_all_in_spans"] == 2
    assert out["cap_2000"]["over_cap"] == 0 and out["cap_4000"]["over_cap"] == 1
    assert out["cap_2000"]["all_gold_in_spans_gained_vs_off"] == 1
    assert out["cap_2000"]["turn_recall_spans_up_vs_off"] == 1
    assert out["cap_2000"]["changed_injection"] == 1
    assert out["cap_2000"]["baseline_wrong_answers"]["all_gold_in_spans"] == 1
    assert out["cap_1080"]["baseline_wrong_answers"]["all_gold_in_spans"] == 0
    assert "temporal-reasoning" in out["cap_2000"]["completeness_by_type"]
