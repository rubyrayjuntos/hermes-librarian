"""Graph expansion: mentions walk, provider path assembly, owner trimming (#334 PR 6).

Identical bodies from legacy ``store_expand.StoreExpandMixin`` (walk),
``store_vec`` (vector helpers), ``provider_helpers`` (agtype vertex/triple
formatting) and ``provider._expand_paths`` / ``provider._owner_scoped_paths``.
Adaptations, disclosed: the mixin composes into ``storage._StorageContext``
(host supplies ``pool``); ``expand_paths`` takes the store context, owner
and settings explicitly instead of reading provider attributes, and returns
a :class:`PathResult` (paths + diagnostics) instead of mutating provider
state. ``_ExpandSettings.vector_k`` defaults to the legacy config default
12; the provider getattr fallback of 8 only fired on a config object
missing the attribute, which a settings dataclass never is (same trap as
CAP-032). Prefetch's dead ``paths=[]`` block is NOT revived: expansion is a
standalone operation here, exactly as legacy graph search used it.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

from ._walk import (
    WalkHypothesis,
    parse_embedding,
    WalkRow,
    beam_score,
    clamp_cos,
    consensus_decay,
    provenance_boost,
)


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


def _parse_pgvector(raw: Any) -> list[float]:
    if raw is None:
        return []
    if isinstance(raw, (list, tuple)):
        return [float(x) for x in raw]
    s = str(raw).strip()
    if s.startswith("[") and s.endswith("]"):
        s = s[1:-1]
    return [float(x) for x in s.split(",") if x.strip()]


def parse_agtype_vertex(blob: Any) -> Optional[Dict]:
    """Parse an AGE vertex agtype into a Python dict."""
    if blob is None:
        return None
    if isinstance(blob, dict):
        return blob
    raw = blob if isinstance(blob, str) else str(blob)
    for suffix in ("::vertex", "::edge", "::path"):
        if raw.endswith(suffix):
            raw = raw[: -len(suffix)]
            break
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return None


def format_triple(n: Any, rel: Any, m: Any) -> str:
    def name(blob: Any) -> Optional[str]:
        data = parse_agtype_vertex(blob)
        if data is None:
            return None
        props = data.get("properties") or {}
        label = data.get("label") or ""
        nm = data.get("name") or props.get("name") or props.get("summary") or ""
        if not nm:
            return None
        return f"{label} {nm}".strip() if label else str(nm)

    a, b = name(n), name(m)
    if not a:
        return ""
    rel_s = "" if rel is None else str(rel).strip('"')
    if b and rel_s and rel_s not in ("None", "null"):
        return f"[{a}] -{rel_s}-> [{b}]"
    return f"[{a}]"


class _ExpandMixin:
    async def expand_graph(
        self,
        hypotheses: Sequence[WalkHypothesis],
        *,
        q_vec: list[float],
        hops: int = 2,
        k: int = 8,
    ) -> List[Tuple[Any, Optional[str], Any, float, float, float, float]]:
        """Walk outgoing ``mentions`` poles for at most two bounded hops.

        Each returned value is a seven-slot tuple. ``WalkRow.audit`` carries
        the parent passport's session, turn, chunk, and selected hop beside
        those public slots.
        """
        if not hypotheses or not q_vec:
            return []
        active = list(hypotheses)
        if not all(isinstance(h, WalkHypothesis) for h in active):
            return []

        def _unit(vec: Sequence[float]) -> list[float]:
            norm = math.sqrt(sum(float(x) * float(x) for x in vec))
            if norm == 0:
                return []
            return [float(x) / norm for x in vec]

        q_unit = _unit(q_vec)
        if not q_unit:
            return []

        selected_rows: list[WalkRow] = []
        max_hops = max(0, min(int(hops), 2))
        for hop in range(1, max_hops + 1):
            if not active:
                break
            if hop == 2:
                allowed_destinations: list[int] = []
                for hypothesis in active:
                    if hypothesis.noun_id not in allowed_destinations:
                        allowed_destinations.append(hypothesis.noun_id)
                    if len(allowed_destinations) == 32:
                        break
                allowed = set(allowed_destinations)
                active = [h for h in active if h.noun_id in allowed]

            source_ids = list(dict.fromkeys(h.noun_id for h in active))
            async with self.pool.acquire() as conn:
                edge_rows = await conn.fetch(
                    """
                    SELECT e.id, e.src_noun, e.tgt_noun, e.e_src_vec, e.e_tgt_vec,
                           e.magnitude, e.provenance_turns, e.last_active_turn,
                           src.label AS src_label, tgt.label AS tgt_label
                      FROM semantic_edge e
                      JOIN noun src ON src.id = e.src_noun
                      JOIN noun tgt ON tgt.id = e.tgt_noun
                     WHERE e.src_noun = ANY($1::int[])
                       AND e.verb_type = 'mentions'
                    """,
                    source_ids,
                )
                destination_ids = list(
                    dict.fromkeys(int(row["tgt_noun"]) for row in edge_rows)
                )
                incident_rows = (
                    await conn.fetch(
                        """
                        SELECT id, src_noun, tgt_noun, e_tgt_vec, last_active_turn
                          FROM semantic_edge
                         WHERE verb_type = 'mentions'
                           AND (
                               src_noun = ANY($1::int[])
                               OR tgt_noun = ANY($1::int[])
                           )
                        """,
                        destination_ids,
                    )
                    if destination_ids
                    else []
                )

            outgoing: dict[int, list[Any]] = {}
            for edge in edge_rows:
                outgoing.setdefault(int(edge["src_noun"]), []).append(edge)

            candidates: list[tuple[float, WalkRow, WalkHypothesis]] = []
            for hypothesis in active:
                for edge in outgoing.get(hypothesis.noun_id, []):
                    src_vec = _parse_pgvector(edge["e_src_vec"])
                    tgt_vec = _parse_pgvector(edge["e_tgt_vec"])
                    src_cos = _cosine_similarity(q_unit, src_vec)
                    tgt_cos = _cosine_similarity(q_unit, tgt_vec)
                    if src_cos is None or tgt_cos is None:
                        continue
                    src_align = clamp_cos(src_cos)
                    tgt_align = clamp_cos(tgt_cos)

                    incident_vectors: list[list[float]] = []
                    target_id = int(edge["tgt_noun"])
                    cutoff = int(hypothesis.turn_id) - 32
                    for other in incident_rows:
                        if int(other["id"]) == int(edge["id"]):
                            continue
                        if target_id not in (
                            int(other["src_noun"]),
                            int(other["tgt_noun"]),
                        ):
                            continue
                        last_active = other["last_active_turn"]
                        if last_active is None or int(last_active) < cutoff:
                            continue
                        unit = _unit(_parse_pgvector(other["e_tgt_vec"]))
                        if unit:
                            incident_vectors.append(unit)

                    empty_incident = not incident_vectors
                    local_dir = query_dir = 0.0
                    if incident_vectors:
                        consensus = _unit(
                            [
                                sum(vec[i] for vec in incident_vectors)
                                / len(incident_vectors)
                                for i in range(len(incident_vectors[0]))
                            ]
                        )
                        local_dir = _cosine_similarity(tgt_vec, consensus) or 0.0
                        query_dir = _cosine_similarity(tgt_vec, q_unit) or 0.0
                    decay = consensus_decay(
                        empty_incident=empty_incident,
                        local_dir=local_dir,
                        query_dir=query_dir,
                        hop=hop,
                    )
                    c, _composite, score = beam_score(
                        sim=hypothesis.sim,
                        src_align=src_align,
                        tgt_align=tgt_align,
                        prov_boost=provenance_boost(
                            hypothesis.turn_id,
                            list(edge["provenance_turns"] or []),
                        ),
                        decay=decay,
                        magnitude=float(edge["magnitude"]),
                    )
                    if score < 0.05:
                        continue

                    audit = {
                        "session_id": hypothesis.session_id,
                        "turn_id": hypothesis.turn_id,
                        "chunk_id": hypothesis.chunk_id,
                        "hop": hop,
                        "provenance_turns": list(edge["provenance_turns"] or []),
                    }
                    row = WalkRow(
                        (
                            {
                                "id": str(edge["src_noun"]),
                                "name": str(edge["src_label"]),
                                "label": "Noun",
                            },
                            "mentions",
                            {
                                "id": str(edge["tgt_noun"]),
                                "name": str(edge["tgt_label"]),
                                "label": "Noun",
                            },
                            float(edge["magnitude"]),
                            c,
                            decay,
                            score,
                        ),
                        audit=audit,
                    )
                    child = WalkHypothesis(
                        noun_id=int(edge["tgt_noun"]),
                        chunk_id=hypothesis.chunk_id,
                        session_id=hypothesis.session_id,
                        turn_id=hypothesis.turn_id,
                        sim=hypothesis.sim,
                        chunk_vec=hypothesis.chunk_vec,
                    )
                    candidates.append((score, row, child))

            candidates.sort(key=lambda item: item[0], reverse=True)
            width = max(k * 4, 16) if hop == 1 else max(k * 2, 8)
            chosen = candidates[:width]
            selected_rows.extend(item[1] for item in chosen)
            active = [item[2] for item in chosen]

        return selected_rows

@dataclass(frozen=True)
class _ExpandSettings:
    """Expansion parameters; legacy defaults (provider call sites)."""

    vector_k: int = 12
    hops: int = 2
    max_paths: int = 16


@dataclass(frozen=True)
class PathResult:
    """``expand_paths`` outcome: trimmed path dicts plus diagnostics."""

    paths: tuple = ()
    hypotheses: int = 0
    walk_rows: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "paths": [dict(p) for p in self.paths],
            "hypotheses": self.hypotheses,
            "walk_rows": self.walk_rows,
        }


async def owner_scoped_paths(store: Any, owner: str | None, paths: List[dict]) -> List[dict]:
    """Drop graph paths with no provenance from this memory owner.

    Identical logic to legacy ``provider._owner_scoped_paths``; the owner
    and the store's ``owned_turn_ids`` lookup are explicit parameters.
    Legacy returned paths untrimmed when the owner was falsy or the lookup
    was missing; that branch is preserved here but unreachable through the
    API binding, which always passes the handle owner.
    """
    lookup = getattr(store, "owned_turn_ids", None)
    if not owner or not callable(lookup) or not paths:
        return paths
    candidate: set[int] = set()
    for p in paths:
        for tid in p.get("provenance_turns") or []:
            try:
                candidate.add(int(tid))
            except (TypeError, ValueError):
                continue
    owned = await lookup(sorted(candidate), owner) if candidate else set()
    kept: List[dict] = []
    for p in paths:
        mine = []
        for tid in p.get("provenance_turns") or []:
            try:
                if int(tid) in owned:
                    mine.append(int(tid))
            except (TypeError, ValueError):
                continue
        if not mine:
            continue
        kept.append({**p, "provenance_turns": mine})
    return kept


async def expand_paths(
    store: Any,
    owner: str | None,
    seeds: List[dict],
    q_vec: list[float] | None,
    settings: _ExpandSettings | None = None,
) -> PathResult:
    """Assemble owner-scoped graph paths for vector-search seeds.

    Identical logic to legacy ``provider._expand_paths``: passports for
    conversation seeds -> walk hypotheses -> ``expand_graph`` (hops=2,
    k=settings.vector_k) -> triple rows deduped by chunk/turn/hop/triple,
    provenance-trimmed to ``owner``, capped at ``settings.max_paths`` (16).
    """
    settings = settings or _ExpandSettings()
    if not seeds or store is None or not q_vec:
        return PathResult()
    conversation_seeds = [s for s in seeds if s.get("src") == "conversation"]
    conv_ids = [
        int(str(s["id"]).removeprefix("conv_"))
        for s in conversation_seeds
        if str(s.get("id") or "").removeprefix("conv_").isdigit()
    ]
    passports = await store.passports_for_conversations(conv_ids)
    seeds_by_chunk = {
        (
            str(s["id"])
            if str(s["id"]).startswith("conv_")
            else f"conv_{s['id']}"
        ): s
        for s in conversation_seeds
    }
    hypotheses: list[WalkHypothesis] = []
    for passport in passports:
        seed = seeds_by_chunk.get(str(passport.get("chunk_id") or ""))
        if seed is None:
            continue
        chunk_vec = parse_embedding(seed.get("embedding"))
        if not chunk_vec:
            continue
        hypotheses.append(
            WalkHypothesis(
                noun_id=int(passport["noun_id"]),
                chunk_id=str(passport["chunk_id"]),
                session_id=str(passport.get("session_id") or ""),
                turn_id=int(passport["turn_id"]),
                sim=float(seed["similarity"]),
                chunk_vec=chunk_vec,
            )
        )
    if not hypotheses:
        return PathResult()
    rows = await store.expand_graph(
        hypotheses,
        q_vec=q_vec,
        hops=settings.hops,
        k=int(settings.vector_k),
    )
    paths: List[dict] = []
    seen: set[str] = set()
    for row in rows:
        audit = getattr(row, "audit", {}) or {}
        n, rel, m = row[0], row[1], row[2]
        w = float(row[3]) if len(row) > 3 else 0.5
        c = float(row[4]) if len(row) > 4 else 0.5
        decay = float(row[5]) if len(row) > 5 else 0.5
        if len(row) <= 6:
            continue
        score = float(row[6])
        triple = format_triple(n, rel, m)
        if not triple or "->" not in triple:
            continue
        triple = f"{triple} w={w:.2f} c={c:.2f}"
        dedup_key = (
            f"{audit.get('chunk_id')}:{audit.get('turn_id')}:"
            f"{audit.get('hop')}:{triple}"
        )
        if dedup_key in seen:
            continue
        seen.add(dedup_key)
        src = parse_agtype_vertex(n) or {}
        dst = parse_agtype_vertex(m) or {}
        paths.append({
            "from_vid": str(src.get("id") or ""),
            "from_name": str(src.get("name") or ""),
            "to_name": str(dst.get("name") or ""),
            "triple": triple,
            "rel": "" if rel is None else str(rel).strip('"'),
            "weight": w,
            "cosine": c,
            "decay": decay,
            "score": score,
            "session_id": audit.get("session_id"),
            "turn_id": audit.get("turn_id"),
            "chunk_id": audit.get("chunk_id"),
            "hop": audit.get("hop"),
            "provenance_turns": list(audit.get("provenance_turns") or []),
        })
    paths = await owner_scoped_paths(store, owner, paths)
    return PathResult(
        paths=tuple(paths[: settings.max_paths]),
        hypotheses=len(hypotheses),
        walk_rows=len(rows),
    )
