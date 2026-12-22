"""Entity-name normalization extracted from the unchanged legacy modules.

CAP-028 (#334): ``normalize_name`` (hermes_librarian/entities.py) and its
only dependency ``normalize_surface`` (hermes_librarian/reception.py),
identical bodies. Entity classification/abstention policy stays legacy until
its own slice. Private service, not a new public API.
"""
from __future__ import annotations

import re


def normalize_surface(text: str) -> str:
    """Deterministic normalizer: lower, collapse separators, strip punctuation."""
    s = (text or "").lower().strip()
    s = re.sub(r"[\s_\-]+", " ", s)
    s = re.sub(r"[^a-z0-9 ]", "", s)
    return re.sub(r"\s+", " ", s).strip()


def normalize_name(surface: str) -> str:
    return normalize_surface(surface)
