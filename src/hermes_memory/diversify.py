"""Session-diverse candidate selection (off by default; config ``session_diversity``).

Pure functions, no I/O. The prefetch asks the vector index for a wider pool, then picks the
``k`` candidates it would have taken from the plain top-``k`` with at most ``per_session`` from
any one conversation session, in rank order. When fewer than ``k`` candidates pass that cap, the
skipped ones refill the free slots in rank order, so the head is always ``min(k, len(pool))``
items. Everything not in the head follows in rank order, so a later stage (the adaptive tail)
still sees a ranked list.

Why: a multi-session or temporal question needs evidence from several sessions, but a plain
top-12 by cosine is often several turns of the one most similar session. The Sprint 9 residuals
(2026-12-14-sprint9-packer-flower-exit.json) had every gold turn in the spans or pointers for
only 8 of 50 multi-session and 9 of 51 temporal questions, so the gold turns were not candidates
at all; packing cannot place what retrieval never offered.

Items with no session (doc chunks, memory entries: ``None``) are never capped.
"""
from __future__ import annotations

from typing import Hashable, List, Optional, Sequence


def session_diverse_order(
    sessions: Sequence[Optional[Hashable]], *, k: int, per_session: int,
) -> List[int]:
    """A permutation of ``range(len(sessions))``: the diverse head of size ``min(k, n)``, then
    every other index in rank order.

    ``sessions[i]`` is the session of the rank-``i`` candidate (rank order = list order).
    ``per_session < 1`` or ``per_session >= k`` changes nothing (identity order).
    """
    n = len(sessions)
    k = max(0, int(k))
    per_session = int(per_session)
    if n == 0 or k == 0 or per_session < 1 or per_session >= k:
        return list(range(n))
    head: List[int] = []
    skipped: List[int] = []
    counts: dict = {}
    for i, s in enumerate(sessions):
        if len(head) >= k:
            break
        if s is None:
            head.append(i)
            continue
        c = counts.get(s, 0)
        if c < per_session:
            counts[s] = c + 1
            head.append(i)
        else:
            skipped.append(i)
    if len(head) < k:
        head.extend(skipped[: k - len(head)])
        head.sort()
    taken = set(head)
    return head + [i for i in range(n) if i not in taken]


def diversify_seeds(seeds: list, *, k: int, per_session: int) -> list:
    """Reorder vector seeds (dicts with ``session_id``) by :func:`session_diverse_order`."""
    order = session_diverse_order([s.get("session_id") for s in seeds], k=k, per_session=per_session)
    return [seeds[i] for i in order]
