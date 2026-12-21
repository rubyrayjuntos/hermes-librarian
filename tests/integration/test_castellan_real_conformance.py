"""Real-store HM-00B compatibility conformance (#322, B-01/02/03/42).

The committed v0.1 examples supply request inputs, not fabricated results.
Write through the public API and inspect independently via a read-only SQL
probe. This exercises the existing lexical/receipt lane, not full MVP parity.
No fake store, monkeypatch, model calls, benchmark, or production database.
The design's not-yet-bound use-cases remain explicitly pending elsewhere.
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
from urllib.parse import unquote, urlsplit
from uuid import uuid4

import pytest

from castellan import (
    AccessDenied,
    AccessRevoked,
    AuthorityPolicy,
    CastellanConfig,
    HandleClosed,
    InvalidRequest,
    flush,
    get,
    open_castellan,
    recall,
    remember,
    status,
)

pytestmark = pytest.mark.integration
SPEC = Path(__file__).resolve().parents[2] / "docs/specs/memory-core/v0.1"
EXAMPLES = json.loads((SPEC / "examples.json").read_text(encoding="utf-8"))
ACTIONS = ("open", "remember", "status", "recall", "get", "flush")


def _example(operation, outcome):
    return next(
        item for item in EXAMPLES
        if item["operation"] == operation and item["response"]["status"] == outcome
    )


def _assert_shape(operation, result):
    # Check the historical example's closed object shape, including nesting.
    # This is not a general JSON Schema evaluator or evidence of all variants.
    def shape(expected, actual):
        if isinstance(expected, dict):
            assert isinstance(actual, dict)
            assert set(actual) == set(expected)
            for key in expected:
                shape(expected[key], actual[key])
        elif isinstance(expected, list):
            assert isinstance(actual, list)
            if expected:
                for item in actual:
                    shape(expected[0], item)
        else:
            assert type(actual) is type(expected)

    shape(_example(operation, result["status"])["response"], result)


def _write_request(outcome="durable"):
    return {
        key: value
        for key, value in _example("remember", outcome)["request"].items()
        if key != "handle"
    }


@pytest.fixture
def real_config(request, hermes_test_dsn):
    """Refuse unsafe targets *before* requesting the repo migration fixture."""
    import psycopg

    try:
        parts = urlsplit(hermes_test_dsn)
        host = parts.hostname
        port = parts.port or 5432
        assert parts.scheme in ("postgres", "postgresql")
        assert host in ("127.0.0.1", "localhost", "::1")
        assert port not in (5450, 5452)
        assert parts.path == "/hermes_test"
        assert not parts.query and not parts.fragment
        assert parts.username and parts.password
    except (ValueError, AssertionError):
        pytest.fail("refusing non-disposable database target", pytrace=False)
    # Probe the cluster before migration; do not connect to a live/installed
    # cluster even if a test database also exists there.
    with psycopg.connect(
        host=host, port=port, dbname="postgres",
        user=unquote(parts.username), password=unquote(parts.password),
        connect_timeout=5,
    ) as conn:
        names = conn.execute("SELECT datname FROM pg_database").fetchall()
    assert not any(name.startswith("hermes_memory") for (name,) in names)
    request.getfixturevalue("migrated_db")
    return CastellanConfig.from_environment(
        {"CASTELLAN_PG_PASSWORD": unquote(parts.password)},
        host=host, port=port, user=unquote(parts.username),
        database="hermes_test",
        application_name=f"castellan-conformance-{uuid4().hex[:8]}",
        open_timeout_s=15, close_timeout_s=10,
    )


@pytest.fixture
async def audit_probe(real_config):
    """Independent observation and scoped cleanup; no direct fixture inserts."""
    import asyncpg

    conn = await asyncpg.connect(
        host=real_config.host, port=real_config.port, user=real_config.user,
        password=real_config.password.reveal(), database=real_config.database,
    )
    try:
        assert await conn.fetchval("SELECT current_database()") == "hermes_test"
        owners = ("conformance-" + uuid4().hex, "conformance-" + uuid4().hex)
        try:
            yield conn, owners
        finally:
            # Delete only this test's unique, authorized namespaces.
            await conn.execute(
                "DELETE FROM memory_entries WHERE agent_identity = ANY($1::text[])",
                list(owners),
            )
    finally:
        await conn.close()



def _policy(owner, scope, actions=ACTIONS):
    policy = AuthorityPolicy()
    caller = policy.issue_subject("conformance-client")
    grant = policy.grant(caller, owner=owner, scope=scope, actions=actions)
    return policy, caller, grant


def _open(config, policy, caller, owner, scope):
    return open_castellan(
        config=config, policy=policy, caller=caller, version="0.1",
        principal="python", owner=owner, scope=scope,
    )


async def _rows(conn, owner):
    return await conn.fetch(
        "SELECT content, metadata FROM memory_entries WHERE agent_identity = $1 ORDER BY id",
        owner,
    )


async def test_b42_real_examples_roundtrip_and_reopen(real_config, audit_probe):
    conn, (owner, _) = audit_probe
    scope = _example("open", "ok")["request"]["scope"]
    request = _write_request()
    policy, caller, _ = _policy(owner, scope)
    assert not await _rows(conn, owner)
    async with _open(real_config, policy, caller, owner, scope) as handle:
        assert handle.version == "0.1"
        assert handle.is_open
        assert await handle.revalidate(caller) == policy.revision

        # Existing schema-negative examples: reject before any persisted row.
        with pytest.raises(InvalidRequest):
            await remember(handle, caller, **dict(request, at="not a timestamp"))
        with pytest.raises(InvalidRequest):
            await remember(handle, caller, **dict(request, key=" "))
        assert not await _rows(conn, owner)

        written = await remember(handle, caller, **request)
        assert written.status == "durable", written.to_dict()
        _assert_shape("remember", written.to_dict())
        assert written.receipt and written.ref

        # Independently observe real committed source and retry metadata.
        rows = await _rows(conn, owner)
        assert len(rows) == 1
        assert rows[0]["content"] == request["text"]
        meta = rows[0]["metadata"]
        if isinstance(meta, str):
            meta = json.loads(meta)
        stored = meta["castellan"]
        assert stored["owner"] == owner and stored["scope"] == scope
        for field in ("key", "source", "origin", "at"):
            assert stored[field] == request[field]
        assert stored["receipt"] == written.receipt
        assert stored["ref"] == written.ref

        copies = await asyncio.gather(
            remember(handle, caller, **request), remember(handle, caller, **request)
        )
        assert all(copy.to_dict() == written.to_dict() for copy in copies)
        assert len(await _rows(conn, owner)) == 1
        conflicting = await remember(handle, caller, **_write_request("rejected"))
        assert conflicting.to_dict() == {"status": "rejected", "reason": "key_conflict"}
        _assert_shape("remember", conflicting.to_dict())
        assert len(await _rows(conn, owner)) == 1
        assert (await _rows(conn, owner))[0]["content"] == request["text"]

        # The original example's "Database?" is semantic, while current
        # v0.1 recall is lexical; use the exact stored term, as the historical
        # suite does. This does not establish semantic B-19/B-20/B-27 parity.
        query = request["text"].split()[-1].rstrip(".")
        recall_request = _example("recall", "ok")["request"]
        found = await recall(
            handle, caller, query=query,
            max_items=recall_request["max_items"], max_bytes=recall_request["max_bytes"],
        )
        assert found.status == "ok"
        _assert_shape("recall", found.to_dict())
        assert [item.ref for item in found.items] == [written.ref]
        assert found.items[0].text == request["text"]
        assert found.items[0].source == request["source"]
        assert found.items[0].basis == "explicit"
        assert found.counts == {"requested": 2, "selected": 1, "authorized": 1, "delivered": 1}
        assert sum(len(item.text.encode("utf-8")) for item in found.items) <= 256

        budget = await recall(handle, caller, query=query, max_items=2, max_bytes=1)
        assert budget.status == "budget_exhausted"
        assert budget.counts["delivered"] == 0
        assert budget.truncated and budget.truncated_by == "max_bytes"
        _assert_shape("recall", budget.to_dict())
        empty = await recall(
            handle, caller, query=_example("recall", "empty")["request"]["query"],
            max_items=2, max_bytes=256,
        )
        assert empty.status == "empty"
        assert empty.counts == {"requested": 2, "selected": 0, "authorized": 0, "delivered": 0}
        _assert_shape("recall", empty.to_dict())

        read = await get(handle, caller, ref=written.ref)
        assert read.status == "ok"
        assert read.item.ref == written.ref and read.item.text == request["text"]
        _assert_shape("get", read.to_dict())
        receipt = await status(handle, caller, receipt=written.receipt)
        assert receipt.status == "ok"
        assert receipt.to_dict()["custody"] == "durable"
        assert receipt.to_dict()["persistence"] == "committed"
        _assert_shape("status", receipt.to_dict())
        assert request["text"] not in json.dumps(receipt.to_dict())

        flushed = await flush(handle, caller, timeout_ms=500)
        _assert_shape("flush", flushed.to_dict())
        boundary = flushed.to_dict()["boundary"]
        if boundary["audit"]["capture"] != "recorded":
            assert flushed.status == "unsettled"
        if flushed.status == "settled":
            assert not any(boundary[key] for key in (
                "writes_pending", "outbox_pending", "decisions_pending",
                "writes_failed", "timed_out",
            ))

    assert not handle.is_open
    with pytest.raises(HandleClosed):
        await get(handle, caller, ref=written.ref)
    # New policy and handle, same scope: real durable receipt lookup, not a
    # simulated restart or a claim of cross-process/concurrent receipt proof.
    next_policy, next_caller, _ = _policy(owner, scope)
    async with _open(real_config, next_policy, next_caller, owner, scope) as reopened:
        recovered = await status(reopened, next_caller, receipt=written.receipt)
        assert recovered.status == "ok"
        assert recovered.to_dict()["receipt"] == written.receipt
        reread = await get(reopened, next_caller, ref=written.ref)
        assert reread.item.text == request["text"]
        assert (await remember(reopened, next_caller, **request)).to_dict() == written.to_dict()
        assert len(await _rows(conn, owner)) == 1


async def test_b42_real_scope_and_grant_denials(real_config, audit_probe):
    conn, (owner, foreign_owner) = audit_probe
    scope = "project"
    request = _write_request()
    policy, caller, grant = _policy(owner, scope)
    other_policy, other_caller, _ = _policy(foreign_owner, scope)
    async with (
        _open(real_config, policy, caller, owner, scope) as handle,
        _open(real_config, other_policy, other_caller, foreign_owner, scope) as other,
    ):
        written = await remember(handle, caller, **request)
        assert written.status == "durable"
        other_written = await remember(other, other_caller, **request)
        assert other_written.status == "durable"
        assert written.ref != other_written.ref
        assert written.receipt != other_written.receipt
        missing = _example("get", "not_found")["request"]["ref"]
        result = await get(handle, caller, ref=other_written.ref)
        assert result.to_dict() == (await get(handle, caller, ref=missing)).to_dict()
        assert result.to_dict() == {"status": "not_found"}
        unknown = _example("status", "not_found")["request"]["receipt"]
        hidden = await status(handle, caller, receipt=other_written.receipt)
        assert hidden.to_dict() == (await status(handle, caller, receipt=unknown)).to_dict()
        assert hidden.to_dict() == {"status": "not_found"}
        found = await recall(handle, caller, query="PostgreSQL", max_items=2, max_bytes=256)
        assert [item.ref for item in found.items] == [written.ref]
        assert found.counts["selected"] == found.counts["delivered"] == 1

        # Same owner, different authorized scope, must also look absent.
        isolated_scope = _example("open", "error")["request"]["scope"]
        scoped_policy, scoped_caller, _ = _policy(owner, isolated_scope)
        async with _open(real_config, scoped_policy, scoped_caller, owner, isolated_scope) as scoped:
            assert (await get(scoped, scoped_caller, ref=written.ref)).to_dict() == {"status": "not_found"}
            assert (await status(scoped, scoped_caller, receipt=written.receipt)).to_dict() == {"status": "not_found"}
            scoped_recall = await recall(scoped, scoped_caller, query="PostgreSQL", max_items=2, max_bytes=256)
            assert scoped_recall.status == "empty"
            assert scoped_recall.counts["selected"] == 0

        with pytest.raises(AccessDenied):
            await get(handle, other_caller, ref=written.ref)
        with pytest.raises(AccessDenied):
            await remember(handle, other_caller, **request)
        assert policy.revoke(grant)
        with pytest.raises(AccessRevoked):
            await get(handle, caller, ref=written.ref)
        with pytest.raises(AccessRevoked):
            await remember(handle, caller, **request)
        assert len(await _rows(conn, owner)) == len(await _rows(conn, foreign_owner)) == 1

    limited_policy, limited_caller, _ = _policy(owner, scope, actions=("open",))
    async with _open(real_config, limited_policy, limited_caller, owner, scope) as limited:
        with pytest.raises(AccessDenied):
            await remember(limited, limited_caller, **request)
        with pytest.raises(AccessDenied):
            await get(limited, limited_caller, ref=written.ref)
    assert len(await _rows(conn, owner)) == 1
