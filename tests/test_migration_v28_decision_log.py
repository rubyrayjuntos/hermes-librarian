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
    assert "UNIQUE (chain_partition_id, seq)" in body
    assert "event_id UUID NOT NULL UNIQUE" in body


def test_v28_stores_no_content_columns():
    cols = re.findall(r"^\s{4}(\w+) [A-Z]", _body(), flags=re.M)
    assert not {"content", "query", "text", "body"} & set(cols)


def test_v28_reserves_the_scope_envelope():
    """Tenant, subject, owner and scope are separate columns from the first release, so
    adding a tenant model later never changes the stored row format."""
    cols = set(re.findall(r"^\s{4}(\w+) [A-Z]", _body(), flags=re.M))
    assert {"tenant_id", "subject_id", "owner", "scope_kind", "scope_id",
            "chain_partition_id", "event_id", "key_version", "anchor_epoch"} <= cols


def test_v28_insert_matches_the_table():
    from hermes_librarian.decision_log import COLUMNS

    cols = set(re.findall(r"^\s{4}(\w+) [A-Z]", _body(), flags=re.M))
    assert set(COLUMNS) == cols - {"id", "RAISE", "FOR"}  # minus plpgsql lines


V29 = Path(__file__).resolve().parents[1] / "sql" / "migrations" / "V29__decision_log_owner_salt.sql"


def test_v29_only_creates_the_salt_table_and_holds_no_raw_owner():
    body = "\n".join(l for l in V29.read_text().splitlines() if not l.strip().startswith("--"))
    flat = re.sub(r"\s+", " ", body).upper()
    statements = [st.strip() for st in flat.split(";") if st.strip()]
    assert statements == [statements[0], statements[1]]
    assert statements[0] == "SET SEARCH_PATH = PUBLIC"
    assert statements[1].startswith("CREATE TABLE IF NOT EXISTS DECISION_LOG_OWNER_SALT")
    cols = set(re.findall(r"^\s{4}(\w+) [A-Z]", body, flags=re.M))
    assert cols - {"PRIMARY"} == {"tenant_id", "lookup_id", "key_version", "salt", "created_at"}
    assert "owner" not in cols
