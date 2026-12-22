"""Concept compaction core (#334 PR 5 stage 3).

``compaction_keepers`` is the identical pure union-find from legacy
``hermes_librarian.store``; ``_cosine_similarity`` is the identical pure
helper from legacy ``store_vec``. ``compact_concepts_core`` is the
orchestration from ``scripts/concept_compaction.py:run_compaction`` with
DSN/pool/config/CLI construction removed: the caller supplies the core
storage context (concept methods from ``_concept_store``) and an embedder
(or ``None``, which keeps the legacy case-insensitive name-equality
fallback). Preview is the default; merges/prune run only with
``apply=True``. No algorithm or threshold change. Private service, not
public API.
"""
from __future__ import annotations

import logging
import math
from typing import Any

logger = logging.getLogger(__name__)


def compaction_keepers(pairs):
    """Deterministic dedup: keeper = min(id) for each connected component.

    pairs: iterable of (keeper_candidate, loser_candidate) or (a,b,cosine).
    Returns dict loser->keeper with deterministic ordering (smaller id wins).
    Overlapping pairs are transitively merged via Union-Find.
    """
    parent = {}

    def find(x):
        while parent.get(x, x) != x:
            parent[x] = parent.get(parent[x], parent[x])
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra == rb:
            return
        if ra < rb:
            parent[rb] = ra
        else:
            parent[ra] = rb

    ids = set()
    plist = []
    for p in pairs:
        a, b = int(p[0]), int(p[1])
        ids.add(a)
        ids.add(b)
        plist.append((a, b))
        if a not in parent:
            parent[a] = a
        if b not in parent:
            parent[b] = b
    for a, b in plist:
        union(a, b)
    result = {}
    groups = {}
    for nid in ids:
        r = find(nid)
        groups.setdefault(r, []).append(nid)
    for root, members in groups.items():
        members_sorted = sorted(members)
        keeper = members_sorted[0]
        for m in members_sorted[1:]:
            result[m] = keeper
    return result


def _cosine_similarity(a, b):
    """Pure-python cosine: dot/(||a||*||b||). None if invalid."""
    if not a or not b or len(a) != len(b):
        return None
    try:
        dot = sum(x * y for x, y in zip(a, b))
        na = math.sqrt(sum(x * x for x in a))
        nb = math.sqrt(sum(y * y for y in b))
        if na == 0 or nb == 0:
            return None
        return dot / (na * nb)
    except Exception:
        return None


async def compact_concepts_core(
    store: Any,
    embedder: Any | None,
    *,
    threshold: float = 0.92,
    orphan_days: int = 7,
    apply: bool = False,
) -> dict:
    """Preview (default) or apply Concept centroid dedup + orphan prune.

    Near-duplicate pairs are embedding cosine >= ``threshold`` (legacy
    default 0.92), collapsed through :func:`compaction_keepers`; orphans
    are degree-0 Concepts older than ``orphan_days`` (legacy default 7).
    With ``apply=False`` nothing is merged or pruned (the preview still
    ensures the Concept label exists, as the legacy script did). With
    ``apply=True`` pairs merge sequentially (SAVEPOINT-guarded per pair in
    the store) and orphans are pruned. Returns the legacy script's result
    dict shape.
    """
    # Ensure Concept label exists (no ad-hoc labels)
    await store.ensure_about_labels()

    concepts = await store.fetch_concepts()
    # Embed each concept name via real embedding cosine (768d nomic-embed);
    # a failed warmup degrades to the name-equality fallback, as legacy.
    if embedder is not None:
        try:
            await embedder.embed_text("warmup")
        except Exception:
            embedder = None

    # Build embedding cache
    emb_cache: dict[int, list[float] | None] = {}
    for c in concepts:
        name = c.get("name") or ""
        if not name:
            emb_cache[c["id"]] = None
            continue
        vec = None
        if embedder is not None:
            try:
                vec = await embedder.embed_text(name)
            except Exception:
                vec = None
        emb_cache[c["id"]] = vec

    # Pairwise cosine >= threshold; deterministic id-ascending pairing.
    concepts_sorted = sorted(concepts, key=lambda x: int(x["id"]))
    raw_pairs: list[tuple[int, int, float]] = []
    for i in range(len(concepts_sorted)):
        for j in range(i + 1, len(concepts_sorted)):
            a = concepts_sorted[i]
            b = concepts_sorted[j]
            va = emb_cache.get(a["id"])
            vb = emb_cache.get(b["id"])
            cos = _cosine_similarity(va, vb)
            # If embedding unavailable, fall back to case-insensitive name
            # equality (cosine 1.0) only.
            if cos is None:
                if (a["name"] or "").strip().lower() == (b["name"] or "").strip().lower() and a["name"]:
                    cos = 1.0
                else:
                    continue
            cos = max(-1.0, min(1.0, float(cos)))
            if cos >= threshold:
                keeper, loser = (a["id"], b["id"]) if int(a["id"]) < int(b["id"]) else (b["id"], a["id"])
                raw_pairs.append((int(keeper), int(loser), float(cos)))

    # Deduplicate overlapping pairs via Union-Find keeper resolution.
    if raw_pairs:
        keeper_map = compaction_keepers(raw_pairs)
        deduped: list[tuple[int, int, float]] = []
        cos_lookup: dict[tuple[int, int], float] = {}
        for k, l, c in raw_pairs:
            key = (min(k, l), max(k, l))
            if key not in cos_lookup or c > cos_lookup[key]:
                cos_lookup[key] = c
        for loser, keeper in keeper_map.items():
            key = (min(keeper, loser), max(keeper, loser))
            c = cos_lookup.get(key, threshold)
            deduped.append((int(keeper), int(loser), float(c)))
        deduped.sort(key=lambda x: (x[0], x[1]))
        pairs = deduped
    else:
        pairs = []

    orphan_ids = await store.find_orphan_concept_ids(days=orphan_days)
    preview = await store.preview_concept_compaction(pairs, orphan_ids)

    if not apply:
        return {
            "dry_run": True,
            "threshold": threshold,
            "orphan_days": orphan_days,
            "concepts_total": len(concepts),
            "pairs": preview["pairs"],
            "orphans": preview["orphans"],
            "bridge_rows_affected": preview["bridge_rows_affected"],
        }

    merged = 0
    for k, l, c in pairs:
        ok = await store.merge_concept_pair(int(k), int(l))
        if ok:
            merged += 1
    pruned = await store.prune_orphan_concepts([int(o) for o in orphan_ids])
    return {
        "dry_run": False,
        "threshold": threshold,
        "orphan_days": orphan_days,
        "concepts_total": len(concepts),
        "pairs": preview["pairs"],
        "orphans": preview["orphans"],
        "bridge_rows_affected": preview["bridge_rows_affected"],
        "merged": merged,
        "pruned": pruned,
    }
