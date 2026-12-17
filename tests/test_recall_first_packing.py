"""Recall-first packing (Ray, 2026-12-14): min_similarity is no longer a hard reject on the
vector-mode served paths. The top-k hits are packed by score into the real-token budget (#168);
a low-similarity hit is dropped only when the budget runs out, never for its score alone.
Hybrid mode is unchanged (its seeds keep the floor).
"""
import json

from hermes_librarian.config import HermesLibrarianConfig
from castellan_hermes.provider import HermesLibrarianMemoryProvider
from hermes_librarian.tokens import count_tokens, injection_token_cap

OWNER = "agent-a"


def _row(i, sim, text=None):
    return {"id": str(i), "src": "conversation", "similarity": sim,
            "content": text if text is not None else f"turn number {i} about the trip to Lisbon",
            "embedding": "[1,0]", "session_id": f"{OWNER}:s{i}", "ts": "2026-09-02T16:35:00+00:00"}


class _Store:
    def __init__(self, rows):
        self.rows = rows
        self.calls = []

    async def vector_search(self, _literal, k, *, agent_identity=None):
        self.calls.append((k, agent_identity))
        return list(self.rows)[:k]

    async def passports_for_conversations(self, _conv_ids):
        return []


class _Embedder:
    async def embed_text(self, _text, *, as_query: bool = False):
        return [1.0, 0.0]


def _provider(rows, **cfg):
    p = HermesLibrarianMemoryProvider.__new__(HermesLibrarianMemoryProvider)
    p.store = _Store(rows)
    p.pool = None
    p.embedder = _Embedder()
    p.config = HermesLibrarianConfig(embed_dim=2, **cfg)
    p._agent_identity = OWNER
    p._last_recall_count = 0
    p._recent_topics = []
    p._recent_turns = []
    return p


def _spans(block, ids):
    return {i for i in ids if f'<span id="{i}"' in block}


def _pointers(block, ids):
    return {i for i in ids if f'<pointer id="{i}"' in block}


async def test_a_below_floor_top_k_hit_is_packed_when_the_budget_allows():
    p = _provider([_row(1, 0.90), _row(2, 0.40)])
    assert p.config.min_similarity == 0.58  # the default is unchanged; it no longer deletes hits
    block = await p._aprefetch("Lisbon trip")
    assert _spans(block, [1, 2]) == {1, 2}


async def test_the_empty_block_case_now_gets_the_top_k():
    p = _provider([_row(1, 0.41), _row(2, 0.37)])
    block = await p._aprefetch("Lisbon trip")
    assert block.strip()
    assert _spans(block, [1, 2]) == {1, 2}


async def test_packing_order_is_by_score_not_by_the_floor():
    rows = [_row(3, 0.30), _row(1, 0.52), _row(2, 0.47), _row(4, 0.20)]
    p = _provider(rows, tiered_injection=True, full_span_cap=2, pointer_cap=10)
    block = await p._aprefetch("Lisbon trip")
    assert _spans(block, [1, 2, 3, 4]) == {1, 2}
    assert _pointers(block, [1, 2, 3, 4]) == {3, 4}


async def test_the_real_token_cap_still_binds_with_every_top_k_hit_kept():
    long = "Lisbon " + "tram tile pastel " * 400
    rows = [_row(i, 0.5 - i * 0.01, long) for i in range(1, 13)]
    p = _provider(rows, vector_k=12)
    block = await p._aprefetch("Lisbon trip")
    assert block.strip()
    assert count_tokens(block) <= injection_token_cap(p.config.max_tokens)


async def test_owner_scope_and_secret_filter_still_hold_below_the_floor():
    rows = [_row(1, 0.45), _row(2, 0.44, "my api_key for the Lisbon booking is hidden")]
    p = _provider(rows)
    block = await p._aprefetch("Lisbon trip")
    assert p.store.calls and all(owner == OWNER for _k, owner in p.store.calls)
    assert _spans(block, [1]) == {1}
    assert 'id="2"' not in block and "api_key" not in block


async def test_memory_search_returns_below_floor_hits_with_the_same_filters():
    rows = [_row(1, 0.45), _row(2, 0.44, "the password for Lisbon is hidden")]
    p = _provider(rows)
    out = json.loads(await p._amemory_search("Lisbon trip", 5))
    text = json.dumps(out)
    assert 'id=\\"1\\"' in text or '"1"' in text
    assert "password" not in text
    assert all(owner == OWNER for _k, owner in p.store.calls)


async def test_hybrid_mode_keeps_the_floor_on_its_seeds(monkeypatch):
    seen = {}

    async def fake_retrieve_hybrid(store, owner, query, literal, kept_seeds, **kw):
        seen["ids"] = [s["id"] for s in kept_seeds]
        return {"facts": [], "paths": []}

    import castellan_hermes.retrieve_hybrid as rh
    monkeypatch.setattr(rh, "retrieve_hybrid", fake_retrieve_hybrid)
    p = _provider([_row(1, 0.90), _row(2, 0.40)], retrieval_mode="hybrid")
    await p._aprefetch("Lisbon trip")
    assert seen["ids"] == ["1"]
