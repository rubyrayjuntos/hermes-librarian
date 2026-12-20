"""Isolated LongMemEval benchmark lifecycle orchestration.

The lifecycle owns its container, database credentials, writable artifacts and
cleanup. Existing Castellan harness scripts remain authoritative for ingest,
retrieval, answer generation and judging.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import secrets
import shutil
import socket
import subprocess
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from benchmark_contract import NOT_MEASURED, result_skeleton, validate_result_contract

REPO_ROOT = Path(__file__).resolve().parents[3]
RUN_DIR = REPO_ROOT / "docs" / "evals" / "longmemeval" / "500_run"
SCRIPTS_DIR = RUN_DIR / "scripts"
DEFAULT_IMAGE = "hermes-memory-postgres:local"
REQUIRED_PROPERTY_FILES = (
    "tests/property/test_owner_leakage.py",
    "tests/property/test_passport_isolation.py",
    "tests/property/test_span_render_properties.py",
    "tests/property/test_castellan_config.py",
)


class LifecycleError(RuntimeError):
    """A fail-closed lifecycle error safe to return without connection details."""


def _redact_process_detail(value: str) -> str:
    text = re.sub(r"postgres(?:ql)?://[^\s'\"]+", "postgres://[redacted]", value)
    text = re.sub(r"(?i)(password\s*[=:]\s*)[^\s,;]+", r"\1[redacted]", text)
    return " ".join(text.strip().split())[:800]


@dataclass
class CommandResult:
    argv: list[str]
    elapsed_seconds: float
    stdout: str = ""


@dataclass
class RunState:
    run_id: str
    artifact_dir: Path
    container: str
    database: str
    username: str
    password: str = field(repr=False)
    port: int = 0
    provisioned: bool = False
    cleanup_verified: bool = False

    @property
    def dsn(self) -> str:
        return f"postgres://{self.username}:{self.password}@127.0.0.1:{self.port}/{self.database}"


def _free_local_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _safe_run(
    argv: list[str], *, env: dict[str, str] | None = None, timeout: int,
    input_text: str | None = None,
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> CommandResult:
    started = time.perf_counter()
    try:
        kwargs: dict[str, Any] = {
            "cwd": REPO_ROOT, "env": env, "text": True, "capture_output": True,
            "timeout": timeout, "check": False,
        }
        if input_text is not None:
            kwargs["input"] = input_text
        completed = runner(argv, **kwargs)
    except subprocess.TimeoutExpired as exc:
        raise LifecycleError(f"stage timed out: {Path(argv[0]).name}") from exc
    if completed.returncode:
        detail = _redact_process_detail(completed.stderr or completed.stdout)
        suffix = f" ({detail})" if detail else ""
        raise LifecycleError(
            f"stage failed with exit {completed.returncode}: {Path(argv[0]).name}{suffix}"
        )
    return CommandResult(argv=argv, elapsed_seconds=time.perf_counter() - started, stdout=completed.stdout)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _model_slug(model: str) -> str:
    tail = model.split("/", 1)[1] if "/" in model else model
    return re.sub(r"[^a-z0-9]+", "-", tail.lower()).strip("-")


def _reported_ledger_cost(directory: Path) -> float | str:
    total = 0.0
    measured = False
    for path in directory.glob("*.json"):
        value = json.loads(path.read_text())
        candidate = value.get("total_usd")
        if isinstance(candidate, (int, float)) and not isinstance(candidate, bool):
            total += float(candidate)
            measured = True
    return total if measured else NOT_MEASURED


def _nearest_rank(values: list[float], percentile: float) -> float | str:
    if not values:
        return NOT_MEASURED
    ordered = sorted(values)
    return ordered[max(0, min(len(ordered) - 1, math.ceil(len(ordered) * percentile) - 1))]


def _aggregate_retrieval(traces: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    arms: dict[str, Any] = {}
    for name, rows in traces.items():
        if name == "no_memory":
            continue
        latency_ms = [float(row["lookup_latency_s"]) * 1000 for row in rows if isinstance(row.get("lookup_latency_s"), (int, float))]
        session_recall = [float(row["evidence_session_recall"]) for row in rows if isinstance(row.get("evidence_session_recall"), (int, float))]
        turn_recall = [float(row["evidence_turn_recall"]) for row in rows if isinstance(row.get("evidence_turn_recall"), (int, float))]
        arms[name] = {
            "questions": len(rows),
            "session_recall": sum(session_recall) / len(session_recall) if session_recall else NOT_MEASURED,
            "turn_recall": sum(turn_recall) / len(turn_recall) if turn_recall else NOT_MEASURED,
            "p50_latency_ms": _nearest_rank(latency_ms, 0.50),
            "p95_latency_ms": _nearest_rank(latency_ms, 0.95),
            "injected_tokens": sum(float(row.get("injected_tokens_est", 0)) for row in rows),
            "provenance_traces": sum(bool(row.get("injected_turn_ids")) for row in rows),
        }
    return {"arms": arms}


class BenchmarkLifecycle:
    def __init__(self, manifest: dict[str, Any], dataset_path: Path):
        self.manifest = manifest
        self.dataset_path = dataset_path.resolve()
        root = Path(os.environ.get("LME_PLANNER_ARTIFACT_ROOT", RUN_DIR / "artifacts" / "planner-runs"))
        run_id = f"planner-{uuid.uuid4().hex[:12]}"
        self.state = RunState(
            run_id=run_id,
            artifact_dir=(root / run_id).resolve(),
            container=f"hermes-bench-{run_id}",
            database=f"hermes_memory_eval_{run_id.replace('-', '_')}",
            username=f"bench_{uuid.uuid4().hex[:10]}",
            password=secrets.token_urlsafe(32),
        )
        self.deadline = time.monotonic() + manifest["timeout_seconds"]
        self.provision_metrics: dict[str, float] = {}
        self.result = result_skeleton(manifest)
        self.result.update({
            "run_id": run_id,
            "status": "running",
            "started_at": datetime.now(timezone.utc).isoformat(),
        })

    def verify_revisions(self) -> dict[str, str]:
        resolved: dict[str, str] = {}
        for name in ("baseline_revision", "candidate_revision"):
            completed = _safe_run(
                ["git", "rev-parse", "--verify", f"{self.manifest[name]}^{{commit}}"],
                timeout=min(30, self._remaining()),
            )
            resolved[name] = completed.stdout.strip()
        head = _safe_run(["git", "rev-parse", "HEAD"], timeout=min(30, self._remaining())).stdout.strip()
        if resolved["candidate_revision"] != head:
            raise LifecycleError(
                "candidate_revision must resolve to the checked-out implementation for this vertical slice"
            )
        return resolved

    def _remaining(self) -> int:
        remaining = int(self.deadline - time.monotonic())
        if remaining < 1:
            raise LifecycleError("benchmark execution timeout exhausted")
        return remaining

    def _env(self) -> dict[str, str]:
        env = dict(os.environ)
        env.update({
            "HYBRID_AGE_DSN": self.state.dsn,
            "HYBRID_AGE_DSN_DEFAULT": self.state.dsn,
            "HERMES_LIBRARIAN_DSN": self.state.dsn,
            "HERMES_LIBRARIAN_BENCH_DSN": self.state.dsn,
            "LME_DATASET_PATH": str(self.dataset_path),
            "LME_ARTIFACT_DIR": str(self.state.artifact_dir),
            "LME_INGEST_CHECKPOINT": str(self.state.artifact_dir / "lme_full_ingest_checkpoint.json"),
            "LME_ANSWER_MODEL": self.manifest["answer_model"],
            "LME_JUDGE_MODEL": self.manifest["judge_model"],
            # The local ONNX install advertises CUDA without its runtime
            # libraries. Keep paired retrieval on one deterministic CPU path.
            "CUDA_VISIBLE_DEVICES": "",
            "HERMES_BENCH_FORCE_CPU": "1",
            "PYTHONPATH": os.pathsep.join((str(REPO_ROOT / "src"), str(REPO_ROOT), env.get("PYTHONPATH", ""))),
        })
        return env

    def prepare_evidence(self) -> tuple[Path, Path]:
        pinned = json.loads((RUN_DIR / "config.json").read_text())["dataset_sha256"]
        actual = _sha256(self.dataset_path)
        if actual != pinned:
            raise LifecycleError("dataset hash does not match the pinned LongMemEval-S corpus")
        self.state.artifact_dir.mkdir(parents=True, exist_ok=False)
        qids = self.state.artifact_dir / "question_ids.json"
        qids.write_text(json.dumps({"question_ids": self.manifest["question_ids"]}, indent=2) + "\n")
        qids_text = self.state.artifact_dir / "question_ids.txt"
        qids_text.write_text("\n".join(self.manifest["question_ids"]) + "\n")
        (self.state.artifact_dir / "execution_manifest.json").write_text(
            json.dumps(self.manifest, indent=2, sort_keys=True) + "\n"
        )
        return qids, qids_text

    def provision(self) -> float:
        if shutil.which("docker") is None:
            raise LifecycleError("Docker is required for disposable benchmark provisioning")
        image = os.environ.get("HERMES_BENCH_IMAGE", DEFAULT_IMAGE)
        self.state.port = _free_local_port()
        started = time.perf_counter()
        inspect = subprocess.run(
            ["docker", "image", "inspect", image], text=True, capture_output=True, check=False
        )
        if inspect.returncode:
            _safe_run(
                ["docker", "build", "-t", image, "-f", str(REPO_ROOT / "docker" / "Dockerfile"), str(REPO_ROOT / "docker")],
                timeout=min(900, self._remaining()),
            )
        docker_env = dict(os.environ)
        docker_env.update({
            "POSTGRES_USER": self.state.username,
            "POSTGRES_PASSWORD": self.state.password,
            "POSTGRES_DB": self.state.database,
        })
        _safe_run([
            "docker", "run", "-d", "--name", self.state.container,
            "--label", f"hermes.benchmark.run_id={self.state.run_id}",
            "-e", "POSTGRES_USER", "-e", "POSTGRES_PASSWORD", "-e", "POSTGRES_DB",
            "-p", f"127.0.0.1:{self.state.port}:5432", image,
        ], env=docker_env, timeout=min(120, self._remaining()))
        self.state.provisioned = True
        for _ in range(30):
            check = subprocess.run(
                ["docker", "exec", self.state.container, "pg_isready", "-U", self.state.username, "-d", self.state.database],
                text=True, capture_output=True, check=False,
            )
            if check.returncode == 0:
                break
            time.sleep(1)
        else:
            raise LifecycleError("disposable PostgreSQL did not become ready")
        self.provision_metrics["startup_seconds"] = time.perf_counter() - started
        migration_started = time.perf_counter()
        # Bootstrap extensions/base schema, then migrations, then current indexes.
        # Mounting all init scripts at first boot would apply 03_indexes before
        # historical migrations and invalidate V8's legacy conflict target.
        for filename in ("01_extensions.sql", "02_schema.sql"):
            source = REPO_ROOT / "sql" / "init" / filename
            target = f"/tmp/{filename}"
            _safe_run(["docker", "cp", str(source), f"{self.state.container}:{target}"], timeout=min(30, self._remaining()))
            _safe_run([
                "docker", "exec", self.state.container, "psql", "-v", "ON_ERROR_STOP=1",
                "-U", self.state.username, "-d", self.state.database, "-f", target,
            ], timeout=min(120, self._remaining()))
        _safe_run([
            "docker", "exec", self.state.container, "psql", "-v", "ON_ERROR_STOP=1",
            "-U", self.state.username, "-d", self.state.database, "-c",
            "CREATE UNIQUE INDEX memory_chunk_nodes_v8_compat_uq ON memory_chunk_nodes (chunk_id, source, vertex_id)",
        ], timeout=min(30, self._remaining()))
        _safe_run([os.environ.get("HERMES_LIBRARIAN_PYTHON", "python3"), "scripts/migrate.py"], env=self._env(), timeout=self._remaining())
        _safe_run([
            "docker", "exec", self.state.container, "psql", "-v", "ON_ERROR_STOP=1",
            "-U", self.state.username, "-d", self.state.database, "-c",
            "DROP INDEX memory_chunk_nodes_v8_compat_uq",
        ], timeout=min(30, self._remaining()))
        index_source = REPO_ROOT / "sql" / "init" / "03_indexes.sql"
        _safe_run(["docker", "cp", str(index_source), f"{self.state.container}:/tmp/03_indexes.sql"], timeout=min(30, self._remaining()))
        _safe_run([
            "docker", "exec", self.state.container, "psql", "-v", "ON_ERROR_STOP=1",
            "-U", self.state.username, "-d", self.state.database, "-f", "/tmp/03_indexes.sql",
        ], timeout=min(120, self._remaining()))
        self.provision_metrics["migration_seconds"] = time.perf_counter() - migration_started
        self._verify_identity()
        return time.perf_counter() - started

    def _verify_identity(self) -> None:
        sql = (
            "SELECT current_database(), current_user, "
            "EXISTS(SELECT 1 FROM pg_extension WHERE extname='age'), "
            "EXISTS(SELECT 1 FROM pg_extension WHERE extname='vector')"
        )
        completed = _safe_run([
            "docker", "exec", self.state.container, "psql", "-At", "-U", self.state.username,
            "-d", self.state.database, "-c", sql,
        ], timeout=min(30, self._remaining()))
        values = completed.stdout.strip().split("|")
        if values != [self.state.database, self.state.username, "t", "t"]:
            raise LifecycleError("database identity, ownership, or extension verification failed")

    def ingest(self, qids_file: Path) -> CommandResult:
        return _safe_run([
            os.environ.get("HERMES_LIBRARIAN_PYTHON", "python3"),
            str(SCRIPTS_DIR / "lme_full_ingest.py"), "--only", str(qids_file),
            "--profile", "--profile-arm", "planner-rapid",
        ], env=self._env(), timeout=self._remaining())

    def property_gate(self) -> dict[str, Any]:
        started = time.perf_counter()
        checkpoint_path = self.state.artifact_dir / "lme_full_ingest_checkpoint.json"
        checkpoint = json.loads(checkpoint_path.read_text())
        owners = [checkpoint.get("owner_map", {}).get(qid) for qid in self.manifest["question_ids"]]
        if any(not isinstance(owner, str) or not owner for owner in owners):
            raise LifecycleError("property gate found missing benchmark owner mappings")
        before = self._live_invariants(owners)
        command = ["pytest", "-q", *REQUIRED_PROPERTY_FILES]
        completed = _safe_run(command, env=self._env(), timeout=self._remaining())
        self._verify_identity()
        after = self._live_invariants(owners)
        if before != after:
            raise LifecycleError("property gate altered the measured corpus")
        missing = [qid for qid in self.manifest["question_ids"] if qid not in checkpoint.get("done", {})]
        if missing:
            raise LifecycleError("property gate found selected questions missing from ingest checkpoint")
        record = {
            "status": "passed",
            "revision": self.manifest["candidate_revision"],
            "configuration_sha256": self.manifest["configuration_sha256"],
            "framework": "pytest+hypothesis",
            "hypothesis_profile": os.environ.get("HYPOTHESIS_PROFILE", "default"),
            "property_files": list(REQUIRED_PROPERTY_FILES),
            "elapsed_seconds": time.perf_counter() - started,
            "output_sha256": hashlib.sha256(completed.stdout.encode()).hexdigest(),
            "test_summary": _redact_process_detail(completed.stdout),
            "failures": 0,
            "counterexamples": [],
            "live_invariants": after,
        }
        (self.state.artifact_dir / "property_test_gate.json").write_text(json.dumps(record, indent=2) + "\n")
        return record

    def tier1_gate(self) -> dict[str, Any]:
        """Run the zero-model retrieval funnel before any answer or judge call."""
        unsupported = set(self.manifest["retrieval_arms"]) - {"baseline", "vector", "hybrid"}
        if unsupported:
            raise LifecycleError(
                "Tier 1 has no deterministic mapping for retrieval arms: "
                + ", ".join(sorted(unsupported))
            )
        tier1_manifest = {
            **self.manifest,
            "profile": "retrieval",
            "retrieval_arms": ["vector", "hybrid"],
            "checkpoint_policy": "compatible_reuse",
            "answer_model": "not-called-tier1",
            "judge_model": "not-called-tier1",
            "max_spend_usd": 0,
        }
        tier1_manifest.pop("release_gate_authorized", None)
        tier1_manifest.pop("configuration_sha256", None)
        payload = json.dumps({"mode": "benchmark", "execution_manifest": tier1_manifest})
        def run_report(implementation_root: Path) -> dict[str, Any]:
            env = self._env()
            env["HERMES_BENCH_IMPLEMENTATION_ROOT"] = str(implementation_root)
            completed = _safe_run(
                [os.environ.get("HERMES_LIBRARIAN_PYTHON", "python3"), str(Path(__file__).with_name("hermes_memory.py"))],
                env=env,
                input_text=payload,
                timeout=self._remaining(),
            )
            try:
                envelope = json.loads(completed.stdout)
                report = envelope["result"]
            except (json.JSONDecodeError, KeyError, TypeError) as exc:
                raise LifecycleError("Tier 1 retrieval runner returned an invalid result envelope") from exc
            if envelope.get("ok") is not True or report.get("status") != "completed":
                raise LifecycleError("Tier 1 retrieval runner did not complete")
            return report

        candidate_report = run_report(REPO_ROOT)
        worktree = Path(tempfile.mkdtemp(prefix="hermes-benchmark-baseline-"))
        try:
            _safe_run(
                ["git", "worktree", "add", "--detach", str(worktree), self.manifest["baseline_revision"]],
                timeout=min(120, self._remaining()),
            )
            baseline_report = run_report(worktree)
        finally:
            subprocess.run(
                ["git", "worktree", "remove", "--force", str(worktree)],
                cwd=REPO_ROOT,
                text=True,
                capture_output=True,
                check=False,
            )
            shutil.rmtree(worktree, ignore_errors=True)

        candidate_arms = candidate_report.get("retrieval_arms", {})
        baseline_arms = baseline_report.get("retrieval_arms", {})
        candidate_name = (
            "hybrid"
            if any(arm not in {"baseline", "vector"} for arm in self.manifest["retrieval_arms"])
            else "vector"
        )
        candidate = candidate_arms.get(candidate_name, {}).get("metrics", {})
        baseline = baseline_arms.get(candidate_name, {}).get("metrics", {})
        baseline_recall = baseline.get("tier1", {}).get("mean_recall_at_k")
        candidate_recall = candidate.get("tier1", {}).get("mean_recall_at_k")
        p95 = candidate.get("p95_latency_ms")
        mean_tokens = candidate.get("mean_injected_tokens")
        checks = {
            "recall_not_below_last_release": (
                isinstance(candidate_recall, (int, float))
                and isinstance(baseline_recall, (int, float))
                and candidate_recall >= baseline_recall
            ),
            "p95_latency_at_most_250_ms": isinstance(p95, (int, float)) and p95 <= 250,
            "mean_tokens_at_most_1200": (
                isinstance(mean_tokens, (int, float)) and mean_tokens <= 1200
            ),
            "all_questions_scored": candidate.get("questions") == len(self.manifest["question_ids"]),
        }
        record = {
            "status": "passed" if all(checks.values()) else "failed",
            "model_calls": 0,
            "spend_usd": 0,
            "candidate_arm": candidate_name,
            "checks": checks,
            "metrics": candidate,
            "baseline_metrics": baseline,
            "candidate_revision": candidate_report.get("repository_revision"),
            "baseline_revision": baseline_report.get("repository_revision"),
            "candidate_report_file": "tier1-candidate-retrieval-result.json",
            "baseline_report_file": "tier1-baseline-retrieval-result.json",
        }
        (self.state.artifact_dir / record["candidate_report_file"]).write_text(
            json.dumps(candidate_report, indent=2, sort_keys=True) + "\n"
        )
        (self.state.artifact_dir / record["baseline_report_file"]).write_text(
            json.dumps(baseline_report, indent=2, sort_keys=True) + "\n"
        )
        (self.state.artifact_dir / "tier1-gate.json").write_text(
            json.dumps(record, indent=2, sort_keys=True) + "\n"
        )
        if record["status"] != "passed":
            failed = ", ".join(name for name, passed in checks.items() if not passed)
            raise LifecycleError(f"Tier 1 retrieval gate failed: {failed}")
        return record

    def _live_invariants(self, owners: list[str]) -> dict[str, Any]:
        import psycopg

        with psycopg.connect(self.state.dsn) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT count(*), count(*) FILTER "
                    "(WHERE embedding IS NULL OR drain_status IS NULL), "
                    "count(*) FILTER "
                    "(WHERE last_error IS NOT NULL OR drain_status = 'embed_null'), "
                    "count(*) FILTER (WHERE drain_status = 'graph_degraded'), "
                    "array_remove(array_agg(DISTINCT embed_dim), NULL), "
                    "array_remove(array_agg(DISTINCT embed_model), NULL) "
                    "FROM conversations WHERE agent_identity = ANY(%s)",
                    (owners,),
                )
                count, pending, failed, graph_degraded, dimensions, models = cur.fetchone()
                cur.execute(
                    "SELECT count(*) FROM conversations WHERE agent_identity = ANY(%s) "
                    "AND embedding IS NOT NULL AND vector_dims(embedding) <> 768",
                    (owners,),
                )
                wrong_dimensions = int(cur.fetchone()[0])
        if not count or pending or failed or wrong_dimensions:
            raise LifecycleError("live property gate failed corpus, inference, or vector integrity")
        dimensions = sorted(dimensions or [])
        models = sorted(models or [])
        if dimensions and dimensions != [768]:
            raise LifecycleError("live property gate found mixed embedding dimensions")
        return {
            "conversation_count": int(count),
            "pending": int(pending),
            "failed": int(failed),
            "graph_degraded": int(graph_degraded),
            "wrong_vector_dimensions": wrong_dimensions,
            "embed_dimensions": dimensions,
            "embed_models": models,
            "owner_count": len(set(owners)),
        }

    @staticmethod
    def _arm_args(arm: str) -> tuple[list[str], str]:
        if arm in {"baseline", "vector"}:
            return ["--condition", "tiered_on"], "tiered_on"
        return ["--arm", arm], f"sweep_{arm}"

    def generate_and_judge(self, qids_json: Path, qids_text: Path) -> tuple[dict[str, Any], dict[str, Any]]:
        env = self._env()
        budget = float(self.manifest["max_spend_usd"])
        per_stage = budget / max(1, (len(self.manifest["retrieval_arms"]) + 1) * 2)
        # Comparable no-memory baseline over the identical explicit question list.
        _safe_run([
            os.environ.get("HERMES_LIBRARIAN_PYTHON", "python3"), str(SCRIPTS_DIR / "lme_generate.py"),
            "--condition", "no_memory", "--qids-file", str(qids_json),
            "--answer-cap-usd", str(per_stage),
        ], env=env, timeout=self._remaining())
        namespaces = ["no_memory"]
        _safe_run([
            os.environ.get("HERMES_LIBRARIAN_PYTHON", "python3"), str(SCRIPTS_DIR / "lme_judge.py"),
            "--condition", "no_memory", "--judge-model", self.manifest["judge_model"],
            "--judge-cap-usd", str(per_stage),
        ], env=env, timeout=self._remaining())
        for arm in self.manifest["retrieval_arms"]:
            arm_args, namespace = self._arm_args(arm)
            _safe_run([
                os.environ.get("HERMES_LIBRARIAN_PYTHON", "python3"), str(SCRIPTS_DIR / "lme_generate_tiered.py"),
                *arm_args, "--qids-file", str(qids_text), "--answer-cap-usd", str(per_stage),
            ], env=env, timeout=self._remaining())
            namespaces.append(namespace)
            _safe_run([
                os.environ.get("HERMES_LIBRARIAN_PYTHON", "python3"), str(SCRIPTS_DIR / "lme_judge.py"),
                *arm_args, "--judge-model", self.manifest["judge_model"], "--judge-cap-usd", str(per_stage),
            ], env=env, timeout=self._remaining())
        traces = {name: _read_jsonl(self.state.artifact_dir / "lme_traces" / f"{name}.jsonl") for name in namespaces}
        judged: dict[str, list[dict[str, Any]]] = {}
        judge_slug = _model_slug(self.manifest["judge_model"])
        for name in namespaces:
            candidates = [
                self.state.artifact_dir / "lme_judged" / f"{name}.jsonl",
                self.state.artifact_dir / "lme_judged" / f"{name}__judge-{judge_slug}.jsonl",
            ]
            path = next((p for p in candidates if p.is_file()), candidates[0])
            judged[name] = _read_jsonl(path)
        return traces, judged

    def render_report(self) -> Path:
        template = Path(__file__).with_name("benchmark_report.md.tmpl").read_text()
        values = {
            "run_id": self.result["run_id"], "status": self.result["status"],
            "candidate_revision": self.manifest["candidate_revision"],
            "baseline_revision": self.manifest["baseline_revision"],
            "question_count": len(self.manifest["question_ids"]),
            "property_gate": self.result["property_test_gate"].get("status", "not_run"),
            "tier1_gate": self.result.get("retrieval", {}).get("tier1_gate", {}).get("status", "not_run"),
            "correct": self.result["answer_evaluation"].get("correct", NOT_MEASURED),
            "total": self.result["answer_evaluation"].get("total", NOT_MEASURED),
            "limitations": "\n".join(f"- {item}" for item in self.result["limitations"]) or "- None recorded",
        }
        rendered = template
        for key, value in values.items():
            rendered = rendered.replace("{{" + key + "}}", str(value))
        if "{{" in rendered:
            raise LifecycleError("report template contains an unmapped field")
        path = self.state.artifact_dir / "benchmark-report.md"
        path.write_text(rendered)
        return path

    def cleanup(self) -> dict[str, Any]:
        if shutil.which("docker") is None:
            return {"status": "not_needed", "verified": True}
        exists = subprocess.run(
            ["docker", "container", "inspect", self.state.container],
            text=True, capture_output=True, check=False,
        ).returncode == 0
        if not self.state.provisioned and not exists:
            return {"status": "not_needed", "verified": True}
        subprocess.run(["docker", "rm", "-f", self.state.container], text=True, capture_output=True, check=False)
        check = subprocess.run(["docker", "container", "inspect", self.state.container], text=True, capture_output=True, check=False)
        self.state.cleanup_verified = check.returncode != 0
        if not self.state.cleanup_verified:
            raise LifecycleError("disposable container cleanup could not be verified")
        return {"status": "removed", "verified": True, "container": self.state.container}

    def execute(self) -> dict[str, Any]:
        if self.manifest["checkpoint_policy"] == "compatible_reuse":
            raise LifecycleError(
                "compatible checkpoint reuse requires a verified checkpoint bundle; use fresh or auto"
            )
        dataset_bytes = self.dataset_path.read_bytes()
        qids_json, qids_text = self.prepare_evidence()
        try:
            revisions = self.verify_revisions()
            provisioning_s = self.provision()
            ingest_result = self.ingest(qids_json)
            gate = self.property_gate()
            tier1 = self.tier1_gate()
            if not os.environ.get("OPENROUTER_API_KEY"):
                raise LifecycleError(
                    "OPENROUTER_API_KEY is required after Tier 1 for rapid/full answer and judge calls"
                )
            traces, judged = self.generate_and_judge(qids_json, qids_text)
            baseline_judgments = judged.get("no_memory", [])
            candidate_judgments = [row for name, rows in judged.items() if name != "no_memory" for row in rows]
            judgments = candidate_judgments
            correct = sum(row.get("label_correct") is True for row in judgments)
            failed = sum(row.get("answer_failed") is True for row in judgments)
            total = len(judgments)
            baseline_correct = sum(row.get("label_correct") is True for row in baseline_judgments)
            candidate_accuracy = correct / total if total else None
            baseline_accuracy = baseline_correct / len(baseline_judgments) if baseline_judgments else None
            absolute_delta = (
                candidate_accuracy - baseline_accuracy
                if candidate_accuracy is not None and baseline_accuracy is not None
                else NOT_MEASURED
            )
            relative_delta = (
                absolute_delta / baseline_accuracy
                if isinstance(absolute_delta, float) and baseline_accuracy
                else NOT_MEASURED
            )
            self.result.update({
                "status": "completed",
                "revisions": {"baseline": revisions["baseline_revision"], "candidate": revisions["candidate_revision"]},
                "environment": {"provisioner": "docker", "database": self.state.database, "owner": self.state.username, "extensions": ["age", "vector"]},
                "dataset": {"path": self.dataset_path.name, "sha256": hashlib.sha256(dataset_bytes).hexdigest(), "questions": len(self.manifest["question_ids"])},
                "checkpoint": {"policy": self.manifest["checkpoint_policy"], "path": "lme_full_ingest_checkpoint.json"},
                "models": {"answer": self.manifest["answer_model"], "judge": self.manifest["judge_model"]},
                "property_test_gate": gate,
                "ingestion": {"status": "completed", "elapsed_seconds": ingest_result.elapsed_seconds},
                "inference": {"status": "completed_with_ingestion", "pending": 0, "failed": 0},
                "pgvector": {"status": "executed", "index_size": NOT_MEASURED},
                "graph": {"traversed_apache_age": False, "construction_counts": NOT_MEASURED},
                "retrieval": {**_aggregate_retrieval(traces), "tier1_gate": tier1},
                "answer_evaluation": {"correct": correct, "incorrect": total - correct - failed, "failed": failed, "unjudged": len(self.manifest["question_ids"]) * len(judged) - total, "total": len(self.manifest["question_ids"]) * len(judged)},
                "comparison": {
                    "baseline": {"name": "no_memory", "correct": baseline_correct, "total": len(baseline_judgments), "accuracy": baseline_accuracy},
                    "candidate": {"arms": self.manifest["retrieval_arms"], "correct": correct, "total": total, "accuracy": candidate_accuracy},
                    "absolute_delta": absolute_delta,
                    "relative_delta": relative_delta,
                },
                "resources": {"provisioning_seconds": provisioning_s, **self.provision_metrics, "cpu": NOT_MEASURED, "peak_memory": NOT_MEASURED, "storage": NOT_MEASURED},
                "cost": {"maximum_authorized_usd": self.manifest["max_spend_usd"], "reported_expenditure_usd": _reported_ledger_cost(self.state.artifact_dir / "lme_ledgers")},
                "limitations": ["Exploratory rapid evidence; not official release or KPI evidence."],
                "artifacts": ["execution_manifest.json", "property_test_gate.json", "tier1-gate.json", "tier1-candidate-retrieval-result.json", "tier1-baseline-retrieval-result.json", "benchmark-result.json", "benchmark-report.md"],
            })
            self.result["cleanup"] = self.cleanup()
            validate_result_contract(self.result)
            result_path = self.state.artifact_dir / "benchmark-result.json"
            result_path.write_text(json.dumps(self.result, indent=2, sort_keys=True) + "\n")
            self.render_report()
            return self.result
        except Exception as exc:
            try:
                self.result["cleanup"] = self.cleanup()
            finally:
                self.result["status"] = "failed"
                self.result["limitations"].append(
                    f"Lifecycle stopped fail-closed at {type(exc).__name__}; no missing stage was simulated."
                )
                (self.state.artifact_dir / "benchmark-result.json").write_text(json.dumps(self.result, indent=2, sort_keys=True) + "\n")
                self.render_report()
            raise
