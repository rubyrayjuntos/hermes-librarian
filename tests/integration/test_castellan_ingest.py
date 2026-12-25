"""PR 3: matched real-store ingestion write path, stages included.

Same turn/memory inputs run through the extracted core WriteEngine
(queue/outbox/drain + reception/flower/nouns/mentions inline) for one
owner and the unchanged legacy provider drain for a second owner, in
one disposable migrated PostgreSQL/pgvector/AGE database with real
local ONNX vectors. Persisted rows are compared row-for-row modulo
owner/session/ids/op_ids: conversations (role/content/drain_status/
claims_status/embedding stamps), memory_entries, claims, extraction
jobs, outbox settlement. Also: dedupe replay (same op_id, 10-minute
window vs re-utterance), QueueFull defer-to-replay, crash recovery
(enqueue with drain stopped -> new engine replays -> lands once),
embed-failure commit (NULL vector, honest stamp), owner isolation.
No simulated store or generated vectors; embed failure uses the
engine's no-embedder seam (every embed raises), disclosed here.
"""
from __future__ import annotations

import asyncio
from urllib.parse import unquote, urlsplit
from uuid import uuid4

import pytest

from castellan._ingest import WriteEngine, _IngestSettings, build_turn_items
from castellan.embedding import Embedder, warm_local_embedder
from castellan.storage import _StorageContext
from hermes_librarian.config import HermesLibrarianConfig
from hermes_librarian.provider import HermesLibrarianMemoryProvider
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


TURNS = [
    ("Acme uses Postgres for the Librarian store and the vector index.",
     "Noted: Acme, Postgres, and the Librarian store are recorded."),
    ("My budget is $500 and I left the Zyzzogeton key under the blue pot.",
     "Budget and the Zyzzogeton key location noted for you."),
]


async def _rows(pool, owner):
    async with pool.acquire() as conn:
        conv = await conn.fetch(
            "SELECT role, content, drain_status, claims_status, "
            "(embedding IS NOT NULL) AS has_vec, embed_model, embed_dim, "
            "metadata->>'kind' AS kind FROM conversations "
            "WHERE agent_identity = $1 ORDER BY id", owner)
        mem = await conn.fetch(
            "SELECT target, content, (embedding IS NOT NULL) AS has_vec, "
            "metadata->>'doc_type' AS doc_type FROM memory_entries "
            "WHERE agent_identity = $1 ORDER BY id", owner)
        claims = await conn.fetch(
            "SELECT subject, verb, object, status FROM claims "
            "WHERE owner = $1 ORDER BY subject, verb, object", owner)
        jobs = await conn.fetch(
            "SELECT kind, status FROM durable_job WHERE owner = $1 "
            "AND kind <> 'capture' ORDER BY kind, op_id", owner)
        outbox = await conn.fetchval(
            "SELECT count(*) FROM durable_job WHERE owner = $1 "
            "AND kind = 'capture'", owner)
    return {
        "conv": [tuple(r.values()) for r in conv],
        "mem": [tuple(r.values()) for r in mem],
        "claims": [tuple(r.values()) for r in claims],
        "jobs": [tuple(r.values()) for r in jobs],
        "outbox": int(outbox),
    }


async def test_core_ingest_matches_legacy_drain(guarded_target, tmp_path):
    import asyncpg

    key = uuid4().hex[:12]
    core_owner = f"pr3-core-{key}"
    legacy_owner = f"pr3-legacy-{key}"
    bob = f"pr3-bob-{key}"
    embedder = Embedder("", "nomic-embed-text",
                        cache_dir=str(tmp_path / "models"))
    # Download the model into the disposable cache before any timed
    # section. Otherwise the first drain embed pays the download inside
    # the 30-second stop budget, and a slow download reads as a drain
    # that never joins.
    await asyncio.to_thread(
        warm_local_embedder, cache_dir=str(tmp_path / "models"))
    pool = await asyncpg.create_pool(guarded_target, min_size=1, max_size=4)
    core_store = _StorageContext(
        pool, "hermes_knowledge", "nomic-embed-text", 768, 100)
    legacy_store = Store(pool, graph_name="hermes_knowledge",
                         embed_model="nomic-embed-text", embed_dim=768,
                         hnsw_ef_search=100)
    try:
        # --- core engine path ---
        engine = WriteEngine(core_store, embedder, core_owner,
                             _IngestSettings())
        await engine.start()
        for i, (user, assistant) in enumerate(TURNS):
            items, filtered = build_turn_items(
                core_owner, f"pr3-{key}-core", user, assistant,
                settings=_IngestSettings(),
                captured_at=f"2026-01-01T00:0{i}:00+00:00")
            assert not filtered
            for item in items:
                result = await engine.enqueue(item)
                assert result.status == "admitted", result
        from castellan._ingest import build_memory_item
        mem_item = build_memory_item(
            core_owner, f"pr3-{key}-core", "add", "memory",
            "The Zyzzogeton key lives under the blue pot.", {})
        assert (await engine.enqueue(mem_item)).status == "admitted"
        drain = await engine.stop(30.0)
        assert drain.joined, drain

        # --- legacy provider drain path, identical inputs ---
        provider = HermesLibrarianMemoryProvider.__new__(
            HermesLibrarianMemoryProvider)
        provider.config = HermesLibrarianConfig()
        provider.store = legacy_store
        provider.pool = pool
        provider.embedder = embedder
        provider._agent_identity = legacy_owner
        provider._session_id = f"pr3-{key}-legacy"
        provider._last_turn_id = {}
        provider._decide = lambda *a, **k: None
        for i, (user, assistant) in enumerate(TURNS):
            items, filtered = build_turn_items(
                legacy_owner, f"pr3-{key}-legacy", user, assistant,
                settings=_IngestSettings(),
                captured_at=f"2026-01-01T00:0{i}:00+00:00")
            assert not filtered
            for item in items:
                item.setdefault("op_id", uuid4().hex)
                await provider._awrite_item(item)
                assert item.get("_persisted"), item
        legacy_mem = build_memory_item(
            legacy_owner, f"pr3-{key}-legacy", "add", "memory",
            "The Zyzzogeton key lives under the blue pot.", {})
        legacy_mem.setdefault("op_id", uuid4().hex)
        await provider._awrite_item(legacy_mem)
        assert legacy_mem.get("_persisted")

        core_rows = await _rows(pool, core_owner)
        legacy_rows = await _rows(pool, legacy_owner)
        assert core_rows["conv"] == legacy_rows["conv"], (
            core_rows["conv"], legacy_rows["conv"])
        assert core_rows["mem"] == legacy_rows["mem"]
        assert core_rows["claims"] == legacy_rows["claims"], (
            core_rows["claims"], legacy_rows["claims"])
        assert core_rows["jobs"] == legacy_rows["jobs"], (
            core_rows["jobs"], legacy_rows["jobs"])
        assert core_rows["outbox"] == 0
        # Spot-check stages actually ran, not identical emptiness.
        assert len(core_rows["conv"]) == 4
        assert all(r[2] == "complete" for r in core_rows["conv"])
        assert all(r[4] for r in core_rows["conv"])  # embeddings present
        assert core_rows["claims"], "reception stage wrote no claims"
        assert core_rows["jobs"], "extraction jobs not enqueued"

        # --- dedupe replay: same op_id lands once ---
        engine = WriteEngine(core_store, embedder, core_owner,
                             _IngestSettings())
        await engine.start()
        items, _ = build_turn_items(
            core_owner, f"pr3-{key}-core",
            "A unique replay sentence about the harbor lighthouse keeper.",
            "", settings=_IngestSettings())
        item = items[0]
        item["op_id"] = f"replay-{key}"
        assert (await engine.enqueue(dict(item))).status == "admitted"
        assert (await engine.enqueue(dict(item))).status == "admitted"
        assert (await engine.stop(30.0)).joined
        async with pool.acquire() as conn:
            count = await conn.fetchval(
                "SELECT count(*) FROM conversations WHERE agent_identity = $1 "
                "AND metadata->>'op_id' = $2", core_owner, f"replay-{key}")
        assert count == 1

        # --- crash recovery + QueueFull defer: enqueue, drain stopped ---
        crash_owner = bob
        engine = WriteEngine(core_store, embedder, crash_owner,
                             _IngestSettings(queue_maxsize=1))
        engine._write_queue = asyncio.Queue(maxsize=1)
        items, _ = build_turn_items(
            crash_owner, f"pr3-{key}-bob",
            "Bob queued this turn before the crash happened today.",
            "Bob assistant reply queued before the crash as well.",
            settings=_IngestSettings())
        results = [await engine.enqueue(item) for item in items]
        assert results[0].status == "admitted"
        assert results[1].status == "admitted"
        assert results[1].reason == "deferred_to_replay"
        # Engine "crashes" (never started); a new engine replays outbox.
        # Production replay waits out the claim lease/min-age
        # (outbox_claim_stale: leased rows claimable only after lease
        # expiry, pending rows only after 30 s), so age the crashed
        # engine's rows the way time would — same backdating pattern as
        # tests/integration/test_outbox.py. Replay is called before
        # start() so the count is the direct call's, not the loop's.
        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE durable_job SET created_at = now() - interval '1 hour', "
                "lease_expires_at = now() - interval '1 second' "
                "WHERE owner = $1 AND kind = 'capture'", crash_owner)
        engine2 = WriteEngine(core_store, embedder, crash_owner,
                              _IngestSettings())
        engine2._write_queue = asyncio.Queue()
        queued = await engine2._replay_outbox()
        assert queued >= 1
        await engine2.start()
        assert (await engine2.stop(30.0)).joined
        bob_rows = await _rows(pool, bob)
        assert len(bob_rows["conv"]) == 2, bob_rows
        assert bob_rows["outbox"] == 0
        # Owner isolation: bob's turns never appear under core owner.
        assert all("Bob queued" not in r[1]
                   for r in (await _rows(pool, core_owner))["conv"])

        # --- embed failure commits NULL vector with honest stamp ---
        engine = WriteEngine(core_store, None, bob, _IngestSettings())
        await engine.start()
        items, _ = build_turn_items(
            bob, f"pr3-{key}-bob",
            "This turn persists even though embedding is unavailable.",
            "", settings=_IngestSettings())
        assert (await engine.enqueue(items[0])).status == "admitted"
        assert (await engine.stop(30.0)).joined
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT drain_status, embedding IS NULL AS no_vec "
                "FROM conversations WHERE agent_identity = $1 "
                "AND content LIKE 'This turn persists%'", bob)
        assert row is not None and row["no_vec"]
        assert row["drain_status"] == "embed_null"
    finally:
        owners = [core_owner, legacy_owner, bob]
        async with pool.acquire() as conn:
            for table, col in (
                    ("durable_job", "owner"),
                    ("claim_evidence", "owner"), ("claims", "owner"),
                    ("entity_alias", "owner"), ("turn_entity", "owner"),
                    ("entity", "owner"), ("work_event", "owner")):
                await conn.execute(
                    f"DELETE FROM {table} WHERE {col} = ANY($1::text[])",
                    owners)
            # uptakes references conversations ON DELETE RESTRICT and has
            # no owner column: remove rows for these owners' spans first.
            await conn.execute(
                "DELETE FROM uptakes WHERE prior_span_id IN "
                "(SELECT id FROM conversations "
                "WHERE agent_identity = ANY($1::text[])) "
                "OR next_span_id IN "
                "(SELECT id FROM conversations "
                "WHERE agent_identity = ANY($1::text[]))", owners)
            await conn.execute(
                "DELETE FROM memory_entries "
                "WHERE agent_identity = ANY($1::text[])", owners)
            await conn.execute(
                "DELETE FROM conversations "
                "WHERE agent_identity = ANY($1::text[])", owners)
        await pool.close()
