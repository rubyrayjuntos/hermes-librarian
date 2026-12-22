"""CAP-010 real local model + migrated PG warm-up, timeout and cleanup.

The legacy comparator executes its actual warm-up methods with real dependencies
on the test event loop; no host gateway, fake pool, mocked model or paid calls.
"""
from __future__ import annotations

import asyncio
import logging
import socket
from dataclasses import replace
from pathlib import Path
from urllib.parse import unquote, urlsplit
from uuid import uuid4

import pytest

from castellan import AuthorityPolicy, CastellanConfig
from castellan.config import SecretStr
from castellan.embedding import Embedder, vec_to_literal, warm_local_embedder
from castellan.errors import AccessDenied, StorageUnavailable
from castellan.lifecycle import _open_runtime
from castellan.storage import _StorageContext
from castellan.warmup import EMBED_WARMUP_JOIN_S, _WarmupSettings
from hermes_librarian.config import HermesLibrarianConfig
from hermes_librarian.embed import Embedder as LegacyEmbedder
from hermes_librarian.provider import HermesLibrarianMemoryProvider
from hermes_librarian.store import Store

pytestmark = pytest.mark.integration
README = Path(__file__).resolve().parents[2] / "README.md"


@pytest.fixture
def guarded_config(request, hermes_test_dsn):
    import psycopg

    parts = urlsplit(hermes_test_dsn)
    port = parts.port or 5432
    assert parts.scheme in ("postgres", "postgresql")
    assert parts.hostname in ("127.0.0.1", "localhost", "::1")
    assert port not in (5450, 5452) and parts.path == "/hermes_test"
    assert parts.username and parts.password and not parts.query and not parts.fragment
    with psycopg.connect(
        host=parts.hostname, port=port, dbname="postgres",
        user=unquote(parts.username), password=unquote(parts.password), connect_timeout=5,
    ) as conn:
        names = conn.execute("SELECT datname FROM pg_database").fetchall()
    assert not any(name.startswith("hermes_memory") for (name,) in names)
    request.getfixturevalue("migrated_db")
    return CastellanConfig.from_environment(
        {"CASTELLAN_PG_PASSWORD": unquote(parts.password)}, host=parts.hostname,
        port=port, user=unquote(parts.username), database="hermes_test",
        application_name=f"castellan-warm-{uuid4().hex[:8]}",
        open_timeout_s=30, close_timeout_s=10,
    )


@pytest.fixture(scope="module")
def settings(tmp_path_factory):
    # Existing install-time model warm-up downloads to a disposable cache.
    # Subsequent resource startup still loads a cold ONNX model from that cache.
    path = str(tmp_path_factory.mktemp("castellan-warm-models"))
    warm_local_embedder(cache_dir=path)
    return _WarmupSettings(cache_dir=path, vector_k=5)


def _authority():
    owner = f"warm-{uuid4().hex}"
    policy = AuthorityPolicy()
    caller = policy.issue_subject("warmup")
    policy.grant(caller, owner=owner, scope="notes", actions=["open"])
    return owner, policy, caller


def _open(cfg, settings, owner, policy, caller):
    return _open_runtime(
        config=cfg, policy=policy, caller=caller, version="0.1",
        principal="warmup-probe", owner=owner, scope="notes", warmup=settings,
    )


async def _connect(cfg):
    import asyncpg

    return await asyncpg.connect(host=cfg.host, port=cfg.port, user=cfg.user,
                                 password=cfg.password.reveal(), database=cfg.database)


async def _sessions(conn, cfg):
    return int(await conn.fetchval(
        "SELECT count(*) FROM pg_stat_activity WHERE application_name=$1",
        cfg.application_name,
    ))


async def test_real_warmup_overlap_and_legacy_match(guarded_config, settings, hermes_test_dsn, monkeypatch, caplog):
    import asyncpg

    cfg = guarded_config
    owner, policy, caller = _authority()
    text = next(line for line in README.read_text().splitlines() if line.startswith("| Embeddings |"))
    setup_engine = Embedder("", cfg.embed_model, cfg.embed_dim, cache_dir=settings.cache_dir)
    vector = await setup_engine.embed_text(text)
    assert vector is not None and len(vector) == cfg.embed_dim
    del setup_engine
    monitor = await _connect(cfg)
    pool = await asyncpg.create_pool(host=cfg.host, port=cfg.port, user=cfg.user,
                                     password=cfg.password.reveal(), database=cfg.database)
    legacy_store = Store(pool, embed_model=cfg.embed_model, embed_dim=cfg.embed_dim)
    try:
        await legacy_store.upsert_memory_entry(owner, "memory", text, vec_to_literal(vector),
                                               {"source": "README.md"})
        async with _open(cfg, settings, owner, policy, caller) as (handle, warm):
            assert handle.is_open and warm is not None
            assert warm.model_ready and warm.connection_ready and warm.search_ready
            assert not warm.timed_out
            assert warm.embed_started_at < warm.storage_ready_at
            assert warm.storage_started_at < warm.embed_finished_at
            assert set(warm.warmup_timing) == {"embed_s", "db_s", "blocked_s"}
            assert all(value >= 0 for value in warm.warmup_timing.values())
            assert await _sessions(monitor, cfg) >= 1
            assert len(warm._warmup_vec) == cfg.embed_dim
            core_vec = [float(v) for v in warm._warmup_vec]
            core_store = handle._store
            assert isinstance(core_store, _StorageContext)
            result = await core_store.vector_search(vec_to_literal(core_vec), 100,
                                                    agent_identity=owner)
            assert any(r["content"] == text and r["src"] == "memory_entry" for r in result)
            assert result == await legacy_store.vector_search(vec_to_literal(core_vec),
                                                              100, agent_identity=owner)
        assert not handle.is_open and await _sessions(monitor, cfg) == 0
        assert warm._embed_warm_task.done() and warm._join_task.done()

        # Run the unmodified provider's actual warm-up methods, not its
        # gateway/queue setup. Only the real dependency instances are supplied.
        monkeypatch.setenv("FASTEMBED_CACHE_PATH", settings.cache_dir)
        legacy = HermesLibrarianMemoryProvider(config=HermesLibrarianConfig(
            dsn=hermes_test_dsn, embed_model=cfg.embed_model, embed_dim=cfg.embed_dim,
            vector_k=settings.vector_k,
        ))
        legacy.embedder = LegacyEmbedder("", cfg.embed_model, cfg.embed_dim)
        legacy.pool = pool
        legacy.store = legacy_store
        legacy._agent_identity = owner
        caplog.set_level(logging.INFO, logger="hermes_librarian.store")
        await legacy._astart_embed_warm()
        await legacy._awarm_prefetch()
        assert [float(v) for v in legacy._warmup_vec] == pytest.approx(core_vec, abs=1e-6, rel=1e-6)
        assert set(legacy.warmup_timing) == set(warm.warmup_timing)
        assert any("vector_search k=5" in record.message for record in caplog.records)
    finally:
        await monitor.execute("DELETE FROM memory_entries WHERE agent_identity=$1", owner)
        await monitor.close()
        await pool.close()


async def test_real_denial_and_failed_pool_cleanup(guarded_config, settings, tmp_path):
    cfg = guarded_config
    owner, policy, caller = _authority()
    monitor = await _connect(cfg)
    try:
        unopened = tmp_path / "must-not-load"
        with pytest.raises(AccessDenied):
            async with _open(cfg, _WarmupSettings(cache_dir=str(unopened)),
                             owner + "-foreign", policy, caller):
                pytest.fail("unauthorized open returned")
        assert not unopened.exists() and await _sessions(monitor, cfg) == 0
        before = set(asyncio.all_tasks())
        bad = replace(cfg, password=SecretStr("invalid-" + uuid4().hex))
        with pytest.raises(StorageUnavailable):
            async with _open(bad, settings, owner, policy, caller):
                pytest.fail("failed DB open returned")
        assert await _sessions(monitor, cfg) == 0
        assert not (set(asyncio.all_tasks()) - before)
        # Real corrected DB open remains retryable.
        async with _open(cfg, settings, owner, policy, caller) as (_, warm):
            assert warm.model_ready and warm.search_ready
        assert await _sessions(monitor, cfg) == 0
    finally:
        await monitor.close()


async def test_real_remote_refusal_fail_open(guarded_config, tmp_path):
    cfg = guarded_config
    owner, policy, caller = _authority()
    # Real non-listening loopback socket; no external endpoint contacted.
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        settings = _WarmupSettings(cache_dir=str(tmp_path), embed_url=f"http://127.0.0.1:{listener.getsockname()[1]}/v1")
        async with _open(cfg, settings, owner, policy, caller) as (handle, warm):
            assert handle.is_open and warm.connection_ready
            assert not warm.model_ready and not warm.search_ready and warm._warmup_vec is None
            client = warm.embedder.client
            assert client is not None and not client.is_closed()
        assert client.is_closed() and not handle.is_open


async def test_real_locked_ann_timeout_and_cleanup(guarded_config, settings):
    cfg = guarded_config
    owner, policy, caller = _authority()
    monitor = await _connect(cfg)
    lock = monitor.transaction()
    await lock.start()
    try:
        # Actual DB lock forces the real ANN query to wait, not a simulated delay.
        await monitor.execute("LOCK TABLE memory_entries IN ACCESS EXCLUSIVE MODE")
        started = asyncio.get_running_loop().time()
        async with _open(cfg, settings, owner, policy, caller) as (handle, warm):
            assert asyncio.get_running_loop().time() - started >= EMBED_WARMUP_JOIN_S
            assert handle.is_open and warm.timed_out and warm.model_ready and warm.connection_ready
            assert not warm.search_ready and not warm._join_task.done()
            assert await monitor.fetchval(
                "SELECT count(*) FROM pg_stat_activity WHERE application_name=$1 AND wait_event_type='Lock'",
                cfg.application_name,
            ) >= 1
        # The legacy timed-out work is allowed to continue while open, but owns
        # no pool after context exit. Cancellation must precede pool release.
        assert not handle.is_open and warm._join_task.done()
        # pg_stat_activity can retain the first observation within the lock-
        # holding transaction. Use a separate autocommit probe, still with the
        # lock held, and allow bounded backend teardown after client close.
        probe = await _connect(cfg)
        try:
            deadline = asyncio.get_running_loop().time() + 2
            while await _sessions(probe, cfg):
                assert asyncio.get_running_loop().time() < deadline, "warm-up backend did not close"
                await asyncio.sleep(0.05)
        finally:
            await probe.close()
    finally:
        await lock.rollback()
        await monitor.close()
