"""Castellan operations: v0.1 remember/status/recall/get/flush (D2, #313)
plus the HM-00B semantic ``prefetch`` operation (#324).

``open``/``close`` live in :mod:`castellan.lifecycle`; this module implements the
other five operations of the v0.1 contract
(docs/specs/memory-core/v0.1/README.md) as async functions taking an opaque
handle plus the caller's :class:`~castellan.authority.Subject`.

Authority: every call re-authorizes. The bound context is re-checked first
(copied handle presented by another subject -> ``AccessDenied``; revoked grant
-> ``AccessRevoked``; closed handle -> ``HandleClosed``), then the policy must
hold a current grant for the specific operation on the handle's owner/scope.
Hosts must therefore grant each operation name (``remember``, ``status``,
``recall``, ``get``, ``flush``, ``prefetch``) in addition to ``open``; an
``open``-only grant
opens a handle but cannot use it. Owner/scope always come from the handle,
never from caller arguments, so a forged owner cannot be expressed.

Results are dataclasses whose ``to_dict()`` matches the closed exchange schema
(exchange.schema.json) field-for-field. Domain outcomes are returned, not
raised: ``durable`` / ``rejected(key_conflict)`` / ``unconfirmed`` for remember,
``not_found`` for status/get, ``ok`` / ``empty`` / ``budget_exhausted`` /
``error(unavailable)`` for recall. Authority, closed-handle and validation
failures raise (``AccessDenied``/``AccessRevoked``/``HandleClosed``/
``InvalidRequest``), matching the lifecycle module's style.

Storage: writes are direct commits to ``memory_entries`` (hence ``durable``,
never ``accepted`` -- there is no queue). The submitted text is stored verbatim
as ``content``; provenance (owner/scope/key/source/origin/at, receipt, ref,
payload hash) rides in ``metadata['castellan']``. Receipt and ref are
deterministic derivations of (owner, scope, key), so a retry with the same
payload converges on the same receipt/ref and a changed payload under a bound
key is ``key_conflict``. Deterministic receipts are guessable from the key;
they disclose nothing by themselves because status/get/recall all require a
currently authorized handle for the same owner/scope, and foreign and
nonexistent receipts/refs return the identical ``not_found``.

Honest limits (no migration was added for D2):
- No receipt table and no unique index on the castellan key. In-process
  remembers are serialized with a lock, so concurrent retries in one process
  converge; concurrent writers in *different* processes can still race, and
  metadata lookups are unindexed scans filtered by agent_identity.
- The existing ``(agent_identity, target, md5(content))`` dedup means the same
  text under a second key in the same scope cannot bind a second receipt on
  the real store; that case returns ``unconfirmed`` rather than claiming
  custody it cannot prove. A receipt table / key unique index is the fix.
- Embedding on the remember path is synchronous when an embedder is
  configured on the handle (config embed_url/embed_cache_dir); on embed
  failure or when unconfigured the row still commits with ``embedding``
  NULL and status reports retrieval ``available`` (lexical) rather than
  ``indexed``. Recall here remains lexical over castellan entries only;
  semantic retrieval is the separate ``prefetch`` operation over the
  extracted core assembly (CAP-032), with owner from the handle and
  cold-session (empty) recent topics/turns until session lifecycle binds.
- No audit sink exists yet, so status reports audit capture ``unconfirmed``
  and flush reports ``unsettled`` with zero pending work: per the contract,
  missing capture is unsettled even when every write committed. Flush never
  claims ``settled`` until decision capture is confirmed.
- Extraction is not run; status reports it ``unknown``.

Store seam: operations talk to a small async protocol (``castellan_find`` /
``castellan_insert`` / ``castellan_get`` / ``castellan_find_receipt`` /
``castellan_search``) when the handle's store provides it, which is how tests
fake storage. The core-owned storage context does not provide those methods,
just as the former legacy Store did not; the real path remains parameterized
SQL against ``memory_entries`` through ``store.pool``.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol

from ._ingest import build_memory_item, build_turn_items
from ._prefetch import prefetch_core
from .authority import Subject
from .errors import AccessDenied, HandleClosed, InvalidRequest
from .lifecycle import CastellanHandle, _EmbedderUnavailable

OPERATIONS: tuple[str, ...] = (
    "remember", "status", "recall", "get", "flush", "prefetch",
    "record_turn", "mutate_memory", "inspect_audit",
    "delete_spans", "compact_concepts", "health", "verify",
    "search_memory", "get_memory", "expand_paths", "inspect_graph",
    "install_module", "set_module_enabled")

# Recall fetches a bounded candidate window beyond max_items so truncation and
# counts are honest without scanning unboundedly. `selected` is therefore the
# count within this window, a lower bound on all eligible matches.
_RECALL_FETCH_CAP = 200

_TOKEN_RE = re.compile(r"[a-z0-9]+")


# --------------------------------------------------------------------------
# Result types (to_dict() == exchange.schema.json shapes)
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class RememberResult:
    status: str  # durable | rejected | unconfirmed
    receipt: str | None = None
    ref: str | None = None
    reason: str | None = None  # key_conflict

    def to_dict(self) -> dict[str, Any]:
        if self.status == "durable":
            return {"status": "durable", "receipt": self.receipt, "ref": self.ref}
        if self.status == "rejected":
            return {"status": "rejected", "reason": self.reason}
        return {"status": "unconfirmed"}


@dataclass(frozen=True)
class StatusResult:
    status: str  # ok | not_found | error
    receipt: str | None = None
    code: str | None = None  # unavailable
    # indexed = embedding present (vector-visible); available = lexical only.
    retrieval: str = "available"
    audit_capture: str = "unconfirmed"

    def to_dict(self) -> dict[str, Any]:
        if self.status == "ok":
            return {
                "status": "ok",
                "receipt": self.receipt,
                "operation": "remember",
                "custody": "durable",
                # Direct commit: a resolvable receipt means the row committed.
                "persistence": "committed",
                # indexed only when an embedding actually committed;
                # otherwise lexical recall can find it (available).
                "retrieval": self.retrieval,
                "extraction": "unknown",
                "audit": {
                    "capture": self.audit_capture,
                    "chain_integrity": "unknown",
                    "coverage": "unknown",
                },
            }
        if self.status == "error":
            return {"status": "error", "code": self.code}
        return {"status": "not_found"}


@dataclass(frozen=True)
class EvidenceItem:
    ref: str
    text: str
    source: str
    validity: str = "active"
    basis: str = "unknown"  # explicit | derived | unknown
    reasons: tuple[str, ...] = ("lexical",)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ref": self.ref,
            "text": self.text,
            "source": self.source,
            "validity": self.validity,
            "basis": self.basis,
            "reasons": list(self.reasons),
        }


@dataclass(frozen=True)
class RecallResult:
    status: str  # ok | empty | budget_exhausted | error
    policy: str | None = None
    items: tuple[EvidenceItem, ...] = ()
    counts: dict[str, int] = field(default_factory=dict)
    truncated: bool = False
    truncated_by: str = "none"
    code: str | None = None  # unavailable

    def to_dict(self) -> dict[str, Any]:
        if self.status == "error":
            return {"status": "error", "code": self.code}
        out: dict[str, Any] = {
            "status": self.status,
            "policy": self.policy,
            "counts": dict(self.counts),
            "truncated": self.truncated,
            "truncated_by": self.truncated_by,
        }
        if self.status == "ok":
            out["items"] = [item.to_dict() for item in self.items]
        return out


@dataclass(frozen=True)
class GetResult:
    status: str  # ok | not_found | error
    item: EvidenceItem | None = None
    code: str | None = None  # unavailable

    def to_dict(self) -> dict[str, Any]:
        if self.status == "ok":
            assert self.item is not None
            return {"status": "ok", "item": self.item.to_dict()}
        if self.status == "error":
            return {"status": "error", "code": self.code}
        return {"status": "not_found"}


@dataclass(frozen=True)
class FlushResult:
    status: str  # unsettled (see module docstring: no audit capture yet)
    watermark: str
    writes_pending: int = 0
    outbox_pending: int = 0
    decisions_pending: int = 0
    writes_failed: int = 0
    timed_out: bool = False
    reason: str = "capture off"
    audit_capture: str = "unconfirmed"

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "boundary": {
                "watermark": self.watermark,
                "writes_pending": self.writes_pending,
                "outbox_pending": self.outbox_pending,
                "decisions_pending": self.decisions_pending,
                "writes_failed": self.writes_failed,
                "timed_out": self.timed_out,
                "audit": {
                    "capture": self.audit_capture,
                    "chain_integrity": "unknown",
                    "coverage": "unknown",
                },
            },
        }


@dataclass(frozen=True)
class EvidenceResult:
    """HM-00B prefetch outcome: exact rendered evidence plus diagnostics.

    ``status`` is ``ok``/``empty``/``timeout``/``error``; ``rendered_evidence``
    is the core-rendered block byte-for-byte (empty on timeout/error --
    legacy empty-string projection is adapter translation, #353, not core).
    Diagnostics are the safe subset of the core PrefetchResult: route,
    adaptive payload, outcome, delivered selected refs, recall count/src.
    Structured evidence items are deferred to D4 parity work; selected_refs
    are delivered span refs, not proof of item projection.
    """

    status: str  # ok | empty | timeout | error
    rendered_evidence: str = ""
    route: str | None = None
    adaptive: dict | None = None
    selected_refs: tuple = ()
    recall_count: int = 0
    recall_src: tuple[str, ...] = ()
    code: str | None = None  # unavailable

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "status": self.status,
            "rendered_evidence": self.rendered_evidence,
            "diagnostics": {
                "route": self.route,
                "adaptive": self.adaptive,
                "selected_refs": list(self.selected_refs),
                "recall_count": self.recall_count,
                "recall_src": list(self.recall_src),
            },
        }
        if self.code is not None:
            out["code"] = self.code
        return out


@dataclass(frozen=True)
class RecordTurnResult:
    """Durable-admission outcome (not drain commit).

    ``status`` is ``admitted``/``unconfirmed``/``refused``/``filtered``;
    ``op_ids`` are the admitted items' idempotency ids in role order.
    """

    status: str
    op_ids: tuple[str, ...] = ()
    filtered_roles: tuple[str, ...] = ()
    reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "status": self.status,
            "op_ids": list(self.op_ids),
            "filtered_roles": list(self.filtered_roles),
        }
        if self.reason is not None:
            out["reason"] = self.reason
        return out


@dataclass(frozen=True)
class MutateMemoryResult:
    status: str  # admitted | unconfirmed | refused
    op_id: str | None = None
    reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"status": self.status}
        if self.op_id is not None:
            out["op_id"] = self.op_id
        if self.reason is not None:
            out["reason"] = self.reason
        return out


# --------------------------------------------------------------------------
# Store protocol (fake seam) -- rows are dicts:
#   {"ref": str, "content": str, "metadata": {"castellan": {...}}, "score": float?}
# --------------------------------------------------------------------------

class CastellanStore(Protocol):
    async def castellan_find(self, owner: str, scope: str, key: str) -> dict | None: ...
    async def castellan_insert(self, owner: str, scope: str, content: str,
                               metadata: dict,
                               embedding: str | None = None) -> dict | None: ...
    async def castellan_get(self, owner: str, scope: str, ref: str) -> dict | None: ...
    async def castellan_find_receipt(self, owner: str, scope: str,
                                     receipt: str) -> dict | None: ...
    async def castellan_search(self, owner: str, scope: str, query: str,
                               k: int) -> list[dict]: ...


# --------------------------------------------------------------------------
# Validation / derivation helpers
# --------------------------------------------------------------------------

def _nonblank(name: str, value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        raise InvalidRequest(f"{name} must be a nonblank string")
    return value


def _positive_int(name: str, value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise InvalidRequest(f"{name} must be a positive integer")
    return value


def _validate_at(value: object) -> str:
    text = _nonblank("at", value)
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        raise InvalidRequest("at must be an ISO 8601 date-time") from None
    if parsed.tzinfo is None:
        raise InvalidRequest("at must carry a UTC or offset timezone")
    return text


def _derive(kind: str, owner: str, scope: str, key: str) -> str:
    digest = hashlib.sha256("\0".join((kind, owner, scope, key)).encode("utf-8"))
    return f"{kind}_{digest.hexdigest()[:32]}"


def receipt_for(owner: str, scope: str, key: str) -> str:
    """Deterministic receipt binding (owner, scope, key). See module limits."""
    return _derive("rcpt", owner, scope, key)


def ref_for(owner: str, scope: str, key: str) -> str:
    """Deterministic memory reference binding (owner, scope, key)."""
    return _derive("ref", owner, scope, key)


def _payload_hash(source: str, origin: str, text: str, at: str) -> str:
    canonical = json.dumps(
        {"source": source, "origin": origin, "text": text, "at": at},
        ensure_ascii=False, sort_keys=True, separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _castellan_meta(row: dict | None) -> dict:
    if not row:
        return {}
    metadata = row.get("metadata") or {}
    if isinstance(metadata, str):
        try:
            metadata = json.loads(metadata)
        except ValueError:
            return {}
    meta = metadata.get("castellan") if isinstance(metadata, dict) else None
    return meta if isinstance(meta, dict) else {}


def _row_is_ours(row: dict | None, owner: str, scope: str) -> bool:
    meta = _castellan_meta(row)
    return meta.get("owner") == owner and meta.get("scope") == scope


def _item_from_row(row: dict) -> EvidenceItem:
    meta = _castellan_meta(row)
    origin = str(meta.get("origin") or "")
    return EvidenceItem(
        ref=str(meta.get("ref") or row.get("ref") or ""),
        text=str(row.get("content") or ""),
        source=str(meta.get("source") or "unknown"),
        validity="active",
        # Assistant/model speech stays unconfirmed (unknown basis) until an
        # explicit uptake/promotion policy exists; only human origin is explicit.
        basis="explicit" if origin in ("user", "human") else "unknown",
        reasons=("lexical",),
    )


# --------------------------------------------------------------------------
# Authorization
# --------------------------------------------------------------------------

def _authorize(handle: CastellanHandle, caller: Subject, operation: str) -> int:
    """Re-check current authority for this call. Returns the policy revision."""
    if not isinstance(handle, CastellanHandle) or not handle.is_open:
        raise HandleClosed("handle is closed")
    # Bound-context check first: copied handle / wrong subject / revoked grant.
    revision = handle._policy.reauthorize(handle._context, caller)
    # Then a current grant for this specific operation on owner/scope.
    handle._policy.authorize(
        caller, owner=handle.owner, scope=handle.scope, action=operation,
        principal=handle.principal,
    )
    if handle._store is None:
        raise HandleClosed("handle is closed")
    return revision


# --------------------------------------------------------------------------
# Store access: protocol if provided, else SQL via the real Store's pool
# --------------------------------------------------------------------------

def _has_protocol(store: Any) -> bool:
    return all(
        callable(getattr(store, name, None))
        for name in ("castellan_find", "castellan_insert", "castellan_get",
                     "castellan_find_receipt", "castellan_search")
    )


_TARGET_PREFIX = "castellan:"


_META_FIELDS = {"key": "key", "receipt": "receipt", "ref": "ref"}


async def _sql_find(store: Any, owner: str, scope: str, meta_key: str,
                    meta_value: str) -> dict | None:
    field = _META_FIELDS[meta_key]  # whitelist; never caller-controlled SQL
    async with store.pool.acquire() as conn:
        row = await conn.fetchrow(
            f"""
            SELECT id::text AS id, content, metadata,
                   (embedding IS NOT NULL) AS has_embedding
              FROM memory_entries
             WHERE agent_identity = $1
               AND metadata->'castellan'->>'scope' = $2
               AND metadata->'castellan'->>'{field}' = $3
             ORDER BY id ASC
             LIMIT 1
            """,
            owner, scope, meta_value,
        )
    return dict(row) if row is not None else None


async def _find(store: Any, owner: str, scope: str, key: str) -> dict | None:
    if _has_protocol(store):
        return await store.castellan_find(owner, scope, key)
    return await _sql_find(store, owner, scope, "key", key)


async def _find_receipt(store: Any, owner: str, scope: str, receipt: str) -> dict | None:
    if _has_protocol(store):
        return await store.castellan_find_receipt(owner, scope, receipt)
    return await _sql_find(store, owner, scope, "receipt", receipt)


async def _get_row(store: Any, owner: str, scope: str, ref: str) -> dict | None:
    if _has_protocol(store):
        return await store.castellan_get(owner, scope, ref)
    return await _sql_find(store, owner, scope, "ref", ref)


async def _insert(store: Any, owner: str, scope: str, content: str,
                  metadata: dict, embedding: str | None = None) -> dict | None:
    """Insert one memory_entries row. None means the dedup constraint refused
    it (same text already present under this agent/target) and no row was
    written by this call. ``embedding`` is a pgvector literal or None."""
    if _has_protocol(store):
        return await store.castellan_insert(
            owner, scope, content, metadata, embedding=embedding)
    async with store.pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            INSERT INTO memory_entries
                (agent_identity, target, content, embedding, metadata,
                 embed_model, embed_dim)
            VALUES ($1, $2, $3, $4::vector, $5::jsonb, $6, $7)
            ON CONFLICT (agent_identity, target, md5(content)) DO NOTHING
            RETURNING id::text AS id, content, metadata
            """,
            owner,
            f"{_TARGET_PREFIX}{scope}",
            content,
            embedding,
            json.dumps(metadata),
            getattr(store, "embed_model", None),
            getattr(store, "embed_dim", None),
        )
    return dict(row) if row is not None else None


async def _embed_for_remember(handle: CastellanHandle, text: str) -> str | None:
    """Synchronous embedding for remember; None on any failure.

    Custody is not search readiness: embed failure (including no embedder
    configured) still commits the row unindexed, and status says so.
    """
    try:
        embedder = handle._get_embedder()
        vector = await embedder.embed_text(text, as_query=False)
    except Exception:
        return None
    if not vector:
        return None
    from .embedding import vec_to_literal

    return vec_to_literal(vector)


async def _search(store: Any, owner: str, scope: str, query: str, k: int) -> list[dict]:
    if _has_protocol(store):
        return await store.castellan_search(owner, scope, query, k)
    tokens = sorted(set(_TOKEN_RE.findall(query.lower())))
    if not tokens:
        return []
    # Tokens are [a-z0-9]+ by construction, safe to join into a tsquery.
    tsquery = " | ".join(tokens)
    async with store.pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT id::text AS id, content, metadata,
                   ts_rank_cd(to_tsvector('simple', content),
                              to_tsquery('simple', $3)) AS score
              FROM memory_entries
             WHERE agent_identity = $1
               AND metadata->'castellan'->>'scope' = $2
               AND to_tsvector('simple', content) @@ to_tsquery('simple', $3)
             ORDER BY score DESC, id ASC
             LIMIT $4
            """,
            owner, scope, tsquery, k,
        )
    return [dict(r) for r in rows]


# Serialize remembers within this process so concurrent identical retries
# converge on one row despite the missing key unique index. Keyed by loop so
# test runners that create fresh loops never reuse a lock bound to a dead loop.
_remember_locks: dict[int, asyncio.Lock] = {}


def _remember_lock() -> asyncio.Lock:
    loop = asyncio.get_running_loop()
    lock = _remember_locks.get(id(loop))
    if lock is None:
        lock = asyncio.Lock()
        _remember_locks[id(loop)] = lock
    return lock


# --------------------------------------------------------------------------
# Operations
# --------------------------------------------------------------------------

async def remember(
    handle: CastellanHandle,
    caller: Subject,
    *,
    key: str,
    source: str,
    origin: str,
    text: str,
    at: str,
) -> RememberResult:
    """Durably commit one memory under a scoped retry key.

    Same key + same payload (source/origin/text/at) converges on the original
    receipt/ref; same key + changed payload is ``rejected``/``key_conflict``
    and writes nothing. A storage failure is ``unconfirmed`` (the write may
    have succeeded; retry with the identical key and payload).
    """
    _authorize(handle, caller, "remember")
    key = _nonblank("key", key)
    source = _nonblank("source", source)
    origin = _nonblank("origin", origin)
    text = _nonblank("text", text)
    at = _validate_at(at)
    owner, scope = handle.owner, handle.scope
    receipt = receipt_for(owner, scope, key)
    ref = ref_for(owner, scope, key)
    payload_hash = _payload_hash(source, origin, text, at)
    store = handle._store

    async with _remember_lock():
        # Re-authorize inside the lock: revocation while queued must deny.
        _authorize(handle, caller, "remember")
        try:
            existing = await _find(store, owner, scope, key)
            if existing is not None and _row_is_ours(existing, owner, scope):
                if _castellan_meta(existing).get("payload_hash") == payload_hash:
                    return RememberResult(status="durable", receipt=receipt, ref=ref)
                return RememberResult(status="rejected", reason="key_conflict")
            embedding = await _embed_for_remember(handle, text)
            metadata = {
                "castellan": {
                    "version": "0.1",
                    "owner": owner,
                    "scope": scope,
                    "key": key,
                    "source": source,
                    "origin": origin,
                    "at": at,
                    "receipt": receipt,
                    "ref": ref,
                    "payload_hash": payload_hash,
                    "embedded": embedding is not None,
                }
            }
            inserted = await _insert(
                store, owner, scope, text, metadata, embedding=embedding)
            if inserted is None:
                # Dedup refused the insert. If the bound row is now visible
                # (concurrent identical retry), converge; otherwise identical
                # text is bound to another key and this key has no custody.
                existing = await _find(store, owner, scope, key)
                if (
                    existing is not None
                    and _row_is_ours(existing, owner, scope)
                    and _castellan_meta(existing).get("payload_hash") == payload_hash
                ):
                    return RememberResult(status="durable", receipt=receipt, ref=ref)
                return RememberResult(status="unconfirmed")
        except (AccessDenied, HandleClosed, InvalidRequest):
            raise
        except Exception:
            return RememberResult(status="unconfirmed")
    handle._decide("retain_admit", meta={"type": "memory",
                                         "memory_action": "add"})
    return RememberResult(status="durable", receipt=receipt, ref=ref)


async def status(
    handle: CastellanHandle, caller: Subject, *, receipt: str
) -> StatusResult:
    """Resolve a receipt under a currently authorized handle, without content.

    Foreign, expired and nonexistent receipts are the identical ``not_found``;
    an unavailable store is ``error``/``unavailable``, never evidence of absence.
    """
    _authorize(handle, caller, "status")
    receipt = _nonblank("receipt", receipt)
    try:
        row = await _find_receipt(handle._store, handle.owner, handle.scope, receipt)
    except Exception:
        return StatusResult(status="error", code="unavailable")
    if row is None or not _row_is_ours(row, handle.owner, handle.scope):
        return StatusResult(status="not_found")
    indexed = bool(row.get("has_embedding")) or bool(
        _castellan_meta(row).get("embedded"))
    return StatusResult(
        status="ok", receipt=receipt,
        retrieval="indexed" if indexed else "available",
        audit_capture=("recorded" if handle._decision_sink is not None
                       else "unconfirmed"))


async def recall(
    handle: CastellanHandle,
    caller: Subject,
    *,
    query: str,
    max_items: int,
    max_bytes: int,
) -> RecallResult:
    """Ranked lexical evidence with provenance and honest counts.

    Whole-item prefix within both limits; UTF-8 text bytes only (metadata
    excluded). ``budget_exhausted`` when candidates exist but the first cannot
    fit ``max_bytes``; ``empty`` only when a completed search found nothing;
    a failed search is ``error``/``unavailable``. Foreign rows are never
    counted. Ties break by stable ref.
    """
    revision = _authorize(handle, caller, "recall")
    query = _nonblank("query", query)
    max_items = _positive_int("max_items", max_items)
    max_bytes = _positive_int("max_bytes", max_bytes)
    policy = f"policy-rev-{revision}"
    fetch_k = min(_RECALL_FETCH_CAP, max(max_items + 1, max_items * 4))
    try:
        rows = await _search(handle._store, handle.owner, handle.scope, query, fetch_k)
    except Exception:
        return RecallResult(status="error", code="unavailable")

    candidates = [r for r in rows if _row_is_ours(r, handle.owner, handle.scope)]
    candidates.sort(
        key=lambda r: (
            -float(r.get("score") or 0.0),
            str(_castellan_meta(r).get("ref") or r.get("ref") or ""),
        )
    )
    counts = {
        "requested": max_items,
        "selected": len(candidates),
        "authorized": len(candidates),
        "delivered": 0,
    }
    if not candidates:
        return RecallResult(
            status="empty", policy=policy, counts=counts,
            truncated=False, truncated_by="none",
        )

    items: list[EvidenceItem] = []
    used_bytes = 0
    truncated_by = "none"
    for row in candidates:
        if len(items) >= max_items:
            truncated_by = "max_items"
            break
        item = _item_from_row(row)
        size = len(item.text.encode("utf-8"))
        if used_bytes + size > max_bytes:
            truncated_by = "max_bytes"
            break
        items.append(item)
        used_bytes += size
    counts["delivered"] = len(items)
    truncated = truncated_by != "none"
    if not items:
        return RecallResult(
            status="budget_exhausted", policy=policy, counts=counts,
            truncated=True, truncated_by="max_bytes",
        )
    return RecallResult(
        status="ok", policy=policy, items=tuple(items), counts=counts,
        truncated=truncated, truncated_by=truncated_by,
    )


async def get(handle: CastellanHandle, caller: Subject, *, ref: str) -> GetResult:
    """Fetch one item by ref. Missing, foreign and removed refs share the
    identical ``not_found``; a failed lookup is ``error``/``unavailable``."""
    _authorize(handle, caller, "get")
    ref = _nonblank("ref", ref)
    try:
        row = await _get_row(handle._store, handle.owner, handle.scope, ref)
    except Exception:
        return GetResult(status="error", code="unavailable")
    if row is None or not _row_is_ours(row, handle.owner, handle.scope):
        return GetResult(status="not_found")
    return GetResult(status="ok", item=_item_from_row(row))


async def flush(
    handle: CastellanHandle, caller: Subject, *, timeout_ms: int
) -> FlushResult:
    """Report the submission boundary; the handle stays open.

    When decision capture is enabled, delegates to the sink barrier:
    ``settled`` only when the capture chain up to the watermark is
    contiguous with no gaps. Gaps, a tripped breaker, unknown history
    or timeout are ``unsettled`` with reason and watermark. Capture
    off is ``unsettled`` ("capture off"), never fake-settled. Settled
    means capture is confirmed; it does not claim extraction or drain
    completeness.
    """
    revision = _authorize(handle, caller, "flush")
    _positive_int("timeout_ms", timeout_ms)
    engine = handle._write_engine
    pending = engine.pending if engine is not None else 0
    failed = (engine.ledger.counts()["writes_failed"]
              if engine is not None else 0)
    sink = handle._decision_sink
    if sink is None:
        return FlushResult(
            status="unsettled", watermark=f"rev-{revision}",
            writes_pending=pending, writes_failed=failed,
            reason="capture off", audit_capture="unconfirmed")
    barrier = await sink.barrier(timeout_s=timeout_ms / 1000.0)
    settled = barrier.get("state") == "settled"
    return FlushResult(
        status="settled" if settled else "unsettled",
        watermark=str(barrier.get("watermark", f"rev-{revision}")),
        writes_pending=pending, writes_failed=failed,
        timed_out=barrier.get("reason") == "timeout",
        reason=str(barrier.get("reason") or ""),
        audit_capture="recorded" if settled else "unconfirmed")


@dataclass(frozen=True)
class AuditResult:
    """Stewardship metrics over the owner's decision chain (CAP-047).

    Missing data stays n/a in the metrics envelope; denominators are
    preserved exactly as legacy compute defines them."""

    status: str  # ok | error
    metrics: dict | None = None
    chain_rows: int = 0
    code: str | None = None


async def inspect_audit(
    handle: CastellanHandle, caller: Subject
) -> AuditResult:
    """Fetch the owner's decision chain and compute stewardship metrics."""
    _authorize(handle, caller, "inspect_audit")
    from ._decision_log import fetch_chain, owner_scope_id
    from ._metrics import compute
    sink = handle._decision_sink
    try:
        if sink is not None:
            conn = await sink._connection()
            pseudonymizer = getattr(sink, "pseudonymizer", None)
            if pseudonymizer is not None:
                # Rows are stored under the keyed pseudonym, not the raw
                # owner (fetch_chain takes the stored form, as legacy).
                stored = await owner_scope_id(
                    conn, pseudonymizer, handle.owner)
                rows = [] if stored is None else await fetch_chain(
                    conn, stored)
            else:
                rows = await fetch_chain(conn, handle.owner)
        else:
            async with handle._store.pool.acquire() as conn:
                rows = await fetch_chain(conn, handle.owner)
    except Exception:
        return AuditResult(status="error", code="unavailable")
    return AuditResult(status="ok", metrics=compute(rows),
                       chain_rows=len(rows))


def _schedule_shadow(handle: CastellanHandle, query: str, result: Any) -> None:
    """Shadow recording bind (CAP-038): sampled, busy-guarded, secret
    host-supplied (>=32 bytes enforced); never changes prefetch output."""
    settings = handle._stewardship_settings
    secret = handle._shadow_secret
    if not settings.shadow_enabled or settings.shadow_sample_rate <= 0:
        return
    if not secret or len(secret) < 32 or handle._shadow_busy:
        return
    import random
    if random.random() >= settings.shadow_sample_rate:
        return
    from ._shadow import query_key, record_shadow, schedule_shadow

    async def _record() -> None:
        handle._shadow_busy = True
        try:
            # Legacy comparison: hybrid retrieval over the vector seeds,
            # recorded against the vector ids. Embedding re-runs in the
            # background task (sampled, off the prompt path).
            from ._retrieve_hybrid import retrieve_hybrid
            from .embedding import vec_to_literal
            embedder = handle._get_embedder()
            vec = await embedder.embed_text(query)
            seeds = [{"id": i, "src": "conversation"}
                     for i in (result.shadow_ids or [])]
            hybrid = await retrieve_hybrid(
                handle._store, handle.owner, query,
                vec_to_literal(vec), seeds)
            async with handle._store.pool.acquire() as conn:
                await record_shadow(
                    conn, handle.owner, query_key(secret, query),
                    list(result.shadow_ids or []),
                    list(hybrid.get("ids") or []),
                    {**dict(result.shadow_latency_ms or {}),
                     **dict(hybrid.get("latency_ms") or {})})
        finally:
            handle._shadow_busy = False
    schedule_shadow(_record)


@dataclass(frozen=True)
class IndexDocumentsResult:
    """Document-indexing outcome counts (PR 4b, CAP-025)."""

    indexed: int
    skipped: int
    drifted: int
    deleted: int
    chunks: int
    entities: int
    edges: int
    bridges: int
    embed_failures: int
    errors: int


async def index_documents(
    handle: CastellanHandle,
    caller: Subject,
    *,
    codebase: Any,
    embedder: Any,
    state_file: Any = None,
    state_base_dir: Any = None,
) -> IndexDocumentsResult:
    """Index a codebase tree under the handle owner's identity (CAP-025).

    Owner always comes from the handle; the legacy shared corpus identity
    (``"librarian"``) is preserved by opening the handle with that owner —
    the adapter's job, never a caller argument here. ``embedder`` is
    explicit until PR 2's lazy shared-embedder handle plumbing lands
    (rebase point: default to the handle embedder then). State-file
    location is a parameter so the adapter can pass the legacy state
    directory. Requires an ``index_documents`` grant.
    """
    from pathlib import Path

    from ._ingest_docs import DocumentIngestor

    _authorize(handle, caller, "index_documents")
    if embedder is None or not callable(getattr(embedder, "embed_text", None)):
        raise InvalidRequest("embedder with embed_text is required")
    root = Path(codebase).expanduser()
    if not root.is_dir():
        raise InvalidRequest("codebase is not a directory")
    ingestor = DocumentIngestor(
        handle._store,
        embedder,
        owner=handle.owner,
        state_file=Path(state_file).expanduser() if state_file else None,
        state_base_dir=Path(state_base_dir).expanduser() if state_base_dir else None,
    )
    stats = await ingestor.run(root)
    return IndexDocumentsResult(
        indexed=stats.indexed, skipped=stats.skipped, drifted=stats.drifted,
        deleted=stats.deleted, chunks=stats.chunks, entities=stats.entities,
        edges=stats.edges, bridges=stats.bridges,
        embed_failures=stats.embed_failures, errors=stats.errors,
    )


async def prefetch(
    handle: CastellanHandle, caller: Subject, *, query: str
) -> EvidenceResult:
    """Semantic prefetch: exact rendered evidence for one scalar query.

    Delegates to the extracted core assembly (CAP-032) with the settings
    bound at open, the handle's owner, and cold-session (empty) recent
    topics/turns -- session state binds with ingestion lifecycle later;
    empty recents are legacy cold-session behavior. Lexical ``recall``
    remains the v0.1 compatibility lane and is unchanged. A timeout is
    ``timeout`` with empty evidence; an embedder/store failure is
    ``error``/``unavailable``, never evidence of absence. Authority and
    validation failures raise, as with the other operations.
    """
    _authorize(handle, caller, "prefetch")
    query = _nonblank("query", query)
    try:
        embedder = handle._get_embedder()
    except _EmbedderUnavailable:
        return EvidenceResult(status="error", code="unavailable")
    try:
        result = await prefetch_core(
            handle._store,
            embedder,
            handle.owner,
            query,
            handle._prefetch_settings,
            recent_topics=(),
            recent_turns=(),
            prefetch_timeouts=handle._prefetch_timeouts,
        )
    except (AccessDenied, HandleClosed, InvalidRequest):
        raise
    except Exception:
        return EvidenceResult(status="error", code="unavailable")
    handle._prefetch_timeouts = result.prefetch_timeouts
    handle._decide("recall_expose", meta={
        "tool": "prefetch", "chars": len(result.block or ""),
        "outcome": result.outcome if result.outcome in (
            "ok", "empty", "timeout", "error") else "",
        "spans": result.recall_count,
        "src": list(result.recall_src or [])})
    _schedule_shadow(handle, query, result)
    status = result.outcome if result.outcome in (
        "ok", "empty", "timeout", "error") else (
        "ok" if result.block else "empty")
    return EvidenceResult(
        status=status,
        rendered_evidence=result.block,
        route=result.last_route,
        adaptive=result.last_adaptive,
        selected_refs=tuple(result.selected_refs),
        recall_count=result.recall_count,
        recall_src=tuple(result.recall_src),
        code="unavailable" if status == "error" else None,
    )



# ---------------------------------------------------------------------------
# PR 6: tool semantics, graph expansion (ordinary grants, owner from handle)
# ---------------------------------------------------------------------------

async def search_memory(
    handle: CastellanHandle, caller: Subject, *, query: str, k: int = 10
) -> Any:
    """Semantic memory search (legacy ``memory_search`` tool semantics).

    Requires a current ``search_memory`` grant. Same embed+vector_search
    call prefetch uses; owner from the handle. ``k`` is clamped to the
    core cap (10); hosts may narrow further at their registration layer
    (#353), never widen. An unconfigured embedder is ``error`` /
    ``unavailable``, never evidence of absence.
    """
    _authorize(handle, caller, "search_memory")
    query = _nonblank("query", query)
    if isinstance(k, bool) or not isinstance(k, int) or k <= 0:
        raise InvalidRequest("k must be a positive integer")
    from ._tools import memory_search_core

    try:
        embedder = handle._get_embedder()
    except _EmbedderUnavailable:
        return EvidenceResult(status="error", code="unavailable")
    result = await memory_search_core(
        handle._store, embedder, handle.owner, query, k,
        handle._prefetch_settings)
    handle._decide("recall_expose", meta={
        "tool": "search_memory", "chars": len(result.rendered or ""),
        "src": list(result.recall_src)})
    return result


async def get_memory(
    handle: CastellanHandle, caller: Subject, *, ids: Any, offset: int = 0
) -> Any:
    """Fetch full bodies by source-qualified refs (legacy ``memory_get``).

    Requires a current ``get_memory`` grant. Ids are source-qualified
    (bare number = conversation, ``mem:<n>``, ``doc:<id>``); each is
    fetched owner-scoped from its own table, so foreign or made-up ids
    return ``not found`` in the payload, never another owner's row. At
    most the core cap of ids (10) is honored per call.
    """
    _authorize(handle, caller, "get_memory")
    if isinstance(ids, (str, bytes)) or not hasattr(ids, "__iter__"):
        raise InvalidRequest("ids must be an iterable of source-qualified refs")
    ids = list(ids)
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        raise InvalidRequest("offset must be a nonnegative integer")
    from ._tools import memory_get_core

    result = await memory_get_core(
        handle._store, handle.owner, ids, offset, handle._prefetch_settings)
    handle._decide("recall_expose", meta={
        "tool": "get_memory", "chars": len(result.rendered or ""),
        "src": list(result.recall_src)})
    return result


async def expand_paths_op(
    handle: CastellanHandle, caller: Subject, *, seeds: Any, query: str
) -> Any:
    """Graph expansion for vector-search seeds (standalone operation).

    Requires a current ``expand_paths`` grant. Owner from the handle;
    paths are provenance-trimmed to the handle owner (shared noun/edge
    graph: foreign provenance never reaches the caller). This does NOT
    change prefetch: the legacy prefetch graph-path block stays dead
    (``paths=[]``) exactly as in legacy.
    """
    _authorize(handle, caller, "expand_paths")
    query = _nonblank("query", query)
    if not isinstance(seeds, (list, tuple)):
        raise InvalidRequest("seeds must be a list of seed dicts")
    from ._expand import expand_paths
    from .embedding import vec_to_literal  # noqa: F401  (parity with prefetch path)

    try:
        embedder = handle._get_embedder()
    except _EmbedderUnavailable:
        return EvidenceResult(status="error", code="unavailable")
    vec = await embedder.embed_text(query, as_query=True)
    seed_dicts = [dict(s) for s in seeds if isinstance(s, dict)]
    # Seeds from vector_search carry rendered refs; expansion passports
    # key on conversation ids, so normalize ``id`` from ``ref`` when the
    # caller passed search results straight through.
    for s in seed_dicts:
        if "id" not in s and s.get("ref"):
            s["id"] = s["ref"]
        if "similarity" not in s and s.get("score") is not None:
            s["similarity"] = s["score"]
    result = await expand_paths(
        handle._store, handle.owner, seed_dicts, vec)
    return result


# ---------------------------------------------------------------------------
# PR 6: graph inspection (trusted-inspector grant) + module maintenance
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class InspectGraphResult:
    kind: str
    data: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "data": self.data}


async def inspect_graph(
    handle: CastellanHandle, caller: Subject, *, kind: str, **params: Any
) -> InspectGraphResult:
    """Graph inspection data queries (trusted inspector, NOT a memory op).

    Requires a current ``inspect_graph`` grant, separate from every
    memory-operation grant: catalog/ghost/chunk/search/hop/node/audit and
    explorer/module snapshots expose cross-owner operator data and must
    never be reachable by ordinary memory callers. HTTP transport, pane
    presentation and the Runtime loop stay host-side (#353); this binds
    only the data queries, over the handle's store, with the handle's
    embedder when configured. ``kind`` selects the query:
    graph_3d(label, limit), ghost(k, threshold, limit), chunks(file_path,
    limit), search(q, k, hops, owner), noun_hop(noun_id), node(vid),
    audit(vid), explorer_owners, explorer_snapshot(owner, limit),
    modules.
    """
    _authorize(handle, caller, "inspect_graph")
    from ._graph_data import GraphInspector
    from ._modules import acount_module_rows, modules_snapshot

    try:
        embedder = handle._get_embedder()
    except _EmbedderUnavailable:
        embedder = None
    store = handle._store
    inspector = GraphInspector(
        store, embedder,
        embed_model=str(getattr(handle._config, "embed_model", "nomic-embed-text")),
        embed_dim=int(getattr(handle._config, "embed_dim", 768) or 768))
    if kind == "graph_3d":
        data = await inspector.graph_3d_data(params.get("label"), int(params.get("limit", 250)))
    elif kind == "ghost":
        data = await inspector.ghost_data(
            int(params.get("k", 5)), float(params.get("threshold", 0.70)),
            int(params.get("limit", 200)))
    elif kind == "chunks":
        data = await inspector.chunks_data(
            str(params.get("file_path", "")), int(params.get("limit", 200)))
    elif kind == "search":
        data = await inspector.search_data(
            str(params.get("q", "")), int(params.get("k", 8)),
            int(params.get("hops", 2)), params.get("owner"))
    elif kind == "noun_hop":
        data = await inspector.noun_hop_data(int(params.get("noun_id", 0)))
    elif kind == "node":
        data = await inspector.node_data(int(params.get("vid", 0)))
    elif kind == "audit":
        data = await inspector.audit_data(int(params.get("vid", 0)))
    elif kind == "explorer_owners":
        data = {"owners": await store.explorer_owners()}
    elif kind == "explorer_snapshot":
        data = await store.explorer_snapshot(
            str(params.get("owner", "")), limit=int(params.get("limit", 2000)))
    elif kind == "modules":
        async def _count(module: Any) -> Any:
            async with store.pool.acquire() as conn:
                return await acount_module_rows(conn, module)
        import asyncio as _asyncio

        def _row_counter(module: Any) -> Any:
            try:
                loop = _asyncio.get_running_loop()
            except RuntimeError:
                return _asyncio.run(_count(module))
            return None  # async context: counts resolved by modules_data below
        data = modules_snapshot(row_counter=None)
        data["note"] = "row counts resolve via inspect_graph modules on the async path"
        counts: dict[str, Any] = {}
        for mod in data.get("modules") or []:
            counts[mod.get("name")] = mod.get("row_count")
        data["row_counts"] = counts
    else:
        raise InvalidRequest(f"unknown inspect_graph kind: {kind!r}")
    return InspectGraphResult(kind=kind, data=data)


async def install_module_op(
    handle: CastellanHandle, caller: Subject, *, manifest_path: str, repo_root: str
) -> dict[str, Any]:
    """Install a module migration (trusted maintenance).

    Requires a current ``install_module`` grant. Delegates to the core
    doctor over a synchronous psycopg connection derived from the
    handle's config; the legacy eval-target guard applies verbatim
    (production-named databases and production ports are refused).
    """
    _authorize(handle, caller, "install_module")
    from pathlib import Path as _Path

    from ._modules import ManifestError, install_module

    import psycopg

    cfg = handle._config
    try:
        with psycopg.connect(
            host=cfg.host, port=int(cfg.port), user=cfg.user,
            password=getattr(cfg.password, "reveal")(),
            dbname=cfg.database,
        ) as conn:
            install_module(_Path(manifest_path), conn, repo_root=_Path(repo_root))
    except ManifestError as exc:
        raise InvalidRequest("; ".join(exc.errors)) from exc
    return {"installed": True, "manifest_path": manifest_path}


async def set_module_enabled_op(
    handle: CastellanHandle, caller: Subject, *, manifest_path: str, enabled: bool
) -> dict[str, Any]:
    """Flip a module's ``enabled`` flag (trusted maintenance).

    Requires a current ``set_module_enabled`` grant. Rewrites only the
    manifest flag; no database is touched (legacy-identical).
    """
    _authorize(handle, caller, "set_module_enabled")
    if not isinstance(enabled, bool):
        raise InvalidRequest("enabled must be a bool")
    from pathlib import Path as _Path

    from ._modules import ManifestError, set_module_enabled

    try:
        set_module_enabled(_Path(manifest_path), enabled)
    except ManifestError as exc:
        raise InvalidRequest("; ".join(exc.errors)) from exc
    return {"manifest_path": manifest_path, "enabled": enabled}

async def record_turn(
    handle: CastellanHandle,
    caller: Subject,
    *,
    session_id: str,
    user_content: str = "",
    assistant_content: str = "",
    messages: Any = None,
    captured_at: str | None = None,
    admitted: bool = True,
) -> RecordTurnResult:
    """Record one turn pair through the core ingestion engine (PR 3).

    Returns at durable admission (outbox recorded + queued), not drain
    commit -- legacy custody semantics. Owner comes from the handle;
    ``session_id`` is a caller-supplied label, not authority.
    ``admitted`` is the host-passed primary-context gate. Noise/blank
    roles are filtered pre-enqueue; a fully filtered turn is
    ``filtered``, never admitted.
    """
    _authorize(handle, caller, "record_turn")
    if not isinstance(session_id, str) or not session_id.strip():
        raise InvalidRequest("session_id must be a nonblank string")
    engine = handle._get_write_engine()
    items, filtered = build_turn_items(
        handle.owner, session_id, user_content or "", assistant_content or "",
        settings=handle._ingest_settings, messages=messages,
        captured_at=captured_at)
    if not items:
        return RecordTurnResult(status="filtered",
                                filtered_roles=tuple(filtered))
    op_ids: list[str] = []
    statuses: list[str] = []
    reason = None
    for item in items:
        result = await engine.enqueue(item, admitted=admitted)
        statuses.append(result.status)
        if result.op_id:
            op_ids.append(result.op_id)
        if result.reason:
            reason = result.reason
    if "refused" in statuses:
        status = "refused"
    elif "unconfirmed" in statuses:
        status = "unconfirmed"
    else:
        status = "admitted"
    if status == "admitted":
        handle._decide("retain_admit", meta={"type": "turn"})
    elif status == "refused":
        handle._decide("retain_drop",
                       meta={"reason": "non_primary_context",
                             "type": "turn"})
    return RecordTurnResult(
        status=status, op_ids=tuple(op_ids),
        filtered_roles=tuple(filtered), reason=reason)


async def mutate_memory(
    handle: CastellanHandle,
    caller: Subject,
    *,
    action: str,
    target: str,
    content: str,
    metadata: dict | None = None,
    session_id: str = "",
    admitted: bool = True,
) -> MutateMemoryResult:
    """Mirror a built-in memory mutation through the ingestion engine.

    Same admission semantics as :func:`record_turn`; target/action
    gating and taxonomy defaults are legacy-exact. Owner from handle.
    """
    _authorize(handle, caller, "mutate_memory")
    item = build_memory_item(
        handle.owner, session_id, action, target, content or "", metadata)
    if item is None:
        return MutateMemoryResult(status="refused", reason="gated")
    engine = handle._get_write_engine()
    result = await engine.enqueue(item, admitted=admitted)
    if result.status == "admitted":
        handle._decide(
            {"add": "retain_admit", "replace": "correct",
             "remove": "delete"}.get(action, "retain_admit"),
            meta={"memory_action": action})
    return MutateMemoryResult(
        status=result.status, op_id=result.op_id or None,
        reason=result.reason or None)


# --------------------------------------------------------------------------
# Trusted-maintenance operations (PR 5 stage 3, #334): delete_spans,
# compact_concepts, health, verify. Each re-authorizes against its own
# grant name; owner always comes from the handle. Imports are lazy so this
# block stays append-only for parallel PR 5 slices.
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class DeleteSpansResult:
    deleted: int  # owned spans actually deleted; foreign ids excluded
    requested: int

    def to_dict(self) -> dict[str, Any]:
        return {"deleted": self.deleted, "requested": self.requested}


@dataclass(frozen=True)
class CompactConceptsResult:
    applied: bool
    threshold: float
    orphan_days: int
    concepts_total: int
    pairs: tuple[dict[str, Any], ...]
    orphans: tuple[int, ...]
    bridge_rows_affected: int
    merged: int = 0
    pruned: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "applied": self.applied,
            "dry_run": not self.applied,
            "threshold": self.threshold,
            "orphan_days": self.orphan_days,
            "concepts_total": self.concepts_total,
            "pairs": [dict(p) for p in self.pairs],
            "orphans": list(self.orphans),
            "bridge_rows_affected": self.bridge_rows_affected,
            "merged": self.merged,
            "pruned": self.pruned,
        }


@dataclass(frozen=True)
class HealthResult:
    total_file_backed: int
    missing_hash: int
    missing_doc_type: int
    write_ledger: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_file_backed": self.total_file_backed,
            "missing_hash": self.missing_hash,
            "missing_doc_type": self.missing_doc_type,
            "write_ledger": dict(self.write_ledger),
        }


@dataclass(frozen=True)
class VerifyResult:
    ok: bool
    checks: tuple[dict[str, Any], ...]
    notes: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "checks": [dict(c) for c in self.checks],
            "notes": list(self.notes),
        }


async def delete_spans(
    handle: CastellanHandle, caller: Subject, *, span_ids: Any
) -> DeleteSpansResult:
    """Hard-delete the handle owner's spans (trusted maintenance).

    Requires a current ``delete_spans`` grant. Owner comes from the
    handle; ids owned by anyone else (or nonexistent) are silently
    excluded and never counted, so the result cannot probe foreign spans.

    Caveats, legacy-identical: this is a hard delete with no tombstone.
    Evidence, alias and turn-entity rows cascade, uptakes and work events
    are swept, unjustified entity merges are undone and affected claim
    timelines rebuilt, all in one transaction. AGE Turn vertices are not
    touched (``purge_verify_turns``-style cleanup is separate), and
    decision-log rows referencing the spans are residual.
    """
    _authorize(handle, caller, "delete_spans")
    if isinstance(span_ids, (str, bytes)) or not hasattr(span_ids, "__iter__"):
        raise InvalidRequest("span_ids must be an iterable of positive integers")
    ids: list[int] = []
    for value in span_ids:
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise InvalidRequest("span_ids must be positive integers")
        ids.append(value)
    if not ids:
        return DeleteSpansResult(deleted=0, requested=0)
    deleted = await handle._store.delete_spans(handle.owner, ids)
    handle._decide("delete", meta={"ids": len(ids)})
    return DeleteSpansResult(deleted=int(deleted), requested=len(ids))


async def compact_concepts(
    handle: CastellanHandle,
    caller: Subject,
    *,
    apply: bool = False,
    threshold: float = 0.92,
    orphan_days: int = 7,
) -> CompactConceptsResult:
    """Preview (default) or apply AGE Concept compaction.

    Requires a current ``compact_concepts`` grant. Nothing merges or
    prunes unless ``apply=True`` is passed explicitly. Concepts are the
    global legacy ABOUT catalog (not owner-scoped, as legacy), so this is
    a trusted-maintenance grant, not a per-owner operation. Without a
    configured embedder, pair detection falls back to the legacy
    case-insensitive name-equality rule.
    """
    _authorize(handle, caller, "compact_concepts")
    if not isinstance(apply, bool):
        raise InvalidRequest("apply must be a bool")
    if isinstance(threshold, bool) or not isinstance(threshold, (int, float)) \
            or not 0.0 < float(threshold) <= 1.0:
        raise InvalidRequest("threshold must be in (0, 1]")
    if isinstance(orphan_days, bool) or not isinstance(orphan_days, int) \
            or orphan_days < 0:
        raise InvalidRequest("orphan_days must be a nonnegative integer")
    from ._compaction import compact_concepts_core

    try:
        embedder = handle._get_embedder()
    except _EmbedderUnavailable:
        embedder = None
    result = await compact_concepts_core(
        handle._store, embedder,
        threshold=float(threshold), orphan_days=orphan_days, apply=apply)
    return CompactConceptsResult(
        applied=apply,
        threshold=float(result["threshold"]),
        orphan_days=int(result["orphan_days"]),
        concepts_total=int(result["concepts_total"]),
        pairs=tuple(dict(p) for p in result["pairs"]),
        orphans=tuple(int(o) for o in result["orphans"]),
        bridge_rows_affected=int(result["bridge_rows_affected"]),
        merged=int(result.get("merged", 0)),
        pruned=int(result.get("pruned", 0)),
    )


async def health(handle: CastellanHandle, caller: Subject) -> HealthResult:
    """Librarian health counts plus the process-local write ledger.

    Requires a current ``health`` grant. Counts are the legacy
    file-backed ``memory_entries`` scope (global, as legacy); the ledger
    snapshot is process-local and zeros on restart.
    """
    _authorize(handle, caller, "health")
    from ._write_outcome import LEDGER

    counts = await handle._store.librarian_health()
    return HealthResult(
        total_file_backed=int(counts["total_file_backed"]),
        missing_hash=int(counts["missing_hash"]),
        missing_doc_type=int(counts["missing_doc_type"]),
        write_ledger=LEDGER.snapshot(),
    )


async def verify(
    handle: CastellanHandle,
    caller: Subject,
    *,
    drain_wait_s: float = 20.0,
    require_embed: bool = False,
) -> VerifyResult:
    """Run the synthetic end-to-end pipeline check (trusted maintenance).

    Requires a current ``verify`` grant. Drives a synthetic turn and
    memory mirror through this handle's ingestion engine under the
    handle's owner, checks conversations/memory_entries/prefetch layers,
    then cleans the synthetic rows up (legacy-identical cleanup, which
    also sweeps prior ``verify-c5`` sessions). Blocks up to
    ``drain_wait_s`` per polling layer.
    """
    _authorize(handle, caller, "verify")
    if isinstance(drain_wait_s, bool) or not isinstance(drain_wait_s, (int, float)) \
            or float(drain_wait_s) < 0:
        raise InvalidRequest("drain_wait_s must be nonnegative")
    if not isinstance(require_embed, bool):
        raise InvalidRequest("require_embed must be a bool")
    from ._verify import run_verify

    engine = handle._get_write_engine()
    try:
        embedder = handle._get_embedder()
    except _EmbedderUnavailable:
        embedder = None

    async def ingest_turn(user: str, assistant: str, session_id: str) -> None:
        items, _filtered = build_turn_items(
            handle.owner, session_id, user, assistant,
            settings=handle._ingest_settings)
        for item in items:
            await engine.enqueue(item)

    async def mirror_memory(target: str, content: str, marker: str) -> None:
        item = build_memory_item(
            handle.owner, "", "add", target, content, {"source": marker})
        if item is not None:
            await engine.enqueue(item)

    async def prefetch_text(query: str) -> str:
        result = await prefetch_core(
            handle._store, embedder, handle.owner, query,
            handle._prefetch_settings, recent_topics=(), recent_turns=(),
            prefetch_timeouts=handle._prefetch_timeouts)
        handle._prefetch_timeouts = result.prefetch_timeouts
        return result.block or ""

    result = await run_verify(
        handle._store,
        owner=handle.owner,
        embedder=embedder,
        embed_dim=int(getattr(embedder, "dim", 768) or 768),
        ingest_turn=ingest_turn,
        mirror_memory=mirror_memory,
        prefetch=prefetch_text if embedder is not None else None,
        drain_wait_s=float(drain_wait_s),
        require_embed=require_embed,
    )
    return VerifyResult(
        ok=result.ok,
        checks=tuple(
            {"name": name, "ok": ok, "detail": detail}
            for name, ok, detail in result.checks),
        notes=tuple(result.notes),
    )
