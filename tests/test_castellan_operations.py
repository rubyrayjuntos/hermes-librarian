"""D2 (#313): castellan remember/status/recall/get/flush + shared packing.

Storage is faked through the CastellanStore protocol; authority uses the real
AuthorityPolicy. Handles are built through the lifecycle constructor directly
(open_castellan always builds a real Store, so there is no public store seam).
"""
from __future__ import annotations

import asyncio
import copy
import re
from dataclasses import replace

import pytest

from castellan import (
    AccessDenied,
    AccessRevoked,
    AuthorityPolicy,
    CastellanConfig,
    ConfigError,
    EvidenceResult,
    HandleClosed,
    InvalidRequest,
    SecretStr,
    flush,
    get,
    pack_injection,
    prefetch,
    recall,
    receipt_for,
    ref_for,
    remember,
    status,
)
from castellan.lifecycle import CastellanHandle
from castellan.packing import DEFAULT_FULL_SPAN_CAP, DEFAULT_SPAN_CHARS

ALL_ACTIONS = ["open", "remember", "status", "recall", "get", "flush", "prefetch"]
AT = "2026-12-16T12:00:00Z"


class FakeStore:
    """In-memory CastellanStore. Rows keyed by (owner, scope, key)."""

    def __init__(self) -> None:
        self.rows: dict[tuple[str, str, str], dict] = {}
        self.insert_count = 0
        self.fail = False
        self.foreign_search_row: dict | None = None

    def _check(self) -> None:
        if self.fail:
            raise RuntimeError("store down")

    async def castellan_find(self, owner, scope, key):
        self._check()
        row = self.rows.get((owner, scope, key))
        return copy.deepcopy(row) if row else None

    async def castellan_insert(self, owner, scope, content, metadata, embedding=None):
        self._check()
        self.insert_count += 1
        meta = metadata["castellan"]
        row = {"ref": meta["ref"], "content": content,
               "metadata": copy.deepcopy(metadata),
               "has_embedding": embedding is not None}
        self.rows[(owner, scope, meta["key"])] = row
        return copy.deepcopy(row)

    async def _scan(self, owner, scope, field, value):
        self._check()
        for (o, s, _k), row in self.rows.items():
            if o == owner and s == scope and row["metadata"]["castellan"].get(field) == value:
                return copy.deepcopy(row)
        return None

    async def castellan_get(self, owner, scope, ref):
        return await self._scan(owner, scope, "ref", ref)

    async def castellan_find_receipt(self, owner, scope, receipt):
        return await self._scan(owner, scope, "receipt", receipt)

    async def castellan_search(self, owner, scope, query, k):
        self._check()
        tokens = set(re.findall(r"[a-z0-9]+", query.lower()))
        out = []
        for (o, s, _k), row in self.rows.items():
            if o != owner or s != scope:
                continue
            words = set(re.findall(r"[a-z0-9]+", row["content"].lower()))
            matched = len(tokens & words)
            if matched:
                hit = copy.deepcopy(row)
                hit["score"] = matched / max(len(tokens), 1)
                out.append(hit)
        if self.foreign_search_row is not None:
            out.append(copy.deepcopy(self.foreign_search_row))
        return out[:k]


def make_handle(store, *, owner="owner-a", scope="notes", actions=ALL_ACTIONS,
                policy=None, subject_id="app-one", config=None,
                prefetch_settings=None):
    policy = policy or AuthorityPolicy()
    caller = policy.issue_subject(subject_id)
    grant_id = policy.grant(caller, owner=owner, scope=scope, actions=actions)
    ctx = policy.authorize(caller, owner=owner, scope=scope, action="open",
                           principal="test")
    handle = CastellanHandle(
        replace(ctx, version="0.1"), policy, store,
        config=config, prefetch_settings=prefetch_settings)
    return policy, caller, grant_id, handle


async def _remember(handle, caller, key="k1", text="Use PostgreSQL.", **kw):
    return await remember(
        handle, caller, key=key, source=kw.pop("source", "turn-1"),
        origin=kw.pop("origin", "user"), text=text, at=kw.pop("at", AT), **kw,
    )


# ---------------------------------------------------------------- remember

async def test_remember_durable_with_provenance_metadata() -> None:
    store = FakeStore()
    _p, caller, _g, handle = make_handle(store)
    result = await _remember(handle, caller)
    assert result.status == "durable"
    assert result.receipt == receipt_for("owner-a", "notes", "k1")
    assert result.ref == ref_for("owner-a", "notes", "k1")
    assert result.to_dict() == {
        "status": "durable", "receipt": result.receipt, "ref": result.ref}
    meta = store.rows[("owner-a", "notes", "k1")]["metadata"]["castellan"]
    assert meta["owner"] == "owner-a" and meta["scope"] == "notes"
    assert meta["key"] == "k1" and meta["source"] == "turn-1"
    assert meta["origin"] == "user" and meta["at"] == AT
    assert meta["receipt"] == result.receipt and meta["ref"] == result.ref
    assert len(meta["payload_hash"]) == 64
    # Source text preserved verbatim.
    assert store.rows[("owner-a", "notes", "k1")]["content"] == "Use PostgreSQL."


async def test_remember_retry_converges_and_changed_payload_conflicts() -> None:
    store = FakeStore()
    _p, caller, _g, handle = make_handle(store)
    first = await _remember(handle, caller)
    retry = await _remember(handle, caller)
    assert (retry.receipt, retry.ref) == (first.receipt, first.ref)
    assert store.insert_count == 1

    conflict = await _remember(handle, caller, text="Changed")
    assert conflict.to_dict() == {"status": "rejected", "reason": "key_conflict"}
    assert store.insert_count == 1
    got = await get(handle, caller, ref=first.ref)
    assert got.item.text == "Use PostgreSQL."


async def test_concurrent_identical_retries_converge_on_one_row() -> None:
    store = FakeStore()
    _p, caller, _g, handle = make_handle(store)
    results = await asyncio.gather(*[_remember(handle, caller) for _ in range(5)])
    assert len({(r.receipt, r.ref) for r in results}) == 1
    assert all(r.status == "durable" for r in results)
    assert store.insert_count == 1


async def test_receipt_resolves_under_new_handle_and_policy() -> None:
    store = FakeStore()
    _p, caller, _g, handle = make_handle(store)
    written = await _remember(handle, caller)
    # Simulated restart: fresh policy/subject/handle, same store.
    _p2, caller2, _g2, handle2 = make_handle(store, subject_id="app-after-restart")
    resolved = await status(handle2, caller2, receipt=written.receipt)
    assert resolved.status == "ok" and resolved.receipt == written.receipt
    retry = await _remember(handle2, caller2)
    assert (retry.receipt, retry.ref) == (written.receipt, written.ref)
    assert store.insert_count == 1


async def test_remember_store_failure_is_unconfirmed_not_rejected() -> None:
    store = FakeStore()
    _p, caller, _g, handle = make_handle(store)
    store.fail = True
    assert (await _remember(handle, caller)).to_dict() == {"status": "unconfirmed"}


@pytest.mark.parametrize("kw", [
    {"key": " "}, {"source": ""}, {"origin": ""}, {"text": "  "},
    {"at": "not-a-date"}, {"at": "2026-12-16T12:00:00"},  # no timezone
])
async def test_remember_validation_rejects_before_storage(kw) -> None:
    store = FakeStore()
    _p, caller, _g, handle = make_handle(store)
    args = {"key": "k1", "source": "turn-1", "origin": "user",
            "text": "Use PostgreSQL.", "at": AT}
    args.update(kw)
    with pytest.raises(InvalidRequest):
        await remember(handle, caller, **args)
    assert store.insert_count == 0


# ------------------------------------------------------------------ status/get

async def test_status_shape_and_foreign_indistinguishable_from_missing() -> None:
    store = FakeStore()
    policy, caller, _g, handle = make_handle(store)
    written = await _remember(handle, caller)
    ok = await status(handle, caller, receipt=written.receipt)
    body = ok.to_dict()
    assert body["status"] == "ok" and body["operation"] == "remember"
    assert body["custody"] == "durable" and body["persistence"] == "committed"
    assert body["audit"]["capture"] == "unconfirmed"  # no audit sink yet
    assert "text" not in body and "Use PostgreSQL" not in str(body)

    _p, foreign_caller, _g, foreign = make_handle(
        store, owner="owner-b", policy=policy, subject_id="app-two")
    foreign_status = await status(foreign, foreign_caller, receipt=written.receipt)
    missing_status = await status(handle, caller, receipt="rcpt_doesnotexist")
    assert foreign_status.to_dict() == missing_status.to_dict() == {"status": "not_found"}

    foreign_get = await get(foreign, foreign_caller, ref=written.ref)
    missing_get = await get(handle, caller, ref="ref_doesnotexist")
    assert foreign_get.to_dict() == missing_get.to_dict() == {"status": "not_found"}


async def test_get_returns_provenance_and_basis_by_origin() -> None:
    store = FakeStore()
    _p, caller, _g, handle = make_handle(store)
    user_write = await _remember(handle, caller)
    item = (await get(handle, caller, ref=user_write.ref)).item
    assert (item.text, item.source, item.validity, item.basis) == (
        "Use PostgreSQL.", "turn-1", "active", "explicit")
    assert item.reasons == ("lexical",)

    assistant_write = await _remember(
        handle, caller, key="k2", text="Maybe use SQLite.", origin="assistant")
    item2 = (await get(handle, caller, ref=assistant_write.ref)).item
    assert item2.basis == "unknown"  # model speech stays unconfirmed


async def test_status_and_get_store_failure_is_unavailable() -> None:
    store = FakeStore()
    _p, caller, _g, handle = make_handle(store)
    written = await _remember(handle, caller)
    store.fail = True
    assert (await status(handle, caller, receipt=written.receipt)).to_dict() == {
        "status": "error", "code": "unavailable"}
    assert (await get(handle, caller, ref=written.ref)).to_dict() == {
        "status": "error", "code": "unavailable"}


# ------------------------------------------------------------------ recall

async def _seed_recall(store):
    _p, caller, _g, handle = make_handle(store)
    await _remember(handle, caller, key="a", text="PostgreSQL database storage engine")
    await _remember(handle, caller, key="b", text="PostgreSQL database")
    await _remember(handle, caller, key="c", text="Unrelated weather note")
    return caller, handle


async def test_recall_ranked_counts_and_provenance() -> None:
    store = FakeStore()
    caller, handle = await _seed_recall(store)
    result = await recall(handle, caller, query="PostgreSQL database storage",
                          max_items=10, max_bytes=10000)
    assert result.status == "ok"
    assert [i.text for i in result.items] == [
        "PostgreSQL database storage engine", "PostgreSQL database"]
    assert result.counts == {"requested": 10, "selected": 2,
                             "authorized": 2, "delivered": 2}
    assert result.truncated is False and result.truncated_by == "none"
    assert result.policy.startswith("policy-rev-")
    assert all(i.source == "turn-1" and i.reasons for i in result.items)


async def test_recall_max_items_and_max_bytes_whole_item_prefix() -> None:
    store = FakeStore()
    caller, handle = await _seed_recall(store)
    by_items = await recall(handle, caller, query="PostgreSQL database",
                            max_items=1, max_bytes=10000)
    assert by_items.counts["delivered"] == 1
    assert by_items.truncated is True and by_items.truncated_by == "max_items"

    # First item (35 bytes) fits in 40; second (19) does not. Prefix stops:
    # no skipping ahead to a smaller later item.
    by_bytes = await recall(handle, caller, query="PostgreSQL database storage",
                            max_items=10, max_bytes=40)
    assert [i.text for i in by_bytes.items] == ["PostgreSQL database storage engine"]
    assert by_bytes.truncated_by == "max_bytes"
    assert by_bytes.counts["selected"] == 2 and by_bytes.counts["delivered"] == 1


async def test_recall_budget_exhausted_empty_and_unavailable_are_distinct() -> None:
    store = FakeStore()
    caller, handle = await _seed_recall(store)
    budget = await recall(handle, caller, query="PostgreSQL",
                          max_items=2, max_bytes=1)
    assert budget.status == "budget_exhausted"
    assert budget.counts["delivered"] == 0 and budget.counts["selected"] >= 1
    assert budget.truncated is True and budget.truncated_by == "max_bytes"
    assert "items" not in budget.to_dict()

    empty = await recall(handle, caller, query="volcano",
                         max_items=2, max_bytes=256)
    assert empty.status == "empty"
    assert empty.counts == {"requested": 2, "selected": 0,
                            "authorized": 0, "delivered": 0}
    assert empty.truncated is False

    store.fail = True
    down = await recall(handle, caller, query="PostgreSQL",
                        max_items=2, max_bytes=256)
    assert down.to_dict() == {"status": "error", "code": "unavailable"}


async def test_recall_counts_utf8_bytes_and_never_counts_foreign() -> None:
    store = FakeStore()
    _p, caller, _g, handle = make_handle(store)
    await _remember(handle, caller, key="u", text="caf\u00e9 database")  # 14 utf-8 bytes
    store.foreign_search_row = {
        "ref": "ref_foreign", "content": "database secret", "score": 99.0,
        "metadata": {"castellan": {"owner": "owner-b", "scope": "notes",
                                   "ref": "ref_foreign", "source": "x",
                                   "origin": "user"}},
    }
    result = await recall(handle, caller, query="database",
                          max_items=10, max_bytes=13)
    # Foreign row excluded from counts/ranking; the only candidate needs 14
    # bytes, so a 13-byte budget is exhausted (not empty).
    assert result.status == "budget_exhausted"
    assert result.counts["selected"] == 1 and result.counts["authorized"] == 1
    fits = await recall(handle, caller, query="database",
                        max_items=10, max_bytes=14)
    assert fits.status == "ok" and fits.counts["delivered"] == 1


async def test_recall_validation() -> None:
    store = FakeStore()
    _p, caller, _g, handle = make_handle(store)
    for kw in ({"query": " "}, {"max_items": 0}, {"max_bytes": 0},
               {"max_items": True}, {"max_bytes": -1}):
        args = {"query": "x", "max_items": 1, "max_bytes": 10}
        args.update(kw)
        with pytest.raises(InvalidRequest):
            await recall(handle, caller, **args)


# ------------------------------------------------------------------- flush

async def test_flush_reports_zero_pending_but_unsettled_without_capture() -> None:
    store = FakeStore()
    _p, caller, _g, handle = make_handle(store)
    await _remember(handle, caller)
    result = await flush(handle, caller, timeout_ms=500)
    body = result.to_dict()
    # Synchronous direct commits: nothing pending. But no audit capture
    # exists, so the contract forbids claiming "settled".
    assert body["status"] == "unsettled"
    boundary = body["boundary"]
    assert boundary["writes_pending"] == 0 and boundary["outbox_pending"] == 0
    assert boundary["decisions_pending"] == 0 and boundary["writes_failed"] == 0
    assert boundary["timed_out"] is False
    assert boundary["audit"]["capture"] == "unconfirmed"
    assert boundary["watermark"]
    # Handle stays open and usable after flush.
    assert (await recall(handle, caller, query="PostgreSQL",
                         max_items=1, max_bytes=100)).status == "ok"
    with pytest.raises(InvalidRequest):
        await flush(handle, caller, timeout_ms=0)


# ---------------------------------------------------------------- authority

async def test_two_clients_are_isolated() -> None:
    store = FakeStore()
    policy, caller_a, _g, handle_a = make_handle(store)
    _p, caller_b, _g, handle_b = make_handle(
        store, owner="owner-b", policy=policy, subject_id="app-two")
    written = await _remember(handle_a, caller_a)
    assert (await get(handle_b, caller_b, ref=written.ref)).status == "not_found"
    seen_by_b = await recall(handle_b, caller_b, query="PostgreSQL",
                             max_items=10, max_bytes=10000)
    assert seen_by_b.status == "empty"
    assert seen_by_b.counts["selected"] == 0  # foreign rows never counted


async def test_missing_operation_grant_is_denied() -> None:
    store = FakeStore()
    _p, caller, _g, handle = make_handle(store, actions=["open"])
    with pytest.raises(AccessDenied):
        await _remember(handle, caller)
    assert store.insert_count == 0


async def test_copied_handle_and_forged_caller_are_denied() -> None:
    store = FakeStore()
    policy, caller, _g, handle = make_handle(store)
    await _remember(handle, caller)
    # Another subject, even one granted the same owner/scope, cannot present
    # a copied handle bound to the first subject.
    other = policy.issue_subject("app-two")
    policy.grant(other, owner="owner-a", scope="notes", actions=ALL_ACTIONS)
    with pytest.raises(AccessDenied):
        await recall(handle, other, query="PostgreSQL", max_items=1, max_bytes=100)
    # A subject with no grant at all (forged-owner style attempt).
    stranger = policy.issue_subject("stranger")
    with pytest.raises(AccessDenied):
        await get(handle, stranger, ref=ref_for("owner-a", "notes", "k1"))


async def test_revocation_denies_next_call_and_closed_handle_denies() -> None:
    store = FakeStore()
    policy, caller, grant_id, handle = make_handle(store)
    await _remember(handle, caller)
    assert policy.revoke(grant_id) is True
    with pytest.raises(AccessRevoked):
        await recall(handle, caller, query="PostgreSQL", max_items=1, max_bytes=100)
    with pytest.raises(AccessRevoked):
        await _remember(handle, caller, key="k2", text="more")

    _p, caller2, _g, handle2 = make_handle(FakeStore(), subject_id="app-two")
    handle2._invalidate()
    with pytest.raises(HandleClosed):
        await flush(handle2, caller2, timeout_ms=100)


# ----------------------------------------------------------------- packing

def _spans(n=12):
    return [
        {"id": str(i), "src": "conversation",
         "content": f"span {i} " + ("PostgreSQL storage detail " * 30),
         "score": 1.0 - i * 0.05, "speaker": "user" if i % 3 else "assistant",
         "session_id": f"s{i}"}
        for i in range(n)
    ]


def test_pack_injection_defaults_are_8_by_400_and_byte_identical() -> None:
    from hermes_librarian.provider_helpers import format_span_injection

    assert (DEFAULT_FULL_SPAN_CAP, DEFAULT_SPAN_CHARS) == (8, 400)
    spans = _spans()
    assert pack_injection(spans).encode() == format_span_injection(
        spans, full_span_cap=8, span_chars=400).encode()
    assert pack_injection([]) == format_span_injection(
        [], full_span_cap=8, span_chars=400) == ""


def test_pack_injection_custom_arguments_byte_identical() -> None:
    from hermes_librarian.provider_helpers import format_span_injection

    spans = _spans()
    kwargs = dict(token_budget=500, full_span_cap=3, span_chars=200,
                  pointer_cap=5, pointer_token_budget=100,
                  match_query="PostgreSQL")
    assert pack_injection(spans, **kwargs).encode() == format_span_injection(
        spans, **kwargs).encode()


# ----------------------------------------------------------------- prefetch

def test_prefetch_settings_bound_at_open_with_legacy_defaults() -> None:
    from castellan._prefetch import _PrefetchSettings

    _p, _c, _g, handle = make_handle(FakeStore())
    assert handle._prefetch_settings == _PrefetchSettings()
    assert handle._prefetch_settings.tiered_injection is True
    assert handle._embedder is None  # lazy: open loads no model

    custom = _PrefetchSettings(lexical_arm=True, vector_k=4)
    _p, _c, _g, bound = make_handle(FakeStore(), prefetch_settings=custom)
    assert bound._prefetch_settings is custom
    with pytest.raises(ConfigError):
        make_handle(FakeStore(), prefetch_settings={"lexical_arm": True})


def test_embed_config_fields_validated() -> None:
    cfg = CastellanConfig(password=SecretStr("pw"), embed_cache_dir="/tmp/models")
    assert cfg.embed_url == "" and cfg.embed_cache_dir == "/tmp/models"
    with pytest.raises(ConfigError):
        CastellanConfig(password=SecretStr("pw"), embed_cache_dir=123)
    with pytest.raises(ConfigError):
        CastellanConfig(password=SecretStr("pw"), embed_key="plain")


async def test_prefetch_missing_grant_denied_and_unconfigured_is_error() -> None:
    store = FakeStore()
    _p, caller, _g, handle = make_handle(
        store, actions=["open", "remember", "status", "recall", "get", "flush"])
    with pytest.raises(AccessDenied):
        await prefetch(handle, caller, query="coffee")

    # Granted but no embedder configured on the handle: typed error,
    # never empty-as-absence.
    _p, caller, _g, handle = make_handle(store)
    result = await prefetch(handle, caller, query="coffee")
    assert result.status == "error" and result.code == "unavailable"
    assert result.rendered_evidence == ""
    with pytest.raises(InvalidRequest):
        await prefetch(handle, caller, query="  ")


def test_evidence_result_shape() -> None:
    result = EvidenceResult(
        status="ok", rendered_evidence="block", route="count",
        selected_refs=("conv_1",), recall_count=1, recall_src=("conv_1",))
    assert result.to_dict() == {
        "status": "ok",
        "rendered_evidence": "block",
        "diagnostics": {
            "route": "count", "adaptive": None,
            "selected_refs": ["conv_1"], "recall_count": 1,
            "recall_src": ["conv_1"],
        },
    }


class _StubEmbedder:
    """Test double for the external model only; real ONNX path is integration."""

    def __init__(self, vector):
        self._vector = vector

    async def embed_text(self, text, *, as_query=False):
        return self._vector


async def test_remember_embedding_status_indexed_vs_available() -> None:
    store = FakeStore()
    _p, caller, _g, handle = make_handle(store)
    handle._embedder = _StubEmbedder([0.1] * 768)
    written = await _remember(handle, caller)
    assert written.status == "durable"
    assert store.rows[("owner-a", "notes", "k1")]["has_embedding"] is True
    assert store.rows[("owner-a", "notes", "k1")]["metadata"]["castellan"]["embedded"]
    resolved = await status(handle, caller, receipt=written.receipt)
    assert resolved.retrieval == "indexed"
    assert resolved.to_dict()["retrieval"] == "indexed"


async def test_remember_embed_failure_commits_unindexed_honestly() -> None:
    store = FakeStore()
    _p, caller, _g, handle = make_handle(store)
    handle._embedder = _StubEmbedder(None)  # model failure
    written = await _remember(handle, caller)
    assert written.status == "durable"  # custody is not search readiness
    assert store.rows[("owner-a", "notes", "k1")]["has_embedding"] is False
    resolved = await status(handle, caller, receipt=written.receipt)
    assert resolved.retrieval == "available"
