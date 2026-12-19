"""D2 (#313) conformance against docs/specs/memory-core/v0.1 fixtures.

examples.json / exchange.schema.json are independent synthetic cases. These
tests drive the real operations and check that every produced response uses
the contract's status vocabulary and exactly the field shape of the matching
example response (the schema is closed: additionalProperties=false). They do
not claim full seven-operation conformance -- see castellan.operations for
the gaps (no audit capture, so flush is unsettled, never settled).
"""
from __future__ import annotations

import json
from pathlib import Path

from test_castellan_operations import AT, FakeStore, make_handle

from castellan import flush, get, recall, remember, status

SPEC_DIR = Path(__file__).resolve().parents[1] / "docs" / "specs" / "memory-core" / "v0.1"
EXAMPLES = json.loads((SPEC_DIR / "examples.json").read_text(encoding="utf-8"))
SCHEMA = json.loads((SPEC_DIR / "exchange.schema.json").read_text(encoding="utf-8"))

SEVEN_OPS = {"open", "remember", "status", "recall", "get", "flush", "close"}


def _schema_status_vocab() -> set[str]:
    vocab: set[str] = set()

    def walk(node):
        if isinstance(node, dict):
            props = node.get("properties") or {}
            status_schema = props.get("status") or {}
            vocab.update(status_schema.get("enum") or [])
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(SCHEMA)
    return vocab


def _example_shapes(operation: str, status_value: str) -> list[set[str]]:
    return [
        set(case["response"].keys())
        for case in EXAMPLES
        if case["operation"] == operation
        and case["response"].get("status") == status_value
    ]


def assert_conforms(operation: str, body: dict) -> None:
    assert body["status"] in _schema_status_vocab(), body
    shapes = _example_shapes(operation, body["status"])
    assert shapes, f"no example for {operation}/{body['status']}"
    assert set(body.keys()) in shapes, (
        f"{operation}/{body['status']} keys {sorted(body)} not in example "
        f"shapes {[sorted(s) for s in shapes]}")


def test_examples_cover_exactly_the_seven_operations() -> None:
    assert {case["operation"] for case in EXAMPLES} == SEVEN_OPS
    # Every example response status is in the schema vocabulary.
    vocab = _schema_status_vocab()
    assert {case["response"]["status"] for case in EXAMPLES} <= vocab


async def test_example_scenario_shapes_and_vocabulary() -> None:
    store = FakeStore()
    _p, caller, _g, handle = make_handle(store, owner="demo", scope="project")

    written = await remember(
        handle, caller, key="k1", source="turn-1", origin="user",
        text="Use PostgreSQL.", at=AT)
    # Direct commit, so durable (not the queued "accepted" example).
    assert written.status == "durable"
    assert_conforms("remember", written.to_dict())

    retry = await remember(
        handle, caller, key="k1", source="turn-1", origin="user",
        text="Use PostgreSQL.", at=AT)
    assert retry.to_dict() == written.to_dict()
    assert_conforms("remember", retry.to_dict())

    conflict = await remember(
        handle, caller, key="k1", source="turn-1", origin="user",
        text="Changed", at=AT)
    assert conflict.to_dict() == {"status": "rejected", "reason": "key_conflict"}
    assert_conforms("remember", conflict.to_dict())

    found = await recall(handle, caller, query="PostgreSQL",
                         max_items=2, max_bytes=256)
    assert found.status == "ok"
    assert found.items[0].text == "Use PostgreSQL."
    assert found.items[0].source == "turn-1"
    assert found.items[0].validity == "active"
    assert found.items[0].basis == "explicit"
    assert found.counts == {"requested": 2, "selected": 1,
                            "authorized": 1, "delivered": 1}
    assert_conforms("recall", found.to_dict())
    assert set(found.to_dict()["items"][0].keys()) == {
        "ref", "text", "source", "validity", "basis", "reasons"}

    empty = await recall(handle, caller, query="Weather",
                         max_items=2, max_bytes=256)
    assert empty.status == "empty"
    assert_conforms("recall", empty.to_dict())

    budget = await recall(handle, caller, query="PostgreSQL",
                          max_items=2, max_bytes=1)
    assert budget.status == "budget_exhausted"
    assert budget.truncated_by == "max_bytes"
    assert_conforms("recall", budget.to_dict())

    got = await get(handle, caller, ref=written.ref)
    assert got.status == "ok" and got.item.text == "Use PostgreSQL."
    assert_conforms("get", got.to_dict())

    hidden = await get(handle, caller, ref="hidden")
    assert hidden.to_dict() == {"status": "not_found"}
    assert_conforms("get", hidden.to_dict())

    resolved = await status(handle, caller, receipt=written.receipt)
    assert resolved.status == "ok"
    assert_conforms("status", resolved.to_dict())
    assert set(resolved.to_dict()["audit"].keys()) == {
        "capture", "chain_integrity", "coverage"}

    unknown = await status(handle, caller, receipt="unknown")
    assert unknown.to_dict() == {"status": "not_found"}
    assert_conforms("status", unknown.to_dict())

    flushed = await flush(handle, caller, timeout_ms=500)
    # Zero pending, but no audit capture exists: the settled example requires
    # capture=recorded/coverage=complete, which we cannot honestly claim.
    assert flushed.status == "unsettled"
    assert flushed.to_dict()["boundary"]["writes_pending"] == 0
    assert_conforms("flush", flushed.to_dict())
    assert set(flushed.to_dict()["boundary"].keys()) == {
        "watermark", "writes_pending", "outbox_pending", "decisions_pending",
        "writes_failed", "timed_out", "audit"}


async def test_unavailable_and_unconfirmed_shapes() -> None:
    store = FakeStore()
    _p, caller, _g, handle = make_handle(store)
    store.fail = True

    unconfirmed = await remember(
        handle, caller, key="k1", source="turn-1", origin="user",
        text="Use PostgreSQL.", at=AT)
    assert unconfirmed.to_dict() == {"status": "unconfirmed"}
    assert_conforms("remember", unconfirmed.to_dict())

    down_recall = await recall(handle, caller, query="PostgreSQL",
                               max_items=2, max_bytes=256)
    assert down_recall.to_dict() == {"status": "error", "code": "unavailable"}
    assert_conforms("recall", down_recall.to_dict())

    down_status = await status(handle, caller, receipt="r1")
    assert down_status.to_dict() == {"status": "error", "code": "unavailable"}
    assert_conforms("status", down_status.to_dict())
