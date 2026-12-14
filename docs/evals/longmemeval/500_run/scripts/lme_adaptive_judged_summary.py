"""Sprint 7 judged summary: adaptive_sessions on vs flag off, aggregate only.

Inputs (all local, none committed): the on-arm answer trace and judgments written by
lme_generate_tiered.py / lme_judge.py (--arm adaptive_sessions), the flag-off judgments of the
Sprint 3 V25 baseline (same cheap judge), the free-exit traces. Output holds ids, counts and
dollars only: no answers, no raw text, no owner ids.

  python3 lme_adaptive_judged_summary.py --on-trace ... --on-judged ... --off-judged ... \
      --exit-off-trace ... --exit-on-trace ... --qids ... --out ../artifacts/committed/<file>.json
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path


def _jsonl(path) -> dict:
    out = {}
    for line in Path(path).read_text().splitlines():
        if line.strip():
            row = json.loads(line)
            out[row["question_id"]] = row
    return out


def summarize(qids, off_judged: dict, on_judged: dict, on_trace: dict, exit_on: dict, exit_off: dict) -> dict:
    """Counts only. off/on_judged map question_id -> judged row; traces map question_id -> trace row."""
    ids = [q for q in qids if q in on_judged and q in off_judged]
    by_type: dict = {}
    flips_up, flips_down = [], []
    for q in ids:
        t = on_judged[q].get("question_type") or "unknown"
        e = by_type.setdefault(t, {"questions": 0, "flag_off_correct": 0, "flag_on_correct": 0,
                                   "off_wrong_on_right": 0, "off_right_on_wrong": 0})
        off_ok, on_ok = bool(off_judged[q]["label_correct"]), bool(on_judged[q]["label_correct"])
        e["questions"] += 1
        e["flag_off_correct"] += off_ok
        e["flag_on_correct"] += on_ok
        if on_ok and not off_ok:
            e["off_wrong_on_right"] += 1
            flips_up.append(q)
        if off_ok and not on_ok:
            e["off_right_on_wrong"] += 1
            flips_down.append(q)
    for e in by_type.values():
        e["net"] = e["flag_on_correct"] - e["flag_off_correct"]
    off_ok_n = sum(bool(off_judged[q]["label_correct"]) for q in ids)
    on_ok_n = sum(bool(on_judged[q]["label_correct"]) for q in ids)
    matches = sum(1 for q in ids if q in exit_on and on_trace.get(q, {}).get("injected_sha256") == exit_on[q].get("injected_sha256"))
    new_ptrs = {q: len(set(exit_on[q].get("pointer_turn_ids") or []) -
                       (set(exit_off[q].get("pointer_turn_ids") or []) | set(exit_off[q].get("injected_turn_ids") or [])))
                for q in ids if q in exit_on and q in exit_off}
    failed = sum(1 for q in ids if on_trace.get(q, {}).get("answer_failed") or on_judged[q].get("answer_failed"))
    return {
        "questions": len(ids),
        "flag_off_correct": off_ok_n,
        "flag_on_correct": on_ok_n,
        "net_change": on_ok_n - off_ok_n,
        "flips": {"off_wrong_on_right": len(flips_up), "off_right_on_wrong": len(flips_down)},
        "by_type": dict(sorted(by_type.items())),
        "answer_failed": failed,
        "injection_matches_free_exit_trace": matches,
        "questions_with_new_pointers": sum(1 for v in new_ptrs.values() if v > 0),
        "right_to_wrong_flips_with_new_pointers": sum(1 for q in flips_down if new_ptrs.get(q, 0) > 0),
        "right_to_wrong_flips_without_new_pointers": sum(1 for q in flips_down if new_ptrs.get(q, 0) == 0),
        "off_wrong_on_right_with_new_pointers": sum(1 for q in flips_up if new_ptrs.get(q, 0) > 0),
        "flipped_question_ids": {"off_wrong_on_right": sorted(flips_up), "off_right_on_wrong": sorted(flips_down)},
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    for name in ("on-trace", "on-judged", "off-judged", "exit-off-trace", "exit-on-trace", "qids", "out"):
        ap.add_argument(f"--{name}", type=Path, required=True)
    ap.add_argument("--answer-usd", type=float, required=True)
    ap.add_argument("--judge-usd", type=float, required=True)
    ap.add_argument("--git-sha", default="not recorded")
    a = ap.parse_args(argv)
    qids = [x.strip() for x in a.qids.read_text().splitlines() if x.strip()]
    off_all = _jsonl(a.off_judged)
    res = summarize(qids, off_all, _jsonl(a.on_judged), _jsonl(a.on_trace), _jsonl(a.exit_on_trace),
                    _jsonl(a.exit_off_trace))
    on_rows = _jsonl(a.on_judged)
    models = sorted({r.get("judge_model") for r in on_rows.values()})
    ans = sorted({r.get("model") for r in _jsonl(a.on_trace).values()})
    off_total = sum(bool(r["label_correct"]) for r in off_all.values())
    doc = {
        "what": "Sprint 7 judged run: adaptive_k (rule sessions) on vs flag off, only the questions whose injection the arm changed",
        "approved": "Ray, 2026-12-13 9:00 PM CT (about $0.68, hard stop at $1.00; sessions arm only, no gap arm, no off redo)",
        "git_sha": a.git_sha,
        "answer_model": ans,
        "judge_model": models,
        "flag_off_source": "Sprint 3 V25 baseline answers (tiered_on) judged by the same cheap judge: artifacts/baseline-v25/lme_judged/tiered_on__judge-gpt-4o-mini.jsonl; reused, not redone",
        **res,
        "all_500_with_cheap_judge": {
            "flag_off": off_total,
            "flag_on_projected": off_total + res["net_change"],
            "note": "flag on projected = flag-off judgments on the unchanged questions (same injected bytes) plus the re-answered ones",
        },
        "decision_30": {
            "injected_but_wrong_gold_alternates": 0,
            "applies": "no: adaptive_k renders no aggregate line or current/previous block; quantity_aggregate and question_routing are off in this arm, so the count of such lines is 0 by construction",
            "right_to_wrong_flips": res["flips"]["off_right_on_wrong"],
            "no_question_type_drop": all(v["net"] >= 0 for v in res["by_type"].values()),
        },
        "spend_usd": {"answer": a.answer_usd, "judge": a.judge_usd, "total": round(a.answer_usd + a.judge_usd, 6),
                      "caps": {"answer": 0.8, "judge": 0.1, "hard_stop_total": 1.0}},
        "notes": ["No model answers, dataset text, embeddings or owner ids in this file.",
                  "gpt-4o-mini judgments are not comparable with the gpt-4o headline baseline."],
    }
    a.out.write_text(json.dumps(doc, indent=2) + "\n")
    print(f"wrote {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
