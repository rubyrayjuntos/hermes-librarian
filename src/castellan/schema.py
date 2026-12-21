"""Required migration set for Castellan Core.

This is stricter than the Hermes consumer list (CONSUMER_HEAD_VERSIONS), which is left unchanged.
The checks retain the existing schema_guard.missing_versions and Store V10
column-check semantics without loading the legacy plugin package.
Parity with sql/migrations is enforced by tests/property/test_castellan_schema_parity.py.
"""
from __future__ import annotations

from typing import Iterable

REQUIRED_MIGRATION_VERSIONS: tuple[str, ...] = (
    "V1", "V2", "V3",
    "V6", "V7", "V8", "V9", "V10", "V11", "V12", "V13", "V14", "V15", "V16",
    "V17", "V18", "V19", "V20", "V21", "V22", "V23", "V24", "V25", "V26", "V27",
    "V28", "V29", "V30",
)


def missing_required(applied: Iterable[str]) -> list[str]:
    """Required versions absent from migration_history. Extra applied versions are not an error."""
    have = set(applied)
    return [v for v in REQUIRED_MIGRATION_VERSIONS if v not in have]


async def require_embed_version_columns(pool) -> None:
    """Fail loudly if V10 `embed_model`/`embed_dim` columns are missing.

    INSERT lists those columns; a pre-V10 schema would otherwise raise
    UndefinedColumn inside the drain, which used to be logged at debug
    and look like a successful write.
    """
    async with pool.acquire() as conn:
        n = await conn.fetchval(
            """
            SELECT count(*) FROM information_schema.columns
             WHERE table_schema = 'public'
               AND table_name = 'conversations'
               AND column_name IN ('embed_model', 'embed_dim')
            """
        )
    if int(n or 0) != 2:
        raise RuntimeError(
            "conversations is missing embed_model/embed_dim; "
            "apply sql/migrations/V10__embed_model_version.sql before writing"
        )
