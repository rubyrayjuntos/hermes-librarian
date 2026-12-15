"""Sprint 5 lexical arm against a migrated hermes_test (spec 2026-12-03 §5).

Owner isolation, the rare-token-under-min_similarity exit row, the V27 index
being used, and no query text written anywhere by the lexical path.
"""
from __future__ import annotations

import pytest

from hermes_librarian.config import HermesLibrarianConfig
from hermes_librarian.embed import vec_to_literal
from hermes_librarian.provider import HermesLibrarianMemoryProvider

pytestmark = [pytest.mark.store, pytest.mark.integration]

DIM = 768
SESSION = "lex-shared-session"


def _unit(axis: int) -> list[float]:
    v = [0.0] * DIM
    v[axis] = 1.0
    return v


class _AxisEmbedder:
    """Every query embeds on axis 0; seeded turns pick their own axis."""

    async def embed_text(self, _text, *, as_query: bool = False):
        return _unit(0)

    async def embed_texts(self, texts, *, as_query: bool = False):
        return [_unit(0) for _ in texts]


async def _turn(store, owner, content, axis, session=SESSION):
    return await store.insert_turn(session, owner, "user", content, vec_to_literal(_unit(axis)),
                                   metadata={"kind": "interactive"})


def _provider(store, owner, **cfg):
    p = HermesLibrarianMemoryProvider.__new__(HermesLibrarianMemoryProvider)
    p.config = HermesLibrarianConfig(min_similarity=0.5, **cfg)
    p.pool = store.pool
    p.store = store
    p.embedder = _AxisEmbedder()
    p._agent_identity = owner
    p._session_id = owner
    p._last_turn_id = {}
    p._write_queue = None
    p._loop = None
    p._primary_context = True
    p._recent_topics = []
    p._recent_turns = []
    p._max_topics = 8
    p._max_turns = 6
    p._last_recall_count = 0
    return p


async def test_v27_index_exists(store, clean_hermes_test_db):
    async with store.pool.acquire() as conn:
        name = await conn.fetchval("SELECT to_regclass('public.idx_conversations_content_tsv')::text")
    assert name == "idx_conversations_content_tsv"


async def test_lexical_search_is_owner_scoped_with_the_same_session_id(store, clean_hermes_test_db):
    a = await _turn(store, "owner-a", "We rode Space Mountain twice on Tuesday", 5)
    await _turn(store, "owner-b", "Space Mountain was closed when we went", 6)
    hits_a = await store.lexical_search("Space Mountain", 10, agent_identity="owner-a")
    hits_b = await store.lexical_search("Space Mountain", 10, agent_identity="owner-b")
    assert [h["id"] for h in hits_a] == [str(a)]
    assert all(h["id"] != str(a) for h in hits_b)
    assert len(hits_b) == 1
    assert hits_a[0]["src"] == "conversation"


async def test_match_all_needs_every_lexeme_and_any_needs_one(store, clean_hermes_test_db):
    t = await _turn(store, "owner-a", "The Zyzzogeton weevil lives in the garden", 5)
    q = "Where does the Zyzzogeton sleep at night?"
    assert await store.lexical_search(q, 10, agent_identity="owner-a", match="all") == []
    hits = await store.lexical_search(q, 10, agent_identity="owner-a", match="any")
    assert [h["id"] for h in hits] == [str(t)]


async def test_lexical_similarity_comes_from_the_query_vector(store, clean_hermes_test_db):
    await _turn(store, "owner-a", "Zyzzogeton facts", 0)
    hits = await store.lexical_search("Zyzzogeton", 5, agent_identity="owner-a",
                                      vec_literal=vec_to_literal(_unit(0)))
    assert hits and hits[0]["similarity"] == pytest.approx(1.0)
    bare = await store.lexical_search("Zyzzogeton", 5, agent_identity="owner-a")
    assert bare[0]["similarity"] is None


async def test_stopword_only_query_returns_nothing(store, clean_hermes_test_db):
    await _turn(store, "owner-a", "the and of", 5)
    assert await store.lexical_search("the of and", 5, agent_identity="owner-a") == []
    assert await store.lexical_search("", 5, agent_identity="owner-a", match="any") == []


async def test_rare_token_under_min_similarity_returned_for_that_owner_only(store, clean_hermes_test_db):
    # Near the query on the vector arm (sim 1.0) -> always injected.
    await _turn(store, "owner-a", "General chat about weekend plans and errands", 0, session="lex-a-1")
    # Orthogonal embedding (sim 0.0 < min_similarity 0.5) but carries the rare token.
    # Separate sessions, so neither turn rides in as the other's +-1 neighbor.
    await _turn(store, "owner-a", "I left the Zyzzogeton key under the blue pot", 7, session="lex-a-2")
    await _turn(store, "owner-b", "owner b also mentions a Zyzzogeton spare key", 8, session="lex-b-1")
    await _turn(store, "owner-b", "Owner b small talk", 0, session="lex-b-2")

    query = "Zyzzogeton key"
    off = await _provider(store, "owner-a")._aprefetch(query)
    on = await _provider(store, "owner-a", lexical_arm=True)._aprefetch(query)
    # Recall-first packing (2026-12-14): the vector arm no longer deletes the sim-0.0 hit, so it
    # is packed by score with the arm off too; the lexical arm still finds it, owner-scoped.
    assert "blue pot" in off
    assert "blue pot" in on
    assert "owner b also" not in off
    assert "owner b also" not in on
    other = await _provider(store, "owner-b", lexical_arm=True)._aprefetch(query)
    assert "blue pot" not in other
    assert "owner b also" in other


async def test_lexical_query_uses_the_v27_index(store, clean_hermes_test_db):
    from hermes_librarian.lexical import TSV_EXPR

    async with store.pool.acquire() as conn:
        async with conn.transaction():
            await conn.execute("SET LOCAL enable_seqscan = off")
            plan = await conn.fetch(
                "EXPLAIN SELECT id FROM conversations c WHERE " + TSV_EXPR
                + " @@ plainto_tsquery('english', 'zyzzogeton')")
    text = "\n".join(r[0] for r in plan)
    assert "idx_conversations_content_tsv" in text


async def test_lexical_path_writes_nothing(store, clean_hermes_test_db):
    await _turn(store, "owner-a", "Zyzzogeton key", 7)
    async with store.pool.acquire() as conn:
        before = await conn.fetchval("SELECT count(*) FROM conversations")
    await _provider(store, "owner-a", lexical_arm=True, recency_rrf=True)._aprefetch("Zyzzogeton private phrase")
    async with store.pool.acquire() as conn:
        after = await conn.fetchval("SELECT count(*) FROM conversations")
        shadow = await conn.fetchval("SELECT to_regclass('public.retrieval_shadow')")
        leaked = 0
        if shadow:
            leaked = await conn.fetchval(
                "SELECT count(*) FROM retrieval_shadow WHERE row_to_json(retrieval_shadow)::text ILIKE '%private phrase%'")
    assert before == after
    assert leaked == 0
