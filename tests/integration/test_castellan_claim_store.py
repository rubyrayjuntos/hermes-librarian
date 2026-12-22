"""CAP-028/CAP-029 Part 1 (B-22): matched real-store claim read paths.

Seed identical owner-scoped claims/entities/spans (real local ONNX vectors)
in one disposable migrated PostgreSQL/pgvector database via the legacy
write path, then run identical claim reads through the extracted core
store and the unchanged legacy Store. Exact row equality, owner isolation,
grounded/valid_to filtering, exact/trigram/name-vector entity linking and
empty-input behavior are asserted on the same rows. No simulated store,
generated vectors, external endpoint or benchmark. retrieve_hybrid
orchestration, config and API binding remain legacy (Part 2 / #324).
"""
from __future__ import annotations

from urllib.parse import unquote, urlsplit
from uuid import uuid4

import pytest

from castellan.embedding import Embedder, vec_to_literal
from castellan.storage import _StorageContext
from hermes_librarian.store import Store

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


CLAIMS = [
    {"subject": "Acme", "verb": "uses", "object": "Postgres"},
    {"subject": "Postgres", "verb": "depends_on", "object": "Vector Index"},
    {"subject": "Acme", "verb": "works_on", "object": "Librarian"},
    {"subject": "Acme", "verb": "uses", "object": "Redis"},      # closed below
    {"subject": "Acme", "verb": "likes", "object": "MongoDB"},   # unconfirmed below
]


async def test_claim_reads_match_legacy_on_real_rows(guarded_target, tmp_path):
    import asyncpg

    key = uuid4().hex[:12]
    owners = (f"cap028-core-{key}", f"cap028-legacy-{key}")
    session = f"cap028-{key}"
    engine = Embedder("", "nomic-embed-text", cache_dir=str(tmp_path / "models"))

    async def literal(text, *, as_query=False):
        vector = await engine.embed_text(text, as_query=as_query)
        assert vector is not None and len(vector) == 768
        return vec_to_literal(vector)

    fact_literals = [
        await literal(f"{c['subject']} {c['verb'].replace('_', ' ')} {c['object']}")
        for c in CLAIMS
    ]
    query_literal = await literal("Acme uses Postgres", as_query=True)
    name_literals = {
        name: await literal(name)
        for name in ("Acme", "Postgres", "Vector Index", "Librarian", "Redis", "MongoDB")
    }

    pool = await asyncpg.create_pool(guarded_target, min_size=1, max_size=2)
    core = _StorageContext(pool, "hermes_knowledge", "nomic-embed-text", 768, 100)
    legacy = Store(pool, graph_name="hermes_knowledge", embed_model="nomic-embed-text",
                   embed_dim=768, hnsw_ef_search=100)
    seeded = {}
    try:
        async with pool.acquire() as conn:
            assert await conn.fetchval("SELECT current_database()") == "hermes_test"
        for owner in owners:
            span_ids = []
            for index, claim in enumerate(CLAIMS):
                span_id = await legacy.insert_turn(
                    session, owner, "user",
                    f"{claim['subject']} {claim['verb']} {claim['object']}",
                    None, {"kind": "interactive"})
                span_ids.append(int(span_id))
                assert index == len(span_ids) - 1
            claim_ids = []
            for span_id, claim in zip(span_ids, CLAIMS, strict=True):
                recorded = await legacy.record_rule_claims(span_id, [claim])
                assert len(recorded) == 1
                claim_ids.append(int(recorded[0]))
            async with pool.acquire() as conn:
                for claim_id, fact_literal in zip(claim_ids, fact_literals, strict=True):
                    await conn.execute(
                        "UPDATE claims SET fact_vec = $1::vector "
                        "WHERE owner = $2 AND claim_id = $3",
                        fact_literal, owner, claim_id)
                await conn.execute(
                    "UPDATE claims SET valid_to = now() WHERE owner = $1 AND claim_id = $2",
                    owner, claim_ids[3])
                await conn.execute(
                    "UPDATE claims SET status = 'unconfirmed' "
                    "WHERE owner = $1 AND claim_id = $2",
                    owner, claim_ids[4])
                for name, name_literal in name_literals.items():
                    await conn.execute(
                        "UPDATE entity SET name_vec = $1::vector "
                        "WHERE owner = $2 AND name = $3",
                        name_literal, owner, name)
                acme_id = await conn.fetchval(
                    "SELECT id FROM entity WHERE owner = $1 AND name = 'Acme'", owner)
                postgres_id = await conn.fetchval(
                    "SELECT id FROM entity WHERE owner = $1 AND name = 'Postgres'",
                    owner)
                await conn.execute(
                    "INSERT INTO entity_alias (owner, surface_norm, entity_id, source) "
                    "VALUES ($1, 'acme corp', $2, 'manual') "
                    "ON CONFLICT (owner, surface_norm, entity_id) DO NOTHING",
                    owner, acme_id)
            seeded[owner] = {
                "spans": span_ids, "claims": claim_ids, "acme": int(acme_id),
                "postgres": int(postgres_id),
                "live": claim_ids[:3], "closed": claim_ids[3],
                "unconfirmed": claim_ids[4],
            }

        async def matched(method, *args, **kwargs):
            actual = await getattr(core, method)(*args, **kwargs)
            expected = await getattr(legacy, method)(*args, **kwargs)
            assert actual == expected, method
            return actual

        for owner, other in (owners, owners[::-1]):
            mine, foreign = seeded[owner], seeded[other]

            ann = await matched("claim_vector_search", owner, query_literal, 24)
            assert {int(r["claim_id"]) for r in ann} == set(mine["live"])
            assert not {int(r["claim_id"]) for r in ann} & set(foreign["claims"])
            sims = [float(r["similarity"]) for r in ann]
            assert sims == sorted(sims, reverse=True)
            assert await matched("claim_vector_search", owner, query_literal, 0) == []
            assert await matched("claim_vector_search", owner, query_literal, -1) == []

            exact = await matched("link_entities", owner, ["acme"], query_literal)
            assert exact and int(exact[0]["entity_id"]) == mine["acme"]
            assert int(exact[0]["exact"]) == 2
            alias = await matched("link_entities", owner, ["acme corp"], None)
            assert [int(r["entity_id"]) for r in alias] == [mine["acme"]]
            # pg_trgm similarity('postgres', 'postgress') ~= 0.73, above the
            # 0.6 threshold; 'acmee' vs 'acme' is ~= 0.57, below it.
            trigram = await matched("link_entities", owner, ["postgress"], None)
            assert mine["postgres"] in {int(r["entity_id"]) for r in trigram}
            assert all(float(r["trigram"]) >= 0.6 or int(r["exact"]) == 2
                       for r in trigram)
            assert await matched("link_entities", owner, ["acmee"], None) == []
            # Name-vector arm (similarity >= 0.8): the entity's own name
            # vector is an exact match; a sentence query vector is not
            # assumed to clear 0.8 against any single name.
            name_only = await matched(
                "link_entities", owner, [], name_literals["Acme"])
            assert mine["acme"] in {int(r["entity_id"]) for r in name_only}
            assert all(float(r["name_similarity"]) >= 0.8 for r in name_only)
            await matched("link_entities", owner, [], query_literal)
            assert await matched("link_entities", owner, [], None) == []
            assert await matched(
                "link_entities", owner, ["zzzznope"], None) == []

            turns = await matched("turn_entities", owner, mine["spans"])
            assert {int(r["span_id"]) for r in turns} <= set(mine["spans"])
            assert mine["acme"] in {int(r["entity_id"]) for r in turns}
            assert await matched("turn_entities", owner, []) == []
            assert await matched("turn_entities", owner, foreign["spans"]) == []

            for_turns = await matched("claims_for_turns", owner, mine["spans"])
            assert {int(c) for c in for_turns} == set(mine["live"])
            assert await matched("claims_for_turns", owner, []) == []
            assert await matched("claims_for_turns", owner, foreign["spans"]) == []

            edges = await matched(
                "claim_edges", owner, [mine["acme"]], query_literal, per_node=8)
            assert {int(r["claim_id"]) for r in edges} <= set(mine["live"])
            assert edges
            assert await matched(
                "claim_edges", owner, [mine["acme"]], query_literal, per_node=0) == []
            assert await matched("claim_edges", owner, [], query_literal) == []
            assert await matched(
                "claim_edges", owner, [foreign["acme"]], query_literal) == []

            by_ids = await matched(
                "claims_by_ids", owner,
                mine["claims"] + foreign["claims"])
            assert {int(r["claim_id"]) for r in by_ids} == set(mine["live"])
            assert all(r["status"] == "grounded" for r in by_ids)
            assert await matched("claims_by_ids", owner, []) == []
            assert await matched(
                "claims_by_ids", owner, foreign["claims"]) == []
    finally:
        async with pool.acquire() as conn:
            for table in ("claim_evidence", "claims", "entity_alias",
                          "turn_entity", "entity"):
                await conn.execute(
                    f"DELETE FROM {table} WHERE owner = ANY($1::text[])",
                    list(owners))
            await conn.execute(
                "DELETE FROM conversations WHERE agent_identity = ANY($1::text[])",
                list(owners))
        await pool.close()
