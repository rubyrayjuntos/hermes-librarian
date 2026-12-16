"""V27 content_tsv (Sprint 5, spec 2026-12-03 §4): static checks, no database."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MIG = ROOT / "sql" / "migrations"


def _versions():
    out = []
    for p in MIG.glob("V*__*.sql"):
        m = re.match(r"V(\d+)__", p.name)
        if m:
            out.append(int(m.group(1)))
    return sorted(out)


def _v27() -> str:
    files = list(MIG.glob("V27__*.sql"))
    assert len(files) == 1, files
    return files[0].read_text()


def test_v27_is_the_next_core_migration():
    # V28 (v1.9 decision_log) follows; V27 stays directly after V26.
    versions = _versions()
    assert versions[versions.index(27) - 1] == 26
    assert versions[versions.index(27) + 1:][:1] == [28]  # later versions may follow


def test_v27_is_an_expression_gin_index_on_the_english_tsvector():
    sql = _v27()
    body = "\n".join(line for line in sql.splitlines() if not line.strip().startswith("--"))
    assert re.search(r"CREATE INDEX IF NOT EXISTS idx_conversations_content_tsv", body)
    assert re.search(r"USING gin\s*\(\s*to_tsvector\('english'::regconfig, coalesce\(content, ''\)\)\s*\)", body)


def test_v27_does_not_rewrite_conversations():
    body = "\n".join(line for line in _v27().splitlines() if not line.strip().startswith("--")).lower()
    assert "alter table" not in body
    assert "add column" not in body
    assert "drop " not in body


def test_store_query_uses_the_indexed_expression():
    from hermes_librarian.lexical import TSV_EXPR

    assert TSV_EXPR == "to_tsvector('english'::regconfig, coalesce(c.content, ''))"
    store_src = (ROOT / "src" / "hermes_librarian" / "store.py").read_text()
    assert "TSV_EXPR" in store_src
    # Same expression as the index (modulo the table alias), so the planner can use it.
    assert TSV_EXPR.replace("c.content", "content") in _v27()
