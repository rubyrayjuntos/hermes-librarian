"""Test-owned resource cleanup for characterization providers (HM-00D.1).

Every provider built through `provider_factory` is released at teardown, whether or
not the test shut it down and whichever branch shutdown() took. Teardown calls
shutdown() only on a provider whose loop thread is still alive: a second
shutdown() blocks for the full drain window (observed: 5.00 s) and schedules its
drain coroutine on a stopped loop (never awaited).
"""
from __future__ import annotations

import asyncio

import pytest

from hermes_librarian.config import HermesLibrarianConfig
from hermes_librarian.provider import HermesLibrarianMemoryProvider
from tests.characterization._fakes import FakeEmbedder


def _release(provider, pool, loop, thread) -> None:
    if thread is not None and thread.is_alive():
        provider.shutdown()
        thread.join(timeout=10)
    # The pool was bound to this loop. If shutdown skipped the pool close (the
    # observed sentinel branch), close it here on the stopped loop, then close the loop.
    if loop is not None and not loop.is_running() and not loop.is_closed():
        # Tasks the stopped loop left pending (e.g. the drain consumer on the clean
        # shutdown branch) are cancelled here, so they do not surface later as
        # "Event loop is closed" unraisable exceptions during garbage collection.
        pending = [t for t in asyncio.all_tasks(loop) if not t.done()]
        if pending:
            async def _cancel_all() -> None:
                for task in pending:
                    task.cancel()
                await asyncio.gather(*pending, return_exceptions=True)

            loop.run_until_complete(_cancel_all())
    if pool is not None and not pool.is_closing() and loop is not None \
            and not loop.is_running() and not loop.is_closed():
        loop.run_until_complete(pool.close())
    if loop is not None and not loop.is_running() and not loop.is_closed():
        loop.close()


@pytest.fixture
def provider_factory(monkeypatch):
    created: list[tuple] = []

    def make(dsn: str, owner: str, **cfg_overrides) -> HermesLibrarianMemoryProvider:
        monkeypatch.setattr(
            "hermes_librarian.provider.get_shared_embedder", lambda **_: FakeEmbedder(),
        )
        provider = HermesLibrarianMemoryProvider(
            config=HermesLibrarianConfig(dsn=dsn, **cfg_overrides),
        )
        provider.initialize(session_id=f"{owner}-s0", agent_identity=owner)
        created.append((provider, provider.pool, provider._loop, provider._thread))
        return provider

    yield make
    for entry in reversed(created):
        _release(*entry)
