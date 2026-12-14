"""Sprint 8: noise floor and the judged similarity-floor arm, aggregate only.

noise   Run 1 is the Sprint 3 V25 baseline answers (tiered_on). Run 2 is the same flag-off
        configuration answered again (arm noise_repeat) by the same answer model, both judged by
        gpt-4o-mini. Run 1 is also re-judged by gpt-4o-mini, which separates judge variance from
        answer variance. Reports flips, total deltas, per type, and the minimum detectable effect.
judged  The floor arm on the questions whose injected bytes it changed, against two flag-off
        references on the same questions: run 1 (the baseline, as in Sprints 5-7) and run 2 (the
        noise repeat). Decision 30 and a reading against the measured noise floor.

Ids, hashes, counts and dollars only: no answers, dataset text or owner ids.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path


def _jsonl(path) -> dict:
    out = {}
    for line in Path(path).read_text().splitlines():
        if line.strip():
            row = json.loads(line)
            out[row["question_id"]] = row
    return out


def _ok(row) -> bool:
    return bool(row.get("label_correct"))


def compare(a: dict, b: dict, qids) -> dict:
    """Paired comparison of two judged runs on qids: totals, flips and per-type counts."""
    ids = [q for q in qids if q in a and q in b]
    by_type: dict = {}
    up, down = [], []
    for q in ids:
        t = b[q].get("question_type") or a[q].get("question_type") or "unknown"
        e = by_type.setdefault(t, {"questions": 0, "a_correct": 0, "b_correct": 0, "a_wrong_b_right": 0, "a_right_b_wrong": 0})
        e["questions"] += 1
        e["a_correct"] += _ok(a[q])
        e["b_correct"] += _ok(b[q])
        if _ok(b[q]) and not _ok(a[q]):
            e["a_wrong_b_right"] += 1
            up.append(q)
        if _ok(a[q]) and not _ok(b[q]):
            e["a_right_b_wrong"] += 1
            down.append(q)
    for e in by_type.values():
        e["net"] = e["b_correct"] - e["a_correct"]
    a_n = sum(_ok(a[q]) for q in ids)
    b_n = sum(_ok(b[q]) for q in ids)
    return {"questions": len(ids), "a_correct": a_n, "b_correct": b_n, "net": b_n - a_n,
            "flips": {"a_wrong_b_right": len(up), "a_right_b_wrong": len(down), "total": len(up) + len(down)},
            "flip_rate": round((len(up) + len(down)) / len(ids), 4) if ids else None,
            "by_type": dict(sorted(by_type.items())),
            "flipped_question_ids": {"a_wrong_b_right": sorted(up), "a_right_b_wrong": sorted(down)}}


def mde(n: int, flip_rate: float, z: float = 1.96) -> float:
    """Smallest net change in correct answers on n re-answered questions that two identical runs
    exceed less than 5% of the time. Under no effect each question flips with probability
    flip_rate, in either direction with equal chance, so the net change has variance n * flip_rate."""
    return round(z * math.sqrt(max(n, 0) * max(flip_rate, 0.0)), 1)


def _hash(text) -> str:
    return hashlib.sha256((text or "").encode()).hexdigest()


def noise_summary(run1_trace: dict, run2_trace: dict, run1_mini: dict, run1_rejudge: dict, run2_mini: dict) -> dict:
    ids = sorted(q for q in run1_trace if q in run2_trace)
    same_bytes = [q for q in ids if run1_trace[q].get("injected_sha256") == run2_trace[q].get("injected_sha256")]
    same_answer = sum(1 for q in same_bytes if _hash(run1_trace[q].get("hypothesis")) == _hash(run2_trace[q].get("hypothesis")))
    judge_only = compare(run1_mini, run1_rejudge, same_bytes)
    full = compare(run1_mini, run2_mini, same_bytes)
    rate = full["flip_rate"] or 0.0
    return {
        "questions_in_both_runs": len(ids),
        "identical_injected_bytes": len(same_bytes),
        "identical_answer_text_among_identical_bytes": same_answer,
        "judge_only_run1_original_vs_run1_rejudge": judge_only,
        "run_to_run_run1_vs_run2": full,
        "run2_all_500_correct": sum(_ok(r) for r in run2_mini.values()),
        "run1_all_500_correct": sum(_ok(r) for r in run1_mini.values()),
        "minimum_detectable_effect_net_correct": {
            "rule": "1.96 * sqrt(n * flip_rate), flip_rate from run 1 vs run 2 on identical bytes",
            "n500": mde(500, rate), "n154": mde(154, rate), "n119": mde(119, rate), "n35": mde(35, rate)},
    }


def judged_summary(qids, on: dict, run1_off: dict, run2_off: dict, flip_rate: float) -> dict:
    vs1 = compare(run1_off, on, qids)
    vs2 = compare(run2_off, on, qids)
    n = vs1["questions"]
    m = mde(n, flip_rate)
    return {
        "questions": n,
        "vs_run1_baseline": vs1,
        "vs_run2_noise_repeat": vs2,
        "off_references_agree_net": compare(run1_off, run2_off, qids)["net"],
        "noise_floor": {"flip_rate": flip_rate, "mde_net_correct_at_this_n": m,
                        "net_vs_run1_exceeds_mde": abs(vs1["net"]) > m, "net_vs_run2_exceeds_mde": abs(vs2["net"]) > m},
        "decision_30": {
            "injected_but_wrong_gold_alternates": 0,
            "applies": "no: the floor arm renders no aggregate line or current/previous block (quantity_aggregate and "
                       "question_routing off), so the count is 0 by construction",
            "no_question_type_drop_vs_run1": all(v["net"] >= 0 for v in vs1["by_type"].values()),
            "no_question_type_drop_vs_run2": all(v["net"] >= 0 for v in vs2["by_type"].values()),
            "types_dropping_vs_run1": sorted(t for t, v in vs1["by_type"].items() if v["net"] < 0),
            "types_dropping_vs_run2": sorted(t for t, v in vs2["by_type"].items() if v["net"] < 0),
        },
    }


def _ledger_total(path) -> float:
    return round(float(json.loads(Path(path).read_text()).get("total_usd", 0.0)), 6)


def ledger_totals(paths) -> dict:
    """Ledger totals keyed by run directory and file name (two runs can share a ledger file name)."""
    return {f"{p.parent.parent.name}/{p.name}": _ledger_total(p) for p in paths}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    n = sub.add_parser("noise")
    for name in ("run1-trace", "run2-trace", "run1-mini", "run1-rejudge", "run2-mini", "out"):
        n.add_argument(f"--{name}", type=Path, required=True)
    n.add_argument("--ledgers", type=Path, nargs="+", required=True)
    n.add_argument("--git-sha", default="not recorded")
    j = sub.add_parser("judged")
    for name in ("qids", "on-trace", "on-judged", "run1-mini", "run2-mini", "noise-json", "free-exit-json", "out"):
        j.add_argument(f"--{name}", type=Path, required=True)
    j.add_argument("--arm", required=True)
    j.add_argument("--ledgers", type=Path, nargs="+", required=True)
    j.add_argument("--git-sha", default="not recorded")
    a = ap.parse_args(argv)
    ledgers = ledger_totals(a.ledgers)
    if a.cmd == "noise":
        res = noise_summary(_jsonl(a.run1_trace), _jsonl(a.run2_trace), _jsonl(a.run1_mini), _jsonl(a.run1_rejudge),
                            _jsonl(a.run2_mini))
        doc = {"what": "Sprint 8 noise floor: the flag-off baseline answered twice by anthropic/claude-sonnet-5 and judged by openai/gpt-4o-mini; run 1 also re-judged",
               "approved": "Ray, 2026-12-14 (estimate 2.33 USD, hard stop 3.00 USD)",
               "git_sha": a.git_sha,
               "run1": "Sprint 3 V25 baseline answers: artifacts/baseline-v25/lme_traces/tiered_on.jsonl, judged in tiered_on__judge-gpt-4o-mini.jsonl",
               "run2": "arm noise_repeat (identical configuration), answered 2026-12-14",
               **res,
               "spend_usd_from_ledgers": {**ledgers, "total": round(sum(ledgers.values()), 6), "hard_stop": 3.0},
               "notes": ["Labels compared are gpt-4o-mini in every run; the gpt-4o headline is not re-run here.",
                         "Run 1 answers were generated on 2026-12-08; the answer model endpoint may have changed since, which this design counts as noise."]}
    else:
        noise = json.loads(a.noise_json.read_text())
        rate = noise["run_to_run_run1_vs_run2"]["flip_rate"]
        qids = [x.strip() for x in a.qids.read_text().splitlines() if x.strip()]
        on_trace = _jsonl(a.on_trace)
        free = json.loads(a.free_exit_json.read_text())
        res = judged_summary(qids, _jsonl(a.on_judged), _jsonl(a.run1_mini), _jsonl(a.run2_mini), rate)
        sel = free["phases"].get(a.arm.replace("floor_", ""), {})
        doc = {"what": f"Sprint 8 judged similarity-floor arm {a.arm} vs flag off, only the questions whose injection it changed",
               "approved": "Ray, 2026-12-14 (estimate 1.93 USD, hard stop 5.00 USD)",
               "git_sha": a.git_sha,
               "config": sel.get("config"),
               "changed_questions": len(qids),
               "answer_model": sorted({r.get("model") for r in on_trace.values()}),
               "answer_failed": sum(1 for r in on_trace.values() if r.get("answer_failed")),
               **res,
               "all_500_projection_cheap_judge": {
                   "run1_off": noise["run1_all_500_correct"],
                   "on_projected_from_run1": noise["run1_all_500_correct"] + res["vs_run1_baseline"]["net"],
                   "run2_off": noise["run2_all_500_correct"],
                   "on_projected_from_run2": noise["run2_all_500_correct"] + res["vs_run2_noise_repeat"]["net"]},
               "spend_usd_from_ledgers": {**ledgers, "total": round(sum(ledgers.values()), 6), "hard_stop": 5.0},
               "notes": ["No model answers, dataset text, embeddings or owner ids in this file.",
                         "gpt-4o-mini judgments are not comparable with the gpt-4o headline baseline."]}
    a.out.write_text(json.dumps(doc, indent=2) + "\n")
    print(f"wrote {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
