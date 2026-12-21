#!/usr/bin/env python3
"""Castellan Rapid Proto-Benchmark with MLflow Tracking.

Runs zero-cost Tier 1 retrieval benchmarking against LongMemEval-500,
computes calibrated projected accuracy (Sonnet & GPT-4o), and logs
history to MLflow experiment 'castellan-memory-benchmarks'.

Safety & Isolation Guarantees:
- Read-only database access: enforces default_transaction_read_only = 'on'.
- Enforces database isolation via validate_benchmark_dsn():
  * Rejects operational ports 5450 (DEV) and 5452 (PROD).
  * Enforces loopback-only hosts (127.0.0.1 / localhost).
  * Requires '_eval' in the target database name.
- Zero hardcoded passwords or credentials. Credentials read strictly from environment.
- Evaluates approved Castellan API (open_castellan / recall / pack_injection) with
  optional legacy provider adapter for historical baseline runs (--engine castellan|legacy).
- Frozen stratified 30-question canary mode (--canary) with balanced representation
  across all 6 LongMemEval question types, scored against its own stratified baseline.
- Preserves full row-level per-question JSON artifacts for every run.
- Pure standard-library MLflow REST client: zero extra pip dependencies.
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
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))
sys.path.insert(0, str(REPO_ROOT))

import asyncpg

DEFAULT_DATASET = Path.home() / "Documents/Codex/LongMemEval/data/longmemeval_s_cleaned.json"
DEFAULT_CHECKPOINT = (
    REPO_ROOT.parent
    / "Codex/hermes-memory/docs/evals/longmemeval/500_run/artifacts/full-c3-v25/lme_full_ingest_checkpoint.json"
)
MLFLOW_URI = os.environ.get("MLFLOW_TRACKING_URI", "http://127.0.0.1:5000")
EXPERIMENT_NAME = "castellan-memory-benchmarks"

SPAN_RE = re.compile(r'<span[^>]*\bid="(\d+)"')

# Frozen, balanced 30-question stratified canary set (5 questions from each of the 6 LongMemEval types)
FROZEN_CANARY_30_IDS = [
    # knowledge-update (5)
    "6a1eabeb", "6aeb4375", "830ce83f", "852ce960", "945e3d21",
    # multi-session (5)
    "0a995998", "6d550036", "gpt4_59c863d7", "b5ef892d", "e831120c",
    # single-session-assistant (5)
    "7161e7e2", "c4f10528", "89527b6b", "e9327a54", "4c36ccef",
    # single-session-preference (5)
    "8a2466db", "06878be2", "75832dbd", "0edc2aef", "35a27287",
    # single-session-user (5)
    "e47becba", "118b2229", "51a45a95", "58bf7951", "1e043500",
    # temporal-reasoning (5)
    "gpt4_59149c77", "gpt4_f49edff3", "71017276", "b46e15ed", "gpt4_fa19884c",
]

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


def resolve_benchmark_dsn(cli_dsn: Optional[str] = None) -> str:
    """Resolve DSN from CLI argument or environment variables without hardcoded passwords."""
    dsn = (
        cli_dsn
        or os.environ.get("CASTELLAN_BENCH_DSN")
        or os.environ.get("HERMES_LIBRARIAN_BENCH_DSN")
        or os.environ.get("HERMES_EVAL_DSN")
    )
    if not dsn:
        pw = os.environ.get("PGPASSWORD", "")
        auth = f"hermes:{pw}@" if pw else "hermes@"
        dsn = f"postgresql://{auth}127.0.0.1:5453/hermes_memory_eval_lme500_v25"
    validate_benchmark_dsn(dsn)
    return dsn


def validate_benchmark_dsn(dsn: str) -> None:
    """Enforce strict isolation: reject operational databases and non-loopback hosts."""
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
    dbname = (parsed.path or "").lstrip("/")
    if "_eval" not in dbname:
        raise ValueError(
            f"Refusing database {dbname!r}. Benchmark database name must contain '_eval'."
        )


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

    def set_tag(self, key: str, value: str):
        if not self.run_id:
            return
        try:
            self._post("runs/set-tag", {"run_id": self.run_id, "key": key, "value": value})
        except Exception:
            pass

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
    engine: str = "legacy",
    no_mlflow: bool = False,
    tag: str = "",
) -> dict:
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

    if canary:
        canary_set = set(FROZEN_CANARY_30_IDS)
        dataset = [q for q in dataset if q["question_id"] in canary_set]
        order_dict = {qid: i for i, qid in enumerate(FROZEN_CANARY_30_IDS)}
        dataset.sort(key=lambda q: order_dict.get(q["question_id"], 999))
    elif limit:
        dataset = dataset[:limit]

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
            "Please provide benchmark credentials via CASTELLAN_BENCH_DSN or PGPASSWORD,\n"
            "or pass --dsn 'postgresql://hermes:<password>@127.0.0.1:5453/hermes_memory_eval_lme500_v25'\n",
            file=sys.stderr,
        )
        sys.exit(1)

    if engine == "castellan":
        try:
            import castellan
            from castellan import AuthorityPolicy, CastellanConfig, Subject, open_castellan, recall, pack_injection
        except ImportError as ex:
            await pool.close()
            raise RuntimeError(
                f"Cannot use --engine castellan: castellan module is not available. Error: {ex}"
            )

        caller = Subject(id="bench", kind="benchmark")
        policy = AuthorityPolicy(roles={"benchmark": {"read": ["*"], "write": ["*"]}})

        async def fetch_injection(q_text: str, owner: str) -> str:
            cfg = CastellanConfig(
                dsn=resolved_dsn,
                embed_model="nomic-ai/nomic-embed-text-v1.5",
                embed_dim=768,
                span_width=400,
                full_span_cap=8,
            )
            async with open_castellan(
                config=cfg,
                policy=policy,
                caller=caller,
                version="1.0.0",
                principal="bench",
                owner=owner,
                scope="lme500",
            ) as handle:
                res = await recall(handle, caller, query=q_text, max_items=8, max_bytes=8000)
                spans = [{"id": item.ref, "content": item.text} for item in res.evidence]
                return pack_injection(spans, full_span_cap=8, span_chars=400)

    else:
        from hermes_librarian.config import load_config
        from hermes_librarian.embed import Embedder
        from hermes_librarian.provider import HermesLibrarianMemoryProvider
        from hermes_librarian.store import Store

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

        provider._agent_identity = owner_map[dataset[0]["question_id"]]
        await provider._aprefetch("warmup")

        async def fetch_injection(q_text: str, owner: str) -> str:
            provider._agent_identity = owner
            return await provider._aprefetch(q_text)

    results = []
    latencies = []

    for q in dataset:
        qid = q["question_id"]
        owner = owner_map[qid]

        t0 = time.perf_counter()
        injected = await fetch_injection(q["question"], owner)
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
            "turn_ids_retrieved": turn_ids,
            **metrics,
        })

    await pool.close()
    elapsed_total = time.perf_counter() - t_start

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

    base_sonnet = BASELINE_CANARY_SONNET if canary else BASELINE_500_SONNET
    base_gpt4o = BASELINE_CANARY_GPT4O if canary else BASELINE_500_GPT4O
    base_label = "Stratified 30Q Canary Baseline" if canary else "v1.8.0 500Q Baseline"

    delta_sonnet = (proj_sonnet - base_sonnet) * 100
    delta_str = f"{delta_sonnet:+.2f}%" if abs(delta_sonnet) >= 0.01 else "±0.00%"
    verdict = "PARITY (PASS)" if proj_sonnet >= (base_sonnet - 0.005) else "REGRESSION (FAIL)"

    print("=" * 80)
    mode_title = "CASTELLAN 30Q STRATIFIED CANARY BENCHMARK" if canary else "CASTELLAN RAPID PROTO-BENCHMARK (LME-500)"
    print(f"                 {mode_title}")
    print("=" * 80)
    print(f"Commit: {git_sha[:8]} ({git_branch}) | Engine: {engine} | Questions: {n} in {elapsed_total:.1f}s | Spend: $0.00")
    print()
    print(f"HEADLINE ESTIMATED BENCHMARK ACCURACY:")
    print(f"  Projected LongMemEval-S (Claude-Sonnet-5):  {proj_sonnet * 100:6.2f}%   [{delta_str} vs {base_label}]")
    print(f"  Projected LongMemEval-S (GPT-4o):           {proj_gpt4o * 100:6.2f}%")
    print(f"  Verdict:                                    {verdict}")
    print()
    print(f"SUPPORTING IR DIAGNOSTICS:")
    print(f"  Retrieval Sufficiency (Mean Recall@8):     {mean_rec * 100:6.2f}%")
    print(f"  Ranking Quality (Mean nDCG@8):              {mean_ndcg:6.3f}")
    print(
        f"  Complete Gold Retrieval:                    {full_recall_count}/{n} ({total_full_rec_rate * 100:.2f}% total, {measurable_full_rec_rate * 100:.2f}% of measurable)"
    )
    print(f"  Verbatim Window Hits:                       {win_hits}/{n} ({win_hit_rate * 100:.2f}%)  [Calibration Prior Precision: 97.3%]")
    print(f"  Latency:                                   p50: {p50_lat:.1f}ms | p95: {p95_lat:.1f}ms")
    print("=" * 80)

    artifacts_dir = REPO_ROOT / "docs/evals/proto_bench_artifacts"
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%SZ")
    artifact_filename = f"proto_bench_{engine}_{'canary' if canary else 'full'}_{git_sha[:7]}_{timestamp}.json"
    artifact_path = artifacts_dir / artifact_filename
    with open(artifact_path, "w") as f:
        json.dump(
            {
                "timestamp": timestamp,
                "git_commit": git_sha,
                "git_branch": git_branch,
                "engine": engine,
                "canary": canary,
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

    mlflow_url = None
    if not no_mlflow:
        logger = MLflowLogger()
        run_name = f"{tag + '-' if tag else ''}{'canary' if canary else 'full'}-{engine}-{git_sha[:7]}"
        run_tags = {
            "git_commit": git_sha,
            "branch": git_branch,
            "engine": engine,
            "canary": str(canary),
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
                    "engine": engine,
                    "canary": canary,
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
    parser.add_argument("--canary", action="store_true", help="Run frozen 30-question stratified canary")
    parser.add_argument("--limit", type=int, default=None, help="Limit number of questions")
    parser.add_argument(
        "--engine",
        choices=["castellan", "legacy"],
        default="legacy",
        help="Retrieval engine to benchmark (castellan: approved API, legacy: v1.8.0 baseline)",
    )
    parser.add_argument("--no-mlflow", action="store_true", help="Disable MLflow logging")
    parser.add_argument("--tag", type=str, default="", help="Custom tag label for this benchmark run")
    args = parser.parse_args()

    asyncio.run(
        run_benchmark(
            dsn=args.dsn,
            limit=args.limit,
            canary=args.canary,
            engine=args.engine,
            no_mlflow=args.no_mlflow,
            tag=args.tag,
        )
    )


if __name__ == "__main__":
    main()
