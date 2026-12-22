"""Shared core-owned injection packing (#310, #334).

The existing compatibility function delegates to the extracted renderer, using
its historical production defaults (8 full spans of 400 characters). Import
remains lazy: opening Castellan does not initialize the tokenizer. The legacy
provider is the frozen comparator until the separate adapter cutover (#353).
"""
from __future__ import annotations

from typing import Any

DEFAULT_FULL_SPAN_CAP = 8
DEFAULT_SPAN_CHARS = 400
DEFAULT_TOKEN_BUDGET = 1200
DEFAULT_POINTER_CAP = 15
DEFAULT_POINTER_TOKEN_BUDGET = 300
DEFAULT_NEIGHBOR_BODY_CHARS = 300


def pack_injection(
    spans: list[dict[str, Any]],
    *,
    token_budget: int = DEFAULT_TOKEN_BUDGET,
    full_span_cap: int = DEFAULT_FULL_SPAN_CAP,
    span_chars: int = DEFAULT_SPAN_CHARS,
    pointer_cap: int = DEFAULT_POINTER_CAP,
    pointer_token_budget: int = DEFAULT_POINTER_TOKEN_BUDGET,
    pointer_promote: bool = False,
    match_query: str | None = None,
    neighbor_body_chars: int = DEFAULT_NEIGHBOR_BODY_CHARS,
) -> str:
    """Pack ranked spans into the injection block, byte-identical to
    ``format_span_injection`` with the same arguments."""
    from ._rendering import format_span_injection

    return format_span_injection(
        spans,
        token_budget=token_budget,
        neighbor_body_chars=neighbor_body_chars,
        full_span_cap=full_span_cap,
        pointer_cap=pointer_cap,
        pointer_token_budget=pointer_token_budget,
        pointer_promote=pointer_promote,
        match_query=match_query,
        span_chars=span_chars,
    )
