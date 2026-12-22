"""Lexical arm and recency list extracted from the unchanged legacy module.

CAP-027 (#334). Sprint 5 lexical arm and recency list (spec 2026-12-03
`3.1, `3.2). Opt-in only (config ``lexical_arm`` / ``recency_rrf``, both
default False; config binding stays legacy until prefetch orchestration).
Lexical hits come from Postgres full-text search over ``conversations.content``
(V27 expression GIN index). ``ts_rank_cd`` is a cover-density rank, not Okapi
BM25. Fusion is reciprocal rank only (CORRECTIONS #8: no weighted sums);
recency is its own ranked list over candidates already retrieved, never a
decay term. Bodies are identical to hermes_librarian/lexical.py; the legacy
comparator remains unchanged. Private service, not a new public API.
"""
from __future__ import annotations

import datetime as _dt
from collections.abc import Sequence
from typing import Any

from ._fusion import rrf, rrf_scores

RRF_K = 60
LEXICAL_MATCHES = ("all", "any")
# Must stay textually equal (modulo the "c." alias) to the V27 index
# expression, or the planner cannot use idx_conversations_content_tsv.
TSV_EXPR = "to_tsvector('english'::regconfig, coalesce(c.content, ''))"
_TSQUERY = {
    # Spec text: every query lexeme must match.
    "all": "plainto_tsquery('english'::regconfig, $1)",
    # Same lexemes, any one may match; ts_rank_cd still orders by coverage.
    "any": "replace(plainto_tsquery('english'::regconfig, $1)::text, ' & ', ' | ')::tsquery",
}


def tsquery_sql(match: str) -> str:
    """SQL for the tsquery built from parameter $1. Unknown modes fall back to 'all'."""
    return _TSQUERY.get(str(match or "all"), _TSQUERY["all"])


def seed_key(seed: dict) -> str:
    raw = str(seed.get("id") or "").removeprefix("conv_")
    return f"{seed.get('src')}:{raw}"


def _ts_key(seed: dict) -> str:
    value: Any = seed.get("ts") or seed.get("created_at")
    if value is None:
        return ""
    if isinstance(value, str):
        try:
            value = _dt.datetime.fromisoformat(value)
        except ValueError:
            return value
    if isinstance(value, _dt.datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=_dt.timezone.utc)
        return value.astimezone(_dt.timezone.utc).isoformat()
    return str(value)


def fuse_seeds(
    vector: Sequence[dict],
    lexical: Sequence[dict],
    *,
    recency: bool,
    k: int = RRF_K,
) -> list[dict]:
    """RRF-fuse vector seeds, lexical hits and (optionally) a recency list.

    Returns copies in fused order, each with ``rank_score`` (the summed
    reciprocal ranks). A turn found by both arms keeps the vector copy. Inputs
    are not mutated.
    """
    pool: dict[str, dict] = {}
    vec_order: list[str] = []
    for s in vector:
        key = seed_key(s)
        if key in pool:
            continue
        pool[key] = dict(s)
        vec_order.append(key)
    lex_order: list[str] = []
    for s in lexical:
        key = seed_key(s)
        if key in lex_order:
            continue
        lex_order.append(key)
        if key not in pool:
            pool[key] = dict(s)
            pool[key]["lexical"] = True
    lists: list[list[str]] = [vec_order]
    if lex_order:
        lists.append(lex_order)
    if recency:
        lists.append(sorted(pool, key=lambda key: _ts_key(pool[key]), reverse=True))
    scores = rrf_scores(lists, k=k)
    out = []
    for key in rrf(lists, k=k):
        seed = pool[key]
        seed["rank_score"] = scores[key]
        out.append(seed)
    return out
