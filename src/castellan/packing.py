"""Shared injection packing for Castellan adapters (D2, #313).

One pack function for every adapter (Hermes today; MCP/Python later), so the
injection bytes a model sees do not depend on which endpoint asked. Core
recall returns ranked evidence with provenance/counts; packing lives here, in
the api layer, and adapters may only narrow disclosure further.

This wraps the existing tiered renderer
``hermes_librarian.provider_helpers.format_span_injection`` rather than
reimplementing it, with the current production defaults from Hermes config:
``full_span_cap=8`` full spans of ``span_chars=400`` characters. Output is
byte-identical to calling ``format_span_injection`` with the same arguments
(pinned by tests/test_castellan_operations.py). Extracting the renderer out of
``provider_helpers`` into a neutral module is left for the module-parity work;
the import is lazy so importing ``castellan`` never pulls in provider code.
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
    from hermes_librarian.provider_helpers import format_span_injection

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
