#!/usr/bin/env python3
"""Copy Castellan benchmark history into the Castellan-only MLflow (idempotent, #401).

- Reads the six runs of experiment 33 on the Tokyo Eye server with GET/search
  requests only (that server is never written to) and recreates them in the
  Castellan server as historical runs, keeping the original run id, dates and
  experiment in ``source_*`` tags.
- Registers the accepted MVP paired result (candidate 9a29df58, legacy and core
  arms, canary and full) from the preserved results JSON files as historical runs.
- ``projected_*`` accuracy values are estimates, never measurements; they are
  stored under ``projection_not_measured_*`` names.

Uses only the standard library and talks to the servers over HTTP.
Rerunning adds nothing: a run whose ``source_run_id`` or ``results_sha256`` tag
already exists in the target experiment is skipped.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import statistics
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DEFAULT_SOURCE_URI = "http://127.0.0.1:5000"
DEFAULT_TARGET_URI = "http://127.0.0.1:5001"
DEFAULT_SOURCE_EXPERIMENT = "33"
HISTORY_EXPERIMENT = "castellan-benchmarks-history"
MVP_SHA = "9a29df580f0629de7e47cb2d8ddb59a9c2783fc6"
MVP_FILES = {
    "full": ("full.json", "1a813a57416a78f8d4b746bdf71c3b801956520ddac2f10100c4db2b8b7b3159"),
    "canary": ("canary.json", "5ecda92834af10eb2a8d73b3424b5f515a245108ad205c5080ce582ee11b577c"),
}
PROJECTION_NOTE = (
    "projection_not_measured_* values are calibrated estimates, not measurements; "
    "no reader or judge model was run."
)


class MLflowHTTPError(RuntimeError):
    pass


class Client:
    def __init__(self, base_uri: str):
        self.base_uri = base_uri.rstrip("/")

    def request(self, method: str, path: str, data: Any = None, raw: bytes | None = None,
                ctype: str = "application/json") -> bytes:
        body = raw if raw is not None else (json.dumps(data).encode() if data is not None else None)
        req = urllib.request.Request(self.base_uri + path, data=body, method=method,
                                     headers={"Content-Type": ctype})
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return resp.read()
        except urllib.error.HTTPError as e:
            raise MLflowHTTPError(f"{method} {path}: HTTP {e.code} {e.read()[:300]!r}") from e

    def get(self, endpoint: str, **params: Any) -> dict:
        q = urllib.parse.urlencode(params)
        return json.loads(self.request("GET", f"/api/2.0/mlflow/{endpoint}?{q}"))

    def post(self, endpoint: str, data: dict) -> dict:
        return json.loads(self.request("POST", f"/api/2.0/mlflow/{endpoint}", data))

    def download_artifact(self, run_id: str, path: str) -> bytes:
        q = urllib.parse.urlencode({"path": path, "run_uuid": run_id})
        return self.request("GET", f"/get-artifact?{q}")

    def upload_artifact(self, experiment_id: str, run_id: str, path: str, data: bytes) -> None:
        quoted = urllib.parse.quote(path)
        self.request(
            "PUT",
            f"/api/2.0/mlflow-artifacts/artifacts/{experiment_id}/{run_id}/artifacts/{quoted}",
            raw=data, ctype="application/octet-stream")

    def list_artifacts(self, run_id: str) -> list[dict]:
        return self.get("artifacts/list", run_id=run_id).get("files", [])


def iso(ms: int | None) -> str:
    if ms is None:
        return ""
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).isoformat()


def relabel_metric(key: str) -> str:
    """Rename projected accuracy metrics so they cannot be read as measurements."""
    if key.startswith("projected_"):
        return "projection_not_measured_" + key[len("projected_"):]
    return key


def ensure_experiment(client: Client, name: str) -> str:
    try:
        return client.get("experiments/get-by-name", experiment_name=name)["experiment"]["experiment_id"]
    except MLflowHTTPError as e:
        if "HTTP 404" not in str(e):
            raise
        return client.post("experiments/create", {"name": name})["experiment_id"]


def experiment_runs(client: Client, experiment_id: str) -> list[dict]:
    runs: list[dict] = []
    token = None
    while True:
        body: dict[str, Any] = {"experiment_ids": [experiment_id], "max_results": 1000}
        if token:
            body["page_token"] = token
        res = client.post("runs/search", body)
        runs.extend(res.get("runs", []))
        token = res.get("next_page_token")
        if not token:
            return runs


def tags_of(run: dict) -> dict[str, str]:
    return {t["key"]: t["value"] for t in run.get("data", {}).get("tags", [])}


def existing_keys(client: Client, experiment_id: str) -> tuple[set[str], set[str]]:
    source_ids, result_hashes = set(), set()
    for run in experiment_runs(client, experiment_id):
        t = tags_of(run)
        if "source_run_id" in t:
            source_ids.add(t["source_run_id"])
        if "results_sha256" in t and t.get("import_kind") == "accepted_mvp_paired":
            result_hashes.add(f"{t['results_sha256']}:{t.get('mode', '')}")
    return source_ids, result_hashes


def latency_p50(values: list[float]) -> float:
    """Median, the p50 definition behind paired-evidence.md (89.02 / 108.66 ms on full.json)."""
    return statistics.median(values)


def latency_p95(values: list[float]) -> float:
    """Nearest-rank style index used by scripts/proto_bench.py: sorted(values)[int(len * 0.95)]."""
    return sorted(values)[int(len(values) * 0.95)]


def summarize_arm(records: list[dict], arm: str) -> dict[str, float]:
    def numeric(key: str) -> list[float]:
        return [r[arm]["metrics"][key] for r in records
                if isinstance(r[arm]["metrics"].get(key), (int, float))
                and not isinstance(r[arm]["metrics"].get(key), bool)]

    recall = numeric("recall_at_k")
    ndcg = numeric("ndcg_at_k")
    mrr = numeric("mrr")
    window = [r[arm]["metrics"]["window_hit"] for r in records
              if isinstance(r[arm]["metrics"].get("window_hit"), bool)]
    latency = [r[arm]["latency_ms"] for r in records]
    out = {
        "questions": float(len(records)),
        "mean_recall_at_8": sum(recall) / len(recall),
        "recall_at_8_measurable_n": float(len(recall)),
        "mean_ndcg_at_8": sum(ndcg) / len(ndcg),
        "ndcg_at_8_measurable_n": float(len(ndcg)),
        "mean_mrr": sum(mrr) / len(mrr),
        "mrr_n": float(len(mrr)),
        "latency_p50_ms": latency_p50(latency),
        "latency_p95_ms": latency_p95(latency),
    }
    if window:
        out["window_hit_rate"] = sum(window) / len(window)
        out["window_hit_measurable_n"] = float(len(window))
    return out


def paired_counts(records: list[dict]) -> tuple[int, int]:
    exact = sum(1 for r in records if r["valid"] and all(r["match"].values()))
    return exact, len(records)


def per_question_rows(records: list[dict], arms: tuple[str, ...]) -> list[dict]:
    """Flatten per-question rows to ids, hashes and scores (no text)."""
    rows = []
    for r in records:
        row: dict[str, Any] = {"question_id": r["question_id"], "question_type": r["question_type"]}
        if "valid" in r:
            row["valid"] = r["valid"]
            row["exact_match"] = bool(r["valid"] and all(r["match"].values()))
        for arm in arms:
            a = r[arm] if arm in r else r
            prefix = f"{arm}_" if arm in r else ""
            for key in ("sha256", "status", "route", "recall_count", "all_refs_owner_resolved",
                        "latency_ms"):
                if key in a:
                    row[prefix + key] = a[key]
            if "ordered_ids" in a:
                row[prefix + "ordered_ids"] = json.dumps(a["ordered_ids"])
            metrics = a.get("metrics", a)
            for key in ("recall_at_k", "ndcg_at_k", "mrr", "window_hit"):
                if key in metrics:
                    row[prefix + key] = metrics[key]
            if "turn_ids_retrieved" in a:
                row[prefix + "turn_ids_retrieved"] = json.dumps(a["turn_ids_retrieved"])
        rows.append(row)
    return rows


def create_run(client: Client, experiment_id: str, name: str, start_time: int | None,
               tags: dict[str, str]) -> str:
    tag_list = [{"key": k, "value": str(v)} for k, v in tags.items()]
    tag_list.append({"key": "mlflow.runName", "value": name})
    body: dict[str, Any] = {"experiment_id": experiment_id, "tags": tag_list, "run_name": name}
    if start_time is not None:
        body["start_time"] = start_time
    return client.post("runs/create", body)["run"]["info"]["run_id"]


def log_batch(client: Client, run_id: str, params: dict[str, Any], metrics: dict[str, float],
              timestamp: int) -> None:
    client.post("runs/log-batch", {
        "run_id": run_id,
        "params": [{"key": k, "value": str(v)} for k, v in params.items()],
        "metrics": [{"key": k, "value": float(v), "timestamp": timestamp, "step": 0}
                    for k, v in metrics.items()
                    if isinstance(v, (int, float)) and not isinstance(v, bool)],
    })


def finish(client: Client, run_id: str, end_time: int | None) -> None:
    body: dict[str, Any] = {"run_id": run_id, "status": "FINISHED"}
    if end_time is not None:
        body["end_time"] = end_time
    client.post("runs/update", body)


def copy_source_runs(source: Client, target: Client, source_experiment: str, target_experiment: str,
                     dry_run: bool = False) -> list[str]:
    src_exp = source.get("experiments/get", experiment_id=source_experiment)["experiment"]
    runs = experiment_runs(source, source_experiment)
    tgt_exp = ensure_experiment(target, target_experiment) if not dry_run else None
    done = existing_keys(target, tgt_exp)[0] if tgt_exp else set()
    created = []
    for run in sorted(runs, key=lambda r: r["info"]["start_time"]):
        info = run["info"]
        src_id = info["run_id"]
        if src_id in done:
            print(f"skip {src_id}: already copied")
            continue
        src_tags = tags_of(run)
        name = src_tags.get("mlflow.runName", src_id[:8])
        metrics = {relabel_metric(m["key"]): m["value"] for m in run["data"].get("metrics", [])}
        params = {p["key"]: p["value"] for p in run["data"].get("params", [])}
        tags = {k: v for k, v in src_tags.items() if not k.startswith("mlflow.")}
        tags.update({
            "historical": "true",
            "import_kind": "copied_from_tokyo_eye_mlflow",
            "source_run_id": src_id,
            "source_experiment_id": str(source_experiment),
            "source_experiment_name": src_exp["name"],
            "source_tracking_uri": source.base_uri,
            "source_start_time": iso(info.get("start_time")),
            "source_end_time": iso(info.get("end_time")),
            "source_status": info.get("status", ""),
        })
        if any(k.startswith("projection_not_measured_") for k in metrics):
            tags["projection_note"] = PROJECTION_NOTE
        artifacts = [f for f in source.list_artifacts(src_id) if not f.get("is_dir")]
        if dry_run:
            print(f"would copy {src_id} {name} metrics={sorted(metrics)} "
                  f"artifacts={[a['path'] for a in artifacts]}")
            continue
        assert tgt_exp is not None
        new_id = create_run(target, tgt_exp, f"historical-{name}", info.get("start_time"), tags)
        log_batch(target, new_id, params, metrics, info.get("start_time") or 0)
        sums = {}
        for art in artifacts:
            data = source.download_artifact(src_id, art["path"])
            target.upload_artifact(tgt_exp, new_id, art["path"], data)
            back = target.download_artifact(new_id, art["path"])
            if back != data:
                raise RuntimeError(f"artifact read-back mismatch for {art['path']}")
            sums[art["path"]] = hashlib.sha256(data).hexdigest()
        if sums:
            target.post("runs/set-tag", {"run_id": new_id, "key": "source_artifact_sha256",
                                         "value": json.dumps(sums, sort_keys=True)})
        finish(target, new_id, info.get("end_time"))
        created.append(new_id)
        print(f"copied {src_id} -> {new_id} ({name}), artifacts={len(sums)}")
    return created


def register_mvp(target: Client, results_dir: Path, target_experiment: str,
                 dry_run: bool = False) -> list[str]:
    tgt_exp = ensure_experiment(target, target_experiment) if not dry_run else None
    done = existing_keys(target, tgt_exp)[1] if tgt_exp else set()
    created = []
    for mode, (filename, expected_sha) in MVP_FILES.items():
        path = results_dir / filename
        raw = path.read_bytes()
        sha = hashlib.sha256(raw).hexdigest()
        if sha != expected_sha:
            raise SystemExit(f"{path}: sha256 {sha} != expected {expected_sha}; refusing to register")
        if f"{sha}:{mode}" in done:
            print(f"skip MVP {mode}: already registered")
            continue
        doc = json.loads(raw)
        meta = doc["meta"]
        if meta["candidate_sha"] != MVP_SHA:
            raise SystemExit(f"{path}: candidate_sha {meta['candidate_sha']} is not {MVP_SHA}")
        records = doc["results"]
        exact, total = paired_counts(records)
        metrics: dict[str, float] = {
            "paired_exact_matches": float(exact),
            "paired_total": float(total),
        }
        for arm in ("legacy", "core"):
            for k, v in summarize_arm(records, arm).items():
                metrics[f"{arm}_{k}"] = v
        params = {
            "candidate_sha": meta["candidate_sha"],
            "dataset_sha256": meta["dataset_sha256"],
            "checkpoint_sha256": meta["checkpoint_sha256"],
            "database": meta["database"],
            "embedding": meta["embedding"],
            "mode": mode,
            "paid_calls": meta["paid_calls"],
            "arms": " | ".join(meta["arms"]),
        }
        for k, v in meta["settings"].items():
            params[f"setting_{k}"] = json.dumps(v) if isinstance(v, list) else v
        tags = {
            "historical": "true",
            "import_kind": "accepted_mvp_paired",
            "mode": mode,
            "results_file": filename,
            "results_sha256": sha,
            "measured_candidate_sha": meta["candidate_sha"],
            "measured_candidate_note": (
                "Measured on candidate 9a29df580f0629de7e47cb2d8ddb59a9c2783fc6 only; "
                "the v1.9.0 tag (cad2703) and dbfa067 were not themselves benchmarked."
            ),
            "paired_verdict": f"{exact}/{total} exact pairs",
            "arms": "legacy=HermesLibrarianMemoryProvider._aprefetch; "
                    "core=castellan.open_castellan+castellan.prefetch",
            "latency_note": "warm prefetch only; excludes candidate handle open/close; "
                            "p50 = median; p95 = sorted[int(n*0.95)]",
            "quality_note": "retrieval metrics only; no reader or judge model was run",
            "benchmarked_at_utc": datetime.fromtimestamp(
                path.stat().st_mtime, tz=timezone.utc).isoformat(),
            "benchmarked_at_source": "results file modification time",
        }
        if dry_run:
            print(f"would register MVP {mode}: {json.dumps(metrics, sort_keys=True)}")
            continue
        assert tgt_exp is not None
        new_id = create_run(target, tgt_exp, f"historical-accepted-mvp-paired-{mode}-9a29df58",
                            None, tags)
        log_batch(target, new_id, params, metrics, int(path.stat().st_mtime * 1000))
        target.upload_artifact(tgt_exp, new_id, filename, raw)
        if target.download_artifact(new_id, filename) != raw:
            raise RuntimeError(f"artifact read-back mismatch for {filename}")
        rows = json.dumps(per_question_rows(records, ("legacy", "core")), indent=1).encode()
        target.upload_artifact(tgt_exp, new_id, "per_question_rows.json", rows)
        finish(target, new_id, None)
        created.append(new_id)
        print(f"registered MVP {mode} -> {new_id}: paired {exact}/{total}")
    return created


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--source-uri", default=DEFAULT_SOURCE_URI)
    parser.add_argument("--target-uri", default=DEFAULT_TARGET_URI)
    parser.add_argument("--source-experiment", default=DEFAULT_SOURCE_EXPERIMENT)
    parser.add_argument("--experiment", default=HISTORY_EXPERIMENT)
    parser.add_argument("--mvp-results-dir", type=Path,
                        default=Path.home() / "Documents/castellan-mvp-eval-results-9a29df58")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    if urllib.parse.urlparse(args.target_uri).port == 5000:
        raise SystemExit("refusing to use port 5000 (Tokyo Eye MLflow) as the target")
    source = Client(args.source_uri)
    target = Client(args.target_uri)
    copy_source_runs(source, target, args.source_experiment, args.experiment, args.dry_run)
    register_mvp(target, args.mvp_results_dir, args.experiment, args.dry_run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
