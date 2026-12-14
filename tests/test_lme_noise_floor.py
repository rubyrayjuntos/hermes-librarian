"""Sprint 8: noise-floor and judged-floor summaries (no database)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "docs/evals/longmemeval/500_run/scripts"))

import lme_noise_floor as nf  # noqa: E402


def _j(**labels):
    return {q: {"label_correct": ok, "question_type": "multi-session"} for q, ok in labels.items()}


def test_compare_counts_flips_both_ways():
    a = _j(x=True, y=False, z=True)
    b = _j(x=False, y=True, z=True)
    out = nf.compare(a, b, ["x", "y", "z"])
    assert out["flips"] == {"a_wrong_b_right": 1, "a_right_b_wrong": 1, "total": 2}
    assert out["net"] == 0 and out["flip_rate"] == round(2 / 3, 4)
    assert out["by_type"]["multi-session"]["net"] == 0


def test_mde_scales_with_sqrt_n_times_rate():
    assert nf.mde(500, 0.1) == round(1.96 * (50 ** 0.5), 1)
    assert nf.mde(0, 0.1) == 0.0


def test_noise_summary_uses_only_identical_bytes_and_carries_no_text():
    t1 = {"x": {"injected_sha256": "1", "hypothesis": "a"}, "y": {"injected_sha256": "2", "hypothesis": "b"}}
    t2 = {"x": {"injected_sha256": "1", "hypothesis": "a"}, "y": {"injected_sha256": "9", "hypothesis": "c"}}
    m1 = _j(x=True, y=True)
    out = nf.noise_summary(t1, t2, m1, _j(x=True, y=True), _j(x=False, y=False))
    assert out["identical_injected_bytes"] == 1
    assert out["identical_answer_text_among_identical_bytes"] == 1
    assert out["run_to_run_run1_vs_run2"]["questions"] == 1
    assert "hypothesis" not in json.dumps(out)


def test_judged_summary_reads_against_both_references_and_decision_30():
    on = _j(x=True, y=True, z=False)
    r1 = _j(x=False, y=True, z=True)
    r2 = _j(x=False, y=True, z=False)
    out = nf.judged_summary(["x", "y", "z"], on, r1, r2, 0.1)
    assert out["vs_run1_baseline"]["net"] == 0 and out["vs_run2_noise_repeat"]["net"] == 1
    assert out["decision_30"]["no_question_type_drop_vs_run2"] is True
    assert out["noise_floor"]["mde_net_correct_at_this_n"] == nf.mde(3, 0.1)


def test_ledger_keys_keep_two_ledgers_with_the_same_file_name(tmp_path):
    a = tmp_path / "noise" / "lme_ledgers"
    b = tmp_path / "rejudge" / "lme_ledgers"
    a.mkdir(parents=True)
    b.mkdir(parents=True)
    (a / "judge.json").write_text(json.dumps({"total_usd": 0.01}))
    (b / "judge.json").write_text(json.dumps({"total_usd": 0.02}))
    out = nf.ledger_totals([a / "judge.json", b / "judge.json"])
    assert out == {"noise/judge.json": 0.01, "rejudge/judge.json": 0.02}
