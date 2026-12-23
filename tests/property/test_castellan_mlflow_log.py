"""Tests for scripts/castellan_mlflow_log.py against a fake MLflow HTTP server (synthetic data only)."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "castellan_mlflow_log.py"


@pytest.fixture(scope="module")
def logger_mod():
    spec = importlib.util.spec_from_file_location("castellan_mlflow_log", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class FakeMLflow:
    def __init__(self, corrupt_readback=False, fail_writes=False):
        self.runs = {}
        self.artifacts = {}
        self.experiments = {}
        self.corrupt_readback = corrupt_readback
        self.fail_writes = fail_writes
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, body=b"{}"):
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)

            def _body(self):
                n = int(self.headers.get("Content-Length", 0))
                return self.rfile.read(n)

            def do_GET(self):
                u = urlparse(self.path)
                q = parse_qs(u.query)
                if u.path.endswith("experiments/get-by-name"):
                    name = q["experiment_name"][0]
                    if name in outer.experiments:
                        return self._send(200, json.dumps({"experiment": {"experiment_id": outer.experiments[name]}}).encode())
                    return self._send(404)
                if u.path.endswith("runs/get"):
                    run = outer.runs[q["run_id"][0]]
                    data = json.loads(json.dumps(run))
                    if outer.corrupt_readback and data["data"]["metrics"]:
                        data["data"]["metrics"][0]["value"] += 1.0
                    return self._send(200, json.dumps({"run": data}).encode())
                if u.path == "/get-artifact":
                    key = (q["run_uuid"][0], q["path"][0])
                    return self._send(200, outer.artifacts[key])
                return self._send(404)

            def do_POST(self):
                body = json.loads(self._body() or b"{}")
                if outer.fail_writes:
                    return self._send(500)
                p = urlparse(self.path).path
                if p.endswith("experiments/create"):
                    eid = str(len(outer.experiments) + 1)
                    outer.experiments[body["name"]] = eid
                    return self._send(200, json.dumps({"experiment_id": eid}).encode())
                if p.endswith("runs/create"):
                    rid = f"run{len(outer.runs) + 1}"
                    outer.runs[rid] = {"info": {"run_id": rid, "experiment_id": body["experiment_id"]},
                                       "data": {"metrics": [], "params": [], "tags": body.get("tags", [])}}
                    return self._send(200, json.dumps({"run": outer.runs[rid]}).encode())
                if p.endswith("runs/log-batch"):
                    d = outer.runs[body["run_id"]]["data"]
                    d["metrics"].extend(body.get("metrics", []))
                    d["params"].extend(body.get("params", []))
                    return self._send(200)
                return self._send(200)

            def do_PUT(self):
                data = self._body()
                if outer.fail_writes:
                    return self._send(500)
                parts = urlparse(self.path).path.split("/artifacts/", 2)
                run_id = parts[1].split("/")[1]
                outer.artifacts[(run_id, parts[2])] = data
                return self._send(200)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    @property
    def uri(self):
        return f"http://127.0.0.1:{self.server.server_address[1]}"

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *a):
        self.server.shutdown()
        self.server.server_close()


def _paired_doc(n=4):
    results = []
    for i in range(n):
        arm = {"sha256": f"{i:064x}", "ordered_ids": [i, i + 1], "status": "ok", "route": None,
               "recall_count": 2, "recall_src": [str(i)], "latency_ms": 10.0 * (i + 1),
               "metrics": {"recall_at_k": 1.0 if i % 2 == 0 else "not_measured", "ndcg_at_k": 0.5,
                           "mrr": 1.0, "window_hit": "not_measured"},
               "all_refs_owner_resolved": True}
        results.append({"question_id": f"q{i}", "question_type": "multi-session", "legacy": dict(arm),
                        "core": dict(arm), "match": {"sha256": True}, "valid": True})
    return {"meta": {"candidate_sha": "a" * 40, "dataset_sha256": "d" * 64, "checkpoint_sha256": "c" * 64,
                     "mode": "canary", "embedding": "local", "paid_calls": 0, "arms": ["legacy", "core"],
                     "settings": {"vector_k": 12}},
            "results": results}


def _proto_doc():
    return {"git_commit": "b" * 40, "git_branch": "x", "engine": "v1.8.0-legacy", "run_flavor": "full",
            "questions_count": 2,
            "summary": {"projected_sonnet": 0.8, "mean_recall_at_8": 0.7, "verdict": "PARITY (PASS)"},
            "results": [{"question_id": "q1", "question_type": "multi-session", "latency_ms": 5.0,
                         "turn_ids_retrieved": [1], "recall_at_k": 1.0, "ndcg_at_k": 1.0, "mrr": 1.0,
                         "window_hit": True},
                        {"question_id": "q2", "question_type": "multi-session", "latency_ms": 7.0,
                         "turn_ids_retrieved": [2], "recall_at_k": 0.4, "ndcg_at_k": 0.4, "mrr": 0.5,
                         "window_hit": False}]}


def _write(tmp_path, doc):
    p = tmp_path / "results.json"
    p.write_text(json.dumps(doc))
    return p


def test_paired_results_logged_with_tables_and_read_back(logger_mod, tmp_path):
    path = _write(tmp_path, _paired_doc())
    with FakeMLflow() as fake:
        info = logger_mod.log_results_file(path, tracking_uri=fake.uri, qualification=True)
        assert info is not None
        run = fake.runs[info["run_id"]]
        metrics = {m["key"]: m["value"] for m in run["data"]["metrics"]}
        params = {p["key"]: p["value"] for p in run["data"]["params"]}
        tags = {t["key"]: t["value"] for t in run["data"]["tags"]}
        assert metrics["paired_exact_matches"] == 4 and metrics["paired_total"] == 4
        assert metrics["legacy_mean_recall_at_8"] == 1.0
        assert metrics["legacy_recall_at_8_n"] == 2
        assert params["dataset_sha256"] == "d" * 64 and params["git_commit"] == "a" * 40
        assert params["setting_vector_k"] == "12"
        assert tags["paired_verdict"] == "4/4 exact pairs"
        assert fake.artifacts[(info["run_id"], "results.json")] == path.read_bytes()
        for arm in ("legacy", "core"):
            table = json.loads(fake.artifacts[(info["run_id"], f"tables/{arm}_per_question.json")])
            assert "question_id" in table["columns"] and len(table["data"]) == 4
        assert info["experiment"] == "castellan-benchmarks"


def test_proto_results_relabel_projections(logger_mod, tmp_path):
    path = _write(tmp_path, _proto_doc())
    with FakeMLflow() as fake:
        info = logger_mod.log_results_file(path, tracking_uri=fake.uri, qualification=True,
                                           dataset_sha256="e" * 64)
        metrics = {m["key"]: m["value"] for m in fake.runs[info["run_id"]]["data"]["metrics"]}
        params = {p["key"]: p["value"] for p in fake.runs[info["run_id"]]["data"]["params"]}
        assert metrics["projection_not_measured_sonnet"] == 0.8
        assert not any(k.startswith("projected_") for k in metrics)
        assert params["dataset_sha256"] == "e" * 64


def test_exploratory_results_go_to_separate_experiment(logger_mod, tmp_path):
    doc = _proto_doc()
    doc["run_flavor"] = "limit50"
    path = _write(tmp_path, doc)
    with FakeMLflow() as fake:
        info = logger_mod.log_results_file(path, tracking_uri=fake.uri)
        assert info["experiment"] == "castellan-benchmarks-exploratory"


def test_failed_write_fails_qualification_but_only_warns_otherwise(logger_mod, tmp_path, capsys):
    path = _write(tmp_path, _paired_doc())
    with FakeMLflow(fail_writes=True) as fake:
        with pytest.raises(logger_mod.MLflowLogError):
            logger_mod.log_results_file(path, tracking_uri=fake.uri, qualification=True)
        assert logger_mod.log_results_file(path, tracking_uri=fake.uri, qualification=False) is None
    assert "Warning" in capsys.readouterr().err


def test_unreachable_server_fails_qualification(logger_mod, tmp_path):
    path = _write(tmp_path, _paired_doc())
    with pytest.raises(logger_mod.MLflowLogError):
        logger_mod.log_results_file(path, tracking_uri="http://127.0.0.1:9", qualification=True)


def test_readback_mismatch_fails_qualification(logger_mod, tmp_path):
    path = _write(tmp_path, _paired_doc())
    with FakeMLflow(corrupt_readback=True) as fake:
        with pytest.raises(logger_mod.MLflowLogError):
            logger_mod.log_results_file(path, tracking_uri=fake.uri, qualification=True)


def test_raw_text_fields_are_refused(logger_mod, tmp_path):
    doc = _paired_doc()
    doc["results"][0]["question"] = "synthetic"
    path = _write(tmp_path, doc)
    with FakeMLflow() as fake:
        with pytest.raises(logger_mod.MLflowLogError):
            logger_mod.log_results_file(path, tracking_uri=fake.uri, qualification=True)
        assert fake.runs == {}


def test_refuses_tokyo_eye_port(logger_mod, tmp_path):
    path = _write(tmp_path, _paired_doc())
    with pytest.raises(logger_mod.MLflowLogError):
        logger_mod.log_results_file(path, tracking_uri="http://127.0.0.1:5000", qualification=True)


def test_cli_exit_codes_and_no_mlflow_package_needed(logger_mod, tmp_path):
    path = _write(tmp_path, _paired_doc())
    env = {"PATH": "/usr/bin:/bin", "PYTHONPATH": ""}
    with FakeMLflow(fail_writes=True) as fake:
        q = subprocess.run([sys.executable, str(SCRIPT), str(path), "--tracking-uri", fake.uri, "--qualification"],
                           capture_output=True, text=True, env=env)
        w = subprocess.run([sys.executable, str(SCRIPT), str(path), "--tracking-uri", fake.uri],
                           capture_output=True, text=True, env=env)
    assert q.returncode == 3
    assert w.returncode == 0
    with FakeMLflow() as fake:
        ok = subprocess.run([sys.executable, str(SCRIPT), str(path), "--tracking-uri", fake.uri, "--qualification"],
                            capture_output=True, text=True, env=env)
    assert ok.returncode == 0, ok.stderr


def test_logger_does_not_import_mlflow():
    source = SCRIPT.read_text()
    assert "import mlflow" not in source


def test_paired_logs_recorded_head_and_model_revision(logger_mod, tmp_path):
    doc = _paired_doc()
    doc["meta"].update({"candidate_sha": "f" * 40, "accepted_reference_sha": "9" * 40,
                       "embedding_model_id": "nomic-ai/nomic-embed-text-v1.5",
                       "embedding_model_revision": "e" * 40, "database": "hermes_memory_eval_x"})
    path = _write(tmp_path, doc)
    with FakeMLflow() as fake:
        info = logger_mod.log_results_file(path, tracking_uri=fake.uri, qualification=True)
        run = fake.runs[info["run_id"]]
        params = {p["key"]: p["value"] for p in run["data"]["params"]}
        tags = {t["key"]: t["value"] for t in run["data"]["tags"]}
        assert params["git_commit"] == "f" * 40 and tags["git_commit"] == "f" * 40
        assert tags["mlflow.runName"] == "paired-canary-ffffffff"
        assert params["accepted_reference_sha"] == "9" * 40
        assert params["embedding_model_id"] == "nomic-ai/nomic-embed-text-v1.5"
        assert params["embedding_model_revision"] == "e" * 40
        assert params["database"] == "hermes_memory_eval_x"
