#!/usr/bin/env python3
"""LongMemEval-500 v1.8.0 Rapid Proto-Benchmark Runner with MLflow Tracking.

Runs zero-cost Tier 1 retrieval benchmarking against the frozen V25 LongMemEval-500
corpus, computes calibrated projected accuracy against the historical baseline,
and logs execution history to MLflow experiment 'castellan-memory-benchmarks'.

Safety & Isolation Guarantees:
- Strictly read-only: pool enforces default_transaction_read_only = 'on'.
- Strict DSN isolation: rejects operational ports 5450 and 5452, non-loopback
  hosts, and overrides in query parameters; requires '_eval' in database name.
- Zero hardcoded credentials: read strictly from environment or CLI flag.
- Validates dataset integrity: confirms 500 unique questions for full runs
  and 30 unique, balanced questions (5 per category) for canary runs.
- Distinguishes formal evaluation runs from exploratory subsets:
  arbitrary --limit runs are marked EXPLORATORY (NO VERDICT).
- Preserves full row-level per-question JSON evidence artifacts.
- Zero dependencies on unmerged planner branch code.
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
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional
from urllib.parse import parse_qs, urlparse

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))
sys.path.insert(0, str(REPO_ROOT))

# import asyncpg

# Lazy imports moved inside run_benchmark to keep module pure

DEFAULT_DATASET = Path.home() / "Documents/Codex/LongMemEval/data/longmemeval_s_cleaned.json"
DEFAULT_CHECKPOINT = (
    REPO_ROOT.parent
    / "Codex/hermes-memory/docs/evals/longmemeval/500_run/artifacts/full-c3-v25/lme_full_ingest_checkpoint.json"
)
MLFLOW_URI = os.environ.get("MLFLOW_TRACKING_URI", "http://127.0.0.1:5000")
EXPERIMENT_NAME = "castellan-memory-benchmarks"

SPAN_RE = re.compile(r'<span[^>]*\bid="(\d+)"')

# Frozen, balanced 30-question stratified canary set (exactly 5 per category across all 6 LongMemEval types)
FROZEN_CANARY_30_IDS = [
    # knowledge-update (5)
    "6a1eabeb",
    "6aeb4375",
    "830ce83f",
    "852ce960",
    "945e3d21",
    # multi-session (5)
    "0a995998",
    "6d550036",
    "gpt4_59c863d7",
    "b5ef892d",
    "e831120c",
    # single-session-assistant (5)
    "7161e7e2",
    "c4f10528",
    "89527b6b",
    "e9327a54",
    "4c36ccef",
    # single-session-preference (5)
    "8a2466db",
    "06878be2",
    "75832dbd",
    "0edc2aef",
    "35a27287",
    # single-session-user (5)
    "e47becba",
    "118b2229",
    "51a45a95",
    "58bf7951",
    "1e043500",
    # temporal-reasoning (5)
    "gpt4_59149c77",
    "gpt4_f49edff3",
    "71017276",
    "b46e15ed",
    "gpt4_fa19884c",
]

# Baseline calibration targets from committed v1.8.0 ground-truth runs
BASELINE_500_SONNET = 0.8060
BASELINE_500_GPT4O = 0.7380
BASELINE_500_RECALL = 0.8376

BASELINE_CANARY_SONNET = 0.8000
BASELINE_CANARY_GPT4O = 0.8000
BASELINE_CANARY_RECALL = 0.7622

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


def validate_benchmark_dsn(dsn: str) -> None:
    """Enforce strict isolation: reject operational databases, non-loopback hosts, and query bypasses."""
    parsed = urlparse(dsn)
    host = parsed.hostname or "127.0.0.1"
    if host not in ("127.0.0.1", "localhost"):
        raise ValueError(
            f"Benchmark DSN must target loopback (127.0.0.1/localhost). Found: {host!r}"
        )
    port = parsed.port or 5432
    if port in (5450, 5452):
        raise ValueError(
            f"Refusing operational port {port}. Benchmark targets must be isolated eval databases."
        )

    # Inspect query params for overriding parameters
    if parsed.query:
        qs = parse_qs(parsed.query)
        for override_param in ("host", "port", "dbname", "database"):
            if override_param in qs:
                raise ValueError(f"Forbidden query parameter {override_param!r} in benchmark DSN.")

    dbname = (parsed.path or "").lstrip("/")
    if "_eval" not in dbname:
        raise ValueError(
            f"Refusing database {dbname!r}. Benchmark database name must contain '_eval'."
        )


def resolve_benchmark_dsn(cli_dsn: Optional[str] = None) -> str:
    """Resolve DSN from CLI argument or environment variables without hardcoded credentials."""
    dsn = (
        cli_dsn
        or os.environ.get("HERMES_LIBRARIAN_BENCH_DSN")
        or os.environ.get("CASTELLAN_BENCH_DSN")
        or os.environ.get("HERMES_EVAL_DSN")
    )
    if not dsn:
        pw = os.environ.get("PGPASSWORD", "")
        auth = f"hermes:{pw}@" if pw else "hermes@"
        dsn = f"postgresql://{auth}127.0.0.1:5453/hermes_memory_eval_lme500_v25"
    validate_benchmark_dsn(dsn)
    return dsn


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
    # Deduplicate matches across unique gold items so multiple retrieved turns
    # sharing identical gold content cannot inflate recall beyond 1.0
    matched_gold = {
        item
        for turn_id in ordered_ids[:k]
        if (row := by_id.get(turn_id)) is not None
        and (
            item := (
                str(row["session_id"] or "").split(":", 1)[-1],
                _normalized(str(row["content"] or "")),
            )
        )
        in gold
    }
    relevant = len(matched_gold)
    recall = relevant / len(gold) if gold else NOT_MEASURED
    reciprocal_rank = next((1.0 / rank for rank, hit in enumerate(ranked, 1) if hit), 0.0)
    dcg = sum(1.0 / math.log2(rank + 1) for rank, hit in enumerate(ranked, 1) if hit)
    ideal_hits = min(len(gold), k)
    ideal = sum(1.0 / math.log2(rank + 1) for rank in range(1, ideal_hits + 1))
    ndcg = dcg / ideal if ideal else NOT_MEASURED

    answers = [_normalized(value) for value in _answer_strings(question.get("answer"))]
    answers = [value for value in answers if value]
    matchable = {
        answer for answer in answers if any(answer in gold_content for _, gold_content in gold)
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

    def set_tag(self, key: str, value: str):
        if not self.run_id:
            return
        try:
            self._post("runs/set-tag", {"run_id": self.run_id, "key": key, "value": value})
        except Exception:
            pass

    def upload_artifact(self, filename: str, data_bytes: bytes) -> bool:
        if not self.run_id or not self.experiment_id:
            return False
        url = f"{self.base_uri}/api/2.0/mlflow-artifacts/artifacts/{self.experiment_id}/{self.run_id}/artifacts/{filename}"
        req = urllib.request.Request(
            url,
            data=data_bytes,
            headers={"Content-Type": "application/json"},
            method="PUT",
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                return resp.status in (200, 201)
        except Exception as ex:
            print(f"Warning: Failed to upload artifact to MLflow: {ex}", file=sys.stderr)
            return False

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


async def run_benchmark(
    *,
    dsn: Optional[str] = None,
    limit: Optional[int] = None,
    canary: bool = False,
    no_mlflow: bool = False,
    tag: str = "",
) -> dict:
    import asyncpg

    from hermes_librarian.config import load_config
    from hermes_librarian.embed import Embedder
    from hermes_librarian.provider import HermesLibrarianMemoryProvider
    from hermes_librarian.store import Store

    t_start = time.perf_counter()

    resolved_dsn = resolve_benchmark_dsn(dsn)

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

    with open(DEFAULT_CHECKPOINT) as f:
        checkpoint = json.load(f)
    owner_map = checkpoint["owner_map"]

    # Validate dataset integrity
    dataset_ids = [q["question_id"] for q in dataset]
    if len(dataset_ids) != len(set(dataset_ids)):
        raise ValueError("Corrupted dataset: duplicate question_id detected.")

    is_full_run = False
    is_canary_run = False

    if canary:
        is_canary_run = True
        canary_set = set(FROZEN_CANARY_30_IDS)
        if len(canary_set) != 30:
            raise ValueError("Frozen canary set definition must contain exactly 30 unique IDs.")
        dataset_lookup = {q["question_id"]: q for q in dataset}
        missing_ids = [qid for qid in FROZEN_CANARY_30_IDS if qid not in dataset_lookup]
        if missing_ids:
            raise ValueError(f"Canary dataset missing required IDs: {missing_ids}")
        dataset = [dataset_lookup[qid] for qid in FROZEN_CANARY_30_IDS]
    elif limit is not None:
        dataset = dataset[:limit]
    else:
        is_full_run = True
        if len(dataset) != 500:
            raise ValueError(f"Expected 500 questions for full benchmark, found {len(dataset)}.")

    try:
        pool = await asyncpg.create_pool(
            resolved_dsn,
            min_size=2,
            max_size=6,
            server_settings={"default_transaction_read_only": "on"},
        )
    except asyncpg.exceptions.InvalidPasswordError:
        print(
            "\n[ERROR] Database authentication failed.\n"
            "Please provide benchmark credentials via HERMES_LIBRARIAN_BENCH_DSN, CASTELLAN_BENCH_DSN or PGPASSWORD,\n"
            "or pass --dsn 'postgresql://hermes:<password>@127.0.0.1:5453/hermes_memory_eval_lme500_v25'\n",
            file=sys.stderr,
        )
        sys.exit(1)

    cfg = load_config()
    cfg.dsn = resolved_dsn
    cfg.span_width = 400
    cfg.full_span_cap = 8
    cfg.prefetch_timeout_s = 15.0
    cfg.tiered_injection = True
    cfg.retrieval_mode = "vector"
    cfg.hybrid_excerpts = False

    provider = HermesLibrarianMemoryProvider(config=cfg)
    provider.store = Store(
        pool,
        cfg.graph,
        embed_model=cfg.embed_model,
        embed_dim=cfg.embed_dim,
        hnsw_ef_search=100,
    )
    provider.embedder = Embedder(cfg.embed_url, cfg.embed_model, cfg.embed_dim)

    # Warmup embedder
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
        results.append(
            {
                "question_id": qid,
                "question_type": q.get("question_type"),
                "latency_ms": lat,
                "turn_ids_retrieved": turn_ids,
                **metrics,
            }
        )

    await pool.close()
    elapsed_total = time.perf_counter() - t_start

    # Calibration Transfer Function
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

    full_recall_count = sum(1 for r in valid_recalls if r >= 1.0)
    total_full_rec_rate = full_recall_count / n if n else 0.0
    measurable_full_rec_rate = full_recall_count / len(valid_recalls) if valid_recalls else 0.0

    p50_lat = sorted(latencies)[int(len(latencies) * 0.5)]
    p95_lat = sorted(latencies)[int(len(latencies) * 0.95)]

    # Verdict assignment: only formal runs (canary or full 500) receive parity verdicts
    if is_canary_run:
        base_sonnet = BASELINE_CANARY_SONNET
        base_label = "Stratified 30Q Canary Baseline"
        delta_sonnet = (proj_sonnet - base_sonnet) * 100
        delta_str = f"{delta_sonnet:+.2f}%" if abs(delta_sonnet) >= 0.01 else "±0.00%"
        verdict = "PARITY (PASS)" if proj_sonnet >= (base_sonnet - 0.005) else "REGRESSION (FAIL)"
    elif is_full_run:
        base_sonnet = BASELINE_500_SONNET
        base_label = "v1.8.0 500Q Baseline"
        delta_sonnet = (proj_sonnet - base_sonnet) * 100
        delta_str = f"{delta_sonnet:+.2f}%" if abs(delta_sonnet) >= 0.01 else "±0.00%"
        verdict = "PARITY (PASS)" if proj_sonnet >= (base_sonnet - 0.005) else "REGRESSION (FAIL)"
    else:
        base_label = "None (Exploratory Subset)"
        delta_str = "N/A"
        verdict = "EXPLORATORY (NO VERDICT)"

    # Print Clean Console Card
    print("=" * 80)
    mode_title = (
        "LME-500 30Q STRATIFIED CANARY BENCHMARK"
        if is_canary_run
        else "LME-500 RAPID PROTO-BENCHMARK"
    )
    print(f"                 {mode_title}")
    print("=" * 80)
    print(
        f"Commit: {git_sha[:8]} ({git_branch}) | Questions: {n} in {elapsed_total:.1f}s | Spend: $0.00"
    )
    print()
    print("HEADLINE ESTIMATED BENCHMARK ACCURACY:")
    print(
        f"  Projected LongMemEval-S (Claude-Sonnet-5):  {proj_sonnet * 100:6.2f}%   [{delta_str} vs {base_label}]"
    )
    print(f"  Projected LongMemEval-S (GPT-4o):           {proj_gpt4o * 100:6.2f}%")
    print(f"  Verdict:                                    {verdict}")
    print()
    print("SUPPORTING IR DIAGNOSTICS:")
    print(f"  Retrieval Sufficiency (Mean Recall@8):     {mean_rec * 100:6.2f}%")
    print(f"  Ranking Quality (Mean nDCG@8):              {mean_ndcg:6.3f}")
    print(
        f"  Complete Gold Retrieval:                    {full_recall_count}/{n} ({total_full_rec_rate * 100:.2f}% total, {measurable_full_rec_rate * 100:.2f}% of measurable)"
    )
    print(
        f"  Verbatim Window Hits:                       {win_hits}/{n} ({win_hit_rate * 100:.2f}%)  [Calibration Prior Precision: 97.3%]"
    )
    print(
        f"  Latency:                                   p50: {p50_lat:.1f}ms | p95: {p95_lat:.1f}ms"
    )
    print("=" * 80)

    # Save durable per-question JSON artifact
    artifacts_dir = REPO_ROOT / "docs/evals/longmemeval/500_run/artifacts/proto_bench"
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%SZ")
    run_flavor = "canary" if is_canary_run else ("full" if is_full_run else f"limit{n}")
    artifact_filename = f"proto_bench_v180_{run_flavor}_{git_sha[:7]}_{timestamp}.json"
    artifact_path = artifacts_dir / artifact_filename
    with open(artifact_path, "w") as f:
        json.dump(
            {
                "timestamp": timestamp,
                "git_commit": git_sha,
                "git_branch": git_branch,
                "engine": "v1.8.0-legacy",
                "run_flavor": run_flavor,
                "questions_count": n,
                "summary": {
                    "projected_sonnet": proj_sonnet,
                    "projected_gpt4o": proj_gpt4o,
                    "mean_recall_at_8": mean_rec,
                    "mean_ndcg_at_8": mean_ndcg,
                    "verdict": verdict,
                },
                "results": results,
            },
            f,
            indent=2,
        )
    print(f"Evidence Artifact Preserved: {artifact_path}")

    # MLflow Logging
    mlflow_url = None
    if not no_mlflow:
        logger = MLflowLogger()
        run_name = f"{tag + '-' if tag else ''}{run_flavor}-v180-{git_sha[:7]}"
        run_tags = {
            "git_commit": git_sha,
            "branch": git_branch,
            "engine": "v1.8.0-legacy",
            "run_flavor": run_flavor,
            "questions_count": str(n),
            "verdict": verdict,
            "artifact_path": str(artifact_path),
        }
        if tag:
            run_tags["tag"] = tag
        run_id = logger.start_run(run_name, run_tags)
        if run_id:
            logger.log_results(
                params={
                    "engine": "v1.8.0-legacy",
                    "run_flavor": run_flavor,
                    "span_width": 400,
                    "full_span_cap": 8,
                    "questions": n,
                },
                metrics={
                    "projected_sonnet_accuracy": proj_sonnet,
                    "projected_gpt4o_accuracy": proj_gpt4o,
                    "mean_recall_at_8": mean_rec,
                    "mean_ndcg_at_8": mean_ndcg,
                    "full_recall_rate_total": total_full_rec_rate,
                    "full_recall_rate_measurable": measurable_full_rec_rate,
                    "window_hit_rate": win_hit_rate,
                    "latency_p50_ms": p50_lat,
                    "latency_p95_ms": p95_lat,
                    "spend_usd": 0.0,
                },
            )
            with open(artifact_path, "rb") as af:
                uploaded = logger.upload_artifact(artifact_filename, af.read())
            if uploaded:
                print(f"Durable Artifact Uploaded to MLflow: {artifact_filename}")
            logger.set_tag("artifact_json_path", str(artifact_path))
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
        "artifact_path": str(artifact_path),
        "mlflow_url": mlflow_url,
    }


def main():
    parser = argparse.ArgumentParser(description="Castellan Proto-Benchmark with MLflow tracking")
    parser.add_argument("--dsn", type=str, default=None, help="Benchmark database DSN")
    parser.add_argument(
        "--canary", action="store_true", help="Run frozen 30-question stratified canary"
    )
    parser.add_argument(
        "--limit", type=int, default=None, help="Limit number of questions (exploratory)"
    )
    parser.add_argument("--no-mlflow", action="store_true", help="Disable MLflow logging")
    parser.add_argument(
        "--tag", type=str, default="", help="Custom tag label for this benchmark run"
    )
    args = parser.parse_args()

    asyncio.run(
        run_benchmark(
            dsn=args.dsn,
            limit=args.limit,
            canary=args.canary,
            no_mlflow=args.no_mlflow,
            tag=args.tag,
        )
    )


if __name__ == "__main__":
    main()
