"""Sprint 8b: free cap sweep on recall-first main (no answer model, no judge, no spend).

Phases over every ingested question on the reused *_eval database (V26-V27 applied by provider
init for the run, restored to exact V25 afterwards). Everything is the served recall-first default
(vector_k 12, no similarity floor in vector mode, tiered on, full_span_cap 4, pointer_cap 15,
pointer_token_budget 300, every flag off); only the injection cap changes:

  cap_1080   the served cap (max_tokens 1200)
  cap_2000   cap 2000, raised in-process only (scripts/eval_sweep_arms.install_injection_cap)
  cap_4000   cap 4000, the same way

'summarize' writes one aggregate JSON (ids, hashes and numbers only) with the recall-first exit
metrics per phase and per question type, compared with cap_1080.

  python3 lme_cap_sweep_exit.py run --phase cap_2000
  python3 lme_cap_sweep_exit.py summarize --out ../artifacts/committed/<file>.json --failure-analysis <json>
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

import lme_adaptive_exit as ax
import lme_paths

PHASES = ("cap_1080", "cap_2000", "cap_4000")
CAPS = {"cap_1080": 1080, "cap_2000": 2000, "cap_4000": 4000}


def _arms():
    from scripts import eval_sweep_arms

    return eval_sweep_arms


def phase_config(phase: str) -> dict:
    if phase not in PHASES:
        raise ValueError(phase)
    cap = CAPS[phase]
    max_tokens = 1200 if cap == 1080 else _arms().max_tokens_for_cap(cap)
    return {
        "retrieval_mode": "vector", "question_routing": False, "hybrid_excerpts": False,
        "lexical_arm": False, "recency_rrf": False, "quantity_aggregate": False,
        "adaptive_k": False, "adaptive_k_max": 48, "adaptive_k_rule": "gap",
        "vector_k": 12, "min_similarity": 0.58, "max_tokens": max_tokens,
    }


def install_cap(phase: str):
    """Raise the injection hard cap in this process for a raised-cap phase; return the restore."""
    from hermes_librarian import tokens

    if CAPS[phase] == 1080:
        return lambda: None
    return _arms().install_injection_cap(tokens, CAPS[phase])


def trace_path(phase: str) -> Path:
    return lme_paths.TRACE_DIR / f"capsweep_{phase}.jsonl"


def summarize_rows(phases: dict, failure_analysis: dict) -> dict:
    import lme_recall_first_exit as rf

    base = phases.get("cap_1080") or {}
    out: dict = {}
    for phase in PHASES:
        rows_by_q = phases.get(phase)
        if not rows_by_q:
            out[phase] = "not run"
            continue
        rows = list(rows_by_q.values())
        by_type = ax._group(rows_by_q, lambda q, r: r.get("question_type") or "unknown")
        entry: dict = {
            "injection_cap": CAPS[phase],
            "completeness": ax.completeness(rows),
            "completeness_by_type": {t: ax.completeness(list(g.values())) for t, g in sorted(by_type.items())},
            "over_cap": sum(1 for r in rows if r.get("injected_tokens", 0) > r.get("token_cap", 0)),
            "max_injected_tokens": max((r.get("injected_tokens", 0) for r in rows), default=0),
            "foreign_owner_turns": sum(int(r.get("foreign_owner_turns") or 0) for r in rows),
            "empty_injections": sum(1 for r in rows if not r.get("injected_chars")),
            "prefetch_latency_s": {"p50": ax._pct([r.get("prefetch_latency_s") for r in rows], 0.5),
                                   "p95": ax._pct([r.get("prefetch_latency_s") for r in rows], 0.95)},
            "baseline_wrong_answers": rf.wrong_answer_completeness(rows_by_q, failure_analysis),
        }
        if phase != "cap_1080":
            entry.update(ax._vs_off(rows_by_q, base))
            entry.update(rf.completeness_moves(rows_by_q, base))
            entry["vs_cap_1080_by_type"] = {t: ax._vs_off(g, base) for t, g in sorted(by_type.items())}
        out[phase] = entry
    return out


def run(phase: str, limit: int | None) -> None:
    restore = install_cap(phase)
    try:
        ax.PHASES = PHASES
        ax.phase_config = phase_config
        ax._trace_path = trace_path
        ax.run(phase, limit)
    finally:
        restore()


def summarize(out: Path, failure: Path, ref_trace, git_sha: str) -> None:
    phases = {p: ax._load_jsonl(trace_path(p)) for p in PHASES}
    fa = json.loads(Path(failure).read_text())
    summary = summarize_rows(phases, fa)
    ref = ax._load_jsonl(ref_trace) if ref_trace and str(ref_trace) else {}
    base = phases.get("cap_1080") or {}
    common = [q for q in base if q in ref]
    doc = {
        "what": "Sprint 8b free cap sweep on recall-first main, retrieval only (no model calls)",
        "git_sha": git_sha,
        "machine": os.environ.get("LME_MACHINE", "not recorded"),
        "database": "reused *_eval database (V26-V27 applied for the run, restored to exact V25 afterwards)",
        "defaults_changed": False,
        "inputs": {"failure_analysis": Path(failure).name,
                   "cap_1080_reference_trace": Path(ref_trace).name if ref_trace and str(ref_trace) else None},
        "cap_1080_vs_recall_first_exit": {"compared": len(common), "identical_injected_sha256": sum(
            1 for q in common if base[q]["injected_sha256"] == ref[q].get("injected_sha256"))},
        "phases": summary,
        "spend_usd": 0,
        "notes": ["Traces hold question ids, turn ids, hashes and numbers only; no dataset text, no owner ids.",
                  "Raised caps are installed in the eval process only; the served cap stays 1080.",
                  "full_span_cap 4, pointer_cap 15 and pointer_token_budget 300 are unchanged in every phase.",
                  "*_vs_off fields compare against cap_1080.",
                  "baseline_wrong_answers uses the 169 gpt-4o-judged wrong answers of the Sprint 8 failure analysis."],
    }
    Path(out).write_text(json.dumps(doc, indent=2) + "\n")
    print(f"wrote {out}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--phase", choices=PHASES, required=True)
    r.add_argument("--limit", type=int, default=None)
    s = sub.add_parser("summarize")
    s.add_argument("--out", type=Path, required=True)
    s.add_argument("--failure-analysis", type=Path, required=True)
    s.add_argument("--reference-trace", type=Path, default=None)
    s.add_argument("--git-sha", default="not recorded")
    args = ap.parse_args(argv)
    if args.cmd == "run":
        run(args.phase, args.limit)
    else:
        summarize(args.out, args.failure_analysis, args.reference_trace, args.git_sha)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
