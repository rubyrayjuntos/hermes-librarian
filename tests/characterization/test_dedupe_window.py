"""HM-00D.1 characterization: ingestion/storage outcomes and duplicate
detection in Store.insert_turn (integration, hermes_test only).

Rules under test are the ones documented in Store.insert_turn: content >= 80
chars is eligible for a same session+role+agent+bytes lookup within a trailing
10-minute window (database clock); shorter content is always a new span; an
op_id in metadata is idempotent via a unique index.
"""
from __future__ import annotations

import pytest

pytestmark = pytest.mark.integration

_POOL = (
    "alpha bravo charlie delta echo foxtrot golf hotel india juliet kilo lima "
    "mike november oscar papa quebec romeo sierra tango uniform victor whiskey "
)


def _text(n: int) -> str:
    s = (_POOL * 4)[:n]
    assert len(s) == n
    return s


async def _backdate(store, turn_id: int, minutes: int) -> None:
    async with store.pool.acquire() as conn:
        await conn.execute(
            "UPDATE conversations SET ts = now() - make_interval(mins => $2) WHERE id = $1",
            turn_id, minutes,
        )


async def _insert(store, *, session="s1", agent="owner-a", role="user", content=None, metadata=None):
    return await store.insert_turn(
        session, agent, role, content if content is not None else _text(80), None,
        metadata, include_inserted=True,
    )


async def test_79_char_repeat_is_a_new_span(store, clean_hermes_test_db, migrated_db):
    text = _text(79)
    first = await _insert(store, content=text)
    second = await _insert(store, content=text)
    assert first[1] is True and second[1] is True
    assert first[0] != second[0]


async def test_80_char_repeat_in_window_returns_existing_id(store, clean_hermes_test_db, migrated_db):
    text = _text(80)
    first = await _insert(store, content=text)
    second = await _insert(store, content=text)
    assert second == (first[0], False)


async def test_repeat_at_9_minutes_is_still_a_retry(store, clean_hermes_test_db, migrated_db):
    text = _text(120)
    first = await _insert(store, content=text)
    await _backdate(store, first[0], 9)
    second = await _insert(store, content=text)
    assert second == (first[0], False)


async def test_repeat_at_11_minutes_is_a_new_span(store, clean_hermes_test_db, migrated_db):
    text = _text(120)
    first = await _insert(store, content=text)
    await _backdate(store, first[0], 11)
    second = await _insert(store, content=text)
    assert second[1] is True and second[0] != first[0]


async def test_different_role_is_not_a_duplicate(store, clean_hermes_test_db, migrated_db):
    text = _text(120)
    user = await _insert(store, role="user", content=text)
    assistant = await _insert(store, role="assistant", content=text)
    assert assistant[1] is True and assistant[0] != user[0]


async def test_different_agent_identity_is_not_a_duplicate(store, clean_hermes_test_db, migrated_db):
    text = _text(120)
    a = await _insert(store, agent="owner-a", content=text)
    b = await _insert(store, agent="owner-b", content=text)
    assert b[1] is True and b[0] != a[0]


async def test_different_session_is_not_a_duplicate(store, clean_hermes_test_db, migrated_db):
    text = _text(120)
    a = await _insert(store, session="s1", content=text)
    b = await _insert(store, session="s2", content=text)
    assert b[1] is True and b[0] != a[0]


async def test_op_id_is_idempotent_even_when_content_differs(store, clean_hermes_test_db, migrated_db):
    # The op_id unique index is the stronger key: a replay with the same op_id
    # returns the original row even if the bytes differ (the content hash
    # lookup does not match, so this exercises the ON CONFLICT path).
    first = await _insert(store, content=_text(120), metadata={"op_id": "op-characterization-1"})
    replay = await _insert(store, content=_text(120)[::-1], metadata={"op_id": "op-characterization-1"})
    assert replay == (first[0], False)


async def test_turns_persist_with_null_embedding_when_no_vector(store, clean_hermes_test_db, migrated_db):
    turn_id, _ = await _insert(store, content=_text(100))
    async with store.pool.acquire() as conn:
        row = await conn.fetchrow("SELECT embedding IS NULL AS no_vec FROM conversations WHERE id = $1", turn_id)
    assert row["no_vec"] is True
