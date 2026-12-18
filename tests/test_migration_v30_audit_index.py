"""V30 is additive: one partial index on decision_log for audit rows, nothing else.

Shape checks on the SQL file (no DDL that drops, alters or rewrites), plus the index
predicate matches the boot queries exactly, so the planner can use it.
"""
from __future__ import annotations

import re
from pathlib import Path

from hermes_librarian.decision_log import _GAP_COUNT_SQL, _LAST_GAP_ID_SQL, _MARKERS_SQL

V30 = Path(__file__).resolve().parents[1] / "sql" / "migrations" / "V30__decision_log_audit_index.sql"


def _body() -> str:
    return "\n".join(l for l in V30.read_text().splitlines() if not l.strip().startswith("--"))


def test_v30_is_one_index_and_nothing_destructive():
    body = _body()
    statements = [s.strip() for s in body.split(";") if s.strip()]
    kinds = [s.split()[0].upper() for s in statements]
    assert kinds == ["SET", "CREATE"], kinds
    assert "IF NOT EXISTS" in statements[1]
    for word in ("DROP", "ALTER", "TRUNCATE", "DELETE", "UPDATE", "REINDEX", "VACUUM"):
        assert not re.search(rf"\b{word}\b", body, re.IGNORECASE), word


def test_index_predicate_matches_the_boot_queries():
    body = _body()
    assert "ON decision_log (tenant_id, id) WHERE action = 'audit'" in re.sub(r"\s+", " ", body)
    for sql in (_MARKERS_SQL, _GAP_COUNT_SQL, _LAST_GAP_ID_SQL):
        flat = re.sub(r"\s+", " ", sql)
        assert "action = 'audit'" in flat and "tenant_id = $1" in flat
