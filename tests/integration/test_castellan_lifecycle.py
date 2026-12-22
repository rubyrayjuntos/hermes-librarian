"""HM-00C embedded lifecycle against the disposable hermes_test database.

Requires --migrate. Every test uses hermes_test only; no 5450/5452, no hermes_memory*.
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import time
import uuid
from pathlib import Path
from urllib.parse import unquote, urlsplit

import pytest

from castellan import AuthorityPolicy, CastellanConfig, open_castellan
from castellan.authority import AccessDenied, AccessRevoked
from castellan.errors import (
    HandleClosed,
    InvalidRequest,
    SchemaNotReady,
    StorageUnavailable,
    UnsupportedVersion,
)

pytestmark = [pytest.mark.integration]

REQUIRED_TAIL = "V29"


@pytest.fixture
async def isolated(hermes_test_dsn: str, migrated_db: str):
    """Confirm hermes_test is the database we will touch, then build an explicit config."""
    import asyncpg

    parts = urlsplit(hermes_test_dsn)
    password = unquote(parts.password or "")
    host, port, user = parts.hostname, parts.port or 5432, unquote(parts.username or "hermes")
    assert host in ("127.0.0.1", "localhost"), "integration tests must stay on loopback"
    assert port not in (5450, 5452)

    probe = await asyncpg.connect(host=host, port=port, user=user, password=password, database="hermes_test")
    try:
        current = await probe.fetchval("SELECT current_database()")
        names = [r["datname"] for r in await probe.fetch("SELECT datname FROM pg_database WHERE NOT datistemplate")]
    finally:
        await probe.close()
    assert current == "hermes_test"
    assert not [n for n in names if n.startswith("hermes_memory")], names

    cfg = CastellanConfig.from_environment(
        {"CASTELLAN_PG_PASSWORD": password},
        host=host,
        port=port,
        user=user,
        database="hermes_test",
        application_name=f"castellan-test-{uuid.uuid4().hex[:8]}",
        open_timeout_s=15,
        close_timeout_s=10,
    )
    yield cfg
    # Nothing to tear down: this fixture never writes rows.


async def _connections(cfg: CastellanConfig) -> int:
    import asyncpg

    conn = await asyncpg.connect(
        host=cfg.host, port=cfg.port, user=cfg.user,
        password=cfg.password.reveal(), database=cfg.database,
    )
    try:
        return int(await conn.fetchval(
            "SELECT count(*) FROM pg_stat_activity WHERE application_name = $1 AND pid <> pg_backend_pid()",
            cfg.application_name,
        ))
    finally:
        await conn.close()


def _policy_with_grant(owner: str = "owner-a", scope: str = "notes"):
    policy = AuthorityPolicy()
    caller = policy.issue_subject("app-one")
    policy.grant(caller, owner=owner, scope=scope, actions=frozenset({"open"}))
    return policy, caller


async def test_open_and_close_releases_all_connections(isolated) -> None:
    policy, caller = _policy_with_grant()
    async with open_castellan(config=isolated, policy=policy, caller=caller, version="0.1",
                              principal="probe", owner="owner-a", scope="notes") as handle:
        assert handle.version == "0.1"
        assert await _connections(isolated) >= 1
        assert await handle.revalidate(caller) == policy.revision
    assert await _connections(isolated) == 0
    with pytest.raises(HandleClosed):
        await handle.revalidate(caller)


async def test_ten_consecutive_cycles_leave_no_connections_or_tasks(isolated) -> None:
    policy, caller = _policy_with_grant()
    baseline_tasks = len(asyncio.all_tasks())
    timings = []
    for _ in range(10):
        t0 = time.perf_counter()
        async with open_castellan(config=isolated, policy=policy, caller=caller, version="0.1",
                                  principal="probe", owner="owner-a", scope="notes"):
            pass
        timings.append(time.perf_counter() - t0)
        assert await _connections(isolated) == 0
        assert len(asyncio.all_tasks()) == baseline_tasks
    assert max(timings) < isolated.open_timeout_s + isolated.close_timeout_s
    print({"cycles": 10, "max_cycle_s": round(max(timings), 3), "mean_cycle_s": round(sum(timings) / 10, 3)})


@pytest.mark.parametrize(
    "scenario",
    ["no_grant", "owner_mismatch", "scope_mismatch", "principal_label_only", "forged_subject"],
)
async def test_denied_before_any_pool_attempt(isolated, monkeypatch, scenario) -> None:
    import asyncpg

    attempts = []
    real = asyncpg.create_pool

    async def counting(*a, **kw):
        attempts.append(1)
        return await real(*a, **kw)

    monkeypatch.setattr(asyncpg, "create_pool", counting)
    policy, caller = _policy_with_grant()
    owner, scope, principal = "owner-a", "notes", "probe"
    if scenario == "no_grant":
        caller = policy.issue_subject("unlisted-app")
    elif scenario == "owner_mismatch":
        owner = "owner-b"
    elif scenario == "scope_mismatch":
        scope = "projects"
    elif scenario == "principal_label_only":
        principal = "admin"  # a label grants nothing
        caller = policy.issue_subject("admin-app")
    elif scenario == "forged_subject":
        from castellan.authority import Subject

        caller = object.__new__(Subject)
        object.__setattr__(caller, "subject_id", "app-one")
        object.__setattr__(caller, "_token", os.urandom(32))
    with pytest.raises(AccessDenied) as excinfo:
        async with open_castellan(config=isolated, policy=policy, caller=caller, version="0.1",
                                  principal=principal, owner=owner, scope=scope):
            pass
    assert attempts == []
    # Denials must not distinguish missing grant from mismatch.
    assert str(excinfo.value) == "access denied"


async def test_invalid_requests_and_unsupported_versions_do_not_touch_storage(isolated, monkeypatch) -> None:
    import asyncpg

    attempts = []
    monkeypatch.setattr(asyncpg, "create_pool", lambda *a, **k: attempts.append(1))
    policy, caller = _policy_with_grant()
    cases = [
        dict(version="9.9", principal="p", owner="owner-a", scope="notes", exc=UnsupportedVersion),
        dict(version="0.1", principal="  ", owner="owner-a", scope="notes", exc=InvalidRequest),
        dict(version="0.1", principal="p", owner="", scope="notes", exc=InvalidRequest),
        dict(version="0.1", principal="p", owner="owner-a", scope="\t", exc=InvalidRequest),
    ]
    for case in cases:
        exc = case.pop("exc")
        with pytest.raises(exc):
            async with open_castellan(config=isolated, policy=policy, caller=caller, **case):
                pass
    assert attempts == []


async def test_copied_handle_is_rejected_for_another_caller(isolated) -> None:
    policy, caller = _policy_with_grant()
    other = policy.issue_subject("app-two")
    policy.grant(other, owner="owner-a", scope="notes", actions=frozenset({"open"}))
    async with open_castellan(config=isolated, policy=policy, caller=caller, version="0.1",
                              principal="probe", owner="owner-a", scope="notes") as handle:
        with pytest.raises(AccessDenied):
            await handle.revalidate(other)
        assert await handle.revalidate(caller) == policy.revision


async def test_revocation_takes_effect_before_next_operation_without_closing(isolated) -> None:
    policy, caller = _policy_with_grant()
    gid = next(iter(policy._grants))  # the only grant issued by this policy
    async with open_castellan(config=isolated, policy=policy, caller=caller, version="0.1",
                              principal="probe", owner="owner-a", scope="notes") as handle:
        await handle.revalidate(caller)
        policy.revoke(gid)
        with pytest.raises(AccessRevoked):
            await handle.revalidate(caller)
        # The handle object is still open until the context exits; revocation alone does not close it.
        assert handle.is_open
    assert not handle.is_open
    assert await _connections(isolated) == 0


async def test_wrong_password_returns_no_handle_and_leaks_nothing(isolated) -> None:
    secret = "wrong-password-marker-" + uuid.uuid4().hex
    bad = CastellanConfig.from_environment(
        {"CASTELLAN_PG_PASSWORD": secret},
        host=isolated.host, port=isolated.port, user=isolated.user,
        database=isolated.database, application_name=isolated.application_name,
        open_timeout_s=10,
    )
    policy, caller = _policy_with_grant()
    with pytest.raises(StorageUnavailable) as excinfo:
        async with open_castellan(config=bad, policy=policy, caller=caller, version="0.1",
                                  principal="probe", owner="owner-a", scope="notes"):
            pass
    text = " ".join([str(excinfo.value), repr(excinfo.value), repr(bad), str(bad)])
    assert secret not in text
    assert excinfo.value.__context__ is None
    assert await _connections(isolated) == 0


async def test_missing_required_migration_fails_closed_and_releases(isolated) -> None:
    import asyncpg

    conn = await asyncpg.connect(
        host=isolated.host, port=isolated.port, user=isolated.user,
        password=isolated.password.reveal(), database="hermes_test",
    )
    saved = await conn.fetchrow("SELECT * FROM migration_history WHERE version = $1", REQUIRED_TAIL)
    assert saved is not None, "hermes_test must be pre-migrated to head"
    try:
        await conn.execute("DELETE FROM migration_history WHERE version = $1", REQUIRED_TAIL)
        policy, caller = _policy_with_grant()
        with pytest.raises(SchemaNotReady) as excinfo:
            async with open_castellan(config=isolated, policy=policy, caller=caller, version="0.1",
                                      principal="probe", owner="owner-a", scope="notes"):
                pass
        assert REQUIRED_TAIL in str(excinfo.value)
        assert await _connections(isolated) == 0
        still_missing = await conn.fetchval("SELECT count(*) FROM migration_history WHERE version = $1", REQUIRED_TAIL)
        assert still_missing == 0, "open must not apply migrations"
    finally:
        await conn.execute(
            "INSERT INTO migration_history (version, filename, checksum, applied_at, execution_time_ms) "
            "SELECT $1, $2, $3, $4, $5 WHERE NOT EXISTS (SELECT 1 FROM migration_history WHERE version = $1)",
            saved["version"], saved["filename"], saved["checksum"], saved["applied_at"], saved["execution_time_ms"],
        )
        await conn.close()


async def test_schema_check_failure_releases_pool(isolated) -> None:
    import asyncpg

    conn = await asyncpg.connect(
        host=isolated.host, port=isolated.port, user=isolated.user,
        password=isolated.password.reveal(), database="hermes_test",
    )
    try:
        # Migration history is intact, but the actual V10 column is absent.
        # Restore the disposable schema even if the assertion fails.
        await conn.execute("ALTER TABLE public.conversations RENAME COLUMN embed_dim TO embed_dim_334")
        try:
            policy, caller = _policy_with_grant()
            with pytest.raises(SchemaNotReady, match="embed version columns unavailable"):
                async with open_castellan(
                    config=isolated, policy=policy, caller=caller, version="0.1",
                    principal="probe", owner="owner-a", scope="notes",
                ):
                    pass
            assert await _connections(isolated) == 0
        finally:
            await conn.execute("ALTER TABLE public.conversations RENAME COLUMN embed_dim_334 TO embed_dim")
    finally:
        await conn.close()


async def test_no_migration_model_or_llm_call_on_open_path(isolated, monkeypatch) -> None:
    import hermes_librarian.schema_guard as sg

    calls = {"migrate": 0, "subprocess": 0}

    def no_migrate(dsn):
        calls["migrate"] += 1
        raise AssertionError("open must not apply migrations")

    def no_subprocess(*a, **k):
        calls["subprocess"] += 1
        raise AssertionError("open must not spawn processes")

    monkeypatch.setattr(sg, "apply_pending_migrations", no_migrate)
    monkeypatch.setattr(sg.subprocess, "run", no_subprocess)
    policy, caller = _policy_with_grant()
    async with open_castellan(config=isolated, policy=policy, caller=caller, version="0.1",
                              principal="probe", owner="owner-a", scope="notes"):
        pass
    assert calls == {"migrate": 0, "subprocess": 0}


async def test_open_close_on_real_db_without_hermes_imports(isolated, tmp_path) -> None:
    """A fresh interpreter must successfully open a real, migrated DB with no legacy imports."""
    source = str(Path(__file__).resolve().parents[2] / "src")
    probe = r"""
import asyncio, json, sys
sys.path.insert(0, sys.argv[1])
attempts = []
blocked = ("hermes_librarian", "hermes_memory", "hermes_agent", "agent", "mcp",
           "fastembed", "openai", "tiktoken")
class Blocker:
    def find_spec(self, name, path=None, target=None):
        if any(name == b or name.startswith(b + ".") for b in blocked):
            attempts.append(name)
            raise ImportError("legacy/host import blocked: " + name)
        return None
sys.meta_path.insert(0, Blocker())
from castellan import AuthorityPolicy, CastellanConfig, open_castellan
payload = json.load(sys.stdin)
cfg = CastellanConfig.from_environment(
    {"CASTELLAN_PG_PASSWORD": payload.pop("password")}, **payload
)
policy = AuthorityPolicy()
caller = policy.issue_subject("probe")
policy.grant(caller, owner="owner-a", scope="notes", actions=["open"])
async def main():
    async with open_castellan(config=cfg, policy=policy, caller=caller, version="0.1",
                              principal="probe", owner="owner-a", scope="notes") as handle:
        assert handle.is_open
        assert await handle.revalidate(caller) == policy.revision
    assert not handle.is_open
    assert not attempts, attempts
asyncio.run(main())
"""
    payload = {
        "host": isolated.host, "port": isolated.port, "user": isolated.user,
        "database": isolated.database, "application_name": isolated.application_name,
        "password": isolated.password.reveal(),
        "open_timeout_s": isolated.open_timeout_s, "close_timeout_s": isolated.close_timeout_s,
    }
    proc = await asyncio.create_subprocess_exec(
        sys.executable, "-I", "-c", probe, source, cwd=tmp_path,
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        await asyncio.wait_for(proc.communicate(json.dumps(payload).encode()), timeout=60)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.communicate()
        raise AssertionError("isolated open/close did not finish") from None
    assert proc.returncode == 0, "isolated real DB open/close failed"
    assert await _connections(isolated) == 0
