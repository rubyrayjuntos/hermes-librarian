"""V30 on PG17: the audit partial index is in place after migrate and the boot queries still run.

Plan choice is not asserted here: on a tiny table the planner may pick the primary key, which
is correct behaviour. The measured plans at 2M rows (index used for all three boot queries,
~1 ms vs ~1 s without it) are recorded in the PR, not in this test.
"""
from __future__ import annotations

import pytest

from hermes_librarian.decision_log import _GAP_COUNT_SQL, _LAST_GAP_ID_SQL, _MARKERS_SQL

pytestmark = [pytest.mark.store, pytest.mark.integration]

INDEX = "idx_decision_log_audit_tenant_id"


@pytest.mark.asyncio
async def test_v30_index_is_in_place_and_the_boot_queries_run(db_pool):
    async with db_pool.acquire() as conn:
        assert await conn.fetchval(
            "SELECT count(*) FROM pg_indexes WHERE schemaname = 'public' AND indexname = $1",
            INDEX) == 1
        assert await conn.fetchval(
            "SELECT count(*) FROM migration_history WHERE version = 'V30'") == 1
        await conn.fetch(_MARKERS_SQL, "local")
        assert int(await conn.fetchval(_GAP_COUNT_SQL, "local")) >= 0
        assert int(await conn.fetchval(_LAST_GAP_ID_SQL, "local")) >= 0
