"""CAP-008: actual HTTP client ownership and refused-connection behavior.

The bound, non-listening loopback socket ensures no external endpoint can be
contacted. Real connection refusal exercises batch then individual fallback;
success/fallback against a real model server remains a separate evidence task.
"""
from __future__ import annotations

import socket
from pathlib import Path

from castellan.embedding import get_shared_embedder

REPO = Path(__file__).resolve().parents[1]


async def test_remote_clients_are_not_shared_and_refusal_returns_none(tmp_path):
    lines = (REPO / "AGENTS.md").read_text(encoding="utf-8").splitlines()
    text = next(line for line in lines if line.startswith("- Embeddings are"))
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{listener.getsockname()[1]}/v1"
        first = get_shared_embedder(url, "nomic-embed-text", cache_dir=str(tmp_path))
        second = get_shared_embedder(url, "nomic-embed-text", cache_dir=str(tmp_path))
        try:
            assert first is not second and first.client is not second.client
            assert first.client is not None and second.client is not None
            assert await first.embed_texts([text, "", text], as_query=True) == [None, None, None]
        finally:
            await first.client.close()
            await second.client.close()
