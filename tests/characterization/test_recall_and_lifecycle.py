"""HM-00D.1 characterization: recall outcomes, owner scoping, generative-call
count under defaults, and initialization/shutdown (integration)."""
from __future__ import annotations

import asyncio
import time

import pytest

import hermes_librarian.extract_model_client as extract_client
from hermes_librarian.config import HermesLibrarianConfig
from hermes_librarian.provider import HermesLibrarianMemoryProvider
from tests.characterization._fakes import FakeEmbedder

pytestmark = pytest.mark.integration

USER_TEXT = "The deployment checklist now lives in the runbook folder under ops."
ASSISTANT_TEXT = "Noted, the runbook folder holds the deployment checklist for the team."


def _make(dsn: str, owner: str, monkeypatch, **cfg_overrides) -> HermesLibrarianMemoryProvider:
    monkeypatch.setattr("hermes_librarian.provider.get_shared_embedder", lambda **_: FakeEmbedder())
    cfg = HermesLibrarianConfig(dsn=dsn, **cfg_overrides)
    p = HermesLibrarianMemoryProvider(config=cfg)
    p.initialize(session_id=f"{owner}-s0", agent_identity=owner)
    return p


def _drain(p: HermesLibrarianMemoryProvider) -> None:
    fut = asyncio.run_coroutine_threadsafe(p._write_queue.join(), p._loop)
    fut.result(timeout=30)


class _Raising:
    async def embed_text(self, text, *, as_query=False):
        raise RuntimeError("embedder unavailable")


class _Slow:
    async def embed_text(self, text, *, as_query=False):
        await asyncio.sleep(3.0)
        return [0.0] * 768


def test_default_config_is_rules_only_and_capture_off():
    # Pins the defaults the zero-generative-call test relies on.
    cfg = HermesLibrarianConfig(dsn="postgres://x/hermes_test")
    assert cfg.extract_mode == "rules_only"
    assert cfg.work_capture is False


async def test_extractor_client_not_invoked_under_defaults(
    hermes_test_dsn, clean_hermes_test_db, migrated_db, monkeypatch,
):
    """Extractor-class instrumentation only. This proves that
    OpenAIChatModelExtractor.__call__ is not invoked under defaults. It does NOT
    substantiate a system-wide zero-generative-call claim: any other generative
    client, or a model call that bypasses this class, would go uncounted."""
    calls = {"n": 0}

    async def _counting_call(self, *a, **k):
        calls["n"] += 1
        raise AssertionError("generative extractor invoked under defaults")

    monkeypatch.setattr(extract_client.OpenAIChatModelExtractor, "__call__", _counting_call)
    p = _make(hermes_test_dsn, "characterization-zero-llm", monkeypatch)
    try:
        for _ in range(2):
            p.sync_turn(USER_TEXT, ASSISTANT_TEXT, session_id="characterization-zero-llm-s0")
        _drain(p)
        p.prefetch("where is the deployment checklist")
    finally:
        p.shutdown()
    assert calls["n"] == 0


async def test_owner_scope_blocks_cross_owner_recall(
    hermes_test_dsn, clean_hermes_test_db, migrated_db, monkeypatch,
):
    """CONTRIBUTING principle 3 (owner ownership). Owner A's span must not be
    returned to owner B for an identical query; it must be returned to A."""
    a = _make(hermes_test_dsn, "owner-a-char", monkeypatch)
    b = _make(hermes_test_dsn, "owner-b-char", monkeypatch)
    try:
        a.sync_turn(USER_TEXT, ASSISTANT_TEXT, session_id="owner-a-char-s0")
        _drain(a)
        own = a.prefetch(USER_TEXT)
        other = b.prefetch(USER_TEXT)
        assert "deployment checklist" in own
        assert other == ""
        assert b.last_prefetch_outcome == "empty"
    finally:
        a.shutdown()
        b.shutdown()


async def test_empty_store_recall_is_empty_outcome(
    hermes_test_dsn, clean_hermes_test_db, migrated_db, monkeypatch,
):
    p = _make(hermes_test_dsn, "characterization-empty", monkeypatch)
    try:
        assert p.prefetch("anything at all about nothing") == ""
        assert p.last_prefetch_outcome == "empty"
    finally:
        p.shutdown()


async def test_blank_query_returns_empty_without_touching_outcome(
    hermes_test_dsn, clean_hermes_test_db, migrated_db, monkeypatch,
):
    """Observed: a blank query returns "" before any work and does NOT set
    last_prefetch_outcome, so it is distinguishable from 'empty' only by the
    outcome staying at its previous value."""
    p = _make(hermes_test_dsn, "characterization-blank", monkeypatch)
    try:
        assert p.prefetch("   ") == ""
        assert p.last_prefetch_outcome == ""
    finally:
        p.shutdown()


async def test_embedder_failure_returns_empty_with_error_outcome(
    hermes_test_dsn, clean_hermes_test_db, migrated_db, monkeypatch,
):
    p = _make(hermes_test_dsn, "characterization-err", monkeypatch)
    try:
        p.embedder = _Raising()
        assert p.prefetch("query while embedder is down") == ""
        assert p.last_prefetch_outcome == "error"
    finally:
        p.shutdown()


async def test_slow_retrieval_returns_empty_with_timeout_outcome(
    hermes_test_dsn, clean_hermes_test_db, migrated_db, monkeypatch,
):
    p = _make(hermes_test_dsn, "characterization-timeout", monkeypatch, prefetch_timeout_s=0.05)
    try:
        p.embedder = _Slow()
        started = time.monotonic()
        assert p.prefetch("query that will be slow") == ""
        assert p.last_prefetch_outcome == "timeout"
        assert time.monotonic() - started < 2.5  # bounded by the configured timeout
    finally:
        p.shutdown()


def test_initialize_then_shutdown_releases_loop_thread(
    hermes_test_dsn, clean_hermes_test_db, migrated_db, monkeypatch,
):
    p = _make(hermes_test_dsn, "characterization-lifecycle", monkeypatch)
    thread = p._thread
    assert thread is not None and thread.is_alive()
    loop = p._loop
    p.shutdown()
    # Observed (UNDETERMINED, see baseline): shutdown stops the loop and the
    # thread exits, but it does not clear _loop/_thread, and it sets pool to None.
    thread.join(timeout=2.0)
    assert not thread.is_alive()
    assert loop is not None and not loop.is_running()
    assert p.pool is None


def test_shutdown_is_idempotent(
    hermes_test_dsn, clean_hermes_test_db, migrated_db, monkeypatch,
):
    p = _make(hermes_test_dsn, "characterization-idempotent", monkeypatch)
    p.shutdown()
    p.shutdown()  # observed: second call is a no-op, must not raise


async def _latest_user_turn_id(p: HermesLibrarianMemoryProvider, owner: str) -> int:
    async with p.pool.acquire() as conn:
        return int(await conn.fetchval(
            "SELECT id FROM conversations WHERE agent_identity = $1 AND role = 'user' "
            "ORDER BY id DESC LIMIT 1",
            owner,
        ))


def test_recalled_span_carries_the_stored_turn_id_as_source_reference(
    hermes_test_dsn, clean_hermes_test_db, migrated_db, monkeypatch,
):
    """Provenance (area 5): the id a recalled span is rendered with is the
    conversations.id of the stored turn, so a caller can cite it."""
    owner = "characterization-provenance"
    p = _make(hermes_test_dsn, owner, monkeypatch)
    try:
        p.sync_turn(USER_TEXT, ASSISTANT_TEXT, session_id=f"{owner}-s0")
        _drain(p)
        turn_id = p._run(_latest_user_turn_id(p, owner))
        out = p.prefetch(USER_TEXT)
        assert f'id="{turn_id}"' in out
        assert 'speaker="user"' in out
    finally:
        p.shutdown()


def _shutdown_with_forced_emptiness(p, monkeypatch, *, queue_looks_empty: bool):
    """Drive shutdown() through one branch of its emptiness check, deterministically.

    In production the check races with the drain loop (see
    shutdown_race_probe.py): the stop sentinel is either still queued or already
    consumed when the check runs. Forcing empty() pins one side of that race.
    """
    q = p._write_queue
    monkeypatch.setattr(q, "empty", lambda: queue_looks_empty)
    calls: list[int] = []

    async def _spy_close():
        calls.append(1)

    monkeypatch.setattr(p, "_pool_close", _spy_close)
    return calls


def test_reproduction_sentinel_queued_skips_pool_close(
    hermes_test_dsn, clean_hermes_test_db, migrated_db, monkeypatch, caplog,
):
    """KNOWN DEFECT CANDIDATE reproduction (pins current behavior; not a requirement).
    When the emptiness check sees the stop sentinel still queued, shutdown reports
    'still busy', abandons zero writes, and skips _pool_close."""
    p = _make(hermes_test_dsn, "characterization-sentinel-queued", monkeypatch)
    calls = _shutdown_with_forced_emptiness(p, monkeypatch, queue_looks_empty=False)
    with caplog.at_level("WARNING"):
        p.shutdown()
    assert any("still busy" in r.getMessage() and "abandoning 0" in r.getMessage()
               for r in caplog.records)
    assert calls == []


def test_shutdown_closes_pool_when_queue_looks_empty(
    hermes_test_dsn, clean_hermes_test_db, migrated_db, monkeypatch, caplog,
):
    """Observed clean path, pinned. When the check sees an empty queue, the pool is
    closed and no 'still busy' warning is logged."""
    p = _make(hermes_test_dsn, "characterization-clean-close", monkeypatch)
    calls = _shutdown_with_forced_emptiness(p, monkeypatch, queue_looks_empty=True)
    with caplog.at_level("WARNING"):
        p.shutdown()
    assert calls == [1]
    assert not any("still busy" in r.getMessage() for r in caplog.records)


@pytest.mark.xfail(
    strict=True,
    reason="KNOWN DEFECT candidate (UNDETERMINED): shutdown() docstring says 'close pool', "
    "but when only the stop sentinel is queued the close is skipped. Forced "
    "deterministically, so this marker is stable. Strict: a fix must remove it.",
)
def test_shutdown_must_not_skip_pool_close_when_only_sentinel_is_queued(
    hermes_test_dsn, clean_hermes_test_db, migrated_db, monkeypatch,
):
    p = _make(hermes_test_dsn, "characterization-sentinel-invariant", monkeypatch)
    calls = _shutdown_with_forced_emptiness(p, monkeypatch, queue_looks_empty=False)
    p.shutdown()
    assert calls == [1]
