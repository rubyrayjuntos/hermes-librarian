"""Memory tool semantics: search/get over the core store (#334 PR 6 stage 2).

Identical logic to legacy ``provider._amemory_search`` /
``provider._amemory_get`` (Spec 8, T8.3). Adaptations, disclosed: provider
attributes become explicit parameters (store context, embedder, owner,
``_PrefetchSettings``); the provider's ``self._last_recall_src`` mutation
becomes the returned ``recall_src``; the rendered payload dict is returned
as data and the exact rendered text is the payload's JSON form the legacy
tool returned (``rendered`` field carries the inner block). Tool schemas,
call budgets and host registration stay with the adapter (#353).

Settings values come from ``_PrefetchSettings`` (legacy config defaults),
not the provider getattr fallbacks (full_span_cap 4 / span_chars 600 /
span_window "head") that only fired on attribute-missing config objects.

Caps: ``MEMORY_GET_MAX_IDS`` / ``MEMORY_SEARCH_MAX_K`` are the legacy
config defaults (``memory_get_max_ids=10``, ``memory_search_max_k=10``,
config.py:110-111); hosts may narrow them per call, never widen.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Dict

from ._prefetch import SECRET_RE, _aembed_and_search, _aspan_overlays, _PrefetchSettings
from ._rendering import (
    format_fetched_spans,
    format_span_injection,
    parse_span_ref,
    span_ref,
    src_ref,
)

logger = logging.getLogger(__name__)

MEMORY_GET_MAX_IDS = 10
MEMORY_SEARCH_MAX_K = 10


@dataclass(frozen=True)
class SearchMemoryResult:
    payload: dict[str, Any]
    rendered: str
    recall_src: tuple = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "result": self.rendered,
            "payload": dict(self.payload),
            "recall_src": list(self.recall_src),
        }


@dataclass(frozen=True)
class GetMemoryResult:
    payload: dict[str, Any]
    rendered: str
    recall_src: tuple = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "result": self.rendered,
            "payload": dict(self.payload),
            "recall_src": list(self.recall_src),
        }


async def memory_search_core(
    store: Any,
    embedder: Any,
    owner: str,
    query: str,
    k: int,
    settings: _PrefetchSettings | None = None,
    *,
    max_k: int = MEMORY_SEARCH_MAX_K,
) -> SearchMemoryResult:
    """Legacy ``_amemory_search`` body: same embed+vector_search prefetch uses."""
    settings = settings or _PrefetchSettings()
    from ._tokens import injection_token_cap

    k = max(0, min(int(k), int(max_k)))
    _emb, seeds = await _aembed_and_search(store, embedder, owner, query, k, (), ())
    items: list[dict] = []
    for s in seeds:
        # Recall-first (2026-12-14): no similarity floor; the k hits are returned by score.
        if SECRET_RE.search(s.get("content") or ""):
            continue
        src = s.get("src")
        turn_id = None
        raw_id = str(s.get("id") or "").removeprefix("conv_")
        if src == "conversation" and raw_id.isdigit():
            turn_id = int(raw_id)
        items.append({
            "ref": span_ref(src, s.get("id")),
            "turn_id": turn_id,
            "src": src,
            "content": s.get("content") or "",
            "speaker": "doc" if src in ("doc_chunk", "memory_entry") else "unknown",
            "uptake": "unknown",
            "created_at": str(s.get("ts") or ""),
            "score": s.get("similarity"),
        })
    conv_ids = [i["turn_id"] for i in items if i["turn_id"] is not None]
    role_fetch = getattr(store, "conversations_by_ids", None)
    if conv_ids and callable(role_fetch):
        try:
            rows = await role_fetch(conv_ids, agent_identity=owner)
            roles = {int(r["id"]): r.get("role") for r in rows}
        except Exception:
            logger.exception("memory_search role lookup failed")
            roles = {}
        for i in items:
            if i["turn_id"] is not None and roles.get(i["turn_id"]):
                i["speaker"] = roles[i["turn_id"]]
    await _aspan_overlays(store, items)
    block = format_span_injection(
        items,
        token_budget=injection_token_cap(settings.max_tokens),
        full_span_cap=int(settings.full_span_cap),
        pointer_cap=int(settings.pointer_cap),
        pointer_token_budget=int(settings.pointer_token_budget),
        match_query=(query if settings.span_window == "match" else None),
        span_chars=int(settings.span_chars),
    ) if items else ""
    recall_src = [s for s in (src_ref(i["ref"]) for i in items) if s]
    payload: Dict[str, Any] = {"result": block or "no matches"}
    return SearchMemoryResult(
        payload=payload, rendered=payload["result"], recall_src=tuple(recall_src))


async def memory_get_core(
    store: Any,
    owner: str,
    ids: list,
    offset: int = 0,
    settings: _PrefetchSettings | None = None,
    *,
    max_ids: int = MEMORY_GET_MAX_IDS,
) -> GetMemoryResult:
    """Legacy ``_amemory_get`` body: source-qualified, owner-scoped fetch."""
    settings = settings or _PrefetchSettings()
    from ._tokens import injection_token_cap

    ids = list(ids or [])[: max(0, int(max_ids))]
    results: Dict[str, str] = {}
    wanted: list[tuple[str, str, Any]] = []  # (key shown to caller, src, id)
    for raw in ids:
        parsed = parse_span_ref(raw)
        if parsed is None:
            results[str(raw)] = "invalid id"
            continue
        src, key = parsed
        wanted.append((str(raw).strip() if isinstance(raw, str) else str(raw), src, key))

    def _ids(src: str) -> list:
        return list(dict.fromkeys(k for _, s, k in wanted if s == src))

    found: Dict[tuple[str, str], dict] = {}
    if store is not None:
        conv_ids = _ids("conversation")
        if conv_ids:
            for r in await store.conversations_by_ids(
                conv_ids, agent_identity=owner
            ):
                found[("conversation", str(int(r["id"])))] = {
                    "turn_id": int(r["id"]),
                    "speaker": r.get("role") or "unknown",
                    "created_at": str(r.get("ts") or ""),
                    "content": r.get("content") or "",
                }
        mem_ids = _ids("memory_entry")
        mem_fetch = getattr(store, "memory_entries_by_ids", None)
        if mem_ids and callable(mem_fetch):
            for r in await mem_fetch(mem_ids, agent_identity=owner):
                found[("memory_entry", str(int(r["id"])))] = {
                    "speaker": "doc",
                    "created_at": str(r.get("created_at") or ""),
                    "content": r.get("content") or "",
                }
        doc_ids = _ids("doc_chunk")
        doc_fetch = getattr(store, "doc_chunks_by_ids", None)
        if doc_ids and callable(doc_fetch):
            for r in await doc_fetch(doc_ids):
                found[("doc_chunk", str(r["id"]))] = {
                    "speaker": "doc",
                    "created_at": str(r.get("created_at") or ""),
                    "content": r.get("content") or "",
                }
    items = []
    seen: set[tuple[str, str]] = set()
    for shown, src, key in wanted:
        row = found.get((src, str(key)))
        if row is None:
            results[shown] = "not found"
            continue
        if (src, str(key)) in seen:
            continue
        seen.add((src, str(key)))
        item = dict(row)
        item["ref"] = span_ref(src, key)
        item.setdefault("uptake", "unknown")
        items.append(item)
    await _aspan_overlays(store, items)
    block, truncated, omitted = (
        format_fetched_spans(
            items,
            token_budget=injection_token_cap(settings.max_tokens),
            offset=offset,
        )
        if items else ("", {}, [])
    )
    recall_src = [
        s for s in (src_ref(i["ref"]) for i in items if i["ref"] not in omitted) if s
    ]
    payload: Dict[str, Any] = {"result": block or "no matches"}
    if truncated:
        payload["truncated"] = truncated
    if omitted:
        payload["omitted"] = omitted
        payload["omitted_note"] = "output budget reached -- fetch these ids in another call"
    if results:
        payload["not_found_or_invalid"] = results
    return GetMemoryResult(
        payload=payload, rendered=payload["result"], recall_src=tuple(recall_src))
