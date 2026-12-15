"""V28 decision_log is additive only (feasibility report §14).

It creates one table, its index, and triggers on that table. It must not alter, drop
or write to any existing table, so a v1.8.x install still boots on a V28 database and
rollback is dropping one table.
"""
from __future__ import annotations

import re
from pathlib import Path

V28 = Path(__file__).resolve().parents[1] / "sql" / "migrations" / "V28__decision_log.sql"


def _body() -> str:
    return "\n".join(
        line for line in V28.read_text().splitlines() if not line.strip().startswith("--")
    )


def test_v28_only_creates_its_own_objects():
    body = re.sub(r"\s+", " ", _body()).upper()
    statements = [st.strip() for st in body.split(";") if st.strip()]
    for st in statements:
        assert re.match(r"(SET SEARCH_PATH|CREATE |DROP TRIGGER IF EXISTS \w+ ON DECISION_LOG$|"
                        r"\$\$ LANGUAGE PLPGSQL|END \$\$ LANGUAGE)", st), st
    for created in re.findall(r"CREATE (?:UNIQUE )?INDEX IF NOT EXISTS \w+ ON (\w+)", body):
        assert created == "DECISION_LOG"
    for trig in re.findall(r"CREATE TRIGGER \w+ BEFORE [A-Z ]+ ON (\w+)", body):
        assert trig == "DECISION_LOG"
    assert "CREATE TABLE IF NOT EXISTS DECISION_LOG" in body


def test_v28_is_idempotent_and_append_only():
    body = _body()
    assert "CREATE TABLE IF NOT EXISTS decision_log" in body
    assert "CREATE OR REPLACE FUNCTION decision_log_append_only" in body
    assert body.count("DROP TRIGGER IF EXISTS") == 2
    assert "BEFORE UPDATE OR DELETE ON decision_log" in body
    assert "BEFORE TRUNCATE ON decision_log" in body
    assert "UNIQUE (owner, seq)" in body


def test_v28_stores_no_content_columns():
    cols = re.findall(r"^\s{4}(\w+) [A-Z]", _body(), flags=re.M)
    assert not {"content", "query", "text", "body"} & set(cols)
