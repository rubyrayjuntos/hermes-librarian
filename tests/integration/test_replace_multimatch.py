"""Correct (replace) on PG17 when the old text matches several entries.

Contract: at most ONE row is rewritten. An exact-content match is preferred, otherwise the lowest
id. ``matched`` reports every row that contained the old text. Nothing else is deleted or
touched, so a correct never removes content it was not asked to change.
"""
from __future__ import annotations

import pytest

pytestmark = [pytest.mark.store, pytest.mark.integration]

VEC = "[" + ",".join(["0.3"] * 768) + "]"


async def _contents(db_pool, target: str) -> list[str]:
    async with db_pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT content FROM memory_entries WHERE target = $1 ORDER BY id", target)
    return [r["content"] for r in rows]


@pytest.mark.asyncio
async def test_exact_match_is_preferred_and_only_it_is_rewritten(store, db_pool, clean_hermes_test_db):
    await store.upsert_memory_entry("default", "m-exact", "old fact two", VEC)  # lower id
    await store.upsert_memory_entry("default", "m-exact", "old fact", VEC)      # exact match
    out = await store.replace_memory_entries("default", "m-exact", "old fact", "new fact", VEC)
    assert (out.updated, out.matched) == (1, 2)
    assert await _contents(db_pool, "m-exact") == ["old fact two", "new fact"]


@pytest.mark.asyncio
async def test_without_an_exact_match_the_lowest_id_is_rewritten(store, db_pool, clean_hermes_test_db):
    await store.upsert_memory_entry("default", "m-low", "old fact one", VEC)
    await store.upsert_memory_entry("default", "m-low", "old fact two", VEC)
    out = await store.replace_memory_entries("default", "m-low", "old fact", "new fact", VEC)
    assert (out.updated, out.matched) == (1, 2)
    assert await _contents(db_pool, "m-low") == ["new fact", "old fact two"]


@pytest.mark.asyncio
@pytest.mark.parametrize("n", [1, 2, 3, 5])
async def test_any_number_of_matches_rewrites_at_most_one(store, db_pool, clean_hermes_test_db, n):
    target = f"m-n-{n}"
    for i in range(n):
        await store.upsert_memory_entry("default", target, f"old item {i}", VEC)
    out = await store.replace_memory_entries("default", target, "old item", "new item", VEC)
    assert (out.updated, out.matched) == (1, n)
    contents = await _contents(db_pool, target)
    assert len(contents) == n  # nothing removed
    assert sum(c == "new item" for c in contents) == 1


@pytest.mark.asyncio
async def test_new_content_already_present_is_a_no_op_not_a_crash(store, db_pool, clean_hermes_test_db):
    await store.upsert_memory_entry("default", "m-dup", "old fact one", VEC)
    await store.upsert_memory_entry("default", "m-dup", "new fact", VEC)
    out = await store.replace_memory_entries("default", "m-dup", "old fact", "new fact", VEC)
    assert (out.updated, out.matched) == (0, 1)
    assert await _contents(db_pool, "m-dup") == ["old fact one", "new fact"]


@pytest.mark.asyncio
async def test_insert_of_existing_content_is_a_no_op_not_a_crash(store, db_pool, clean_hermes_test_db):
    await store.upsert_memory_entry("default", "m-ins", "already here", VEC)
    out = await store.replace_memory_entries("default", "m-ins", "absent text", "already here", VEC)
    assert (out.updated, out.matched) == (0, 0)
    assert await _contents(db_pool, "m-ins") == ["already here"]


@pytest.mark.asyncio
async def test_remove_matches_content_with_like_wildcards_literally(store, db_pool, clean_hermes_test_db):
    """Regression: remove used ESCAPE '' (no escape char), so '50%' was not found by its own text.
    A delete that silently matches nothing is an erasure failure."""
    await store.upsert_memory_entry("default", "m-like", "discount 50% off", VEC)
    await store.upsert_memory_entry("default", "m-like", "snake_case name", VEC)
    await store.upsert_memory_entry("default", "m-like", "50 percent plain", VEC)
    assert await store.remove_memory_entries("default", "m-like", "50%") == 1
    assert await store.remove_memory_entries("default", "m-like", "snake_case") == 1
    assert await _contents(db_pool, "m-like") == ["50 percent plain"]
