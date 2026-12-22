"""CAP-031 Part 1: differential properties of the extracted quantity routing.

Generated questions/values test the pure router and renderer against the
unchanged legacy implementations. Core and legacy AggregateQuery /
AggregateResult are distinct classes, so comparisons use
dataclasses.asdict, never object equality across the two modules.
Aggregate store reads are Part 2; provider/config wiring stays legacy.
"""
from __future__ import annotations

import dataclasses
from decimal import Decimal

from hypothesis import given, settings
from hypothesis import strategies as st

from castellan import _quantities as core
from hermes_librarian import quantities as legacy

QUESTION_WORDS = st.sampled_from([
    "how", "many", "much", "long", "total", "combined", "altogether",
    "currently", "latest", "now", "between", "times", "spent", "spend",
    "cost", "money", "dollars", "hours", "minutes", "days", "weeks",
    "months", "years", "number", "of", "and", "for", "at", "the", "my",
    "did", "i", "what", "is", "was", "more", "than", "average", "each",
    "games", "game", "books", "fern", "repotted", "moved", "bought",
    "groceries", "rent", "gym", "visits", "plants", "coffee", "two",
    "three", "?", ",", "$", "all", "across", "in", "since", "after",
    "before", "passed", "right", "these", "old", "recent",
])

TOKENS = st.sampled_from([
    "games", "game", "class", "classes", "gas", "ss", "s", "ab", "abc",
    "books", "box", "hours", "fern", "x", "",
])


@given(st.lists(QUESTION_WORDS, max_size=14).map(" ".join))
@settings(max_examples=200)
def test_classify_aggregate_word_list_matches_legacy(question):
    assert dataclasses.asdict(core.classify_aggregate(question)) == dataclasses.asdict(
        legacy.classify_aggregate(question))


@given(st.text(max_size=120))
@settings(max_examples=200)
def test_classify_aggregate_arbitrary_text_matches_legacy(question):
    assert dataclasses.asdict(core.classify_aggregate(question)) == dataclasses.asdict(
        legacy.classify_aggregate(question))


@given(st.lists(TOKENS, max_size=8))
@settings(max_examples=200)
def test_token_variants_matches_legacy(tokens):
    actual = core.token_variants(tokens)
    assert actual == legacy.token_variants(tokens)
    assert len(actual) == len(set(actual))


@given(st.lists(QUESTION_WORDS, max_size=12).map(" ".join))
@settings(max_examples=200)
def test_q_tokens_and_item_groups_match_legacy(text):
    assert core._q_tokens(text) == legacy._q_tokens(text)
    assert core._item_groups(text) == legacy._item_groups(text)


@given(st.text(max_size=80))
@settings(max_examples=200)
def test_event_phrase_matches_legacy(text):
    assert core._event_phrase(text) == legacy._event_phrase(text)


VALUES = st.one_of(
    st.none(),
    st.decimals(min_value="-100000", max_value="100000", places=4,
                allow_nan=False, allow_infinity=False),
    st.sampled_from([Decimal(0), Decimal("-0.50"), Decimal("1.500"),
                     Decimal("100.00"), Decimal("-7")]),
)
HTML_TEXT = st.text(
    alphabet=st.sampled_from(list("ab <>&\"'/=fern")), max_size=20)


@given(
    st.sampled_from(["count", "sum", "date_diff", "latest", "lookup"]),
    HTML_TEXT,
    VALUES,
    st.one_of(st.none(), HTML_TEXT),
    st.integers(0, 30),
    st.lists(st.integers(-5, 10000), max_size=30).map(tuple),
)
@settings(max_examples=200)
def test_format_aggregate_line_matches_legacy(route, item, value, unit, rows, span_ids):
    core_result = core.AggregateResult(route, item, value, unit, rows, span_ids)
    legacy_result = legacy.AggregateResult(route, item, value, unit, rows, span_ids)
    actual = core.format_aggregate_line(core_result)
    assert actual == legacy.format_aggregate_line(legacy_result)
    if value is not None and rows:
        rendered = actual.split('spans="', 1)[1].split('"', 1)[0]
        assert len([s for s in rendered.split(",") if s]) <= core.MAX_RENDERED_SPANS


@given(
    st.one_of(
        st.just(""),
        st.just("   \n"),
        st.text(max_size=40).map(lambda t: "<memory>\n" + t),
        st.text(max_size=40),
    ),
    st.one_of(st.just(""), st.text(max_size=40)),
)
@settings(max_examples=200)
def test_attach_aggregate_matches_legacy(block, line):
    assert core.attach_aggregate(block, line) == legacy.attach_aggregate(block, line)


def test_defaults_and_signatures_preserved():
    import inspect

    assert core.MAX_RENDERED_SPANS == legacy.MAX_RENDERED_SPANS == 20
    assert core.WORD_NUMBERS == legacy.WORD_NUMBERS
    assert core.UNIT_OF == legacy.UNIT_OF
    assert core._STOP == legacy._STOP
    assert core._Q_STOP == legacy._Q_STOP
    assert core._GENERIC_ITEM == legacy._GENERIC_ITEM
    for name in ("classify_aggregate", "token_variants", "format_aggregate_line",
                 "attach_aggregate", "_q_tokens", "_item_groups", "_event_phrase",
                 "_counted", "_fmt_decimal"):
        assert list(inspect.signature(getattr(core, name)).parameters) == list(
            inspect.signature(getattr(legacy, name)).parameters)
    for core_cls, legacy_cls in ((core.AggregateQuery, legacy.AggregateQuery),
                                 (core.AggregateResult, legacy.AggregateResult)):
        core_fields = dataclasses.fields(core_cls)
        legacy_fields = dataclasses.fields(legacy_cls)
        assert [f.name for f in core_fields] == [f.name for f in legacy_fields]
        for cf, lf in zip(core_fields, legacy_fields):
            assert cf.default == lf.default
            assert (cf.default_factory is dataclasses.MISSING) == (
                lf.default_factory is dataclasses.MISSING)
    query = core.AggregateQuery("lookup")
    assert dataclasses.asdict(query) == dataclasses.asdict(legacy.AggregateQuery("lookup"))
    assert query.item_tokens == () and query.groups == () and query.multi is False
    assert core.AggregateResult("count", "games", None, "count", 0).span_ids == ()
