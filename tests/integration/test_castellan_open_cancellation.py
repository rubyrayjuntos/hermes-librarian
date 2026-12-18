"""#230 investigation: embedded open_castellan interrupted before and after handoff.

Investigate-only. Server sessions are observed from a separate monitor connection. Each
session is tagged with a unique application_name, so the counts are not confused with the
monitor or with other tests. "Cannot observe" is recorded in the report: a handshake in
flight has no pg_stat_activity row until the backend starts.

Integration tests on hermes_test. Loopback only, no 5450/5452.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from urllib.parse import unquote, urlsplit

import pytest

from castellan import AuthorityPolicy, CastellanConfig, open_castellan
from castellan.errors import SchemaNotReady, StorageUnavailable

pytestmark = pytest.mark.integration

SETTLE_S = 1.0
# Not sub-millisecond: a 1 ms budget is below scheduler noise on a loaded CI runner, so the open
# can miss the deadline by a scheduling quantum and flake. 10 ms still interrupts the open
# mid-flight (the sweep asserts that the deadline is honoured below).
TIMEOUTS = [0.01, 0.03, 0.1]


def _config(hermes_test_dsn: str, app: str, open_timeout_s: float) -> CastellanConfig:
    parts = urlsplit(hermes_test_dsn)
    host, port = parts.hostname, parts.port or 5432
    assert host in ("127.0.0.1", "localhost") and port not in (5450, 5452)
    return CastellanConfig.from_environment(
        {"CASTELLAN_PG_PASSWORD": unquote(parts.password or "")},
        host=host,
        port=port,
        user=unquote(parts.username or "hermes"),
        database="hermes_test",
        application_name=app,
        open_timeout_s=open_timeout_s,
        close_timeout_s=5,
    )


def _policy():
    policy = AuthorityPolicy()
    caller = policy.issue_subject("cancel-230")
    policy.grant(caller, owner="owner-a", scope="notes", actions=["open"])
    return policy, caller


async def _sessions(hermes_test_dsn: str, app: str) -> int:
    import asyncpg

    parts = urlsplit(hermes_test_dsn)
    conn = await asyncpg.connect(
        host=parts.hostname,
        port=parts.port or 5432,
        user=unquote(parts.username or "hermes"),
        password=unquote(parts.password or ""),
        database="hermes_test",
        server_settings={"application_name": "monitor-230"},
    )
    try:
        return int(
            await conn.fetchval(
                "SELECT count(*) FROM pg_stat_activity WHERE application_name = $1", app
            )
        )
    finally:
        await conn.close()


async def test_open_interrupted_before_handoff_leaves_no_session_and_holds_deadline(
    hermes_test_dsn,
    clean_hermes_test_db,
    migrated_db,
):
    policy, caller = _policy()
    results = []
    for timeout in TIMEOUTS:
        app = f"castellan-230-{uuid.uuid4().hex[:8]}"
        cfg = _config(hermes_test_dsn, app, timeout)
        tasks_before = len(asyncio.all_tasks())
        assert await _sessions(hermes_test_dsn, app) == 0
        started = time.monotonic()
        outcome = "handle"
        try:
            async with open_castellan(
                config=cfg,
                policy=policy,
                caller=caller,
                version="0.1",
                principal="probe-230",
                owner="owner-a",
                scope="notes",
            ):
                pass
        except (StorageUnavailable, SchemaNotReady) as exc:
            # Castellan maps a deadline to StorageUnavailable during connect and to
            # SchemaNotReady when it hits the schema check. Both are clean failures. The
            # inconsistent mapping is a castellan follow-up; this test does not pin either one.
            outcome = type(exc).__name__
        elapsed = time.monotonic() - started
        await asyncio.sleep(SETTLE_S)
        sessions_after = await _sessions(hermes_test_dsn, app)
        tasks_after = len(asyncio.all_tasks())
        results.append(
            (timeout, outcome, round(elapsed, 3), sessions_after, tasks_after - tasks_before)
        )
        assert sessions_after == 0, f"session lingered after open timeout {timeout}"
        assert elapsed < timeout + 2.0, "open must respect its deadline"
        assert tasks_after <= tasks_before, "no lingering task after an interrupted open"
    print(
        f"\n#230 before-handoff sweep (timeout, outcome, elapsed_s, sessions_after, task_delta): {results}"
    )


async def test_schema_failure_after_connect_releases_the_pool(
    hermes_test_dsn,
    clean_hermes_test_db,
    migrated_db,
    monkeypatch,
):
    import castellan.lifecycle as lifecycle

    async def _fail(pool, store):
        raise SchemaNotReady("simulated post-handoff schema failure")

    monkeypatch.setattr(lifecycle, "_verify_schema", _fail)
    policy, caller = _policy()
    app = f"castellan-230-{uuid.uuid4().hex[:8]}"
    with pytest.raises(SchemaNotReady):
        async with open_castellan(
            config=_config(hermes_test_dsn, app, 10),
            policy=policy,
            caller=caller,
            version="0.1",
            principal="probe-230",
            owner="owner-a",
            scope="notes",
        ):
            pass  # never reached: no handle is yielded on a failed schema check
    await asyncio.sleep(SETTLE_S)
    assert await _sessions(hermes_test_dsn, app) == 0


async def test_cancellation_after_handoff_releases_every_session(
    hermes_test_dsn,
    clean_hermes_test_db,
    migrated_db,
    monkeypatch,
):
    import castellan.lifecycle as lifecycle

    async def _hang(pool, store):
        await asyncio.sleep(3600)

    monkeypatch.setattr(lifecycle, "_verify_schema", _hang)
    policy, caller = _policy()
    app = f"castellan-230-{uuid.uuid4().hex[:8]}"

    async def _body():
        async with open_castellan(
            config=_config(hermes_test_dsn, app, 10),
            policy=policy,
            caller=caller,
            version="0.1",
            principal="probe-230",
            owner="owner-a",
            scope="notes",
        ):
            pass

    task = asyncio.create_task(_body())
    deadline = time.monotonic() + 5
    while await _sessions(hermes_test_dsn, app) == 0:
        assert time.monotonic() < deadline, "the pool never connected"
        await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await asyncio.sleep(SETTLE_S)
    assert await _sessions(hermes_test_dsn, app) == 0
