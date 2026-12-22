"""CAP-028/CAP-029 Part 1: differential properties of the extracted hybrid deps.

Generated values test the pure algorithms (MMR, claim walk, name
normalization, pgvector parsing) against the unchanged legacy
implementations. The real-store claim SQL is compared separately in
tests/integration/test_castellan_claim_store.py. retrieve_hybrid
orchestration is covered by the Part 2 properties below.
"""
from __future__ import annotations

from hypothesis import given, settings
from hypothesis import strategies as st

from castellan import _claim_walk as core_walk
from castellan import _entities as core_entities
from castellan import _fusion as core_fusion
from castellan import _retrieve_hybrid as core_hybrid
from castellan.storage import _parse_pgvector as core_parse
from hermes_librarian import claim_walk as legacy_walk
from hermes_librarian import entities as legacy_entities
from hermes_librarian import fusion as legacy_fusion
from hermes_librarian import retrieve_hybrid as legacy_hybrid
from hermes_librarian.reception import normalize_surface as legacy_surface
from hermes_librarian.store_vec import _parse_pgvector as legacy_parse

FLOATS = st.floats(-2, 2, allow_nan=False, allow_infinity=False)
VECTORS = st.one_of(
    st.none(),
    st.lists(FLOATS, max_size=6),
    st.just([]),
    st.just([0.0, 0.0, 0.0]),
)


@st.composite
def mmr_inputs(draw):
    ids = draw(st.lists(st.sampled_from(["a", "b", "c", "d", "e", "f"]),
                        unique=True, max_size=6))
    vectors = {i: draw(VECTORS) for i in ids if draw(st.booleans())}
    lam = draw(st.floats(0, 1, allow_nan=False))
    limit = draw(st.integers(-1, 14))
    return ids, vectors, lam, limit


@given(mmr_inputs())
@settings(max_examples=200)
def test_mmr_matches_legacy(case):
    ids, vectors, lam, limit = case
    actual = core_fusion.mmr(ids, vectors, lam=lam, limit=limit)
    assert actual == legacy_fusion.mmr(ids, vectors, lam=lam, limit=limit)
    assert len(actual) <= max(0, min(limit, len(ids)))
    if ids and limit > 0:
        assert actual[0] == ids[0]


@given(VECTORS, VECTORS)
@settings(max_examples=200)
def test_cosine_matches_legacy(left, right):
    assert core_fusion._cosine(left, right) == legacy_fusion._cosine(left, right)


@st.composite
def walk_inputs(draw):
    nodes = ["1", "2", "3", "4", "5"]
    edges = {}
    for node in nodes:
        if draw(st.booleans()):
            edges[node] = [
                (draw(st.sampled_from(["10", "11", "12", "13"])),
                 draw(st.sampled_from(nodes)))
                for _ in range(draw(st.integers(0, 10)))
            ]
    start = draw(st.lists(st.sampled_from(nodes), unique=True, max_size=3))
    hops = draw(st.integers(-1, 4))
    per_node = draw(st.integers(-1, 10))
    per_hop = draw(st.integers(-1, 25))
    return start, edges, hops, per_node, per_hop


@given(walk_inputs())
@settings(max_examples=200)
def test_walk_matches_legacy_and_bounds(case):
    start, edges, hops, per_node, per_hop = case
    actual = core_walk.walk(start, edges, hops=hops, per_node=per_node, per_hop=per_hop)
    assert actual == legacy_walk.walk(
        start, edges, hops=hops, per_node=per_node, per_hop=per_hop)
    if hops > 0 and per_node > 0 and per_hop > 0:
        assert len(actual) <= hops * per_hop
        assert len(actual) == len(set(actual))


@given(st.text(max_size=60))
@settings(max_examples=200)
def test_normalize_name_matches_legacy(text):
    assert core_entities.normalize_name(text) == legacy_entities.normalize_name(text)
    assert core_entities.normalize_surface(text) == legacy_surface(text)


@given(st.one_of(
    st.none(),
    st.lists(FLOATS, max_size=8),
    st.lists(st.integers(-100, 100), max_size=8).map(tuple),
    st.lists(FLOATS, max_size=8).map(
        lambda xs: "[" + ",".join(repr(x) for x in xs) + "]"),
    st.sampled_from(["", "[]", "[ ]", "1,2,3", "  [0.5, -1.25]  "]),
))
@settings(max_examples=200)
def test_parse_pgvector_matches_legacy(raw):
    assert core_parse(raw) == legacy_parse(raw)


def test_defaults_preserved():
    import inspect

    assert inspect.signature(core_walk.walk).parameters["hops"].default == 2
    assert inspect.signature(core_walk.walk).parameters["per_node"].default == 8
    assert inspect.signature(core_walk.walk).parameters["per_hop"].default == 20
    assert inspect.signature(core_fusion.mmr).parameters["lam"].default == 0.7


WORDS = st.sampled_from([
    "acme", "postgres", "vector", "index", "librarian", "what", "does",
    "the", "use", "how", "redis", "acme-corp", "o'brien", "x_1",
])


@given(st.lists(WORDS, max_size=8).map(" ".join))
@settings(max_examples=200)
def test_entity_phrases_matches_legacy(query):
    actual = core_hybrid._entity_phrases(query)
    assert actual == legacy_hybrid._entity_phrases(query)
    assert len(actual) == len(set(actual))
    assert all(1 <= len(phrase.split()) <= 3 for phrase in actual)


@given(st.text(max_size=80))
@settings(max_examples=200)
def test_entity_phrases_arbitrary_text_matches_legacy(query):
    assert core_hybrid._entity_phrases(query) == legacy_hybrid._entity_phrases(query)


def test_retrieve_hybrid_defaults_preserved():
    import inspect

    core_sig = inspect.signature(core_hybrid.retrieve_hybrid)
    legacy_sig = inspect.signature(legacy_hybrid.retrieve_hybrid)
    assert list(core_sig.parameters) == list(legacy_sig.parameters)
    assert core_sig.parameters["limit"].default == 24
    assert core_sig.parameters["lexical_turn_ids"].default is None
    assert core_hybrid._STOPWORDS == legacy_hybrid._STOPWORDS
