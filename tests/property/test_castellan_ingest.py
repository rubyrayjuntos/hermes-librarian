"""PR 3: differential properties of extracted ingestion admission/stages.

Pure admission construction, noise filtering, segmentation, taxonomy
defaults and settings are compared against the unchanged legacy
implementations. Engine admission outcomes use a stub outbox store at
the storage seam (unit level); matched real-store behavior is the
integration test. Legacy provider/config/store stay untouched.
"""
from __future__ import annotations

import asyncio
import dataclasses

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from castellan import _ingest as core
from castellan import _turn_filter as core_filter
from castellan._write_outcome import DRAIN_STATUSES
from hermes_librarian import turn_filter as legacy_filter
from hermes_librarian.config import HermesLibrarianConfig
from hermes_librarian.provider import HermesLibrarianMemoryProvider
from hermes_librarian.write_outcome import DRAIN_STATUSES as LEGACY_DRAIN_STATUSES

WORDS = st.sampled_from([
    "Acme", "uses", "Postgres", "I", "spent", "$15", "coffee", "ok",
    "thanks", "the", "budget", "is", "$500", "moved", "to", "Austin",
    "```", "code", "https://example.com/x", "heartbeat", "NO_REPLY",
    "hello", "world", "project", "Librarian", ".", ",", "?", "!",
])


@given(st.lists(WORDS, max_size=16).map(" ".join),
       st.sampled_from(["user", "assistant"]))
@settings(max_examples=200)
def test_noise_filter_matches_legacy(text, role):
    assert core_filter._is_noise(text, role=role) == legacy_filter._is_noise(
        text, role=role)


@given(st.lists(WORDS, max_size=20).map(" ".join))
@settings(max_examples=200)
def test_segment_turn_matches_legacy(text):
    assert [dataclasses.asdict(s) for s in core_filter.segment_turn(text)] == [
        dataclasses.asdict(s) for s in legacy_filter.segment_turn(text)]


def _legacy_turn_items(user, assistant, *, work_capture=False, messages=None):
    provider = HermesLibrarianMemoryProvider.__new__(
        HermesLibrarianMemoryProvider)
    provider._session_id = "sess"
    provider._agent_identity = "owner-a"
    provider._last_turn_id = {}
    provider.config = HermesLibrarianConfig(work_capture=work_capture)
    provider._decide = lambda *a, **k: None
    provider._track_turn = lambda *a, **k: None
    captured = []
    provider._enqueue_write = captured.append
    provider.sync_turn(user, assistant, session_id="sess", messages=messages)
    return captured


@given(st.lists(WORDS, max_size=14).map(" ".join),
       st.lists(WORDS, max_size=14).map(" ".join))
@settings(max_examples=200)
def test_build_turn_items_matches_legacy_sync_turn(user, assistant):
    items, filtered = core.build_turn_items(
        "owner-a", "sess", user, assistant, settings=core._IngestSettings())
    assert items == _legacy_turn_items(user, assistant)
    assert set(filtered) <= {"user", "assistant"}


@given(st.sampled_from(["add", "replace", "remove", "bogus"]),
       st.sampled_from(["memory", "user", "other"]),
       st.lists(WORDS, max_size=10).map(" ".join))
@settings(max_examples=200)
def test_build_memory_item_matches_legacy_taxonomy(action, target, content):
    provider = HermesLibrarianMemoryProvider.__new__(
        HermesLibrarianMemoryProvider)
    provider._session_id = "sess"
    provider._agent_identity = "owner-a"
    captured = []
    provider._enqueue_write = captured.append
    provider.on_memory_write(action, target, content, {"task_id": "t1"})
    item = core.build_memory_item(
        "owner-a", "sess", action, target, content, {"task_id": "t1"})
    if not captured:
        assert item is None
        return
    assert item is not None
    legacy_item = captured[0]
    # indexed_at is wall-clock in both; everything else must match.
    item["metadata"].pop("indexed_at")
    legacy_item["metadata"].pop("indexed_at")
    assert item == legacy_item


def test_ingest_settings_defaults_pin_legacy_config():
    cfg = HermesLibrarianConfig()
    settings = core._IngestSettings()
    assert settings.queue_maxsize == cfg.queue_maxsize == 256
    assert settings.work_capture == cfg.work_capture is False
    assert settings.extract_mode == cfg.extract_mode == "rules_only"
    assert settings.extract_assistant_replies == cfg.extract_assistant_replies
    assert settings.extract_url_configured == bool(cfg.extract_url)
    assert settings.extract_model_configured == bool(cfg.extract_model)
    assert settings.outbox_add_timeout_s == 2.0
    assert settings.outbox_replay_interval_s == 30.0
    with pytest.raises(ValueError):
        core._IngestSettings(extract_mode="bogus")


def test_drain_status_vocabulary_matches_legacy():
    assert DRAIN_STATUSES == LEGACY_DRAIN_STATUSES


class _StubOutboxStore:
    """Storage-seam stub for admission outcomes only (unit level)."""

    def __init__(self, *, fail=False):
        self.fail = fail
        self.rows = {}
        self.next_id = 1

    async def outbox_add(self, owner, payload, claimed_by, op_id):
        if self.fail:
            raise RuntimeError("db unreachable")
        outbox_id = self.next_id
        self.next_id += 1
        self.rows[outbox_id] = (owner, payload, op_id)
        return outbox_id, 1

    async def outbox_unclaim(self, outbox_id, fence, reason):
        return None


def test_engine_admission_outcomes():
    async def run():
        # Admitted: outbox recorded + queued.
        engine = core.WriteEngine(
            _StubOutboxStore(), None, "owner-a",
            core._IngestSettings(queue_maxsize=1))
        await engine.start()
        try:
            result = await engine.enqueue(
                {"type": "turn", "session_id": "s", "agent_identity": "owner-a",
                 "role": "user", "content": "hello there friend"})
            assert result.status == "admitted" and result.op_id
            # Non-primary gate refuses without queueing.
            refused = await engine.enqueue(
                {"type": "turn", "session_id": "s", "agent_identity": "owner-a",
                 "role": "user", "content": "hello there friend"},
                admitted=False)
            assert refused.status == "refused"
            assert refused.reason == "non_primary_context"
        finally:
            await engine.stop(0.1)
            if engine._drain_task is not None:
                engine._drain_task.cancel()

        # Unconfirmed: outbox attempt failed, item still queued in memory.
        engine = core.WriteEngine(_StubOutboxStore(fail=True), None, "owner-a")
        engine._write_queue = asyncio.Queue(maxsize=4)
        result = await engine.enqueue(
            {"type": "turn", "session_id": "s", "agent_identity": "owner-a",
             "role": "user", "content": "hello there friend"})
        assert result.status == "unconfirmed"
        assert result.reason == "outbox_unconfirmed"

        # QueueFull with durable row defers to replay (admitted).
        engine = core.WriteEngine(
            _StubOutboxStore(), None, "owner-a",
            core._IngestSettings(queue_maxsize=1))
        engine._write_queue = asyncio.Queue(maxsize=1)
        engine._write_queue.put_nowait({"type": "turn"})
        result = await engine.enqueue(
            {"type": "turn", "session_id": "s", "agent_identity": "owner-a",
             "role": "user", "content": "hello there friend"})
        assert result.status == "admitted"
        assert result.reason == "deferred_to_replay"
        assert engine.dropped_writes == 0

        # QueueFull without outbox store: confirmed drop, counted.
        engine = core.WriteEngine(
            object(), None, "owner-a", core._IngestSettings(queue_maxsize=1))
        engine._write_queue = asyncio.Queue(maxsize=1)
        engine._write_queue.put_nowait({"type": "turn"})
        result = await engine.enqueue(
            {"type": "turn", "session_id": "s", "agent_identity": "owner-a",
             "role": "user", "content": "hello there friend"})
        assert result.status == "refused" and result.reason == "queue_full"
        assert engine.dropped_writes == 1
        assert engine.ledger.counts()["dropped_writes"] == 1

    asyncio.run(run())


def test_stamp_drain_sequence_vocabulary():
    """Stamp helper writes only legacy drain-status values, never raises."""
    stamps = []

    class _Store:
        async def set_drain_status(self, turn_id, status):
            stamps.append((turn_id, status))

    async def run():
        engine = core.WriteEngine(_Store(), None, "owner-a")
        for status in ("complete", "embed_null", "graph_degraded"):
            await engine._stamp_drain(engine.store, 7, status)

    asyncio.run(run())
    assert [s for _, s in stamps] == ["complete", "embed_null", "graph_degraded"]
    assert all(s in DRAIN_STATUSES for _, s in stamps)
