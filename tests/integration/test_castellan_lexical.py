"""CAP-027/B-21 + CAP-030/B-23: matched real-store lexical retrieval.

Seed real rows (real local ONNX vectors where an embedding is present) in one
disposable migrated PostgreSQL/pgvector database, then run the identical
lexical queries through the extracted core store and the unchanged legacy
Store. Exact row equality, owner scoping, all/any match, candidate
exclusions and NULL-embedding similarity are asserted on the same rows.
No simulated store, generated vectors, external endpoint or benchmark.
Prefetch orchestration and config binding remain legacy (#324).
"""
from __future__ import annotations

from urllib.parse import unquote, urlsplit
from uuid import uuid4

import pytest

from castellan import _adaptive as core_adaptive
from castellan import _lexical as core_lexical
from castellan.embedding import Embedder, vec_to_literal
from castellan.storage import _StorageContext
from hermes_librarian import adaptive as legacy_adaptive
from hermes_librarian import lexical as legacy_lexical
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


async def test_lexical_search_matches_legacy_on_real_rows(guarded_target, tmp_path):
    import asyncpg

    key = uuid4().hex[:12]
    token = f"zyzzogeton{key}"
    owners = (f"cap027-core-{key}", f"cap027-legacy-{key}")
    session = f"cap027-{key}"
    engine = Embedder("", "nomic-embed-text", cache_dir=str(tmp_path / "models"))
    embedded_text = f"The {token} weevil lives in the garden"
    vector = await engine.embed_text(embedded_text)
    assert vector is not None and len(vector) == 768
    vec_literal = vec_to_literal(vector)
    query_vector = await engine.embed_text(token, as_query=True)
    assert query_vector is not None and len(query_vector) == 768
    q = vec_to_literal(query_vector)

    pool = await asyncpg.create_pool(guarded_target, min_size=1, max_size=2)
    core = _StorageContext(pool, "hermes_knowledge", "nomic-embed-text", 768, 100)
    legacy = Store(pool, graph_name="hermes_knowledge", embed_model="nomic-embed-text",
                   embed_dim=768, hnsw_ef_search=100)
    seeded, excluded = {}, {}
    try:
        async with pool.acquire() as conn:
            assert await conn.fetchval("SELECT current_database()") == "hermes_test"
        for store, owner in zip((core, legacy), owners, strict=True):
            seeded[owner] = {
                str(await store.insert_turn(
                    session, owner, "user", embedded_text, vec_literal,
                    {"kind": "interactive"})),
                str(await store.insert_turn(
                    session, owner, "assistant",
                    f"{token} {token} {token} repeated ranking anchor", None,
                    {"kind": "interactive"})),
                str(await store.insert_turn(
                    session, owner, "user",
                    f"A {token} note without any embedding at all", None,
                    {"kind": "interactive"})),
            }
            excluded[owner] = {
                str(await store.insert_turn(
                    f"bench-{session}", owner, "user",
                    f"{token} bench session row", None, {"kind": "interactive"})),
                str(await store.insert_turn(
                    f"verify-c5-{session}", owner, "user",
                    f"{token} verification session row", None, {"kind": "interactive"})),
                str(await store.insert_turn(
                    session, owner, "assistant",
                    f"{token} noninteractive kind row", None,
                    {"kind": "noninteractive"})),
            }

        async def matched(*args, **kwargs):
            actual = await core.lexical_search(*args, **kwargs)
            expected = await legacy.lexical_search(*args, **kwargs)
            assert actual == expected
            return actual

        for owner, other in (owners, owners[::-1]):
            rows = await matched(token, 10, agent_identity=owner)
            assert {r["id"] for r in rows} == seeded[owner]
            assert not {r["id"] for r in rows} & excluded[owner]
            assert not {r["id"] for r in rows} & seeded[other]
            assert all(r["src"] == "conversation" and r["embedding"] is None
                       and r["similarity"] is None for r in rows)
            ranks = [r["lexical_rank"] for r in rows]
            assert ranks == sorted(ranks, reverse=True)
            assert all(isinstance(rank, float) and rank > 0 for rank in ranks)

            # all: every lexeme must match; any: one is enough; unknown
            # modes fall back to 'all' exactly as legacy does.
            assert await matched(f"{token} nonexistentlexeme{key}", 10,
                                 agent_identity=owner, match="all") == []
            any_rows = await matched(f"{token} nonexistentlexeme{key}", 10,
                                     agent_identity=owner, match="any")
            assert {r["id"] for r in any_rows} == seeded[owner]
            assert await matched(token, 10, agent_identity=owner,
                                 match="bogus") == rows

            # Query vector: similarity is the real cosine where an embedding
            # exists and stays NULL on the unembedded rows.
            scored = await matched(token, 10, agent_identity=owner, vec_literal=q)
            by_content = {r["content"]: r for r in scored}
            assert isinstance(by_content[embedded_text]["similarity"], float)
            assert by_content[f"A {token} note without any embedding at all"][
                "similarity"] is None

            # Limit and degenerate inputs preserve legacy behavior.
            assert len(await matched(token, 1, agent_identity=owner)) == 1
            assert await matched("", 10, agent_identity=owner) == []
            assert await matched("   ", 10, agent_identity=owner) == []
            assert await matched(token, 0, agent_identity=owner) == []
            assert await matched(token, -1, agent_identity=owner) == []

            # Extracted fusion/adaptive deps over these real rows match legacy.
            vector_rows = await core.vector_search(q, 10, agent_identity=owner)
            for recency in (False, True):
                assert core_lexical.fuse_seeds(
                    vector_rows, rows, recency=recency) == legacy_lexical.fuse_seeds(
                    vector_rows, rows, recency=recency)
            sims = [float(r["similarity"] or 0.0) for r in vector_rows]
            sessions = [r.get("session_id") for r in vector_rows]
            for k in (1, 2, 8):
                assert core_adaptive.gap_depth(sims, k=k, k_max=48) == \
                    legacy_adaptive.gap_depth(sims, k=k, k_max=48)
                assert core_adaptive.sessions_depth(sessions, k=k, k_max=48) == \
                    legacy_adaptive.sessions_depth(sessions, k=k, k_max=48)

        # Existing unscoped operator view is preserved at the private store
        # boundary only; exclusions still apply.
        operator_rows = await matched(token, 100)
        operator_ids = {r["id"] for r in operator_rows}
        assert seeded[owners[0]] | seeded[owners[1]] <= operator_ids
        assert not operator_ids & (excluded[owners[0]] | excluded[owners[1]])
    finally:
        async with pool.acquire() as conn:
            await conn.execute(
                "DELETE FROM conversations WHERE agent_identity=ANY($1::text[])",
                list(owners))
        await pool.close()
