-- V30__decision_log_audit_index.sql — partial index for the boot checks on audit rows.
--
-- Additive only: one index, no table change. Spec docs/specs/STEWARDSHIP_METRICS.md §7 step 4
-- (before default-on, OC-PROD-3). The boot check reads every marker, every gap row and the
-- highest acknowledgement on each process start. Without this index those reads scan the
-- whole decision_log (measured on 2M rows: ~0.9 s per start; with the index: ~1 ms).
--
-- Build lock: a plain CREATE INDEX blocks writes to decision_log while it builds (a SHARE
-- lock). Measured at 2M rows: 0.37 s. On a large table, pre-build it outside the migration
-- with CREATE INDEX CONCURRENTLY (not runnable inside a migration transaction); this
-- statement then skips because of IF NOT EXISTS.
--
-- Rollback: DROP INDEX IF EXISTS idx_decision_log_audit_tenant_id;
-- DELETE FROM migration_history WHERE version = 'V30'. Idempotent: safe to re-run.

SET search_path = public;

CREATE INDEX IF NOT EXISTS idx_decision_log_audit_tenant_id
    ON decision_log (tenant_id, id) WHERE action = 'audit';
