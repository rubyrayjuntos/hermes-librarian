import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bot" / "lib"))

from benchmark_contract import (
    result_skeleton,
    select_questions,
    validate_execution_manifest,
    validate_result_contract,
)

from hermes_memory import (
    _benchmark_dsn,
    _dispatch,
    _injected_turn_ids,
    _longmemeval_evidence,
    _percentile,
    _summarize_lme_arm,
    validate_benchmark_target,
)


def retrieval_manifest(**overrides):
    value = {
        "profile": "retrieval",
        "baseline_revision": "a" * 40,
        "candidate_revision": "b" * 40,
        "question_ids": ["q2"],
        "retrieval_arms": ["vector", "hybrid"],
        "checkpoint_policy": "compatible_reuse",
        "answer_model": "not-called",
        "judge_model": "not-called",
        "max_spend_usd": 0,
        "timeout_seconds": 300,
    }
    value.update(overrides)
    return value


class BenchmarkTargetTests(unittest.TestCase):
    def test_allows_eval_database_on_non_installed_port(self):
        target = validate_benchmark_target(
            "postgres://hermes:placeholder@127.0.0.1:5453/hermes_memory_eval"
        )
        self.assertEqual(target, {"database": "hermes_memory_eval", "port": 5453})

    def test_refuses_production_and_installed_ports(self):
        for port in (5450, 5452):
            with self.subTest(port=port), self.assertRaises(SystemExit):
                validate_benchmark_target(
                    f"postgres://hermes:placeholder@127.0.0.1:{port}/hermes_memory_eval"
                )

    def test_refuses_non_eval_database(self):
        with self.assertRaises(SystemExit):
            validate_benchmark_target(
                "postgres://hermes:placeholder@127.0.0.1:5453/hermes_memory"
            )

    def test_read_only_pool_setting_is_enabled(self):
        from hermes_memory import _read_only_pool_settings

        self.assertEqual(
            _read_only_pool_settings(),
            {"default_transaction_read_only": "on"},
        )

    def test_benchmark_dsn_can_be_separate_from_memory_dsn(self):
        from unittest.mock import patch

        with patch.dict(
            "os.environ",
            {"HERMES_LIBRARIAN_BENCH_DSN": "postgres://localhost/hermes_memory_eval"},
        ):
            self.assertEqual(
                _benchmark_dsn("postgres://localhost/hermes_memory"),
                "postgres://localhost/hermes_memory_eval",
            )

    def test_benchmark_dsn_never_falls_back_to_operational_memory(self):
        from unittest.mock import patch

        with patch.dict("os.environ", {}, clear=True), self.assertRaises(ValueError):
            _benchmark_dsn("postgres://localhost/hermes_memory")

    def test_longmemeval_turn_ids_include_vector_spans_and_graph_fact_spans(self):
        rendered = (
            '<span id="12" speaker="user">vector hit</span>'
            '<grounded_facts spans="23,24"><fact id="c1" spans="23,24">fact</fact>'
        )
        self.assertEqual(_injected_turn_ids(rendered), [12, 23, 24])

    def test_longmemeval_evidence_is_owner_scoped_and_session_normalized(self):
        question = {
            "answer_session_ids": ["session-a"],
            "haystack_session_ids": ["session-a"],
            "haystack_sessions": [[
                {"content": "The answer is in this remembered turn.", "has_answer": True},
            ]],
        }
        rows = [
            {
                "agent_identity": "lme-owner",
                "session_id": "lme-owner:session-a",
                "content": "The answer is in this remembered turn.",
            },
            {
                "agent_identity": "other-owner",
                "session_id": "other:session-a",
                "content": "The answer is in this remembered turn.",
            },
        ]
        result = _longmemeval_evidence(question, rows, "lme-owner")
        self.assertEqual(result["evidence_session_recall"], 1.0)
        self.assertEqual(result["evidence_turn_recall"], 1.0)
        self.assertEqual(result["foreign_owner_turns"], 1)
        foreign_only = _longmemeval_evidence(question, [rows[1]], "lme-owner")
        self.assertEqual(foreign_only["evidence_session_recall"], 0.0)
        self.assertEqual(foreign_only["evidence_turn_recall"], 0.0)

    def test_longmemeval_arm_summary_counts_hybrid_fallbacks(self):
        rows = [
            {
                "question_type": "single-session",
                "evidence_session_recall": 1.0,
                "evidence_turn_recall": 0.5,
                "latency_ms": 10.0,
                "injected_tokens": 40,
                "injected_spans": 2,
                "rendered_facts": 1,
                "hybrid_outcome": "ok",
                "foreign_owner_turns": 0,
            },
            {
                "question_type": "single-session",
                "evidence_session_recall": 0.0,
                "evidence_turn_recall": 0.0,
                "latency_ms": 20.0,
                "injected_tokens": 20,
                "injected_spans": 1,
                "rendered_facts": 0,
                "hybrid_outcome": "fallback",
                "foreign_owner_turns": 1,
            },
        ]
        summary = _summarize_lme_arm(rows)
        self.assertEqual(summary["questions"], 2)
        self.assertEqual(summary["mean_session_recall"], 0.5)
        self.assertEqual(summary["questions_with_graph_facts"], 1)
        self.assertEqual(summary["hybrid_outcomes"]["fallback"], 1)
        self.assertEqual(summary["foreign_owner_turns"], 1)
        self.assertEqual(_percentile([10.0, 20.0], 0.95), 20.0)

    def test_benchmark_rejects_legacy_question_limit(self):
        with self.assertRaises(ValueError):
            _dispatch({"mode": "benchmark", "limit": True})


class BenchmarkContractTests(unittest.TestCase):
    def test_manifest_is_hashed_and_rapid_sizes_are_fixed(self):
        manifest = validate_execution_manifest(retrieval_manifest())
        self.assertEqual(len(manifest["configuration_sha256"]), 64)
        for size in (1, 10, 30):
            validate_execution_manifest(retrieval_manifest(
                profile="rapid",
                question_ids=[f"q{i}" for i in range(size)],
                max_spend_usd=1,
                answer_model="provider/answer",
                judge_model="provider/judge",
            ))
        with self.assertRaises(ValueError):
            validate_execution_manifest(retrieval_manifest(
                profile="rapid", question_ids=["q1", "q2"], max_spend_usd=1,
                answer_model="provider/answer", judge_model="provider/judge",
            ))

    def test_question_selection_follows_manifest_order_not_dataset_order(self):
        dataset = [{"question_id": "q1"}, {"question_id": "q2"}]
        self.assertEqual(
            [row["question_id"] for row in select_questions(dataset, ["q2", "q1"])],
            ["q2", "q1"],
        )

    def test_full_profile_is_an_explicit_authorized_500_row_release_gate(self):
        full = retrieval_manifest(
            profile="full",
            question_ids=[f"q{i}" for i in range(500)],
            checkpoint_policy="fresh",
            max_spend_usd=10,
            answer_model="provider/answer",
            judge_model="provider/judge",
            release_gate_authorized=True,
        )
        self.assertEqual(len(validate_execution_manifest(full)["question_ids"]), 500)
        with self.assertRaisesRegex(ValueError, "all 500"):
            validate_execution_manifest({**full, "question_ids": full["question_ids"][:-1]})
        with self.assertRaisesRegex(ValueError, "release_gate_authorized"):
            validate_execution_manifest({**full, "release_gate_authorized": False})

    def test_result_denominators_must_reconcile(self):
        result = result_skeleton(retrieval_manifest())
        result.update({"run_id": "run-1", "status": "completed"})
        result["answer_evaluation"] = {
            "correct": 1, "incorrect": 1, "failed": 0, "unjudged": 0, "total": 3
        }
        with self.assertRaises(ValueError):
            validate_result_contract(result)


if __name__ == "__main__":
    unittest.main()
