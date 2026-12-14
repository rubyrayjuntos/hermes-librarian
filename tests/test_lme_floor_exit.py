"""Sprint 8: the similarity-floor ladder runner (no database)."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "docs/evals/longmemeval/500_run/scripts"))

import lme_floor_exit as fl  # noqa: E402


def test_phases_are_off_plus_the_ladder():
    assert fl.PHASES[0] == "off"
    assert len(fl.PHASES) == 1 + 3 * 5
    assert "k12_f50" in fl.PHASES and "k48_f00" in fl.PHASES


def test_off_is_the_served_defaults_and_ladder_sets_only_k_and_floor():
    off = fl.phase_config("off")
    assert (off["vector_k"], off["min_similarity"]) == (12, 0.58)
    c = fl.phase_config("k24_f45")
    assert (c["vector_k"], c["min_similarity"]) == (24, 0.45)
    for key in ("lexical_arm", "recency_rrf", "quantity_aggregate", "adaptive_k", "question_routing", "hybrid_excerpts"):
        assert c[key] is False and off[key] is False
    assert c["retrieval_mode"] == "vector"


def _e(k, f, full, p95=0.1, over=0, foreign=0):
    return {"config": {"vector_k": k, "min_similarity": f}, "completeness": {"gold_sessions_all_in_spans": full},
            "prefetch_latency_s": {"p95": p95}, "over_cap": over, "foreign_owner_turns": foreign}


def test_select_best_most_coverage_then_higher_floor_then_smaller_k():
    phases = {"off": _e(12, 0.58, 353), "k12_f50": _e(12, 0.5, 370), "k48_f50": _e(48, 0.5, 370),
              "k48_f00": _e(48, 0.0, 380, p95=0.5), "k24_f40": _e(24, 0.4, 375, over=1)}
    assert fl.select_best(phases)["selected"] == "k12_f50"
    phases["k12_f45"] = _e(12, 0.45, 371)
    assert fl.select_best(phases)["selected"] == "k12_f45"


def test_changed_qids_lists_only_changed_bytes():
    off = {"a": {"injected_sha256": "1"}, "b": {"injected_sha256": "2"}}
    ph = {"a": {"injected_sha256": "1"}, "b": {"injected_sha256": "3"}}
    assert fl.changed_qids(ph, off) == ["b"]
