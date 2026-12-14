"""verify.py when provider init does not finish (no database).

The integration test test_verify_pipeline failed 3 times on Ray's machine with
"conversations rows count=0": provider.initialize hit its 8 s init timeout while the
host was under memory pressure (eval run / dump restore, swap full), so sync_turn and
on_memory_write were no-ops and verify reported a write failure. verify now retries
initialize and, if it never finishes, reports that layer instead of a write failure.
"""
from __future__ import annotations

import asyncio

import hermes_memory.provider as provider_mod
import hermes_memory.verify as verify


class _Conn:
    def __init__(self):
        self.closed = False

    async def fetchval(self, sql, *a):
        return 2

    async def fetch(self, sql, *a):
        return []

    async def fetchrow(self, sql, *a):
        raise RuntimeError("no durable_job in fake")

    async def execute(self, sql, *a):
        return None

    async def close(self):
        self.closed = True


def _fake_provider(succeed_on: int | None):
    calls = {"init": 0, "sync": 0}

    class _P:
        def __init__(self, config=None):
            self._initialized = False

        def initialize(self, *a, **k):
            calls["init"] += 1
            self._initialized = succeed_on is not None and calls["init"] >= succeed_on

        def sync_turn(self, *a, **k):
            calls["sync"] += 1

        def on_memory_write(self, *a, **k):
            pass

        def prefetch(self, *a, **k):
            return ""

        def shutdown(self):
            pass

    return _P, calls


def _run(monkeypatch, succeed_on):
    cls, calls = _fake_provider(succeed_on)
    monkeypatch.setattr(provider_mod, "HybridAgeMemoryProvider", cls)
    monkeypatch.setattr(verify, "INIT_RETRY_SLEEP_S", 0.0)

    async def _connect(dsn, timeout=10):
        return _Conn()

    import asyncpg

    monkeypatch.setattr(asyncpg, "connect", _connect)
    res = asyncio.run(verify.run_verify(dsn="postgres://x@h/db", skip_embed=True, drain_wait_s=0.1))
    return {name: (ok, detail) for name, ok, detail in res.checks}, calls


def test_verify_retries_an_incomplete_init(monkeypatch):
    layers, calls = _run(monkeypatch, succeed_on=2)
    assert layers["provider initialize"] == (True, "attempts=2")
    assert calls["sync"] == 1
    assert layers["conversations rows (user+assistant)"][0] is True


def test_verify_reports_init_not_a_write_failure(monkeypatch):
    layers, calls = _run(monkeypatch, succeed_on=None)
    ok, detail = layers["provider initialize"]
    assert ok is False and f"attempts={verify.INIT_ATTEMPTS}" in detail
    assert calls["sync"] == 0
    assert "conversations rows (user+assistant)" not in layers
