"""Sprint 8: the similarity-floor ladder, free (no answer model, no judge, no spend).

Phases over every ingested question on the reused *_eval database (V26-V27 applied by provider
init for the run, restored to exact V25 afterwards):
  off          the served defaults (vector_k 12, min_similarity 0.58), every flag off.
  k<K>_f<FF>   vector_k K in (12, 24, 48) and min_similarity 0.FF in (0.55, 0.50, 0.45, 0.40, 0.00);
               every flag off, tiered on, cap 1080. Config only: no default changes.

'summarize' writes one committed JSON with, per phase and per question type, gold-session coverage
(spans; spans or pointers), mean turn recall, changed injections and turn recall up/down against
off, mean tokens, over_cap, foreign-owner turns and prefetch p50/p95, and applies the selection
rule fixed before the run (select_best). Traces hold ids, hashes and numbers only.

  python3 lme_floor_exit.py run --phase k12_f50
  python3 lme_floor_exit.py summarize --out ../artifacts/committed/<file>.json
"""
from __future__ import annotations

import argparse
import json
import os
import re
from pathlib import Path

import lme_adaptive_exit as ax
import lme_paths

LADDER_K = (12, 24, 48)
LADDER_F = (0.55, 0.5, 0.45, 0.4, 0.0)
PHASES = ("off",) + tuple(f"k{k}_f{int(round(f * 100)):02d}" for k in LADDER_K for f in LADDER_F)
P95_BUDGET_S = 0.3
_PHASE_RE = re.compile(r"^k(\d+)_f(\d\d)$")


def phase_config(phase: str) -> dict:
    if phase not in PHASES:
        raise ValueError(phase)
    k, f = 12, 0.58
    m = _PHASE_RE.match(phase)
    if m:
        k, f = int(m.group(1)), int(m.group(2)) / 100
    return {
        "retrieval_mode": "vector",
        "question_routing": False,
        "hybrid_excerpts": False,
        "lexical_arm": False,
        "recency_rrf": False,
        "quantity_aggregate": False,
        "adaptive_k": False,
        "adaptive_k_max": 48,
        "adaptive_k_rule": "gap",
        "vector_k": k,
        "min_similarity": f,
    }


def trace_path(phase: str) -> Path:
    return lme_paths.TRACE_DIR / f"floor_{phase}.jsonl"


def select_best(phases: dict) -> dict:
    """The rule fixed before the run. Candidates: over_cap 0, foreign-owner turns 0, prefetch p95 at
    most P95_BUDGET_S. Best: most questions with every gold session in the spans; ties go to the
    higher floor, then the smaller k (fewer changed questions)."""
    cands = []
    for name, e in phases.items():
        if name == "off" or not isinstance(e, dict):
            continue
        p95 = (e.get("prefetch_latency_s") or {}).get("p95")
        if e.get("over_cap") or e.get("foreign_owner_turns") or p95 is None or p95 > P95_BUDGET_S:
            continue
        cfg = e["config"]
        cands.append((e["completeness"]["gold_sessions_all_in_spans"], cfg["min_similarity"], -cfg["vector_k"], name))
    if not cands:
        return {"selected": None, "rule": select_best.__doc__}
    best = max(cands)
    return {"selected": best[3], "gold_sessions_all_in_spans": best[0], "rule": " ".join(select_best.__doc__.split())}


def summarize_rows(phases: dict, reference: dict) -> dict:
    off = phases.get("off") or {}
    out: dict = {}
    for phase in PHASES:
        rows_by_q = phases.get(phase)
        if not rows_by_q:
            out[phase] = "not run"
            continue
        rows = list(rows_by_q.values())
        by_type = ax._group(rows_by_q, lambda q, r: r.get("question_type") or "unknown")
        entry: dict = {
            "config": phase_config(phase),
            "completeness": ax.completeness(rows),
            "completeness_by_type": {t: ax.completeness(list(g.values())) for t, g in by_type.items()},
            "over_cap": sum(1 for r in rows if r.get("injected_tokens", 0) > r.get("token_cap", 0)),
            "max_injected_tokens": max((r.get("injected_tokens", 0) for r in rows), default=0),
            "foreign_owner_turns": sum(int(r.get("foreign_owner_turns") or 0) for r in rows),
            "empty_injections": sum(1 for r in rows if not r.get("injected_chars")),
            "prefetch_latency_s": {"p50": ax._pct([r.get("prefetch_latency_s") for r in rows], 0.5),
                                   "p95": ax._pct([r.get("prefetch_latency_s") for r in rows], 0.95)},
        }
        if phase == "off":
            common = [q for q in rows_by_q if q in reference]
            entry["reference_compared"] = len(common)
            entry["reference_identical"] = sum(
                1 for q in common if rows_by_q[q]["injected_sha256"] == reference[q].get("injected_sha256"))
        else:
            entry.update(ax._vs_off(rows_by_q, off))
            entry["vs_off_by_type"] = {t: ax._vs_off(g, off) for t, g in by_type.items()}
        out[phase] = entry
    return out


def changed_qids(phase_rows: dict, off_rows: dict) -> list[str]:
    """Question ids whose injected bytes differ from off (the judged run answers only these)."""
    return sorted(q for q, r in phase_rows.items() if q in off_rows and r["injected_sha256"] != off_rows[q]["injected_sha256"])


def run(phase: str, limit: int | None) -> None:
    ax.PHASES = PHASES
    ax.phase_config = phase_config
    ax._trace_path = trace_path
    ax.run(phase, limit)


def summarize(out: Path, ref_trace, git_sha: str, qids_out: Path | None) -> None:
    phases = {p: ax._load_jsonl(trace_path(p)) for p in PHASES}
    reference = ax._load_jsonl(ref_trace) if ref_trace and str(ref_trace) else {}
    summary = summarize_rows(phases, reference)
    sel = select_best(summary)
    if sel.get("selected") and qids_out:
        qids = changed_qids(phases[sel["selected"]], phases["off"])
        Path(qids_out).write_text("\n".join(qids) + "\n")
        sel["changed_questions"] = len(qids)
    doc = {
        "what": "Sprint 8 similarity-floor ladder vs flag off, retrieval only (free)",
        "git_sha": git_sha,
        "machine": os.environ.get("LME_MACHINE", "not recorded"),
        "database": "reused *_eval database (V26-V27 applied for the run, restored to exact V25 afterwards)",
        "defaults_changed": False,
        "phases": summary,
        "selection": sel,
        "spend_usd": 0,
        "notes": ["Traces hold question ids, turn ids, hashes and numbers only; no dataset text, no owner ids.",
                  "Turn recall compares the first 120 characters of a gold has_answer turn with the injected turns."],
    }
    Path(out).write_text(json.dumps(doc, indent=2) + "\n")
    print(f"wrote {out}; selected {sel.get('selected')}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--phase", choices=PHASES, required=True)
    r.add_argument("--limit", type=int, default=None)
    s = sub.add_parser("summarize")
    s.add_argument("--out", type=Path, required=True)
    s.add_argument("--reference-trace", type=Path, default=Path(os.environ.get("LME_REFERENCE_TRACE", "")))
    s.add_argument("--git-sha", default="not recorded")
    s.add_argument("--qids-out", type=Path, default=None)
    args = ap.parse_args(argv)
    if args.cmd == "run":
        run(args.phase, args.limit)
    else:
        summarize(args.out, args.reference_trace, args.git_sha, args.qids_out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
