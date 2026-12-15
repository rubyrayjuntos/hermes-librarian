-- V27: content_tsv -- full-text index for the opt-in lexical arm (Sprint 5).
--
-- Spec docs/superpowers/specs/2026-12-03-temporal-lexical-retrieval-design.md §3.1/§4.
-- The spec sketches a generated tsvector column. This migration uses an
-- EXPRESSION GIN index on the same expression instead: adding a stored
-- generated column rewrites conversations (and rebuilds its HNSW index) on
-- every install, while an expression index only builds the GIN. Queries must
-- use the identical expression (hermes_librarian.lexical.TSV_EXPR) to hit it.
--
-- Read path only; nothing reads it unless lexical_arm is true (default false).
-- No table rewrite, no column, nothing dropped.

CREATE INDEX IF NOT EXISTS idx_conversations_content_tsv
    ON conversations USING gin (to_tsvector('english'::regconfig, coalesce(content, '')));
