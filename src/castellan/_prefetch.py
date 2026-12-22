"""Private core prefetch assembly + config binding (CAP-032, #334).

Extracted from the legacy provider's ``_aprefetch`` orchestration and its
helpers. Bodies are identical to legacy except for the disclosed receiver
adaptations: ``self.config`` -> :class:`_PrefetchSettings`, ``self.store``
-> the core storage context, ``self.embedder``/``self._agent_identity`` ->
explicit parameters, provider attribute mutation -> :class:`PrefetchResult`
diagnostics, and legacy imports -> their extracted core equivalents.
The sync ``prefetch()`` wrapper, decision-log and shadow scheduling stay
host-side; the host fires them from the result diagnostics. The legacy
provider remains unchanged as the matched comparator; nothing here is
wired into a live path or public API yet (#324 binds it later).
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
from collections.abc import Awaitable, Sequence
from dataclasses import dataclass, field
from typing import Any, Callable, List, Optional

from ._adaptive import ADAPTIVE_RULES, gap_depth, sessions_depth
from ._lexical import LEXICAL_MATCHES, fuse_seeds
from ._quantities import attach_aggregate, classify_aggregate, format_aggregate_line
from ._rendering import format_facts, format_span_injection, format_supersession, span_ref, src_ref
from ._retrieve_hybrid import retrieve_hybrid
from .embedding import vec_to_literal
from .storage import clamp_hnsw_ef_search

logger = logging.getLogger(__name__)

SECRET_RE = re.compile(r"api[_-]?key|secret|password|BEGIN PRIVATE", re.I)

SRC_REF_MAX = 32  # decision_log.SRC_REF_MAX: the bound on one recall's src list

# Sprint 6: question routes that add the lexical arm when question_routing is on.
ROUTED_LEXICAL = frozenset({"count", "sum", "date_diff"})

# Legacy config.QUANTITY_AGGREGATE_ROUTES: routes the config parser keeps.
_QUANTITY_AGGREGATE_ROUTES = ("count", "sum", "sum_money", "sum_duration", "date_diff", "latest")


@dataclass(frozen=True)
class _PrefetchSettings:
    """Resolved retrieval settings, host-populated (warm-up pattern).

    Defaults are the legacy ``config.py`` defaults, NOT the provider's
    ``getattr`` fallbacks where the two disagree (tiered_injection,
    full_span_cap, span_chars, span_window): the fallbacks only fire on a
    config object missing the attribute, which this dataclass never is.

    Validation mirrors the legacy config parser's effective values:
    ``retrieval_mode`` raises on an unknown value (legacy raises);
    ``lexical_match``/``adaptive_k_rule``/``neighbor_source``/
    ``span_window`` silently keep the default on an unknown value
    (legacy silently keeps the default); ``neighbor_radius`` clamps to
    >= 1; ``quantity_aggregate_routes`` is filtered to known routes.
    """

    vector_k: int = 12
    min_similarity: float = 0.58
    max_tokens: int = 1200
    prefetch_timeout_s: float = 2.0
    retrieval_mode: str = "vector"
    lexical_arm: bool = False
    lexical_match: str = "all"
    recency_rrf: bool = False
    adaptive_k: bool = False
    adaptive_k_max: int = 48
    adaptive_k_rule: str = "gap"
    question_routing: bool = False
    quantity_aggregate: bool = False
    quantity_aggregate_routes: tuple[str, ...] = (
        "date_diff", "count", "sum_money", "sum_duration", "latest")
    hybrid_excerpts: bool = False
    tiered_injection: bool = True
    full_span_cap: int = 8
    span_chars: int = 400
    pointer_cap: int = 15
    pointer_token_budget: int = 300
    pointer_promote: bool = False
    span_window: str = "match"
    neighbor_radius: int = 1
    neighbor_source: str = "sql"

    def __post_init__(self) -> None:
        mode = str(self.retrieval_mode).strip().lower()
        if mode not in ("vector", "shadow", "hybrid"):
            raise ValueError(
                f"invalid retrieval_mode {self.retrieval_mode!r}; "
                "expected 'vector', 'shadow', or 'hybrid'")
        object.__setattr__(self, "retrieval_mode", mode)
        for name, allowed, default in (
            ("lexical_match", LEXICAL_MATCHES, "all"),
            ("adaptive_k_rule", ADAPTIVE_RULES, "gap"),
            ("neighbor_source", ("sql", "flower"), "sql"),
            ("span_window", ("head", "match"), "match"),
        ):
            value = str(getattr(self, name)).strip().lower()
            object.__setattr__(self, name, value if value in allowed else default)
        object.__setattr__(self, "neighbor_radius", max(1, int(self.neighbor_radius)))
        routes = self.quantity_aggregate_routes
        items = routes.split(",") if isinstance(routes, str) else list(routes or ())
        object.__setattr__(self, "quantity_aggregate_routes", tuple(
            r for r in (str(x).strip().lower() for x in items)
            if r in _QUANTITY_AGGREGATE_ROUTES))


@dataclass(frozen=True)
class PrefetchResult:
    """The rendered block plus every diagnostic the provider used to mutate.

    ``outcome`` is the legacy ``last_prefetch_outcome`` value
    (``ok``/``empty``/``timeout``/``error``); ``prefetch_timeouts`` is the
    cumulative timeout count (seed it via the ``prefetch_timeouts``
    parameter to keep the legacy counter across calls). ``selected_refs`` are the delivered span refs already
    materialized on the selected seeds; ``shadow_ids`` /
    ``shadow_latency_ms`` are the inputs the host needs to schedule the
    legacy shadow hook; the core schedules nothing itself.
    """

    block: str
    outcome: str = ""
    last_route: Optional[str] = None
    last_adaptive: Optional[dict] = None
    last_lexical_ms: Optional[float] = None
    lexical_turn_ids: tuple[int, ...] = ()
    recall_count: int = 0
    recall_src: tuple[str, ...] = ()
    selected_refs: tuple[Any, ...] = ()
    prefetch_timeouts: int = 0
    timeout_hybrid: bool = False
    shadow_ids: tuple[Any, ...] = ()
    shadow_latency_ms: dict = field(default_factory=dict)


@dataclass
class _Diagnostics:
    """Mutable per-call diagnostics; frozen into PrefetchResult at return.

    Field defaults are the legacy provider's reset-at-entry values.
    """

    outcome: str = ""
    last_route: Optional[str] = None
    last_adaptive: Optional[dict] = None
    last_lexical_ms: Optional[float] = None
    lexical_turn_ids: List[int] = field(default_factory=list)
    recall_count: int = 0
    recall_src: List[str] = field(default_factory=list)
    selected_refs: List[Any] = field(default_factory=list)
    prefetch_timeouts: int = 0
    timeout_hybrid: bool = False
    shadow_ids: List[Any] = field(default_factory=list)
    shadow_latency_ms: dict = field(default_factory=dict)

    def result(self, block: str) -> PrefetchResult:
        return PrefetchResult(
            block=block,
            outcome=self.outcome,
            last_route=self.last_route,
            last_adaptive=dict(self.last_adaptive) if self.last_adaptive else None,
            last_lexical_ms=self.last_lexical_ms,
            lexical_turn_ids=tuple(self.lexical_turn_ids),
            recall_count=self.recall_count,
            recall_src=tuple(self.recall_src),
            selected_refs=tuple(self.selected_refs),
            prefetch_timeouts=self.prefetch_timeouts,
            timeout_hybrid=self.timeout_hybrid,
            shadow_ids=tuple(self.shadow_ids),
            shadow_latency_ms=dict(self.shadow_latency_ms),
        )


def _mark_prefetch_timeout(diag: _Diagnostics, query: str, *, hybrid: bool = False) -> None:
    """Log a timed-out prefetch and count it. The return value stays ""."""
    count = diag.prefetch_timeouts + 1
    diag.prefetch_timeouts = count
    diag.outcome = "timeout"
    diag.timeout_hybrid = hybrid
    kind = "hybrid prefetch timeout" if hybrid else "prefetch timeout"
    logger.warning("%s query=%r timeouts=%s", kind, (query or "")[:80], count)


def _enrich_query(query: str, recent_topics: Sequence[str], recent_turns: Sequence[str]) -> str:
    parts = [query]
    if recent_topics:
        parts.append("Topics: " + ", ".join(recent_topics[-5:]))
    if recent_turns:
        parts.append("Recent: " + recent_turns[-1][:150])
    return " | ".join(parts)


def _budget_seeds(settings: _PrefetchSettings, seeds: List[dict]) -> List[dict]:
    from ._tokens import count_tokens, injection_token_cap


    out: List[dict] = []
    used = 40
    cap = injection_token_cap(settings.max_tokens)
    for s in seeds:
        excerpt = (s.get("content") or "")[:400]
        est = count_tokens(excerpt) + 8
        if used + est > cap:
            continue
        out.append(s)
        used += est
    return out


def _adaptive_split(settings: _PrefetchSettings, diag: _Diagnostics,
                    seeds: List[dict]) -> tuple[List[dict], List[dict]]:
    """Sprint 7: cut the ranked list at the stop-rule depth; return (seeds, tail).

    seeds is ranks 1..vector_k, handled exactly as with the flag off. tail is ranks
    vector_k+1..depth, secret-filtered, for the pointer tier only (decision A1; spec v0.2
    §3.3: a hit past vector_k never becomes a full span, above or below the floor, so the
    spans of a block are the flag-off spans).
    """

    k = int(settings.vector_k)
    k_max = max(k, int(settings.adaptive_k_max))
    rule = str(settings.adaptive_k_rule)
    if rule == "sessions":
        depth = sessions_depth([s.get("session_id") for s in seeds], k=k, k_max=k_max)
    else:
        rule = "gap"
        depth = gap_depth([float(s.get("similarity") or 0.0) for s in seeds], k=k, k_max=k_max)
    tail = [s for s in seeds[k:depth] if not SECRET_RE.search(s.get("content") or "")]
    diag.last_adaptive = {"rule": rule, "depth": int(depth), "tail": len(tail)}
    return seeds[:k], tail


def _adaptive_tail_payload(tail_rows: List[dict], selected: List[dict]) -> List[dict]:
    """Pointer-only render items for the tail, in rank order, minus ids already selected."""
    if not tail_rows:
        return []

    taken = {str(s.get("id")) for s in selected}
    out: List[dict] = []
    for s in tail_rows:
        if str(s.get("id")) in taken:
            continue
        raw_id = str(s.get("id") or "").removeprefix("conv_")
        out.append({
            "score": s.get("similarity"),
            "src": s.get("src"),
            "id": s.get("id"),
            "ref": span_ref(s.get("src"), s.get("id")),
            "content": (s.get("content") or "").strip(),
            "session_id": s.get("session_id"),
            "created_at": s.get("ts") or s.get("created_at"),
            "turn_id": int(raw_id) if s.get("src") == "conversation" and raw_id.isdigit() else None,
            "pointer_only": True,
        })
    return out


async def _aspan_overlays(store: Any, items: list) -> None:
    """Uptake + claim overlays for contract binning, applied in place to
    conversation items (``turn_id`` set). Shared by prefetch,
    memory_search and memory_get so the same stored evidence renders
    with the same provenance on every path. Pre-migration stores
    (42P01) degrade quietly to uptake-unknown; TimeoutError propagates
    so a caller's deadline still wins."""
    overlay_fetcher: Callable[[list], Awaitable[dict]] | None = getattr(
        store, "span_overlays", None
    )
    ids = [s["turn_id"] for s in items if s.get("turn_id") is not None]
    if not ids or not callable(overlay_fetcher):
        return
    try:
        overlays = await overlay_fetcher(ids)
    except TimeoutError:
        raise
    except Exception as exc:
        # 42P01 undefined_table = pre-migration store: quiet skip.
        # Anything else is a real failure and stays loud.
        if getattr(exc, "sqlstate", "") == "42P01":
            logger.debug("span overlay tables absent (pre-migration)")
        else:
            logger.exception("overlay fetch failed")
        overlays = {}
    for s in items:
        if s.get("turn_id") is None:
            continue
        ov = overlays.get(s.get("turn_id")) or {}
        if ov.get("uptake"):
            s["uptake"] = ov["uptake"]
        s["live_claims"] = ov.get("live_claims", 0)
        if ov.get("retracted"):
            s["retracted"] = ov["retracted"]


async def _asupersession_block(store: Any, owner: str, aq, deadline: float, cap: int) -> str:
    """Sprint 6 latest route: the current-and-previous claim block, or "".

    Owner-scoped read through store.current_and_previous_claims; a missing method,
    no terms, no interval, a failure or a timeout all give "" (today's bytes).
    Nothing from the query or the rows is logged.
    """
    fetch = getattr(store, "current_and_previous_claims", None)
    terms = list(getattr(aq, "item_tokens", ()) or ())
    if not callable(fetch) or not terms:
        return ""
    try:
        async with asyncio.timeout_at(deadline):
            rows = await fetch(owner, terms, limit=2)
    except TimeoutError:
        logger.warning("latest claim block timed out; excerpts only")
        return ""
    except Exception:
        logger.warning("latest claim block failed; excerpts only", exc_info=True)
        return ""

    rows = [r for r in (rows or []) if not SECRET_RE.search(str(r.get("fact_text") or ""))]
    return format_supersession(rows, token_budget=min(300, max(0, int(cap) // 4)))


async def _aquantity_line(store: Any, embedder: Any, owner: str,
                          settings: _PrefetchSettings, query: str, deadline: float) -> str:
    """The prefetch aggregate line, or "" (flag off, lookup route, no store method, miss-by-error).

    Owner-scoped SQL only, no model. A failure or timeout drops the line and
    keeps today's excerpts; it never fails the prefetch. Nothing from the
    query or the rows is logged.
    """
    if not bool(settings.quantity_aggregate):
        return ""

    aq = classify_aggregate(query)
    if aq.route == "lookup":
        return ""
    enabled = tuple(settings.quantity_aggregate_routes or ())
    if aq.route not in enabled and not (aq.route == "sum" and f"sum_{aq.unit_class}" in enabled):
        return ""  # a disabled route keeps today's bytes
    fetch = getattr(store, "aggregate_quantities", None)
    if not callable(fetch):
        return ""
    by_turns = getattr(store, "date_diff_from_turns", None)
    embedder = embedder
    try:
        async with asyncio.timeout_at(deadline):
            result = None
            if aq.route == "date_diff" and len(aq.item_phrases) == 2 and callable(by_turns) and embedder:
                # The two named events' own turns, found by embedding each event phrase.
                vecs = await embedder.embed_texts(list(aq.item_phrases), as_query=True)
                if vecs and len(vecs) == 2 and all(vecs):
                    result = await by_turns(owner, aq, [vec_to_literal(v) for v in vecs])
            if result is None:
                result = await fetch(owner, aq)
    except TimeoutError:
        logger.warning("quantity aggregate timed out; excerpts only")
        return ""
    except Exception:
        logger.warning("quantity aggregate failed; excerpts only", exc_info=True)
        return ""
    if aq.route != "date_diff" and (result.value is None or result.rows == 0):
        return ""  # Sprint 4b: a count / sum / latest miss injects nothing (flag-off bytes)
    return format_aggregate_line(result)


async def _aembed_and_search(store: Any, embedder: Any, owner: str, query: str, k: int,
                             recent_topics: Sequence[str], recent_turns: Sequence[str],
                             ) -> tuple[Optional[list], List[dict]]:
    """Shared embed+vector_search call. Spec 8 (T8.3, test 6/7): both
    prefetch() and memory_search() call this SAME helper, so the two
    paths can never independently drift -- one query, one place.
    Returns (embedding, seeds) -- callers needing just the seeds can
    ignore the first element."""

    from ._tokens import QUERY_TOKEN_CAP, truncate_tokens

    enriched = _enrich_query(query, recent_topics, recent_turns)
    emb = await embedder.embed_text(
        truncate_tokens(enriched, QUERY_TOKEN_CAP), as_query=True
    ) if embedder else None
    if not (emb and store):
        return emb, []
    seeds = await store.vector_search(
        vec_to_literal(emb), k, agent_identity=owner,
    )
    return emb, seeds


async def _afuse_retrieval(store: Any, owner: str, settings: _PrefetchSettings,
                           diag: _Diagnostics, query: str, emb, kept_seeds: list,
                           *, lexical: Optional[bool] = None) -> tuple[list, bool]:
    """Sprint 5: RRF-fuse vector seeds with lexical hits and/or a recency list.

    Returns (seeds, fused). fused=False means the seeds are untouched and the
    block is byte-identical to both flags off (no hits, lexical unavailable
    or failed with recency off). Lexical hits skip min_similarity but not
    SECRET_RE; the packer's cap still bounds the block. lexical (Sprint 6) overrides
    lexical_arm for one call, so question_routing can turn the arm on per route.
    """

    recency = bool(settings.recency_rrf)
    lexical_on = bool(settings.lexical_arm) if lexical is None else bool(lexical)
    lexical_rows: list = []
    if lexical_on:
        search = getattr(store, "lexical_search", None)
        rows = None
        if callable(search):
            t = time.perf_counter()
            try:
                rows = await search(
                    query, int(settings.vector_k),
                    agent_identity=owner,
                    vec_literal=vec_to_literal(emb) if emb else None,
                    match=str(settings.lexical_match),
                )
            except TimeoutError:
                raise
            except Exception:
                logger.warning("lexical_search failed; vector seeds only", exc_info=True)
                rows = None
            finally:
                diag.last_lexical_ms = (time.perf_counter() - t) * 1000
        else:
            logger.warning("lexical_arm is on but the store has no lexical_search")
        lexical_rows = [r for r in (rows or []) if not SECRET_RE.search(r.get("content") or "")]
        turn_ids: List[int] = []
        for r in lexical_rows:
            raw = str(r.get("id") or "").removeprefix("conv_")
            if r.get("src", "conversation") == "conversation" and raw.isdigit():
                turn_ids.append(int(raw))
        diag.lexical_turn_ids = list(dict.fromkeys(turn_ids))
    if not lexical_rows and not recency:
        return kept_seeds, False
    return fuse_seeds(kept_seeds, lexical_rows, recency=recency), True


async def prefetch_core(store: Any, embedder: Any, owner: str, query: str,
                        settings: Optional[_PrefetchSettings] = None, *,
                        recent_topics: Sequence[str] = (),
                        recent_turns: Sequence[str] = (),
                        prefetch_timeouts: int = 0) -> PrefetchResult:
    """Core prefetch assembly: legacy ``_aprefetch`` with explicit inputs.

    Returns the rendered block plus diagnostics (see PrefetchResult).
    Timeout segments return an empty block with outcome ``timeout``;
    other failures propagate exactly as legacy ``_aprefetch`` raised
    them to its sync wrapper. Shadow scheduling and decision logging
    are host-side, from the result diagnostics.
    """
    settings = settings or _PrefetchSettings()
    diag = _Diagnostics(prefetch_timeouts=prefetch_timeouts)
    t0 = time.perf_counter()
    # Sprint 7 (adaptive k): inert in hybrid mode; vector_k, the floor and the cap unchanged.
    adaptive_on = bool(settings.adaptive_k) and (
        settings.retrieval_mode != "hybrid")
    k_query = int(settings.vector_k)
    if adaptive_on:
        k_query = max(k_query, int(settings.adaptive_k_max))
    tail_rows: List[dict] = []
    # Sprint 6 (spec 2026-12-13 §3.1): route the question when question_routing is on.
    route_q = None
    if bool(settings.question_routing):

        try:
            route_q = classify_aggregate(query)
            diag.last_route = route_q.route
        except Exception:
            logger.warning("question routing failed; lookup bytes", exc_info=True)
            route_q = None
    lexical_on = bool(settings.lexical_arm) or (
        route_q is not None and route_q.route in ROUTED_LEXICAL)
    deadline = asyncio.get_running_loop().time() + settings.prefetch_timeout_s
    try:
        async with asyncio.timeout_at(deadline):
            t_embed = time.perf_counter()
            emb, seeds = await _aembed_and_search(store, embedder, owner, query, k_query, recent_topics, recent_turns)
            if adaptive_on:
                seeds, tail_rows = _adaptive_split(settings, diag, seeds)
            t_vec = time.perf_counter()
            logger.info(
                "prefetch k=%s hnsw.ef_search=%s seeds=%s",
                settings.vector_k,
                clamp_hnsw_ef_search(getattr(store, "hnsw_ef_search", 100)),
                len(seeds),
            )
            # Recall-first packing (2026-12-14): in vector mode min_similarity is no
            # longer a hard reject. Every owner-scoped top-k hit stays a candidate and the
            # #168 real-token packer decides by score what fits the cap. Hybrid mode keeps
            # the floor on its seeds (unchanged).
            floor_seeds = settings.retrieval_mode == "hybrid"
            kept_seeds = []
            for s in seeds:
                if floor_seeds and s["similarity"] < settings.min_similarity:
                    continue
                if SECRET_RE.search(s["content"] or ""):
                    continue
                kept_seeds.append(s)
            fused = False
            if lexical_on or bool(settings.recency_rrf):
                kept_seeds, fused = await _afuse_retrieval(store, owner, settings, diag, 
                    query, emb, kept_seeds, lexical=lexical_on)
            # The rendered block (format_span_injection) does not read graph
            # paths, so walking here cost ~600 ms per prompt for nothing.
            # The graph layer plan (Task 7) replaces this with a facts block.
            # Dead by construction (paths always []): the extra_ids /
            # conversations_by_ids hydration below never executes;
            # kept verbatim, that store read is not extracted.
            paths: List[dict] = []
            t_graph = time.perf_counter()
    except TimeoutError:
        _mark_prefetch_timeout(diag, query)
        return diag.result("")


    seed_turn_ids: set[int] = set()
    for s in kept_seeds:
        if s.get("src") != "conversation":
            continue
        raw = str(s.get("id") or "").removeprefix("conv_")
        if raw.isdigit():
            seed_turn_ids.add(int(raw))

    extra_ids: list[int] = []
    extra_seen: set[int] = set()
    for p in paths:
        for tid in p.get("provenance_turns") or []:
            try:
                n = int(tid)
            except (TypeError, ValueError):
                continue
            if n in seed_turn_ids or n in extra_seen:
                continue
            extra_seen.add(n)
            extra_ids.append(n)
    bodies: dict[int, dict] = {}
    fetcher = getattr(store, "conversations_by_ids", None)
    if extra_ids and callable(fetcher):
        try:
            async with asyncio.timeout_at(deadline):
                fetched_rows = await fetcher(extra_ids)
        except TimeoutError:
            _mark_prefetch_timeout(diag, query)
            return diag.result("")
        for row in fetched_rows:
            try:
                bodies[int(row["id"])] = row
            except (TypeError, ValueError, KeyError):
                continue
    for p in paths:
        if p.get("content"):
            continue
        for tid in p.get("provenance_turns") or []:
            try:
                row = bodies.get(int(tid))
            except (TypeError, ValueError):
                continue
            if not row or not (row.get("content") or "").strip():
                continue
            p["content"] = str(row.get("content") or "").strip()
            p["turn_id"] = int(tid)
            p["session_id"] = row.get("session_id")
            p["created_at"] = row.get("ts")
            break

    seed_payload = []
    for s in kept_seeds:
        chunk_id = (
            str(s.get("id") or "")
            if str(s.get("id") or "").startswith("conv_")
            else f"conv_{s.get('id')}"
        )
        attached = (
            [p for p in paths if p.get("chunk_id") == chunk_id]
            if s.get("src") == "conversation"
            else []
        )
        best_w = best_c = best_decay = best_score = None
        if attached:
            p0 = attached[0]
            best_w = p0.get("weight")
            best_c = p0.get("cosine")
            best_decay = p0.get("decay")
            best_score = p0.get("score")
        turn_id = None
        raw_id = str(s.get("id") or "").removeprefix("conv_")
        if s.get("src") == "conversation" and raw_id.isdigit():
            turn_id = int(raw_id)
        seed_payload.append({
            "score": s["similarity"],
            "src": s.get("src"),
            "id": s.get("id"),
            # PR #117 review: source-qualified id for rendering, so a
            # memory_entry/doc_chunk pointer is fetchable by memory_get.
            "ref": span_ref(s.get("src"), s.get("id")),
            "content": (s.get("content") or "").strip(),
            "paths": attached[:3],
            "session_id": s.get("session_id"),
            "created_at": s.get("ts") or s.get("created_at"),
            "turn_id": turn_id,
            "best_weight": best_w,
            "best_cosine": best_c,
            "best_decay": best_decay,
            "best_score": best_score,
        })
        if fused:
            seed_payload[-1]["rank_score"] = s.get("rank_score")
    if fused:
        seed_payload.sort(key=lambda x: x["rank_score"], reverse=True)
    else:
        seed_payload.sort(key=lambda x: x["score"], reverse=True)
    selected = _budget_seeds(settings, seed_payload)

    diag.recall_count = len(selected)
    diag.recall_src = [
        ref for ref in (src_ref(s.get("ref")) for s in selected) if ref is not None
    ][:SRC_REF_MAX]
    # Diagnostic-only delivered refs (HM-00B EvidenceResult later):
    # exact span refs already materialized on the selected seeds.
    diag.selected_refs = [s.get("ref") for s in selected]
    tail_payload = _adaptive_tail_payload(tail_rows, selected)
    # Provenance-first packing: speaker + ±1 neighbor per hit, two bins.
    # Neighbors are packed context (never embedded); uptake stays unknown
    # until the classifier runs. Revert to format_injection(selected) below
    # to restore seed+path rendering.
    neighbor_fetcher: Callable[[list], Awaitable[dict]] | None = getattr(
        store, "conversations_neighbors", None
    )
    neighbor_map: dict = {}
    if selected and callable(neighbor_fetcher):
        try:
            async with asyncio.timeout_at(deadline):
                hit_turn_ids = [s["turn_id"] for s in selected if s.get("turn_id")]
                neighbor_map = await neighbor_fetcher(hit_turn_ids)
        except TimeoutError:
            _mark_prefetch_timeout(diag, query)
            return diag.result("")
        except Exception:
            logger.exception("neighbor fetch failed")
            neighbor_map = {}
    for s in selected:
        if s.get("src") in ("doc_chunk", "memory_entry"):
            s["role"] = "doc"
            continue
        nb = neighbor_map.get(s.get("turn_id")) or {}
        if nb.get("self_role"):
            s["role"] = nb["self_role"]
        for key in ("prev", "next"):
            row = nb.get(key) or {}
            body = str(row.get("content") or "")
            if not body.strip() or SECRET_RE.search(body):
                continue
            s[key] = {
                "turn_id": row.get("turn_id"),
                "role": row.get("role"),
                "content": body,
                "ts": row.get("ts"),
            }
    # Sprint 9: session window (off by default). Replaces prev/next with scored neighbours.
    radius = max(1, int(settings.neighbor_radius or 1))
    source = str(settings.neighbor_source or "sql")
    if selected and (radius > 1 or source == "flower"):
        fetch_name = "flower_window" if source == "flower" else "conversations_window"
        window_fetch = getattr(store, fetch_name, None)
        window_map: dict = {}
        if callable(window_fetch):
            try:
                async with asyncio.timeout_at(deadline):
                    window_map = await window_fetch(
                        [s["turn_id"] for s in selected if s.get("turn_id")], radius,
                        vec_to_literal(emb), agent_identity=owner)
            except TimeoutError:
                _mark_prefetch_timeout(diag, query)
                return diag.result("")
            except Exception:
                logger.exception("%s failed", fetch_name)
                window_map = {}
        seed_ids = {s.get("turn_id") for s in selected if s.get("turn_id") is not None}
        for s in selected:
            if s.get("src") in ("doc_chunk", "memory_entry"):
                continue
            s.pop("prev", None)
            s.pop("next", None)
            ctx = []
            for row in window_map.get(s.get("turn_id")) or []:
                body = str(row.get("content") or "")
                if row.get("turn_id") in seed_ids or not body.strip() or SECRET_RE.search(body):
                    continue
                ctx.append({"turn_id": row.get("turn_id"), "role": row.get("role"), "content": body,
                            "ts": row.get("ts"), "score": row.get("score"), "dist": row.get("dist")})
            if ctx:
                s["context"] = ctx
    # Uptake + claim overlays for contract binning. Same graceful
    # degradation as neighbors: pre-migration stores simply lack the
    # method and every hit packs as uptake-unknown.
    if selected:
        try:
            async with asyncio.timeout_at(deadline):
                await _aspan_overlays(store, selected)
        except TimeoutError:
            _mark_prefetch_timeout(diag, query)
            return diag.result("")

    # Sprint 4 (item 5): one SQL aggregate line for count/sum/date_diff/latest
    # questions, carved from the cap (never added to it). Flag off: "" and
    # the cap below is exactly today's.
    from ._tokens import count_tokens, injection_token_cap

    agg_line = await _aquantity_line(store, embedder, owner, settings, query, deadline)
    cap = injection_token_cap(settings.max_tokens)
    if agg_line:
        cap = max(1, cap - count_tokens(agg_line) - 4)

    # Sprint 6 latest route: current value and its previous interval ahead of the excerpts,
    # carved from the cap like the aggregate line. No interval: "" and today's cap.
    sup_block = ""
    if route_q is not None and route_q.route == "latest":
        sup_block = await _asupersession_block(store, owner, route_q, deadline, cap)
        if sup_block:
            cap = max(1, cap - count_tokens(sup_block) - 4)

    def render_excerpts(budget: int) -> str:
        if bool(settings.tiered_injection):
            # Spec 8: tiered injection, explicit opt-in via config.
            return format_span_injection(
                selected + tail_payload, token_budget=budget,
                full_span_cap=int(settings.full_span_cap),
                pointer_cap=int(settings.pointer_cap),
                pointer_token_budget=int(settings.pointer_token_budget),
                pointer_promote=bool(settings.pointer_promote),
                match_query=(query if settings.span_window == "match" else None),
                span_chars=int(settings.span_chars),
            )
        # Off (default): explicit "no cap" values reproduce the
        # exact pre-Spec-8 behavior -- format_span_injection's own
        # defaults are now tiered, so the gate must be enforced
        # HERE, not left to the function's defaults.
        return format_span_injection(
            selected, token_budget=budget,
            full_span_cap=10**9, pointer_cap=0, pointer_token_budget=0,
        )


    if settings.retrieval_mode == "hybrid":
        # hybrid_excerpts (Sprint 6): facts first, then the vector excerpts, in one cap.
        # Off: facts only, exactly as before (the Sprint 3 arm's 0.012 coverage).
        excerpts_on = bool(settings.hybrid_excerpts)
        try:

            async with asyncio.timeout_at(deadline):
                hybrid_result = await retrieve_hybrid(
                    store,
                    owner,
                    query,
                    vec_to_literal(emb),
                    kept_seeds,
                    lexical_turn_ids=list(diag.lexical_turn_ids) or None,
                )
            if excerpts_on:
                facts_block = format_facts(
                    hybrid_result["facts"], total_token_budget=max(0, cap // 3),
                ) if hybrid_result["facts"] else ""
                rest = max(1, cap - count_tokens(facts_block) - 4) if facts_block else cap
                block = attach_aggregate(render_excerpts(rest), facts_block)
            else:
                block = format_facts(
                    hybrid_result["facts"],
                    total_token_budget=cap,
                )
        except TimeoutError:
            _mark_prefetch_timeout(diag, query, hybrid=True)
            return diag.result("")
        except Exception:
            if not excerpts_on:
                diag.outcome = "error"
                logger.exception("hybrid prefetch failed")
                return diag.result("")
            logger.warning("hybrid facts failed; vector excerpts only", exc_info=True)
            block = render_excerpts(cap)
    else:
        block = render_excerpts(cap)
    if sup_block:
        block = attach_aggregate(block, sup_block)
    if agg_line:
        block = attach_aggregate(block, agg_line)
    if not (block or "").strip():
        logger.info("prefetch empty recall")
        diag.outcome = "empty"
    else:
        diag.outcome = "ok"
    graph_n = sum(len(s.get("paths") or []) for s in selected)
    logger.info(
        "prefetch seeds=%d graph=%d kept=%d chars=%d "
        "embed_ms=%.0f vector_ms=%.0f graph_ms=%.0f total_ms=%.0f",
        len(seeds), graph_n, len(selected), len(block),
        (t_embed - t0) * 1000, (t_vec - t_embed) * 1000,
        (t_graph - t_vec) * 1000, (time.perf_counter() - t0) * 1000,
    )
    diag.shadow_ids = [s.get("id") for s in selected]
    diag.shadow_latency_ms = {
        "embed": round((t_embed - t0) * 1000, 1),
        "vector": round((t_vec - t_embed) * 1000, 1),
        "total": round((time.perf_counter() - t0) * 1000, 1),
    }
    return diag.result(block)
