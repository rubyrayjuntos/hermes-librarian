"""Sprint 5 lexical arm + recency RRF in prefetch (spec 2026-12-03 §3.1, §3.2, §5).

No database: fake store. Flag off must be byte-identical to today; flag on
fuses the vector seeds with owner-scoped lexical hits (and/or a recency list)
by RRF, never a weighted sum, and the block stays inside the cap.
"""
from __future__ import annotations

import pytest

from hermes_librarian.config import CONFIG_SCHEMA_FIELDS, HermesLibrarianConfig, load_config
from hermes_librarian.fusion import rrf
from hermes_librarian.lexical import fuse_seeds
from castellan_hermes.provider import HermesLibrarianMemoryProvider
from hermes_librarian.tokens import count_tokens, injection_token_cap

RARE = "Zyzzogeton"


def _vec_row(i, sim, ts="2026-09-02T16:35:00+00:00", body=None):
    return {
        "id": str(i), "src": "conversation", "similarity": sim,
        "content": body or f"seed turn number {i} about Space Mountain rides " + "word " * 40,
        "embedding": "[1,0]", "session_id": "s1", "ts": ts,
    }


class _Store:
    def __init__(self, vector=None, lexical=None, lexical_raises=None):
        self.vector = vector if vector is not None else [_vec_row(i, 0.9 - i * 0.01) for i in range(1, 6)]
        self.lexical = lexical or []
        self.lexical_raises = lexical_raises
        self.lexical_calls = []

    async def vector_search(self, _literal, _k, *, agent_identity=None):
        return [dict(r) for r in self.vector]

    async def lexical_search(self, query, k, *, agent_identity=None, vec_literal=None, match="all"):
        self.lexical_calls.append({"query": query, "k": k, "owner": agent_identity, "match": match})
        if self.lexical_raises is not None:
            raise self.lexical_raises
        return [dict(r) for r in self.lexical]

    async def passports_for_conversations(self, _conv_ids):
        return []


class _StoreWithoutLexical(_Store):
    lexical_search = None  # type: ignore[assignment]


class _Embedder:
    async def embed_text(self, _text, *, as_query: bool = False):
        return [1.0, 0.0]

    async def embed_texts(self, texts, *, as_query: bool = False):
        return [[1.0, 0.0] for _ in texts]


def _provider(store, **cfg_kwargs):
    provider = HermesLibrarianMemoryProvider.__new__(HermesLibrarianMemoryProvider)
    provider.store = store
    provider.pool = None
    provider.embedder = _Embedder()
    cfg_kwargs.setdefault("min_similarity", 0.5)
    provider.config = HermesLibrarianConfig(embed_dim=2, **cfg_kwargs)
    provider._agent_identity = "agent-a"
    provider._last_recall_count = 0
    provider._recent_topics = []
    provider._recent_turns = []
    return provider


def _lex_row(i, sim, body, ts="2026-09-03T10:00:00+00:00"):
    return {"id": str(i), "src": "conversation", "similarity": sim, "content": body,
            "embedding": None, "session_id": "s2", "ts": ts, "lexical_rank": 0.5}


# ---- config ---------------------------------------------------------------

def test_lexical_and_recency_flags_default_off():
    cfg = HermesLibrarianConfig()
    assert cfg.lexical_arm is False
    assert cfg.recency_rrf is False
    assert cfg.lexical_match == "all"


def test_schema_defaults_match_the_config_defaults():
    by_key = {f["key"]: f for f in CONFIG_SCHEMA_FIELDS}
    assert by_key["lexical_arm"]["default"] is False
    assert by_key["recency_rrf"]["default"] is False
    assert by_key["lexical_match"]["default"] == "all"
    assert by_key["lexical_arm"]["type"] == "boolean"


def _yaml(tmp_path, monkeypatch, body):
    home = tmp_path / "hermes"
    home.mkdir()
    (home / "config.yaml").write_text("hybrid_age:\n  dsn: postgres://x@h/db_eval\n" + body)
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setenv("HYBRID_AGE_DSN", "postgres://x@h/db_eval")
    monkeypatch.chdir(tmp_path)
    return load_config()


def test_flags_read_from_yaml(tmp_path, monkeypatch):
    cfg = _yaml(tmp_path, monkeypatch, "  lexical_arm: true\n  recency_rrf: 'yes'\n  lexical_match: any\n")
    assert cfg.lexical_arm is True
    assert cfg.recency_rrf is True
    assert cfg.lexical_match == "any"


def test_string_false_stays_off_and_unknown_match_is_ignored(tmp_path, monkeypatch):
    cfg = _yaml(tmp_path, monkeypatch, "  lexical_arm: 'false'\n  recency_rrf: 'off'\n  lexical_match: fuzzy\n")
    assert cfg.lexical_arm is False
    assert cfg.recency_rrf is False
    assert cfg.lexical_match == "all"


# ---- pure fusion ----------------------------------------------------------

def test_rrf_with_a_fourth_list_counts_every_list():
    fused = rrf([["a", "b"], ["b", "c"], ["c", "b"], ["d", "b"]], k=60)
    assert fused[0] == "b"
    assert sorted(fused) == ["a", "b", "c", "d"]


def test_fuse_seeds_dedupes_and_keeps_the_vector_copy():
    vec = [_vec_row(1, 0.9), _vec_row(2, 0.8)]
    lex = [_lex_row(2, 0.8, "dup"), _lex_row(3, 0.1, RARE)]
    out = fuse_seeds(vec, lex, recency=False)
    ids = [s["id"] for s in out]
    assert ids.count("2") == 1
    assert set(ids) == {"1", "2", "3"}
    two = next(s for s in out if s["id"] == "2")
    assert two["content"] != "dup"
    # In both lists beats being first in one.
    assert ids[0] == "2"
    assert [s["rank_score"] for s in out] == sorted((s["rank_score"] for s in out), reverse=True)


def test_fuse_seeds_does_not_mutate_inputs():
    vec = [_vec_row(1, 0.9)]
    lex = [_lex_row(3, 0.1, RARE)]
    fuse_seeds(vec, lex, recency=True)
    assert "rank_score" not in vec[0] and "rank_score" not in lex[0]


def test_recency_list_lifts_the_newer_turn():
    old = _vec_row(1, 0.9, ts="2026-01-01T00:00:00+00:00")
    new = _vec_row(2, 0.8, ts="2026-09-01T00:00:00+00:00")
    plain = fuse_seeds([old, new], [], recency=False)
    assert [s["id"] for s in plain] == ["1", "2"]
    with_recency = fuse_seeds([old, new], [], recency=True)
    # 1/(61)+1/(62) ties are impossible here: new is rank 1 on recency, rank 2 on vector.
    assert {s["id"] for s in with_recency} == {"1", "2"}
    new_score = next(s for s in with_recency if s["id"] == "2")["rank_score"]
    old_score = next(s for s in with_recency if s["id"] == "1")["rank_score"]
    assert new_score == pytest.approx(old_score)
    newest = _vec_row(3, 0.7, ts="2026-12-01T00:00:00+00:00")
    out = fuse_seeds([old, new, newest], [], recency=True)
    assert out[-1]["id"] != "3"  # recency moves it off the bottom


def test_fuse_seeds_handles_missing_and_mixed_timestamps():
    import datetime as dt

    a = _vec_row(1, 0.9, ts=None)
    b = _vec_row(2, 0.8, ts=dt.datetime(2026, 9, 1, tzinfo=dt.timezone.utc))
    c = _vec_row(3, 0.7, ts="2026-10-01T00:00:00+00:00")
    out = fuse_seeds([a, b, c], [], recency=True)
    assert {s["id"] for s in out} == {"1", "2", "3"}


def test_fusion_is_reciprocal_rank_only_no_weighted_sum():
    import ast
    from pathlib import Path

    src = (Path(__file__).resolve().parents[1] / "src" / "hermes_librarian" / "lexical.py").read_text()
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):
            raise AssertionError("lexical.py must not weight scores (CORRECTIONS #8)")


# ---- prefetch -------------------------------------------------------------

async def test_flag_off_never_calls_lexical_and_bytes_match_a_store_without_it():
    store = _Store(lexical=[_lex_row(99, 0.1, f"the {RARE} turn")])
    off = await _provider(store)._aprefetch("Where is the Zyzzogeton?")
    baseline = await _provider(_StoreWithoutLexical())._aprefetch("Where is the Zyzzogeton?")
    assert store.lexical_calls == []
    assert off == baseline
    assert RARE not in off


async def test_flag_on_injects_a_lexical_hit_under_min_similarity_for_that_owner():
    store = _Store(lexical=[_lex_row(99, 0.1, f"I parked the {RARE} beside the lake")])
    on = await _provider(store, lexical_arm=True)._aprefetch("Where is the Zyzzogeton?")
    assert RARE in on
    assert store.lexical_calls and store.lexical_calls[0]["owner"] == "agent-a"
    assert store.lexical_calls[0]["match"] == "all"


async def test_lexical_k_matches_the_vector_k():
    store = _Store(lexical=[_lex_row(99, 0.1, RARE)])
    await _provider(store, lexical_arm=True, vector_k=7)._aprefetch("q")
    assert store.lexical_calls[0]["k"] == 7


async def test_lexical_match_mode_is_passed_through():
    store = _Store(lexical=[_lex_row(99, 0.1, RARE)])
    await _provider(store, lexical_arm=True, lexical_match="any")._aprefetch("q")
    assert store.lexical_calls[0]["match"] == "any"


async def test_lexical_hits_go_through_the_secret_filter():
    secret = "api_key=" + "sk-" + "a" * 40
    store = _Store(lexical=[_lex_row(99, 0.1, f"{RARE} {secret}")])
    on = await _provider(store, lexical_arm=True)._aprefetch("Zyzzogeton")
    assert secret not in on


async def test_block_stays_inside_the_cap_with_48_lexical_hits():
    lex = [_lex_row(1000 + i, 0.05, f"{RARE} long lexical body {i} " + "filler " * 300) for i in range(48)]
    store = _Store(lexical=lex)
    cfg = dict(lexical_arm=True, vector_k=48)
    provider = _provider(store, **cfg)
    on = await provider._aprefetch("Zyzzogeton")
    cap = injection_token_cap(provider.config.max_tokens)
    assert on
    assert count_tokens(on) <= cap


async def test_lexical_failure_falls_back_to_the_flag_off_bytes():
    off = await _provider(_Store())._aprefetch("Where is it?")
    broken = _Store(lexical_raises=RuntimeError("no index"))
    on = await _provider(broken, lexical_arm=True)._aprefetch("Where is it?")
    assert on == off


async def test_store_without_lexical_search_falls_back_to_the_flag_off_bytes():
    off = await _provider(_Store())._aprefetch("Where is it?")
    on = await _provider(_StoreWithoutLexical(), lexical_arm=True)._aprefetch("Where is it?")
    assert on == off


async def test_recency_flag_alone_never_calls_lexical():
    store = _Store(lexical=[_lex_row(99, 0.1, RARE)])
    out = await _provider(store, recency_rrf=True)._aprefetch("Where is it?")
    assert store.lexical_calls == []
    assert RARE not in out
    assert out


async def test_records_lexical_latency_when_on():
    store = _Store(lexical=[_lex_row(99, 0.1, RARE)])
    provider = _provider(store, lexical_arm=True)
    await provider._aprefetch("Zyzzogeton")
    assert provider.last_lexical_ms is not None and provider.last_lexical_ms >= 0
    off = _provider(_Store())
    await off._aprefetch("Zyzzogeton")
    assert getattr(off, "last_lexical_ms", None) is None


async def test_flag_on_block_stays_inside_the_cap_when_chars_per_token_is_low():
    # The packer estimates len/4 tokens; dense text (CJK, digits) costs more real
    # tokens per char. With fusion on, the rendered block is re-checked with
    # count_tokens and re-packed under the cap (flag off is untouched).
    dense = "語彙検索の試験 " * 120
    vec = [_vec_row(i, 0.9 - i * 0.01, body=f"{dense} {i}") for i in range(1, 9)]
    lex = [_lex_row(100 + i, 0.05, f"{RARE} {dense} {i}") for i in range(8)]
    provider = _provider(_Store(vector=vec, lexical=lex), lexical_arm=True)
    on = await provider._aprefetch("Zyzzogeton")
    cap = injection_token_cap(provider.config.max_tokens)
    assert on
    assert count_tokens(on) <= cap


async def test_flag_on_without_lexical_hits_still_fits_the_cap():
    # Exit row "flag on: the block stays inside the cap" holds even when the
    # lexical arm finds nothing and the seeds are not re-ordered.
    dense = "語彙検索の試験 " * 120
    vec = [_vec_row(i, 0.9 - i * 0.01, body=f"{dense} {i}") for i in range(1, 9)]
    provider = _provider(_Store(vector=vec, lexical=[]), lexical_arm=True)
    on = await provider._aprefetch("Zyzzogeton")
    cap = injection_token_cap(provider.config.max_tokens)
    assert on
    assert count_tokens(on) <= cap
