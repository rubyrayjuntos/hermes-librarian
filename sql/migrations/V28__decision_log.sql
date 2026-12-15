-- V28__decision_log.sql — append-only, hash-chained log of memory decisions (v1.9 stub).
--
-- Additive only: one new table, its indexes, and triggers on that table. No existing
-- table is altered, so a v1.8.x install still boots against a database that has V28
-- (its head check flags only missing versions). Nothing writes here unless
-- decision_log is turned on (default off); see hermes_librarian/decision_log.py.
--
-- One chain per owner: seq counts 1, 2, 3 ... and entry_hash is plain SHA-256 over the
-- row's fields plus prev_hash, so anyone holding the rows can verify the chain without a
-- key. payload_hash is reserved for a later, keyed (HMAC) hash of decision content; the
-- stub never fills it. No memory content or query text is stored here.
--
-- Rollback: DROP TABLE decision_log; DROP FUNCTION decision_log_append_only();
-- DELETE FROM migration_history WHERE version = 'V28'. Idempotent: safe to re-run.

SET search_path = public;

CREATE TABLE IF NOT EXISTS decision_log (
    id BIGSERIAL PRIMARY KEY,
    owner TEXT NOT NULL,
    seq BIGINT NOT NULL CHECK (seq >= 1),
    principal TEXT NOT NULL DEFAULT 'hermes',
    action TEXT NOT NULL CHECK (action IN (
        'retain_admit', 'retain_drop', 'recall_expose', 'recall_withhold',
        'delete', 'correct', 'audit')),
    target_ref TEXT,
    policy_id TEXT,
    payload_hash TEXT,
    meta JSONB NOT NULL DEFAULT '{}',
    created_at TIMESTAMPTZ NOT NULL,
    prev_hash TEXT,
    entry_hash TEXT NOT NULL,
    CHECK ((seq = 1) = (prev_hash IS NULL)),
    UNIQUE (owner, seq)
);

CREATE INDEX IF NOT EXISTS idx_decision_log_owner_created
    ON decision_log (owner, created_at);

-- Append-only: rows can be inserted, never changed or removed in place. DROP TABLE
-- (uninstall, rollback) still works.
CREATE OR REPLACE FUNCTION decision_log_append_only() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'decision_log is append-only (% refused)', TG_OP;
END $$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_decision_log_no_update ON decision_log;
CREATE TRIGGER trg_decision_log_no_update BEFORE UPDATE OR DELETE ON decision_log
    FOR EACH ROW EXECUTE FUNCTION decision_log_append_only();

DROP TRIGGER IF EXISTS trg_decision_log_no_truncate ON decision_log;
CREATE TRIGGER trg_decision_log_no_truncate BEFORE TRUNCATE ON decision_log
    FOR EACH STATEMENT EXECUTE FUNCTION decision_log_append_only();
