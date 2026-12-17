"""Manual probe, NOT collected by pytest (no test_ prefix).

Measures how often shutdown()'s emptiness check sees the stop sentinel still queued
on a clean shutdown with zero writes. Usage:

    PROBE_DSN=postgres://hermes:<pw>@127.0.0.1:5432/hermes_test \
        python -m tests.characterization.shutdown_race_probe [runs]

Each run prints the (empty, qsize) pairs the check observed and whether pool close ran.
Result recorded in hermes-behavior-baseline.md.
"""
from __future__ import annotations

import logging
import os
import sys

import hermes_librarian.provider as prov
from hermes_librarian.config import HermesLibrarianConfig
from hermes_librarian.provider import HermesLibrarianMemoryProvider
from tests.characterization._fakes import FakeEmbedder


def run_once(dsn: str, i: int) -> tuple[list, bool, bool]:
    prov.get_shared_embedder = lambda **_: FakeEmbedder()
    p = HermesLibrarianMemoryProvider(config=HermesLibrarianConfig(dsn=dsn))
    p.initialize(session_id=f"probe{i}-s0", agent_identity=f"probe{i}")
    q = p._write_queue
    seen: list[tuple[bool, int]] = []
    real_empty = q.empty

    def recording_empty() -> bool:
        result = real_empty()
        seen.append((result, q.qsize()))
        return result

    q.empty = recording_empty
    closed: list[int] = []

    async def spy_close():
        closed.append(1)

    p._pool_close = spy_close
    messages: list[str] = []

    class _Grab(logging.Handler):
        def emit(self, record):
            messages.append(record.getMessage())

    logger = logging.getLogger("hermes_librarian")
    handler = _Grab()
    logger.addHandler(handler)
    try:
        p.shutdown()
    finally:
        logger.removeHandler(handler)
    return seen, bool(closed), any("still busy" in m for m in messages)


if __name__ == "__main__":
    dsn = os.environ["PROBE_DSN"]
    runs = int(sys.argv[1]) if len(sys.argv) > 1 else 8
    skipped = 0
    for i in range(runs):
        seen, closed, busy = run_once(dsn, i)
        skipped += (not closed)
        print(f"run={i} checks={seen} pool_closed={closed} still_busy_warning={busy}")
    print(f"pool close skipped in {skipped}/{runs} runs")
