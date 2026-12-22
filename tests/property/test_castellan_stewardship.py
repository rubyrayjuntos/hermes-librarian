"""PR 5 stage 3 stewardship: core maintenance differential vs legacy (#334).

Minimal slice tests; the integrator extends. Pure differentials pin
``compaction_keepers``/cosine/ABOUT concept helpers against the legacy
implementations; operation tests use a fake store through the real
authority policy (grant required, owner from handle, preview default).
"""
from __future__ import annotations

from dataclasses import replace

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from castellan import AuthorityPolicy, compact_concepts, delete_spans, health
from castellan._about_concepts import _extract_concepts as core_extract
from castellan._about_concepts import should_purge_concept as core_purge
from castellan._compaction import _cosine_similarity as core_cosine
from castellan._compaction import compaction_keepers as core_keepers
from castellan.errors import AccessDenied, InvalidRequest
from castellan.lifecycle import CastellanHandle
from hermes_librarian.about_concepts import _extract_concepts as legacy_extract
from hermes_librarian.about_concepts import should_purge_concept as legacy_purge
from hermes_librarian.store import compaction_keepers as legacy_keepers
from hermes_librarian.store_vec import _cosine_similarity as legacy_cosine

PAIRS = st.lists(
    st.tuples(
        st.integers(min_value=1, max_value=50),
        st.integers(min_value=1, max_value=50),
        st.floats(min_value=0.0, max_value=1.0, allow_nan=False),
    ),
    max_size=30,
)


@settings(max_examples=300, deadline=None)
@given(PAIRS)
def test_stewardship_compaction_keepers_differential_triples(pairs) -> None:
    assert core_keepers(pairs) == legacy_keepers(pairs)


@settings(max_examples=300, deadline=None)
@given(st.lists(st.tuples(st.integers(1, 50), st.integers(1, 50)), max_size=30))
def test_stewardship_compaction_keepers_differential_pairs(pairs) -> None:
    assert core_keepers(pairs) == legacy_keepers(pairs)
    # Keeper is the component minimum and never itself a loser.
    mapping = core_keepers(pairs)
    for loser, keeper in mapping.items():
        assert keeper < loser
        assert keeper not in mapping


def test_stewardship_compaction_keepers_deterministic_cases() -> None:
    assert core_keepers([]) == {}
    assert core_keepers([(2, 3, 0.95), (1, 2, 0.93)]) == {2: 1, 3: 1}
    assert core_keepers([(5, 5, 1.0)]) == {}


@settings(max_examples=200, deadline=None)
@given(
    st.lists(st.floats(-2, 2, allow_nan=False, allow_infinity=False), max_size=8),
    st.lists(st.floats(-2, 2, allow_nan=False, allow_infinity=False), max_size=8),
)
def test_stewardship_cosine_differential(a, b) -> None:
    assert core_cosine(a, b) == legacy_cosine(a, b)
    assert core_cosine(None, b) == legacy_cosine(None, b)


@settings(max_examples=200, deadline=None)
@given(st.text(max_size=120))
def test_stewardship_about_concept_helpers_differential(text) -> None:
    assert core_extract(text) == legacy_extract(text)
    assert core_purge(text) == legacy_purge(text)


# --------------------------------------------------------------------------
# Maintenance operations against a fake store
# --------------------------------------------------------------------------

class FakeMaintenanceStore:
    def __init__(self) -> None:
        self.deleted_calls: list[tuple[str, list[int]]] = []
        self.merged: list[tuple[int, int]] = []
        self.pruned: list[list[int]] = []

    async def delete_spans(self, owner, span_ids):
        self.deleted_calls.append((owner, list(span_ids)))
        # Owned-only count: pretend id 99 is foreign.
        return len([i for i in span_ids if i != 99])

    async def librarian_health(self):
        return {"total_file_backed": 3, "missing_hash": 1, "missing_doc_type": 0}

    async def ensure_about_labels(self):
        return None

    async def fetch_concepts(self):
        return [
            {"id": 1, "name": "Atlas Vault", "weight": 1,
             "created_at": None, "degree": 2},
            {"id": 2, "name": "atlas vault", "weight": 1,
             "created_at": None, "degree": 1},
        ]

    async def find_orphan_concept_ids(self, days=7):
        return [7]

    async def preview_concept_compaction(self, pairs, orphan_ids):
        return {
            "pairs": [{"keeper": k, "loser": l, "cosine": c} for k, l, c in pairs],
            "orphans": list(orphan_ids),
            "bridge_rows_affected": 4,
        }

    async def merge_concept_pair(self, keeper_id, loser_id):
        self.merged.append((keeper_id, loser_id))
        return True

    async def prune_orphan_concepts(self, orphan_ids):
        self.pruned.append(list(orphan_ids))
        return len(orphan_ids)


def make_handle(store, actions):
    policy = AuthorityPolicy()
    caller = policy.issue_subject("app-one")
    policy.grant(caller, owner="owner-a", scope="notes", actions=actions)
    ctx = policy.authorize(caller, owner="owner-a", scope="notes",
                           action="open", principal="test")
    return caller, CastellanHandle(replace(ctx, version="0.1"), policy, store)


async def test_stewardship_delete_spans_owner_from_handle_owned_count() -> None:
    store = FakeMaintenanceStore()
    caller, handle = make_handle(store, ["open", "delete_spans"])
    result = await delete_spans(handle, caller, span_ids=[1, 99, 2])
    assert store.deleted_calls == [("owner-a", [1, 99, 2])]
    assert result.to_dict() == {"deleted": 2, "requested": 3}
    empty = await delete_spans(handle, caller, span_ids=[])
    assert empty.deleted == 0 and len(store.deleted_calls) == 1
    with pytest.raises(InvalidRequest):
        await delete_spans(handle, caller, span_ids=[0])
    with pytest.raises(InvalidRequest):
        await delete_spans(handle, caller, span_ids="12")


async def test_stewardship_maintenance_ops_require_their_grant() -> None:
    store = FakeMaintenanceStore()
    caller, handle = make_handle(store, ["open"])
    with pytest.raises(AccessDenied):
        await delete_spans(handle, caller, span_ids=[1])
    with pytest.raises(AccessDenied):
        await compact_concepts(handle, caller)
    with pytest.raises(AccessDenied):
        await health(handle, caller)


async def test_stewardship_compact_concepts_preview_default_then_apply() -> None:
    store = FakeMaintenanceStore()
    caller, handle = make_handle(store, ["open", "compact_concepts"])
    preview = await compact_concepts(handle, caller)
    assert preview.applied is False
    assert preview.pairs == ({"keeper": 1, "loser": 2, "cosine": 1.0},)
    assert preview.orphans == (7,)
    assert store.merged == [] and store.pruned == []
    applied = await compact_concepts(handle, caller, apply=True)
    assert applied.applied is True and applied.merged == 1 and applied.pruned == 1
    assert store.merged == [(1, 2)] and store.pruned == [[7]]
    with pytest.raises(InvalidRequest):
        await compact_concepts(handle, caller, apply="yes")  # type: ignore[arg-type]


async def test_stewardship_health_counts_and_ledger() -> None:
    store = FakeMaintenanceStore()
    caller, handle = make_handle(store, ["open", "health"])
    result = await health(handle, caller)
    assert result.total_file_backed == 3 and result.missing_hash == 1
    assert set(result.write_ledger) >= {"dropped_writes", "writes_failed"}
