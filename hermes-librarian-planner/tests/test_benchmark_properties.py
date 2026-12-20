import json
import sys
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

LIB = Path(__file__).resolve().parents[1] / "bot" / "lib"
sys.path.insert(0, str(LIB))

import benchmark_lifecycle  # noqa: E402
from benchmark_contract import (  # noqa: E402
    result_skeleton,
    select_questions,
    validate_execution_manifest,
    validate_result_contract,
)
from benchmark_lifecycle import (  # noqa: E402
    BenchmarkLifecycle,
    CommandResult,
    LifecycleError,
    _model_slug,
)


def manifest(question_ids):
    return {
        "profile": "retrieval",
        "baseline_revision": "main",
        "candidate_revision": "HEAD",
        "question_ids": question_ids,
        "retrieval_arms": ["baseline"],
        "checkpoint_policy": "compatible_reuse",
        "answer_model": "provider/answer",
        "judge_model": "provider/judge",
        "max_spend_usd": 0,
        "timeout_seconds": 300,
    }


@given(st.lists(st.text(alphabet="abcdef0123456789", min_size=1, max_size=12), min_size=1, max_size=40, unique=True))
def test_question_selection_preserves_manifest_order(question_ids):
    dataset = [{"question_id": qid} for qid in reversed(question_ids)]
    selected = select_questions(dataset, question_ids)
    assert [row["question_id"] for row in selected] == question_ids


@given(st.lists(st.text(alphabet="abc012", min_size=1, max_size=8), min_size=1, max_size=30, unique=True))
def test_manifest_hash_is_canonical_and_secret_free(question_ids):
    first = validate_execution_manifest(manifest(question_ids))
    second = validate_execution_manifest(json.loads(json.dumps(first)))
    assert first["configuration_sha256"] == second["configuration_sha256"]
    assert "password" not in json.dumps(first).lower()


@given(
    correct=st.integers(min_value=0, max_value=500),
    incorrect=st.integers(min_value=0, max_value=500),
    failed=st.integers(min_value=0, max_value=500),
    unjudged=st.integers(min_value=0, max_value=500),
)
def test_metric_counts_reconcile(correct, incorrect, failed, unjudged):
    result = result_skeleton(manifest(["q1"]))
    result["answer_evaluation"] = {
        "correct": correct,
        "incorrect": incorrect,
        "failed": failed,
        "unjudged": unjudged,
        "total": correct + incorrect + failed + unjudged,
    }
    assert validate_result_contract(result) is result


@given(st.text(min_size=1, max_size=80))
def test_model_slug_never_creates_paths(model):
    slug = _model_slug(model)
    assert "/" not in slug
    assert "\\" not in slug
    assert ".." not in slug


def test_report_transfers_canonical_values_without_recalculation(tmp_path, monkeypatch):
    monkeypatch.setenv("LME_PLANNER_ARTIFACT_ROOT", str(tmp_path))
    lifecycle = BenchmarkLifecycle(
        validate_execution_manifest(manifest(["q1"])), tmp_path / "dataset.json"
    )
    lifecycle.state.artifact_dir.mkdir(parents=True)
    lifecycle.result.update({
        "status": "completed",
        "property_test_gate": {"status": "passed"},
        "answer_evaluation": {
            "correct": 7, "incorrect": 2, "failed": 0, "unjudged": 1, "total": 10
        },
        "limitations": ["test limitation"],
    })
    rendered = lifecycle.render_report().read_text()
    assert "Correct: 7" in rendered
    assert "Total: 10" in rendered
    assert "Mandatory property gate: passed" in rendered


def test_lifecycle_overrides_all_supported_dsn_names(tmp_path, monkeypatch):
    monkeypatch.setenv("LME_PLANNER_ARTIFACT_ROOT", str(tmp_path))
    lifecycle = BenchmarkLifecycle(
        validate_execution_manifest(manifest(["q1"])), tmp_path / "dataset.json"
    )
    lifecycle.state.port = 6543
    env = lifecycle._env()
    assert env["HYBRID_AGE_DSN"] == lifecycle.state.dsn
    assert env["HYBRID_AGE_DSN_DEFAULT"] == lifecycle.state.dsn
    assert env["HERMES_LIBRARIAN_DSN"] == lifecycle.state.dsn
    assert env["HERMES_LIBRARIAN_BENCH_DSN"] == lifecycle.state.dsn


def test_tier1_gate_is_zero_cost_and_blocks_regressions_before_model_calls(tmp_path, monkeypatch):
    monkeypatch.setenv("LME_PLANNER_ARTIFACT_ROOT", str(tmp_path))
    rapid = manifest(["q1"])
    rapid.update({
        "profile": "rapid",
        "checkpoint_policy": "fresh",
        "retrieval_arms": ["hybrid"],
        "answer_model": "provider/answer",
        "judge_model": "provider/judge",
        "max_spend_usd": 1,
    })
    lifecycle = BenchmarkLifecycle(validate_execution_manifest(rapid), tmp_path / "dataset.json")
    lifecycle.state.artifact_dir.mkdir(parents=True)

    def result(candidate_recall):
        metrics = lambda recall: {  # noqa: E731
            "questions": 1,
            "p95_latency_ms": 50,
            "mean_injected_tokens": 500,
            "tier1": {"mean_recall_at_k": recall},
        }
        return CommandResult(
            argv=["python"],
            elapsed_seconds=0.1,
            stdout=json.dumps({
                "ok": True,
                "result": {
                    "status": "completed",
                    "retrieval_arms": {
                        "vector": {"metrics": metrics(0.8)},
                        "hybrid": {"metrics": metrics(candidate_recall)},
                    },
                },
            }),
        )

    def paired_runner(candidate_recall, baseline_recall):
        calls = iter((candidate_recall, baseline_recall))

        def run(argv, **kwargs):
            if argv[:3] == ["git", "worktree", "add"]:
                return CommandResult(argv=argv, elapsed_seconds=0.1)
            return result(next(calls))

        return run

    monkeypatch.setattr(benchmark_lifecycle, "_safe_run", paired_runner(0.9, 0.8))
    gate = lifecycle.tier1_gate()
    assert gate["status"] == "passed"
    assert gate["model_calls"] == 0
    assert gate["spend_usd"] == 0

    monkeypatch.setattr(benchmark_lifecycle, "_safe_run", paired_runner(0.7, 0.8))
    with pytest.raises(LifecycleError, match="recall_not_below_last_release"):
        lifecycle.tier1_gate()
