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
from ._expand import PathResult
from ._tools import GetMemoryResult, SearchMemoryResult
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
from .lifecycle import SUPPORTED_VERSIONS, CastellanHandle, CloseResult, open_castellan
from .operations import (
    OPERATIONS,
    AuditResult,
    CastellanStore,
    CompactConceptsResult,
    DeleteSpansResult,
    EvidenceItem,
    EvidenceResult,
    FlushResult,
    GetResult,
    HealthResult,
    IndexDocumentsResult,
    InspectGraphResult,
    MutateMemoryResult,
    RecallResult,
    RecordTurnResult,
    RememberResult,
    StatusResult,
    VerifyResult,
    compact_concepts,
    delete_spans,
    expand_paths_op,
    flush,
    get,
    get_memory,
    health,
    index_documents,
    inspect_audit,
    inspect_graph,
    install_module_op,
    mutate_memory,
    prefetch,
    recall,
    receipt_for,
    record_turn,
    ref_for,
    remember,
    search_memory,
    set_module_enabled_op,
    status,
    verify,
)
from .packing import pack_injection
from .schema import REQUIRED_MIGRATION_VERSIONS

__all__ = [
    "inspect_audit",
    "CloseResult",
    "AuditResult",
    "AccessContext",
    "AccessDenied",
    "AccessRevoked",
    "AuthorityPolicy",
    "CastellanConfig",
    "CastellanError",
    "CastellanHandle",
    "CastellanStore",
    "CompactConceptsResult",
    "DeleteSpansResult",
    "ConfigError",
    "EvidenceItem",
    "EvidenceResult",
    "FlushResult",
    "GetResult",
    "HealthResult",
    "IndexDocumentsResult",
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
    "VerifyResult",
    "StorageUnavailable",
    "Subject",
    "UnsupportedVersion",
    "GetMemoryResult",
    "InspectGraphResult",
    "PathResult",
    "SearchMemoryResult",
    "compact_concepts",
    "delete_spans",
    "expand_paths_op",
    "flush",
    "get",
    "get_memory",
    "health",
    "index_documents",
    "inspect_graph",
    "install_module_op",
    "mutate_memory",
    "search_memory",
    "set_module_enabled_op",
    "open_castellan",
    "pack_injection",
    "prefetch",
    "recall",
    "record_turn",
    "receipt_for",
    "ref_for",
    "remember",
    "status",
    "verify",
]
