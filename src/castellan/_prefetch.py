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
from typing import Any, Callable, Dict, List, Optional

from ._adaptive import ADAPTIVE_RULES, gap_depth, sessions_depth
from ._lexical import LEXICAL_MATCHES, fuse_seeds
from ._quantities import attach_aggregate, classify_aggregate, format_aggregate_line
from ._rendering import format_facts, format_span_injection, format_supersession, span_ref, src_ref
from ._retrieve_hybrid import retrieve_hybrid
from ._tokens import QUERY_TOKEN_CAP, count_tokens, injection_token_cap, truncate_tokens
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
    parameter to keep the legacy counter across calls). ``shadow_ids`` /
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
