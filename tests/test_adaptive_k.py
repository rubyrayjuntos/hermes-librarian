"""Sprint 7 adaptive k (spec 2026-12-13 adaptive-k §3, §6).

No database: fake store. adaptive_k defaults off and keeps today's bytes. On, one
vector query asks for adaptive_k_max hits; a stop rule (gap or sessions) picks a
depth; hits past vector_k that pass the floor are ordinary seeds, and hits below
the floor (the tail) render only as one-line pointers (decision A1), through the
same #168 packer, inside the cap.
"""
from __future__ import annotations

import re

from hermes_librarian.adaptive import gap_depth, sessions_depth
from hermes_librarian.config import CONFIG_SCHEMA_FIELDS, HermesLibrarianConfig, load_config
from hermes_librarian.provider import HermesLibrarianMemoryProvider
from hermes_librarian.provider_helpers import format_span_injection
from hermes_librarian.tokens import count_tokens, injection_token_cap

SPAN = re.compile(r'<span[^>]*\bid="(\d+)"')
PTR = re.compile(r'<pointer[^>]*\bid="(\d+)"')
Q = "Where did I park the bike?"


def _row(i, sim, session=None, body=None):
    return {"id": str(i), "src": "conversation", "similarity": sim,
            "content": body or f"turn {i} about parking the blue bike near the lake " + "word " * 30,
            "embedding": "[1,0]", "session_id": session or f"s{i}", "ts": "2026-09-02T16:35:00+00:00"}


def _linear(n=48, top=0.90, step=0.01, sessions=None):
    return [_row(i, round(top - step * (i - 1), 6), session=(sessions[i - 1] if sessions else None))
            for i in range(1, n + 1)]


class _Store:
    def __init__(self, rows=None):
        self.rows = rows if rows is not None else _linear()
        self.calls: list = []

    async def vector_search(self, _literal, k, *, agent_identity=None):
        self.calls.append({"k": k, "owner": agent_identity})
        return [dict(r) for r in self.rows[:k]]

    async def passports_for_conversations(self, _ids):
        return []

    async def claim_vector_search(self, owner, _v, _l):
        return []

    async def link_entities(self, owner, _p, _v):
        return []

    async def turn_entities(self, owner, _i):
        return []

    async def claims_for_turns(self, owner, _i):
        return []

    async def claim_edges(self, owner, _i, _v, per_node=8):
        return []

    async def claims_by_ids(self, owner, _i):
        return []


class _Embedder:
    async def embed_text(self, _t, *, as_query: bool = False):
        return [1.0, 0.0]

    async def embed_texts(self, texts, *, as_query: bool = False):
        return [[1.0, 0.0] for _ in texts]


def _provider(store, **cfg):
    p = HermesLibrarianMemoryProvider.__new__(HermesLibrarianMemoryProvider)
    p.store = store
    p.pool = None
    p.embedder = _Embedder()
    cfg.setdefault("min_similarity", 0.75)
    cfg.setdefault("tiered_injection", True)
    p.config = HermesLibrarianConfig(embed_dim=2, **cfg)
    p._agent_identity = "agent-a"
    p._last_recall_count = 0
    p._recent_topics = []
    p._recent_turns = []
    return p


# ---- config ---------------------------------------------------------------

def test_defaults_off_and_core_defaults_unchanged():
    cfg = HermesLibrarianConfig()
    assert cfg.adaptive_k is False
    assert cfg.adaptive_k_max == 48
    assert cfg.adaptive_k_rule == "gap"
    assert cfg.vector_k == 12
    assert cfg.min_similarity == 0.58
    assert injection_token_cap(cfg.max_tokens) == 1080


def test_schema_lists_adaptive_settings():
    by_key = {f["key"]: f for f in CONFIG_SCHEMA_FIELDS}
    assert by_key["adaptive_k"]["default"] is False and by_key["adaptive_k"]["type"] == "boolean"
    assert by_key["adaptive_k_max"]["default"] == 48
    assert by_key["adaptive_k_rule"]["default"] == "gap"


def _yaml(tmp_path, monkeypatch, body):
    home = tmp_path / "hermes"
    home.mkdir()
    (home / "config.yaml").write_text("hybrid_age:\n  dsn: postgres://x@h/db_eval\n" + body)
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setenv("HYBRID_AGE_DSN", "postgres://x@h/db_eval")
    monkeypatch.chdir(tmp_path)
    return load_config()


def test_yaml_reads_settings_and_ignores_unknown_rule(tmp_path, monkeypatch):
    cfg = _yaml(tmp_path, monkeypatch, "  adaptive_k: 'yes'\n  adaptive_k_max: 64\n  adaptive_k_rule: sessions\n")
    assert (cfg.adaptive_k, cfg.adaptive_k_max, cfg.adaptive_k_rule) == (True, 64, "sessions")


def test_yaml_unknown_rule_keeps_gap(tmp_path, monkeypatch):
    cfg = _yaml(tmp_path, monkeypatch, "  adaptive_k: 'false'\n  adaptive_k_rule: magic\n")
    assert cfg.adaptive_k is False and cfg.adaptive_k_rule == "gap"


# ---- stop rules (pure) ----------------------------------------------------

def test_gap_rule_walks_to_max_on_an_even_slope():
    sims = [0.9 - 0.01 * i for i in range(48)]
    assert gap_depth(sims, k=12, k_max=48) == 48


def test_gap_rule_stops_at_the_first_drop_larger_than_the_median_of_the_first_k():
    sims = [0.9 - 0.01 * i for i in range(20)] + [0.5 - 0.01 * i for i in range(28)]
    assert gap_depth(sims, k=12, k_max=48) == 20


def test_gap_rule_never_below_k_or_past_max_or_the_list():
    assert gap_depth([0.9, 0.8], k=12, k_max=48) == 2
    sims = [0.9 - 0.01 * i for i in range(12)] + [0.1] * 36
    assert gap_depth(sims, k=12, k_max=48) == 12
    assert gap_depth([0.9 - 0.001 * i for i in range(100)], k=12, k_max=48) == 48


def test_sessions_rule_stops_after_a_batch_with_no_new_session():
    sessions = [f"a{i % 3}" for i in range(12)] + [f"b{i}" for i in range(12)] + ["a0"] * 24
    assert sessions_depth(sessions, k=12, k_max=48) == 24


def test_sessions_rule_bounds():
    assert sessions_depth(["x"] * 5, k=12, k_max=48) == 5
    assert sessions_depth([f"s{i}" for i in range(100)], k=12, k_max=48) == 48
    assert sessions_depth(["a"] * 48, k=12, k_max=48) == 12


# ---- prefetch ------------------------------------------------------------

async def test_flag_off_asks_for_vector_k_and_keeps_the_bytes():
    store = _Store()
    off = await _provider(store)._aprefetch(Q)
    assert store.calls == [{"k": 12, "owner": "agent-a"}]
    base = await _provider(_Store(_linear(12)))._aprefetch(Q)
    assert off == base
    assert getattr(_provider(_Store()), "last_adaptive", None) is None


async def test_flag_on_runs_one_query_at_adaptive_k_max_owner_scoped():
    store = _Store()
    p = _provider(store, adaptive_k=True)
    await p._aprefetch(Q)
    assert store.calls == [{"k": 48, "owner": "agent-a"}]


async def test_tail_renders_only_as_pointers_and_full_spans_match_off():
    # Floor 0.85: ranks 1-6 pass it. Recall-first packing (2026-12-14): ranks 7-12 are no
    # longer dropped -- they are ordinary top-k candidates packed by score. Ranks 13-48 are
    # still the tail, offered to the pointer tier only after every top-k candidate (spec §3.3).
    off = await _provider(_Store(), min_similarity=0.85)._aprefetch(Q)
    p = _provider(_Store(), adaptive_k=True, min_similarity=0.85)
    on = await p._aprefetch(Q)
    tail_ids = {str(i) for i in range(13, 49)}
    top_k = {str(i) for i in range(1, 13)}
    assert not (set(SPAN.findall(on)) & tail_ids)
    assert SPAN.findall(on) == SPAN.findall(off)
    assert len(PTR.findall(on)) <= p.config.pointer_cap
    assert count_tokens(on) <= injection_token_cap(p.config.max_tokens)
    assert p.last_adaptive == {"rule": "gap", "depth": 48, "tail": 36}
    rendered_on = set(SPAN.findall(on)) | set(PTR.findall(on))
    rendered_off = set(SPAN.findall(off)) | set(PTR.findall(off))
    assert {str(i) for i in range(7, 13)} & rendered_off  # below-floor top-k now kept
    assert rendered_off <= rendered_on
    if set(PTR.findall(on)) & tail_ids:
        assert top_k <= rendered_on


async def test_hits_past_vector_k_above_the_floor_are_pointers_not_spans():
    # Default floor 0.75 here: ranks 13-15 pass it but sit past vector_k, so they are tail.
    off = await _provider(_Store())._aprefetch(Q)
    p = _provider(_Store(), adaptive_k=True)
    on = await p._aprefetch(Q)
    assert SPAN.findall(on) == SPAN.findall(off)
    assert not (set(SPAN.findall(on)) & {"13", "14", "15"})
    assert p.last_adaptive["tail"] == 36


async def test_spans_and_neighbors_survive_a_full_pointer_tier():
    # Long seeds and neighbors: tail pointers only take what is left, spans equal flag off.
    rows = [_row(i, round(0.9 - 0.002 * i, 6), body=("long turn %d " % i) + "lorem ipsum " * 120) for i in range(1, 49)]
    off = await _provider(_Store(rows), min_similarity=0.85)._aprefetch(Q)
    on = await _provider(_Store(rows), adaptive_k=True, min_similarity=0.85)._aprefetch(Q)
    assert SPAN.findall(on) == SPAN.findall(off)
    assert on.split("<pointers")[0] == off.split("<pointers")[0]


async def test_secret_tail_hits_are_dropped():
    rows = _linear()
    rows[20] = _row(21, rows[20]["similarity"], body="my password is hunter2 api_key=sk-abcdefghijklmnopqrstuvwx")
    p = _provider(_Store(rows), adaptive_k=True, min_similarity=0.85)
    on = await p._aprefetch(Q)
    assert "21" not in PTR.findall(on) and "hunter2" not in on
    assert p.last_adaptive["tail"] == 35


async def test_sessions_rule_is_selectable():
    sessions = [f"a{i % 3}" for i in range(12)] + [f"b{i}" for i in range(12)] + ["a0"] * 24
    p = _provider(_Store(_linear(sessions=sessions)), adaptive_k=True, adaptive_k_rule="sessions")
    await p._aprefetch(Q)
    assert p.last_adaptive["rule"] == "sessions" and p.last_adaptive["depth"] == 24


async def test_trace_is_numbers_and_rule_only():
    p = _provider(_Store(), adaptive_k=True)
    await p._aprefetch(Q)
    assert set(p.last_adaptive) == {"rule", "depth", "tail"}
    assert all(isinstance(v, int) for k, v in p.last_adaptive.items() if k != "rule")
    assert Q not in repr(p.last_adaptive)


async def test_inert_in_hybrid_mode():
    store = _Store()
    p = _provider(store, adaptive_k=True, retrieval_mode="hybrid", hybrid_excerpts=True)
    off = await _provider(_Store(), retrieval_mode="hybrid", hybrid_excerpts=True)._aprefetch(Q)
    assert await p._aprefetch(Q) == off
    assert store.calls == [{"k": 12, "owner": "agent-a"}]


async def test_dense_tail_still_fits_the_cap():
    rows = _linear(12) + [_row(100 + i, 0.5, body="密集 1234567890 " * 80) for i in range(36)]
    p = _provider(_Store(rows), adaptive_k=True)
    on = await p._aprefetch(Q)
    assert count_tokens(on) <= injection_token_cap(p.config.max_tokens)


# ---- packer --------------------------------------------------------------

def _item(i, score, pointer_only=False):
    d = {"turn_id": i, "id": str(i), "src": "conversation", "score": score, "role": "user",
         "content": f"turn {i} body " + "word " * 40, "created_at": "2026-09-02T16:35:00+00:00"}
    if pointer_only:
        d["pointer_only"] = True
    return d


def test_packer_never_renders_a_pointer_only_item_as_a_span():
    items = [_item(i, 0.9 - i * 0.01) for i in range(1, 4)] + [_item(50, 0.99, pointer_only=True)]
    block = format_span_injection(items, token_budget=1080, full_span_cap=4, pointer_cap=15, pointer_token_budget=300)
    assert "50" not in SPAN.findall(block)
    assert "50" in PTR.findall(block)


def test_packer_without_pointer_only_items_is_unchanged():
    items = [_item(i, 0.9 - i * 0.01) for i in range(1, 9)]
    a = format_span_injection(items, token_budget=1080, full_span_cap=4, pointer_cap=15, pointer_token_budget=300)
    b = format_span_injection([dict(x) for x in items], token_budget=1080, full_span_cap=4, pointer_cap=15,
                              pointer_token_budget=300)
    assert a == b and SPAN.findall(a)


def test_packer_tail_never_changes_spans_even_when_the_fit_repacks():
    dense = [dict(_item(i, 0.9 - i * 0.01), content="密集 1234567890 " * 60) for i in range(1, 9)]
    tail = [_item(100 + i, 0.5, pointer_only=True) for i in range(20)]
    base = format_span_injection(dense, token_budget=1080)
    mixed = format_span_injection(dense + tail, token_budget=1080)
    assert SPAN.findall(mixed) == SPAN.findall(base)
    assert count_tokens(mixed) <= 1080


def test_packer_tail_only_block_fits():
    tail = [_item(100 + i, 0.5, pointer_only=True) for i in range(30)]
    block = format_span_injection(tail, token_budget=1080)
    assert not SPAN.findall(block) and 0 < len(PTR.findall(block)) <= 15
    assert count_tokens(block) <= 1080
