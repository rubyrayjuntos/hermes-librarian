"""Castellan Core: embedded, provisional Python lifecycle (HM-00C).

Scope: open and close against a pre-migrated store with explicit configuration and
embedded authority. No memory operations are implemented here, and no conformance to the
seven-operation contract is claimed.

See docs/specs/memory-core/v0.1/embedded-lifecycle.md.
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
from .schema import REQUIRED_MIGRATION_VERSIONS

__all__ = [
    "AccessContext",
    "AccessDenied",
    "AccessRevoked",
    "AuthorityPolicy",
    "CastellanConfig",
    "CastellanError",
    "CastellanHandle",
    "ConfigError",
    "HandleClosed",
    "InvalidRequest",
    "REQUIRED_MIGRATION_VERSIONS",
    "SUPPORTED_VERSIONS",
    "SchemaNotReady",
    "SecretStr",
    "StorageUnavailable",
    "Subject",
    "UnsupportedVersion",
    "open_castellan",
]
