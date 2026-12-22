"""PR 2 (#324/#323/#325): public API prefetch binding + embed-on-remember.

Seed owner-scoped turns/claims/quantities in one disposable migrated
PostgreSQL/pgvector database via the legacy write path (real local ONNX
vectors, CAP-032 seeding patterns), then compare the public
``castellan.prefetch`` rendered evidence byte-for-byte against the
unchanged legacy provider ``_aprefetch`` across a bounded flag subset
(defaults, lexical, hybrid, quantity). Also: remember-then-vector-visible,
embed-failure commit honesty via a real closed-port remote embedder, and
real-store authority negatives (cross-owner prefetch/status/get/flush,
missing prefetch grant, revocation between open and prefetch). No
simulated store, generated vectors, or benchmark. Receipt table remains
deferred (#333, D5); flush stays unsettled.
"""
from __future__ import annotations

from urllib.parse import unquote, urlsplit
from uuid import uuid4

import pytest

from castellan import (
    AccessDenied,
    AccessRevoked,
    AuthorityPolicy,
    CastellanConfig,
    flush,
    get,
    open_castellan,
    prefetch,
    remember,
    status,
)
from castellan._prefetch import _PrefetchSettings
from castellan.embedding import Embedder, vec_to_literal
from castellan.storage import _StorageContext
from hermes_librarian.config import HermesLibrarianConfig
from hermes_librarian.provider import HermesLibrarianMemoryProvider
from hermes_librarian.quantities import extract_quantities
from hermes_librarian.store import Store
from hermes_librarian.store_quantities import write_quantities_on_conn

pytestmark = pytest.mark.integration

ACTIONS = ("open", "remember", "status", "recall", "get", "flush", "prefetch")

ALICE_TURNS = [
    (1, "user", "I spent $15 on coffee at the cafe.", True),
    (2, "assistant", "Coffee at the cafe noted for you.", False),
    (3, "user", "I spent $15 on coffee at the cafe again.", True),
    (4, "user", "I left the Zyzzogeton key under the blue pot.", False),
    (5, "user", "I rode Space Mountain three times.", True),
    (6, "user", "Acme uses Postgres for the librarian store.", False),
    (7, "user", "Acme works on the Librarian project.", False),
    (8, "user", "Postgres depends on the vector index.", False),
]

CLAIMS = [
    (5, {"subject": "Acme", "verb": "uses", "object": "Postgres"}),
    (6, {"subject": "Acme", "verb": "works_on", "object": "Librarian"}),
    (7, {"subject": "Postgres", "verb": "depends_on", "object": "Vector Index"}),
]

# (name, query, settings overrides) -- bounded subset of the CAP-032 matrix.
CASES = [
    ("defaults", "coffee at the cafe", {}),
    ("lexical", "Zyzzogeton key", {"lexical_arm": True}),
    ("hybrid", "Acme uses Postgres",
     {"retrieval_mode": "hybrid", "min_similarity": 0.0}),
    ("quantity", "How many times did I ride Space Mountain?",
     {"quantity_aggregate": True}),
]


@pytest.fixture
def guarded_config(request, hermes_test_dsn):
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
    return hermes_test_dsn, parts


def _config(parts, tmp_path, **overrides):
    return CastellanConfig.from_environment(
        {"CASTELLAN_PG_PASSWORD": unquote(parts.password)},
        host=parts.hostname, port=parts.port or 5432,
        user=unquote(parts.username), database="hermes_test",
        application_name=f"castellan-api-prefetch-{uuid4().hex[:8]}",
        embed_cache_dir=str(tmp_path / "models"),
        open_timeout_s=15, close_timeout_s=10, **overrides)


def _policy(owner, actions=ACTIONS):
    policy = AuthorityPolicy()
    caller = policy.issue_subject("api-prefetch-client")
    grant = policy.grant(caller, owner=owner, scope="notes", actions=actions)
    return policy, caller, grant


def _open(config, policy, caller, owner, settings=None):
    return open_castellan(
        config=config, policy=policy, caller=caller, version="0.1",
        principal="python", owner=owner, scope="notes",
        prefetch_settings=settings)


async def test_api_prefetch_matches_legacy_and_authority_negatives(
        guarded_config, tmp_path):
    import asyncpg

    dsn, parts = guarded_config
    config = _config(parts, tmp_path)
    key = uuid4().hex[:12]
    alice = f"pr2-alice-{key}"
    bob = f"pr2-bob-{key}"
    engine = Embedder("", "nomic-embed-text", cache_dir=str(tmp_path / "models"))

    async def literal(text, *, as_query=False):
        vector = await engine.embed_text(text, as_query=as_query)
        assert vector is not None and len(vector) == 768
        return vec_to_literal(vector)

    pool = await asyncpg.create_pool(dsn, min_size=1, max_size=2)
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
        async def seed(owner, minute, role, text, write):
            span_id = int(await legacy_store.insert_turn(
                f"pr2-{key}", owner, role, text, await literal(text),
                {"kind": "interactive"},
                ts=f"2026-01-01T00:{minute:02d}:00+00:00"))
            if write:
                async with pool.acquire() as conn:
                    async with conn.transaction():
                        await write_quantities_on_conn(
                            conn, span_id, extract_quantities(text))
            return span_id

        alice_spans = []
        for minute, role, text, write in ALICE_TURNS:
            alice_spans.append(await seed(alice, minute, role, text, write))
        for index, claim in CLAIMS:
            recorded = await legacy_store.record_rule_claims(
                alice_spans[index], [claim])
            assert len(recorded) == 1
            fact = f"{claim['subject']} {claim['verb'].replace('_', ' ')} {claim['object']}"
            async with pool.acquire() as conn:
                await conn.execute(
                    "UPDATE claims SET fact_vec = $1::vector "
                    "WHERE owner = $2 AND claim_id = $3",
                    await literal(fact), alice, int(recorded[0]))
        await seed(bob, 1, "user", "Bob also mentions a Zyzzogeton spare key.", False)

        # Bounded flag subset: public API vs legacy, byte-for-byte.
        blocks = {}
        for name, query, overrides in CASES:
            cfg = {"prefetch_timeout_s": 10.0, **overrides}
            provider.config = HermesLibrarianConfig(**cfg)
            provider._agent_identity = alice
            expected = await provider._aprefetch(query)
            policy, caller, _grant = _policy(alice)
            async with _open(config, policy, caller, alice,
                             _PrefetchSettings(**cfg)) as handle:
                result = await prefetch(handle, caller, query=query)
            assert result.rendered_evidence == expected, name
            assert result.status == provider.last_prefetch_outcome, name
            assert result.route == provider.last_route, name
            assert result.recall_count == provider._last_recall_count, name
            blocks[name] = result.rendered_evidence
        assert "coffee" in blocks["defaults"].lower()
        assert "blue pot" in blocks["lexical"]
        assert "Postgres" in blocks["hybrid"]
        assert "3" in blocks["quantity"]

        # Remember embeds synchronously and is vector-visible.
        policy, caller, _grant = _policy(alice)
        async with _open(config, policy, caller, alice) as handle:
            written = await remember(
                handle, caller, key="pr2-remember", source="turn-1",
                origin="user", text="The Quorilith ledger lives in the attic.",
                at="2026-12-22T12:00:00Z")
            assert written.status == "durable"
            resolved = await status(handle, caller, receipt=written.receipt)
            assert resolved.status == "ok" and resolved.retrieval == "indexed"
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT embedding IS NOT NULL AS has_embedding, embed_model, "
                "embed_dim FROM memory_entries WHERE agent_identity = $1 "
                "AND metadata->'castellan'->>'key' = 'pr2-remember'", alice)
        assert row["has_embedding"] is True
        assert row["embed_model"] == "nomic-embed-text" and row["embed_dim"] == 768
        core = _StorageContext(pool, "hermes_knowledge", "nomic-embed-text", 768, 100)
        hits = await core.vector_search(
            await literal("Quorilith ledger attic", as_query=True), 5,
            agent_identity=alice)
        assert any("Quorilith" in (h["content"] or "") for h in hits)

        # Embed failure (real closed-port remote) still commits, honestly.
        failing = _config(parts, tmp_path, embed_url="http://127.0.0.1:9/v1")
        policy, caller, _grant = _policy(alice)
        async with _open(failing, policy, caller, alice) as handle:
            written2 = await remember(
                handle, caller, key="pr2-remember-unindexed", source="turn-2",
                origin="user", text="The Bramblewick map is under the stairs.",
                at="2026-12-22T12:05:00Z")
            assert written2.status == "durable"
            resolved2 = await status(handle, caller, receipt=written2.receipt)
            assert resolved2.status == "ok" and resolved2.retrieval == "available"

        # Authority negatives on the real store.
        policy, bob_caller, _grant = _policy(bob)
        async with _open(config, policy, bob_caller, bob,
                         _PrefetchSettings(lexical_arm=True,
                                           prefetch_timeout_s=10.0)) as bob_handle:
            bob_result = await prefetch(bob_handle, bob_caller, query="Zyzzogeton key")
            assert "blue pot" not in bob_result.rendered_evidence
            assert "spare key" in bob_result.rendered_evidence
            # Alice's receipt/ref are foreign: identical not_found.
            assert (await status(bob_handle, bob_caller,
                                 receipt=written.receipt)).status == "not_found"
            assert (await get(bob_handle, bob_caller,
                              ref=written.ref)).status == "not_found"
            flushed = await flush(bob_handle, bob_caller, timeout_ms=1000)
            assert flushed.status == "unsettled"  # no audit capture yet

        # Missing prefetch grant denies; revocation denies the next call.
        policy, caller, _grant = _policy(
            alice, actions=tuple(a for a in ACTIONS if a != "prefetch"))
        async with _open(config, policy, caller, alice) as handle:
            with pytest.raises(AccessDenied):
                await prefetch(handle, caller, query="coffee at the cafe")

        policy, caller, grant = _policy(alice)
        async with _open(config, policy, caller, alice) as handle:
            policy.revoke(grant)
            with pytest.raises(AccessRevoked):
                await prefetch(handle, caller, query="coffee at the cafe")
    finally:
        owners = [alice, bob]
        async with pool.acquire() as conn:
            await conn.execute(
                "DELETE FROM quantity_span WHERE owner = ANY($1::text[])", owners)
            for table in ("claim_evidence", "claims", "entity_alias",
                          "turn_entity", "entity"):
                await conn.execute(
                    f"DELETE FROM {table} WHERE owner = ANY($1::text[])", owners)
            await conn.execute(
                "DELETE FROM conversations WHERE agent_identity = ANY($1::text[])",
                owners)
            await conn.execute(
                "DELETE FROM memory_entries WHERE agent_identity = ANY($1::text[])",
                owners)
        await pool.close()
