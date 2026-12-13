"""Sprint 6 latest route: current claim plus its previous interval (spec 2026-12-13 §3.2)."""
from __future__ import annotations

import pytest

from tests.integration.claims_helpers import span

pytestmark = [pytest.mark.store, pytest.mark.integration]


def lives(obj):
    return {"subject": "Raul", "verb": "lives in", "object": obj, "polarity": "positive"}


@pytest.mark.asyncio
async def test_current_then_previous_owner_scoped(store, clean_hermes_test_db):
    for minute, city in [(1, "NYC"), (2, "Austin")]:
        await store.record_rule_claims(await span(store, "alice", minute), [lives(city)])
    await store.record_rule_claims(await span(store, "bob", 3), [lives("Boston")])
    await store.record_rule_claims(await span(store, "alice", 4),
                                   [{"subject": "Raul", "verb": "uses", "object": "Atlas"}])

    rows = await store.current_and_previous_claims("alice", ["raul"], limit=2)
    assert [(r["kind"], r["fact_text"]) for r in rows] == [
        ("current", "Raul lives in Austin"), ("previous", "Raul lives in NYC")]
    assert rows[1]["valid_to"] == rows[0]["valid_from"]
    assert rows[1]["of_claim_id"] == rows[0]["claim_id"]
    # bob's claim and the non-functional "uses" claim never appear for alice
    assert all("Boston" not in r["fact_text"] and "Atlas" not in r["fact_text"] for r in rows)
    bob = await store.current_and_previous_claims("bob", ["raul"], limit=2)
    assert [(r["kind"], r["fact_text"]) for r in bob] == [("current", "Raul lives in Boston")]


@pytest.mark.asyncio
async def test_no_match_or_short_terms_return_nothing(store, clean_hermes_test_db):
    await store.record_rule_claims(await span(store, "alice", 1), [lives("NYC")])
    assert await store.current_and_previous_claims("alice", ["zz", ""], limit=2) == []
    assert await store.current_and_previous_claims("alice", ["%"], limit=2) == []
    assert await store.current_and_previous_claims("alice", ["denver"], limit=2) == []
