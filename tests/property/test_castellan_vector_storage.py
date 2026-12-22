"""CAP-009/CAP-026: exact pure helper parity, no fake runtime embeddings."""
from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from castellan.storage import (
    assert_embedding_compatible,
    clamp_hnsw_ef_search,
    embedding_dim_of,
    hnsw_ef_search_sql,
)
from hermes_librarian import store as legacy


@given(st.integers(min_value=-10000, max_value=10000))
def test_hnsw_bounds_and_sql_match_legacy(ef):
    assert clamp_hnsw_ef_search(ef) == legacy.clamp_hnsw_ef_search(ef)
    assert 10 <= clamp_hnsw_ef_search(ef) <= 400
    assert hnsw_ef_search_sql(ef) == legacy.hnsw_ef_search_sql(ef)


@given(st.lists(st.floats(allow_nan=False, allow_infinity=False), max_size=50),
       st.integers(min_value=1, max_value=51))
def test_dimension_guard_matches_legacy(numbers, expected):
    # Generated numeric literals are parser inputs only, never DB/model evidence.
    literal = "[" + ",".join(str(n) for n in numbers) + "]"
    assert embedding_dim_of(literal) == legacy.embedding_dim_of(literal) == len(numbers)
    if len(numbers) == expected:
        assert_embedding_compatible(literal, expected)
        legacy.assert_embedding_compatible(literal, expected)
    else:
        with pytest.raises(ValueError) as core:
            assert_embedding_compatible(literal, expected)
        with pytest.raises(ValueError) as old:
            legacy.assert_embedding_compatible(literal, expected)
        assert str(core.value) == str(old.value)


@given(st.sampled_from([None, "", "[]", "[invalid]", "[1,invalid]", " "]))
def test_missing_or_unparseable_dimension_matches_legacy(literal):
    assert embedding_dim_of(literal) == legacy.embedding_dim_of(literal)
