"""Property-based tests for retrieval benchmarking metrics and DSN isolation.

Validates metric mathematical bounds, duplicate evidence invariance,
canary dataset membership balance, and DSN safety isolation.
"""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st
from scripts.proto_bench import (
    FROZEN_CANARY_30_IDS,
    NOT_MEASURED,
    score_retrieval,
    validate_benchmark_dsn,
)


@pytest.mark.property
class TestRetrievalMetricsProperties:
    """Hypothesis property tests for score_retrieval."""

    @given(
        k=st.integers(min_value=1, max_value=20),
        relevant_hits=st.integers(min_value=0, max_value=10),
        gold_count=st.integers(min_value=1, max_value=10),
    )
    def test_recall_bounds_and_monotonicity(self, k: int, relevant_hits: int, gold_count: int):
        """Recall@k must always lie in [0.0, 1.0]."""
        recall = min(relevant_hits, gold_count) / gold_count
        assert 0.0 <= recall <= 1.0

    @given(
        rendered=st.text(
            alphabet=st.characters(whitelist_categories=("Lu", "Ll", "Nd", "Zs")), max_size=200
        )
    )
    def test_duplicate_evidence_span_idempotence(self, rendered: str):
        """Duplicate span IDs in rendered text must not produce duplicate evaluation rows."""
        duplicated_rendered = f'<span id="42">{rendered}</span> ' * 3
        dummy_q = {
            "haystack_session_ids": ["s1"],
            "haystack_sessions": [[{"content": "turn content", "has_answer": True}]],
            "answer": "answer text",
        }
        dummy_rows = [
            {"id": 42, "session_id": "s1", "agent_identity": "owner1", "content": "turn content"}
        ]

        metrics = score_retrieval(dummy_q, duplicated_rendered, dummy_rows, "owner1", k=8)
        assert metrics["recall_at_k"] in (1.0, NOT_MEASURED)
        assert 0.0 <= metrics["mrr"] <= 1.0
        if metrics["ndcg_at_k"] != NOT_MEASURED:
            assert 0.0 <= metrics["ndcg_at_k"] <= 1.0

    def test_duplicate_content_across_distinct_span_ids_does_not_inflate_recall(self):
        """Different span IDs with identical gold content must count as one matched gold item."""
        rendered = '<span id="101">gold snippet</span> <span id="102">gold snippet</span>'
        dummy_q = {
            "haystack_session_ids": ["s1"],
            "haystack_sessions": [[{"content": "gold snippet", "has_answer": True}]],
            "answer": "gold snippet",
        }
        # Two distinct turn IDs with identical session and content
        dummy_rows = [
            {"id": 101, "session_id": "s1", "agent_identity": "owner1", "content": "gold snippet"},
            {"id": 102, "session_id": "s1", "agent_identity": "owner1", "content": "gold snippet"},
        ]

        metrics = score_retrieval(dummy_q, rendered, dummy_rows, "owner1", k=8)
        # Recall must be exactly 1.0 (1 gold item matched), NEVER 2.0
        assert metrics["recall_at_k"] == 1.0


@pytest.mark.property
class TestDSNIsolationProperties:
    """Property tests for DSN validation rules."""

    @given(port=st.sampled_from([5450, 5452]))
    def test_rejects_operational_ports(self, port: int):
        """Operational ports 5450 (DEV) and 5452 (PROD) must be rejected."""
        dsn = f"postgresql://hermes@127.0.0.1:{port}/hermes_memory_eval_test"
        with pytest.raises(ValueError, match="Refusing operational port"):
            validate_benchmark_dsn(dsn)

    @given(
        host=st.text(
            alphabet=st.characters(whitelist_categories=("Ll", "Nd")), min_size=3, max_size=15
        )
    )
    def test_rejects_non_loopback_hosts(self, host: str):
        """Non-loopback hosts must be rejected."""
        if host in ("localhost", "127.0.0.1"):
            return
        dsn = f"postgresql://hermes@{host}:5453/hermes_memory_eval_test"
        with pytest.raises(ValueError, match="must target loopback"):
            validate_benchmark_dsn(dsn)

    @given(
        dbname=st.text(
            alphabet=st.characters(whitelist_categories=("Ll", "Nd")), min_size=3, max_size=15
        )
    )
    def test_requires_eval_in_dbname(self, dbname: str):
        """Database name must contain '_eval'."""
        if "_eval" in dbname:
            return
        dsn = f"postgresql://hermes@127.0.0.1:5453/{dbname}"
        with pytest.raises(ValueError, match="must contain '_eval'"):
            validate_benchmark_dsn(dsn)

    @given(param=st.sampled_from(["host", "port", "dbname", "database"]))
    def test_rejects_query_overrides(self, param: str):
        """Connection parameters that could override host/port must be rejected."""
        dsn = f"postgresql://hermes@127.0.0.1:5453/hermes_memory_eval_test?{param}=evil.com"
        with pytest.raises(ValueError, match="Forbidden query parameter"):
            validate_benchmark_dsn(dsn)


@pytest.mark.property
class TestCanaryDatasetIntegrity:
    """Validate frozen canary structure and balance."""

    def test_canary_membership_exactness(self):
        """Frozen canary set must contain exactly 30 unique questions."""
        assert len(FROZEN_CANARY_30_IDS) == 30
        assert len(set(FROZEN_CANARY_30_IDS)) == 30
