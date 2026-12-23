#!/usr/bin/env python3
"""Log a finished Castellan benchmark results file to the Castellan-only MLflow (#401).

Shared by scripts/proto_bench.py and scripts/proto_bench_paired.py.
The benchmark writes its results file first; this module then reads that file
and logs it through the MLflow HTTP server (never straight into SQLite):

- one run with summary metrics, parameters (code commit, dataset SHA-256,
  settings) and tags (kind, mode, verdict, results SHA-256);
- the results file itself, byte for byte;
- one per-question table per arm (tables/<arm>_per_question.json in the
  MLflow table format, which the UI renders as a table);
- for paired results, the paired verdict (exact matches / total).

Only ids, hashes, scores, statuses and timings are logged. A results file that
carries raw text fields (question, answer, content, embedding, owner, ...) is
refused.

Standard library only, so --no-mlflow keeps working with no MLflow installed.
Every write is read back and compared. In qualification mode any write or
read-back failure raises MLflowLogError (callers exit non-zero);
otherwise it is reported as a warning.

Latency is never measured here: the benchmark records per-question timings
before the results file is written, and logging happens after that.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import statistics
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

DEFAULT_TRACKING_URI = "http://127.0.0.1:5001"
OFFICIAL_EXPERIMENT = "castellan-benchmarks"
EXPLORATORY_EXPERIMENT = "castellan-benchmarks-exploratory"
FORBIDDEN_TARGET_PORTS = {5000}

# Keys that would carry raw dataset text, model answers, embeddings or owner ids.
FORBIDDEN_KEYS = {
    "question", "questions", "answer", "answers", "content", "text", "haystack_sessions",
    "haystack_session_ids", "embeddings", "owner", "owner_id", "owner_map",
    "agent_identity", "rendered_evidence", "block", "snippet", "snippets", "question_text",
    "answer_text",
}

PAIRED_ARMS = ("legacy", "core")


class MLflowLogError(RuntimeError):
    """An MLflow write or read-back failed."""


class _Client:
    def __init__(self, base_uri: str, timeout: float = 15.0):
        self.base_uri = base_uri.rstrip("/")
        self.timeout = timeout

    def _request(self, method: str, path: str, data: Any = None, raw: bytes | None = None,
                 ctype: str = "application/json") -> bytes:
        body = raw if raw is not None else (json.dumps(data).encode() if data is not None else None)
        req = urllib.request.Request(self.base_uri + path, data=body, method=method,
                                     headers={"Content-Type": ctype})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as e:
            raise MLflowLogError(f"{method} {path}: HTTP {e.code}") from e
        except (urllib.error.URLError, OSError) as e:
            raise MLflowLogError(f"{method} {path}: {e}") from e

    def get(self, endpoint: str, **params: Any) -> dict:
        return json.loads(self._request("GET", f"/api/2.0/mlflow/{endpoint}?{urllib.parse.urlencode(params)}"))

    def post(self, endpoint: str, data: dict) -> dict:
        return json.loads(self._request("POST", f"/api/2.0/mlflow/{endpoint}", data))

    def upload(self, experiment_id: str, run_id: str, path: str, data: bytes) -> None:
        self._request("PUT",
                      f"/api/2.0/mlflow-artifacts/artifacts/{experiment_id}/{run_id}/artifacts/"
                      f"{urllib.parse.quote(path)}",
                      raw=data, ctype="application/octet-stream")

    def download(self, run_id: str, path: str) -> bytes:
        return self._request("GET", "/get-artifact?" + urllib.parse.urlencode({"path": path, "run_uuid": run_id}))


def resolve_tracking_uri(uri: str | None = None) -> str:
    return uri or os.environ.get("CASTELLAN_MLFLOW_URI") or DEFAULT_TRACKING_URI


def _check_target(uri: str) -> None:
    if urllib.parse.urlparse(uri).port in FORBIDDEN_TARGET_PORTS:
        raise MLflowLogError(f"refusing to log to {uri}: port 5000 is Tokyo Eye's MLflow, not Castellan's")


def find_forbidden_keys(obj: Any, path: str = "") -> list[str]:
    found: list[str] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if str(k).lower() in FORBIDDEN_KEYS:
                found.append(f"{path}.{k}")
            found.extend(find_forbidden_keys(v, f"{path}.{k}"))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            found.extend(find_forbidden_keys(v, f"{path}[{i}]"))
    return found


def _num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def detect_kind(doc: dict) -> str:
    results = doc.get("results")
    if not isinstance(results, list) or not results:
        raise MLflowLogError("results file has no non-empty 'results' list")
    first = results[0]
    if all(arm in first for arm in PAIRED_ARMS) and "meta" in doc:
        return "paired"
    if "summary" in doc:
        return "proto"
    raise MLflowLogError("unrecognized results file format")


def _arm_summary(records: list[dict], arm: str | None) -> dict[str, float]:
    def metrics(r: dict) -> dict:
        return r[arm]["metrics"] if arm else r

    def latency(r: dict) -> float:
        return r[arm]["latency_ms"] if arm else r["latency_ms"]

    out: dict[str, float] = {"questions": float(len(records))}
    for key, name in (("recall_at_k", "mean_recall_at_8"), ("ndcg_at_k", "mean_ndcg_at_8"), ("mrr", "mean_mrr")):
        vals = [metrics(r)[key] for r in records if _num(metrics(r).get(key))]
        mean = _mean(vals)
        if mean is not None:
            out[name] = mean
            out[name.replace("mean_", "") + "_n"] = float(len(vals))
    window = [metrics(r)["window_hit"] for r in records if isinstance(metrics(r).get("window_hit"), bool)]
    if window:
        out["window_hit_rate"] = sum(window) / len(window)
        out["window_hit_n"] = float(len(window))
    lats = [latency(r) for r in records if _num(latency(r))]
    if lats:
        out["latency_p50_ms"] = statistics.median(lats)
        out["latency_p95_ms"] = sorted(lats)[int(len(lats) * 0.95)]
    return out


def _paired_rows(records: list[dict], arm: str) -> list[dict]:
    rows = []
    for r in records:
        a = r[arm]
        row = {
            "question_id": r["question_id"],
            "question_type": r.get("question_type"),
            "valid": r.get("valid"),
            "exact_match": bool(r.get("valid") and all(r.get("match", {}).values())),
            "rendered_sha256": a.get("sha256"),
            "ordered_ids": json.dumps(a.get("ordered_ids", [])),
            "status": a.get("status"),
            "route": a.get("route"),
            "recall_count": a.get("recall_count"),
            "all_refs_owner_resolved": a.get("all_refs_owner_resolved"),
            "latency_ms": a.get("latency_ms"),
        }
        for key in ("recall_at_k", "ndcg_at_k", "mrr", "window_hit"):
            row[key] = a.get("metrics", {}).get(key)
        rows.append(row)
    return rows


def _proto_rows(records: list[dict]) -> list[dict]:
    rows = []
    for r in records:
        rows.append({
            "question_id": r["question_id"],
            "question_type": r.get("question_type"),
            "turn_ids_retrieved": json.dumps(r.get("turn_ids_retrieved", [])),
            "recall_at_k": r.get("recall_at_k"),
            "ndcg_at_k": r.get("ndcg_at_k"),
            "mrr": r.get("mrr"),
            "window_hit": r.get("window_hit"),
            "latency_ms": r.get("latency_ms"),
        })
    return rows


def table_json(rows: list[dict]) -> bytes:
    """MLflow table format (pandas orient='split' without the index)."""
    columns: list[str] = []
    for row in rows:
        for k in row:
            if k not in columns:
                columns.append(k)
    data = [[row.get(c) for c in columns] for row in rows]
    return json.dumps({"columns": columns, "data": data}).encode()


def build_payload(doc: dict, raw: bytes, *, kind_override: str | None = None,
                  dataset_sha256: str | None = None, git_commit: str | None = None,
                  replay_of: str | None = None) -> dict:
    """Turn a results document into run name, params, metrics, tags and artifacts."""
    kind = detect_kind(doc)
    results_sha = hashlib.sha256(raw).hexdigest()
    params: dict[str, Any] = {"results_sha256": results_sha, "benchmark_kind": kind}
    metrics: dict[str, float] = {}
    tags: dict[str, str] = {"benchmark_kind": kind, "results_sha256": results_sha}
    tables: dict[str, bytes] = {}
    records = doc["results"]

    if kind == "paired":
        meta = doc["meta"]
        mode = meta.get("mode", "unknown")
        commit = meta.get("candidate_sha")
        exact = sum(1 for r in records if r.get("valid") and all(r.get("match", {}).values()))
        metrics["paired_exact_matches"] = float(exact)
        metrics["paired_total"] = float(len(records))
        for arm in PAIRED_ARMS:
            for k, v in _arm_summary(records, arm).items():
                metrics[f"{arm}_{k}"] = v
            tables[f"tables/{arm}_per_question.json"] = table_json(_paired_rows(records, arm))
        params.update({
            "dataset_sha256": meta.get("dataset_sha256"),
            "checkpoint_sha256": meta.get("checkpoint_sha256"),
            "embedding": meta.get("embedding"),
            "mode": mode,
            "paid_calls": meta.get("paid_calls"),
            "database": meta.get("database"),
            "accepted_reference_sha": meta.get("accepted_reference_sha"),
            "embedding_model_id": meta.get("embedding_model_id"),
            "embedding_model_revision": meta.get("embedding_model_revision"),
        })
        for k, v in (meta.get("settings") or {}).items():
            params[f"setting_{k}"] = json.dumps(v) if isinstance(v, (list, dict)) else v
        tags["paired_verdict"] = f"{exact}/{len(records)} exact pairs"
        tags["arms"] = " | ".join(meta.get("arms", []))
        run_name = f"paired-{mode}-{(commit or 'unknown')[:8]}"
        exploratory = mode not in ("full", "canary")
    else:
        mode = doc.get("run_flavor", "unknown")
        commit = doc.get("git_commit")
        summary = doc.get("summary", {})
        for k, v in summary.items():
            if not _num(v):
                continue
            if k.startswith("projected_"):
                metrics["projection_not_measured_" + k[len("projected_"):]] = v
            else:
                metrics[k] = v
        for k, v in _arm_summary(records, None).items():
            metrics.setdefault(f"rows_{k}", v)
        tables["tables/legacy_per_question.json"] = table_json(_proto_rows(records))
        params.update({
            "engine": doc.get("engine"),
            "mode": mode,
            "questions_count": doc.get("questions_count", len(records)),
            "git_branch": doc.get("git_branch"),
        })
        if dataset_sha256:
            params["dataset_sha256"] = dataset_sha256
        if any(k.startswith("projection_not_measured_") for k in metrics):
            tags["projection_note"] = ("projection_not_measured_* values are calibrated estimates, "
                                       "not measurements; no reader or judge model was run.")
        if "verdict" in summary:
            tags["verdict"] = str(summary["verdict"])
        run_name = f"proto-{mode}-{(commit or 'unknown')[:8]}"
        exploratory = mode not in ("full", "canary")

    commit = git_commit or commit
    if commit:
        params["git_commit"] = commit
        tags["git_commit"] = commit
    tags["mode"] = str(mode)
    tags["latency_note"] = ("warm prefetch timings recorded by the benchmark before logging; "
                            "p50 = median, p95 = sorted[int(n*0.95)]")
    if replay_of:
        tags["replay"] = "true"
        tags["replay_of"] = replay_of
        tags["replay_note"] = "Logged by replaying a saved results file; the benchmark itself was not re-run."
        run_name = "replay-" + run_name
    if kind_override:
        exploratory = kind_override == "exploratory"
    tags["run_class"] = "exploratory" if exploratory else "benchmark"
    artifacts = {"results.json": raw, **tables}
    return {
        "kind": kind,
        "run_name": run_name,
        "params": {k: v for k, v in params.items() if v is not None},
        "metrics": metrics,
        "tags": tags,
        "artifacts": artifacts,
        "exploratory": exploratory,
    }


def _log(client: _Client, payload: dict, experiment: str) -> dict:
    try:
        experiment_id = client.get("experiments/get-by-name", experiment_name=experiment)["experiment"]["experiment_id"]
    except MLflowLogError as e:
        if "HTTP 404" not in str(e):
            raise
        experiment_id = client.post("experiments/create", {"name": experiment})["experiment_id"]
    now = int(time.time() * 1000)
    tags = dict(payload["tags"])
    tags["mlflow.runName"] = payload["run_name"]
    run = client.post("runs/create", {
        "experiment_id": experiment_id,
        "start_time": now,
        "run_name": payload["run_name"],
        "tags": [{"key": k, "value": str(v)} for k, v in tags.items()],
    })["run"]["info"]
    run_id = run["run_id"]
    client.post("runs/log-batch", {
        "run_id": run_id,
        "params": [{"key": k, "value": str(v)} for k, v in payload["params"].items()],
        "metrics": [{"key": k, "value": float(v), "timestamp": now, "step": 0}
                    for k, v in payload["metrics"].items()],
    })
    for path, data in payload["artifacts"].items():
        client.upload(experiment_id, run_id, path, data)
    client.post("runs/update", {"run_id": run_id, "status": "FINISHED", "end_time": int(time.time() * 1000)})

    # Read back and compare.
    stored = client.get("runs/get", run_id=run_id)["run"]
    got_metrics = {m["key"]: m["value"] for m in stored["data"].get("metrics", [])}
    for k, v in payload["metrics"].items():
        if k not in got_metrics or abs(got_metrics[k] - float(v)) > 1e-12 * max(1.0, abs(float(v))):
            raise MLflowLogError(f"read-back mismatch for metric {k}")
    got_params = {p["key"]: p["value"] for p in stored["data"].get("params", [])}
    for k, v in payload["params"].items():
        if got_params.get(k) != str(v):
            raise MLflowLogError(f"read-back mismatch for param {k}")
    for path, data in payload["artifacts"].items():
        if client.download(run_id, path) != data:
            raise MLflowLogError(f"read-back mismatch for artifact {path}")
    return {"run_id": run_id, "experiment_id": experiment_id, "experiment": experiment,
            "url": f"{client.base_uri}/#/experiments/{experiment_id}/runs/{run_id}"}


def log_results_file(results_path: str | Path, *, tracking_uri: str | None = None,
                     experiment: str | None = None, qualification: bool = False,
                     run_class: str | None = None, dataset_sha256: str | None = None,
                     git_commit: str | None = None, replay_of: str | None = None,
                     extra_tags: dict[str, str] | None = None) -> dict | None:
    """Log a written results file. Returns run info, or None when logging failed and was only warned.

    Raises MLflowLogError when qualification is True and anything fails.
    """
    try:
        path = Path(results_path)
        raw = path.read_bytes()
        doc = json.loads(raw)
        forbidden = find_forbidden_keys(doc)
        if forbidden:
            raise MLflowLogError(f"results file carries fields that must not be logged: {forbidden[:5]}")
        uri = resolve_tracking_uri(tracking_uri)
        _check_target(uri)
        payload = build_payload(doc, raw, kind_override=run_class, dataset_sha256=dataset_sha256,
                                git_commit=git_commit, replay_of=replay_of)
        if extra_tags:
            payload["tags"].update({k: str(v) for k, v in extra_tags.items()})
        exp = experiment or (EXPLORATORY_EXPERIMENT if payload["exploratory"] else OFFICIAL_EXPERIMENT)
        info = _log(_Client(uri), payload, exp)
        info["metrics"] = payload["metrics"]
        print(f"MLflow run logged and verified: {info['url']}")
        return info
    except (MLflowLogError, OSError, ValueError, KeyError) as e:
        message = f"MLflow logging failed for {results_path}: {e}"
        if qualification:
            raise MLflowLogError(message) from e
        print(f"Warning: {message}", file=sys.stderr)
        return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("results", type=Path, help="results JSON written by a benchmark script")
    parser.add_argument("--tracking-uri", default=None,
                        help=f"default {DEFAULT_TRACKING_URI} or $CASTELLAN_MLFLOW_URI")
    parser.add_argument("--experiment", default=None)
    parser.add_argument("--qualification", action="store_true",
                        help="exit non-zero if any MLflow write or read-back fails")
    parser.add_argument("--run-class", choices=["benchmark", "exploratory"], default=None)
    parser.add_argument("--dataset-sha256", default=None,
                        help="dataset SHA-256 when the results file does not carry it")
    parser.add_argument("--git-commit", default=None)
    parser.add_argument("--replay-of", default=None, help="mark the run as a replay of a saved results file")
    args = parser.parse_args(argv)
    try:
        info = log_results_file(args.results, tracking_uri=args.tracking_uri, experiment=args.experiment,
                                qualification=args.qualification, run_class=args.run_class,
                                dataset_sha256=args.dataset_sha256, git_commit=args.git_commit,
                                replay_of=args.replay_of)
    except MLflowLogError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 3
    if info is None and args.qualification:
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
