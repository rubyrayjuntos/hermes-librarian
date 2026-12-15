"""Sprint 5 exit run (ROADMAP item 6): free, deterministic, no hosted model.

Phases, each over every ingested LongMemEval question on the reused *_eval database
(V27 applied for the run, restored to V25 afterwards):
  off          lexical_arm and recency_rrf off. Must match the Sprint 3 reference
               trace byte for byte (injected_sha256).
  lexical      lexical_arm on, lexical_match "all" (plainto_tsquery, the spec text).
  lexical_any  lexical_arm on, lexical_match "any" (one query lexeme is enough).
  recency      recency_rrf on, lexical off.

'summarize' joins the phases and the reference trace into one committed JSON:
retrieval completeness per phase and per question type against flag off, how
many injections changed, the token cap check, owner isolation of every
injected turn, and lexical_search latency (p50/p95/max). Judged answer
accuracy is NOT run here (it needs a paid answer model and judge).

No answer model, no judge, no spend. Traces hold ids, hashes and numbers only.

  python3 lme_lexical_exit.py run --phase off
  python3 lme_lexical_exit.py summarize --out ../artifacts/committed/<file>.json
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

PHASES = ("off", "lexical", "lexical_any", "recency")
SPAN_ID_RE = re.compile(r'<span[^>]*\bid="(\d+)"')


def phase_config(phase: str) -> dict:
    if phase not in PHASES:
        raise ValueError(phase)
    return {
        "lexical_arm": phase in ("lexical", "lexical_any"),
        "lexical_match": "any" if phase == "lexical_any" else "all",
        "recency_rrf": phase == "recency",
    }


def _trace_path(phase: str) -> Path:
    return lme_paths.TRACE_DIR / f"lexical_{phase}.jsonl"


def _load_jsonl(path: Path) -> dict:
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
    return vals[min(len(vals) - 1, int(round(q * (len(vals) - 1))))]


def completeness(rows: list[dict]) -> dict:
    with_gold = [r for r in rows if r.get("evidence_session_recall") is not None]
    turn = [r["evidence_turn_recall"] for r in rows if r.get("evidence_turn_recall") is not None]
    full = sum(1 for r in with_gold if r["evidence_session_recall"] == 1.0)
    return {
        "questions": len(rows),
        "questions_with_gold_sessions": len(with_gold),
        "gold_sessions_all_injected": full,
        "gold_session_coverage": (full / len(with_gold)) if with_gold else None,
        "mean_session_recall": (sum(r["evidence_session_recall"] for r in with_gold) / len(with_gold))
        if with_gold else None,
        "mean_turn_recall": (sum(turn) / len(turn)) if turn else None,
    }


def _by_type(rows: list[dict]) -> dict:
    types: dict[str, list[dict]] = {}
    for r in rows:
        types.setdefault(r.get("question_type") or "unknown", []).append(r)
    return {t: completeness(rs) for t, rs in sorted(types.items())}


def summarize_rows(phases: dict[str, dict], reference: dict) -> dict:
    """Counts only. phases maps phase -> {question_id: trace row}."""
    off = phases.get("off") or {}
    out: dict = {}
    for phase in PHASES:
        rows_by_q = phases.get(phase)
        if not rows_by_q:
            out[phase] = "not run"
            continue
        rows = list(rows_by_q.values())
        entry = {
            "config": phase_config(phase),
            "completeness": completeness(rows),
            "completeness_by_type": _by_type(rows),
            "over_cap": sum(1 for r in rows if r.get("injected_tokens", 0) > r.get("token_cap", 0)),
            "max_injected_tokens": max((r.get("injected_tokens", 0) for r in rows), default=0),
            "foreign_owner_turns": sum(int(r.get("foreign_owner_turns") or 0) for r in rows),
            "empty_injections": sum(1 for r in rows if not r.get("injected_chars")),
        }
        if phase == "off":
            common = [q for q in rows_by_q if q in reference]
            entry["reference_compared"] = len(common)
            entry["reference_identical"] = sum(
                1 for q in common if rows_by_q[q]["injected_sha256"] == reference[q].get("injected_sha256"))
        else:
            common = [q for q in rows_by_q if q in off]
            changed = [q for q in common if rows_by_q[q]["injected_sha256"] != off[q]["injected_sha256"]]
            by_type: dict[str, int] = {}
            for q in changed:
                t = rows_by_q[q].get("question_type") or "unknown"
                by_type[t] = by_type.get(t, 0) + 1
            gained = lost = 0
            for q in common:
                a = off[q].get("evidence_turn_recall")
                b = rows_by_q[q].get("evidence_turn_recall")
                if a is None or b is None:
                    continue
                gained += b > a
                lost += b < a
            entry["compared_with_off"] = len(common)
            entry["changed_injection"] = len(changed)
            entry["changed_injection_by_type"] = dict(sorted(by_type.items()))
            entry["turn_recall_up_vs_off"] = gained
            entry["turn_recall_down_vs_off"] = lost
        if phase_config(phase)["lexical_arm"]:
            ms = [r.get("lexical_ms") for r in rows]
            entry["lexical_ms"] = {"n": sum(1 for v in ms if v is not None), "p50": _pct(ms, 0.5),
                                   "p95": _pct(ms, 0.95), "max": _pct(ms, 1.0)}
            entry["questions_with_lexical_hits"] = sum(1 for r in rows if (r.get("lexical_hits") or 0) > 0)
            entry["questions_with_lexical_only_turn_injected"] = sum(
                1 for q, r in rows_by_q.items()
                if q in off and set(r.get("injected_turn_ids") or []) - set(off[q].get("injected_turn_ids") or []))
        out[phase] = entry
    return out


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
        provider.initialize(session_id=f"{owner}:gen", agent_identity=owner)
        provider.config.tiered_injection = True
        for key, value in flags.items():
            setattr(provider.config, key, value)
        store = provider.store
        real = getattr(store, "lexical_search", None)
        hits: list[int] = []
        if real is not None and flags["lexical_arm"]:
            async def counted(*a, _real=real, **k):
                rows = await _real(*a, **k)
                hits.append(len(rows))
                return rows
            store.lexical_search = counted
        t0 = time.monotonic()
        injected = provider.prefetch(q["question"], session_id=f"{owner}:gen:q") or ""
        latency = time.monotonic() - t0
        if real is not None and flags["lexical_arm"]:
            store.lexical_search = real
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
        row = {
            "question_id": qid,
            "question_type": q["question_type"],
            "phase": phase,
            "injected_sha256": hashlib.sha256(injected.encode()).hexdigest(),
            "injected_chars": len(injected),
            "injected_tokens": count_tokens(injected) if injected else 0,
            "token_cap": injection_token_cap(provider.config.max_tokens),
            "injected_turn_ids": turn_ids,
            "foreign_owner_turns": foreign,
            "evidence_session_recall": (len(ev_sessions & sessions_hit) / len(ev_sessions)) if ev_sessions else None,
            "evidence_turn_recall": (sum(1 for e in ev_turns if e in turns_hit) / len(ev_turns)) if ev_turns else None,
            "lookup_latency_s": latency,
            "lexical_ms": getattr(provider, "last_lexical_ms", None),
            "lexical_hits": hits[0] if hits else None,
        }
        with open(path, "a") as fh:
            fh.write(json.dumps(row) + "\n")
    print(f"{phase}: wrote {path.name}", flush=True)


def summarize(out: Path, ref_trace: Path, git_sha: str, extra: Path | None) -> None:
    phases = {p: _load_jsonl(_trace_path(p)) for p in PHASES}
    reference = _load_jsonl(ref_trace) if ref_trace and str(ref_trace) else {}
    doc = {
        "what": "Sprint 5 exit (ROADMAP item 6): lexical_arm / recency_rrf vs flag off, retrieval only",
        "git_sha": git_sha,
        "machine": os.environ.get("LME_MACHINE", "not recorded"),
        "database": "reused *_eval database (V27 applied for the run, restored to V25 afterwards)",
        "phases": summarize_rows(phases, reference),
        "judged_accuracy": "not run (needs a paid answer model and judge; not authorized)",
        "spend_usd": 0,
        "notes": [
            "Traces hold question ids, turn ids, hashes and numbers only; no dataset text.",
            "lexical_ms is wall time of Store.lexical_search per question, measured, not tuned.",
            "ts_rank_cd is cover density, not Okapi BM25.",
        ],
    }
    if extra and Path(extra).is_file():
        doc["extra"] = json.loads(Path(extra).read_text())
    Path(out).write_text(json.dumps(doc, indent=2, sort_keys=False) + "\n")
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
    s.add_argument("--extra-json", type=Path, default=None)
    args = ap.parse_args(argv)
    if args.cmd == "run":
        run(args.phase, args.limit)
    else:
        summarize(args.out, args.reference_trace, args.git_sha, args.extra_json)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
