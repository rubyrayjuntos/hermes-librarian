"""Sprint 8: failure analysis of the baseline's wrong answers (free, no model calls).

probe      For every ingested question, on the reused *_eval database: re-run the flag-off prefetch
           (spans, pointers, hash), then rank ALL of the owner's embedded turns by exact cosine
           similarity to the same query embedding prefetch uses (no ANN), and record, per gold
           session, the best rank and similarity, whether it reached the block as a span or a
           pointer, and the same for each gold has_answer turn. Local JSONL, ids and numbers only.
summarize  Join the probe with the baseline trace and its two judgments (gpt-4o headline,
           gpt-4o-mini) and write one aggregate JSON: a primary bucket per wrong answer, counts per
           bucket and question type, the lever each bucket points to, derived headroom, and the
           oracle coverage of the candidate pool for a grid of (k, floor). Ids, hashes and counts
           only: no question, answer or turn text.

  python3 lme_failure_analysis.py probe
  python3 lme_failure_analysis.py summarize --out ../artifacts/committed/<file>.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
from pathlib import Path

import lme_paths

lme_paths.ensure_import_paths()
if str(lme_paths.REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(lme_paths.REPO_ROOT))

FLOOR = 0.58
K = 12
SPAN_ID_RE = re.compile(r'<span[^>]*\bid="(\d+)"')
POINTER_ID_RE = re.compile(r'<pointer[^>]*\bid="(\d+)"')

# Primary bucket order: the first that applies wins. Retrieval sub-buckets name the WORST
# missing gold session, because every gold session has to be found before the answer can be.
BUCKETS = (
    "empty_injection_nothing_above_floor",
    "empty_injection",
    "judge_disagreement",
    "gold_session_not_embedded",
    "gold_session_rank_gt_48",
    "gold_session_rank_13_48",
    "gold_session_top12_below_floor",
    "gold_session_top12_packed_out",
    "gold_session_pointer_only",
    "gold_session_present_gold_turn_missing",
    "evidence_injected_answered_wrong",
)
RETRIEVAL_ORDER = BUCKETS[3:9]
LEVERS = {
    "empty_injection_nothing_above_floor": "the similarity floor: no top-12 candidate reaches min_similarity, so the block is empty",
    "empty_injection": "landing gate / cold-start prefetch (Sprint 0 warm-up); check the race",
    "judge_disagreement": "label or judge: re-judge with the headline judge, read the gold",
    "gold_session_not_embedded": "ingest: embed the missing turns",
    "gold_session_rank_gt_48": "embedding or chunking: query rewriting, lexical or entity recall, better embedder",
    "gold_session_rank_13_48": "candidate depth: larger k with a lower floor (adaptive k, floor ladder)",
    "gold_session_top12_below_floor": "the similarity floor: lower min_similarity",
    "gold_session_top12_packed_out": "packing: cap, full_span_cap, pointer budget",
    "gold_session_pointer_only": "packing: promote pointers to spans, raise full_span_cap or the cap",
    "gold_session_present_gold_turn_missing": "within-session recall: neighbors, more turns per session",
    "evidence_injected_answered_wrong": "reader: prompt, ordering, dates in the block, answer model; or SQL aggregates",
}
READER_SUBTYPE = {
    "temporal-reasoning": "temporal reasoning",
    "knowledge-update": "knowledge update (stale or wrong value chosen)",
    "multi-session": "multi-session aggregation",
    "single-session-assistant": "assistant-turn recall",
    "single-session-preference": "preference application",
    "single-session-user": "single-session fact",
}


def session_reason(s: dict, k: int = K, floor: float = FLOOR) -> str:
    """Why one gold session missed the spans. s: {rank, sim, in_pointers, embedded_turns}."""
    if not s.get("embedded_turns"):
        return "gold_session_not_embedded"
    if s.get("in_pointers"):
        return "gold_session_pointer_only"
    rank, sim = s.get("rank"), s.get("sim")
    if rank is None or rank > 48:
        return "gold_session_rank_gt_48"
    if rank > k:
        return "gold_session_rank_13_48"
    if sim is not None and sim < floor:
        return "gold_session_top12_below_floor"
    return "gold_session_top12_packed_out"


def classify(trace: dict, probe: dict | None, correct_headline: bool, correct_mini: bool) -> str | None:
    """Primary bucket of one baseline answer judged wrong by the headline judge; None if correct."""
    if correct_headline:
        return None
    if not trace.get("injected_chars"):
        if probe is not None and probe.get("top12_at_or_above_floor") == 0:
            return "empty_injection_nothing_above_floor"
        return "empty_injection"
    if correct_mini:
        return "judge_disagreement"
    s_rec = trace.get("evidence_session_recall")
    if s_rec is not None and s_rec < 1.0:
        reasons = [session_reason(s) for s in (probe or {}).get("gold_sessions", []) if not s.get("in_spans")]
        if not reasons:
            return "gold_session_rank_gt_48"
        return min(reasons, key=RETRIEVAL_ORDER.index)
    t_rec = trace.get("evidence_turn_recall")
    if t_rec is not None and t_rec < 1.0:
        return "gold_session_present_gold_turn_missing"
    return "evidence_injected_answered_wrong"


def oracle_complete(probe: dict, k: int, floor: float) -> bool:
    """Every gold session has a turn ranked within k at similarity >= floor (exact ranking)."""
    gs = probe.get("gold_sessions") or []
    return bool(gs) and all(s.get("rank") is not None and s["rank"] <= k and (s.get("sim") or 0) >= floor
                            for s in gs)


def _load_jsonl(path) -> dict:
    out = {}
    if path and Path(path).is_file():
        for line in Path(path).read_text().splitlines():
            if line.strip():
                row = json.loads(line)
                out[row["question_id"]] = row
    return out


def summarize_rows(traces: dict, probes: dict, headline: dict, mini: dict) -> dict:
    """Counts only. traces/probes/headline/mini map question_id -> row (labels as bool)."""
    types = sorted({t.get("question_type") or "unknown" for t in headline.values()})
    qtype = {q: headline[q].get("question_type") or "unknown" for q in headline}
    # p(correct | all gold sessions injected), per type: the headroom rate for a retrieval fix
    rate = {}
    for t in types:
        comp = [q for q in headline if qtype[q] == t and (traces[q].get("evidence_session_recall") or 0) >= 1.0]
        rate[t] = (sum(1 for q in comp if headline[q]["label_correct"]) / len(comp)) if comp else 0.0
    buckets: dict = {b: [] for b in BUCKETS}
    for q in sorted(headline):
        b = classify(traces[q], probes.get(q), headline[q]["label_correct"], mini.get(q, {}).get("label_correct", False))
        if b:
            buckets[b].append(q)
    wrong = sum(len(v) for v in buckets.values())
    table = {}
    for b, qs in buckets.items():
        by_type = {t: sum(1 for q in qs if qtype[q] == t) for t in types}
        exp = None
        if b.startswith("gold_session") or b.startswith("empty_injection"):
            exp = round(sum(rate[qtype[q]] for q in qs), 1)
        entry = {"count": len(qs), "share_of_wrong": round(len(qs) / wrong, 4) if wrong else None,
                 "by_type": by_type, "lever": LEVERS[b], "headroom_upper_bound": len(qs),
                 "headroom_expected_derived": exp if exp is not None else "unknown (reader errors have no measured fix rate)",
                 "abstention_questions": sum(1 for q in qs if q.endswith("_abs")),
                 "question_ids": qs}
        if b == "evidence_injected_answered_wrong":
            entry["by_reader_subtype"] = {READER_SUBTYPE.get(t, t): by_type[t] for t in types if by_type[t]}
        table[b] = entry
    grid = {}
    with_probe = [q for q in headline if probes.get(q, {}).get("gold_sessions")]
    for k in (12, 24, 48):
        for f in (0.58, 0.55, 0.5, 0.45, 0.4, 0.0):
            grid[f"k{k}_floor{f}"] = sum(1 for q in with_probe if oracle_complete(probes[q], k, f))
    probe_identical = sum(1 for q in probes if q in traces and probes[q].get("injected_sha256") == traces[q].get("injected_sha256"))
    return {
        "wrong_headline": wrong,
        "correct_headline": sum(1 for r in headline.values() if r["label_correct"]),
        "correct_mini": sum(1 for r in mini.values() if r["label_correct"]),
        "judge_disagreements_all_500": sum(1 for q in headline if q in mini and headline[q]["label_correct"] != mini[q]["label_correct"]),
        "p_correct_given_all_gold_sessions_injected_by_type": {t: round(v, 4) for t, v in rate.items()},
        "buckets": table,
        "oracle_all_gold_sessions_within_k_and_floor": {"questions_with_gold_sessions_probed": len(with_probe), **grid},
        "probe_prefetch_identical_to_baseline": probe_identical,
        "probe_questions": len(probes),
    }


def _skey(sid: str) -> str:
    return sid.split(":", 1)[1] if ":" in sid else sid


def probe(limit: int | None) -> None:
    from scripts.eval_answer_only import apply_baseline

    from hermes_librarian.config import load_config
    from hermes_librarian.embed import vec_to_literal
    from hermes_librarian.provider import HermesLibrarianMemoryProvider
    from hermes_librarian.tokens import QUERY_TOKEN_CAP, truncate_tokens

    dataset = json.load(open(lme_paths.dataset_path()))
    ckpt = json.load(open(lme_paths.CHECKPOINT_PATH))
    owner_map, done_ingest = ckpt["owner_map"], set(ckpt["done"])
    path = lme_paths.TRACE_DIR / "failure_probe.jsonl"
    done = _load_jsonl(path)
    todo = [q for q in dataset if q["question_id"] in done_ingest and q["question_id"] not in done]
    if limit is not None:
        todo = todo[:limit]
    cfg = load_config()
    apply_baseline(cfg)
    cfg.tiered_injection = True
    provider = HermesLibrarianMemoryProvider(config=cfg)
    print(f"probe: {len(done)} done, {len(todo)} to run", flush=True)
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
        provider.config.tiered_injection = True
        injected = provider.prefetch(q["question"], session_id=f"{owner}:gen:q") or ""
        spans = [int(m) for m in SPAN_ID_RE.findall(injected)]
        pointers = [int(m) for m in POINTER_ID_RE.findall(injected)]
        enriched = provider._enrich_query(q["question"])
        emb = provider._run(provider.embedder.embed_text(truncate_tokens(enriched, QUERY_TOKEN_CAP), as_query=True),
                            timeout=30)
        gold_sids = list(q.get("answer_session_ids") or [])
        gold_keys = [f"{owner}:{s}" for s in gold_sids]

        async def _fetch():
            async with provider.pool.acquire() as conn:
                ranked = await conn.fetch(
                    "SELECT id, session_id, sim FROM (SELECT id, session_id, 1 - (embedding <=> $1::vector) AS sim "
                    "FROM conversations WHERE agent_identity = $2 AND embedding IS NOT NULL) t ORDER BY sim DESC, id",
                    vec_to_literal(emb), owner)
                gold_rows = await conn.fetch(
                    "SELECT id, session_id, content, embedding IS NOT NULL AS emb FROM conversations "
                    "WHERE agent_identity = $1 AND session_id = ANY($2::text[])", owner, gold_keys)
                return ranked, gold_rows
        ranked, gold_rows = provider._run(_fetch(), timeout=60)
        rank_of = {int(r["id"]): (i + 1, float(r["sim"])) for i, r in enumerate(ranked)}
        span_set, ptr_set = set(spans), set(pointers)
        span_sessions = {_skey(r["session_id"]) for r in ranked if int(r["id"]) in span_set}
        ptr_sessions = {_skey(r["session_id"]) for r in ranked if int(r["id"]) in ptr_set}
        gold_sessions = []
        for sid in gold_sids:
            ids = [int(r["id"]) for r in gold_rows if _skey(r["session_id"]) == sid and r["emb"]]
            best = min((rank_of[i] for i in ids if i in rank_of), default=(None, None))
            gold_sessions.append({"rank": best[0], "sim": round(best[1], 4) if best[1] is not None else None,
                                  "embedded_turns": len(ids), "in_spans": sid in span_sessions,
                                  "in_pointers": sid in ptr_sessions and sid not in span_sessions})
        gold_turn_keys = [(sid, (t.get("content") or "")[:120])
                          for sid, sess in zip(q["haystack_session_ids"], q["haystack_sessions"])
                          for t in sess if t.get("has_answer")]
        by_key = {(_skey(r["session_id"]), (r["content"] or "")[:120]): int(r["id"]) for r in gold_rows}
        gold_turns = []
        for key in gold_turn_keys:
            tid = by_key.get(key)
            rk = rank_of.get(tid) if tid is not None else None
            gold_turns.append({"found": tid is not None, "rank": rk[0] if rk else None,
                               "sim": round(rk[1], 4) if rk else None,
                               "in_spans": tid in span_set, "in_pointers": tid in ptr_set})
        row = {"question_id": qid, "question_type": q["question_type"],
               "injected_sha256": hashlib.sha256(injected.encode()).hexdigest(),
               "spans": len(spans), "pointers": len(pointers), "owner_turns_ranked": len(ranked),
               "top12_at_or_above_floor": sum(1 for r in ranked[:K] if float(r["sim"]) >= FLOOR),
               "gold_sessions": gold_sessions, "gold_turns": gold_turns}
        with open(path, "a") as fh:
            fh.write(json.dumps(row) + "\n")
    print(f"probe: wrote {path.name}", flush=True)


def summarize(out: Path, trace: Path, headline_judged: Path, mini_judged: Path, probe_path: Path, git_sha: str) -> None:
    traces = _load_jsonl(trace)
    headline = _load_jsonl(headline_judged)
    mini = _load_jsonl(mini_judged)
    probes = _load_jsonl(probe_path)
    doc = {
        "what": "Sprint 8 failure analysis of the Sprint 3 V25 baseline (tiered_on, flag off), free",
        "git_sha": git_sha,
        "inputs": {"trace": str(trace.name), "headline_judge": "openai/gpt-4o-2024-08-06 (" + headline_judged.name + ")",
                   "mini_judge": "openai/gpt-4o-mini (" + mini_judged.name + ")",
                   "probe": "exact owner-scoped cosine ranking of every embedded turn on the reused *_eval database"},
        "definitions": {
            "wrong": "judged wrong by the headline judge (gpt-4o), the baseline's 0.662",
            "primary_bucket": "first of: " + ", ".join(BUCKETS) + "; a retrieval bucket names the worst missing gold session",
            "rank": "1-based rank of the gold session's best turn among all of the owner's embedded turns, exact cosine "
                    "(the served path uses HNSW with ef_search 100, so served ranks can differ slightly)",
            "headroom_expected_derived": "sum over the bucket's questions of p(correct | all gold sessions injected) for "
                                         "that question type at baseline; an estimate, not a measurement",
        },
        "result": summarize_rows(traces, probes, headline, mini),
        "spend_usd": 0,
        "notes": ["Ids, hashes and counts only; no dataset, answer or turn text."],
    }
    Path(out).write_text(json.dumps(doc, indent=2) + "\n")
    print(f"wrote {out}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("probe")
    p.add_argument("--limit", type=int, default=None)
    s = sub.add_parser("summarize")
    s.add_argument("--out", type=Path, required=True)
    s.add_argument("--trace", type=Path, required=True)
    s.add_argument("--headline-judged", type=Path, required=True)
    s.add_argument("--mini-judged", type=Path, required=True)
    s.add_argument("--probe", type=Path, default=lme_paths.TRACE_DIR / "failure_probe.jsonl")
    s.add_argument("--git-sha", default="not recorded")
    args = ap.parse_args(argv)
    if args.cmd == "probe":
        probe(args.limit)
    else:
        summarize(args.out, args.trace, args.headline_judged, args.mini_judged, args.probe, args.git_sha)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
