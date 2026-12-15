"""lme_rerank_exit.py: offline replay, the preregistered rule and the guards (no database, no model)."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "docs/evals/longmemeval/500_run/scripts"))

import lme_rerank_exit as rr  # noqa: E402

TYPES = ["multi-session", "temporal-reasoning", "single-session-preference"]


def _probe(qid, gold, n=48, qtype="multi-session", secret=()):
    cands = [{"turn_id": 1000 + i, "session": f"s{i % 5}", "sim": 1 - i / 100, "est_tokens": 50,
              "secret": i in secret} for i in range(n)]
    return {"question_id": qid, "question_type": qtype, "pool": n, "gold_sessions": ["s0"],
            "gold_turn_ids": [1000 + g for g in gold], "candidates": cands}


@given(st.lists(st.one_of(st.none(), st.floats(-10, 10)), min_size=48, max_size=48),
       st.sampled_from(sorted(rr.POLICIES)), st.sets(st.integers(0, 47), max_size=5))
@settings(max_examples=200, deadline=None)
def test_choose_keeps_n_distinct_non_secret_candidates_from_its_pool(scores, name, secret):
    pol = rr.POLICIES[name]
    cands = _probe("q", [0], secret=secret)["candidates"]
    out = rr.choose(cands, scores, pol)
    pool_ids = {c["turn_id"] for c in cands[:pol["pool"]] if not c["secret"]}
    ids = [c["turn_id"] for c in out]
    assert len(ids) == len(set(ids)) == min(pol["n"], len(pool_ids))
    assert set(ids) <= pool_ids


@given(st.sampled_from([6, 8]), st.sets(st.integers(0, 47), max_size=5))
def test_rerank_by_vector_similarity_is_vector_order(n, secret):
    cands = _probe("q", [0], secret=secret)["candidates"]
    sims = [c["sim"] for c in cands]
    for pool in (24, 48):
        assert rr.choose(cands, sims, {"order": "rerank", "pool": pool, "n": n}) == \
            rr.choose(cands, None, {"order": "vector", "pool": pool, "n": n})


def test_unscored_candidates_sort_last_and_ties_keep_vector_rank():
    cands = _probe("q", [0], n=4)["candidates"]
    out = rr.choose(cands, [None, 0.5, 0.5, 0.9], {"order": "rerank", "pool": 4, "n": 4})
    assert [c["turn_id"] for c in out] == [1003, 1001, 1002, 1000]


def _rows(n_q=40, rerank_hits=True, latency=0.1, qtypes=TYPES):
    probes, reranks = {}, {}
    for i in range(n_q):
        qid = f"q{i}"
        gold = [30, 40]  # deep: outside vector top 12
        probes[qid] = _probe(qid, gold, qtype=qtypes[i % len(qtypes)])
        scores = [0.0] * 48
        if rerank_hits:
            for g in gold:
                scores[g] = 5.0
        reranks[qid] = {"question_id": qid, "model": rr.DEFAULT_MODEL, "scores": scores, "latency_s": latency}
    return probes, reranks


def test_rule_passes_when_rerank_lifts_deep_gold_turns():
    out = rr.score_rows(*_rows())
    v = out["policies"]["rerank48_top8"]["verdict"]
    assert v["passes"], v
    assert out["policies"]["vector_top12"]["overall"]["mean_turn_recall"] == 0.0
    assert out["policies"]["rerank48_top8"]["overall"]["mean_turn_recall"] == 1.0
    assert out["policies"]["rerank24_top8"]["overall"]["mean_turn_recall"] == 0.0  # gold sit past 24
    assert "per_q" not in out["policies"]["rerank48_top8"]


def test_rule_fails_without_gain_and_on_slow_reranks():
    v = rr.score_rows(*_rows(rerank_hits=False))["policies"]["rerank48_top8"]["verdict"]
    assert not v["checks"]["r1_gain_vs_top12"]["pass"] and not v["checks"]["r2_all_gold_turns_net"]["pass"]
    v = rr.score_rows(*_rows(latency=0.31))["policies"]["rerank48_top8"]["verdict"]
    assert not v["checks"]["r4_latency_p95"]["pass"] and not v["passes"]


def test_type_drop_check_has_only_the_preference_exemption():
    probes, reranks = _rows()
    for qid, r in probes.items():  # vector top 8 already has gold; rerank pushes it out
        r["gold_turn_ids"] = [1000]
        reranks[qid]["scores"] = [-1.0] + [0.0] * 47
    v = rr.score_rows(probes, reranks)["policies"]["rerank48_top8"]["verdict"]
    assert not v["checks"]["r3_type_drop"]["pass"]
    assert set(rr.RULE["r3_type_drop_exempt"]) == {"single-session-preference"}


def test_score_refuses_missing_reranks_and_shallow_probes():
    probes, reranks = _rows(n_q=3)
    del reranks["q0"]
    with pytest.raises(ValueError, match="no rerank row"):
        rr.score_rows(probes, reranks)
    probes, reranks = _rows(n_q=3)
    probes["q1"]["pool"] = 24
    with pytest.raises(ValueError, match="shallower"):
        rr.score_rows(probes, reranks)


def test_committed_output_is_aggregate_only(tmp_path, monkeypatch):
    import json

    probes, reranks = _rows(n_q=6)
    monkeypatch.setattr(rr.lme_paths, "TRACE_DIR", tmp_path)
    (tmp_path / rr.PROBE_NAME).write_text("".join(json.dumps(r) + "\n" for r in probes.values()))
    (tmp_path / rr.RERANK_NAME).write_text("".join(json.dumps(r) + "\n" for r in reranks.values()))
    out = tmp_path / "out.json"
    rr.score(out, "abc", rr.DEFAULT_MODEL)
    text = out.read_text()
    assert "1030" not in text and "gold_turn_ids" not in text and '"q0"' not in text


def test_rerank_refuses_a_non_eval_database_before_connecting(monkeypatch):
    import hermes_librarian.config as hc
    from hermes_librarian.config import HermesLibrarianConfig

    cfg = HermesLibrarianConfig()
    cfg.dsn = "postgresql://u@127.0.0.1:5432/hermes_memory"
    monkeypatch.setattr(hc, "load_config", lambda *a, **k: cfg)
    with pytest.raises(SystemExit, match="refusing"):
        rr.rerank(rr.DEFAULT_MODEL, 1)
