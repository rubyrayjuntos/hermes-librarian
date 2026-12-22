"""Private storage context for the existing embedded SQL operations.

Only the connection pool and resolved storage options are carried here. The
graph validation and HNSW bounds come from the legacy Store constructor;
the legacy provider remains untouched until its separately approved cutover.
This is not a replacement for the not-yet-extracted memory/graph runtime.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

_SAFE_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def validate_graph_name(graph: str) -> str:
    """Validate a graph name for safe interpolation into cypher('...', $$...$$)."""
    if not _SAFE_IDENT.match(graph or ""):
        raise ValueError(f"invalid AGE graph name: {graph!r}")
    return graph


def clamp_hnsw_ef_search(ef: int) -> int:
    """HNSW `ef_search` is silent when too low; keep it in a logged, bounded range."""
    return max(10, min(int(ef), 400))


@dataclass(frozen=True)
class _StorageContext:
    pool: Any
    graph_name: str
    embed_model: str
    embed_dim: int
    hnsw_ef_search: int

    def __post_init__(self) -> None:
        object.__setattr__(self, "graph_name", validate_graph_name(self.graph_name))
        object.__setattr__(self, "embed_dim", int(self.embed_dim))
        object.__setattr__(self, "hnsw_ef_search", clamp_hnsw_ef_search(self.hnsw_ef_search))
