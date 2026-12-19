"""Sprint 6 question-type routing in prefetch (spec 2026-12-13 §3, §5).

No database: fake store. question_routing defaults off. With it on, a lookup
question keeps today's bytes, count/sum/date_diff questions add the owner-scoped
lexical arm, and a latest question adds the current-and-previous claim block
(temporal-lexical spec §3.3) inside the same cap. hybrid_excerpts (also off)
keeps the vector excerpts under the hybrid facts block, and with lexical_arm on
in hybrid mode the lexical turns feed retrieve_hybrid as a fourth RRF list.
"""
from __future__ import annotations

import datetime as dt

from hermes_librarian.config import CONFIG_SCHEMA_FIELDS, HermesLibrarianConfig, load_config
from hermes_librarian.provider import HermesLibrarianMemoryProvider
from hermes_librarian.provider_helpers import format_supersession
from hermes_librarian.tokens import count_tokens, injection_token_cap

LOOKUP_Q = "What degree did I graduate with?"
COUNT_Q = "How many times did I bake cookies last week?"
SUM_Q = "What is the total amount I spent on gifts for my coworker and brother?"
DATE_Q = "How many days passed between the day I started watering my herb garden and the day I harvested my herbs?"
LATEST_Q = "How many bikes do I currently own?"
RARE = "Zyzzogeton"
T1 = dt.datetime(2026, 9, 1, tzinfo=dt.timezone.utc)
T2 = dt.datetime(2026, 10, 1, tzinfo=dt.timezone.utc)


def _vec_row(i, sim):
    return {"id": str(i), "src": "conversation", "similarity": sim,
            "content": f"seed turn number {i} about bikes and gardens " + "word " * 40,
            "embedding": "[1,0]", "session_id": "s1", "ts": "2026-09-02T16:35:00+00:00"}


def _lex_row(i, body):
    return {"id": str(i), "src": "conversation", "similarity": 0.1, "content": body,
            "embedding": None, "session_id": "s2", "ts": "2026-09-03T10:00:00+00:00", "lexical_rank": 0.5}


class _Store:
    def __init__(self, lexical=None, claims=None):
        self.vector = [_vec_row(i, 0.9 - i * 0.01) for i in range(1, 6)]
        self.lexical = lexical or []
        self.claims = claims or []
        self.lexical_calls: list = []
        self.claim_calls: list = []
        self.claims_for_turns_calls: list = []

    async def vector_search(self, _literal, _k, *, agent_identity=None):
        return [dict(r) for r in self.vector]

    async def lexical_search(self, query, k, *, agent_identity=None, vec_literal=None, match="all"):
        self.lexical_calls.append({"k": k, "owner": agent_identity, "match": match})
        return [dict(r) for r in self.lexical]

    async def current_and_previous_claims(self, owner, terms, *, limit=2):
        self.claim_calls.append({"owner": owner, "terms": list(terms), "limit": limit})
        return [dict(r) for r in self.claims]

    async def passports_for_conversations(self, _conv_ids):
        return []

    # hybrid path: an eval-like store with no matching claims
    async def claim_vector_search(self, owner, _vec, _limit):
        return []

    async def link_entities(self, owner, _phrases, _vec):
        return []

    async def turn_entities(self, owner, _ids):
        return []

    async def claims_for_turns(self, owner, ids):
        self.claims_for_turns_calls.append(list(ids))
        return []

    async def claim_edges(self, owner, _ids, _vec, per_node=8):
        return []

    async def claims_by_ids(self, owner, _ids):
        return []


class _Embedder:
    async def embed_text(self, _text, *, as_query: bool = False):
        return [1.0, 0.0]

    async def embed_texts(self, texts, *, as_query: bool = False):
        return [[1.0, 0.0] for _ in texts]


def _provider(store, **cfg):
    p = HermesLibrarianMemoryProvider.__new__(HermesLibrarianMemoryProvider)
    p.store = store
    p.pool = None
    p.embedder = _Embedder()
    cfg.setdefault("min_similarity", 0.5)
    p.config = HermesLibrarianConfig(embed_dim=2, **cfg)
    p._agent_identity = "agent-a"
    p._last_recall_count = 0
    p._recent_topics = []
    p._recent_turns = []
    return p


CURRENT = {"kind": "current", "claim_id": 2, "fact_text": "(self) owns 4 bikes", "valid_from": T2, "valid_to": None}
PREVIOUS = {"kind": "previous", "claim_id": 1, "fact_text": "(self) owns 3 bikes", "valid_from": T1, "valid_to": T2}


# ---- config ---------------------------------------------------------------

def test_new_flags_default_off_and_quantity_aggregate_stays_off():
    cfg = HermesLibrarianConfig()
    assert cfg.question_routing is False
    assert cfg.hybrid_excerpts is False
    assert cfg.quantity_aggregate is False


def test_schema_lists_the_new_flags_off():
    by_key = {f["key"]: f for f in CONFIG_SCHEMA_FIELDS}
    for key in ("question_routing", "hybrid_excerpts"):
        assert by_key[key]["default"] is False
        assert by_key[key]["type"] == "boolean"


def test_flags_read_from_yaml(tmp_path, monkeypatch):
    home = tmp_path / "hermes"
    home.mkdir()
    (home / "config.yaml").write_text(
        "hybrid_age:\n  dsn: postgres://x@h/db_eval\n  question_routing: 'yes'\n  hybrid_excerpts: true\n")
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setenv("HYBRID_AGE_DSN", "postgres://x@h/db_eval")
    monkeypatch.chdir(tmp_path)
    cfg = load_config()
    assert cfg.question_routing is True
    assert cfg.hybrid_excerpts is True
    assert cfg.quantity_aggregate is False


# ---- routing --------------------------------------------------------------

async def test_flag_off_never_routes_or_calls_lexical_or_claims():
    store = _Store(lexical=[_lex_row(99, f"the {RARE} turn")], claims=[CURRENT, PREVIOUS])
    p = _provider(store)
    for q in (LOOKUP_Q, COUNT_Q, LATEST_Q):
        await p._aprefetch(q)
    assert store.lexical_calls == [] and store.claim_calls == []
    assert getattr(p, "last_route", None) is None


async def test_lookup_question_is_byte_identical_with_routing_on():
    store = _Store(lexical=[_lex_row(99, f"the {RARE} turn")], claims=[CURRENT, PREVIOUS])
    off = await _provider(_Store())._aprefetch(LOOKUP_Q)
    p = _provider(store, question_routing=True)
    on = await p._aprefetch(LOOKUP_Q)
    assert on == off
    assert p.last_route == "lookup"
    assert store.lexical_calls == [] and store.claim_calls == []


async def test_count_sum_and_date_diff_add_the_owner_scoped_lexical_arm():
    for q, route in ((COUNT_Q, "count"), (SUM_Q, "sum"), (DATE_Q, "date_diff")):
        store = _Store(lexical=[_lex_row(99, f"I baked the {RARE} batch")])
        p = _provider(store, question_routing=True, vector_k=7)
        on = await p._aprefetch(q)
        assert p.last_route == route
        assert store.lexical_calls == [{"k": 7, "owner": "agent-a", "match": "all"}]
        assert RARE in on
        assert store.claim_calls == []


async def test_latest_route_renders_current_and_previous_and_no_lexical():
    store = _Store(lexical=[_lex_row(99, f"the {RARE} turn")], claims=[CURRENT, PREVIOUS])
    p = _provider(store, question_routing=True)
    on = await p._aprefetch(LATEST_Q)
    assert p.last_route == "latest"
    assert store.lexical_calls == []
    assert store.claim_calls and store.claim_calls[0]["owner"] == "agent-a"
    assert "bikes" in store.claim_calls[0]["terms"]
    assert 'status="current"' in on and 'status="previous"' in on
    assert on.index('status="current"') < on.index('status="previous"')
    assert count_tokens(on) <= injection_token_cap(p.config.max_tokens)


async def test_latest_route_without_claims_keeps_the_flag_off_bytes():
    off = await _provider(_Store())._aprefetch(LATEST_Q)
    on = await _provider(_Store(claims=[]), question_routing=True)._aprefetch(LATEST_Q)
    assert on == off


async def test_latest_block_failure_falls_back_to_flag_off_bytes():
    class Broken(_Store):
        async def current_and_previous_claims(self, owner, terms, *, limit=2):
            raise RuntimeError("boom")

    off = await _provider(_Store())._aprefetch(LATEST_Q)
    assert await _provider(Broken(), question_routing=True)._aprefetch(LATEST_Q) == off


async def test_routed_block_stays_inside_the_cap_with_many_lexical_hits():
    hits = [_lex_row(100 + i, f"{RARE} " + "dense 1234567890 " * 60) for i in range(48)]
    p = _provider(_Store(lexical=hits), question_routing=True, vector_k=48)
    on = await p._aprefetch(COUNT_Q)
    assert count_tokens(on) <= injection_token_cap(p.config.max_tokens)


async def test_route_trace_holds_the_route_name_only():
    p = _provider(_Store(), question_routing=True)
    await p._aprefetch(COUNT_Q)
    assert p.last_route == "count"
    assert COUNT_Q not in repr(vars(p).get("last_route"))


# ---- supersession renderer ------------------------------------------------

def test_format_supersession_labels_current_then_previous_and_escapes():
    rows = [dict(CURRENT, fact_text="(self) owns <4> bikes"), PREVIOUS]
    block = format_supersession(rows, token_budget=300)
    assert block.index('status="current"') < block.index('status="previous"')
    assert "&lt;4&gt;" in block
    assert 'valid_to="2026-10-01' in block


def test_format_supersession_without_a_previous_renders_current_only():
    block = format_supersession([CURRENT], token_budget=300)
    assert 'status="current"' in block and "previous" not in block


def test_format_supersession_drops_a_previous_without_its_current_and_fits_budget():
    assert format_supersession([PREVIOUS], token_budget=300) == ""
    assert format_supersession([CURRENT, PREVIOUS], token_budget=0) == ""
    big = dict(CURRENT, fact_text="word " * 400)
    assert count_tokens(format_supersession([big, PREVIOUS], token_budget=60)) <= 60


# ---- hybrid ---------------------------------------------------------------

async def test_hybrid_facts_only_drops_the_vector_excerpts_when_no_claim_matches():
    # The Sprint 3 hybrid arm's failure, reproduced: no claim -> empty block.
    provider = _provider(_Store(), retrieval_mode="hybrid")
    out = await provider._aprefetch(LOOKUP_Q)
    assert "<span" not in out
    assert provider.last_hybrid_outcome == "ok"


async def test_hybrid_excerpts_keep_the_vector_spans_under_the_facts():
    p = _provider(_Store(), retrieval_mode="hybrid", hybrid_excerpts=True)
    out = await p._aprefetch(LOOKUP_Q)
    vector_only = await _provider(_Store())._aprefetch(LOOKUP_Q)
    assert "<span" in out
    assert "seed turn number 1" in out and "seed turn number 1" in vector_only
    assert count_tokens(out) <= injection_token_cap(p.config.max_tokens)
    assert p.last_hybrid_outcome == "ok"


async def test_hybrid_excerpts_report_graph_failure_when_falling_back(monkeypatch):
    async def fail_retrieval(*_args, **_kwargs):
        raise RuntimeError("graph store unavailable")

    monkeypatch.setattr(
        "hermes_librarian.retrieve_hybrid.retrieve_hybrid",
        fail_retrieval,
    )
    provider = _provider(_Store(), retrieval_mode="hybrid", hybrid_excerpts=True)
    out = await provider._aprefetch(LOOKUP_Q)
    assert "<span" in out
    assert provider.last_hybrid_outcome == "fallback"


async def test_hybrid_with_lexical_arm_feeds_lexical_turns_as_a_fourth_list():
    store = _Store(lexical=[_lex_row(99, f"the {RARE} turn")])
    await _provider(store, retrieval_mode="hybrid", hybrid_excerpts=True, lexical_arm=True)._aprefetch(LOOKUP_Q)
    assert [99] in store.claims_for_turns_calls


async def test_hybrid_without_lexical_arm_has_no_fourth_list():
    store = _Store(lexical=[_lex_row(99, f"the {RARE} turn")])
    await _provider(store, retrieval_mode="hybrid", hybrid_excerpts=True)._aprefetch(LOOKUP_Q)
    assert [99] not in store.claims_for_turns_calls
