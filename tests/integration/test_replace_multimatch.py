"""Correct (replace) on PG17: refuse to guess.

Rule: exactly one exact match, or exactly one match, is rewritten. Two or more matches with no
exact one are REJECTED: nothing written, the caller must give a more specific old text. Nothing is
ever deleted. The decision still records how many rows matched.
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
async def test_exact_match_wins_over_a_substring_match(store, db_pool, clean_hermes_test_db):
    await store.upsert_memory_entry("default", "m-exact", "old fact two", VEC)
    await store.upsert_memory_entry("default", "m-exact", "old fact", VEC)
    out = await store.replace_memory_entries("default", "m-exact", "old fact", "new fact", VEC)
    assert (out.updated, out.matched, out.result) == (1, 2, "applied")
    assert await _contents(db_pool, "m-exact") == ["old fact two", "new fact"]


@pytest.mark.asyncio
async def test_a_single_substring_match_is_applied(store, db_pool, clean_hermes_test_db):
    await store.upsert_memory_entry("default", "m-one", "the old fact here", VEC)
    out = await store.replace_memory_entries("default", "m-one", "old fact", "new fact", VEC)
    assert (out.updated, out.matched, out.result) == (1, 1, "applied")
    assert await _contents(db_pool, "m-one") == ["new fact"]


@pytest.mark.asyncio
@pytest.mark.parametrize("n", [2, 3, 5])
async def test_several_matches_with_no_exact_one_are_rejected_and_nothing_changes(
        store, db_pool, clean_hermes_test_db, n):
    target = f"m-rej-{n}"
    for i in range(n):
        await store.upsert_memory_entry("default", target, f"old item {i}", VEC)
    before = await _contents(db_pool, target)
    out = await store.replace_memory_entries("default", target, "old item", "new item", VEC)
    assert (out.updated, out.matched, out.result) == (0, n, "rejected")
    assert await _contents(db_pool, target) == before  # no write, no delete


@pytest.mark.asyncio
async def test_new_content_already_present_is_present_not_a_crash(store, db_pool, clean_hermes_test_db):
    await store.upsert_memory_entry("default", "m-dup", "old fact one", VEC)
    await store.upsert_memory_entry("default", "m-dup", "new fact", VEC)
    out = await store.replace_memory_entries("default", "m-dup", "old fact", "new fact", VEC)
    assert (out.updated, out.matched, out.result) == (0, 1, "present")
    assert await _contents(db_pool, "m-dup") == ["old fact one", "new fact"]


@pytest.mark.asyncio
async def test_insert_of_existing_content_is_present_not_a_crash(store, db_pool, clean_hermes_test_db):
    await store.upsert_memory_entry("default", "m-ins", "already here", VEC)
    out = await store.replace_memory_entries("default", "m-ins", "absent text", "already here", VEC)
    assert (out.updated, out.matched, out.result) == (0, 0, "present")
    assert await _contents(db_pool, "m-ins") == ["already here"]


@pytest.mark.asyncio
async def test_no_match_inserts(store, db_pool, clean_hermes_test_db):
    out = await store.replace_memory_entries("default", "m-new", "nothing", "fresh fact", VEC)
    assert (out.updated, out.matched, out.result) == (0, 0, "inserted")
    assert await _contents(db_pool, "m-new") == ["fresh fact"]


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
