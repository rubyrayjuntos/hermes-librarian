"""Recall-first packing exit, free (no answer model, no judge, no spend).

Ray (2026-12-14): stop using min_similarity as a hard reject; pack the top-k by score into the
1080-token budget. Variants over every ingested question on the reused *_eval database (V26-V27
applied by provider init for the run, restored to exact V25 afterwards), served defaults
otherwise (vector_k 12, tiered on, cap 1080, every flag off):

  old_main   current main: hits under min_similarity 0.58 deleted. Traced by lme_floor_exit.py
             phase "off" on the pre-change commit; loaded here with --old-main-trace.
  c_floor45  reference: the same hard floor at 0.45 (lme_floor_exit.py phase k12_f45 on the
             pre-change commit); loaded with --floor45-trace.
  a_score    this branch: no floor, the top-k packed by score (the #168 packer decides).
  b_tier     this branch plus a 0.58 tier: a below-floor hit gets a full span only when it
             displaces no above-floor span; otherwise it is offered as a pointer.

'summarize' writes one aggregate JSON (ids, hashes and numbers only) and applies the decision
rule fixed before the run (select_best).

  python3 lme_recall_first_exit.py run --phase a_score
  python3 lme_recall_first_exit.py summarize --out ../artifacts/committed/<file>.json \
      --old-main-trace <floor_off.jsonl> --floor45-trace <floor_k12_f45.jsonl> --failure-analysis <json>
"""
from __future__ import annotations

import argparse
import json
import os
import re
from pathlib import Path

import lme_adaptive_exit as ax
import lme_paths

PHASES = ("a_score", "b_tier")
VARIANTS = ("old_main", "c_floor45", "a_score", "b_tier")
PREFERENCE = {"a_score": 3, "b_tier": 2, "c_floor45": 1}
TIER_FLOOR = 0.58
P95_BUDGET_S = 0.3
_TAG_RE = re.compile(r"<span [^>]*>")
_ID_RE = re.compile(r'\bid="([^"]+)"')


def phase_config(phase: str) -> dict:
    if phase not in PHASES:
        raise ValueError(phase)
    return {
        "retrieval_mode": "vector", "question_routing": False, "hybrid_excerpts": False,
        "lexical_arm": False, "recency_rrf": False, "quantity_aggregate": False,
        "adaptive_k": False, "adaptive_k_max": 48, "adaptive_k_rule": "gap",
        "vector_k": 12, "min_similarity": 0.58,
    }


def trace_path(phase: str) -> Path:
    return lme_paths.TRACE_DIR / f"recall_{phase}.jsonl"


def full_span_ids(block: str) -> set:
    """Ids of the full (non-neighbor) spans of a rendered block."""
    out = set()
    for tag in _TAG_RE.findall(block or ""):
        if 'neighbor="true"' in tag:
            continue
        m = _ID_RE.search(tag)
        if m:
            out.add(m.group(1))
    return out


def tiered(orig, floor: float = TIER_FLOOR):
    """Variant b: wrap format_span_injection. Above-floor hits pack exactly as without the
    below-floor ones; the score-packed block (variant a) is kept only when every above-floor full
    span survives in it, otherwise the below-floor hits are offered as pointers only."""
    def render(spans, **kw):
        below = [it for it in spans if not it.get("pointer_only") and float(it.get("score") or 0.0) < floor]
        if not below:
            return orig(spans, **kw)
        above = [it for it in spans if it.get("pointer_only") or float(it.get("score") or 0.0) >= floor]
        mixed = orig(spans, **kw)
        if not above:
            return mixed
        base = orig(above, **kw)
        if full_span_ids(base) <= full_span_ids(mixed):
            return mixed
        return orig(above + [dict(it, pointer_only=True) for it in below], **kw)
    return render


def select_best(variants: dict) -> dict:
    """Decision rule fixed before the run. Candidates (a_score, b_tier, c_floor45): over_cap 0,
    foreign-owner turns 0, prefetch p95 at most P95_BUDGET_S, and no question whose span turn
    recall is lower than old_main. Best: most questions with every gold session in the spans;
    ties go to a_score, then b_tier, then c_floor45 (deletes nothing, then fewest mechanisms)."""
    cands = []
    for name, pref in PREFERENCE.items():
        e = variants.get(name)
        if not isinstance(e, dict):
            continue
        p95 = (e.get("prefetch_latency_s") or {}).get("p95")
        if e.get("over_cap") or e.get("foreign_owner_turns") or p95 is None or p95 > P95_BUDGET_S:
            continue
        if e.get("turn_recall_spans_down_vs_off", 1):
            continue
        cands.append((e["completeness"]["gold_sessions_all_in_spans"], pref, name))
    rule = " ".join(select_best.__doc__.split())
    if not cands:
        return {"selected": None, "rule": rule}
    best = max(cands)
    return {"selected": best[2], "gold_sessions_all_in_spans": best[0], "rule": rule}


def wrong_answer_completeness(rows_by_q: dict, failure_analysis: dict) -> dict:
    """Of the baseline wrong answers (the failure-analysis buckets), how many now have every gold
    session in the spans (and in spans or pointers), overall and per bucket."""
    buckets = (failure_analysis.get("result") or {}).get("buckets") or {}
    out: dict = {"by_bucket": {}}
    all_q: set = set()
    for name, b in buckets.items():
        qids = list(b.get("question_ids") or [])
        all_q.update(qids)
        out["by_bucket"][name] = _complete(rows_by_q, qids)
    out.update(_complete(rows_by_q, sorted(all_q)))
    return out


def _complete(rows_by_q: dict, qids: list) -> dict:
    rows = [rows_by_q[q] for q in qids if q in rows_by_q]
    return {"questions": len(qids), "traced": len(rows),
            "all_gold_in_spans": sum(1 for r in rows if r.get("evidence_session_recall") == 1.0),
            "all_gold_in_spans_or_pointers": sum(1 for r in rows if r.get("evidence_session_recall_with_pointers") == 1.0)}


def completeness_moves(rows_by_q: dict, old: dict) -> dict:
    """Questions that gained or lost every-gold-session coverage against old_main."""
    out = {}
    for key, label in (("evidence_session_recall", "spans"), ("evidence_session_recall_with_pointers", "spans_or_pointers")):
        common = [q for q in rows_by_q if q in old]
        out[f"all_gold_in_{label}_gained_vs_off"] = sum(
            1 for q in common if old[q].get(key) != 1.0 and rows_by_q[q].get(key) == 1.0)
        out[f"all_gold_in_{label}_lost_vs_off"] = sum(
            1 for q in common if old[q].get(key) == 1.0 and rows_by_q[q].get(key) != 1.0)
    return out


def summarize_rows(variants: dict, reference: dict, failure_analysis: dict) -> dict:
    old = variants.get("old_main") or {}
    out: dict = {}
    for name in VARIANTS:
        rows_by_q = variants.get(name)
        if not rows_by_q:
            out[name] = "not run"
            continue
        rows = list(rows_by_q.values())
        by_type = ax._group(rows_by_q, lambda q, r: r.get("question_type") or "unknown")
        entry: dict = {
            "completeness": ax.completeness(rows),
            "completeness_by_type": {t: ax.completeness(list(g.values())) for t, g in sorted(by_type.items())},
            "over_cap": sum(1 for r in rows if r.get("injected_tokens", 0) > r.get("token_cap", 0)),
            "max_injected_tokens": max((r.get("injected_tokens", 0) for r in rows), default=0),
            "foreign_owner_turns": sum(int(r.get("foreign_owner_turns") or 0) for r in rows),
            "empty_injections": sum(1 for r in rows if not r.get("injected_chars")),
            "prefetch_latency_s": {"p50": ax._pct([r.get("prefetch_latency_s") for r in rows], 0.5),
                                   "p95": ax._pct([r.get("prefetch_latency_s") for r in rows], 0.95)},
            "baseline_wrong_answers": wrong_answer_completeness(rows_by_q, failure_analysis),
        }
        if name == "old_main":
            common = [q for q in rows_by_q if q in reference]
            entry["reference_compared"] = len(common)
            entry["reference_identical"] = sum(
                1 for q in common if rows_by_q[q]["injected_sha256"] == reference[q].get("injected_sha256"))
        else:
            entry.update(ax._vs_off(rows_by_q, old))
            entry.update(completeness_moves(rows_by_q, old))
            entry["vs_old_main_by_type"] = {t: ax._vs_off(g, old) for t, g in sorted(by_type.items())}
        out[name] = entry
    return out


def run(phase: str, limit: int | None) -> None:
    if phase == "b_tier":
        import hermes_librarian.provider_helpers as ph
        ph.format_span_injection = tiered(ph.format_span_injection)
    ax.PHASES = PHASES
    ax.phase_config = phase_config
    ax._trace_path = trace_path
    ax.run(phase, limit)


def summarize(out: Path, old_main: Path, floor45: Path, ref_trace, failure: Path, git_sha: str) -> None:
    variants = {"old_main": ax._load_jsonl(old_main), "c_floor45": ax._load_jsonl(floor45)}
    variants.update({p: ax._load_jsonl(trace_path(p)) for p in PHASES})
    reference = ax._load_jsonl(ref_trace) if ref_trace and str(ref_trace) else {}
    fa = json.loads(Path(failure).read_text())
    summary = summarize_rows(variants, reference, fa)
    sel = select_best(summary)
    doc = {
        "what": "Recall-first packing vs current main, retrieval only (free)",
        "git_sha": git_sha,
        "machine": os.environ.get("LME_MACHINE", "not recorded"),
        "database": "reused *_eval database (V26-V27 applied for the run, restored to exact V25 afterwards)",
        "inputs": {"old_main_trace": Path(old_main).name, "floor45_trace": Path(floor45).name,
                   "failure_analysis": Path(failure).name},
        "defaults_changed": "vector-mode prefetch and memory_search no longer drop hits under min_similarity",
        "variants": summary,
        "selection": sel,
        "spend_usd": 0,
        "notes": ["Traces hold question ids, turn ids, hashes and numbers only; no dataset text, no owner ids.",
                  "Turn recall compares the first 120 characters of a gold has_answer turn with the injected turns.",
                  "turn_recall_*_vs_off fields compare against old_main.",
                  "baseline_wrong_answers uses the 169 gpt-4o-judged wrong answers of the failure analysis."],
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
    s.add_argument("--old-main-trace", type=Path, required=True)
    s.add_argument("--floor45-trace", type=Path, required=True)
    s.add_argument("--failure-analysis", type=Path, required=True)
    s.add_argument("--reference-trace", type=Path, default=Path(os.environ.get("LME_REFERENCE_TRACE", "")))
    s.add_argument("--git-sha", default="not recorded")
    args = ap.parse_args(argv)
    if args.cmd == "run":
        run(args.phase, args.limit)
    else:
        summarize(args.out, args.old_main_trace, args.floor45_trace, args.reference_trace,
                  args.failure_analysis, args.git_sha)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
