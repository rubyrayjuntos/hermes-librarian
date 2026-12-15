"""More, shorter full spans inside the served 1080-token cap: free eval-only arm (no model calls).

Candidates hold 0.847 of gold turns on recall-first main, but the spans hold 0.735: about 5 points
render only as 140-character pointers and about 5 points fit nowhere (4 full spans, a 300-token
pointer budget). This arm tests whether rendering each full span as a shorter match window, with more
full-span slots, puts more gold turns in the spans without pushing answers out of the window.

Nothing here ships. The width is changed only inside this eval process, by wrapping
provider_helpers._span_tag so a full span (never a neighbour) renders `width` characters instead of
600; at width 600 the wrapper is byte-identical (tested). full_span_cap is an existing config field.

Every phase is today's main: recall-first packing, span_window match, vector_k 12, cap 1080,
pointer_cap 15, pointer_token_budget 300; only the width and full_span_cap change:

  base      600 chars, 4 full spans  (main)
  w300_f4   300 chars, 4 full spans  (shorter window only)
  w300_f6   300 chars, 6 full spans
  w300_f8   300 chars, 8 full spans
  w400_f6   400 chars, 6 full spans   (round 2, after round 1 failed; same rule)
  w450_f6   450 chars, 6 full spans
  w400_f8   400 chars, 8 full spans

The decision rule (RULE, fixed before the run, Ray 2026-12-14) is evaluated per arm by 'summarize'.

  python3 lme_span_width_exit.py run --phase base     # then w300_f4, w300_f6, w300_f8 (round 2: w400_f6, w450_f6, w400_f8)
  python3 lme_span_width_exit.py summarize --out ../artifacts/committed/<date>-span-width-exit.json \\
      --reader-triage ../artifacts/committed/2026-12-14-sprint8b-reader-triage.json [--reference-trace <main trace>]
"""
from __future__ import annotations

import argparse
import json
import sys
from contextlib import contextmanager
from pathlib import Path

import lme_paths

lme_paths.ensure_import_paths()
if str(lme_paths.REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(lme_paths.REPO_ROOT))

ARMS: dict[str, dict] = {
    "base": {"width": 600, "full_span_cap": 4},
    "w300_f4": {"width": 300, "full_span_cap": 4},
    "w300_f6": {"width": 300, "full_span_cap": 6},
    "w300_f8": {"width": 300, "full_span_cap": 8},
    # Round 2 (added 2026-12-15 after round 1 failed r3/r2 only; same RULE, unchanged): wider windows
    # keep more answers visible, aimed at the 11 answers w300_f6/f8 pushed out of the window.
    "w400_f6": {"width": 400, "full_span_cap": 6},
    "w450_f6": {"width": 450, "full_span_cap": 6},
    "w400_f8": {"width": 400, "full_span_cap": 8},
}

RULE = {
    "compared_against": "base = today's main (recall-first packing, span_window match, 600 chars, 4 full spans)",
    "r1_all_gold_turns_in_spans_net_min": 10,
    "r2_mean_turn_recall_spans": "goes up overall; no question type's mean drops by more than 0.01",
    "r2_type_drop_max": 0.01,
    # Amendment (Ray, 2026-12-15, after round 1 and before round 2 was summarized): only
    # single-session-preference may drop more than 0.01, up to 0.05, because Hermes' own per-profile memory
    # is where personalization is meant to live (a design reason, not measured). Every other type keeps 0.01.
    "r2_type_drop_exempt": {"single-session-preference": 0.05},
    "r3_past_window": "of the 12 answer_past_600_char_span_window questions, at least as many have the answer in a "
                      "rendered window as base; across all 500, at most 2 questions lose an answer from the window",
    "r3_all_lost_max": 2,
    "r4_hygiene": "over_cap 0, empty injections 0, foreign-owner turns 0, prefetch p95 rises by at most 0.05 s",
    "r4_p95_rise_max_s": 0.05,
    "after_pass": "a judged run costs money: ask Ray before running it",
}

# Per-question probe structures (lists or objects under these keys) and text fields (strings under
# these keys) must not reach a committed file. A string under a structure key (a definition) is fine.
_FORBIDDEN_STRUCTURES = {"candidates", "gold_sessions", "gold_turn_ids", "owner_map"}
_FORBIDDEN_TEXT = {"question", "answer", "owner", "agent_identity", "dsn"}


def assert_aggregate_only(obj) -> None:
    """Raise if a committed file would carry raw text, owner data or per-question probe fields."""
    from scripts.eval_answer_only import RAW_TEXT_KEYS

    if isinstance(obj, dict):
        for key, value in obj.items():
            if key in _FORBIDDEN_STRUCTURES and isinstance(value, (list, dict)):
                raise ValueError(f"refusing per-question field {key!r} in a committed file")
            if key in (RAW_TEXT_KEYS | _FORBIDDEN_TEXT) and isinstance(value, str) and value.strip():
                raise ValueError(f"refusing text field {key!r} in a committed file")
            assert_aggregate_only(value)
    elif isinstance(obj, list):
        for item in obj:
            assert_aggregate_only(item)


def phase_flags(phase: str) -> dict:
    import lme_sprint9_exit as s9

    cfg = s9.phase_config("base")
    cfg["span_window"] = "match"  # main's default since 2026-12-14
    cfg["full_span_cap"] = int(ARMS[phase]["full_span_cap"])
    return cfg


def trace_path(phase: str) -> Path:
    return lme_paths.TRACE_DIR / f"span_width_{phase}.jsonl"


@contextmanager
def span_width(width: int):
    """Inside the block, a full span renders `width` characters (its match window); neighbours and
    every other caller keep their own width. Restores the original renderer and the s9 window."""
    import lme_sprint9_exit as s9

    import hermes_librarian.provider_helpers as ph

    original, old_window = ph._span_tag, s9.WINDOW

    def tag(item, *, neighbor=False, body_chars=600, match_query=None):
        if not neighbor:  # every full span, whatever span_chars the config passes
            body_chars = int(width)
        return original(item, neighbor=neighbor, body_chars=body_chars, match_query=match_query)

    ph._span_tag = tag
    s9.WINDOW = int(width)  # the answer-in-rendered-window check renders the same width
    try:
        yield
    finally:
        ph._span_tag = original
        s9.WINDOW = old_window


def run(phase: str, limit: int | None) -> None:
    import lme_sprint9_exit as s9
    from scripts.eval_answer_only import validate_harness_dsn

    from hermes_librarian.config import load_config

    validate_harness_dsn(load_config().dsn)  # before provider init, which applies migrations
    with span_width(ARMS[phase]["width"]):
        s9.run(phase, limit, flags=phase_flags(phase), path=trace_path(phase))


def default_flags() -> dict:
    """main's flags with full_span_cap and span_chars left to the config defaults (no width wrapper)."""
    cfg = phase_flags("base")
    del cfg["full_span_cap"]
    return cfg


def default_check(limit: int | None) -> dict:
    """Free: trace prefetch with the shipped defaults (no wrapper) and count blocks byte-identical to the
    judged w400_f8 arm (span_width_w400_f8.jsonl). All identical means the default ships what was judged."""
    import lme_sprint9_exit as s9
    from scripts.eval_answer_only import validate_harness_dsn

    from hermes_librarian.config import HermesLibrarianConfig, load_config

    cfg = load_config()
    validate_harness_dsn(cfg.dsn)  # before provider init, which applies migrations
    print(f"default_check: config full_span_cap {cfg.full_span_cap}, span_chars {cfg.span_chars} "
          f"(code defaults {HermesLibrarianConfig().full_span_cap}, {HermesLibrarianConfig().span_chars})", flush=True)
    old_window = s9.WINDOW
    s9.WINDOW = int(cfg.span_chars)
    try:
        s9.run("default", limit, flags=default_flags(), path=trace_path("default"))
    finally:
        s9.WINDOW = old_window
    result = compare_sha(_load(trace_path("default")), _load(trace_path("w400_f8")))
    print(f"default_check: {json.dumps(result)}", flush=True)
    return result


def compare_sha(a: dict, b: dict) -> dict:
    common = [q for q in a if q in b]
    same = sum(1 for q in common if a[q].get("injected_sha256") == b[q].get("injected_sha256"))
    return {"compared": len(common), "identical_injected_sha256": same, "differ": len(common) - same}


def _load(path: Path) -> dict:
    out = {}
    if path.is_file():
        for line in path.read_text().splitlines():
            if line.strip():
                row = json.loads(line)
                out[row["question_id"]] = row
    return out


# ---- summary and rule (no database) ----------------------------------------------------------

def _mean(values, nd=4):
    vals = [v for v in values if v is not None]
    return round(sum(vals) / len(vals), nd) if vals else None


def _pct(values, q):
    vals = sorted(v for v in values if v is not None)
    if not vals:
        return None
    return round(vals[min(len(vals) - 1, int(round(q * (len(vals) - 1))))], 4)


def phase_summary(rows_by_q: dict, base: dict, past_ids: list[str]) -> dict:
    rows = list(rows_by_q.values())
    types = sorted({r.get("question_type") or "unknown" for r in rows})
    all_turns = {q for q, r in rows_by_q.items() if r.get("evidence_turn_recall") == 1.0}
    base_all = {q for q, r in base.items() if r.get("evidence_turn_recall") == 1.0}
    common = [q for q in rows_by_q if q in base]

    def win(r):
        return int(r.get("gold_answer_in_rendered_window") or 0)

    past = [q for q in past_ids if q in rows_by_q]
    return {
        "questions": len(rows),
        "all_gold_turns_in_spans": len(all_turns),
        "all_gold_turns_in_spans_gained_vs_base": len([q for q in common if q in all_turns and q not in base_all]),
        "all_gold_turns_in_spans_lost_vs_base": len([q for q in common if q in base_all and q not in all_turns]),
        "all_gold_turns_in_spans_or_pointers": sum(
            1 for r in rows if r.get("evidence_turn_recall_with_pointers") == 1.0),
        "mean_turn_recall_spans": _mean([r.get("evidence_turn_recall") for r in rows]),
        "mean_turn_recall_spans_by_type": {
            t: _mean([r.get("evidence_turn_recall") for r in rows if (r.get("question_type") or "unknown") == t])
            for t in types},
        "turn_recall_spans_up_vs_base": sum(
            1 for q in common if (rows_by_q[q].get("evidence_turn_recall") or 0) > (base[q].get("evidence_turn_recall") or 0)),
        "turn_recall_spans_down_vs_base": sum(
            1 for q in common if (rows_by_q[q].get("evidence_turn_recall") or 0) < (base[q].get("evidence_turn_recall") or 0)),
        "mean_full_spans": _mean([len(r.get("full_span_ids") or []) for r in rows], 3),
        "mean_pointers": _mean([len(r.get("pointer_turn_ids") or []) for r in rows], 3),
        "mean_injected_tokens": _mean([r.get("injected_tokens", 0) for r in rows], 1),
        "past_window_questions": len(past),
        "past_window_answer_in_rendered_window": sum(1 for q in past if win(rows_by_q[q])),
        "answer_in_window_lost_vs_base": sum(1 for q in common if win(base[q]) > win(rows_by_q[q])),
        "answer_in_window_gained_vs_base": sum(1 for q in common if win(base[q]) < win(rows_by_q[q])),
        "over_cap": sum(1 for r in rows if r.get("injected_tokens", 0) > r.get("token_cap", 0)),
        "max_injected_tokens": max((r.get("injected_tokens", 0) for r in rows), default=0),
        "empty_injections": sum(1 for r in rows if not r.get("injected_chars")),
        "foreign_owner_turns": sum(int(r.get("foreign_owner_turns") or 0) for r in rows),
        "prefetch_latency_s": {"p50": _pct([r.get("prefetch_latency_s") for r in rows], 0.5),
                               "p95": _pct([r.get("prefetch_latency_s") for r in rows], 0.95)},
    }


def verdict(arm: dict, base: dict) -> dict:
    """RULE applied to one arm's summary against base's summary. Every check must pass."""
    net = arm["all_gold_turns_in_spans_gained_vs_base"] - arm["all_gold_turns_in_spans_lost_vs_base"]
    drops = {t: round((base["mean_turn_recall_spans_by_type"].get(t) or 0) - (v or 0), 4)
             for t, v in arm["mean_turn_recall_spans_by_type"].items()}
    p95a, p95b = arm["prefetch_latency_s"]["p95"], base["prefetch_latency_s"]["p95"]
    checks = {
        "r1_all_gold_turns_net": {"value": net, "pass": net >= RULE["r1_all_gold_turns_in_spans_net_min"]},
        "r2_mean_turn_recall_up": {"value": [base["mean_turn_recall_spans"], arm["mean_turn_recall_spans"]],
                                   "pass": (arm["mean_turn_recall_spans"] or 0) > (base["mean_turn_recall_spans"] or 0)},
        "r2_type_drop": {"value": drops,
                         "pass": all(d <= RULE["r2_type_drop_exempt"].get(t, RULE["r2_type_drop_max"])
                                     for t, d in drops.items())},
        "r3_past_window": {"value": [base["past_window_answer_in_rendered_window"],
                                     arm["past_window_answer_in_rendered_window"]],
                           "pass": arm["past_window_answer_in_rendered_window"]
                           >= base["past_window_answer_in_rendered_window"]},
        "r3_all_lost": {"value": arm["answer_in_window_lost_vs_base"],
                        "pass": arm["answer_in_window_lost_vs_base"] <= RULE["r3_all_lost_max"]},
        "r4_hygiene": {"value": [arm["over_cap"], arm["empty_injections"], arm["foreign_owner_turns"]],
                       "pass": arm["over_cap"] == 0 and arm["empty_injections"] == 0 and arm["foreign_owner_turns"] == 0},
        "r4_p95": {"value": [p95b, p95a],
                   "pass": p95a is not None and p95b is not None and p95a - p95b <= RULE["r4_p95_rise_max_s"]},
    }
    return {"passes": all(c["pass"] for c in checks.values()), "checks": checks}


def _load_jsonl(path) -> dict:
    out = {}
    if path and Path(path).is_file():
        for line in Path(path).read_text().splitlines():
            if line.strip():
                row = json.loads(line)
                out[row["question_id"]] = row
    return out


def summarize_rows(traces: dict, past_ids: list[str], reference: dict | None = None) -> dict:
    base = traces.get("base") or {}
    if not base:
        raise SystemExit("summarize: run --phase base first")
    sums = {p: phase_summary(t, base, past_ids) for p, t in traces.items() if t}
    out: dict = {"rule": RULE, "phases": {}}
    for phase in ARMS:
        if phase not in sums:
            out["phases"][phase] = "not run"
            continue
        entry = {"arm": ARMS[phase], "summary": sums[phase]}
        if phase != "base":
            entry["verdict"] = verdict(sums[phase], sums["base"])
        out["phases"][phase] = entry
    if reference:
        common = [q for q in base if q in reference]
        out["base_vs_reference"] = {"compared": len(common), "identical_injected_sha256": sum(
            1 for q in common if base[q].get("injected_sha256") == reference[q].get("injected_sha256"))}
    return out


def summarize(out: Path, triage: Path, reference: Path | None, git_sha: str) -> None:
    from scripts.eval_answer_only import write_harness_json

    tri = json.loads(Path(triage).read_text())
    past_ids = [r["question_id"] for r in tri.get("questions") or []
                if r.get("category") == "answer_past_600_char_span_window"]
    traces = {p: _load_jsonl(trace_path(p)) for p in ARMS}
    doc = {"what": "More, shorter full spans inside the served 1080-token cap, retrieval only (free, no model calls)",
           "git_sha": git_sha,
           "inputs": {"reader_triage": Path(triage).name,
                      "reference_trace": Path(reference).name if reference else None},
           "result": summarize_rows(traces, past_ids, _load_jsonl(reference) if reference else None),
           "spend_usd": 0,
           "notes": ["The width is changed only inside the eval process; nothing ships from this file.",
                     "Ids, hashes and numbers only; no dataset, answer or turn text."]}
    assert_aggregate_only(doc)
    write_harness_json(doc, out)
    print(f"wrote {out}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--phase", choices=tuple(ARMS), required=True)
    r.add_argument("--limit", type=int, default=None)
    dc = sub.add_parser("default-check")
    dc.add_argument("--limit", type=int, default=None)
    s = sub.add_parser("summarize")
    s.add_argument("--out", type=Path, required=True)
    s.add_argument("--reader-triage", type=Path, required=True)
    s.add_argument("--reference-trace", type=Path, default=None)
    s.add_argument("--git-sha", default="not recorded")
    args = ap.parse_args(argv)
    if args.cmd == "run":
        run(args.phase, args.limit)
    elif args.cmd == "default-check":
        result = default_check(args.limit)
        return 0 if result["compared"] and not result["differ"] else 1
    else:
        summarize(args.out, args.reader_triage, args.reference_trace, args.git_sha)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
