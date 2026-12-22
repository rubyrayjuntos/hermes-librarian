"""Reciprocal rank fusion extracted from the unchanged legacy fusion module.

CAP-027 (#334): only ``rrf_scores``/``rrf`` move into the core; maximal
marginal relevance stays legacy under CAP-029. Bodies are identical to
hermes_librarian/fusion.py. This is a private service, not a new public API.
The legacy comparator remains unchanged.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence


def rrf_scores(rankings: Sequence[Sequence[str]], *, k: int = 60) -> dict[str, float]:
    scores: dict[str, float] = defaultdict(float)
    for ranking in rankings:
        for rank, item_id in enumerate(ranking, start=1):
            scores[item_id] += 1.0 / (k + rank)
    return dict(scores)


def rrf(rankings: Sequence[Sequence[str]], *, k: int = 60) -> list[str]:
    scores = rrf_scores(rankings, k=k)
    return sorted(scores, key=lambda item_id: (-scores[item_id], item_id))
