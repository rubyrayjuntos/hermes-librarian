"""CAP-007/008/010: properties of the real extracted service, no model doubles."""
from __future__ import annotations

import asyncio

from hypothesis import given, settings
from hypothesis import strategies as st

from castellan.embedding import LOCAL_MODEL_ID, Embedder, get_shared_embedder

URLS = st.sampled_from([None, "", "local", " FASTEMBED ", "inprocess", "-"])
MODELS = st.sampled_from(["", "nomic-embed-text", "nomic-embed-text:latest",
                          "nomic-embed-text-v1.5", LOCAL_MODEL_ID])
BLANK = st.text(alphabet=" \r\n\t", max_size=20)


@given(URLS, MODELS, st.integers(min_value=1, max_value=1536))
def test_local_cache_key_preserves_alias_and_dimension(url, model, dim):
    get_shared_embedder.cache_clear()
    try:
        first = get_shared_embedder(url, model, dim, cache_dir="cache-a")
        assert first is get_shared_embedder("", LOCAL_MODEL_ID, dim, cache_dir="cache-a")
        assert first is not get_shared_embedder("", LOCAL_MODEL_ID, dim + 1, cache_dir="cache-a")
        assert first is not get_shared_embedder("", LOCAL_MODEL_ID, dim, cache_dir="cache-b")
        assert first._fe is None and first.client is None
    finally:
        get_shared_embedder.cache_clear()


@given(URLS, MODELS, st.booleans(), st.text(max_size=100))
def test_nomic_prefix_exactly_once(url, model, as_query, text):
    engine = Embedder(url, model, cache_dir="unused")
    prefix = "search_query: " if as_query else "search_document: "
    expected = text if text.startswith(("search_query:", "search_document:")) else prefix + text
    actual = engine._nomic_prefix(text, as_query=as_query)
    assert actual == expected
    assert engine._nomic_prefix(actual, as_query=not as_query) == actual
    assert engine._fe is None


@settings(max_examples=40)
@given(st.lists(BLANK, max_size=20), st.booleans())
def test_blank_batch_preserves_positions_without_loading_model(texts, as_query):
    engine = Embedder("", "nomic-embed-text", cache_dir="unused")
    assert asyncio.run(engine.embed_texts(texts, as_query=as_query)) == [None] * len(texts)
    assert engine._fe is None
