"""CAP-009/B-07/08/19: matched real-store persistence and ANN.

Use real ONNX vectors from public README text and one disposable migrated
PostgreSQL/pgvector database. Both stores receive identical content/vectors,
under separate owners. Query the same stored rows through both implementations.
No simulated store, generated vectors, external model endpoint or benchmark.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from urllib.parse import unquote, urlsplit
from uuid import uuid4

import pytest

from castellan.embedding import Embedder, vec_to_literal
from castellan.storage import _StorageContext
from hermes_librarian.store import Store

pytestmark = pytest.mark.integration
README = Path(__file__).resolve().parents[2] / "README.md"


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


async def test_model_stamped_storage_and_ann_match_legacy(guarded_target, tmp_path):
    import asyncpg

    readme = README.read_bytes()
    lines = readme.decode().splitlines()
    turn, mem, doc, unstamped, excluded, short = [
        next(line for line in lines if line.startswith(prefix))
        for prefix in (
            "You need Python 3.11+",
            "| Embeddings |",
            "Answering is vector retrieval.",
            "The old command names",
            "| Recall-first packing |",
            "| Retrieval that answers |",
        )
    ]
    assert len(turn) >= 80 and len(short) < 80
    engine = Embedder("", "nomic-embed-text", cache_dir=str(tmp_path / "models"))
    texts = [turn, mem, doc, unstamped, excluded, short]
    vectors = await engine.embed_texts(texts)
    assert all(v is not None and len(v) == 768 for v in vectors)
    literals = dict(zip(texts, (vec_to_literal(v) for v in vectors), strict=True))
    blank_vector = await engine.embed_text("")
    assert blank_vector is None
    query = await engine.embed_text(mem, as_query=True)
    assert query is not None and len(query) == 768
    q = vec_to_literal(query)
    wrong_dim = vec_to_literal(vectors[0][:-1])

    pool = await asyncpg.create_pool(guarded_target, min_size=1, max_size=2)
    key = uuid4().hex
    owners = (f"cap009-core-{key}", f"cap009-legacy-{key}")
    session = f"cap009-{key}"
    doc_id = f"cap009-doc-{key}"
    core = _StorageContext(pool, "hermes_knowledge", "nomic-embed-text", 768, 100)
    legacy = Store(pool, graph_name="hermes_knowledge", embed_model="nomic-embed-text",
                   embed_dim=768, hnsw_ef_search=100)
    digest = hashlib.sha256(readme).hexdigest()
    provenance = {"source": "README.md", "sha256": digest}
    expected_turns, expected_mem, excluded_turns, expected_legacy = {}, {}, {}, {}
    expected_short, excluded_mem = {}, {}
    try:
        async with pool.acquire() as conn:
            assert await conn.fetchval("SELECT current_database()") == "hermes_test"
            # Existing shared document table, actual public file content and vector;
            # seeding this arm is not a claim of document indexing parity.
            await conn.execute(
                """
                INSERT INTO doc_chunks
                    (id, doc_hash, source, file_path, ordinal, content,
                     embedding, metadata, embed_model, embed_dim)
                VALUES ($1,$2,$3,$4,0,$5,$6::vector,$7::jsonb,$8,$9)
                """, doc_id, digest, f"cap009-{key}", "README.md", doc,
                literals[doc], json.dumps(provenance), "nomic-embed-text", 768,
            )
        for store, owner in zip((core, legacy), owners, strict=True):
            # Same long text and same session across owners: dedupe stays owner-scoped.
            turn_id, inserted = await store.insert_turn(
                session, owner, "user", turn, literals[turn], provenance, include_inserted=True,
            )
            assert inserted
            assert await store.insert_turn(
                session, owner, "user", turn, literals[turn], provenance, include_inserted=True,
            ) == (turn_id, False)
            expected_turns[owner] = str(turn_id)
            op = dict(provenance, op_id=f"{owner}-op")
            short_id, inserted = await store.insert_turn(
                session, owner, "assistant", short, literals[short], op, include_inserted=True,
            )
            assert inserted
            expected_short[owner] = str(short_id)
            assert await store.insert_turn(
                session, owner, "assistant", short, literals[short], op, include_inserted=True,
            ) == (short_id, False)
            # Blank input produces an actual None from the engine, not a vector double.
            null_id = await store.insert_turn(session, owner, "user", "", blank_vector, provenance)
            assert null_id is not None
            excluded_turns[owner] = {
                str(await store.insert_turn(
                    f"bench-{session}", owner, "user", excluded, literals[excluded], provenance,
                )),
                str(await store.insert_turn(
                    f"verify-c5-{session}", owner, "user", excluded, literals[excluded], provenance,
                )),
                str(await store.insert_turn(
                    session, owner, "assistant", excluded, literals[excluded],
                    dict(provenance, kind="noninteractive"),
                )),
                str(null_id),
            }
            await store.upsert_memory_entry(owner, "memory", mem, literals[mem], provenance)
            await store.upsert_memory_entry(owner, "memory", mem, literals[mem], provenance)
            await store.upsert_memory_entry(owner, "memory", doc, literals[doc],
                                           dict(provenance, file_path="README.md"))
            await store.upsert_memory_entry(owner, "memory", unstamped, literals[unstamped], provenance)
            await store.upsert_memory_entry(owner, "user", "", blank_vector, provenance)
            with pytest.raises(ValueError, match="embedding dim 767 != 768"):
                await store.insert_turn(session, owner, "user", excluded, wrong_dim)
            with pytest.raises(ValueError, match="embedding dim 767 != 768"):
                await store.upsert_memory_entry(owner, "memory", excluded, wrong_dim)

            async with pool.acquire() as conn:
                conv = await conn.fetch(
                    """
                    SELECT id, session_id, role, content, embedding::text AS embedding,
                           embed_model, embed_dim, metadata::text AS metadata
                    FROM conversations WHERE agent_identity=$1 ORDER BY id
                    """, owner,
                )
                assert len(conv) == 6
                assert all(r["embed_model"] == "nomic-embed-text" and r["embed_dim"] == 768 for r in conv)
                assert all(json.loads(r["metadata"])["sha256"] == digest for r in conv)
                assert next(r for r in conv if r["id"] == null_id)["embedding"] is None
                entries = await conn.fetch(
                    """
                    SELECT id, content, embedding::text AS embedding, embed_model,
                           embed_dim, metadata::text AS metadata
                    FROM memory_entries WHERE agent_identity=$1 ORDER BY id
                    """, owner,
                )
                assert len(entries) == 4
                assert all(r["embed_model"] == "nomic-embed-text" and r["embed_dim"] == 768 for r in entries)
                assert all(json.loads(r["metadata"])["sha256"] == digest for r in entries)
                expected_mem[owner] = str(next(r["id"] for r in entries if r["content"] == mem))
                excluded_mem[owner] = {
                    str(r["id"]) for r in entries if r["content"] in (doc, "")
                }
                assert next(r for r in entries if r["content"] == "")["embedding"] is None
                old_id = next(r["id"] for r in entries if r["content"] == unstamped)
                expected_legacy[owner] = str(old_id)
                # Represent an actual pre-V10 row: retain real stored embedding,
                # remove only its stamp. No model rewrite or migration change.
                await conn.execute(
                    "UPDATE memory_entries SET embed_model=NULL, embed_dim=NULL WHERE id=$1", old_id,
                )
                observed = (
                    [(r["role"], r["content"], r["embedding"], r["embed_model"], r["embed_dim"])
                     for r in conv],
                    [(r["content"], r["embedding"], r["embed_model"], r["embed_dim"]) for r in entries],
                )
                if store is core:
                    core_observed = observed
                else:
                    assert core_observed == observed

        assert expected_turns[owners[0]] != expected_turns[owners[1]]
        for owner, other in (owners, owners[::-1]):
            # Same exact row set, vector and search settings: compare ordering,
            # source IDs, scores, payload, timestamps and session provenance.
            rows = await core.vector_search(q, 100, agent_identity=owner)
            assert rows == await legacy.vector_search(q, 100, agent_identity=owner)
            refs = {(r["src"], r["id"]) for r in rows}
            assert ("conversation", expected_turns[owner]) in refs
            assert ("conversation", expected_short[owner]) in refs
            assert ("memory_entry", expected_mem[owner]) in refs
            assert ("memory_entry", expected_legacy[owner]) in refs
            assert ("doc_chunk", doc_id) in refs
            assert ("conversation", expected_turns[other]) not in refs
            assert ("conversation", expected_short[other]) not in refs
            assert ("memory_entry", expected_mem[other]) not in refs
            assert ("memory_entry", expected_legacy[other]) not in refs
            assert not refs.intersection({("conversation", i) for i in excluded_turns[owner]})
            assert not refs.intersection({("memory_entry", i) for i in excluded_mem[owner]})
            assert [r["similarity"] for r in rows] == sorted(
                (r["similarity"] for r in rows), reverse=True,
            )
            assert await core.vector_search(q, 1, agent_identity=owner) == await legacy.vector_search(
                q, 1, agent_identity=owner,
            )
        # Existing unscoped operator view is preserved at the private store boundary only.
        operator_rows = await core.vector_search(q, 100)
        assert operator_rows == await legacy.vector_search(q, 100)
        assert all(("conversation", expected_turns[o]) in {
            (r["src"], r["id"]) for r in operator_rows
        } for o in owners)
    finally:
        async with pool.acquire() as conn:
            await conn.execute("DELETE FROM conversations WHERE agent_identity=ANY($1::text[])", list(owners))
            await conn.execute("DELETE FROM memory_entries WHERE agent_identity=ANY($1::text[])", list(owners))
            await conn.execute("DELETE FROM doc_chunks WHERE id=$1", doc_id)
        await pool.close()
