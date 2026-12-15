"""Integration smoke — verify CLI + bridge symmetry against a live Postgres.

Uses --dsn, then PG_DSN_HERMES_TEST, then HYBRID_AGE_DSN, each only when it targets the isolated
hermes_test database (CI uses hermes_test on 5432). With none of them, the live tests skip:
there is no docker-compose fallback onto a long-lived local database.
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]

pytestmark = pytest.mark.integration


def _is_test_target(dsn: str) -> bool:
    """Only the isolated hermes_test database, never hermes_memory or an *_eval database."""
    path = dsn.rsplit("/", 1)[-1].split("?", 1)[0]
    return path == "hermes_test"


def _env_test_dsn(environ) -> str | None:
    """PG_DSN_HERMES_TEST first, then HYBRID_AGE_DSN, each only when it targets hermes_test.

    A shell that sourced an eval env exports HYBRID_AGE_DSN for the *_eval database; the
    smoke must never run verify (which writes and migrates) against it.
    """
    for key in ("PG_DSN_HERMES_TEST", "HYBRID_AGE_DSN"):
        dsn = environ.get(key) or ""
        if dsn and _is_test_target(dsn):
            return dsn
    return None


def _can_connect(dsn: str) -> bool:
    try:
        import asyncio

        import asyncpg

        async def _probe() -> None:
            conn = await asyncpg.connect(dsn, timeout=5)
            await conn.close()

        asyncio.run(_probe())
        return True
    except Exception:
        return False


_SKIP_NO_DSN = (
    "no isolated hermes_test database: set PG_DSN_HERMES_TEST (or HYBRID_AGE_DSN) to a "
    "hermes_test DSN, or pass --dsn"
)


def _resolve_live_dsn(cli_dsn, environ, can_connect=None) -> str:
    """The hermes_test DSN to run against, or skip. Never starts or finds a database itself."""
    can_connect = can_connect or _can_connect
    if cli_dsn:
        if not _is_test_target(cli_dsn):
            pytest.fail("--dsn for integration smoke must target the isolated hermes_test database")
        if not can_connect(cli_dsn):
            pytest.fail("--dsn for integration smoke is unreachable")
        return cli_dsn
    env_dsn = _env_test_dsn(environ)
    if env_dsn is None:
        pytest.skip(_SKIP_NO_DSN)
    if not can_connect(env_dsn):
        pytest.skip("the hermes_test DSN in PG_DSN_HERMES_TEST / HYBRID_AGE_DSN is unreachable")
    environ["HYBRID_AGE_DSN"] = env_dsn  # verify's own fallback must see the same target
    return env_dsn


@pytest.fixture(scope="module")
def live_dsn(request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory) -> str:
    # 2026-11-24 fix: load_config() (called inside run_verify/verify_main
    # with no path argument) reads ~/.hermes/config.yaml via HERMES_HOME,
    # which is always SET to whatever profile's gateway happens to be
    # running the test suite -- e.g. "/home/<user>/.hermes/profiles/
    # researcher", whose real config.yaml declares a profile-specific
    # dsn_env (HYBRID_AGE_DSN_RESEARCHER) this test never sets, so
    # load_config() raised "missing HYBRID_AGE_DSN_RESEARCHER" regardless
    # of the actual HYBRID_AGE_DSN this fixture resolves below. Point
    # HERMES_HOME at an empty tmp dir for the module so load_config()
    # finds no config.yaml at all and falls back to its coded default
    # dsn_env name (HYBRID_AGE_DSN), which this fixture does set.
    isolated_home = tmp_path_factory.mktemp("hermes_home_isolated")
    old_home = os.environ.get("HERMES_HOME")
    os.environ["HERMES_HOME"] = str(isolated_home)
    request.addfinalizer(
        lambda: os.environ.pop("HERMES_HOME", None) if old_home is None
        else os.environ.__setitem__("HERMES_HOME", old_home)
    )

    return _resolve_live_dsn(request.config.getoption("--dsn"), os.environ)


def test_verify_pipeline(live_dsn: str) -> None:
    """The verify CLI passes end-to-end against the reachable DSN."""
    from hermes_librarian.verify import main as verify_main

    rc = verify_main(["--dsn", live_dsn])
    assert rc == 0, "verify.py failed against the live database"


def test_bridge_symmetry(live_dsn: str) -> None:
    """P8 integration twin: bridge insert/delete is symmetric."""
    import asyncio

    import asyncpg

    from hermes_librarian.store import Store

    async def run() -> None:
        conn = await asyncpg.connect(live_dsn)
        try:

            class _PoolShim:
                """Minimal pool stand-in: acquire() returns an async CM."""

                def __init__(self, c):
                    self._c = c

                def acquire(self):
                    c = self._c

                    class _A:
                        async def __aenter__(self):
                            return c

                        async def __aexit__(self, *a):
                            return False

                    return _A()

            store = Store(_PoolShim(conn), graph_name="hermes_knowledge")
            await conn.execute(
                """
                INSERT INTO memory_chunk_nodes (chunk_id, source, vertex_id, graph_name)
                VALUES ('p8test:0', 'doc_chunk', 999999001, 'hermes_knowledge')
                ON CONFLICT DO NOTHING
                """
            )
            ids = await store.bridge_vertex_ids(["p8test:0"])
            assert ids == ["999999001"]
            await conn.execute("DELETE FROM memory_chunk_nodes WHERE chunk_id = 'p8test:0'")
            ids = await store.bridge_vertex_ids(["p8test:0"])
            assert ids == []
        finally:
            await conn.close()

    asyncio.run(run())
