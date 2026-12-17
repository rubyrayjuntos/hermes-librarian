"""Sprint 9 arms behind default-off config: wider session window (SQL or flower), pointer
promotion, and a match-centred span window. Defaults reproduce recall-first main exactly."""
import re

from hermes_librarian.config import HermesLibrarianConfig
from castellan_hermes.provider import HermesLibrarianMemoryProvider
from castellan_hermes.provider_helpers import (
    _pack_span_injection,
    format_span_injection,
    match_window,
)

FULL = re.compile(r'<span id="(\d+)"(?![^>]*neighbor="true")')
NEIGH = re.compile(r'<span id="(\d+)"[^>]*neighbor="true"')
PTR = re.compile(r'<pointer id="(\d+)"')
OWNER = "agent-a"


def test_defaults_are_off_except_span_window_match():
    c = HermesLibrarianConfig()
    assert (c.neighbor_radius, c.neighbor_source, c.pointer_promote, c.span_window) == (1, "sql", False, "match")


# -- match window ---------------------------------------------------------------------------

def test_match_window_centres_on_query_terms_past_the_head():
    text = "intro " * 150 + "the Lisbon tram number is 28 and it climbs to Alfama" + " outro" * 50
    start, body = match_window(text, "Which Lisbon tram climbs to Alfama?", 600)
    assert start > 0 and "Lisbon tram number is 28" in body and len(body) <= 600


def test_match_window_without_a_match_is_the_head():
    text = "alpha " * 200
    assert match_window(text, "zebra quokka", 600) == (0, text[:600])
    assert match_window("short text about Lisbon", "Lisbon", 600) == (0, "short text about Lisbon")


def _items(n=3, session=None, role="user", body=None):
    return [{"turn_id": i, "id": str(i), "src": "conversation", "score": 0.9 - i * 0.01, "role": role,
             "speaker": role, "content": body or (f"turn {i} " + "intro " * 150 + "Lisbon tram 28 Alfama"),
             "created_at": "2026-09-02T16:35:00+00:00", "session_id": session or f"s{i}"} for i in range(1, n + 1)]


def test_span_window_match_renders_the_matched_window_and_head_is_unchanged():
    head = format_span_injection(_items(), token_budget=1080)
    assert "Lisbon tram 28" not in head
    match = format_span_injection(_items(), token_budget=1080, match_query="Lisbon tram Alfama")
    assert "Lisbon tram 28" in match
    assert format_span_injection(_items(), token_budget=1080, match_query=None) == head


# -- pointer promotion ----------------------------------------------------------------------

def _two_sessions():
    a = [{"turn_id": i, "id": str(i), "src": "conversation", "score": 0.9 - i * 0.01, "role": "user",
          "speaker": "user", "content": f"session A turn {i} " + "word " * 40, "session_id": "A",
          "created_at": "2026-09-02T16:35:00+00:00"} for i in range(1, 6)]
    b = [{"turn_id": 9, "id": "9", "src": "conversation", "score": 0.5, "role": "user", "speaker": "user",
          "content": "session B turn " + "word " * 40, "session_id": "B", "created_at": "2026-09-02T16:35:00+00:00"}]
    return a + b


def test_pointer_promote_gives_a_pointer_only_session_a_full_span():
    kw = dict(token_budget=1080, full_span_cap=4, pointer_cap=15, pointer_token_budget=300)
    off = _pack_span_injection(_two_sessions(), **kw)
    assert "9" not in FULL.findall(off) and "9" in PTR.findall(off)
    on = _pack_span_injection(_two_sessions(), pointer_promote=True, **kw)
    full = FULL.findall(on)
    assert "9" in full and len(full) == 4
    assert "4" not in full and "4" in PTR.findall(on)  # the lowest-scoring span of session A is displaced


def test_pointer_promote_never_orphans_a_session():
    one_each = [dict(it, session_id=f"S{it['turn_id']}") for it in _two_sessions()]
    kw = dict(token_budget=1080, full_span_cap=4, pointer_cap=15, pointer_token_budget=300)
    assert _pack_span_injection(one_each, pointer_promote=True, **kw) == _pack_span_injection(one_each, **kw)


# -- scored context neighbours --------------------------------------------------------------

def test_context_neighbours_pack_by_score_after_hits():
    items = _items(2, body="hit body")
    items[0]["context"] = [
        {"turn_id": 50, "role": "user", "content": "low neighbour", "score": 0.2, "dist": 2},
        {"turn_id": 51, "role": "user", "content": "high neighbour", "score": 0.7, "dist": 1},
    ]
    block = format_span_injection(items, token_budget=1080)
    assert NEIGH.findall(block) == ["51", "50"]
    assert FULL.findall(block) == ["1", "2"]


# -- provider wiring ------------------------------------------------------------------------

class _Store:
    def __init__(self):
        self.calls = []

    async def vector_search(self, _literal, k, *, agent_identity=None):
        return [{"id": str(i), "src": "conversation", "similarity": 0.9 - i * 0.01,
                 "content": f"seed {i} about Lisbon", "embedding": "[1,0]", "session_id": "s1",
                 "ts": "2026-09-02T16:35:00+00:00"} for i in (1, 2)]

    async def passports_for_conversations(self, _ids):
        return []

    async def conversations_neighbors(self, ids):
        self.calls.append(("neighbors", tuple(ids)))
        return {1: {"self_role": "user", "prev": {"turn_id": 7, "role": "user", "content": "prev one"}}}

    async def conversations_window(self, ids, radius, literal, *, agent_identity=None):
        self.calls.append(("sql_window", tuple(ids), radius, agent_identity))
        return {1: [{"turn_id": 30, "role": "user", "content": "two away", "score": 0.4, "dist": 2},
                    {"turn_id": 31, "role": "user", "content": "api_key leaked here", "score": 0.9, "dist": 1},
                    {"turn_id": 2, "role": "user", "content": "a seed itself", "score": 0.8, "dist": 1}]}

    async def flower_window(self, ids, radius, literal, *, agent_identity=None):
        self.calls.append(("flower_window", tuple(ids), radius, agent_identity))
        return {1: [{"turn_id": 40, "role": "user", "content": "flower neighbour", "score": 0.5, "dist": 2}]}


class _Embedder:
    async def embed_text(self, _t, *, as_query: bool = False):
        return [1.0, 0.0]


def _provider(**cfg):
    p = HermesLibrarianMemoryProvider.__new__(HermesLibrarianMemoryProvider)
    p.store = _Store()
    p.pool = None
    p.embedder = _Embedder()
    p.config = HermesLibrarianConfig(embed_dim=2, **cfg)
    p._agent_identity = OWNER
    p._last_recall_count = 0
    p._recent_topics = []
    p._recent_turns = []
    return p


async def test_default_prefetch_never_calls_a_window_fetch():
    p = _provider()
    await p._aprefetch("Lisbon")
    assert [c[0] for c in p.store.calls] == ["neighbors"]


async def test_sql_window_replaces_prev_next_with_scored_owner_scoped_neighbours():
    p = _provider(neighbor_radius=2)
    block = await p._aprefetch("Lisbon")
    kinds = [c for c in p.store.calls if c[0] == "sql_window"]
    assert kinds and kinds[0][2] == 2 and kinds[0][3] == OWNER
    assert NEIGH.findall(block) == ["30"]  # secret filtered, seeds not repeated, ±1 prev replaced
    assert "api_key" not in block and 'id="7"' not in block


async def test_flower_source_uses_the_flower_fetch():
    p = _provider(neighbor_radius=2, neighbor_source="flower")
    block = await p._aprefetch("Lisbon")
    assert any(c[0] == "flower_window" and c[3] == OWNER for c in p.store.calls)
    assert NEIGH.findall(block) == ["40"]



def _s9_yaml(tmp_path, monkeypatch, body):
    home = tmp_path / "hermes"
    home.mkdir()
    (home / "config.yaml").write_text("hybrid_age:\n  dsn: postgres://x@h/db_eval\n" + body)
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setenv("HYBRID_AGE_DSN", "postgres://x@h/db_eval")
    monkeypatch.chdir(tmp_path)
    from hermes_librarian.config import load_config

    return load_config()


def test_yaml_loads_the_sprint9_flags(tmp_path, monkeypatch):
    cfg = _s9_yaml(tmp_path, monkeypatch,
                   "  neighbor_radius: 2\n  neighbor_source: flower\n  pointer_promote: 'yes'\n  span_window: match\n")
    assert (cfg.neighbor_radius, cfg.neighbor_source, cfg.pointer_promote, cfg.span_window) == (2, "flower", True, "match")


def test_yaml_unknown_sprint9_values_keep_the_defaults(tmp_path, monkeypatch):
    cfg = _s9_yaml(tmp_path, monkeypatch, "  neighbor_source: graph\n  span_window: tail\n")
    assert (cfg.neighbor_radius, cfg.neighbor_source, cfg.pointer_promote, cfg.span_window) == (1, "sql", False, "match")
