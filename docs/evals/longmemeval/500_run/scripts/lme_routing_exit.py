"""Sprint 6 exit run (ROADMAP item 7): question routing and the hybrid repair, free.

Phases, each over every ingested LongMemEval question on the reused *_eval database
(V26-V27 applied for the run, restored to exact V25 afterwards):
  off            every Sprint 5/6 flag off, tiered on. Must match the reference trace.
  routing        question_routing on (lexical on count/sum/date_diff, current/previous
                 claim block on latest, lookup untouched). quantity_aggregate stays off.
  hybrid_before  retrieval_mode hybrid as shipped (facts only): the Sprint 3 failure.
  hybrid_fixed   hybrid + hybrid_excerpts (facts, then the vector excerpts, one cap).
  hybrid_fourth  hybrid_fixed + lexical_arm (lexical turns are retrieve_hybrid's fourth list).

'summarize' writes one committed JSON: retrieval completeness per phase, per question
type and per labeled route against flag off; lookup byte identity under routing; the
latest block's gold check; the hybrid diagnosis; over_cap, foreign-owner turns and
router/lexical latency. Exit row 3 (aggregate line targeting) is scored from the
Sprint 4c committed routed_questions, not by turning quantity_aggregate on.

No answer model, no judge, no spend. Traces hold ids, hashes, booleans and numbers only.

  python3 lme_routing_exit.py run --phase off
  python3 lme_routing_exit.py summarize --out ../artifacts/committed/<file>.json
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

PHASES = ("off", "routing", "hybrid_before", "hybrid_fixed", "hybrid_fourth")
ROUTES = ("count", "sum", "date_diff", "latest", "lookup")
SPAN_ID_RE = re.compile(r'<span[^>]*\bid="(\d+)"')
LABELS = lme_paths.REPO_ROOT / "docs/evals/longmemeval/500_run/route_labels_500.json"
QUANTITY_4C = lme_paths.REPO_ROOT / "docs/evals/longmemeval/500_run/artifacts/committed/2026-12-12-sprint4c-quantity-exit.json"


def phase_config(phase: str) -> dict:
    if phase not in PHASES:
        raise ValueError(phase)
    hybrid = phase.startswith("hybrid")
    return {
        "retrieval_mode": "hybrid" if hybrid else "vector",
        "question_routing": phase == "routing",
        "hybrid_excerpts": phase in ("hybrid_fixed", "hybrid_fourth"),
        "lexical_arm": phase == "hybrid_fourth",
        "lexical_match": "all",
        "recency_rrf": False,
        "quantity_aggregate": False,
    }


def _trace_path(phase: str) -> Path:
    return lme_paths.TRACE_DIR / f"routing_{phase}.jsonl"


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
    return round(vals[min(len(vals) - 1, int(round(q * (len(vals) - 1))))], 3)


def completeness(rows: list[dict]) -> dict:
    with_gold = [r for r in rows if r.get("evidence_session_recall") is not None]
    turn = [r["evidence_turn_recall"] for r in rows if r.get("evidence_turn_recall") is not None]
    full = sum(1 for r in with_gold if r["evidence_session_recall"] == 1.0)
    return {
        "questions": len(rows),
        "gold_sessions_all_injected": full,
        "gold_session_coverage": round(full / len(with_gold), 4) if with_gold else None,
        "mean_turn_recall": round(sum(turn) / len(turn), 4) if turn else None,
        "mean_injected_spans": round(sum(len(r.get("injected_turn_ids") or []) for r in rows) / len(rows), 3)
        if rows else None,
        "mean_injected_tokens": round(sum(r.get("injected_tokens", 0) for r in rows) / len(rows), 1) if rows else None,
    }


def _vs_off(rows_by_q: dict, off: dict, ids=None) -> dict:
    common = [q for q in rows_by_q if q in off and (ids is None or q in ids)]
    changed = [q for q in common if rows_by_q[q]["injected_sha256"] != off[q]["injected_sha256"]]
    up = down = 0
    for q in common:
        a, b = off[q].get("evidence_turn_recall"), rows_by_q[q].get("evidence_turn_recall")
        if a is None or b is None:
            continue
        up += b > a
        down += b < a
    return {"compared_with_off": len(common), "changed_injection": len(changed),
            "turn_recall_up_vs_off": up, "turn_recall_down_vs_off": down}


def _group(rows_by_q: dict, key) -> dict:
    groups: dict = {}
    for q, r in rows_by_q.items():
        groups.setdefault(key(q, r), {})[q] = r
    return dict(sorted(groups.items()))


def summarize_rows(phases: dict, reference: dict, labels: dict) -> dict:
    """Counts only. phases maps phase -> {question_id: trace row}; labels question_id -> route."""
    off = phases.get("off") or {}
    out: dict = {}
    for phase in PHASES:
        rows_by_q = phases.get(phase)
        if not rows_by_q:
            out[phase] = "not run"
            continue
        rows = list(rows_by_q.values())
        entry: dict = {
            "config": phase_config(phase),
            "completeness": completeness(rows),
            "completeness_by_type": {t: completeness(list(g.values())) for t, g in
                                     _group(rows_by_q, lambda q, r: r.get("question_type") or "unknown").items()},
            "over_cap": sum(1 for r in rows if r.get("injected_tokens", 0) > r.get("token_cap", 0)),
            "max_injected_tokens": max((r.get("injected_tokens", 0) for r in rows), default=0),
            "foreign_owner_turns": sum(int(r.get("foreign_owner_turns") or 0) for r in rows),
            "empty_injections": sum(1 for r in rows if not r.get("injected_chars")),
            "questions_with_grounded_facts": sum(1 for r in rows if r.get("has_facts_block")),
            "lookup_latency_s": {"p50": _pct([r.get("lookup_latency_s") for r in rows], 0.5),
                                 "p95": _pct([r.get("lookup_latency_s") for r in rows], 0.95)},
        }
        if phase == "off":
            common = [q for q in rows_by_q if q in reference]
            entry["reference_compared"] = len(common)
            entry["reference_identical"] = sum(
                1 for q in common if rows_by_q[q]["injected_sha256"] == reference[q].get("injected_sha256"))
        else:
            entry.update(_vs_off(rows_by_q, off))
            entry["changed_injection_by_type"] = {
                t: _vs_off(g, off)["changed_injection"] for t, g in
                _group(rows_by_q, lambda q, r: r.get("question_type") or "unknown").items()}
        if phase == "routing":
            by_router = _group(rows_by_q, lambda q, r: r.get("route") or "none")
            entry["by_router_route"] = {rt: {"completeness": completeness(list(g.values())), **_vs_off(g, off)}
                                        for rt, g in by_router.items()}
            by_label = _group(rows_by_q, lambda q, r: labels.get(q, "unlabeled"))
            entry["by_labeled_route"] = {lb: {"completeness": completeness(list(g.values())), **_vs_off(g, off)}
                                         for lb, g in by_label.items()}
            lookup = [q for q, r in rows_by_q.items() if r.get("route") == "lookup" and q in off]
            entry["router_lookup_questions"] = len(lookup)
            entry["router_lookup_identical_to_off"] = sum(
                1 for q in lookup if rows_by_q[q]["injected_sha256"] == off[q]["injected_sha256"])
            latest = [r for r in rows if r.get("latest_block")]
            entry["latest_block"] = {
                "router_latest_questions": sum(1 for r in rows if r.get("route") == "latest"),
                "injected": len(latest),
                "gold_answer_in_block": sum(1 for r in latest if r.get("latest_block_has_gold")),
                "injected_but_wrong_gold_alternates": sum(1 for r in latest if not r.get("latest_block_has_gold")),
            }
            entry["router_ms"] = {"p50": _pct([r.get("router_ms") for r in rows], 0.5),
                                  "p95": _pct([r.get("router_ms") for r in rows], 0.95)}
        if phase_config(phase)["lexical_arm"] or phase == "routing":
            ms = [r.get("lexical_ms") for r in rows]
            entry["lexical_ms"] = {"n": sum(1 for v in ms if v is not None), "p50": _pct(ms, 0.5),
                                   "p95": _pct(ms, 0.95), "max": _pct(ms, 1.0)}
        out[phase] = entry
    return out


def aggregate_targeting(routed: list[dict], labels: dict) -> dict:
    """Exit row 3 from the Sprint 4c run (quantity_aggregate on, eval only): line vs label."""
    agg = {"count", "sum", "date_diff", "latest"}
    with_line = [r for r in routed if r.get("aggregate_nonempty")]
    lined = {r["question_id"] for r in with_line}
    by_label: dict = {}
    for r in with_line:
        lb = labels.get(r["question_id"], "unlabeled")
        by_label[lb] = by_label.get(lb, 0) + 1
    labeled_agg = [q for q, lb in labels.items() if lb in agg]
    return {
        "router_aggregate_questions": len(routed),
        "questions_with_aggregate_line": len(with_line),
        "line_on_labeled_aggregate": sum(v for k, v in by_label.items() if k in agg),
        "line_on_labeled_lookup": by_label.get("lookup", 0),
        "line_by_label": dict(sorted(by_label.items())),
        "labeled_aggregate_questions": len(labeled_agg),
        "labeled_aggregate_without_line": sum(1 for q in labeled_agg if q not in lined),
        "line_correct_gold_alternates": sum(1 for r in with_line if r.get("sql_match_gold_alternates")),
        "line_injected_but_wrong_gold_alternates": sum(1 for r in with_line if not r.get("sql_match_gold_alternates")),
    }


def _gold_in(block: str, answer) -> bool:
    gold = str(answer or "").strip().lower()
    return bool(gold) and gold in block.lower()


def run(phase: str, limit: int | None) -> None:
    from scripts.eval_answer_only import apply_baseline

    from hermes_librarian.config import load_config
    from hermes_librarian.provider import HermesLibrarianMemoryProvider
    from hermes_librarian.quantities import classify_aggregate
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
        provider.initialize(session_id=f"{owner}:gen", agent_identity=owner)
        provider.config.tiered_injection = True
        for key, value in flags.items():
            setattr(provider.config, key, value)
        t_r = time.perf_counter()
        classify_aggregate(q["question"])
        router_ms = (time.perf_counter() - t_r) * 1000
        t0 = time.monotonic()
        injected = provider.prefetch(q["question"], session_id=f"{owner}:gen:q") or ""
        latency = time.monotonic() - t0
        turn_ids = [int(m) for m in SPAN_ID_RE.findall(injected)]
        sessions_hit, turns_hit, foreign = set(), set(), 0
        if turn_ids:
            async def _fetch():
                async with provider.pool.acquire() as conn:
                    return await conn.fetch(
                        "SELECT id, session_id, agent_identity, content FROM conversations WHERE id = ANY($1::bigint[])",
                        turn_ids)
            for row in provider._run(_fetch(), timeout=15):
                if row["agent_identity"] != owner:
                    foreign += 1
                sid = row["session_id"]
                stripped = sid.split(":", 1)[1] if ":" in sid else sid
                sessions_hit.add(stripped)
                turns_hit.add((stripped, (row["content"] or "")[:120]))
        ev_sessions = set(q.get("answer_session_ids") or [])
        ev_turns = [(sid, (t.get("content") or "")[:120])
                    for sid, sess in zip(q["haystack_session_ids"], q["haystack_sessions"])
                    for t in sess if t.get("has_answer")]
        m = re.search(r"<supersession>.*?</supersession>", injected, re.S)
        row = {
            "question_id": qid,
            "question_type": q["question_type"],
            "phase": phase,
            "route": getattr(provider, "last_route", None),
            "injected_sha256": hashlib.sha256(injected.encode()).hexdigest(),
            "injected_chars": len(injected),
            "injected_tokens": count_tokens(injected) if injected else 0,
            "token_cap": injection_token_cap(provider.config.max_tokens),
            "injected_turn_ids": turn_ids,
            "foreign_owner_turns": foreign,
            "evidence_session_recall": (len(ev_sessions & sessions_hit) / len(ev_sessions)) if ev_sessions else None,
            "evidence_turn_recall": (sum(1 for e in ev_turns if e in turns_hit) / len(ev_turns)) if ev_turns else None,
            "has_facts_block": "<grounded_facts" in injected,
            "latest_block": bool(m),
            "latest_block_has_gold": _gold_in(m.group(0), q.get("answer")) if m else None,
            "lookup_latency_s": latency,
            "router_ms": router_ms,
            "lexical_ms": getattr(provider, "last_lexical_ms", None),
        }
        with open(path, "a") as fh:
            fh.write(json.dumps(row) + "\n")
    print(f"{phase}: wrote {path.name}", flush=True)


def summarize(out: Path, ref_trace, git_sha: str, agreement: Path | None) -> None:
    phases = {p: _load_jsonl(_trace_path(p)) for p in PHASES}
    reference = _load_jsonl(ref_trace) if ref_trace and str(ref_trace) else {}
    labels_doc = json.loads(LABELS.read_text())
    labels = {r["question_id"]: r["route"] for r in labels_doc["labels"]}
    doc: dict = {
        "what": "Sprint 6 exit (ROADMAP item 7): question routing and the hybrid repair vs flag off, retrieval only",
        "git_sha": git_sha,
        "machine": os.environ.get("LME_MACHINE", "not recorded"),
        "database": "reused *_eval database (V26-V27 applied for the run, restored to exact V25 afterwards)",
        "label_file": str(LABELS.relative_to(lme_paths.REPO_ROOT)),
        "rubric_version": labels_doc.get("rubric_version"),
        "phases": summarize_rows(phases, reference, labels),
    }
    if agreement and Path(agreement).is_file():
        a = json.loads(Path(agreement).read_text())
        doc["agreement"] = {k: a[k] for k in ("questions", "agree", "agreement", "confusion", "per_route",
                                              "router_source_sha256") if k in a}
        doc["agreement"]["confusion_axes"] = "confusion[label][router]"
        doc["agreement"]["disagreements"] = a.get("disagreements", [])
    if QUANTITY_4C.is_file():
        q4 = json.loads(QUANTITY_4C.read_text())
        doc["aggregate_targeting"] = {"source": str(QUANTITY_4C.relative_to(lme_paths.REPO_ROOT)),
                                      "source_git_sha": q4.get("git_sha"),
                                      **aggregate_targeting(q4.get("routed_questions") or [], labels)}
    doc["judged_accuracy"] = "not run (needs a paid answer model and judge; not authorized)"
    doc["spend_usd"] = 0
    doc["notes"] = [
        "Traces hold question ids, turn ids, hashes, booleans and numbers only; no dataset text.",
        "latest_block_has_gold: the gold answer string appears inside the rendered current/previous block.",
        "quantity_aggregate was off in every phase; aggregate_targeting reuses the Sprint 4c run.",
    ]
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
    s.add_argument("--agreement-json", type=Path, default=None)
    args = ap.parse_args(argv)
    if args.cmd == "run":
        run(args.phase, args.limit)
    else:
        summarize(args.out, args.reference_trace, args.git_sha, args.agreement_json)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
