"""#226 revision: shutdown end state is verifiable, not assumed.

Assertions are made on the observable state before any fixture cleanup runs, so cleanup
cannot mask a result. Each failure path is injected deliberately:
- a pool close that fails once,
- a loop thread that does not terminate within the join window,
- a repeated call after a complete shutdown.
Integration tests on hermes_test.
"""
from __future__ import annotations

import pytest

pytestmark = pytest.mark.integration


async def test_failed_pool_close_is_incomplete_then_retry_completes(
    provider_factory, hermes_test_dsn, clean_hermes_test_db, migrated_db, monkeypatch,
):
    p = provider_factory(hermes_test_dsn, "lifecycle-close-fail")
    real_close = p._pool_close
    calls: list[int] = []

    def _flaky_close():
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("simulated pool close failure")
        return real_close()

    monkeypatch.setattr(p, "_pool_close", _flaky_close)
    thread, loop = p._thread, p._loop

    p.shutdown()
    # Observed before any retry: incomplete, pool retained, loop still running for the retry.
    assert p._shutdown_state == "incomplete"
    assert p.pool is not None
    assert loop.is_running() and thread.is_alive()
    assert len(calls) == 1

    p.shutdown()
    assert p._shutdown_state == "complete"
    assert p.pool is None
    assert calls == [1, 1]
    thread.join(timeout=2.0)
    assert not thread.is_alive()
    assert loop.is_closed()


async def test_loop_thread_that_does_not_terminate_is_incomplete_then_recovers(
    provider_factory, hermes_test_dsn, clean_hermes_test_db, migrated_db,
):
    p = provider_factory(hermes_test_dsn, "lifecycle-join-timeout")
    loop, real_thread = p._loop, p._thread

    class _StuckThread:
        """Reports a live thread that never terminates within the join window."""

        def is_alive(self) -> bool:
            return True

        def join(self, timeout=None) -> None:
            return None

    p._thread = _StuckThread()
    p.shutdown()
    # The pool was released, but the thread did not terminate: incomplete, loop not closed.
    assert p._shutdown_state == "incomplete"
    assert p.pool is None
    assert not loop.is_closed()

    p._thread = real_thread
    real_thread.join(timeout=2.0)
    assert not real_thread.is_alive()
    p.shutdown()
    assert p._shutdown_state == "complete"
    assert loop.is_closed()
    assert p._thread is None


async def test_repeated_shutdown_after_complete_is_terminal_and_quiet(
    provider_factory, hermes_test_dsn, clean_hermes_test_db, migrated_db,
):
    p = provider_factory(hermes_test_dsn, "lifecycle-repeat")
    loop = p._loop
    p.shutdown()
    assert p._shutdown_state == "complete"
    assert loop.is_closed()
    # A second call has nothing to schedule: it returns without touching the closed loop.
    p.shutdown()
    assert p._shutdown_state == "complete"
    assert p.pool is None
