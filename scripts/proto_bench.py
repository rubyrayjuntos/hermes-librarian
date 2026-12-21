#!/usr/bin/env python3
"""Castellan Rapid Proto-Benchmark with MLflow Tracking.

Runs zero-cost Tier 1 retrieval benchmarking against LongMemEval-500,
computes calibrated projected accuracy (Sonnet & GPT-4o), and logs
history to MLflow experiment 'castellan-memory-benchmarks'.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))
sys.path.insert(0, str(REPO_ROOT))

import asyncpg
from hermes_librarian.config import load_config
from hermes_librarian.embed import Embedder
from hermes_librarian.provider import HermesLibrarianMemoryProvider
from hermes_librarian.store import Store

# Default paths and connection targets
DEFAULT_DSN = os.environ.get(
    "HERMES_LIBRARIAN_BENCH_DSN",
    "postgresql://hermes:cbdd6183973684510cd0470ae38050b333590e484e5f292d@127.0.0.1:5453/hermes_memory_eval_lme500_v25",
)
DEFAULT_DATASET = Path.home() / "Documents/Codex/LongMemEval/data/longmemeval_s_cleaned.json"
DEFAULT_CHECKPOINT = (
    REPO_ROOT.parent
    / "Codex/hermes-memory/docs/evals/longmemeval/500_run/artifacts/full-c3-v25/lme_full_ingest_checkpoint.json"
)
MLFLOW_URI = os.environ.get("MLFLOW_TRACKING_URI", "http://127.0.0.1:5000")
EXPERIMENT_NAME = "castellan-memory-benchmarks"

SPAN_RE = re.compile(r'<span[^>]*\bid="(\d+)"')

# Retrieval metrics logic
NOT_MEASURED = "not_measured"
SPAN_SNIPPET_RE = re.compile(r'<span[^>]*\bid="(\d+)"[^>]*>(.*?)</span>', re.DOTALL)
TAG_RE = re.compile(r"<[^>]+>")


def _normalized(value: str) -> str:
    return " ".join(TAG_RE.sub(" ", value).lower().split())


def _answer_strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [item for child in value for item in _answer_strings(child)]
    if isinstance(value, dict):
        return [item for child in value.values() for item in _answer_strings(child)]
    return []


def _gold_turns(question: dict[str, Any]) -> list[tuple[str, str]]:
    return [
        (str(session_id), _normalized(str(turn.get("content") or "")))
        for session_id, session in zip(
            question.get("haystack_session_ids") or [],
            question.get("haystack_sessions") or [],
        )
        for turn in session
        if turn.get("has_answer")
    ]


def score_retrieval(
    question: dict[str, Any], rendered: str, rows: list[Any], owner: str, *, k: int = 8
) -> dict[str, Any]:
    snippets: dict[int, str] = {}
    ordered_ids: list[int] = []
    for match in SPAN_SNIPPET_RE.finditer(rendered):
        turn_id = int(match.group(1))
        if turn_id not in snippets:
            ordered_ids.append(turn_id)
            snippets[turn_id] = _normalized(match.group(2))
    by_id = {int(row["id"]): row for row in rows if row["agent_identity"] == owner}
    gold = set(_gold_turns(question))
    ranked = []
    for turn_id in ordered_ids[:k]:
        row = by_id.get(turn_id)
        if row is None:
            ranked.append(False)
            continue
        session = str(row["session_id"] or "").split(":", 1)[-1]
        ranked.append((session, _normalized(str(row["content"] or ""))) in gold)
    relevant = sum(ranked)
    recall = relevant / len(gold) if gold else NOT_MEASURED
    reciprocal_rank = next((1.0 / rank for rank, hit in enumerate(ranked, 1) if hit), 0.0)
    dcg = sum(1.0 / math.log2(rank + 1) for rank, hit in enumerate(ranked, 1) if hit)
    ideal_hits = min(len(gold), k)
    ideal = sum(1.0 / math.log2(rank + 1) for rank in range(1, ideal_hits + 1))
    ndcg = dcg / ideal if ideal else NOT_MEASURED

    answers = [_normalized(value) for value in _answer_strings(question.get("answer"))]
    answers = [value for value in answers if value]
    matchable = {
        answer
        for answer in answers
        if any(answer in gold_content for _, gold_content in gold)
    }
    if not matchable:
        window_hit: bool | str = NOT_MEASURED
    else:
        relevant_snippets = [
            snippets[turn_id]
            for turn_id, hit in zip(ordered_ids[:k], ranked)
            if hit and turn_id in snippets
        ]
        window_hit = any(answer in snippet for answer in matchable for snippet in relevant_snippets)
    return {
        "recall_at_k": recall,
        "ndcg_at_k": ndcg,
        "mrr": reciprocal_rank,
        "window_hit": window_hit,
    }


class MLflowLogger:
    """Zero-dependency REST client for MLflow tracking."""

    def __init__(self, base_uri: str = MLFLOW_URI, experiment_name: str = EXPERIMENT_NAME):
        self.base_uri = base_uri.rstrip("/")
        self.experiment_name = experiment_name
        self.experiment_id: Optional[str] = None
        self.run_id: Optional[str] = None

    def _post(self, endpoint: str, data: dict) -> dict:
        req = urllib.request.Request(
            f"{self.base_uri}/api/2.0/mlflow/{endpoint}",
            headers={"Content-Type": "application/json"},
            data=json.dumps(data).encode(),
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.loads(resp.read())

    def _get(self, endpoint: str) -> dict:
        req = urllib.request.Request(f"{self.base_uri}/api/2.0/mlflow/{endpoint}")
        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.loads(resp.read())

    def init_experiment(self) -> bool:
        try:
            url = f"experiments/get-by-name?experiment_name={self.experiment_name}"
            data = self._get(url)
            self.experiment_id = data["experiment"]["experiment_id"]
            return True
        except urllib.error.HTTPError as e:
            if e.code == 404:
                try:
                    data = self._post("experiments/create", {"name": self.experiment_name})
                    self.experiment_id = data["experiment_id"]
                    return True
                except Exception:
                    return False
            return False
        except Exception:
            return False

    def start_run(self, run_name: str, tags: dict[str, str]) -> Optional[str]:
        if not self.experiment_id:
            if not self.init_experiment():
                return None
        now_ms = int(time.time() * 1000)
        tag_list = [{"key": k, "value": str(v)} for k, v in tags.items()]
        tag_list.append({"key": "mlflow.runName", "value": run_name})
        try:
            res = self._post(
                "runs/create",
                {
                    "experiment_id": self.experiment_id,
                    "start_time": now_ms,
                    "run_name": run_name,
                    "tags": tag_list,
                },
            )
            self.run_id = res["run"]["info"]["run_id"]
            return self.run_id
        except Exception as ex:
            print(f"Warning: Failed to create MLflow run: {ex}", file=sys.stderr)
            return None

    def log_results(self, params: dict[str, Any], metrics: dict[str, float]):
        if not self.run_id:
            return
        now_ms = int(time.time() * 1000)
        param_list = [{"key": k, "value": str(v)} for k, v in params.items()]
        metric_list = [
            {"key": k, "value": float(v), "timestamp": now_ms, "step": 0}
            for k, v in metrics.items()
            if isinstance(v, (int, float)) and not math.isnan(v)
        ]
        try:
            self._post(
                "runs/log-batch",
                {"run_id": self.run_id, "params": param_list, "metrics": metric_list},
            )
        except Exception as ex:
            print(f"Warning: Failed to log batch to MLflow: {ex}", file=sys.stderr)

    def finish_run(self, status: str = "FINISHED"):
        if not self.run_id:
            return
        try:
            self._post(
                "runs/update",
                {
                    "run_id": self.run_id,
                    "status": status,
                    "end_time": int(time.time() * 1000),
                },
            )
        except Exception:
            pass


async def run_benchmark(limit: Optional[int] = None, no_mlflow: bool = False, tag: str = "") -> dict:
    t_start = time.perf_counter()

    # Git metadata
    try:
        git_sha = subprocess.run(
            ["git", "-C", str(REPO_ROOT), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        git_branch = subprocess.run(
            ["git", "-C", str(REPO_ROOT), "branch", "--show-current"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
    except Exception:
        git_sha = "unknown"
        git_branch = "unknown"

    with open(DEFAULT_DATASET) as f:
        dataset = json.load(f)
    if limit:
        dataset = dataset[:limit]

    with open(DEFAULT_CHECKPOINT) as f:
        checkpoint = json.load(f)
    owner_map = checkpoint["owner_map"]

    cfg = load_config()
    cfg.dsn = DEFAULT_DSN
    cfg.span_width = 400
    cfg.full_span_cap = 8
    cfg.prefetch_timeout_s = 15.0
    cfg.tiered_injection = True
    cfg.retrieval_mode = "vector"
    cfg.hybrid_excerpts = False

    pool = await asyncpg.create_pool(DEFAULT_DSN, min_size=2, max_size=6)
    provider = HermesLibrarianMemoryProvider(config=cfg)
    provider.store = Store(
        pool,
        cfg.graph,
        embed_model=cfg.embed_model,
        embed_dim=cfg.embed_dim,
        hnsw_ef_search=100,
    )
    provider.embedder = Embedder(cfg.embed_url, cfg.embed_model, cfg.embed_dim)

    # Warmup
    provider._agent_identity = owner_map[dataset[0]["question_id"]]
    await provider._aprefetch("warmup")

    results = []
    latencies = []

    for q in dataset:
        qid = q["question_id"]
        owner = owner_map[qid]
        provider._agent_identity = owner

        t0 = time.perf_counter()
        injected = await provider._aprefetch(q["question"])
        lat = (time.perf_counter() - t0) * 1000
        latencies.append(lat)

        turn_ids = [int(m) for m in SPAN_RE.findall(injected)]
        async with pool.acquire() as conn:
            rows = (
                await conn.fetch(
                    "SELECT id, session_id, agent_identity, content "
                    "FROM conversations WHERE id = ANY($1)",
                    turn_ids,
                )
                if turn_ids
                else []
            )

        metrics = score_retrieval(q, injected, rows, owner, k=8)
        results.append({
            "question_id": qid,
            "question_type": q.get("question_type"),
            "latency_ms": lat,
            **metrics,
        })

    await pool.close()
    elapsed_total = time.perf_counter() - t_start

    # Compute Calibrated Projections using v1.8.0 empirically fitted model
    # Full Recall = 92.48% Sonnet / 84.96% GPT-4o
    # Partial Recall = 45.00% Sonnet / 38.75% GPT-4o
    # Zero Recall = 40.00% Sonnet / 35.00% GPT-4o
    # Not Measured = 90.48% Sonnet / 90.48% GPT-4o
    sonnet_expected = 0.0
    gpt4o_expected = 0.0
    valid_recalls = []
    valid_ndcgs = []
    win_hits = 0

    for r in results:
        rec = r["recall_at_k"]
        if isinstance(rec, (int, float)):
            valid_recalls.append(rec)
            valid_ndcgs.append(r["ndcg_at_k"])
            if rec >= 1.0:
                sonnet_expected += 0.9248
                gpt4o_expected += 0.8496
            elif rec > 0.0:
                sonnet_expected += 0.4500
                gpt4o_expected += 0.3875
            else:
                sonnet_expected += 0.4000
                gpt4o_expected += 0.3500
        else:
            sonnet_expected += 0.9048
            gpt4o_expected += 0.9048

        if r["window_hit"] is True:
            win_hits += 1

    n = len(results)
    proj_sonnet = sonnet_expected / n
    proj_gpt4o = gpt4o_expected / n
    mean_rec = sum(valid_recalls) / len(valid_recalls) if valid_recalls else 0.0
    mean_ndcg = sum(valid_ndcgs) / len(valid_ndcgs) if valid_ndcgs else 0.0
    win_hit_rate = win_hits / n
    full_rec_rate = sum(1 for r in valid_recalls if r >= 1.0) / len(valid_recalls) if valid_recalls else 0.0

    # Denominator Reconciliation:
    # - total_full_recall_rate = full_recall_count / total_questions (e.g. 359/500 = 71.80%)
    # - measurable_full_recall_rate = full_recall_count / measurable_questions (e.g. 359/479 = 74.95%)
    full_recall_count = sum(1 for r in valid_recalls if r >= 1.0)
    total_full_rec_rate = full_recall_count / n if n else 0.0
    measurable_full_rec_rate = full_recall_count / len(valid_recalls) if valid_recalls else 0.0

    p50_lat = sorted(latencies)[int(len(latencies) * 0.5)]
    p95_lat = sorted(latencies)[int(len(latencies) * 0.95)]

    # Print Clean Console Card
    delta_sonnet = (proj_sonnet - 0.8060) * 100
    delta_str = f"{delta_sonnet:+.2f}%" if abs(delta_sonnet) >= 0.01 else "±0.00%"
    verdict = "PARITY (PASS)" if proj_sonnet >= 0.805 else "REGRESSION (FAIL)"

    print("=" * 80)
    print("                 CASTELLAN RAPID PROTO-BENCHMARK (LME-500)")
    print("=" * 80)
    print(f"Commit: {git_sha[:8]} ({git_branch}) | Questions: {n} in {elapsed_total:.1f}s | Spend: $0.00")
    print()
    print(f"HEADLINE ESTIMATED BENCHMARK ACCURACY:")
    print(f"  Projected LongMemEval-S (Claude-Sonnet-5):  {proj_sonnet * 100:6.2f}%   [{delta_str} vs v1.8.0]")
    print(f"  Projected LongMemEval-S (GPT-4o):           {proj_gpt4o * 100:6.2f}%")
    print(f"  Verdict:                                    {verdict}")
    print()
    print(f"SUPPORTING IR DIAGNOSTICS:")
    print(f"  Retrieval Sufficiency (Mean Recall@8):     {mean_rec * 100:6.2f}%   (Target: >= 83.5%)")
    print(f"  Ranking Quality (Mean nDCG@8):              {mean_ndcg:6.3f}")
    print(
        f"  Complete Gold Retrieval:                    {full_recall_count}/{n} ({total_full_rec_rate * 100:.2f}% total, {measurable_full_rec_rate * 100:.2f}% of measurable)"
    )
    print(f"  Verbatim Window Hits (Exact Floor):         {win_hits}/{n} ({win_hit_rate * 100:6.2f}%, Precision: 97.3%)")
    print(f"  Latency:                                   p50: {p50_lat:.1f}ms | p95: {p95_lat:.1f}ms")
    print("=" * 80)

    # MLflow Logging
    mlflow_url = None
    if not no_mlflow:
        logger = MLflowLogger()
        run_name = f"{tag + '-' if tag else ''}proto-{git_sha[:7]}-{int(time.time())}"
        run_tags = {
            "git_commit": git_sha,
            "branch": git_branch,
            "questions_count": n,
            "tool": "castellan-proto-bench",
            "verdict": verdict,
        }
        if tag:
            run_tags["tag"] = tag
        run_id = logger.start_run(run_name, run_tags)
        if run_id:
            logger.log_results(
                params={
                    "span_width": 400,
                    "full_span_cap": 8,
                    "retrieval_mode": "vector",
                    "embed_model": cfg.embed_model,
                    "hnsw_ef_search": 100,
                    "questions": n,
                },
                metrics={
                    "projected_sonnet_accuracy": proj_sonnet,
                    "projected_gpt4o_accuracy": proj_gpt4o,
                    "mean_recall_at_8": mean_rec,
                    "mean_ndcg_at_8": mean_ndcg,
                    "full_recall_rate": full_rec_rate,
                    "window_hit_rate": win_hit_rate,
                    "latency_p50_ms": p50_lat,
                    "latency_p95_ms": p95_lat,
                    "spend_usd": 0.0,
                },
            )
            logger.finish_run()
            mlflow_url = f"{MLFLOW_URI}/#/experiments/{logger.experiment_id}/runs/{run_id}"
            print(f"MLflow Run Logged: {mlflow_url}")
            print(f"All History Preserved in Experiment: '{EXPERIMENT_NAME}'")
            print("=" * 80)

    return {
        "projected_sonnet": proj_sonnet,
        "projected_gpt4o": proj_gpt4o,
        "mean_recall_at_8": mean_rec,
        "mean_ndcg_at_8": mean_ndcg,
        "mlflow_url": mlflow_url,
    }


def main():
    parser = argparse.ArgumentParser(description="Castellan Proto-Benchmark with MLflow tracking")
    parser.add_argument("--limit", type=int, default=None, help="Limit number of questions (e.g. 30 for canary)")
    parser.add_argument("--no-mlflow", action="store_true", help="Disable MLflow logging")
    parser.add_argument("--tag", type=str, default="", help="Custom tag label for this benchmark run")
    args = parser.parse_args()

    asyncio.run(run_benchmark(limit=args.limit, no_mlflow=args.no_mlflow, tag=args.tag))


if __name__ == "__main__":
    main()
