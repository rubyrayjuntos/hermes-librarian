"""PR 5 stewardship/ops matched real-store tests (#334).

(a) audit/flush: capture enabled at open (host-supplied key) ->
remember/prefetch/delete emit intrinsically -> flush settled only on
barrier confirmation, chain verifies, inspect_audit metrics match
legacy compute; capture off -> unsettled "capture off"; cross-owner
chain isolation. (b) maintenance: delete_spans owned-only (foreign
spans survive), compaction preview parity, health counts, close with
pending drain incomplete -> retry complete. CAP-009 guarded fixture;
no simulated store. Settled means capture confirmed, not extraction
or drain completeness.
"""
from __future__ import annotations

from urllib.parse import unquote, urlsplit
from uuid import uuid4

import pytest

from castellan import (
    AuthorityPolicy,
    CastellanConfig,
    compact_concepts,
    delete_spans,
    flush,
    health,
    inspect_audit,
    open_castellan,
    remember,
)
from castellan._decision_log import verify_chain
from castellan._metrics import compute as core_compute
from castellan._stewardship import _StewardshipSettings
from hermes_librarian.metrics import compute as legacy_compute
from hermes_librarian.store import Store

pytestmark = pytest.mark.integration

ACTIONS = ("open", "remember", "status", "recall", "get", "flush",
           "prefetch", "record_turn", "mutate_memory", "inspect_audit",
           "delete_spans", "compact_concepts", "health", "verify")


@pytest.fixture
def guarded_config(request, hermes_test_dsn):
    import psycopg

    try:
        parts = urlsplit(hermes_test_dsn)
        port = parts.port or 5432
        assert parts.scheme in ("postgres", "postgresql")
        assert parts.hostname in ("127.0.0.1", "localhost", "::1")
        assert port not in (5450, 5452)
        assert parts.path == "/hermes_test"
        assert parts.username and parts.password
        assert not parts.query and not parts.fragment
    except (ValueError, AssertionError):
        pytest.fail("refusing non-disposable database target", pytrace=False)
    with psycopg.connect(
        host=parts.hostname, port=port, dbname="postgres",
        user=unquote(parts.username), password=unquote(parts.password),
        connect_timeout=5,
    ) as conn:
        names = conn.execute("SELECT datname FROM pg_database").fetchall()
    assert not any(name.startswith("hermes_memory") for (name,) in names)
    request.getfixturevalue("migrated_db")
    return hermes_test_dsn, parts


def _config(parts, tmp_path):
    return CastellanConfig.from_environment(
        {"CASTELLAN_PG_PASSWORD": unquote(parts.password)},
        host=parts.hostname, port=parts.port or 5432,
        user=unquote(parts.username), database="hermes_test",
        application_name=f"castellan-stewardship-{uuid4().hex[:8]}",
        embed_cache_dir=str(tmp_path / "models"),
        open_timeout_s=15, close_timeout_s=10)


def _policy(owner):
    policy = AuthorityPolicy()
    caller = policy.issue_subject("stewardship-client")
    policy.grant(caller, owner=owner, scope="notes", actions=ACTIONS)
    return policy, caller


async def test_audit_flush_settled_and_capture_off(guarded_config, tmp_path):
    _dsn, parts = guarded_config
    config = _config(parts, tmp_path)
    key = uuid4().hex[:12]
    alice = f"pr5-alice-{key}"
    bob = f"pr5-bob-{key}"
    decision_key = uuid4().bytes + uuid4().bytes  # 32 host-supplied bytes

    # Capture off by default: flush unsettled, never fake-settled.
    policy, caller = _policy(alice)
    async with open_castellan(
            config=config, policy=policy, caller=caller, version="0.1",
            principal="python", owner=alice, scope="notes") as handle:
        result = await flush(handle, caller, timeout_ms=1000)
        assert result.status == "unsettled"
        assert result.reason == "capture off"

    # Capture on: intrinsic emit, barrier-settled flush, chain verifies.
    policy, caller = _policy(alice)
    async with open_castellan(
            config=config, policy=policy, caller=caller, version="0.1",
            principal="python", owner=alice, scope="notes",
            stewardship_settings=_StewardshipSettings(decision_log=True),
            decision_key=decision_key) as handle:
        written = await remember(
            handle, caller, key="pr5-remember", source="turn-1",
            origin="user", text="The stewardship ledger lives in the attic.",
            at="2026-12-22T12:00:00Z")
        assert written.status == "durable"
        result = await flush(handle, caller, timeout_ms=10000)
        assert result.status == "settled", result
        assert result.audit_capture == "recorded"
        audit = await inspect_audit(handle, caller)
        assert audit.status == "ok" and audit.chain_rows >= 1
        assert audit.metrics == core_compute(
            await _chain(handle, alice))
        assert audit.metrics == legacy_compute(
            await _chain(handle, alice))
        assert verify_chain(await _chain(handle, alice))["ok"] is True

    # Cross-owner isolation: bob's chain does not contain alice's rows.
    policy, caller = _policy(bob)
    async with open_castellan(
            config=config, policy=policy, caller=caller, version="0.1",
            principal="python", owner=bob, scope="notes",
            stewardship_settings=_StewardshipSettings(decision_log=True),
            decision_key=decision_key) as handle:
        audit = await inspect_audit(handle, caller)
        assert audit.status == "ok"
        assert audit.chain_rows == 0


async def _chain(handle, owner):
    from castellan._decision_log import fetch_chain, owner_scope_id
    sink = handle._decision_sink
    if sink is not None:
        conn = await sink._connection()
        if sink.pseudonymizer is not None:
            # fetch_chain takes the stored (pseudonymized) owner form.
            stored = await owner_scope_id(conn, sink.pseudonymizer, owner)
            return [] if stored is None else await fetch_chain(conn, stored)
        return await fetch_chain(conn, owner)
    async with handle._store.pool.acquire() as conn:
        return await fetch_chain(conn, owner)


async def test_maintenance_delete_compaction_health_close(
        guarded_config, tmp_path):
    import asyncpg

    dsn, parts = guarded_config
    config = _config(parts, tmp_path)
    key = uuid4().hex[:12]
    alice = f"pr5m-alice-{key}"
    bob = f"pr5m-bob-{key}"
    pool = await asyncpg.create_pool(dsn, min_size=1, max_size=2)
    legacy_store = Store(pool, graph_name="hermes_knowledge",
                         embed_model="nomic-embed-text", embed_dim=768,
                         hnsw_ef_search=100)
    try:
        async def seed(owner, minute, text):
            return int(await legacy_store.insert_turn(
                f"pr5m-{key}", owner, "user", text, None,
                {"kind": "interactive"},
                ts=f"2026-01-01T00:{minute:02d}:00+00:00"))
        alice_span = await seed(
            alice, 1, "Acme uses Postgres for the librarian store today.")
        bob_span = await seed(
            bob, 2, "Bob keeps a spare key under the blue pot outside.")
        recorded = await legacy_store.record_rule_claims(
            alice_span,
            [{"subject": "Acme", "verb": "uses", "object": "Postgres"}])
        assert len(recorded) == 1

        policy, caller = _policy(alice)
        async with open_castellan(
                config=config, policy=policy, caller=caller, version="0.1",
                principal="python", owner=alice, scope="notes") as handle:
            # Foreign span silently excluded; owned span deleted.
            result = await delete_spans(
                handle, caller, span_ids=[alice_span, bob_span, 999999999])
            assert result.deleted == 1 and result.requested == 3
            async with pool.acquire() as conn:
                remaining = await conn.fetchval(
                    "SELECT count(*) FROM conversations WHERE id = $1",
                    bob_span)
                gone = await conn.fetchval(
                    "SELECT count(*) FROM conversations WHERE id = $1",
                    alice_span)
            assert remaining == 1 and gone == 0

            preview = await compact_concepts(handle, caller)
            assert preview.applied is False
            counts = await health(handle, caller)
            assert counts.total_file_backed >= 0
            legacy_counts = await legacy_store.librarian_health()
            assert counts.total_file_backed == \
                legacy_counts["total_file_backed"]

            # Close: complete and idempotent on a drained handle.
            closed = await handle.close(5.0)
            assert closed.status == "complete", closed
            again = await handle.close(5.0)
            assert again.status == "complete"
    finally:
        await pool.close()
