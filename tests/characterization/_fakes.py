"""Deterministic fakes shared by characterization tests (no model download, no network)."""
from __future__ import annotations

import hashlib


class FakeEmbedder:
    """768-d vector derived from SHA-256 of the text. Identical text -> identical vector."""

    async def embed_text(self, text: str, *, as_query: bool = False):
        h = hashlib.sha256(text.encode("utf-8")).digest()
        vec = [0.0] * 768
        vec[0] = ((h[0] % 97) / 97.0) or 0.01
        vec[1] = ((h[1] % 97) / 97.0) or 0.02
        vec[2] = ((h[2] % 97) / 97.0) or 0.03
        vec[3] = 0.04
        return vec

    async def embed_texts(self, texts, *, as_query: bool = False):
        return [await self.embed_text(t, as_query=as_query) for t in texts]


class RaisingEmbedder:
    """Simulates an embedding backend failure on every call."""

    async def embed_text(self, text: str, *, as_query: bool = False):
        raise RuntimeError("embedding backend unavailable (characterization fault injection)")

    async def embed_texts(self, texts, *, as_query: bool = False):
        raise RuntimeError("embedding backend unavailable (characterization fault injection)")
