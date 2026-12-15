"""Reranked deeper pool: free retrieval check (no LLM calls, no API key, nothing ships).

Today's prefetch packs the top 12 vector candidates, which hold 0.847 of gold turns. The top 48 hold
0.955 (2026-12-15-session-diversity-candidates.json, plain_k48), but the 1080-token block fits about 8
full spans. This check asks whether a small local cross-encoder (roadmap item 11's MiniLM-L6 reranker,
run in-process by fastembed, which is already a dependency) can sort a deeper pool well enough that
its top 6 or 8 hold more gold turns than today's top 12. The rule (RULE) is fixed before the run.

rerank   One pass on Ray's machine over the reused *_eval database. Reads the session-diversity probe
         (candidate turn ids in vector order), fetches each question's candidate turn text
         (owner-scoped, read-only), scores (question, turn) pairs with the cross-encoder, and writes
         local JSONL with ids, scores and the rerank latency only. No text is written.
score    No database. Replays vector top-N against reranked top-N from 24 or 48 candidates, applies
         RULE, and writes one aggregate JSON (counts, means, latencies; no ids of turns, no text).

Candidate recall is necessary, not sufficient: the packer and the 1080 cap still decide what is
rendered, and only a judged run measures accuracy.

  python3 lme_rerank_exit.py rerank [--model Xenova/ms-marco-MiniLM-L-6-v2] [--limit N]
  python3 lme_rerank_exit.py score --out ../artifacts/committed/<date>-rerank-candidates.json
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

import lme_paths

lme_paths.ensure_import_paths()
if str(lme_paths.REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(lme_paths.REPO_ROOT))

from lme_session_diversity import PROBE_NAME, _load_jsonl, _mean, question_metrics  # noqa: E402

DEFAULT_MODEL = "Xenova/ms-marco-MiniLM-L-6-v2"  # roadmap item 11's MiniLM-L6 reranker, 0.08 GB ONNX
RERANK_NAME = "rerank_scores.jsonl"
MAX_POOL = 48
DOC_CHARS = 2000  # the cross-encoder reads at most 512 tokens; longer text is cut before scoring

# Candidate sets replayed by 'score'. vector_* is today's order; rerank* sorts the first `pool`
# vector candidates by cross-encoder score and keeps `n`.
POLICIES: dict[str, dict] = {
    "vector_top6": {"order": "vector", "pool": 6, "n": 6},
    "vector_top8": {"order": "vector", "pool": 8, "n": 8},
    "vector_top12": {"order": "vector", "pool": 12, "n": 12},  # today's candidates
    "rerank12_top8": {"order": "rerank", "pool": 12, "n": 8},
    "rerank24_top6": {"order": "rerank", "pool": 24, "n": 6},
    "rerank24_top8": {"order": "rerank", "pool": 24, "n": 8},
    "rerank48_top6": {"order": "rerank", "pool": 48, "n": 6},
    "rerank48_top8": {"order": "rerank", "pool": 48, "n": 8},
}

# Fixed before the run (proposed 2026-12-15; Ray may change it before 'score' is first run, not after).
RULE: dict[str, Any] = {
    "judged_arms": ["rerank48_top6", "rerank48_top8"],
    "r1": "mean turn recall at least 0.03 above vector_top12 (today's 12 candidates) using only 6 or 8 slots",
    "r1_min_gain_vs_top12": 0.03,
    "r2": "questions with every gold turn among the candidates: at least +10 net against vector top-N, same N",
    "r2_net_min": 10,
    "r3": "no question type's mean turn recall drops more than 0.01 against vector top-N, same N "
          "(single-session-preference up to 0.05, as in the span-width rule)",
    "r3_type_drop_max": 0.01,
    "r3_type_drop_exempt": {"single-session-preference": 0.05},
    "r4": "rerank latency p95 at most 0.30 s per question on the machine that ran it (added to prefetch)",
    "r4_latency_p95_max_s": 0.30,
    "after_pass": "a free packing exit with real blocks, then a judged run only with Ray's OK",
}


# ---- pure replay (no database) ---------------------------------------------------------------

def choose(cands: list[dict], scores: list | None, policy: dict) -> list[dict]:
    """The candidates a policy keeps. Secret-flagged candidates are dropped first (as prefetch does).
    Rerank order is score descending, ties by vector rank; an unscored candidate sorts last."""
    pool = [(i, c) for i, c in enumerate(cands[:int(policy["pool"])]) if not c.get("secret")]
    if policy["order"] == "rerank":
        if scores is None:
            raise ValueError("rerank policy needs scores")
        def key(item):
            s = scores[item[0]] if item[0] < len(scores) else None
            return (s is None, -(s if s is not None else 0.0), item[0])
        pool.sort(key=key)
    return [c for _i, c in pool[:int(policy["n"])]]


def _aggregate(per_q: dict) -> dict:
    rows = list(per_q.values())
    return {"questions": len(rows),
            "all_gold_turns_in_candidates": sum(1 for m in rows if m["all_gold_turns"]),
            "all_gold_sessions_in_candidates": sum(1 for m in rows if m["all_gold_sessions"]),
            "mean_turn_recall": _mean([m["turn_recall"] for m in rows])}


def _pct(values, q):
    vals = sorted(v for v in values if v is not None)
    if not vals:
        return None
    return round(vals[min(len(vals) - 1, int(round(q * (len(vals) - 1))))], 4)


def verdict(entry: dict, same_n: dict, top12: dict, latency_p95: float | None) -> dict:
    gained = sum(1 for q, m in entry["per_q"].items() if m["all_gold_turns"] and not same_n["per_q"][q]["all_gold_turns"])
    lost = sum(1 for q, m in entry["per_q"].items() if same_n["per_q"][q]["all_gold_turns"] and not m["all_gold_turns"])
    drops = {t: round((same_n["by_type"][t]["mean_turn_recall"] or 0) - (a["mean_turn_recall"] or 0), 4)
             for t, a in entry["by_type"].items()}
    mine, base12 = entry["overall"]["mean_turn_recall"] or 0, top12["overall"]["mean_turn_recall"] or 0
    checks = {
        "r1_gain_vs_top12": {"value": round(mine - base12, 4), "pass": mine - base12 >= RULE["r1_min_gain_vs_top12"]},
        "r2_all_gold_turns_net": {"value": gained - lost, "gained": gained, "lost": lost,
                                  "pass": gained - lost >= RULE["r2_net_min"]},
        "r3_type_drop": {"value": drops, "pass": all(
            d <= RULE["r3_type_drop_exempt"].get(t, RULE["r3_type_drop_max"]) for t, d in drops.items())},
        "r4_latency_p95": {"value": latency_p95,
                           "pass": latency_p95 is not None and latency_p95 <= RULE["r4_latency_p95_max_s"]},
    }
    return {"passes": all(c["pass"] for c in checks.values()), "checks": checks}


def score_rows(probes: dict, reranks: dict) -> dict:
    """Counts only. Questions without a rerank row, or probed shallower than MAX_POOL, are refused."""
    missing = sorted(q for q in probes if q not in reranks)
    if missing:
        raise ValueError(f"{len(missing)} probed questions have no rerank row; run 'rerank' first")
    shallow = sorted(q for q, r in probes.items() if int(r.get("pool") or 0) < MAX_POOL)
    if shallow:
        raise ValueError(f"{len(shallow)} probe rows are shallower than {MAX_POOL}; rerun the probe")
    qtype = {q: r.get("question_type") or "unknown" for q, r in probes.items()}
    types = sorted(set(qtype.values()))
    out: dict = {}
    for name, pol in POLICIES.items():
        per_q = {q: question_metrics(r, choose(r.get("candidates") or [], reranks[q].get("scores"), pol))
                 for q, r in probes.items()}
        out[name] = {"policy": dict(pol), "per_q": per_q, "overall": _aggregate(per_q),
                     "by_type": {t: _aggregate({q: m for q, m in per_q.items() if qtype[q] == t}) for t in types}}
    lat = [r.get("latency_s") for r in reranks.values() if r.get("question_id") in probes]
    latency = {"p50": _pct(lat, 0.5), "p95": _pct(lat, 0.95), "max": _pct(lat, 1.0)}
    for name in RULE["judged_arms"]:
        same_n = out[f"vector_top{POLICIES[name]['n']}"]
        out[name]["verdict"] = verdict(out[name], same_n, out["vector_top12"], latency["p95"])
    models = sorted({str(r.get("model")) for r in reranks.values()})
    unscored = sum(1 for q in probes for s in (reranks[q].get("scores") or [])[:MAX_POOL] if s is None)
    return {"policies": {n: {k: v for k, v in e.items() if k != "per_q"} for n, e in out.items()},
            "rerank_latency_s": latency, "models": models, "unscored_candidates": unscored}


# ---- database pass (Ray's machine) ------------------------------------------------------------

def rerank(model: str, limit: int | None) -> None:
    from scripts.eval_answer_only import validate_harness_dsn

    from hermes_librarian.config import load_config
    from hermes_librarian.provider import HermesLibrarianMemoryProvider

    cfg = load_config()
    validate_harness_dsn(cfg.dsn)  # before provider init, which applies migrations
    probes = _load_jsonl(lme_paths.TRACE_DIR / PROBE_NAME)
    if not probes:
        raise SystemExit("rerank: no probe rows; run 'lme_session_diversity.py probe' first")
    dataset = {q["question_id"]: q for q in json.load(open(lme_paths.dataset_path()))}
    owner_map = json.load(open(lme_paths.CHECKPOINT_PATH))["owner_map"]
    path = lme_paths.TRACE_DIR / RERANK_NAME
    done = {q for q, r in _load_jsonl(path).items() if r.get("model") == model}
    todo = [q for q in probes if q not in done and q in dataset]
    if limit is not None:
        todo = todo[:limit]

    from fastembed.rerank.cross_encoder import TextCrossEncoder

    encoder = TextCrossEncoder(model_name=model)
    provider = HermesLibrarianMemoryProvider(config=cfg)
    print(f"rerank: {model}, {len(done)} done, {len(todo)} to run", flush=True)
    for qid in todo:
        owner = owner_map[qid]
        for _attempt in range(12):
            provider.initialize(session_id=f"{owner}:gen", agent_identity=owner)
            if getattr(provider, "pool", None) is not None:
                break
            time.sleep(10)
        else:
            raise SystemExit("rerank: provider init incomplete after retries; no row written")
        cands = (probes[qid].get("candidates") or [])[:MAX_POOL]
        ids = [c["turn_id"] for c in cands if c.get("turn_id") is not None]

        async def _texts():
            async with provider.pool.acquire() as conn:
                return await conn.fetch(
                    "SELECT id, content FROM conversations WHERE agent_identity = $1 AND id = ANY($2::bigint[])",
                    owner, ids)
        text = {int(r["id"]): (r["content"] or "")[:DOC_CHARS] for r in provider._run(_texts(), timeout=60)}
        scored = [i for i, c in enumerate(cands) if c.get("turn_id") in text]
        t0 = time.monotonic()
        raw = list(encoder.rerank(dataset[qid]["question"], [text[cands[i]["turn_id"]] for i in scored]))
        latency = time.monotonic() - t0
        scores: list = [None] * len(cands)
        for i, s in zip(scored, raw):
            scores[i] = round(float(s), 6)
        with open(path, "a") as fh:
            fh.write(json.dumps({"question_id": qid, "model": model, "pool": len(cands),
                                 "scores": scores, "latency_s": round(latency, 4)}) + "\n")
    provider.shutdown()
    print(f"rerank: wrote {path.name}", flush=True)


def score(out: Path, git_sha: str, model: str) -> None:
    probes = _load_jsonl(lme_paths.TRACE_DIR / PROBE_NAME)
    reranks = {q: r for q, r in _load_jsonl(lme_paths.TRACE_DIR / RERANK_NAME).items() if r.get("model") == model}
    doc = {
        "what": "Reranked deeper pool: vector top-N vs cross-encoder top-N of 24 or 48 candidates "
                "(free, no LLM calls)",
        "git_sha": git_sha,
        "inputs": {"probe": PROBE_NAME, "rerank": RERANK_NAME, "model": model, "doc_chars": DOC_CHARS},
        "rule": RULE,
        "result": score_rows(probes, reranks),
        "definitions": {
            "candidate_set": "the turns a policy keeps after the secret filter; no seed budget or packing",
            "caveat": "necessary, not sufficient: the packer and the 1080 cap decide what renders, "
                      "and only a judged run measures accuracy",
        },
        "spend_usd": 0,
        "notes": ["Counts, means and latencies only; no dataset, answer or turn text, no turn ids."],
    }
    from lme_span_width_exit import assert_aggregate_only
    from scripts.eval_answer_only import write_harness_json

    assert_aggregate_only(doc)
    write_harness_json(doc, out)
    print(f"wrote {out}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("rerank")
    r.add_argument("--model", default=DEFAULT_MODEL)
    r.add_argument("--limit", type=int, default=None)
    s = sub.add_parser("score")
    s.add_argument("--out", type=Path, required=True)
    s.add_argument("--model", default=DEFAULT_MODEL)
    s.add_argument("--git-sha", default="not recorded")
    args = ap.parse_args(argv)
    if args.cmd == "rerank":
        rerank(args.model, args.limit)
    else:
        score(args.out, args.git_sha, args.model)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
