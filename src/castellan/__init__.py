"""Castellan: embedded memory core + seven-operation api (HM-00C, D2/#313).

Implemented: open/close lifecycle against a pre-migrated store with explicit
configuration and embedded authority, plus remember/status/recall/get/flush
as async functions taking handle + caller Subject, re-authorizing every call,
and the HM-00B semantic prefetch operation over the extracted core assembly
(settings bound at open, lazy shared embedder, exact rendered evidence).
Remember is a synchronous direct commit to memory_entries (durable receipt,
scoped retry key, key_conflict on changed payload) with synchronous embedding
when an embedder is configured; recall is lexical over castellan entries with
provenance, counts and whole-item budgets; the shared injection packer
(8 full spans x 400 chars) delegates to the extracted core tiered renderer
byte-identically.

Not claimed: full conformance to the seven-operation contract. There is no
receipt table or key unique index (cross-process retry races remain; #333
deferred to the D5 parity review), no audit/decision capture (status audit is
unconfirmed, flush is unsettled with zero pending), and no extraction. See
castellan.operations for the full list.

See docs/specs/memory-core/v0.1/README.md and embedded-lifecycle.md.
"""
from .authority import AccessContext, AuthorityPolicy, Subject
from .config import CastellanConfig, SecretStr
from .errors import (
    AccessDenied,
    AccessRevoked,
    CastellanError,
    ConfigError,
    HandleClosed,
    InvalidRequest,
    SchemaNotReady,
    StorageUnavailable,
    UnsupportedVersion,
)
from .lifecycle import SUPPORTED_VERSIONS, CastellanHandle, open_castellan
from .operations import (
    OPERATIONS,
    CastellanStore,
    EvidenceItem,
    EvidenceResult,
    FlushResult,
    GetResult,
    IndexDocumentsResult,
    MutateMemoryResult,
    RecallResult,
    RecordTurnResult,
    RememberResult,
    StatusResult,
    flush,
    get,
    index_documents,
    mutate_memory,
    prefetch,
    recall,
    receipt_for,
    record_turn,
    ref_for,
    remember,
    status,
)
from .packing import pack_injection
from .schema import REQUIRED_MIGRATION_VERSIONS

__all__ = [
    "AccessContext",
    "AccessDenied",
    "AccessRevoked",
    "AuthorityPolicy",
    "CastellanConfig",
    "CastellanError",
    "CastellanHandle",
    "CastellanStore",
    "ConfigError",
    "EvidenceItem",
    "EvidenceResult",
    "FlushResult",
    "IndexDocumentsResult",
    "GetResult",
    "HandleClosed",
    "MutateMemoryResult",
    "InvalidRequest",
    "OPERATIONS",
    "REQUIRED_MIGRATION_VERSIONS",
    "RecallResult",
    "RecordTurnResult",
    "RememberResult",
    "SUPPORTED_VERSIONS",
    "SchemaNotReady",
    "SecretStr",
    "StatusResult",
    "StorageUnavailable",
    "Subject",
    "UnsupportedVersion",
    "flush",
    "get",
    "index_documents",
    "mutate_memory",
    "open_castellan",
    "pack_injection",
    "prefetch",
    "recall",
    "record_turn",
    "receipt_for",
    "ref_for",
    "remember",
    "status",
]
