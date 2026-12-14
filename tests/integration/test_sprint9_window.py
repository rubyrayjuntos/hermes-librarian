"""Sprint 9: owner-scoped session windows (SQL control and flower edges), read-only."""
from __future__ import annotations

import pytest

pytestmark = [pytest.mark.store, pytest.mark.integration]
SESSION = "s9-window"


async def _chain(store, owner_turns):
    """Insert turns, then write Turn vertices and NEXT edges in insert order per owner."""
    await store.ensure_flower_labels()
    ids: dict[str, list[int]] = {}
    for owner, role, text in owner_turns:
        cid = await store.insert_turn(SESSION, owner, role, text, None)
        ids.setdefault(owner, []).append(cid)
    for owner, chain in ids.items():
        vids = []
        for cid in chain:
            v = await store.merge_vertices_batched(
                [("Turn", {"name": f"turn_{cid}", "turn_id": int(cid), "session_id": SESSION})])
            vids.append(int(v[0]))
        edges = [("NEXT", a, b) for a, b in zip(vids, vids[1:])]
        if edges:
            await store.merge_edges_batched(edges, edge_props={e: {"weight": 1.0} for e in edges})
    return ids


def _turns():
    rows = []
    for i in range(6):
        rows.append(("alice", "user" if i % 2 == 0 else "assistant", f"alice turn number {i} about her garden"))
        rows.append(("bob", "user", f"bob turn {i} about his car"))
    return rows


@pytest.mark.asyncio
async def test_sql_window_radius_two_stays_in_owner(store, clean_hermes_test_db) -> None:
    ids = await _chain(store, _turns())
    a = ids["alice"]
    out = await store.conversations_window([a[2]], 2, None, agent_identity="alice")
    got = {r["turn_id"]: r["dist"] for r in out[a[2]]}
    assert got == {a[0]: 2, a[1]: 1, a[3]: 1, a[4]: 2}
    assert not set(got) & set(ids["bob"])


@pytest.mark.asyncio
async def test_flower_window_matches_the_sql_window(store, clean_hermes_test_db) -> None:
    ids = await _chain(store, _turns())
    a = ids["alice"]
    flower = await store.flower_window([a[2], a[5]], 2, None, agent_identity="alice")
    sql = await store.conversations_window([a[2], a[5]], 2, None, agent_identity="alice")
    for seed in (a[2], a[5]):
        assert {(r["turn_id"], r["dist"]) for r in flower[seed]} == {(r["turn_id"], r["dist"]) for r in sql[seed]}
    one = await store.flower_window([a[2]], 1, None, agent_identity="alice")
    assert {r["turn_id"] for r in one[a[2]]} == {a[1], a[3]}


@pytest.mark.asyncio
async def test_flower_window_drops_other_owners(store, clean_hermes_test_db) -> None:
    ids = await _chain(store, _turns())
    b = ids["bob"]
    assert await store.flower_window([b[2]], 2, None, agent_identity="alice") == {}
    assert await store.conversations_window([b[2]], 2, None, agent_identity="alice") == {}
