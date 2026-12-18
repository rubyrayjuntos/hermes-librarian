"""Required migration set for Castellan Core.

This is stricter than the Hermes consumer list (CONSUMER_HEAD_VERSIONS), which is left unchanged.
Parity with sql/migrations is enforced by tests/property/test_castellan_schema_parity.py.
"""
from __future__ import annotations

from typing import Iterable

from hermes_librarian.schema_guard import missing_versions

REQUIRED_MIGRATION_VERSIONS: tuple[str, ...] = (
    "V1", "V2", "V3",
    "V6", "V7", "V8", "V9", "V10", "V11", "V12", "V13", "V14", "V15", "V16",
    "V17", "V18", "V19", "V20", "V21", "V22", "V23", "V24", "V25", "V26", "V27",
    "V28", "V29", "V30",
)


def missing_required(applied: Iterable[str]) -> list[str]:
    """Required versions absent from migration_history. Extra applied versions are not an error."""
    return missing_versions(applied, REQUIRED_MIGRATION_VERSIONS)
