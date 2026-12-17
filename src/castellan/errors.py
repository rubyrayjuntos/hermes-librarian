"""Castellan Core error types.

Messages are fixed text. They never contain a credential, DSN, or raw driver message.
"""
from __future__ import annotations


class CastellanError(Exception):
    """Base class for every Castellan Core failure."""


class ConfigError(CastellanError):
    """Explicit configuration is missing or refused."""


class InvalidRequest(CastellanError):
    """A required field is missing or blank. Rejected before any storage access."""


class UnsupportedVersion(CastellanError):
    """The requested contract version is not supported by this core."""


class AccessDenied(CastellanError):
    """Authority is missing, mismatched, or not verifiable. One message for all causes."""

    def __init__(self, message: str = "access denied") -> None:
        super().__init__(message)


class AccessRevoked(AccessDenied):
    """The grant behind this handle was revoked after open."""

    def __init__(self) -> None:
        super().__init__("access revoked")


class HandleClosed(CastellanError):
    """The handle was closed or invalidated and cannot be used."""


class StorageUnavailable(CastellanError):
    """The database could not be reached or the open deadline passed."""


class SchemaNotReady(CastellanError):
    """Required migrations are absent or the schema check could not complete. Fails closed."""
