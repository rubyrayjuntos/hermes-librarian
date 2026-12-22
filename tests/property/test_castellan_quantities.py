"""CAP-031 Parts 1-2: differential properties of the extracted quantities.

Generated questions/values/rows test the pure router, renderer and
aggregate-time helpers against the unchanged legacy implementations.
Core and legacy AggregateQuery / AggregateResult are distinct classes,
so comparisons use dataclasses.asdict, never object equality across
the two modules. Provider/config wiring stays legacy.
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


# --- CAP-031 Part 2: aggregate-time helpers -----------------------------------

import copy
from datetime import date, datetime, timezone

WORDS = st.sampled_from([
    "raise", "raised", "raising", "run", "running", "bike", "bikes",
    "coffee", "games", "game", "class", "classes", "try", "tried",
    "stop", "stopped", "fern", "box", "boxes", "gas", "ss", "a", "ab",
    "hospital", "charity", "followers", "budget", "",
])


@given(st.lists(WORDS, max_size=6))
@settings(max_examples=200)
def test_stem_inflections_candidate_tokens_match_legacy(words):
    for word in words:
        assert core.stem(word) == legacy.stem(word)
        assert core.inflections(word) == legacy.inflections(word)
    groups = tuple((tuple(words[:1]), ()) for _ in words[:2])
    core_query = core.AggregateQuery("sum", tuple(words), "money", groups=groups)
    legacy_query = legacy.AggregateQuery("sum", tuple(words), "money", groups=groups)
    assert core.candidate_tokens(core_query) == legacy.candidate_tokens(legacy_query)


ROW_ITEMS = st.sampled_from([
    "coffee", "bike lights", "bike helmet", "space mountain", "celeste",
    "rain jacket", "hiking poles", "negroni home", "games",
])
ROW_VALUES = st.sampled_from(
    [None, Decimal(1), Decimal(2), Decimal(3), Decimal(5), Decimal(10),
     Decimal(15), Decimal(40), Decimal("2.5")])


@st.composite
def quantity_rows(draw):
    rows = []
    for _ in range(draw(st.integers(0, 8))):
        unit = draw(st.sampled_from(["count", "usd", "hour", "minute", None]))
        value = draw(ROW_VALUES)
        rows.append({
            "span_id": draw(st.integers(1, 6)),
            "item_canon": draw(ROW_ITEMS),
            "summary": draw(st.sampled_from([
                "spent coffee", "bike lights installed", "made negroni home",
                "rode space mountain", "played celeste", "rain jacket",
                "hiking poles", "bought games", ""])),
            "count_value": value if unit == "count" else None,
            "amount": value if unit != "count" else None,
            "unit": unit,
            "mention": draw(st.sampled_from(["event", "recap", "running_total"])),
            "event_date": draw(st.one_of(
                st.none(),
                st.sampled_from([date(2026, 3, 1), date(2026, 3, 11)]))),
            # Real quantity_span rows always carry event_time (the turn ts);
            # mixing None with aware datetimes raises in legacy too.
            "event_time": draw(st.sampled_from([
                datetime(2026, 3, 1, 12, tzinfo=timezone.utc),
                datetime(2026, 3, 2, 12, tzinfo=timezone.utc),
                datetime(2026, 3, 11, 12, tzinfo=timezone.utc)])),
        })
    return rows


@given(quantity_rows(),
       st.sampled_from([("coffee",), ("bike",), ("negroni", "home"),
                        ("rain", "jacket"), ("games",), ("celeste",)]),
       st.booleans())
@settings(max_examples=200)
def test_collapse_and_select_rows_match_legacy(rows, item_tokens, multi):
    assert core.collapse_restatements(copy.deepcopy(rows)) == \
        legacy.collapse_restatements(copy.deepcopy(rows))
    groups = ((item_tokens, ()),)
    if multi:
        groups = groups + ((("hiking", "poles"), ()),)
    core_query = core.AggregateQuery(
        "sum", item_tokens, "money", groups=groups, multi=multi)
    legacy_query = legacy.AggregateQuery(
        "sum", item_tokens, "money", groups=groups, multi=multi)
    assert core.select_rows(core_query, copy.deepcopy(rows)) == \
        legacy.select_rows(legacy_query, copy.deepcopy(rows))


LATER_TEXTS = st.sampled_from([
    "I now have four bikes.",
    "I have 3 bikes and 2 cars.",
    "Close to 1300 followers now, I think.",
    "I have 1,300 Instagram followers.",
    "No numbers here at all.",
    "Four bikes with me on this trip. Also 5 helmets.",
    "My budget is $500 now.",
    "I got a new one.",
    "",
])


@given(st.sampled_from(["bikes", "instagram followers", "budget", ""]),
       st.sampled_from([Decimal(3), Decimal(1250), Decimal(400)]),
       st.lists(LATER_TEXTS, max_size=4))
@settings(max_examples=200)
def test_newer_state_value_matches_legacy(subject, value, later_turns):
    assert core.newer_state_value(subject, value, later_turns) == \
        legacy.newer_state_value(subject, value, later_turns)


DATE_TEXTS = st.sampled_from([
    "I repotted the fern on February 26th.",
    "The mass at St. Mary's was on January 2nd. Then lunch.",
    "I planted the seedlings yesterday.",
    "That was 3 days ago, the workshop.",
    "Last Tuesday I went to the gardening workshop.",
    "On 2026-03-01 I paid for the dentist visit.",
    "May 3 is when it happened, maybe.",
    "It happened on May 3, 2025 at the market.",
    "Today I finished the puzzle. It cost 2.5 hours.",
    "No date in this sentence about coffee.",
    "",
])


@given(st.lists(DATE_TEXTS, max_size=3).map(" ".join),
       st.lists(st.sampled_from(
           ["fern", "seedlings", "workshop", "dentist", "puzzle", "coffee"]),
           max_size=3))
@settings(max_examples=200)
def test_event_date_and_resolve_date_match_legacy(text, item_tokens):
    anchor = datetime(2026, 3, 15, 12, tzinfo=timezone.utc)
    assert core._sentences(text) == legacy._sentences(text)
    assert core._content_tokens(text) == legacy._content_tokens(text)
    assert core._resolve_date(text, anchor) == legacy._resolve_date(text, anchor)
    assert core._resolve_date(text, None) == legacy._resolve_date(text, None)
    assert core.event_date_from_turn(text, item_tokens, anchor=anchor) == \
        legacy.event_date_from_turn(text, item_tokens, anchor=anchor)


@given(st.dates(min_value=date(2024, 1, 1), max_value=date(2027, 12, 31)),
       st.dates(min_value=date(2024, 1, 1), max_value=date(2027, 12, 31)),
       st.sampled_from(["day", "week", "hour", None]),
       st.booleans())
@settings(max_examples=200)
def test_date_diff_value_matches_legacy(d1, d2, target, same_turn):
    assert core.date_diff_value(d1, d2, target, same_turn=same_turn) == \
        legacy.date_diff_value(d1, d2, target, same_turn=same_turn)


def test_part2_constants_and_signatures_preserved():
    import inspect

    assert core.MINUTES_PER == legacy.MINUTES_PER
    assert core._MONTHS == legacy._MONTHS
    assert core._MONTH_ABBR == legacy._MONTH_ABBR
    assert core._WEEKDAYS == legacy._WEEKDAYS
    assert core._VOWELS == legacy._VOWELS
    for name in ("collapse_restatements", "stem", "inflections",
                 "candidate_tokens", "select_rows", "event_date_from_turn",
                 "newer_state_value", "date_diff_value", "_resolve_date",
                 "_to_decimal", "_sentences", "_content_tokens"):
        assert list(inspect.signature(getattr(core, name)).parameters) == list(
            inspect.signature(getattr(legacy, name)).parameters), name
