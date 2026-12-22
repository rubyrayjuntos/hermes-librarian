"""CAP-028/CAP-029 Part 2 (B-22): matched real-store hybrid retrieval.

Seed identical owner-scoped claims/entities/spans (real local ONNX vectors)
in one disposable migrated PostgreSQL/pgvector database via the legacy
write path, then run identical retrieve_hybrid calls through the extracted
core orchestration on the core storage context and the unchanged legacy
orchestration on the legacy Store. Facts/ids must match exactly (latency
timings excluded); owner isolation, closed/unconfirmed exclusion, lexical
fourth-list, limit and no-match behavior are asserted on the same rows.
No simulated store, generated vectors, external endpoint or benchmark.
Config/API binding and prefetch wiring remain legacy (#324).
"""
from __future__ import annotations

from urllib.parse import unquote, urlsplit
from uuid import uuid4

import pytest

from castellan._retrieve_hybrid import retrieve_hybrid as core_retrieve_hybrid
from castellan.embedding import Embedder, vec_to_literal
from castellan.storage import _StorageContext
from hermes_librarian.retrieve_hybrid import retrieve_hybrid as legacy_retrieve_hybrid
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


async def test_retrieve_hybrid_matches_legacy_on_real_rows(guarded_target, tmp_path):
    import asyncpg

    key = uuid4().hex[:12]
    owners = (f"cap028rh-core-{key}", f"cap028rh-legacy-{key}")
    session = f"cap028rh-{key}"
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
            for claim in CLAIMS:
                span_id = await legacy.insert_turn(
                    session, owner, "user",
                    f"{claim['subject']} {claim['verb']} {claim['object']}",
                    None, {"kind": "interactive"})
                span_ids.append(int(span_id))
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
            seeded[owner] = {
                "spans": span_ids, "claims": claim_ids,
                "live": claim_ids[:3], "closed": claim_ids[3],
                "unconfirmed": claim_ids[4],
            }

        async def matched(owner, query, seeds, **kwargs):
            actual = await core_retrieve_hybrid(
                core, owner, query, query_literal, seeds, **kwargs)
            expected = await legacy_retrieve_hybrid(
                legacy, owner, query, query_literal, seeds, **kwargs)
            assert set(actual["latency_ms"]) == {"claim_link", "walk", "total"}
            assert {k: v for k, v in actual.items() if k != "latency_ms"} == \
                {k: v for k, v in expected.items() if k != "latency_ms"}
            return actual

        for owner, other in (owners, owners[::-1]):
            mine, foreign = seeded[owner], seeded[other]
            seeds = [{"id": f"conv_{mine['spans'][0]}", "src": "conversation"},
                     {"id": "mem_999", "src": "memory"}]

            result = await matched(owner, "What does Acme use?", seeds)
            assert result["ids"], "hybrid retrieval returned no facts"
            assert {int(i) for i in result["ids"]} <= set(mine["live"])
            assert not {int(i) for i in result["ids"]} & set(foreign["claims"])
            assert mine["closed"] not in {int(i) for i in result["ids"]}
            assert mine["unconfirmed"] not in {int(i) for i in result["ids"]}
            for fact in result["facts"]:
                assert fact["status"] == "grounded"
                assert fact["fact_text"]
                assert {int(t["span_id"]) for t in fact["supporting_turns"]} \
                    <= set(mine["spans"])

            # Lexical turn ids add the fourth RRF list; empty keeps three.
            await matched(owner, "What does Acme use?", seeds,
                          lexical_turn_ids=[mine["spans"][1]])
            await matched(owner, "What does Acme use?", seeds,
                          lexical_turn_ids=[])

            # No seeds / no entity match still matches legacy exactly
            # (claim ANN arm alone), as do limit bounds.
            await matched(owner, "zzzznope quux", [])
            one = await matched(owner, "What does Acme use?", seeds, limit=1)
            assert len(one["ids"]) <= 1
            zero = await matched(owner, "What does Acme use?", seeds, limit=0)
            assert zero["ids"] == [] and zero["facts"] == []

            # Foreign spans as seeds/lexical ids leak nothing across owners.
            foreign_seeds = [{"id": f"conv_{foreign['spans'][0]}",
                              "src": "conversation"}]
            crossed = await matched(owner, "What does Acme use?", foreign_seeds,
                                    lexical_turn_ids=foreign["spans"])
            assert not {int(i) for i in crossed["ids"]} & set(foreign["claims"])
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
