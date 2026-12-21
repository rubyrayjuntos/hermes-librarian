"""Castellan Core required migration set must equal the repository migration set.

The Hermes consumer list (CONSUMER_HEAD_VERSIONS) must stay exactly as it was:
the core check is stricter, the plugin's compatibility semantics are not.
"""
from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from castellan.schema import REQUIRED_MIGRATION_VERSIONS, missing_required
from castellan.storage import clamp_hnsw_ef_search, validate_graph_name
from hermes_librarian.age_cypher import validate_graph_name as legacy_validate_graph_name
from hermes_librarian.schema_guard import (
    CONSUMER_HEAD_VERSIONS,
    list_expected_versions,
    missing_versions,
)
from hermes_librarian.store import clamp_hnsw_ef_search as legacy_clamp_hnsw_ef_search

# Frozen reference: the consumer tuple as shipped before HM-00C.
HERMES_CONSUMER_BEFORE_HM00C = ("V1", "V9", "V10", "V11", "V16", "V17", "V18", "V19", "V20", "V21")


def test_required_set_equals_repository_migration_set() -> None:
    disk = list_expected_versions()
    assert len(disk) == len(set(disk))
    assert set(REQUIRED_MIGRATION_VERSIONS) == set(disk)
    numeric = sorted(REQUIRED_MIGRATION_VERSIONS, key=lambda v: int(v[1:]))
    assert list(REQUIRED_MIGRATION_VERSIONS) == numeric


def test_required_set_covers_current_head() -> None:
    assert REQUIRED_MIGRATION_VERSIONS[-1] == "V30"
    assert len(REQUIRED_MIGRATION_VERSIONS) == len(set(REQUIRED_MIGRATION_VERSIONS))


def test_hermes_consumer_semantics_unchanged() -> None:
    assert tuple(CONSUMER_HEAD_VERSIONS) == HERMES_CONSUMER_BEFORE_HM00C
    assert set(CONSUMER_HEAD_VERSIONS) <= set(REQUIRED_MIGRATION_VERSIONS)


@settings(max_examples=100, deadline=None)
@given(st.integers(min_value=0, max_value=len(REQUIRED_MIGRATION_VERSIONS) - 1))
def test_any_single_missing_version_is_reported(index: int) -> None:
    required = list(REQUIRED_MIGRATION_VERSIONS)
    applied = required[:index] + required[index + 1 :]
    assert missing_required(applied) == missing_versions(applied, required) == [required[index]]


@settings(max_examples=100, deadline=None)
@given(st.lists(st.sampled_from((*REQUIRED_MIGRATION_VERSIONS, "V31", "unknown"))))
def test_missing_required_matches_legacy_forward_gap_semantics(applied) -> None:
    assert missing_required(applied) == missing_versions(applied, REQUIRED_MIGRATION_VERSIONS)


@settings(max_examples=100, deadline=None)
@given(st.integers())
def test_hnsw_bounds_match_legacy(ef) -> None:
    assert clamp_hnsw_ef_search(ef) == legacy_clamp_hnsw_ef_search(ef)


@settings(max_examples=100, deadline=None)
@given(st.text(max_size=64))
def test_graph_validation_matches_legacy(graph) -> None:
    try:
        expected = legacy_validate_graph_name(graph)
    except ValueError as exc:
        with pytest.raises(ValueError) as actual:
            validate_graph_name(graph)
        assert str(actual.value) == str(exc)
    else:
        assert validate_graph_name(graph) == expected
