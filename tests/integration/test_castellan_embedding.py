"""Real local ONNX evidence for #334; public repository prose is the input.

No DB writes, private memory, model doubles or paid endpoint. A fresh model
cache is disposable. A missing model/download is a failure, not a skipped pass.
The existing Hermes module is run only in a separate comparator process.
"""
from __future__ import annotations

import json
import math
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.integration

PROBE = r"""
import asyncio, gc, json, sys
from pathlib import Path

src, cache, mode = sys.argv[1:]
sys.path.insert(0, src)
if mode == "core":
    attempts = []
    class Blocker:
        def find_spec(self, name, path=None, target=None):
            if name.split(".")[0] in ("hermes_librarian", "hermes_memory", "hermes_agent", "agent", "mcp"):
                attempts.append(name)
                raise ImportError("forbidden host import: " + name)
            return None
    sys.meta_path.insert(0, Blocker())
    from castellan.embedding import Embedder, get_shared_embedder, warm_local_embedder
    options = {"cache_dir": cache}
else:
    from hermes_librarian.embed import Embedder, get_shared_embedder, warm_local_embedder
    options = {}
    attempts = []

# Actual public project text, not generated memory or simulated vectors.
lines = (Path(src).parent / "README.md").read_text(encoding="utf-8").splitlines()
documents = [
    next(line for line in lines if line.startswith("Answering is vector retrieval.")),
    next(line for line in lines if line.startswith("| Embeddings |")),
]
inputs = [documents[0], "", documents[1], " ", documents[0]]

async def probe():
    engine = get_shared_embedder("", "nomic-embed-text", **options)
    alias = get_shared_embedder("fastembed", "nomic-embed-text:latest", **options)
    assert engine is alias and engine._fe is None
    # Real concurrent cold requests exercise the existing load lock.
    query, warm = await asyncio.gather(
        engine.embed_text(documents[0], as_query=True),
        alias.embed_text("warmup", as_query=True),
    )
    assert engine._fe is not None
    model = engine._fe
    batch = await engine.embed_texts(inputs)
    assert engine._fe is model
    assert len(batch) == len(inputs)
    assert batch[1] is None and batch[3] is None
    assert batch[0] is not None and batch[2] is not None and batch[4] is not None
    assert query is not None and warm is not None
    def floats(vec):
        return None if vec is None else [float(value) for value in vec]
    result = {"batch": [floats(vec) for vec in batch], "query": floats(query), "warm": floats(warm)}
    get_shared_embedder.cache_clear()
    del engine, alias, model
    gc.collect()
    # Same real model, intentionally incorrect declared dimension.
    invalid = Embedder("", "nomic-embed-text", 767, **options)
    assert await invalid.embed_text(documents[0]) is None
    assert invalid._fe is not None
    del invalid
    gc.collect()
    # Existing install-style local warm-up must actually produce a valid vector.
    await asyncio.to_thread(warm_local_embedder, **options)
    assert not attempts
    print(json.dumps(result, allow_nan=False))

asyncio.run(probe())
"""


def _real_probe(tmp_path, mode):
    cache = tmp_path / "models"
    home = tmp_path / mode
    home.mkdir()
    proc = subprocess.run(
        [sys.executable, "-I", "-c", PROBE, str(REPO / "src"), str(cache), mode],
        cwd=home,
        env={"PATH": "/usr/bin:/bin", "HOME": str(home),
             "FASTEMBED_CACHE_PATH": str(cache if mode == "legacy" else home / "unused"),
             "HF_HUB_DISABLE_TELEMETRY": "1"},
        capture_output=True, text=True, timeout=900,
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout.strip().splitlines()[-1])


def test_real_nomic_embedding_parity_without_hermes(tmp_path):
    candidate = _real_probe(tmp_path, "core")
    baseline = _real_probe(tmp_path, "legacy")
    # Numeric tolerance is solely for float roundoff across independent ONNX
    # sessions on the same downloaded model. No ranking or benchmark claim.
    for left, right in zip(
        [*candidate["batch"], candidate["query"], candidate["warm"]],
        [*baseline["batch"], baseline["query"], baseline["warm"]],
        strict=True,
    ):
        if left is None or right is None:
            assert left is right is None
            continue
        assert len(left) == len(right) == 768
        assert all(math.isfinite(x) for x in left + right)
        assert left == pytest.approx(right, abs=1e-6, rel=1e-6)
    assert candidate["batch"][0] == pytest.approx(candidate["batch"][4], abs=1e-6, rel=1e-6)
    assert candidate["query"] != pytest.approx(candidate["batch"][0], abs=1e-6, rel=1e-6)
