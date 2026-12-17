"""Hypothesis property: the duplicate-detection length boundary (HM-00D.1).

Rule (Store.insert_turn): an identical repeat within the 10-minute window is a
dedupe hit only when len(content) >= 80, where len counts code points, not bytes.
Shorter content is always a new span. Generated over unicode letters so the
boundary is checked on multi-byte text too. DB-backed: hermes_test only, under
--migrate. Explicit 79/80 examples are in test_dedupe_window.py.
"""
from __future__ import annotations

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]


async def _reset(db_pool) -> None:
    """Hypothesis reuses function fixtures, so isolate every generated example."""
    async with db_pool.acquire() as conn:
        await conn.execute("TRUNCATE conversations RESTART IDENTITY CASCADE")


@settings(
    max_examples=60,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture, HealthCheck.too_slow],
)
@given(
    content=st.text(
        alphabet=st.characters(whitelist_categories=("L", "Nd")),
        min_size=0,
        max_size=200,
    ),
)
async def test_identical_repeat_is_a_dedupe_hit_iff_length_is_at_least_80(
    content, store, db_pool,
):
    # Explicit boundary cases first. @example cannot be combined with pytest fixtures.
    for boundary in ("a" * 79, "a" * 80, "é" * 79, "é" * 80, "漢" * 80):
        await _assert_boundary(boundary, store, db_pool)
    await _assert_boundary(content, store, db_pool)


async def _assert_boundary(content, store, db_pool):
    await _reset(db_pool)
    first = await store.insert_turn("prop-dedupe", "owner-dedupe", "user", content, None,
                                    None, include_inserted=True)
    second = await store.insert_turn("prop-dedupe", "owner-dedupe", "user", content, None,
                                     None, include_inserted=True)
    assert first[1] is True
    is_hit = second == (first[0], False)
    assert is_hit == (len(content) >= 80)
    if not is_hit:
        assert second[1] is True and second[0] != first[0]
