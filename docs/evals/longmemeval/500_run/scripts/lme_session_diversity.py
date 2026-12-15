"""Session-diverse candidates: free retrieval check (no model calls, no API key).

The flag ``session_diversity`` (off by default) caps how many of the vector_k prefetch candidates one
conversation session may hold. This script measures, before anyone pays for a judged run, whether
that puts more gold evidence in front of the reader.

probe      One pass over the reused *_eval database. For every ingested question: the served
           vector_search (HNSW, owner-scoped, the same query embedding prefetch uses) for the top
           --pool candidates, and the gold sessions and gold has_answer turn ids. Writes local
           JSONL with ids, session keys, similarities and token estimates only (no text).
score      No database. Replays candidate-selection policies over the probe file with the library's
           own hermes_memory.diversify.session_diverse_order and the prefetch's seed budget, and
           writes one aggregate JSON: per policy and question type, how often every gold session /
           every gold turn is a candidate, mean turn recall, distinct sessions, and paired gains
           and losses against plain top-12. Seconds, so per_session and pool can be swept freely.
run        The injected block per phase (lme_sprint9_exit.run with this script's flags): today's
           main defaults (span_window match, recall-first packing) with session_diversity off or on.
summarize  Injected-block traces -> aggregate JSON (gold in spans / pointers, tokens, latency).

Candidate recall is necessary, not sufficient: a candidate can still be packed out by the
1080-token cap. 'run' + 'summarize' measure the block; only a judged run measures accuracy.

  python3 lme_session_diversity.py probe [--pool 100]
  python3 lme_session_diversity.py score --out ../artifacts/committed/<date>-session-diversity-candidates.json
  python3 lme_session_diversity.py run --phase base
  python3 lme_session_diversity.py run --phase diverse_p2
  python3 lme_session_diversity.py summarize --out ../artifacts/committed/<date>-session-diversity-exit.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

import lme_paths

lme_paths.ensure_import_paths()
if str(lme_paths.REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(lme_paths.REPO_ROOT))

from hermes_memory.diversify import session_diverse_order  # noqa: E402

K = 12
CAP = 1080  # injection_token_cap(1200), the served cap
PROBE_NAME = "session_diversity_probe.jsonl"

# Candidate-selection policies replayed by 'score'. plain_k24/plain_k48 are diagnostics (what depth
# alone would offer; they would need a bigger block), never candidates for the default.
POLICIES: dict[str, dict] = {
    "plain_k12": {"k": K, "pool": K, "per_session": 0},
    "diverse_p1": {"k": K, "pool": 48, "per_session": 1},
    "diverse_p2": {"k": K, "pool": 48, "per_session": 2},
    "diverse_p3": {"k": K, "pool": 48, "per_session": 3},
    "diverse_p2_pool24": {"k": K, "pool": 24, "per_session": 2},
    "plain_k24": {"k": 24, "pool": 24, "per_session": 0, "diagnostic": True},
    "plain_k48": {"k": 48, "pool": 48, "per_session": 0, "diagnostic": True},
}

# Injected-block phases for 'run': main's defaults plus the flag.
PHASES: dict[str, dict] = {
    "base": {},
    "diverse_p1": {"session_diversity": True, "session_diversity_per_session": 1},
    "diverse_p2": {"session_diversity": True, "session_diversity_per_session": 2},
    "diverse_p3": {"session_diversity": True, "session_diversity_per_session": 3},
}


def phase_flags(phase: str) -> dict:
    import lme_sprint9_exit as s9

    cfg = s9.phase_config("base")
    cfg["span_window"] = "match"  # main's default since 2026-12-14
    cfg.update({"session_diversity": False, "session_diversity_per_session": 2, "session_diversity_pool": 48})
    cfg.update(PHASES[phase])
    return cfg


def trace_path(phase: str) -> Path:
    return lme_paths.TRACE_DIR / f"session_diversity_{phase}.jsonl"


# ---- pure replay (no database) ---------------------------------------------------------------

def budget_seeds(est_tokens: list[int], cap: int = CAP) -> list[int]:
    """Indices kept by HybridAgeMemoryProvider._budget_seeds (used starts at 40; an item whose
    estimate would pass the cap is skipped, later smaller ones may still fit)."""
    out, used = [], 40
    for i, est in enumerate(est_tokens):
        if used + est > cap:
            continue
        out.append(i)
        used += est
    return out


def select(cands: list[dict], policy: dict, *, budget: bool = True) -> list[dict]:
    """The candidates a policy hands to the packer, in score order.

    cands: rank-ordered probe rows {turn_id, session, sim, est_tokens, secret}. Mirrors prefetch:
    pool query -> session_diverse_order head of k -> secret filter -> score sort -> seed budget.
    """
    pool = cands[:int(policy["pool"])]
    order = session_diverse_order([c.get("session") for c in pool], k=int(policy["k"]),
                                  per_session=int(policy.get("per_session", 0)))
    head = [pool[i] for i in order[:min(int(policy["k"]), len(pool))]]
    head = [c for c in head if not c.get("secret")]
    head.sort(key=lambda c: -float(c.get("sim") or 0.0))
    if not budget:
        return head
    return [head[i] for i in budget_seeds([int(c.get("est_tokens") or 0) for c in head])]


def question_metrics(row: dict, chosen: list[dict]) -> dict:
    gold_sessions = set(row.get("gold_sessions") or [])
    gold_turns = list(row.get("gold_turn_ids") or [])
    ids = {c.get("turn_id") for c in chosen if c.get("turn_id") is not None}
    sessions = {c.get("session") for c in chosen if c.get("session") is not None}
    found = sum(1 for t in gold_turns if t is not None and t in ids)
    return {
        "all_gold_sessions": bool(gold_sessions) and gold_sessions <= sessions,
        "all_gold_turns": bool(gold_turns) and found == len(gold_turns),
        "turn_recall": (found / len(gold_turns)) if gold_turns else None,
        "distinct_sessions": len(sessions),
        "candidates": len(chosen),
    }


def _mean(values, nd=4):
    vals = [v for v in values if v is not None]
    return round(sum(vals) / len(vals), nd) if vals else None


def _aggregate(per_q: dict) -> dict:
    rows = list(per_q.values())
    return {
        "questions": len(rows),
        "all_gold_sessions_in_candidates": sum(1 for m in rows if m["all_gold_sessions"]),
        "all_gold_turns_in_candidates": sum(1 for m in rows if m["all_gold_turns"]),
        "mean_turn_recall": _mean([m["turn_recall"] for m in rows]),
        "mean_distinct_sessions": _mean([m["distinct_sessions"] for m in rows], 3),
        "mean_candidates": _mean([m["candidates"] for m in rows], 3),
    }


def _paired(per_q: dict, base: dict) -> dict:
    common = [q for q in per_q if q in base]
    out = {"all_gold_turns_gained": 0, "all_gold_turns_lost": 0,
           "all_gold_sessions_gained": 0, "all_gold_sessions_lost": 0,
           "turn_recall_up": 0, "turn_recall_down": 0}
    for q in common:
        a, b = base[q], per_q[q]
        out["all_gold_turns_gained"] += (not a["all_gold_turns"]) and b["all_gold_turns"]
        out["all_gold_turns_lost"] += a["all_gold_turns"] and not b["all_gold_turns"]
        out["all_gold_sessions_gained"] += (not a["all_gold_sessions"]) and b["all_gold_sessions"]
        out["all_gold_sessions_lost"] += a["all_gold_sessions"] and not b["all_gold_sessions"]
        if a["turn_recall"] is not None and b["turn_recall"] is not None:
            out["turn_recall_up"] += b["turn_recall"] > a["turn_recall"]
            out["turn_recall_down"] += b["turn_recall"] < a["turn_recall"]
    return {k: int(v) for k, v in out.items()}


def supported_policies(probes: dict, policies: dict | None = None) -> tuple[dict, dict]:
    """(policies every probe row is deep enough for, {skipped policy: reason}).

    A policy that reads a pool deeper than a row was probed would silently score a truncated pool,
    so it is refused rather than reported."""
    policies = policies or POLICIES
    depth = min((int(r.get("pool") or 0) for r in probes.values()), default=0)
    ok = {n: p for n, p in policies.items() if int(p["pool"]) <= depth}
    skipped = {n: f"needs pool {int(p['pool'])}, shallowest probe row has {depth}"
               for n, p in policies.items() if n not in ok}
    return ok, skipped


def score_rows(probes: dict, policies: dict | None = None, *, budget: bool = True) -> dict:
    """Counts only. probes maps question_id -> probe row. Policies deeper than the probe are refused."""
    policies, _skipped = supported_policies(probes, policies)
    if "plain_k12" not in policies:
        raise ValueError("probe rows are shallower than vector_k; rerun 'probe'")
    qtype = {q: r.get("question_type") or "unknown" for q, r in probes.items()}
    types = sorted(set(qtype.values()))
    per_policy = {name: {q: question_metrics(r, select(r.get("candidates") or [], pol, budget=budget))
                         for q, r in probes.items()} for name, pol in policies.items()}
    base = per_policy.get("plain_k12") or {}
    out: dict = {}
    for name, per_q in per_policy.items():
        entry = {"policy": {k: v for k, v in policies[name].items()},
                 "overall": _aggregate(per_q),
                 "by_type": {t: _aggregate({q: m for q, m in per_q.items() if qtype[q] == t}) for t in types}}
        if name != "plain_k12" and base:
            entry["vs_plain_k12"] = _paired(per_q, base)
            entry["vs_plain_k12_by_type"] = {
                t: _paired({q: m for q, m in per_q.items() if qtype[q] == t}, base) for t in types}
            entry["all_gold_turns_gained_ids"] = sorted(
                q for q in per_q if q in base and per_q[q]["all_gold_turns"] and not base[q]["all_gold_turns"])
            entry["all_gold_turns_lost_ids"] = sorted(
                q for q in per_q if q in base and base[q]["all_gold_turns"] and not per_q[q]["all_gold_turns"])
        out[name] = entry
    return out


def _load_jsonl(path) -> dict:
    out = {}
    if path and Path(path).is_file():
        for line in Path(path).read_text().splitlines():
            if line.strip():
                row = json.loads(line)
                out[row["question_id"]] = row
    return out


def _skey(sid) -> str | None:
    if sid is None:
        return None
    sid = str(sid)
    return sid.split(":", 1)[1] if ":" in sid else sid


# ---- database passes (Ray's machine) ---------------------------------------------------------

def probe(pool: int, limit: int | None) -> None:
    from scripts.eval_answer_only import apply_baseline, validate_harness_dsn

    from hermes_memory.config import load_config
    from hermes_memory.embed import vec_to_literal
    from hermes_memory.provider import SECRET_RE, HybridAgeMemoryProvider
    from hermes_memory.tokens import QUERY_TOKEN_CAP, count_tokens, truncate_tokens

    cfg = load_config()
    # Provider init applies migrations: refuse anything but an *_eval database before connecting.
    validate_harness_dsn(cfg.dsn)
    dataset = json.load(open(lme_paths.dataset_path()))
    ckpt = json.load(open(lme_paths.CHECKPOINT_PATH))
    owner_map, done_ingest = ckpt["owner_map"], set(ckpt["done"])
    path = lme_paths.TRACE_DIR / PROBE_NAME
    # A row probed shallower than this pool is collected again (the newest row per question wins).
    done = {q: r for q, r in _load_jsonl(path).items() if int(r.get("pool") or 0) >= pool}
    todo = [q for q in dataset if q["question_id"] in done_ingest and q["question_id"] not in done]
    if limit is not None:
        todo = todo[:limit]
    apply_baseline(cfg)
    provider = HybridAgeMemoryProvider(config=cfg)
    print(f"probe: {len(done)} done, {len(todo)} to run (pool {pool})", flush=True)
    for q in todo:
        qid = q["question_id"]
        owner = owner_map[qid]
        for _attempt in range(12):
            provider.initialize(session_id=f"{owner}:gen", agent_identity=owner)
            if getattr(provider, "pool", None) is not None and getattr(provider, "store", None) is not None:
                break
            time.sleep(10)
        else:
            raise SystemExit("probe: provider init incomplete after retries; no row written")
        enriched = provider._enrich_query(q["question"])
        emb = provider._run(provider.embedder.embed_text(truncate_tokens(enriched, QUERY_TOKEN_CAP), as_query=True),
                            timeout=30)
        rows = provider._run(provider.store.vector_search(vec_to_literal(emb), pool, agent_identity=owner),
                             timeout=60)
        cands = []
        for r in rows:
            raw = str(r.get("id") or "").removeprefix("conv_")
            content = r.get("content") or ""
            cands.append({
                "turn_id": int(raw) if r.get("src") == "conversation" and raw.isdigit() else None,
                "src": r.get("src"),
                "session": _skey(r.get("session_id")),
                "sim": round(float(r.get("similarity") or 0.0), 6),
                "est_tokens": count_tokens(content.strip()[:400]) + 8,
                "secret": bool(SECRET_RE.search(content)),
            })
        gold_sids = list(q.get("answer_session_ids") or [])

        async def _gold():
            async with provider.pool.acquire() as conn:
                return await conn.fetch(
                    "SELECT id, session_id, content FROM conversations "
                    "WHERE agent_identity = $1 AND session_id = ANY($2::text[])",
                    owner, [f"{owner}:{s}" for s in gold_sids])
        gold_rows = provider._run(_gold(), timeout=60)
        by_key = {(_skey(r["session_id"]), (r["content"] or "")[:120]): int(r["id"]) for r in gold_rows}
        gold_turn_ids = [by_key.get((sid, (t.get("content") or "")[:120]))
                         for sid, sess in zip(q["haystack_session_ids"], q["haystack_sessions"])
                         for t in sess if t.get("has_answer")]
        row = {"question_id": qid, "question_type": q["question_type"], "pool": pool,
               "query_sha256": hashlib.sha256(enriched.encode()).hexdigest(),
               "gold_sessions": gold_sids, "gold_turn_ids": gold_turn_ids, "candidates": cands}
        with open(path, "a") as fh:
            fh.write(json.dumps(row) + "\n")
    print(f"probe: wrote {path.name}", flush=True)


def score(out: Path, probe_path: Path, git_sha: str) -> None:
    probes = _load_jsonl(probe_path)
    if not probes:
        raise SystemExit(f"score: no probe rows in {probe_path}; run 'probe' first")
    pools = sorted({int(r.get("pool") or 0) for r in probes.values()})
    doc = {
        "what": "Session-diverse candidates: candidate recall replayed offline from one probe pass (free, no model calls)",
        "git_sha": git_sha,
        "inputs": {"probe": probe_path.name, "probe_pools": pools,
                   "probe_source": "served vector_search (HNSW, owner-scoped) on the reused *_eval database"},
        "definitions": {
            "candidates": "the seeds prefetch hands to the packer: pool query -> session_diverse_order head of k -> "
                          "secret filter -> score order -> the prefetch seed budget (400-char estimates, cap 1080)",
            "all_gold_turns_in_candidates": "every gold has_answer turn of the question is a candidate",
            "caveat": "necessary, not sufficient: the packer can still drop a candidate; 'run' + 'summarize' "
                      "measure the injected block and only a judged run measures accuracy",
        },
        "policies": score_rows(probes),
        "policies_not_scored": supported_policies(probes)[1],
        "policies_no_seed_budget": {n: e["overall"] for n, e in score_rows(probes, budget=False).items()},
        "spend_usd": 0,
        "notes": ["Ids, session keys, similarities and counts only; no dataset, answer or turn text."],
    }
    Path(out).write_text(json.dumps(doc, indent=2) + "\n")
    print(f"wrote {out}")


def run(phase: str, limit: int | None) -> None:
    import lme_sprint9_exit as s9
    from scripts.eval_answer_only import validate_harness_dsn

    from hermes_memory.config import load_config

    validate_harness_dsn(load_config().dsn)  # before provider init, which applies migrations
    s9.run(phase, limit, flags=phase_flags(phase), path=trace_path(phase))


def summarize(out: Path, git_sha: str) -> None:
    import lme_adaptive_exit as ax

    traces = {p: _load_jsonl(trace_path(p)) for p in PHASES}
    base = traces.get("base") or {}
    result: dict = {}
    for phase, rows_by_q in traces.items():
        if not rows_by_q:
            result[phase] = "not run"
            continue
        rows = list(rows_by_q.values())
        by_type: dict = {}
        for q, r in rows_by_q.items():
            by_type.setdefault(r.get("question_type") or "unknown", {})[q] = r
        entry = {
            "config": phase_flags(phase),
            "completeness": ax.completeness(rows),
            "completeness_by_type": {t: ax.completeness(list(g.values())) for t, g in sorted(by_type.items())},
            "all_gold_turns_in_spans": sum(1 for r in rows if r.get("evidence_turn_recall") == 1.0),
            "all_gold_turns_in_spans_or_pointers": sum(
                1 for r in rows if r.get("evidence_turn_recall_with_pointers") == 1.0),
            "over_cap": sum(1 for r in rows if r.get("injected_tokens", 0) > r.get("token_cap", 0)),
            "max_injected_tokens": max((r.get("injected_tokens", 0) for r in rows), default=0),
            "foreign_owner_turns": sum(int(r.get("foreign_owner_turns") or 0) for r in rows),
            "empty_injections": sum(1 for r in rows if not r.get("injected_chars")),
            "prefetch_latency_s": {"p50": ax._pct([r.get("prefetch_latency_s") for r in rows], 0.5),
                                   "p95": ax._pct([r.get("prefetch_latency_s") for r in rows], 0.95)},
        }
        if phase != "base" and base:
            entry["vs_base"] = ax._vs_off(rows_by_q, base)
            entry["vs_base_by_type"] = {t: ax._vs_off(g, base) for t, g in sorted(by_type.items())}
        result[phase] = entry
    doc = {"what": "Session-diverse candidates: injected block at the served 1080-token cap (free, no model calls)",
           "git_sha": git_sha, "phases": result, "spend_usd": 0,
           "notes": ["Traces hold question ids, turn ids, hashes and numbers only; no dataset text, no owner ids.",
                     "base is main's defaults (recall-first packing, span_window match); only session_diversity changes."]}
    Path(out).write_text(json.dumps(doc, indent=2) + "\n")
    print(f"wrote {out}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("probe")
    p.add_argument("--pool", type=int, default=100)
    p.add_argument("--limit", type=int, default=None)
    s = sub.add_parser("score")
    s.add_argument("--out", type=Path, required=True)
    s.add_argument("--probe", type=Path, default=lme_paths.TRACE_DIR / PROBE_NAME)
    s.add_argument("--git-sha", default="not recorded")
    r = sub.add_parser("run")
    r.add_argument("--phase", choices=tuple(PHASES), required=True)
    r.add_argument("--limit", type=int, default=None)
    m = sub.add_parser("summarize")
    m.add_argument("--out", type=Path, required=True)
    m.add_argument("--git-sha", default="not recorded")
    args = ap.parse_args(argv)
    if args.cmd == "probe":
        probe(args.pool, args.limit)
    elif args.cmd == "score":
        score(args.out, args.probe, args.git_sha)
    elif args.cmd == "run":
        run(args.phase, args.limit)
    else:
        summarize(args.out, args.git_sha)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
