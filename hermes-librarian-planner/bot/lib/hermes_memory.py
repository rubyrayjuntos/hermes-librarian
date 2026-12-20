#!/usr/bin/env python3
"""Read-only bridge to Hermes Librarian memory and benchmark code."""
from __future__ import annotations

import asyncio
import hashlib
import json
import math
import os
import re
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from benchmark_contract import (
    NOT_MEASURED,
    select_questions,
    validate_execution_manifest,
    validate_result_contract,
)
from retrieval_metrics import score_retrieval, summarize_scores

REPO_ROOT = Path(__file__).resolve().parents[3]
IMPLEMENTATION_ROOT = Path(
    os.environ.get("HERMES_BENCH_IMPLEMENTATION_ROOT", str(REPO_ROOT))
).expanduser().resolve()
sys.path.insert(0, str(IMPLEMENTATION_ROOT / "src"))
sys.path.insert(0, str(REPO_ROOT))

SPAN_TAG_RE = re.compile(r'<span[^>]*\bid="(\d+)"')
FACT_SPANS_RE = re.compile(r'\bspans="([0-9,]+)"')
FACT_TAG_RE = re.compile(r"<fact\b")


def _read_only_pool_settings() -> dict[str, str]:
    return {"default_transaction_read_only": "on"}


def validate_benchmark_target(dsn: str) -> dict[str, int | str]:
    """Only allow disposable eval databases, never installed memory databases."""
    from scripts.eval_answer_only import dsn_port, validate_harness_dsn

    database = validate_harness_dsn(dsn)
    parsed = urlparse(dsn)
    port = dsn_port(dsn)
    return {"database": database, "port": port or parsed.port or 5432}


def _owner_for_config(config) -> tuple[str, str]:
    from hermes_librarian.config import resolve_agent_identity

    explicit = os.environ.get("HERMES_MEMORY_OWNER", "").strip()
    home = os.environ.get("HERMES_HOME") or str(Path.home() / ".hermes")
    owner = resolve_agent_identity(
        config.memory_scope,
        {"agent_identity": explicit or None, "hermes_home": home},
    )
    return owner, "explicit owner" if explicit else "configured profile"


def _benchmark_dsn(_config_dsn: str) -> str:
    dsn = os.environ.get("HERMES_LIBRARIAN_BENCH_DSN", "").strip()
    if not dsn:
        raise ValueError(
            "HERMES_LIBRARIAN_BENCH_DSN is required; operational memory DSNs are never benchmark targets."
        )
    return dsn


def _python_tree_sha256(directory: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(directory.rglob("*.py")):
        relative = path.relative_to(REPO_ROOT).as_posix()
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


async def _search_memory(payload: dict) -> dict:
    import asyncpg

    from hermes_librarian.config import apply_pg_password, load_config
    from hermes_librarian.embed import Embedder
    from hermes_librarian.provider import HermesLibrarianMemoryProvider
    from hermes_librarian.store import Store

    query = payload["query"].strip()
    limit = payload["limit"]
    config = load_config()
    dsn = apply_pg_password(config.dsn)
    owner, owner_scope = _owner_for_config(config)
    pool = await asyncpg.create_pool(
        dsn,
        min_size=1,
        max_size=2,
        server_settings=_read_only_pool_settings(),
    )
    provider = HermesLibrarianMemoryProvider(config=config)
    provider._agent_identity = owner
    provider.embedder = Embedder(
        config.embed_url, config.embed_model, config.embed_dim
    )
    provider.store = Store(
        pool,
        config.graph,
        embed_model=config.embed_model,
        embed_dim=config.embed_dim,
        hnsw_ef_search=config.hnsw_ef_search,
    )
    try:
        rendered = await provider._amemory_search(query, limit)
        result = json.loads(rendered)
        return {
            "source": "Hermes Librarian memory_search",
            "read_only": True,
            "owner_scope": owner_scope,
            "result": result.get("result", "no matches"),
        }
    finally:
        await pool.close()


async def _run_benchmark(payload: dict) -> dict:
    import asyncpg

    from hermes_librarian.config import apply_pg_password, load_config
    from hermes_librarian.embed import Embedder, model_cache_dir, resolve_local_model_id
    from hermes_librarian.provider import HermesLibrarianMemoryProvider
    from hermes_librarian.store import Store
    from hermes_librarian.tokens import count_tokens

    config = load_config()
    dsn = apply_pg_password(_benchmark_dsn(config.dsn))
    target = validate_benchmark_target(dsn)
    dataset_path, checkpoint_path = _longmemeval_sources()
    dataset_bytes = dataset_path.read_bytes()
    checkpoint_bytes = checkpoint_path.read_bytes()
    dataset = json.loads(dataset_bytes)
    checkpoint = json.loads(checkpoint_bytes)
    if not isinstance(dataset, list) or not isinstance(checkpoint, dict):
        raise ValueError("LongMemEval dataset or ingest checkpoint has an invalid shape.")
    owner_map = checkpoint.get("owner_map")
    done = checkpoint.get("done")
    if not isinstance(owner_map, dict) or not isinstance(done, dict):
        raise ValueError("LongMemEval ingest checkpoint is missing owner_map or done.")
    manifest = validate_execution_manifest(payload["execution_manifest"])
    questions = select_questions(dataset, manifest["question_ids"])
    question_ids = [q.get("question_id") for q in questions if isinstance(q, dict)]
    if (
        len(question_ids) != len(questions)
        or any(not isinstance(qid, str) or not qid for qid in question_ids)
        or any(not isinstance(q.get("question"), str) or not q["question"].strip() for q in questions)
    ):
        raise ValueError("LongMemEval dataset has an invalid question or question_id.")
    if len(set(question_ids)) != len(question_ids):
        raise ValueError("LongMemEval dataset contains duplicate question_id values.")
    missing = [qid for qid in question_ids if qid not in done or qid not in owner_map]
    if missing:
        raise ValueError(
            f"{len(missing)} selected LongMemEval questions are not ingested; "
            "complete the eval-only ingest before benchmarking."
        )
    if any(not isinstance(owner_map[qid], str) or not owner_map[qid] for qid in question_ids):
        raise ValueError("LongMemEval checkpoint contains an invalid owner mapping.")
    if len({owner_map[qid] for qid in question_ids}) != len(question_ids):
        raise ValueError("LongMemEval checkpoint reuses an owner across selected questions.")

    pool = await asyncpg.create_pool(
        dsn,
        min_size=1,
        max_size=4,
        server_settings=_read_only_pool_settings(),
    )
    try:
        async with pool.acquire() as conn:
            extensions = {
                row["extname"]: row["extversion"]
                for row in await conn.fetch(
                    "SELECT extname, extversion FROM pg_extension "
                    "WHERE extname = ANY($1::text[])",
                    ["age", "vector"],
                )
            }
            if not {"age", "vector"}.issubset(extensions):
                raise RuntimeError(
                    "The evaluation database must have both Apache AGE and pgvector installed."
                )
            age_graph_present = await conn.fetchval(
                "SELECT EXISTS (SELECT 1 FROM ag_catalog.ag_graph WHERE name = $1)",
                config.graph,
            )
            if not age_graph_present:
                raise RuntimeError(
                    f"The configured Apache AGE graph {config.graph!r} is missing "
                    "from the evaluation database."
                )
            read_only = await conn.fetchval("SHOW transaction_read_only")
            if str(read_only).lower() != "on":
                raise RuntimeError("The benchmark connection is not read-only.")

        from scripts.eval_answer_only import apply_baseline

        apply_baseline(config)
        config.tiered_injection = True
        for flag in (
            "lexical_arm",
            "recency_rrf",
            "adaptive_k",
            "question_routing",
            "quantity_aggregate",
        ):
            setattr(config, flag, False)
        provider = HermesLibrarianMemoryProvider(config=config)
        provider.embedder = Embedder(config.embed_url, config.embed_model, config.embed_dim)
        if os.environ.get("HERMES_BENCH_FORCE_CPU") == "1" and not config.embed_url:
            from fastembed import TextEmbedding

            provider.embedder._fe = TextEmbedding(
                model_name=resolve_local_model_id(config.embed_model),
                cache_dir=model_cache_dir(),
                providers=["CPUExecutionProvider"],
                cuda=False,
            )
        provider.store = Store(
            pool,
            config.graph,
            embed_model=config.embed_model,
            embed_dim=config.embed_dim,
            hnsw_ef_search=config.hnsw_ef_search,
        )
        report_rows = {"vector": [], "hybrid": []}

        # Exclude model startup and the first database page reads from reported timings.
        first = questions[0]
        provider._agent_identity = owner_map[first["question_id"]]
        config.retrieval_mode = "vector"
        config.hybrid_excerpts = False
        await provider._aprefetch(first["question"])

        started = time.perf_counter()
        for question in questions:
            question_id = question["question_id"]
            owner = owner_map[question_id]
            provider._agent_identity = owner
            for mode in ("vector", "hybrid"):
                config.retrieval_mode = mode
                config.hybrid_excerpts = mode == "hybrid"
                t0 = time.perf_counter()
                injected = await provider._aprefetch(question["question"])
                latency_ms = (time.perf_counter() - t0) * 1000
                turn_ids = _injected_turn_ids(injected)
                async with pool.acquire() as conn:
                    rows = (
                        await conn.fetch(
                            "SELECT id, session_id, agent_identity, content "
                            "FROM conversations WHERE id = ANY($1::bigint[])",
                            turn_ids,
                        )
                        if turn_ids
                        else []
                    )
                evidence = _longmemeval_evidence(question, rows, owner)
                report_rows[mode].append({
                    "question_key": hashlib.sha256(question_id.encode()).hexdigest()[:16],
                    "question_type": str(question.get("question_type") or "unknown"),
                    "latency_ms": round(latency_ms, 2),
                    "injected_tokens": count_tokens(injected) if injected else 0,
                    "injected_spans": len(turn_ids),
                    "rendered_facts": len(FACT_TAG_RE.findall(injected)),
                    "hybrid_outcome": provider.last_hybrid_outcome,
                    "deterministic_retrieval": score_retrieval(
                        question, injected, rows, owner, k=8
                    ),
                    **evidence,
                })
    finally:
        await pool.close()

    revision = subprocess.run(
        ["git", "-C", str(IMPLEMENTATION_ROOT), "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    working_tree_dirty = bool(subprocess.run(
        ["git", "-C", str(IMPLEMENTATION_ROOT), "status", "--porcelain"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip())
    created_at = datetime.now(timezone.utc).isoformat()
    elapsed_s = round(time.perf_counter() - started, 2)
    report = {
        "run_id": f"lme-{uuid.uuid4().hex[:12]}",
        "schema_version": "1.0",
        "status": "completed",
        "evidence_class": "exploratory",
        "execution_manifest": manifest,
        "created_at": created_at,
        "benchmark": "LongMemEval-S retrieval",
        "repository": "rubyrayjuntos/hermes-librarian",
        "repository_revision": revision,
        "working_tree_dirty": working_tree_dirty,
        "provider_python_tree_sha256": _python_tree_sha256(
            IMPLEMENTATION_ROOT / "src" / "hermes_librarian"
        ),
        "runner_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "benchmark_source": "LongMemEval-S dataset and current Hermes provider retrieval",
        "dataset": {
            "name": "LongMemEval-S cleaned",
            "filename": dataset_path.name,
            "sha256": hashlib.sha256(dataset_bytes).hexdigest(),
            "dataset_questions": len(dataset),
            "questions_run_per_arm": len(questions),
        },
        "ingest_checkpoint": {
            "filename": checkpoint_path.name,
            "sha256": hashlib.sha256(checkpoint_bytes).hexdigest(),
        },
        "database_target": target,
        "read_only": True,
        "database_extensions": extensions,
        "age_graph_name": config.graph,
        "age_graph_present": age_graph_present,
        "embedding_model": config.embed_model,
        "embedding_dimension": config.embed_dim,
        "embedding_backend": "configured HTTP endpoint" if config.embed_url else "in-process",
        "parameters": {
            "vector_k": config.vector_k,
            "min_similarity": config.min_similarity,
            "max_tokens": config.max_tokens,
            "tiered_injection": config.tiered_injection,
            "hybrid_excerpts": True,
            "span_window": config.span_window,
            "span_chars": config.span_chars,
            "full_span_cap": config.full_span_cap,
            "pointer_cap": config.pointer_cap,
            "pointer_token_budget": config.pointer_token_budget,
            "feature_flags": {
                name: getattr(config, name)
                for name in (
                    "lexical_arm",
                    "recency_rrf",
                    "adaptive_k",
                    "question_routing",
                    "quantity_aggregate",
                )
            },
            "answer_model_calls": 0,
            "judge_model_calls": 0,
            "spend_usd": 0,
        },
        "retrieval_arms": {
            "vector": {
                "path": "provider vector retrieval using pgvector",
                "metrics": _summarize_lme_arm(report_rows["vector"]),
                "questions": report_rows["vector"],
            },
            "hybrid": {
                "path": (
                    "provider vector retrieval plus opt-in grounded claim-graph "
                    "retrieval from PostgreSQL tables"
                ),
                "metrics": _summarize_lme_arm(report_rows["hybrid"]),
                "questions": report_rows["hybrid"],
            },
        },
        "elapsed_seconds": elapsed_s,
        "architecture_note": (
            "Apache AGE is installed and recorded above, but the current provider prompt path "
            "does not traverse its Session/Turn graph. The hybrid arm exercises the current "
            "grounded claim graph in PostgreSQL tables together with pgvector; it must not be "
            "described as an Apache AGE retrieval benchmark."
        ),
        "interpretation_note": (
            "Retrieval-only evidence recall and latency; no answers or judges were run. "
            "This is not a judged LongMemEval accuracy result or a production quality claim."
        ),
    }
    report.update({
        "revisions": {"candidate": revision, "baseline": manifest["baseline_revision"], "working_tree_dirty": working_tree_dirty},
        "environment": {"database_target": target, "extensions": extensions, "age_graph_name": config.graph, "read_only": True},
        "checkpoint": report["ingest_checkpoint"],
        "models": {
            "embedding": {"name": config.embed_model, "dimension": config.embed_dim},
            "answer": {"name": manifest["answer_model"], "calls": 0},
            "judge": {"name": manifest["judge_model"], "calls": 0},
        },
        "property_test_gate": {"status": "not_run", "reason": "retrieval-only compatibility slice"},
        "ingestion": {"status": "compatible_checkpoint_reused"},
        "inference": {"status": "compatible_checkpoint_reused"},
        "pgvector": {"query_count": len(questions), "index_size": NOT_MEASURED},
        "graph": {"traversed_apache_age": False, "construction_counts": NOT_MEASURED},
        "retrieval": report["retrieval_arms"],
        "answer_evaluation": {},
        "comparison": {"status": "retrieval_arms_only"},
        "resources": {"elapsed_seconds": elapsed_s, "cpu": NOT_MEASURED, "peak_memory": NOT_MEASURED, "storage": NOT_MEASURED},
        "cost": {"model_calls": 0, "reported_expenditure_usd": 0},
        "limitations": [
            "Retrieval-only compatibility slice; no answer or judge calls were made.",
            "This standalone Tier 1 run reuses a caller-supplied checkpoint and does not itself run the rapid/full disposable lifecycle property gate.",
            "Window Hit is not measured where the frozen answer is not an exact normalized substring of an answer-bearing source turn.",
        ],
        "artifacts": [],
        "cleanup": {"status": "not_applicable", "reason": "runner did not provision resources"},
    })
    return validate_result_contract(report)


def _longmemeval_sources() -> tuple[Path, Path]:
    run_dir = REPO_ROOT / "docs" / "evals" / "longmemeval" / "500_run"
    artifact_dir = Path(
        os.environ.get("LME_ARTIFACT_DIR", str(run_dir / "artifacts"))
    ).expanduser().resolve()
    checkpoint = Path(
        os.environ.get(
            "LME_INGEST_CHECKPOINT",
            str(artifact_dir / "lme_full_ingest_checkpoint.json"),
        )
    ).expanduser().resolve()
    dataset_env = os.environ.get("LME_DATASET_PATH")
    candidates = (
        [Path(dataset_env).expanduser().resolve()]
        if dataset_env
        else [
            REPO_ROOT.parent / "LongMemEval" / "data" / "longmemeval_s_cleaned.json",
            Path.home() / "Documents" / "Codex" / "LongMemEval" / "data" / "longmemeval_s_cleaned.json",
        ]
    )
    dataset = next((path.resolve() for path in candidates if path.is_file()), None)
    if dataset is None:
        raise FileNotFoundError(
            "LongMemEval-S dataset not found. Set LME_DATASET_PATH to the pinned "
            "longmemeval_s_cleaned.json file."
        )
    if not checkpoint.is_file():
        raise FileNotFoundError(
            "LongMemEval ingest checkpoint not found. Set LME_INGEST_CHECKPOINT or "
            "run the eval-only ingest described in the LongMemEval runbook."
        )
    return dataset, checkpoint


def _longmemeval_dataset() -> Path:
    dataset_env = os.environ.get("LME_DATASET_PATH")
    candidates = (
        [Path(dataset_env).expanduser().resolve()]
        if dataset_env
        else [
            REPO_ROOT.parent / "LongMemEval" / "data" / "longmemeval_s_cleaned.json",
            Path.home() / "Documents" / "Codex" / "LongMemEval" / "data" / "longmemeval_s_cleaned.json",
        ]
    )
    dataset = next((path.resolve() for path in candidates if path.is_file()), None)
    if dataset is None:
        raise FileNotFoundError(
            "LongMemEval-S dataset not found. Set LME_DATASET_PATH to the pinned dataset."
        )
    return dataset


def _injected_turn_ids(injected: str) -> list[int]:
    ids = {int(value) for value in SPAN_TAG_RE.findall(injected)}
    for group in FACT_SPANS_RE.findall(injected):
        ids.update(int(value) for value in group.split(",") if value)
    return sorted(ids)


def _session_key(value: object) -> str:
    text = str(value or "")
    return text.split(":", 1)[1] if ":" in text else text


def _longmemeval_evidence(question: dict, rows: list, owner: str) -> dict:
    hit_sessions: set[str] = set()
    hit_turns: set[tuple[str, str]] = set()
    foreign = 0
    for row in rows:
        if row["agent_identity"] != owner:
            foreign += 1
            continue
        session_id = _session_key(row["session_id"])
        hit_sessions.add(session_id)
        hit_turns.add((session_id, (row["content"] or "")[:120]))

    gold_sessions = set(question.get("answer_session_ids") or [])
    gold_turns = [
        (session_id, (turn.get("content") or "")[:120])
        for session_id, session in zip(
            question.get("haystack_session_ids") or [],
            question.get("haystack_sessions") or [],
        )
        for turn in session
        if turn.get("has_answer")
    ]
    return {
        "evidence_session_recall": (
            len(gold_sessions & hit_sessions) / len(gold_sessions) if gold_sessions else None
        ),
        "evidence_turn_recall": (
            sum(turn in hit_turns for turn in gold_turns) / len(gold_turns)
            if gold_turns
            else None
        ),
        "foreign_owner_turns": foreign,
    }


def _mean(values: list[float | int]) -> float | None:
    return round(sum(values) / len(values), 4) if values else None


def _percentile(values: list[float], percentile: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, math.ceil(len(ordered) * percentile) - 1))
    return round(ordered[index], 2)


def _summarize_lme_arm(rows: list[dict]) -> dict:
    with_sessions = [row for row in rows if row["evidence_session_recall"] is not None]
    with_turns = [row for row in rows if row["evidence_turn_recall"] is not None]
    by_type: dict[str, list[dict]] = {}
    for row in rows:
        by_type.setdefault(row["question_type"], []).append(row)
    summary = {
        "questions": len(rows),
        "questions_with_gold_sessions": len(with_sessions),
        "questions_with_gold_turns": len(with_turns),
        "gold_sessions_all_injected": sum(
            row["evidence_session_recall"] == 1 for row in with_sessions
        ),
        "gold_turns_all_injected": sum(
            row["evidence_turn_recall"] == 1 for row in with_turns
        ),
        "mean_session_recall": _mean(
            [row["evidence_session_recall"] for row in with_sessions]
        ),
        "mean_turn_recall": _mean([row["evidence_turn_recall"] for row in with_turns]),
        "mean_latency_ms": _mean([row["latency_ms"] for row in rows]),
        "latency_percentile_method": "nearest_rank",
        "p50_latency_ms": _percentile([row["latency_ms"] for row in rows], 0.50),
        "p95_latency_ms": _percentile([row["latency_ms"] for row in rows], 0.95),
        "mean_injected_tokens": _mean([row["injected_tokens"] for row in rows]),
        "mean_injected_spans": _mean([row["injected_spans"] for row in rows]),
        "questions_with_graph_facts": sum(row["rendered_facts"] > 0 for row in rows),
        "rendered_graph_facts": sum(row["rendered_facts"] for row in rows),
        "hybrid_outcomes": {
            outcome: sum(row["hybrid_outcome"] == outcome for row in rows)
            for outcome in ("ok", "fallback", "timeout", "error", "not_run")
        },
        "foreign_owner_turns": sum(row["foreign_owner_turns"] for row in rows),
        "by_question_type": {
            question_type: {
                "questions": len(group),
                "mean_session_recall": _mean([
                    row["evidence_session_recall"]
                    for row in group
                    if row["evidence_session_recall"] is not None
                ]),
                "mean_turn_recall": _mean([
                    row["evidence_turn_recall"]
                    for row in group
                    if row["evidence_turn_recall"] is not None
                ]),
            }
            for question_type, group in sorted(by_type.items())
        },
    }
    deterministic = [row["deterministic_retrieval"] for row in rows if "deterministic_retrieval" in row]
    summary["tier1"] = summarize_scores(deterministic)
    return summary


def _dispatch(payload: dict) -> dict:
    mode = payload.get("mode")
    if mode == "search":
        query = payload.get("query")
        limit = payload.get("limit")
        if not isinstance(query, str) or not query.strip() or len(query) > 2000:
            raise ValueError("Query must contain 1–2000 characters.")
        if type(limit) is not int or not 1 <= limit <= 10:
            raise ValueError("Limit must be an integer from 1 to 10.")
        return asyncio.run(_search_memory(payload))
    if mode == "benchmark":
        manifest = validate_execution_manifest(payload.get("execution_manifest"))
        if manifest["profile"] == "retrieval":
            return asyncio.run(_run_benchmark({"execution_manifest": manifest}))
        from benchmark_lifecycle import BenchmarkLifecycle

        return BenchmarkLifecycle(manifest, _longmemeval_dataset()).execute()
    raise ValueError("Unsupported operation.")


def main() -> int:
    try:
        payload = json.load(sys.stdin)
        result = _dispatch(payload)
        print(json.dumps({"ok": True, "result": result}, separators=(",", ":")))
        return 0
    except SystemExit as exc:
        message = str(exc)
        print(json.dumps({"ok": False, "error": message or "Operation refused."}))
        return 1
    except Exception as exc:
        # Exception messages from database drivers can contain connection details.
        if type(exc).__name__ == "LifecycleError":
            print(json.dumps({"ok": False, "error": str(exc)}))
            return 1
        print(json.dumps({
            "ok": False,
            "error": f"{type(exc).__name__}: operation failed; connection details were suppressed.",
        }))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
