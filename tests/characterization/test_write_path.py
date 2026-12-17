"""HM-00D.1 characterization: write-path outcomes under QueueFull (integration).

Deterministic QueueFull is forced by replacing provider._put_nowait, so the
result does not depend on machine timing. The timing-dependent reproduction of
issue #119 remains in tests/integration/test_queue_full_drop_bug.py and is not
modified here.
"""
from __future__ import annotations

import asyncio
import time

import pytest

from hermes_librarian.config import HermesLibrarianConfig
from hermes_librarian.provider import HermesLibrarianMemoryProvider
from tests.characterization._fakes import FakeEmbedder

pytestmark = pytest.mark.integration

LONG_USER = "user turn needs at least forty characters of real content for characterization"
LONG_ASSISTANT = "assistant turn also needs at least forty characters of real content here"


def _provider(dsn: str, owner: str, monkeypatch) -> HermesLibrarianMemoryProvider:
    monkeypatch.setattr(
        "hermes_librarian.provider.get_shared_embedder",
        lambda **_: FakeEmbedder(),
    )
    cfg = HermesLibrarianConfig(dsn=dsn, work_capture=False, extract_mode="rules_only", queue_maxsize=8)
    p = HermesLibrarianMemoryProvider(config=cfg)
    p.initialize(session_id=f"{owner}-s0", agent_identity=owner)
    return p


def _wait_until(predicate, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.02)
    raise AssertionError("condition not reached within timeout")


async def _row_count(store, owner: str) -> int:
    async with store.pool.acquire() as conn:
        return int(await conn.fetchval(
            "SELECT count(*) FROM conversations WHERE agent_identity = $1", owner))


async def test_queue_full_without_outbox_drops_silently_and_logs_warning(
    hermes_test_dsn, clean_hermes_test_db, migrated_db, monkeypatch, caplog, store,
):
    """KNOWN DEFECT #119. Observed: with the outbox unavailable and the queue
    full, sync_turn raises nothing, increments _dropped_writes, logs one
    WARNING, and the turn never reaches the database."""
    owner = "characterization-drop"
    p = _provider(hermes_test_dsn, owner, monkeypatch)
    try:
        async def _full(item):
            raise asyncio.QueueFull()

        def _outbox_unavailable(*_a, **_k):
            raise TimeoutError("outbox starved")

        monkeypatch.setattr(p, "_put_nowait", _full)
        monkeypatch.setattr(p.store, "outbox_add", _outbox_unavailable)

        with caplog.at_level("WARNING"):
            p.sync_turn(LONG_USER, LONG_ASSISTANT, session_id=f"{owner}-s0")  # must not raise
            _wait_until(lambda: p._dropped_writes >= 2)

        # sync_turn enqueues one item per span (user + assistant), so one
        # turn with both roles yields two drops when the queue is full.
        assert p._dropped_writes == 2
        assert any("write queue full" in r.getMessage() for r in caplog.records)
        assert any(r.levelname == "WARNING" for r in caplog.records)
    finally:
        p.shutdown()
    # Verified after shutdown so no in-flight write can land late.
    assert await _row_count(store, owner) == 0


async def test_queue_full_with_outbox_available_defers_instead_of_dropping(
    hermes_test_dsn, clean_hermes_test_db, migrated_db, monkeypatch, store,
):
    """COMPATIBILITY (durable outbox, V16). Observed: when the outbox row was
    recorded, QueueFull hands the row back via outbox_unclaim and nothing is
    counted as dropped."""
    owner = "characterization-defer"
    p = _provider(hermes_test_dsn, owner, monkeypatch)
    calls: list[tuple] = []
    try:
        async def _full(item):
            raise asyncio.QueueFull()

        original_unclaim = p.store.outbox_unclaim

        async def _recording_unclaim(*args, **kwargs):
            calls.append((args, kwargs))
            return await original_unclaim(*args, **kwargs)

        monkeypatch.setattr(p, "_put_nowait", _full)
        monkeypatch.setattr(p.store, "outbox_unclaim", _recording_unclaim)

        p.sync_turn(LONG_USER, LONG_ASSISTANT, session_id=f"{owner}-s0")
        _wait_until(lambda: len(calls) >= 1)

        assert p._dropped_writes == 0
        (args, _kwargs) = calls[0]
        assert args[2] == "queue full"
    finally:
        p.shutdown()
