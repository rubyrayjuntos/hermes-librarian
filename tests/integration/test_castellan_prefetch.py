"""CAP-032: matched real-store prefetch assembly flag matrix.

Seed owner-scoped turns/claims/quantities in one disposable migrated
PostgreSQL/pgvector database via the legacy write path (insert_turn,
record_rule_claims, extract_quantities + write_quantities_on_conn; real
local ONNX vectors), then run each flag-matrix case through the
extracted core ``prefetch_core`` on the core storage context and the
unchanged legacy provider ``_aprefetch`` on the legacy Store, sequentially
on one provider instance. Rendered blocks must be byte-identical and
PrefetchResult diagnostics must match the provider attributes. No
simulated store, generated vectors, external endpoint or benchmark.
The flower case exercises flower_window against the AGE label tables;
no NEXT edges are seeded, so it proves parity of the (empty) window,
not of flower traversal. The timeout case uses a real already-expired
deadline, not a simulation. Sync wrapper, decision-log and shadow
scheduling stay host-side; API binding remains #324.
"""
from __future__ import annotations

from urllib.parse import unquote, urlsplit
from uuid import uuid4

import pytest

from castellan._prefetch import _PrefetchSettings, prefetch_core
from castellan.embedding import Embedder, vec_to_literal
from castellan.storage import _StorageContext
from hermes_librarian.config import HermesLibrarianConfig
from hermes_librarian.provider import HermesLibrarianMemoryProvider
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


# (minute, role, session suffix, text, write quantities?)
ALICE_TURNS = [
    (1, "user", "main", "I spent $15 on coffee at the cafe.", True),
    (2, "assistant", "main", "Coffee at the cafe noted for you.", False),
    (3, "user", "main", "I spent $15 on coffee at the cafe again.", True),
    (4, "user", "main", "I left the Zyzzogeton key under the blue pot.", False),
    (5, "user", "main", "I parked the bike near the lake by the pier.", False),
    (6, "user", "main", "I rode Space Mountain three times.", True),
    (7, "user", "main", "On March 1, 2026 I paid $40 for the dentist visit.", True),
    (8, "user", "main", "On March 11, 2026 I paid $90 for the eye exam.", True),
    (9, "user", "main", "My budget is $400.", True),
    (10, "user", "main", "My budget is $500.", True),
    (11, "user", "main", "Acme uses Postgres for the librarian store.", False),
    (12, "user", "main", "Acme works on the Librarian project.", False),
    (13, "user", "main", "Postgres depends on the vector index.", False),
    (14, "user", "ride", "The bike ride around the lake was calm.", False),
    (15, "user", "ride", "I locked the bike by the lake gate.", False),
    (16, "user", "ride", "Parking the bike near the pier is easy.", False),
    (17, "user", "ride", "The lake pier is where I park the bike.", False),
    (18, "user", "food", "I cooked pasta with tomatoes and basil.", False),
    (19, "user", "food", "The bakery sells sourdough on Saturdays.", False),
    (20, "user", "food", "I bought apples and cheese at the market.", False),
]

CLAIMS = [
    (10, {"subject": "Acme", "verb": "uses", "object": "Postgres"}),
    (11, {"subject": "Acme", "verb": "works_on", "object": "Librarian"}),
    (12, {"subject": "Postgres", "verb": "depends_on", "object": "Vector Index"}),
]

# (name, owner key, query, settings overrides)
CASES = [
    ("defaults", "alice", "coffee at the cafe", {}),
    ("lexical-all", "alice", "Zyzzogeton key", {"lexical_arm": True}),
    ("lexical-any-recency", "alice", "Where does the Zyzzogeton sleep?",
     {"lexical_arm": True, "lexical_match": "any", "recency_rrf": True}),
    ("adaptive-gap", "alice", "bike lake pier parking",
     {"adaptive_k": True, "vector_k": 3, "adaptive_k_max": 12}),
    ("adaptive-sessions", "alice", "bike lake pier parking",
     {"adaptive_k": True, "adaptive_k_rule": "sessions",
      "vector_k": 3, "adaptive_k_max": 12}),
    ("hybrid-facts", "alice", "Acme uses Postgres",
     {"retrieval_mode": "hybrid", "min_similarity": 0.0}),
    ("hybrid-excerpts", "alice", "Acme uses Postgres",
     {"retrieval_mode": "hybrid", "hybrid_excerpts": True,
      "min_similarity": 0.0}),
    ("quantity-count", "alice", "How many times did I ride Space Mountain?",
     {"quantity_aggregate": True}),
    ("quantity-date-diff", "alice",
     "How many days passed between my dentist visit and my eye exam?",
     {"quantity_aggregate": True}),
    ("question-routing-lexical", "alice",
     "How many times did I ride Space Mountain?",
     {"question_routing": True}),
    ("latest-supersession", "alice", "What is my budget now?",
     {"question_routing": True, "quantity_aggregate": True}),
    ("neighbor-radius-2", "alice", "coffee at the cafe",
     {"neighbor_radius": 2}),
    ("flower-window", "alice", "coffee at the cafe",
     {"neighbor_radius": 2, "neighbor_source": "flower"}),
    ("tiered-off", "alice", "coffee at the cafe",
     {"tiered_injection": False}),
    ("empty-no-match", "carol", "coffee at the cafe", {}),
    ("owner-isolation", "bob", "Zyzzogeton key", {"lexical_arm": True}),
    ("timeout-expired-deadline", "alice", "coffee at the cafe",
     {"prefetch_timeout_s": 0.000001}),
]


async def test_prefetch_core_matches_legacy_flag_matrix(guarded_target, tmp_path):
    import asyncpg

    key = uuid4().hex[:12]
    owners = {name: f"cap032-{name}-{key}" for name in ("alice", "bob", "carol")}
    engine = Embedder("", "nomic-embed-text", cache_dir=str(tmp_path / "models"))

    async def literal(text, *, as_query=False):
        vector = await engine.embed_text(text, as_query=as_query)
        assert vector is not None and len(vector) == 768
        return vec_to_literal(vector)

    pool = await asyncpg.create_pool(guarded_target, min_size=1, max_size=2)
    core = _StorageContext(pool, "hermes_knowledge", "nomic-embed-text", 768, 100)
    legacy_store = Store(pool, graph_name="hermes_knowledge",
                         embed_model="nomic-embed-text", embed_dim=768,
                         hnsw_ef_search=100)
    provider = HermesLibrarianMemoryProvider.__new__(HermesLibrarianMemoryProvider)
    provider.store = legacy_store
    provider.pool = pool
    provider.embedder = engine
    provider._recent_topics = []
    provider._recent_turns = []
    provider._shadow_hook = None
    provider._shadow_enabled = False
    provider.prefetch_timeouts = 0
    provider.last_prefetch_outcome = ""
    provider.last_lexical_ms = None
    provider.last_route = None
    provider._last_lexical_turn_ids = []
    provider.last_adaptive = None
    provider._last_recall_count = 0
    provider._last_recall_src = []
    try:
        async with pool.acquire() as conn:
            assert await conn.fetchval(
                "SELECT current_database()") == "hermes_test"

        async def seed(owner, minute, role, session, text, write):
            span_id = int(await legacy_store.insert_turn(
                session, owner, role, text, await literal(text),
                {"kind": "interactive"},
                ts=f"2026-01-01T00:{minute:02d}:00+00:00"))
            if write:
                async with pool.acquire() as conn:
                    async with conn.transaction():
                        await write_quantities_on_conn(
                            conn, span_id, extract_quantities(text))
            return span_id

        alice_spans = []
        for minute, role, suffix, text, write in ALICE_TURNS:
            alice_spans.append(await seed(
                owners["alice"], minute, role, f"cap032-{key}-{suffix}",
                text, write))
        for index, claim in CLAIMS:
            recorded = await legacy_store.record_rule_claims(
                alice_spans[index], [claim])
            assert len(recorded) == 1
            fact = f"{claim['subject']} {claim['verb'].replace('_', ' ')} {claim['object']}"
            async with pool.acquire() as conn:
                await conn.execute(
                    "UPDATE claims SET fact_vec = $1::vector "
                    "WHERE owner = $2 AND claim_id = $3",
                    await literal(fact), owners["alice"], int(recorded[0]))
        await seed(owners["bob"], 1, "user", f"cap032-{key}-bob",
                   "Bob also mentions a Zyzzogeton spare key.", False)
        await seed(owners["bob"], 2, "user", f"cap032-{key}-bob",
                   "I spent $60 on coffee.", True)
        await seed(owners["bob"], 3, "user", f"cap032-{key}-bob",
                   "I spent $39 on coffee.", True)

        blocks = {}
        for name, owner_key, query, overrides in CASES:
            owner = owners[owner_key]
            cfg = {"prefetch_timeout_s": 10.0, **overrides}
            provider.config = HermesLibrarianConfig(**cfg)
            provider._agent_identity = owner
            timeouts_before = provider.prefetch_timeouts
            recall_count_before = provider._last_recall_count
            expected = await provider._aprefetch(query)
            result = await prefetch_core(
                core, engine, owner, query, _PrefetchSettings(**cfg),
                prefetch_timeouts=timeouts_before)
            assert result.block == expected, name
            assert result.outcome == provider.last_prefetch_outcome, name
            assert result.last_route == provider.last_route, name
            assert result.last_adaptive == provider.last_adaptive, name
            assert list(result.lexical_turn_ids) == \
                provider._last_lexical_turn_ids, name
            if name == "timeout-expired-deadline":
                # Legacy entry reset clears _last_recall_src but not
                # _last_recall_count (provider.py _aprefetch entry), so an
                # early timeout leaves the previous count stale on the
                # provider; the decision log masks it (spans=0 when an
                # outcome is set). Core diagnostics report the true 0.
                assert result.recall_count == 0, name
                assert provider._last_recall_count == recall_count_before, name
            else:
                assert result.recall_count == provider._last_recall_count, name
            assert list(result.recall_src) == provider._last_recall_src, name
            assert len(result.selected_refs) == result.recall_count, name
            assert len(result.shadow_ids) == result.recall_count or \
                name == "timeout-expired-deadline", name
            assert result.prefetch_timeouts == provider.prefetch_timeouts, name
            assert (result.last_lexical_ms is None) == \
                (provider.last_lexical_ms is None), name
            blocks[name] = result.block

        # Spot-check the matrix actually exercised the intended paths,
        # not just identical empty blocks.
        assert "coffee" in blocks["defaults"].lower()
        assert "blue pot" in blocks["lexical-all"]
        assert blocks["adaptive-gap"] and blocks["adaptive-sessions"]
        assert "Postgres" in blocks["hybrid-facts"]
        assert "3" in blocks["quantity-count"]
        assert "10" in blocks["quantity-date-diff"]
        assert "$500" in blocks["latest-supersession"]
        assert "$400" in blocks["latest-supersession"]
        assert blocks["empty-no-match"] == ""
        assert "blue pot" not in blocks["owner-isolation"]
        assert "spare key" in blocks["owner-isolation"]
        assert blocks["timeout-expired-deadline"] == ""
    finally:
        owner_list = list(owners.values())
        async with pool.acquire() as conn:
            await conn.execute(
                "DELETE FROM quantity_span WHERE owner = ANY($1::text[])",
                owner_list)
            for table in ("claim_evidence", "claims", "entity_alias",
                          "turn_entity", "entity"):
                await conn.execute(
                    f"DELETE FROM {table} WHERE owner = ANY($1::text[])",
                    owner_list)
            await conn.execute(
                "DELETE FROM conversations "
                "WHERE agent_identity = ANY($1::text[])", owner_list)
        await pool.close()
