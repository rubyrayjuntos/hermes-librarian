"""Sprint 7 exit run (ROADMAP item 8): adaptive k, free.

Phases, each over every ingested LongMemEval question on the reused *_eval database
(V26-V27 applied for the run by provider init, restored to exact V25 afterwards):
  off                every Sprint 5/6/7 flag off, tiered on. Must match the reference trace.
  adaptive_gap       adaptive_k on, rule gap (decision A2: both rules side by side).
  adaptive_sessions  adaptive_k on, rule sessions.
  k48_floor_off      DIAGNOSTIC, never a candidate: vector_k 48, min_similarity 0.0, adaptive off.

'summarize' writes one committed JSON per phase and per question type: gold-session coverage
for full spans and for spans or pointers, mean turn recall (spans; spans or pointers), turn
recall up/down and changed injections against off, mean tokens, spans and pointers per
question, adaptive depth histogram and tail counts, over_cap, foreign-owner turns, prefetch
p50/p95. Judged accuracy is not run (decision A3). The 10k-turn cell is not run.

No answer model, no judge, no spend. Traces hold ids, hashes, booleans and numbers only.

  python3 lme_adaptive_exit.py run --phase off
  python3 lme_adaptive_exit.py summarize --out ../artifacts/committed/<file>.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path

import lme_paths

lme_paths.ensure_import_paths()
if str(lme_paths.REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(lme_paths.REPO_ROOT))

PHASES = ("off", "adaptive_gap", "adaptive_sessions", "k48_floor_off")
DIAGNOSTIC = ("k48_floor_off",)
SPAN_ID_RE = re.compile(r'<span[^>]*\bid="(\d+)"')
POINTER_ID_RE = re.compile(r'<pointer[^>]*\bid="(\d+)"')


def phase_config(phase: str) -> dict:
    if phase not in PHASES:
        raise ValueError(phase)
    return {
        "retrieval_mode": "vector",
        "question_routing": False,
        "hybrid_excerpts": False,
        "lexical_arm": False,
        "recency_rrf": False,
        "quantity_aggregate": False,
        "adaptive_k": phase.startswith("adaptive"),
        "adaptive_k_max": 48,
        "adaptive_k_rule": "sessions" if phase == "adaptive_sessions" else "gap",
        "vector_k": 48 if phase == "k48_floor_off" else 12,
        "min_similarity": 0.0 if phase == "k48_floor_off" else 0.58,
    }


def _trace_path(phase: str) -> Path:
    return lme_paths.TRACE_DIR / f"adaptive_{phase}.jsonl"


def _load_jsonl(path) -> dict:
    out = {}
    if path and Path(path).is_file():
        for line in Path(path).read_text().splitlines():
            if line.strip():
                row = json.loads(line)
                out[row["question_id"]] = row
    return out


def _pct(values, q):
    vals = sorted(v for v in values if v is not None)
    if not vals:
        return None
    return round(vals[min(len(vals) - 1, int(round(q * (len(vals) - 1))))], 4)


def _mean(values, nd=4):
    vals = [v for v in values if v is not None]
    return round(sum(vals) / len(vals), nd) if vals else None


def completeness(rows: list[dict]) -> dict:
    def cov(key):
        with_gold = [r for r in rows if r.get(key) is not None]
        full = sum(1 for r in with_gold if r[key] == 1.0)
        return full, (round(full / len(with_gold), 4) if with_gold else None)

    s_full, s_cov = cov("evidence_session_recall")
    p_full, p_cov = cov("evidence_session_recall_with_pointers")
    n = len(rows)
    return {
        "questions": n,
        "gold_sessions_all_in_spans": s_full,
        "gold_session_coverage_spans": s_cov,
        "gold_sessions_all_in_spans_or_pointers": p_full,
        "gold_session_coverage_spans_or_pointers": p_cov,
        "mean_turn_recall_spans": _mean([r.get("evidence_turn_recall") for r in rows]),
        "mean_turn_recall_spans_or_pointers": _mean([r.get("evidence_turn_recall_with_pointers") for r in rows]),
        "mean_injected_tokens": _mean([r.get("injected_tokens", 0) for r in rows], 1) if n else None,
        "mean_spans": _mean([len(r.get("injected_turn_ids") or []) for r in rows], 3) if n else None,
        "mean_pointers": _mean([len(r.get("pointer_turn_ids") or []) for r in rows], 3) if n else None,
    }


def _vs_off(rows_by_q: dict, off: dict) -> dict:
    common = [q for q in rows_by_q if q in off]
    changed = [q for q in common if rows_by_q[q]["injected_sha256"] != off[q]["injected_sha256"]]
    span_changed = [q for q in common if rows_by_q[q].get("injected_turn_ids") != off[q].get("injected_turn_ids")]
    span_set_changed = [q for q in common
                        if set(rows_by_q[q].get("injected_turn_ids") or []) != set(off[q].get("injected_turn_ids") or [])]
    out = {"compared_with_off": len(common), "changed_injection": len(changed),
           "changed_full_span_id_sets": len(span_set_changed),
           "changed_full_span_id_order": len(span_changed)}
    for key, label in (("evidence_turn_recall", "spans"), ("evidence_turn_recall_with_pointers", "spans_or_pointers")):
        up = down = 0
        for q in common:
            a, b = off[q].get(key), rows_by_q[q].get(key)
            if a is None or b is None:
                continue
            up += b > a
            down += b < a
        out[f"turn_recall_{label}_up_vs_off"] = up
        out[f"turn_recall_{label}_down_vs_off"] = down
    return out


def _group(rows_by_q: dict, key) -> dict:
    groups: dict = {}
    for q, r in rows_by_q.items():
        groups.setdefault(key(q, r), {})[q] = r
    return dict(sorted(groups.items()))


def _hist(values) -> dict:
    h: dict = {}
    for v in values:
        if v is not None:
            h[str(v)] = h.get(str(v), 0) + 1
    return dict(sorted(h.items(), key=lambda kv: int(kv[0])))


def summarize_rows(phases: dict, reference: dict, main_trace: dict | None = None) -> dict:
    """Counts only. phases maps phase -> {question_id: trace row}."""
    off = phases.get("off") or {}
    out: dict = {}
    for phase in PHASES:
        rows_by_q = phases.get(phase)
        if not rows_by_q:
            out[phase] = "not run"
            continue
        rows = list(rows_by_q.values())
        by_type = _group(rows_by_q, lambda q, r: r.get("question_type") or "unknown")
        entry: dict = {
            "role": "diagnostic, never a candidate" if phase in DIAGNOSTIC else ("baseline" if phase == "off"
                                                                                 else "candidate"),
            "config": phase_config(phase),
            "completeness": completeness(rows),
            "completeness_by_type": {t: completeness(list(g.values())) for t, g in by_type.items()},
            "over_cap": sum(1 for r in rows if r.get("injected_tokens", 0) > r.get("token_cap", 0)),
            "max_injected_tokens": max((r.get("injected_tokens", 0) for r in rows), default=0),
            "foreign_owner_turns": sum(int(r.get("foreign_owner_turns") or 0) for r in rows),
            "empty_injections": sum(1 for r in rows if not r.get("injected_chars")),
            "prefetch_latency_s": {"p50": _pct([r.get("prefetch_latency_s") for r in rows], 0.5),
                                   "p95": _pct([r.get("prefetch_latency_s") for r in rows], 0.95)},
        }
        if phase == "off":
            common = [q for q in rows_by_q if q in reference]
            entry["reference_compared"] = len(common)
            entry["reference_identical"] = sum(
                1 for q in common if rows_by_q[q]["injected_sha256"] == reference[q].get("injected_sha256"))
            if main_trace:
                mc = [q for q in rows_by_q if q in main_trace]
                entry["main_trace_compared"] = len(mc)
                entry["main_trace_identical"] = sum(
                    1 for q in mc if rows_by_q[q]["injected_sha256"] == main_trace[q].get("injected_sha256"))
        else:
            entry.update(_vs_off(rows_by_q, off))
            entry["vs_off_by_type"] = {t: _vs_off(g, off) for t, g in by_type.items()}
            new_ptr = 0
            for q, r in rows_by_q.items():
                if q in off:
                    base = set(off[q].get("pointer_turn_ids") or []) | set(off[q].get("injected_turn_ids") or [])
                    new_ptr += len(set(r.get("pointer_turn_ids") or []) - base)
            entry["pointers_not_in_off_block"] = new_ptr
        if phase.startswith("adaptive"):
            entry["adaptive_depth_histogram"] = _hist(r.get("adaptive_depth") for r in rows)
            entry["adaptive_tail"] = {"mean": _mean([r.get("adaptive_tail") for r in rows], 3),
                                      "questions_with_tail": sum(1 for r in rows if (r.get("adaptive_tail") or 0) > 0)}
        out[phase] = entry
    return out


def _session_key(sid: str) -> str:
    return sid.split(":", 1)[1] if ":" in sid else sid


def run(phase: str, limit: int | None) -> None:
    from scripts.eval_answer_only import apply_baseline

    from hermes_librarian.config import load_config
    from hermes_librarian.provider import HermesLibrarianMemoryProvider
    from hermes_librarian.tokens import count_tokens, injection_token_cap

    flags = phase_config(phase)
    dataset = json.load(open(lme_paths.dataset_path()))
    ckpt = json.load(open(lme_paths.CHECKPOINT_PATH))
    owner_map, done_ingest = ckpt["owner_map"], set(ckpt["done"])
    path = _trace_path(phase)
    done = _load_jsonl(path)
    todo = [q for q in dataset if q["question_id"] in done_ingest and q["question_id"] not in done]
    if limit is not None:
        todo = todo[:limit]
    cfg = load_config()
    apply_baseline(cfg)
    cfg.tiered_injection = True
    for key, value in flags.items():
        setattr(cfg, key, value)
    provider = HermesLibrarianMemoryProvider(config=cfg)
    print(f"{phase}: {len(done)} done, {len(todo)} to run", flush=True)
    for q in todo:
        qid = q["question_id"]
        owner = owner_map[qid]
        for _attempt in range(12):  # first init applies V26-V27 and can outlast the 8 s init timeout
            provider.initialize(session_id=f"{owner}:gen", agent_identity=owner)
            if getattr(provider, "pool", None) is not None and getattr(provider, "store", None) is not None:
                break
            time.sleep(10)
        else:
            raise SystemExit(f"{phase}: provider init incomplete after retries; no row written")
        provider.config.tiered_injection = True
        for key, value in flags.items():
            setattr(provider.config, key, value)
        t0 = time.monotonic()
        injected = provider.prefetch(q["question"], session_id=f"{owner}:gen:q") or ""
        latency = time.monotonic() - t0
        adaptive = getattr(provider, "last_adaptive", None) or {}
        turn_ids = [int(m) for m in SPAN_ID_RE.findall(injected)]
        pointer_ids = [int(m) for m in POINTER_ID_RE.findall(injected)]
        rows_by_id: dict = {}
        foreign = 0
        ids = sorted(set(turn_ids) | set(pointer_ids))
        if ids:
            async def _fetch():
                async with provider.pool.acquire() as conn:
                    return await conn.fetch(
                        "SELECT id, session_id, agent_identity, content FROM conversations WHERE id = ANY($1::bigint[])",
                        ids)
            for row in provider._run(_fetch(), timeout=15):
                if row["agent_identity"] != owner:
                    foreign += 1
                rows_by_id[int(row["id"])] = (_session_key(row["session_id"]), (row["content"] or "")[:120])
        span_hits = [rows_by_id[i] for i in turn_ids if i in rows_by_id]
        all_hits = span_hits + [rows_by_id[i] for i in pointer_ids if i in rows_by_id]
        ev_sessions = set(q.get("answer_session_ids") or [])
        ev_turns = [(sid, (t.get("content") or "")[:120])
                    for sid, sess in zip(q["haystack_session_ids"], q["haystack_sessions"])
                    for t in sess if t.get("has_answer")]

        def _recall(hits):
            sessions = {h[0] for h in hits}
            turns = set(hits)
            return ((len(ev_sessions & sessions) / len(ev_sessions)) if ev_sessions else None,
                    (sum(1 for e in ev_turns if e in turns) / len(ev_turns)) if ev_turns else None)

        s_rec, t_rec = _recall(span_hits)
        sp_rec, tp_rec = _recall(all_hits)
        row = {
            "question_id": qid,
            "question_type": q["question_type"],
            "phase": phase,
            "injected_sha256": hashlib.sha256(injected.encode()).hexdigest(),
            "injected_chars": len(injected),
            "injected_tokens": count_tokens(injected) if injected else 0,
            "token_cap": injection_token_cap(provider.config.max_tokens),
            "injected_turn_ids": turn_ids,
            "pointer_turn_ids": pointer_ids,
            "foreign_owner_turns": foreign,
            "evidence_session_recall": s_rec,
            "evidence_turn_recall": t_rec,
            "evidence_session_recall_with_pointers": sp_rec,
            "evidence_turn_recall_with_pointers": tp_rec,
            "adaptive_depth": adaptive.get("depth"),
            "adaptive_tail": adaptive.get("tail"),
            "prefetch_latency_s": latency,
        }
        with open(path, "a") as fh:
            fh.write(json.dumps(row) + "\n")
    print(f"{phase}: wrote {path.name}", flush=True)


def summarize(out: Path, ref_trace, git_sha: str, main_trace=None, main_label: str = "") -> None:
    phases = {p: _load_jsonl(_trace_path(p)) for p in PHASES}
    reference = _load_jsonl(ref_trace) if ref_trace and str(ref_trace) else {}
    main_rows = _load_jsonl(main_trace) if main_trace and str(main_trace) else {}
    doc: dict = {
        "what": "Sprint 7 exit (ROADMAP item 8): adaptive k vs flag off, retrieval only",
        "git_sha": git_sha,
        "machine": os.environ.get("LME_MACHINE", "not recorded"),
        "database": "reused *_eval database (V26-V27 applied for the run, restored to exact V25 afterwards)",
        "decisions": {"A1": "below-floor tail renders as one-line pointers only",
                      "A2": "gap and sessions rules reported side by side, no primary",
                      "A3": "free exit only; judged accuracy not run"},
        "main_trace": main_label or "not compared",
        "phases": summarize_rows(phases, reference, main_rows),
        "judged_accuracy": "not run (decision A3; needs a paid answer model and judge)",
        "latency_10k_cell": "not run (the 10k-turn corpus does not exist yet)",
        "spend_usd": 0,
        "notes": [
            "Traces hold question ids, turn ids, hashes and numbers only; no dataset text, no owner ids.",
            "k48_floor_off is a diagnostic (admits every candidate down to similarity 0), never a candidate.",
            "changed_full_span_id_sets compares the set of span ids with off; changed_full_span_id_order also "
            "counts a reordering (an exact similarity tie returned in another order by the larger ANN query).",
            "Turn recall compares the first 120 characters of a gold has_answer turn with the injected turns.",
        ],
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
    s.add_argument("--reference-trace", type=Path, default=Path(os.environ.get("LME_REFERENCE_TRACE", "")))
    s.add_argument("--git-sha", default="not recorded")
    s.add_argument("--main-trace", type=Path, default=None,
                   help="flag-off trace from main (same row format: question_id, injected_sha256)")
    s.add_argument("--main-label", default="")
    args = ap.parse_args(argv)
    if args.cmd == "run":
        run(args.phase, args.limit)
    else:
        summarize(args.out, args.reference_trace, args.git_sha, args.main_trace, args.main_label)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
