"""lme_session_diversity.py: offline replay of candidate policies (no database, no model calls)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "docs/evals/longmemeval/500_run/scripts"))

import lme_session_diversity as sd  # noqa: E402

from hermes_librarian.config import HermesLibrarianConfig  # noqa: E402
from hermes_librarian.provider import HermesLibrarianMemoryProvider  # noqa: E402


def _cands(sessions, top=0.9, step=0.01, est=50):
    return [{"turn_id": i + 1, "src": "conversation", "session": s, "sim": round(top - step * i, 6),
             "est_tokens": est, "secret": False} for i, s in enumerate(sessions)]


@settings(max_examples=300)
@given(st.lists(st.integers(min_value=1, max_value=400), max_size=40))
def test_budget_replay_matches_the_provider(ests):
    """The replay keeps exactly the seeds HermesLibrarianMemoryProvider._budget_seeds keeps."""
    from hermes_librarian.tokens import count_tokens

    p = HermesLibrarianMemoryProvider.__new__(HermesLibrarianMemoryProvider)
    p.config = HermesLibrarianConfig()
    # Build contents whose provider estimate (count_tokens(content[:400]) + 8) is known.
    seeds = [{"content": "x " * 0, "i": i} for i in range(len(ests))]
    real = []
    for s, e in zip(seeds, ests):
        s["content"] = ("a " * e)[:400]
        real.append(count_tokens(s["content"][:400]) + 8)
    kept = [s["i"] for s in p._budget_seeds(seeds)]
    assert kept == sd.budget_seeds(real)


def test_plain_policy_is_today_top_k():
    cands = _cands(["a"] * 12 + ["b", "c"])
    chosen = sd.select(cands, sd.POLICIES["plain_k12"], budget=False)
    assert [c["turn_id"] for c in chosen] == list(range(1, 13))


def test_diverse_policy_brings_in_other_sessions():
    cands = _cands(["a"] * 12 + list("bcdefghijklmn"))
    chosen = sd.select(cands, sd.POLICIES["diverse_p2"], budget=False)
    assert [c["turn_id"] for c in chosen] == [1, 2] + list(range(13, 23))


def test_refill_when_too_few_sessions():
    cands = _cands(["a"] * 12 + ["b", "c"])
    chosen = sd.select(cands, sd.POLICIES["diverse_p2"], budget=False)
    assert [c["turn_id"] for c in chosen] == [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 13, 14]


def test_refill_keeps_k_candidates():
    cands = _cands(["a"] * 20)
    chosen = sd.select(cands, sd.POLICIES["diverse_p2"], budget=False)
    assert [c["turn_id"] for c in chosen] == list(range(1, 13))


def test_secret_candidates_are_dropped_like_prefetch():
    cands = _cands(["a", "b", "c"])
    cands[1]["secret"] = True
    assert [c["turn_id"] for c in sd.select(cands, sd.POLICIES["plain_k12"])] == [1, 3]


def _probe_row(qid, qtype, sessions, gold_sessions, gold_turns):
    return {"question_id": qid, "question_type": qtype, "pool": 100, "gold_sessions": gold_sessions,
            "gold_turn_ids": gold_turns, "candidates": _cands(sessions)}


def test_score_rows_counts_and_pairs():
    sessions = ["a"] * 12 + list("bcdefghijklmn")
    probes = {
        # gold in session b (turn 13): plain top-12 misses it, diverse finds it
        "q1": _probe_row("q1", "multi-session", sessions, ["a", "b"], [1, 13]),
        # gold is turn 5 of session a: plain finds it, diverse p1/p2 drops it
        "q2": _probe_row("q2", "single-session-user", sessions, ["a"], [5]),
    }
    out = sd.score_rows(probes)
    assert out["plain_k12"]["overall"]["all_gold_turns_in_candidates"] == 1
    p2 = out["diverse_p2"]
    assert p2["vs_plain_k12"]["all_gold_turns_gained"] == 1
    assert p2["vs_plain_k12"]["all_gold_turns_lost"] == 1
    assert p2["all_gold_turns_gained_ids"] == ["q1"] and p2["all_gold_turns_lost_ids"] == ["q2"]
    assert p2["vs_plain_k12_by_type"]["multi-session"]["all_gold_turns_gained"] == 1
    assert out["plain_k48"]["overall"]["all_gold_turns_in_candidates"] == 2
    json.dumps(out)  # serialisable, ids and numbers only


def test_unfound_gold_turn_counts_as_missing():
    row = _probe_row("q", "multi-session", ["a", "b"], ["a"], [1, None])
    m = sd.question_metrics(row, row["candidates"])
    assert m["turn_recall"] == 0.5 and not m["all_gold_turns"]


def test_policies_deeper_than_the_probe_are_refused_not_truncated():
    row = _probe_row("q", "multi-session", ["a"] * 30, ["a"], [1])
    row["pool"] = 24
    ok, skipped = sd.supported_policies({"q": row})
    assert "plain_k12" in ok and "diverse_p2_pool24" in ok and "plain_k24" in ok
    assert set(skipped) == {"diverse_p1", "diverse_p2", "diverse_p3", "plain_k48"}
    assert set(sd.score_rows({"q": row})) == set(ok)


def test_probe_shallower_than_vector_k_is_an_error():
    import pytest

    row = _probe_row("q", "multi-session", ["a"] * 5, ["a"], [1])
    row["pool"] = 5
    with pytest.raises(ValueError):
        sd.score_rows({"q": row})


def _non_eval_config(monkeypatch):
    import hermes_librarian.config as hc

    cfg = HermesLibrarianConfig()
    cfg.dsn = "postgresql://u@127.0.0.1:5432/hermes_memory"
    monkeypatch.setattr(hc, "load_config", lambda *a, **k: cfg)


def test_probe_refuses_a_non_eval_dsn_before_connecting(monkeypatch):
    import pytest

    _non_eval_config(monkeypatch)
    with pytest.raises(SystemExit, match="refusing"):
        sd.probe(100, 1)


# ---- the replayed ordering (properties) ------------------------------------------------------

_sessions = st.lists(st.one_of(st.none(), st.integers(min_value=0, max_value=6)), max_size=60)


@settings(max_examples=300)
@given(_sessions, st.integers(min_value=0, max_value=30), st.integers(min_value=-1, max_value=31))
def test_order_is_a_rank_preserving_permutation_with_a_full_head(sessions, k, cap):
    order = sd.session_diverse_order(sessions, k=k, per_session=cap)
    h = min(k, len(sessions))
    assert sorted(order) == list(range(len(sessions)))
    assert order[:h] == sorted(order[:h]) and order[h:] == sorted(order[h:])
    if sessions and k > 0:
        assert 0 in order[:h]


@settings(max_examples=300)
@given(_sessions, st.integers(min_value=0, max_value=30))
def test_off_values_are_identity(sessions, k):
    n = len(sessions)
    assert sd.session_diverse_order(sessions, k=k, per_session=0) == list(range(n))
    assert sd.session_diverse_order(sessions, k=k, per_session=max(k, 1)) == list(range(n))


@settings(max_examples=300)
@given(_sessions, st.integers(min_value=1, max_value=30), st.integers(min_value=1, max_value=29))
def test_head_never_has_fewer_sessions_than_plain_top_k(sessions, k, cap):
    order = sd.session_diverse_order(sessions, k=k, per_session=cap)

    def distinct(idx):
        return len({sessions[i] for i in idx if sessions[i] is not None})

    assert distinct(order[:k]) >= distinct(range(min(k, len(sessions))))
