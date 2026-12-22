"""CAP-031 Part 2 (B-24): matched real-store quantity aggregate reads.

Seed owner-scoped quantity rows in one disposable migrated
PostgreSQL/pgvector database via the legacy write path
(extract_quantities + write_quantities_on_conn; extraction itself stays
legacy), then run identical aggregate calls through the extracted core
store and the unchanged legacy Store on the same rows. Count, sum-money,
sum-duration, date_diff over spans and from turns (real local ONNX
vectors), latest with newer-turn replace and ambiguous abstain, miss,
restatement/running-total collapse, two-item partial-total abstain and
owner isolation are asserted field-by-field (dataclasses.asdict; core
and legacy AggregateQuery/AggregateResult are distinct classes). No
simulated store, generated vectors, external endpoint or benchmark.
_aquantity_line, config and prefetch wiring remain legacy (CAP-032).
"""
from __future__ import annotations

import dataclasses
from decimal import Decimal
from urllib.parse import unquote, urlsplit
from uuid import uuid4

import pytest

from castellan import _quantities as core_q
from castellan.embedding import Embedder, vec_to_literal
from castellan.storage import _StorageContext
from hermes_librarian import quantities as legacy_q
from hermes_librarian.quantities import extract_quantities
from hermes_librarian.store import Store
from hermes_librarian.store_quantities import write_quantities_on_conn

pytestmark = pytest.mark.integration


@pytest.fixture
def guarded_target(request, hermes_test_dsn):
    """Fail before migrations/writes unless this is an isolated test cluster."""
    import psycopg

    try:
        parts = urlsplit(hermes_test_dsn)
        port = parts.port or 5432
        assert parts.scheme in ("postgres", "postgresql")
        assert parts.hostname in ("127.0.0.1", "localhost", "::1")
        assert port not in (5450, 5452)
        assert parts.path == "/hermes_test"
        assert parts.username and parts.password
        assert not parts.query and not parts.fragment
    except (ValueError, AssertionError):
        pytest.fail("refusing non-disposable database target", pytrace=False)
    with psycopg.connect(
        host=parts.hostname, port=port, dbname="postgres",
        user=unquote(parts.username), password=unquote(parts.password),
        connect_timeout=5,
    ) as conn:
        names = conn.execute("SELECT datname FROM pg_database").fetchall()
    assert not any(name.startswith("hermes_memory") for (name,) in names)
    request.getfixturevalue("migrated_db")
    return hermes_test_dsn


# (ts, text, write quantities?) in chronological order. The later-turn
# restatements are deliberately not written: latest must decide from the
# raw later turn, exactly as legacy does.
SEED = [
    ("2026-01-01T00:01:00+00:00", "I spent $15 on coffee.", True),
    ("2026-01-01T00:02:00+00:00", "I spent $15 on coffee.", True),
    ("2026-01-01T00:03:00+00:00",
     "I got new bike lights installed, which were $40.", True),
    ("2026-01-01T00:04:00+00:00",
     "I recently got new bike lights installed, which were $40.", True),
    ("2026-01-01T00:05:00+00:00", "I bought a bike helmet for $120.", True),
    ("2026-01-01T00:06:00+00:00",
     "I've made a Negroni at home 5 times now.", True),
    ("2026-01-01T00:07:00+00:00",
     "I've made a Negroni at home 10 times now.", True),
    ("2026-01-01T00:08:00+00:00", "I rode Space Mountain three times.", True),
    ("2026-01-01T00:09:00+00:00", "I spent 2 hours playing Celeste.", True),
    ("2026-01-01T00:10:00+00:00", "I spent 30 minutes playing Celeste.", True),
    ("2026-01-01T00:11:00+00:00",
     "It took me 2 weeks to finish the jigsaw puzzle.", True),
    ("2026-01-01T00:12:00+00:00",
     "The second jigsaw puzzle took 3 days.", True),
    ("2026-01-01T00:13:00+00:00",
     "On March 1, 2026 I paid $40 for the dentist visit.", True),
    ("2026-01-01T00:14:00+00:00",
     "On March 11, 2026 I paid $90 for the eye exam.", True),
    ("2026-01-01T00:15:00+00:00", "I bought a rain jacket for $120.", True),
    ("2026-01-01T00:16:00+00:00", "The hiking poles were $60.", True),
    ("2026-01-01T00:17:00+00:00", "My budget is $400.", True),
    ("2026-01-01T00:18:00+00:00", "My budget is $500.", True),
    ("2026-01-01T00:19:00+00:00",
     "By the way, I currently have three bikes.", True),
    ("2026-01-01T00:20:00+00:00",
     "I just got a new one, so I'll actually have four bikes with me "
     "on this trip.", False),
    ("2026-01-01T00:21:00+00:00",
     "I've got 1250 followers on Instagram now.", True),
    ("2026-01-01T00:22:00+00:00",
     "I've been meaning to check my current follower count - I think "
     "I'm close to 1300 now.", False),
]

DATE_TURNS = [
    ("2026-03-04T12:00:00+00:00",
     "I went to the gardening workshop at the library today."),
    ("2026-03-10T09:00:00+00:00",
     "I planted the tomato seedlings in the back yard today."),
    ("2026-03-12T09:00:00+00:00", "Unrelated chat about a movie I liked."),
]

DATE_QUESTION = (
    "How many days passed between the day I attended the gardening "
    "workshop and the day I planted the tomato seedlings?")


async def test_quantity_aggregate_reads_match_legacy_on_real_rows(
        guarded_target, tmp_path):
    import asyncpg

    key = uuid4().hex[:12]
    alice = f"cap031-alice-{key}"
    bob = f"cap031-bob-{key}"
    holdback = f"cap031-holdback-{key}"
    owners = [alice, bob, holdback]
    engine = Embedder("", "nomic-embed-text", cache_dir=str(tmp_path / "models"))

    async def literal(text, *, as_query=False):
        vector = await engine.embed_text(text, as_query=as_query)
        assert vector is not None and len(vector) == 768
        return vec_to_literal(vector)

    pool = await asyncpg.create_pool(guarded_target, min_size=1, max_size=2)
    core = _StorageContext(pool, "hermes_knowledge", "nomic-embed-text", 768, 100)
    legacy = Store(pool, graph_name="hermes_knowledge",
                   embed_model="nomic-embed-text", embed_dim=768,
                   hnsw_ef_search=100)
    spans = {}
    try:
        async with pool.acquire() as conn:
            assert await conn.fetchval(
                "SELECT current_database()") == "hermes_test"

        async def seed(owner, ts, text, write, session):
            span_id = int(await legacy.insert_turn(
                session, owner, "user", text, None, ts=ts))
            if write:
                async with pool.acquire() as conn:
                    async with conn.transaction():
                        await write_quantities_on_conn(
                            conn, span_id, extract_quantities(text))
            return span_id

        alice_spans = []
        for index, (ts, text, write) in enumerate(SEED):
            alice_spans.append(await seed(
                alice, ts, text, write, f"cap031-{key}-{index}"))
        spans[alice] = alice_spans
        # Bob's rows must never leak into Alice's aggregates. Two rows:
        # a multi ("in total") sum resting on one row abstains by design
        # (select_rows), in core and legacy alike.
        spans[bob] = [
            await seed(bob, "2026-01-01T00:01:00+00:00",
                       "I spent $60 on coffee.", True, f"cap031-{key}-bob-0"),
            await seed(bob, "2026-01-01T00:02:00+00:00",
                       "I spent $39 on coffee.", True, f"cap031-{key}-bob-1"),
        ]

        date_span_ids = []
        for index, (ts, text) in enumerate(DATE_TURNS):
            span_id = await seed(
                alice, ts, text, False, f"cap031-{key}-date-{index}")
            async with pool.acquire() as conn:
                await conn.execute(
                    "UPDATE conversations SET embedding = $2::vector "
                    "WHERE id = $1", span_id, await literal(text))
            date_span_ids.append(span_id)

        holdback_text = ("I went to the gardening workshop and planted "
                         "the tomato seedlings today.")
        holdback_span = await seed(
            holdback, "2026-03-04T12:00:00+00:00", holdback_text, False,
            f"cap031-{key}-holdback")
        holdback_literal = await literal(holdback_text)
        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE conversations SET embedding = $2::vector WHERE id = $1",
                holdback_span, holdback_literal)

        async def matched(owner, question):
            actual = await core.aggregate_quantities(
                owner, core_q.classify_aggregate(question))
            expected = await legacy.aggregate_quantities(
                owner, legacy_q.classify_aggregate(question))
            assert dataclasses.asdict(actual) == dataclasses.asdict(expected), \
                question
            return actual

        # Sum-money: two distinct $15 events stay two rows (Bob's $99
        # coffee is invisible to Alice).
        result = await matched(alice, "How much did I spend on coffee in total?")
        assert result.value == Decimal(30) and result.rows == 2
        assert set(result.span_ids) == {alice_spans[0], alice_spans[1]}
        bob_result = await matched(bob, "How much did I spend on coffee in total?")
        assert bob_result.value == Decimal(99) and bob_result.rows == 2
        assert set(bob_result.span_ids) == set(spans[bob])

        # Restatement collapse: recap of the $40 bike lights counts once.
        result = await matched(alice, "How much did I spend on my bike in total?")
        assert result.value == Decimal(160) and result.rows == 2

        # Running total: the latest mention replaces the earlier one.
        result = await matched(
            alice, "How many times have I made a Negroni at home?")
        assert result.value == Decimal(10) and result.rows == 1
        assert result.span_ids == (alice_spans[6],)

        # Count route.
        result = await matched(
            alice, "How many times did I ride Space Mountain?")
        assert result.value == Decimal(3) and result.rows == 1

        # Sum-duration, explicit unit and largest stored unit.
        result = await matched(
            alice, "How many hours did I spend playing Celeste?")
        assert result.value == Decimal("2.5") and result.unit == "hour"
        result = await matched(
            alice, "How long did the jigsaw puzzles take me in total?")
        assert result.unit == "week" and result.rows == 2
        assert abs(result.value - Decimal(17) / Decimal(7)) < Decimal("0.0001")

        # date_diff over quantity spans.
        result = await matched(
            alice,
            "How many days passed between my dentist visit and my eye exam?")
        assert result.value == Decimal(10) and result.unit == "day"
        assert result.span_ids == (alice_spans[12], alice_spans[13])

        # Two named items: full total, and partial-total abstain.
        result = await matched(
            alice,
            "What is the total amount I spent on the rain jacket and "
            "the hiking poles?")
        assert result.value == Decimal(180) and result.rows == 2
        result = await matched(
            alice,
            "What is the total amount I spent on the rain jacket and "
            "the snowshoes?")
        assert result.value is None and result.rows == 0

        # Miss is empty, never zero.
        result = await matched(
            alice, "How much did I spend on unicorns in total?")
        assert result.value is None and result.rows == 0

        # Latest: money supersession, newer-turn count replace,
        # ambiguous later number abstains.
        result = await matched(alice, "What is my budget now?")
        assert result.route == "latest" and result.value == Decimal(500)
        result = await matched(alice, "How many bikes do I currently own?")
        assert result.route == "latest" and result.value == Decimal(4)
        assert result.span_ids == (alice_spans[19],)
        result = await matched(
            alice, "How many followers do I have on Instagram now?")
        assert result.route == "latest"
        assert result.value is None and result.rows == 0

        # date_diff from turns, real vectors; owner-scoped.
        core_query = core_q.classify_aggregate(DATE_QUESTION)
        legacy_query = legacy_q.classify_aggregate(DATE_QUESTION)
        vec_literals = [
            await literal(phrase, as_query=True)
            for phrase in core_query.item_phrases]
        actual = await core.date_diff_from_turns(
            alice, core_query, vec_literals)
        expected = await legacy.date_diff_from_turns(
            alice, legacy_query, vec_literals)
        assert dataclasses.asdict(actual) == dataclasses.asdict(expected)
        assert actual.route == "date_diff"
        assert actual.value == Decimal(6) and actual.unit == "day"
        assert actual.span_ids == (date_span_ids[0], date_span_ids[1])

        actual = await core.date_diff_from_turns(bob, core_query, vec_literals)
        expected = await legacy.date_diff_from_turns(
            bob, legacy_query, vec_literals)
        assert dataclasses.asdict(actual) == dataclasses.asdict(expected)
        assert actual.value is None and actual.rows == 0

        # Both events on one turn: holdback, not a measured gap.
        actual = await core.date_diff_from_turns(
            holdback, core_query, [holdback_literal, holdback_literal])
        expected = await legacy.date_diff_from_turns(
            holdback, legacy_query, [holdback_literal, holdback_literal])
        assert dataclasses.asdict(actual) == dataclasses.asdict(expected)
        assert actual.route == "date_diff"
        assert actual.value is None and actual.rows == 0
    finally:
        async with pool.acquire() as conn:
            await conn.execute(
                "DELETE FROM quantity_span WHERE owner = ANY($1::text[])",
                owners)
            for table in ("claim_evidence", "claims", "entity_alias",
                          "turn_entity", "entity"):
                await conn.execute(
                    f"DELETE FROM {table} WHERE owner = ANY($1::text[])",
                    owners)
            await conn.execute(
                "DELETE FROM conversations "
                "WHERE agent_identity = ANY($1::text[])", owners)
        await pool.close()
