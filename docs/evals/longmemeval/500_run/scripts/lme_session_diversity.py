"""Candidate recall: free retrieval check (no model calls, no API key).

Measures which gold evidence reaches the prefetch candidates under different candidate-selection
policies, before anyone pays for a judged run. First used to test session-diverse candidates (at
most N candidates per conversation session); that idea failed on the eval data and was not shipped
(docs/archive/superpowers/specs/2026-12-15-session-diversity-design.md). The policy replay stays as a
reference for the next candidate-selection idea.

probe      One pass over the reused *_eval database. For every ingested question: the served
           vector_search (HNSW, owner-scoped, the same query embedding prefetch uses) for the top
           --pool candidates, and the gold sessions and gold has_answer turn ids. Writes local
           JSONL with ids, session keys, similarities and token estimates only (no text).
score      No database. Replays candidate-selection policies over the probe file with the
           prefetch's seed budget, and writes one aggregate JSON: per policy and question type, how
           often every gold session / every gold turn is a candidate, mean turn recall, distinct
           sessions, and paired gains and losses against plain top-12.

Candidate recall is necessary, not sufficient: a candidate can still be packed out by the
1080-token cap, and only a judged run measures accuracy.

  python3 lme_session_diversity.py probe [--pool 100]
  python3 lme_session_diversity.py score --out ../artifacts/committed/<date>-session-diversity-candidates.json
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

# ---- pure replay (no database) ---------------------------------------------------------------

def session_diverse_order(sessions: list, *, k: int, per_session: int) -> list[int]:
    """A permutation of range(len(sessions)): the first min(k, n) ranks with at most per_session
    from one session (rank order; skipped ranks refill free slots in rank order), then the rest in
    rank order. per_session < 1 or >= k is the identity. None sessions are never capped."""
    n = len(sessions)
    k = max(0, int(k))
    if n == 0 or k == 0 or per_session < 1 or per_session >= k:
        return list(range(n))
    head: list[int] = []
    skipped: list[int] = []
    counts: dict = {}
    for i, s in enumerate(sessions):
        if len(head) >= k:
            break
        if s is None:
            head.append(i)
            continue
        if counts.get(s, 0) < per_session:
            counts[s] = counts.get(s, 0) + 1
            head.append(i)
        else:
            skipped.append(i)
    if len(head) < k:
        head.extend(skipped[: k - len(head)])
        head.sort()
    taken = set(head)
    return head + [i for i in range(n) if i not in taken]


def budget_seeds(est_tokens: list[int], cap: int = CAP) -> list[int]:
    """Indices kept by HermesLibrarianMemoryProvider._budget_seeds (used starts at 40; an item whose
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

    from hermes_librarian.config import load_config
    from hermes_librarian.embed import vec_to_literal
    from hermes_librarian.provider import SECRET_RE, HermesLibrarianMemoryProvider
    from hermes_librarian.tokens import QUERY_TOKEN_CAP, count_tokens, truncate_tokens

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
    provider = HermesLibrarianMemoryProvider(config=cfg)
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
            "candidate_set": "the seeds prefetch hands to the packer: pool query -> policy head of k -> "
                          "secret filter -> score order -> the prefetch seed budget (400-char estimates, cap 1080)",
            "all_gold_turns_in_candidates": "every gold has_answer turn of the question is a candidate",
            "caveat": "necessary, not sufficient: the packer can still drop a candidate, "
                      "and only a judged run measures accuracy",
        },
        "policies": score_rows(probes),
        "policies_not_scored": supported_policies(probes)[1],
        "policies_no_seed_budget": {n: e["overall"] for n, e in score_rows(probes, budget=False).items()},
        "spend_usd": 0,
        "notes": ["Ids, session keys, similarities and counts only; no dataset, answer or turn text."],
    }
    from lme_span_width_exit import assert_aggregate_only
    from scripts.eval_answer_only import write_harness_json

    assert_aggregate_only(doc)  # the default --out is under artifacts/committed/
    write_harness_json(doc, out)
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
    args = ap.parse_args(argv)
    if args.cmd == "probe":
        probe(args.pool, args.limit)
    else:
        score(args.out, args.probe, args.git_sha)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
