"""Adversarial cross-owner leakage suite (isolation matrix, HERMES_MEMORY_SPEC §11).

Hypothesis seeds two owners (``alice`` and ``bob``) with overlapping
vocabulary in the same session id, then checks each surface in the
isolation matrix:

- retrieval: ``vector_search`` / ``lexical_search`` scoped to one owner
  never return the other owner's conversation or memory-entry rows;
- ``memory_get``: the other owner's ``<n>`` / ``mem:<n>`` refs come back
  "not found";
- deletes: one owner's ``delete_spans`` / ``remove_memory_entries`` aimed
  at every id and every substring leaves the other owner's rows untouched;
- legacy manifold (noun / semantic_edge / passports): two properties.
  *No direct leak*: an owner's graph paths carry only that owner's
  provenance. *No influence*: an owner's graph paths are the same whether
  or not another owner wrote turns that share nouns, and the same after
  that other owner deletes everything. The second one checks influence
  before the provenance post-filter, not just what survives it.

Properties that fail on current main are kept as **strict xfail** with a
finding id (ISO-F*) recorded in the spec's isolation matrix. Fixing the
behaviour turns CI red until the marker is removed, the same pattern as
the install lifecycle KNOWN_FINDINGS list.

DB-backed: runs under ``pytest --migrate`` against ``hermes_test`` only.
"""
from __future__ import annotations

import json
from dataclasses import dataclass

import pytest
from hypothesis import HealthCheck, example, given, settings
from hypothesis import strategies as st

from hermes_librarian.config import HermesLibrarianConfig
from hermes_librarian.embed import vec_to_literal
from hermes_librarian.walk import parse_embedding
from tests.property.test_passport_isolation import (
    _make_provider,
    _reset_property_example,
)

pytestmark = [pytest.mark.store, pytest.mark.integration]

ALICE = "iso-alice"
BOB = "iso-bob"
SESSION = "default"  # both owners land in the fallback session id
LABELS = ("RateLimiter", "VectorRouter", "TokenBudget", "QueryPlanner", "MemoryGraph", "CachePolicy")
WORDS = ("budget", "router", "planner", "cache", "graph", "token", "limit", "vector")

SETTINGS = settings(
    max_examples=10,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)


# --------------------------------------------------------------------------- strategies

label_sets = st.lists(st.sampled_from(LABELS), min_size=2, max_size=4, unique=True)
# A turn = the nouns it mentions (backticked, so the manifold extracts them).
turn_plans = st.lists(label_sets, min_size=1, max_size=3)
phrases = st.lists(st.sampled_from(WORDS), min_size=2, max_size=5).map(" ".join)


def _content(labels: list[str], owner: str, index: int) -> str:
    # Owner-neutral text: both owners can write byte-identical turns.
    return " connects to ".join(f"`{label}`" for label in labels) + f" (note {index})"


async def _write_turns(provider, owner: str, plan: list[list[str]]) -> list[int]:
    ids: list[int] = []
    previous = None
    for index, labels in enumerate(plan):
        await provider._awrite_item(
            {
                "type": "turn",
                "session_id": SESSION,
                "role": "user" if index % 2 == 0 else "assistant",
                "content": _content(labels, owner, index),
                "previous_conversation_id": previous,
            }
        )
        previous = provider._last_turn_id[SESSION]
        ids.append(previous)
    return ids


def _provider(store, owner: str):
    provider = _make_provider(store)
    provider._agent_identity = owner
    provider._session_id = SESSION
    return provider


async def _owner_of(db_pool) -> dict[int, str]:
    async with db_pool.acquire() as conn:
        rows = await conn.fetch("SELECT id, agent_identity FROM conversations")
    return {int(r["id"]): str(r["agent_identity"]) for r in rows}


# --------------------------------------------------------------------------- retrieval


@given(alice_plan=turn_plans, bob_plan=turn_plans, query=phrases, notes=st.lists(phrases, min_size=1, max_size=3, unique=True))
@SETTINGS
@pytest.mark.asyncio
async def test_retrieval_never_returns_the_other_owners_rows(
    alice_plan, bob_plan, query, notes, db_pool, store, clean_hermes_test_db,
) -> None:
    await _reset_property_example(db_pool)
    alice, bob = _provider(store, ALICE), _provider(store, BOB)
    await _write_turns(alice, ALICE, alice_plan)
    await _write_turns(bob, BOB, bob_plan)
    mem_owner: dict[str, str] = {}
    async with db_pool.acquire() as conn:
        for owner in (ALICE, BOB):
            for note in notes:  # identical text for both owners: worst case for dedupe/ANN ties
                vec = vec_to_literal(await alice.embedder.embed_text(note))
                mid = await conn.fetchval(
                    "INSERT INTO memory_entries (agent_identity, target, content, embedding) "
                    "VALUES ($1, 'memory', $2, $3::vector) RETURNING id",
                    owner, f"{note} {owner}", vec,
                )
                mem_owner[str(mid)] = owner
    conv_owner = await _owner_of(db_pool)
    q_vec = vec_to_literal(await alice.embedder.embed_text(query, as_query=True))

    for owner in (ALICE, BOB):
        hits = await store.vector_search(q_vec, 64, agent_identity=owner)
        hits += await store.lexical_search(query, 64, agent_identity=owner, match="any")
        for hit in hits:
            if hit["src"] == "conversation":
                assert conv_owner[int(hit["id"])] == owner, hit
            elif hit["src"] == "memory_entry":
                assert mem_owner[str(hit["id"])] == owner, hit
            else:
                assert hit["src"] == "doc_chunk"  # shared by design (matrix row "Documents")


# --------------------------------------------------------------------------- memory_get


@given(alice_plan=turn_plans, bob_plan=turn_plans, note=phrases)
@SETTINGS
@pytest.mark.asyncio
async def test_memory_get_refuses_the_other_owners_refs(
    alice_plan, bob_plan, note, db_pool, store, clean_hermes_test_db,
) -> None:
    await _reset_property_example(db_pool)
    alice, bob = _provider(store, ALICE), _provider(store, BOB)
    alice_turns = await _write_turns(alice, ALICE, alice_plan)
    bob_turns = await _write_turns(bob, BOB, bob_plan)
    async with db_pool.acquire() as conn:
        alice_mem = await conn.fetchval(
            "INSERT INTO memory_entries (agent_identity, target, content) "
            "VALUES ($1, 'memory', $2) RETURNING id", ALICE, f"alice secret {note}",
        )
    bob.config = HermesLibrarianConfig()  # memory_get reads max_tokens
    foreign = [str(t) for t in alice_turns] + [f"mem:{alice_mem}"]

    payload = json.loads(await bob._amemory_get(foreign))
    assert payload.get("result") == "no matches", payload
    assert set(payload["not_found_or_invalid"]) == set(foreign)
    assert all(v == "not found" for v in payload["not_found_or_invalid"].values())
    own = json.loads(await bob._amemory_get([str(t) for t in bob_turns]))
    assert "not_found_or_invalid" not in own  # control: the owner can fetch its own refs


# --------------------------------------------------------------------------- deletes


@given(alice_plan=turn_plans, bob_plan=turn_plans, needle=st.sampled_from(WORDS + ("", "alice", "note")))
@SETTINGS
@pytest.mark.asyncio
async def test_one_owners_deletes_leave_the_other_owner_intact(
    alice_plan, bob_plan, needle, db_pool, store, clean_hermes_test_db,
) -> None:
    await _reset_property_example(db_pool)
    alice, bob = _provider(store, ALICE), _provider(store, BOB)
    alice_turns = await _write_turns(alice, ALICE, alice_plan)
    bob_turns = await _write_turns(bob, BOB, bob_plan)
    async with db_pool.acquire() as conn:
        await conn.execute(
            "INSERT INTO memory_entries (agent_identity, target, content) VALUES "
            "($1, 'memory', $2)", ALICE, f"alice note {needle} budget router",
        )

    async def alice_snapshot():
        async with db_pool.acquire() as conn:
            conv = await conn.fetch(
                "SELECT id, content FROM conversations WHERE agent_identity = $1 ORDER BY id", ALICE)
            mem = await conn.fetch(
                "SELECT id, content FROM memory_entries WHERE agent_identity = $1 ORDER BY id", ALICE)
            passports = await conn.fetch(
                "SELECT noun_id, chunk_id FROM memory_chunk_nodes WHERE chunk_id = ANY($1::text[]) "
                "ORDER BY noun_id, chunk_id", [f"conv_{t}" for t in alice_turns])
        return [list(map(dict, conv)), list(map(dict, mem)), list(map(dict, passports))]

    before = await alice_snapshot()
    deleted = await store.delete_spans(BOB, alice_turns + bob_turns)
    await store.remove_memory_entries(BOB, "memory", needle)
    assert deleted == len(bob_turns)
    assert await alice_snapshot() == before


# --------------------------------------------------------------------------- legacy manifold


@dataclass(frozen=True)
class World:
    alice_plan: list
    bob_plan: list
    bob_deletes: bool = False


async def _alice_paths(db_pool, store, world: World) -> tuple[list[dict], dict[int, str]]:
    """Build one world from empty, return alice's graph paths for her first turn."""
    await _reset_property_example(db_pool)
    alice = _provider(store, ALICE)
    alice_turns = await _write_turns(alice, ALICE, world.alice_plan)  # alice first: same ids in every world
    if world.bob_plan:
        bob = _provider(store, BOB)
        bob_turns = await _write_turns(bob, BOB, world.bob_plan)
        if world.bob_deletes:
            await store.delete_spans(BOB, bob_turns)
    async with db_pool.acquire() as conn:
        row = await conn.fetchrow("SELECT embedding FROM conversations WHERE id = $1", alice_turns[0])
        # Non-vacuity: every plan turn names >= 2 nouns, so the manifold must have edges.
        assert await conn.fetchval("SELECT count(*) FROM semantic_edge") > 0
    q_vec = parse_embedding(row["embedding"])
    seeds = await store.vector_search(vec_to_literal(q_vec), 8, agent_identity=ALICE)
    paths = await alice._expand_paths(seeds, q_vec=q_vec)
    return paths, await _owner_of(db_pool)


def _view(paths: list[dict], *, scores: bool) -> list[tuple]:
    out = []
    for p in paths:
        key = (p["from_name"], p["to_name"], p["hop"], p["turn_id"], tuple(p["provenance_turns"]))
        out.append(key + ((round(p["score"], 6), round(p["weight"], 6)) if scores else ()))
    return sorted(out)


@given(alice_plan=turn_plans, bob_plan=turn_plans)
@SETTINGS
@pytest.mark.asyncio
async def test_graph_paths_carry_only_the_owners_provenance(
    alice_plan, bob_plan, db_pool, store, clean_hermes_test_db,
) -> None:
    """No direct leak: what survives the post-filter is the owner's own."""
    paths, owner_of = await _alice_paths(db_pool, store, World(alice_plan, bob_plan))
    alice_labels = {label for labels in alice_plan for label in labels}
    for p in paths:
        assert p["provenance_turns"], p
        assert all(owner_of[int(t)] == ALICE for t in p["provenance_turns"]), p
        assert owner_of[int(p["turn_id"])] == ALICE, p
        assert {p["from_name"], p["to_name"]} <= alice_labels, p


def _scores(paths: list[dict]) -> dict[tuple, tuple]:
    return {k[:5]: k[5:] for k in _view(paths, scores=True)}


# Pinned minimal counterexample: the strict xfail must fail on every run, not only when
# Hypothesis happens to find it, or CI would flap.
@example(alice_plan=[["RateLimiter", "VectorRouter"]], bob_plan=[["VectorRouter", "RateLimiter"]])
@given(alice_plan=turn_plans, bob_plan=turn_plans)
@SETTINGS
@pytest.mark.asyncio
@pytest.mark.xfail(
    strict=True,
    reason="ISO-F1: the walk traverses every owner's semantic_edge before the "
    "provenance post-filter, so an owner can reach (and keep) a hop-2 path only "
    "through another owner's hop-1 edge. Minimal case: alice writes A->B, bob "
    "writes B->A; alice gains a hop-2 A->B path (HERMES_MEMORY_SPEC §11).",
)
async def test_graph_path_set_does_not_depend_on_another_owner(
    alice_plan, bob_plan, db_pool, store, clean_hermes_test_db,
) -> None:
    alone, _ = await _alice_paths(db_pool, store, World(alice_plan, []))
    shared, _ = await _alice_paths(db_pool, store, World(alice_plan, bob_plan))
    assert _view(shared, scores=False) == _view(alone, scores=False)


# Pinned minimal counterexample: the strict xfail must fail on every run, not only when
# Hypothesis happens to find it, or CI would flap.
@example(alice_plan=[["RateLimiter", "VectorRouter"]], bob_plan=[["RateLimiter", "VectorRouter"]])
@given(alice_plan=turn_plans, bob_plan=turn_plans)
@SETTINGS
@pytest.mark.asyncio
@pytest.mark.xfail(
    strict=True,
    reason="ISO-F2: semantic_edge.magnitude is one shared counter per noun pair, "
    "so another owner's turns raise the weight and beam score of an owner's own "
    "paths (HERMES_MEMORY_SPEC §11).",
)
async def test_graph_path_scores_do_not_depend_on_another_owner(
    alice_plan, bob_plan, db_pool, store, clean_hermes_test_db,
) -> None:
    alone = _scores((await _alice_paths(db_pool, store, World(alice_plan, [])))[0])
    shared = _scores((await _alice_paths(db_pool, store, World(alice_plan, bob_plan)))[0])
    common = alone.keys() & shared.keys()
    assert {k: shared[k] for k in common} == {k: alone[k] for k in common}


# Pinned minimal counterexample: the strict xfail must fail on every run, not only when
# Hypothesis happens to find it, or CI would flap.
@example(alice_plan=[["RateLimiter", "VectorRouter"]], bob_plan=[["RateLimiter", "VectorRouter"]])
@given(alice_plan=turn_plans, bob_plan=turn_plans)
@SETTINGS
@pytest.mark.asyncio
@pytest.mark.xfail(
    strict=True,
    reason="ISO-F3: delete_spans removes passports but not the deleted turns' "
    "contribution to semantic_edge (magnitude, last_active_turn, "
    "provenance_turns), so another owner's deleted turns keep changing "
    "an owner's graph paths (HERMES_MEMORY_SPEC §11).",
)
async def test_graph_paths_forget_another_owners_deleted_turns(
    alice_plan, bob_plan, db_pool, store, clean_hermes_test_db,
) -> None:
    alone, _ = await _alice_paths(db_pool, store, World(alice_plan, []))
    after_delete, _ = await _alice_paths(db_pool, store, World(alice_plan, bob_plan, bob_deletes=True))
    assert _view(after_delete, scores=True) == _view(alone, scores=True)
