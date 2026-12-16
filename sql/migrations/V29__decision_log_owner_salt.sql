-- V29__decision_log_owner_salt.sql — per-owner salts for decision_log owner pseudonyms.
--
-- Additive only: one new table. Spec docs/specs/STEWARDSHIP_METRICS.md §8, §11 rule 4.
-- decision_log.owner/scope_id hold HMAC-SHA256(install key, tenant, salt, owner) when
-- key_version is set. The install key lives outside the database. Rows here are keyed
-- by lookup_id = HMAC(install key, tenant, owner), so this table never holds a raw owner.
--
-- Deleting an owner's rows here is crypto-shredding: their decision_log rows stay (and
-- still verify) but can no longer be linked to the owner. That is the only reason rows
-- are deleted, so this table is deliberately NOT append-only.
--
-- Rollback: DROP TABLE decision_log_owner_salt;
-- DELETE FROM migration_history WHERE version = 'V29'. Idempotent: safe to re-run.

SET search_path = public;

CREATE TABLE IF NOT EXISTS decision_log_owner_salt (
    tenant_id TEXT NOT NULL CHECK (tenant_id <> ''),
    lookup_id TEXT NOT NULL CHECK (lookup_id <> ''),
    key_version INTEGER NOT NULL CHECK (key_version >= 1),
    salt TEXT NOT NULL CHECK (length(salt) >= 32),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, lookup_id, key_version)
);
