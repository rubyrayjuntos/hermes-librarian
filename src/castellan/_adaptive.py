"""Adaptive k extracted from the unchanged legacy module.

CAP-030 (#334). Sprint 7 adaptive k: stop rules over one ranked candidate
list (spec 2026-12-13 adaptive-k §3.2). Opt-in only (config ``adaptive_k``
default False, ``adaptive_k_max`` 48, ``adaptive_k_rule`` 'gap'; config
binding stays legacy until prefetch orchestration).

Pure functions, no I/O. Both rules return a depth d with min(len, k) <= d <= min(len, k_max):
the number of ranked candidates the prefetch considers. Neither reads text.
Bodies are identical to hermes_librarian/adaptive.py; the legacy comparator
remains unchanged. Private service, not a new public API.
"""
from __future__ import annotations

from statistics import median
from typing import Optional, Sequence

ADAPTIVE_RULES = ("gap", "sessions")
_EPS = 1e-9  # float noise on an even slope is not a gap


def gap_depth(sims: Sequence[float], *, k: int, k_max: int) -> int:
    """Walk down from rank k; stop before the first drop larger than the median drop among
    ranks 2..k of the same list (a relative gap, no tuned constant)."""
    n = min(len(sims), max(int(k_max), int(k)))
    k = min(int(k), n)
    if n <= k:
        return n
    drops = [float(sims[i - 1]) - float(sims[i]) for i in range(1, k)]
    base = median(drops) if drops else 0.0
    for i in range(k, n):
        if float(sims[i - 1]) - float(sims[i]) > base + _EPS:
            return i
    return n


def sessions_depth(sessions: Sequence[Optional[str]], *, k: int, k_max: int) -> int:
    """In batches of k past the first k, stop before the first batch that adds no new session."""
    n = min(len(sessions), max(int(k_max), int(k)))
    k = max(1, min(int(k), n)) if n else 0
    if n <= k:
        return n
    seen = set(sessions[:k])
    start = k
    while start < n:
        batch = set(sessions[start:min(start + k, n)])
        if not (batch - seen):
            return start
        seen |= batch
        start = min(start + k, n)
    return n
