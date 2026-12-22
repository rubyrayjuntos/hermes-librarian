"""PR 4b (CAP-025): matched real-store document indexing, core vs legacy.

Same temp codebase tree indexed first by legacy ``Ingestor`` (owner
``librarian``, hardcoded) then by core ``DocumentIngestor`` with
owner="librarian" on a fresh state file: doc_chunks, memory_entries,
bridges and AGE File/Module/Dependency vertices must match. Then
unchanged-skip, drift reindex, deleted prune, failed-file retry state
(embedder boundary double that raises for one marker file; all store/graph
work real) and owner isolation. Real ONNX embeddings, CAP-009 guarded
disposable database. CLI/state-default/host wiring stay legacy/adapter.
"""
from __future__ import annotations

import json
from urllib.parse import unquote, urlsplit

import pytest

from castellan._ingest_docs import DEFAULT_OWNER, DocumentIngestor
from castellan.embedding import Embedder
from castellan.storage import _StorageContext
from hermes_librarian.config import HermesLibrarianConfig
from hermes_librarian.ingest import Ingestor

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


class MarkerFailEmbedder:
    """Real embedder wrapper; raises only for marker content (boundary double)."""

    def __init__(self, inner):
        self.inner = inner

    async def embed_text(self, text, *, as_query=False):
        if "FAIL_EMBED_MARKER" in text:
            raise RuntimeError("marker embed failure")
        return await self.inner.embed_text(text, as_query=as_query)


async def _snapshot(pool, owner, codebase):
    async with pool.acquire() as conn:
        await conn.execute("LOAD 'age';")
        await conn.execute("SET search_path = ag_catalog, public;")
        chunks = await conn.fetch(
            "SELECT id, doc_hash, source, file_path, ordinal, content, "
            "metadata - 'indexed_at' AS metadata, embed_model, embed_dim, "
            "(embedding IS NOT NULL) AS has_vec FROM doc_chunks "
            "WHERE source = $1 ORDER BY file_path, ordinal", codebase)
        entries = await conn.fetch(
            "SELECT agent_identity, target, content, "
            "metadata - 'indexed_at' AS metadata, embed_model, embed_dim, "
            "(embedding IS NOT NULL) AS has_vec FROM memory_entries "
            "WHERE agent_identity = $1 AND metadata->>'codebase' = $2 "
            "ORDER BY metadata->>'file_path'", owner, codebase)
        bridges = await conn.fetch(
            "SELECT b.chunk_id, b.source, b.graph_name FROM memory_chunk_nodes b "
            "WHERE b.chunk_id IN (SELECT id FROM doc_chunks WHERE source = $1) "
            "OR b.chunk_id IN (SELECT id::text FROM memory_entries "
            "  WHERE agent_identity = $2 AND metadata->>'codebase' = $1) "
            "OR b.chunk_id IN (SELECT 'mem_' || id::text FROM memory_entries "
            "  WHERE agent_identity = $2 AND metadata->>'codebase' = $1) "
            "ORDER BY b.chunk_id, b.source", codebase, owner)
        vertices = {}
        for label, prop in (("File", "path"), ("Module", "name"),
                            ("Dependency", "name")):
            rows = await conn.fetch(
                f"SELECT * FROM cypher('hermes_knowledge', "
                f"$$MATCH (v:{label}) RETURN v.{prop}$$) AS (v agtype)")
            vertices[label] = sorted(str(r["v"]).strip('"') for r in rows)
    def norm(rows):
        out = []
        for r in rows:
            d = dict(r)
            if isinstance(d.get("metadata"), str):
                d["metadata"] = json.loads(d["metadata"])
            out.append(d)
        return out
    return norm(chunks), norm(entries), norm(bridges), vertices


async def test_document_indexing_matched(guarded_target, db_pool, tmp_path):
    root = tmp_path / "codebase"
    (root / "src" / "auth").mkdir(parents=True)
    (root / "src" / "auth" / "service.py").write_text(
        "import os\nfrom pkg.sub import helper\n\n"
        "def login(user):\n    return helper(user) and os.environ\n",
        encoding="utf-8")
    (root / "README.md").write_text(
        "# Auth\n\nSee [service](src/auth/service.py) for login.\n",
        encoding="utf-8")
    codebase = str(root.resolve())

    async with db_pool.acquire() as conn:
        await conn.execute(
            "TRUNCATE memory_entries, memory_chunk_nodes, doc_chunks "
            "RESTART IDENTITY CASCADE")

    embedder = Embedder("", "nomic-embed-text", cache_dir=str(tmp_path / "models"))
    legacy_stats = await Ingestor(
        config=HermesLibrarianConfig(dsn=guarded_target),
        state_file=tmp_path / "legacy_state.json",
        embedder=embedder,
    ).run(root)
    assert legacy_stats.indexed == 2 and legacy_stats.errors == 0
    legacy_snap = await _snapshot(db_pool, DEFAULT_OWNER, codebase)
    assert len(legacy_snap[0]) == 2 and len(legacy_snap[1]) == 2
    assert "src/auth/service.py" in legacy_snap[3]["File"]
    assert "auth" in legacy_snap[3]["Module"]

    store = _StorageContext(
        pool=db_pool, graph_name="hermes_knowledge",
        embed_model="nomic-embed-text", embed_dim=768, hnsw_ef_search=100)
    core = DocumentIngestor(
        store, embedder, owner=DEFAULT_OWNER,
        state_file=tmp_path / "core_state.json")
    core_stats = await core.run(root)
    assert core_stats.indexed == 2 and core_stats.errors == 0
    assert core_stats.chunks == legacy_stats.chunks
    assert core_stats.entities == legacy_stats.entities
    assert core_stats.edges == legacy_stats.edges
    core_snap = await _snapshot(db_pool, DEFAULT_OWNER, codebase)
    assert core_snap == legacy_snap

    # Unchanged: second core run skips both files.
    again = await DocumentIngestor(
        store, embedder, owner=DEFAULT_OWNER,
        state_file=tmp_path / "core_state.json").run(root)
    assert again.indexed == 0 and again.skipped == 2

    # Drift: modified file reindexes, other skips.
    (root / "README.md").write_text(
        "# Auth v2\n\nSee [service](src/auth/service.py) for login.\n",
        encoding="utf-8")
    drift = await DocumentIngestor(
        store, embedder, owner=DEFAULT_OWNER,
        state_file=tmp_path / "core_state.json").run(root)
    assert drift.indexed == 1 and drift.skipped == 1 and drift.drifted == 1
    _, entries, _, _ = await _snapshot(db_pool, DEFAULT_OWNER, codebase)
    assert any("Auth v2" in e["content"] for e in entries)

    # Failed file: excluded from saved state, retried next run.
    (root / "broken.py").write_text(
        "# FAIL_EMBED_MARKER\nvalue = 1\n", encoding="utf-8")
    failing = MarkerFailEmbedder(embedder)
    failed = await DocumentIngestor(
        store, failing, owner=DEFAULT_OWNER,
        state_file=tmp_path / "core_state.json").run(root)
    assert failed.indexed == 0
    state = json.loads((tmp_path / "core_state.json").read_text())
    assert "broken.py" not in state and "README.md" in state
    retried = await DocumentIngestor(
        store, embedder, owner=DEFAULT_OWNER,
        state_file=tmp_path / "core_state.json").run(root)
    assert retried.indexed == 1
    state = json.loads((tmp_path / "core_state.json").read_text())
    assert "broken.py" in state

    # Deleted: prune removes rows and File vertex.
    (root / "broken.py").unlink()
    pruned = await DocumentIngestor(
        store, embedder, owner=DEFAULT_OWNER,
        state_file=tmp_path / "core_state.json").run(root)
    assert pruned.deleted == 1
    chunks, entries, _, vertices = await _snapshot(db_pool, DEFAULT_OWNER, codebase)
    assert all(c["file_path"] != "broken.py" for c in chunks)
    assert all(e["metadata"]["file_path"] != "broken.py" for e in entries)
    assert "broken.py" not in vertices["File"]

    # Owner isolation: other owner gets own memory_entries; librarian rows
    # unchanged in count. doc_chunks is the shared domain (no owner column).
    other = await DocumentIngestor(
        store, embedder, owner="other-owner",
        state_file=tmp_path / "other_state.json").run(root)
    assert other.indexed == 2
    _, other_entries, _, _ = await _snapshot(db_pool, "other-owner", codebase)
    _, lib_entries, _, _ = await _snapshot(db_pool, DEFAULT_OWNER, codebase)
    assert len(other_entries) == 2 and len(lib_entries) == 2
    assert all(e["agent_identity"] == "other-owner" for e in other_entries)
