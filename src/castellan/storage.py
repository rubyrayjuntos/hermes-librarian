"""Private core storage context and extracted vector/lexical/claim/quantity/prefetch operations (#334).

The SQL, dimension guard, dedupe, ANN, owner-scoped lexical (CAP-027),
owner-scoped claim read (CAP-028) and owner-scoped quantity aggregate
read (CAP-031 Part 2) and prefetch neighbor/window/overlay/supersession
reads (CAP-032) come from the existing Store. The quantity
latest/date_diff paths read raw turn text in memory only; nothing is
stored or logged.
Only trusted core orchestration may call these methods with resolved owner,
session and operation identity. In particular owner=None is the existing
all-owners operator view; doc_chunks is a shared domain. No public authority
or custody contract is implied by this storage layer.
The legacy provider remains unchanged as the matched comparator.
"""
from __future__ import annotations

import json
import logging
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

import asyncpg

from ._age_cypher import (
    _savepoint_name,
    cypher_statement,
    edge_merge_body,
    savepoint_name,
    vertex_merge_body,
)
from ._claim_store import (
    RULES_VERSION,
    delete_spans_on_conn,
    ensure_entity,
    lock_timeline,
    object_key_for,
    placeholder_claim,
    rebuild_keys,
    record_rule_claims_on_conn,
    reresolve,
    resolve_entity,
    span_info,
    timeline_key,
    upsert_alias,
    verb_row,
)
from ._concept_store import _ConceptStoreMixin
from ._entities import is_abstained, normalize_name, normalize_surface
from ._expand import _ExpandMixin
from ._explorer import _ExplorerMixin
from ._quantities import (
    MINUTES_PER,
    AggregateQuery,
    AggregateResult,
    candidate_tokens,
    date_diff_value,
    event_date_from_turn,
    newer_state_value,
    select_rows,
    token_variants,
)
from ._quantities import stem as _stem
from ._store_merge import _StoreMergeMixin
from ._write_outcome import note_graph_write_failed
from .embedding import vec_to_literal

logger = logging.getLogger(__name__)

RULES_EXTRACTOR = "rules"
QUANTITY_EXTRACTOR = "rules_quantity"  # quantities.py, identical value
QUANTITY_RULES_VERSION = "2"  # versions.py, identical value

def _payload(raw) -> dict:
    return dict(json.loads(raw) if isinstance(raw, str) else raw)


def _count(status: str) -> int:
    try:
        return int(str(status).split()[-1])
    except (ValueError, IndexError):
        return 0


async def job_fence_check(conn, job_id: int, fence: int) -> bool:
    """Lock the job row and confirm the caller still holds it. Use inside the publish transaction."""
    row = await conn.fetchval(
        "SELECT 1 FROM durable_job WHERE id = $1 AND fence = $2 AND status = 'leased' FOR UPDATE",
        int(job_id), int(fence))
    return row is not None


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _blank(text: Any) -> bool:
    return not isinstance(text, str) or not text.strip()


def plan_memory_removal(content: Any, metadata: Optional[Dict[str, Any]]) -> Tuple[str, str]:
    """Decide how one remove request selects notes. Returns (mode, text).

    Hermes reports a removed note as content='' with metadata old_text (the short
    search text) and previous_content (the full removed note). Rules:
    - previous_content present and not blank: ("exact", previous_content);
    - otherwise old_text present and not blank: ("unique", old_text);
    - otherwise non-blank content: ("substring", content), the documented rule for
      callers that pass the note text as content;
    - anything blank: ("none", ""), which never deletes.
    A present but blank previous_content or old_text never falls back to a broader rule.
    """
    meta = metadata if isinstance(metadata, dict) else {}
    if meta.get("previous_content") is not None:
        prev = meta.get("previous_content")
        if not _blank(prev):
            return "exact", str(prev)
        if meta.get("old_text") is None:
            return "none", ""
    if meta.get("old_text") is not None:
        old = meta.get("old_text")
        return ("none", "") if _blank(old) else ("unique", str(old))
    if _blank(content):
        return "none", ""
    return "substring", content


_SAFE_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def validate_graph_name(graph: str) -> str:
    """Validate a graph name for safe interpolation into cypher('...', $$...$$)."""
    if not _SAFE_IDENT.match(graph or ""):
        raise ValueError(f"invalid AGE graph name: {graph!r}")
    return graph


def clamp_hnsw_ef_search(ef: int) -> int:
    """HNSW `ef_search` is silent when too low; keep it in a logged, bounded range."""
    return max(10, min(int(ef), 400))


def embedding_dim_of(vec_literal: Optional[str]) -> Optional[int]:
    """Count floats in a pgvector text literal. None if missing/unparseable."""
    if not vec_literal:
        return None
    text = str(vec_literal).strip()
    if text.startswith("[") and text.endswith("]"):
        text = text[1:-1]
    if not text:
        return 0
    parts = [p for p in text.split(",") if p.strip()]
    try:
        [float(p) for p in parts]
    except ValueError:
        return None
    return len(parts)


def assert_embedding_compatible(vec_literal: Optional[str], embed_dim: int) -> None:
    dim = embedding_dim_of(vec_literal)
    if dim is not None and dim != int(embed_dim):
        raise ValueError(f"embedding dim {dim} != {embed_dim}")


def hnsw_ef_search_sql(ef: int) -> str:
    return f"SET LOCAL hnsw.ef_search = {clamp_hnsw_ef_search(ef)}"


def _parse_pgvector(raw: Any) -> list[float]:
    if raw is None:
        return []
    if isinstance(raw, (list, tuple)):
        return [float(x) for x in raw]
    s = str(raw).strip()
    if s.startswith("[") and s.endswith("]"):
        s = s[1:-1]
    return [float(x) for x in s.split(",") if x.strip()]


JOB_MAX_ATTEMPTS = 5
CAPTURE_LEASE_S = 600.0
_BACKOFF_SQL = "(ARRAY[5, 30, 120, 600])[LEAST(attempts, 4)]"
_LIVE = "('pending', 'leased', 'retryable')"
MODEL_BATCH_SIZE = 8
MODEL_BATCH_IDLE_S = 600
MODEL_BATCH_MAX_WAIT_S = 1800


@dataclass
class RemoveOutcome:
    """Result of one remove request.

    deleted is how many rows were removed. matched is how many rows the
    request's text selected. result is one of: applied, not_found,
    ambiguous (search text matched several notes: nothing deleted), no_text
    (no usable text: nothing deleted).
    """

    deleted: int
    matched: int
    result: str = "applied"


@dataclass(frozen=True)
class ReplaceOutcome:
    """Result of a correct.

    ``updated`` is 0 or 1. ``matched`` counts every row that contained the old text.
    ``result`` is one of: ``applied`` (one row rewritten), ``rejected`` (several rows matched and
    none was an exact or sole match: nothing written, the caller must be more specific),
    ``present`` (the new content already exists in the target: nothing to do), ``inserted``
    (nothing matched: stored as a new entry).
    """

    updated: int
    matched: int
    result: str = "applied"


@dataclass(frozen=True)
class _StorageContext(_StoreMergeMixin, _ConceptStoreMixin, _ExpandMixin, _ExplorerMixin):
    pool: Any
    graph_name: str
    embed_model: str
    embed_dim: int
    hnsw_ef_search: int

    def __post_init__(self) -> None:
        object.__setattr__(self, "graph_name", validate_graph_name(self.graph_name))
        object.__setattr__(self, "embed_dim", int(self.embed_dim))
        object.__setattr__(self, "hnsw_ef_search", clamp_hnsw_ef_search(self.hnsw_ef_search))

    async def load_age(self, conn) -> None:
        await conn.execute("LOAD 'age';")
        await conn.execute("SET search_path = ag_catalog, public;")

    async def insert_turn(
        self,
        session_id: str,
        agent_identity: str,
        role: str,
        content: str,
        vec_literal: Optional[str],
        metadata: Dict[str, Any] | None = None,
        *,
        include_inserted: bool = False,
        ts: str | None = None,
    ) -> Optional[int] | tuple[int, bool]:
        """Insert a turn and return its id (RETURNING id) for graph linkage.

        Idempotent on retry: same session+role+bytes within a trailing
        10-minute window returns the existing id instead of double-inserting
        (crashed-and-retried drain, double-delivered sync_turn). A user
        repeating a sentence next week is a NEW span — the window is what
        separates a retry from a re-utterance. History is grandfathered:
        pre-existing duplicates stay as-is. Below 80 chars the lookup is
        skipped entirely: short acknowledgements are always new spans.
        """
        assert_embedding_compatible(vec_literal, self.embed_dim)
        import hashlib

        dup = None
        if len(content or "") >= 80:
            content_hash = hashlib.md5((content or "").encode("utf-8")).hexdigest()
            async with self.pool.acquire() as conn:
                dup = await conn.fetchval(
                    """
                    SELECT id FROM conversations
                     WHERE session_id = $1 AND role = $2 AND md5(content) = $3
                       AND agent_identity = $4
                       AND ts > now() - interval '10 minutes'
                     ORDER BY id DESC LIMIT 1
                    """,
                    session_id, role, content_hash, agent_identity,
                )
            if dup is not None:
                logger.info(
                    "span dedupe hit session=%s role=%s id=%s", session_id, role, dup
                )
                turn_id = int(dup)
                return (turn_id, False) if include_inserted else turn_id
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                INSERT INTO conversations
                    (session_id, agent_identity, role, content, embedding, metadata,
                     embed_model, embed_dim, ts)
                VALUES ($1, $2, $3, $4, $5::vector, $6::jsonb, $7, $8,
                        coalesce($9::text::timestamptz, now()))
                ON CONFLICT ((metadata->>'op_id')) WHERE metadata ? 'op_id' DO NOTHING
                RETURNING id
                """,
                session_id,
                agent_identity,
                role,
                content,
                vec_literal,
                json.dumps(metadata or {}),
                self.embed_model,
                self.embed_dim,
                ts,
            )
            op_id = (metadata or {}).get("op_id")
            if row is None and op_id:
                # This captured write already landed (replay, late outbox commit, or a
                # worker whose lease expired): return the stored row, never a second one.
                existing = await conn.fetchval(
                    "SELECT id FROM conversations WHERE metadata->>'op_id' = $1", str(op_id))
                if existing is None:
                    return None
                turn_id = int(existing)
                return (turn_id, False) if include_inserted else turn_id
            if not row or row["id"] is None:
                return None
            turn_id = int(row["id"])
            return (turn_id, True) if include_inserted else turn_id

    async def upsert_memory_entry(
        self,
        agent_identity: str,
        target: str,
        content: str,
        vec_literal: Optional[str],
        metadata: Dict[str, Any] | None = None,
    ) -> None:
        assert_embedding_compatible(vec_literal, self.embed_dim)
        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO memory_entries
                    (agent_identity, target, content, embedding, metadata,
                     embed_model, embed_dim)
                VALUES ($1, $2, $3, $4::vector, $5::jsonb, $6, $7)
                ON CONFLICT (agent_identity, target, md5(content)) DO NOTHING
                """,
                agent_identity,
                target,
                content,
                vec_literal,
                json.dumps(metadata or {}),
                self.embed_model,
                self.embed_dim,
            )

    async def vector_search(
        self,
        vec_literal: str,
        k: int,
        *,
        agent_identity: str | None = None,
    ) -> List[Dict[str, Any]]:
        """ANN over file memory, doc_chunks, and conversation turns.

        File-backed ``memory_entries`` (metadata.file_path set) are omitted:
        ingest already stores those first-chunk embeddings in ``doc_chunks``,
        so including both would duplicate a slot at identical cosine.

        Legacy NULL ``embed_model``/``embed_dim`` (trust_nomic_768): unstamped
        rows stay in this candidate pool. They are not filtered and not
        backfilled. Do not treat NULL as the live config default if a second
        embed model is introduced.

        Each arm ``ORDER BY embedding <=> $1 LIMIT k`` so the HNSW indexes
        (memory_entries, doc_chunks, conversations) can serve ANN; the outer
        union then reranks the bounded candidate set.
        """
        sql = """
            SELECT id, content, embedding, similarity, src, session_id, ts FROM (
              (
                SELECT id::text AS id, content, embedding::text AS embedding,
                       1 - (embedding <=> $1::vector) AS similarity,
                       'memory_entry'::text AS src,
                       NULL::text AS session_id,
                       created_at AS ts
                  FROM memory_entries
                 WHERE embedding IS NOT NULL
                   AND metadata->>'file_path' IS NULL
                   AND ($3::text IS NULL OR agent_identity = $3)
                 ORDER BY embedding <=> $1::vector
                 LIMIT $2
              )
              UNION ALL
              (
                SELECT id AS id, content, embedding::text AS embedding,
                       1 - (embedding <=> $1::vector) AS similarity,
                       'doc_chunk'::text AS src,
                       NULL::text AS session_id,
                       created_at AS ts
                  FROM doc_chunks
                 WHERE embedding IS NOT NULL
                 ORDER BY embedding <=> $1::vector
                 LIMIT $2
              )
              UNION ALL
              (
                SELECT id::text AS id, content, embedding::text AS embedding,
                       1 - (embedding <=> $1::vector) AS similarity,
                       'conversation'::text AS src,
                       session_id,
                       ts
                  FROM conversations
                 WHERE embedding IS NOT NULL
                   AND ($3::text IS NULL OR agent_identity = $3)
                   AND coalesce(metadata->>'kind', 'interactive') = 'interactive'
                   AND coalesce(session_id, '') NOT LIKE 'verify-c5%'
                   AND coalesce(session_id, '') NOT LIKE 'bench-%'
                 ORDER BY embedding <=> $1::vector
                 LIMIT $2
              )
            ) u
            ORDER BY similarity DESC
            LIMIT $2
        """
        ef = clamp_hnsw_ef_search(self.hnsw_ef_search)
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute(hnsw_ef_search_sql(ef))
                await conn.execute("SET LOCAL hnsw.iterative_scan = relaxed_order")
                rows = await conn.fetch(sql, vec_literal, k, agent_identity)
        out = [dict(r) for r in rows]
        logger.info("vector_search k=%s hnsw.ef_search=%s hits=%s", k, ef, len(out))
        return out

    async def lexical_search(
        self,
        query: str,
        k: int,
        *,
        agent_identity: str | None = None,
        vec_literal: str | None = None,
        match: str = "all",
    ) -> List[Dict[str, Any]]:
        """Owner-scoped full-text search over conversation turns (Sprint 5).

        Same candidate rules as the vector arm's conversations branch
        (interactive kind, no verify-c5 / bench sessions). Ordered by
        ts_rank_cd (cover density, not BM25). similarity is the cosine to
        vec_literal when both are present, else None; min_similarity is not
        applied here. Uses the V27 expression index via TSV_EXPR.
        """
        from ._lexical import TSV_EXPR, tsquery_sql

        if not (query or "").strip() or k <= 0:
            return []
        tsq = tsquery_sql(match)
        sql = f"""
            SELECT c.id::text AS id, c.content, NULL::text AS embedding,
                   CASE WHEN $4::text IS NULL OR c.embedding IS NULL THEN NULL
                        ELSE 1 - (c.embedding <=> $4::text::vector) END AS similarity,
                   'conversation'::text AS src, c.session_id, c.ts,
                   ts_rank_cd({TSV_EXPR}, {tsq}) AS lexical_rank
              FROM conversations c
             WHERE {TSV_EXPR} @@ {tsq}
               AND ($3::text IS NULL OR c.agent_identity = $3)
               AND coalesce(c.metadata->>'kind', 'interactive') = 'interactive'
               AND coalesce(c.session_id, '') NOT LIKE 'verify-c5%'
               AND coalesce(c.session_id, '') NOT LIKE 'bench-%'
             ORDER BY lexical_rank DESC, c.id DESC
             LIMIT $2
        """
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(sql, query, k, agent_identity, vec_literal)
        out = [dict(r) for r in rows]
        for r in out:
            if r.get("similarity") is not None:
                r["similarity"] = float(r["similarity"])
            if r.get("lexical_rank") is not None:
                r["lexical_rank"] = float(r["lexical_rank"])
        logger.info("lexical_search k=%s match=%s hits=%s", k, match, len(out))
        return out

    async def claim_vector_search(self, owner: str, vec_literal: str, limit: int = 24) -> list[dict]:
        if limit <= 0:
            return []
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute("SET LOCAL hnsw.iterative_scan = relaxed_order")
                rows = await conn.fetch(
                    """
                    SELECT claim_id, subject_id, object_id, fact_text, fact_vec::text AS fact_vec,
                           span_id, valid_from,
                           1 - (fact_vec <=> $2::vector) AS similarity
                      FROM claims
                     WHERE owner = $1 AND status = 'grounded' AND valid_to IS NULL
                       AND fact_vec IS NOT NULL AND act = 'assert'
                     ORDER BY fact_vec <=> $2::vector
                     LIMIT $3
                    """,
                    owner, vec_literal, int(limit),
                )
        return [dict(row) for row in rows]

    async def link_entities(
        self, owner: str, phrases: Sequence[str], vec_literal: str | None = None, limit: int = 20,
    ) -> list[dict]:
        if not phrases and not vec_literal:
            return []
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute("SET LOCAL hnsw.iterative_scan = relaxed_order")
                rows = await conn.fetch(
                    """
                    WITH terms AS (
                        SELECT DISTINCT unnest($2::text[]) AS term
                    ),
                    candidates AS (
                        SELECT coalesce(e.merged_into, e.id) AS entity_id,
                               CASE WHEN a.surface_norm = t.term THEN 2 ELSE 1 END AS exact,
                               greatest(similarity(a.surface_norm, t.term),
                                        similarity(e.name_norm, t.term)) AS trigram
                          FROM terms t
                          JOIN entity_alias a ON a.owner = $1 AND a.state = 'live'
                           AND (a.surface_norm = t.term OR a.surface_norm % t.term)
                          JOIN entity e ON e.owner = a.owner AND e.id = a.entity_id
                        UNION ALL
                        SELECT coalesce(e.merged_into, e.id) AS entity_id,
                               CASE WHEN e.name_norm = t.term THEN 2 ELSE 1 END AS exact,
                               similarity(e.name_norm, t.term) AS trigram
                          FROM terms t
                          JOIN entity e ON e.owner = $1
                           AND (e.name_norm = t.term OR e.name_norm % t.term)
                    ),
                    ranked AS (
                        SELECT entity_id, max(exact) AS exact, max(trigram) AS trigram
                          FROM candidates
                         GROUP BY entity_id
                    ),
                    name_vectors AS (
                        SELECT id AS entity_id, 0 AS exact, 0::real AS trigram,
                               1 - (name_vec <=> $3::vector) AS name_similarity
                          FROM entity
                         WHERE owner = $1 AND merged_into IS NULL
                           AND name_vec IS NOT NULL AND $3::vector IS NOT NULL
                         ORDER BY name_vec <=> $3::vector
                         LIMIT 3
                    ),
                    combined AS (
                        SELECT entity_id, exact, trigram, 0::real AS name_similarity
                          FROM ranked
                         WHERE exact = 2 OR trigram >= 0.6
                        UNION ALL
                        SELECT entity_id, exact, trigram, name_similarity
                          FROM name_vectors
                         WHERE name_similarity >= 0.8
                    )
                    SELECT e.id AS entity_id, e.name, max(c.exact) AS exact,
                           max(c.trigram) AS trigram, max(c.name_similarity) AS name_similarity
                      FROM combined c
                      JOIN entity e ON e.owner = $1 AND e.id = c.entity_id
                     WHERE e.merged_into IS NULL
                     GROUP BY e.id, e.name
                     ORDER BY max(c.exact) DESC, max(c.name_similarity) DESC,
                              max(c.trigram) DESC, e.id
                     LIMIT $4
                    """,
                    owner, list(phrases), vec_literal, int(limit),
                )
        return [dict(row) for row in rows]

    async def turn_entities(self, owner: str, span_ids: Sequence[int]) -> list[dict]:
        ids = sorted({int(value) for value in span_ids})
        if not ids:
            return []
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute("SET LOCAL hnsw.iterative_scan = relaxed_order")
                rows = await conn.fetch(
                    """
                    SELECT te.span_id, te.entity_id, e.name
                      FROM turn_entity te
                      JOIN entity e ON e.owner = te.owner AND e.id = te.entity_id
                     WHERE te.owner = $1 AND te.span_id = ANY($2::bigint[])
                       AND e.merged_into IS NULL
                     ORDER BY te.span_id, te.entity_id
                    """,
                    owner, ids,
                )
        return [dict(row) for row in rows]

    async def claims_for_turns(self, owner: str, span_ids: Sequence[int]) -> list[str]:
        ids = sorted({int(value) for value in span_ids})
        if not ids:
            return []
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute("SET LOCAL hnsw.iterative_scan = relaxed_order")
                rows = await conn.fetch(
                    """
                    SELECT DISTINCT c.claim_id
                      FROM claims c
                      JOIN claim_evidence ev ON ev.owner = c.owner AND ev.claim_id = c.claim_id
                     WHERE c.owner = $1 AND c.status = 'grounded' AND c.valid_to IS NULL
                       AND ev.state = 'live' AND ev.act = 'assert'
                       AND ev.span_id = ANY($2::bigint[])
                     ORDER BY c.claim_id
                    """,
                    owner, ids,
                )
        return [str(row["claim_id"]) for row in rows]

    async def claim_edges(
        self, owner: str, entity_ids: Sequence[int], vec_literal: str, per_node: int = 8,
    ) -> list[dict]:
        ids = sorted({int(value) for value in entity_ids})
        if not ids or per_node <= 0:
            return []
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute("SET LOCAL hnsw.iterative_scan = relaxed_order")
                rows = await conn.fetch(
                    """
                    WITH frontier AS (SELECT unnest($2::bigint[]) AS entity_id),
                    candidates AS (
                        SELECT f.entity_id AS source_id, c.claim_id,
                               c.object_id AS neighbour_id, c.fact_text,
                               c.fact_vec::text AS fact_vec
                          FROM frontier f
                          JOIN claims c ON c.owner = $1 AND c.subject_id = f.entity_id
                         WHERE c.status = 'grounded' AND c.valid_to IS NULL
                           AND c.object_id IS NOT NULL AND c.fact_vec IS NOT NULL
                        UNION ALL
                        SELECT f.entity_id AS source_id, c.claim_id,
                               c.subject_id AS neighbour_id, c.fact_text,
                               c.fact_vec::text AS fact_vec
                          FROM frontier f
                          JOIN claims c ON c.owner = $1 AND c.object_id = f.entity_id
                         WHERE c.status = 'grounded' AND c.valid_to IS NULL
                           AND c.subject_id IS NOT NULL AND c.fact_vec IS NOT NULL
                    ),
                    edges AS (
                        SELECT *, row_number() OVER (
                            PARTITION BY source_id
                            ORDER BY fact_vec::vector <=> $3::vector, claim_id
                        ) AS node_rank
                          FROM candidates
                    )
                    SELECT source_id, claim_id, neighbour_id, fact_text, fact_vec
                      FROM edges
                     WHERE node_rank <= $4
                     ORDER BY source_id, node_rank, claim_id
                    """,
                    owner, ids, vec_literal, int(per_node),
                )
        return [dict(row) for row in rows]

    async def claims_by_ids(self, owner: str, claim_ids: Sequence[int | str]) -> list[dict]:
        ids = sorted({int(value) for value in claim_ids})
        if not ids:
            return []
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute("SET LOCAL hnsw.iterative_scan = relaxed_order")
                rows = await conn.fetch(
                    """
                    SELECT c.claim_id, c.fact_text, c.fact_vec::text AS fact_vec,
                           c.subject, c.verb, c.object, c.status,
                           ev.span_id, ev.event_time, cv.role, cv.content, cv.ts, cv.session_id
                      FROM claims c
                      JOIN claim_evidence ev ON ev.owner = c.owner AND ev.claim_id = c.claim_id
                      JOIN conversations cv ON cv.agent_identity = ev.owner AND cv.id = ev.span_id
                     WHERE c.owner = $1 AND c.claim_id = ANY($2::bigint[])
                       AND c.status = 'grounded' AND c.valid_to IS NULL
                       AND ev.state = 'live' AND ev.act = 'assert'
                     ORDER BY c.claim_id, ev.event_time, ev.span_id
                    """,
                    owner, ids,
                )
        return [dict(row) for row in rows]

    async def aggregate_quantities(self, owner: str, query: AggregateQuery) -> AggregateResult:
        async with self.pool.acquire() as conn:
            return await aggregate_quantities_on_conn(conn, owner, query)

    async def date_diff_from_turns(self, owner: str, query: AggregateQuery,
                                   vec_literals: Sequence[str]) -> AggregateResult:
        async with self.pool.acquire() as conn:
            return await date_diff_from_turns_on_conn(conn, owner, query, vec_literals)

    # -- source-qualified id reads for memory_get (PR 6, from legacy Store) --

    async def conversations_by_ids(
        self, ids: Sequence[int], agent_identity: str | None = None,
    ) -> list[dict]:
        """Turn bodies for injection extras. Empty input → no round trip.

        With ``agent_identity`` only that owner's rows are returned. ``None`` is the
        all-owners operator view (the pane's noun hop).
        """
        if not ids:
            return []
        wanted = []
        seen: set[int] = set()
        for raw in ids:
            try:
                n = int(raw)
            except (TypeError, ValueError):
                continue
            if n in seen:
                continue
            seen.add(n)
            wanted.append(n)
        if not wanted:
            return []
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT id::text AS id, session_id, content, ts, role,
                       drain_status, embed_model, embed_dim
                  FROM conversations
                 WHERE id = ANY($1::bigint[])
                   AND ($2::text IS NULL OR agent_identity = $2)
                """,
                wanted, agent_identity,
            )
        return [dict(r) for r in rows]


    async def memory_entries_by_ids(
        self, ids: Sequence[int], agent_identity: str | None = None,
    ) -> list[dict]:
        """memory_entries bodies for memory_get's ``mem:<id>`` refs.

        Same scope as vector_search's memory_entries branch: ``agent_identity``
        filter (``None`` = all-owners operator view) and no file-backed rows.
        Empty input -> no round trip.
        """
        wanted: list[int] = []
        seen: set[int] = set()
        for raw in ids or []:
            try:
                n = int(raw)
            except (TypeError, ValueError):
                continue
            if n in seen:
                continue
            seen.add(n)
            wanted.append(n)
        if not wanted:
            return []
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT id::text AS id, content, created_at
                  FROM memory_entries
                 WHERE id = ANY($1::bigint[])
                   AND metadata->>'file_path' IS NULL
                   AND ($2::text IS NULL OR agent_identity = $2)
                """,
                wanted, agent_identity,
            )
        return [dict(r) for r in rows]


    async def doc_chunks_by_ids(self, ids: Sequence[str]) -> list[dict]:
        """doc_chunks bodies for memory_get's ``doc:<id>`` refs.

        doc_chunks has no owner column; this is the same (shared) scope
        vector_search's doc_chunk branch already searches. Empty input ->
        no round trip.
        """
        wanted = list(dict.fromkeys(str(i) for i in ids or [] if str(i)))
        if not wanted:
            return []
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT id, content, created_at FROM doc_chunks WHERE id = ANY($1::text[])",
                wanted,
            )
        return [dict(r) for r in rows]


    async def conversations_window(
        self, ids: Sequence[int], radius: int, vec_literal: str | None, *, agent_identity: str | None = None,
    ) -> dict[int, list[dict]]:
        """Sprint 9 (neighbor_radius, SQL control): turns within radius positions of each seed in
        its own owner's session, ordered (ts, id) like conversations_neighbors, with cosine
        similarity to the query. Owner-scoped when agent_identity is given. Pure SELECT."""
        wanted = sorted({int(i) for i in ids or [] if str(i).isdigit()})
        if not wanted:
            return {}
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                """
                WITH ordered AS (
                  SELECT id, agent_identity, session_id,
                         ROW_NUMBER() OVER (PARTITION BY agent_identity, session_id ORDER BY ts, id) AS rn
                    FROM conversations
                   WHERE (agent_identity, session_id) IN (
                         SELECT DISTINCT agent_identity, session_id FROM conversations
                          WHERE id = ANY($1::bigint[]))
                     AND ($4::text IS NULL OR agent_identity = $4::text)
                ), seeds AS (
                  SELECT id AS seed, agent_identity, session_id, rn FROM ordered WHERE id = ANY($1::bigint[])
                )
                SELECT s.seed, c.id AS turn_id, abs(o.rn - s.rn) AS dist, c.role, c.content, c.ts,
                       CASE WHEN $3::text IS NULL OR c.embedding IS NULL THEN NULL
                            ELSE 1 - (c.embedding <=> $3::text::vector) END AS score
                  FROM seeds s
                  JOIN ordered o ON o.agent_identity = s.agent_identity AND o.session_id = s.session_id
                                AND o.id <> s.seed AND abs(o.rn - s.rn) <= $2::int
                  JOIN conversations c ON c.id = o.id
                 ORDER BY s.seed, dist, c.id
                """,
                wanted, int(radius), vec_literal, agent_identity,
            )
        out: dict[int, list[dict]] = {}
        for r in rows:
            out.setdefault(int(r["seed"]), []).append({
                "turn_id": int(r["turn_id"]), "dist": int(r["dist"]), "role": r["role"],
                "content": r["content"], "ts": r["ts"],
                "score": float(r["score"]) if r["score"] is not None else None,
            })
        return out

    async def flower_window(
        self, ids: Sequence[int], radius: int, vec_literal: str | None, *, agent_identity: str | None = None,
    ) -> dict[int, list[dict]]:
        """Sprint 9 (neighbor_source: flower): turns within 1-2 NEXT hops of each seed on the
        already-written Session/Turn flower. Read-only SQL over the AGE label tables (seed Turn by
        its turn_id property via the GIN index, hops via the V25 NEXT start/end indexes): Cypher
        MATCH over 241k Turn vertices measured 1.5 s for one hop of one seed. Content and
        similarity come from conversations, owner-scoped when agent_identity is given."""
        wanted = sorted({int(i) for i in ids or [] if str(i).isdigit()})
        if not wanted:
            return {}
        hop2 = int(radius) >= 2
        graph = '"' + self.graph_name.replace('"', '""') + '"'
        # One GIN probe per seed, OR-ed into a BitmapOr: a LATERAL ... LIMIT 1 probe built from
        # the seed column plans as a sequential scan of every Turn vertex (1.3 s for 5 seeds).
        probes = " OR ".join("properties @> $%d::text::agtype" % n for n in range(3, 3 + len(wanted)))
        sql = f"""
            WITH seeds AS (
              SELECT ((properties::text)::jsonb ->> 'turn_id')::bigint AS seed, id AS vid
                FROM {graph}."Turn" WHERE ({probes}) AND cardinality($1::bigint[]) > 0
            ), hop1 AS (
              SELECT s.seed, s.vid AS root, e.end_id AS nvid FROM seeds s JOIN {graph}."NEXT" e ON e.start_id = s.vid
              UNION ALL
              SELECT s.seed, s.vid, e.start_id FROM seeds s JOIN {graph}."NEXT" e ON e.end_id = s.vid
            ), hop2 AS (
              SELECT h.seed, e.end_id AS nvid FROM hop1 h JOIN {graph}."NEXT" e ON e.start_id = h.nvid
               WHERE $2::boolean AND e.end_id <> h.root
              UNION ALL
              SELECT h.seed, e.start_id FROM hop1 h JOIN {graph}."NEXT" e ON e.end_id = h.nvid
               WHERE $2::boolean AND e.start_id <> h.root
            ), alln AS (
              SELECT seed, nvid, 1 AS dist FROM hop1 UNION ALL SELECT seed, nvid, 2 FROM hop2
            )
            SELECT a.seed, min(a.dist) AS dist, ((t.properties::text)::jsonb ->> 'turn_id')::bigint AS turn_id
              FROM alln a JOIN {graph}."Turn" t ON t.id = a.nvid
             GROUP BY a.seed, 3
        """
        async with self.pool.acquire() as conn:
            await self.load_age(conn)
            try:
                hops = await conn.fetch(sql, wanted, hop2, *[json.dumps({"turn_id": i}) for i in wanted])
            finally:
                await conn.execute("SET search_path = public;")
            nids = sorted({int(h["turn_id"]) for h in hops if h["turn_id"] is not None})
            # The flower chains turns in drain order, which can cross owners that share a session id,
            # and a reused conversation id can leave an older Turn vertex with the same turn_id. Keep a
            # neighbour only when it has the seed's owner (and the requested owner, if any).
            rows = await conn.fetch(
                """SELECT id, role, content, ts, agent_identity,
                          CASE WHEN $2::text IS NULL OR embedding IS NULL THEN NULL
                               ELSE 1 - (embedding <=> $2::text::vector) END AS score
                     FROM conversations WHERE id = ANY($1::bigint[])""",
                sorted(set(nids) | set(wanted)), vec_literal,
            ) if nids else []
        by_id = {int(r["id"]): r for r in rows}
        seed_owner = {int(r["id"]): r["agent_identity"] for r in rows if int(r["id"]) in set(wanted)}
        out: dict[int, list[dict]] = {}
        for h in sorted(hops, key=lambda h: (int(h["seed"]), int(h["dist"]), int(h["turn_id"] or 0))):
            r = by_id.get(int(h["turn_id"])) if h["turn_id"] is not None else None
            if r is None or int(h["turn_id"]) == int(h["seed"]):
                continue
            owner = seed_owner.get(int(h["seed"]))
            if owner is None or r["agent_identity"] != owner or (agent_identity is not None and owner != agent_identity):
                continue
            out.setdefault(int(h["seed"]), []).append({
                "turn_id": int(r["id"]), "dist": int(h["dist"]), "role": r["role"], "content": r["content"],
                "ts": r["ts"], "score": float(r["score"]) if r["score"] is not None else None,
            })
        return out

    async def conversations_neighbors(self, ids: Sequence[int]) -> dict[int, dict]:
        """Prev/next span in the same session per turn id. Empty input → no round trip.

        Ordering is (ts, id) within session — the same sequence the span fixture
        uses. Returns {turn_id: {"prev": row|None, "next": row|None}} where each
        row carries turn_id/content/role/ts. Pure SELECT, no writes.
        """
        wanted: list[int] = []
        seen: set[int] = set()
        for raw in ids or []:
            try:
                n = int(raw)
            except (TypeError, ValueError):
                continue
            if n in seen:
                continue
            seen.add(n)
            wanted.append(n)
        if not wanted:
            return {}
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                """
                WITH ordered AS (
                  SELECT id, session_id, content, ts, role,
                         LAG(id) OVER w AS prev_id,
                         LEAD(id) OVER w AS next_id
                    FROM conversations
                   WHERE (agent_identity, session_id) IN (
                         SELECT DISTINCT agent_identity, session_id FROM conversations
                          WHERE id = ANY($1::bigint[])
                         )
                  -- Owner is part of the sequence: two owners can share a session id
                  -- (turns without one fall back to "default").
                  WINDOW w AS (PARTITION BY agent_identity, session_id ORDER BY ts, id)
                )
                SELECT o.id AS turn_id, o.role AS self_role,
                       p.id AS prev_id, p.role AS prev_role,
                       p.content AS prev_content, p.ts AS prev_ts,
                       n.id AS next_id, n.role AS next_role,
                       n.content AS next_content, n.ts AS next_ts
                  FROM ordered o
                  LEFT JOIN conversations p ON p.id = o.prev_id
                  LEFT JOIN conversations n ON n.id = o.next_id
                 WHERE o.id = ANY($1::bigint[])
                """,
                wanted,
            )
        out: dict[int, dict] = {}
        for r in rows:
            d = dict(r)
            tid = int(d["turn_id"])
            prev = None
            if d.get("prev_id") is not None:
                prev = {
                    "turn_id": int(d["prev_id"]),
                    "role": d.get("prev_role"),
                    "content": d.get("prev_content"),
                    "ts": str(d.get("prev_ts")),
                }
            nxt = None
            if d.get("next_id") is not None:
                nxt = {
                    "turn_id": int(d["next_id"]),
                    "role": d.get("next_role"),
                    "content": d.get("next_content"),
                    "ts": str(d.get("next_ts")),
                }
            out[tid] = {"prev": prev, "next": nxt, "self_role": d.get("self_role")}
        return out

    async def span_overlays(self, ids: Sequence[int]) -> dict[int, dict]:
        """Per-hit overlay for packing: uptake verdict (as prior span),
        live-claim count, and retracted claim subjects. Pure SELECTs."""
        wanted: list[int] = []
        seen: set[int] = set()
        for raw in ids or []:
            try:
                n = int(raw)
            except (TypeError, ValueError):
                continue
            if n in seen:
                continue
            seen.add(n)
            wanted.append(n)
        out: dict[int, dict] = {
            n: {"uptake": None, "live_claims": 0, "retracted": []} for n in wanted
        }
        if not wanted:
            return out
        async with self.pool.acquire() as conn:
            for r in await conn.fetch(
                """SELECT prior_span_id, value FROM uptakes
                    WHERE prior_span_id = ANY($1::bigint[])""",
                wanted,
            ):
                out[int(r["prior_span_id"])]["uptake"] = r["value"]
            for r in await conn.fetch(
                """SELECT e.span_id,
                          count(DISTINCT c.claim_id) FILTER (
                              WHERE c.status = 'grounded' AND c.valid_to IS NULL) AS live
                     FROM claim_evidence e
                     JOIN claims c ON c.owner = e.owner AND c.claim_id = e.claim_id
                    WHERE e.span_id = ANY($1::bigint[]) AND e.state = 'live' AND e.act = 'assert'
                    GROUP BY e.span_id""",
                wanted,
            ):
                out[int(r["span_id"])]["live_claims"] = int(r["live"])
            for r in await conn.fetch(
                """SELECT DISTINCT e.span_id, c.claim_id, c.subject, c.verb, c.object
                     FROM claim_evidence e
                     JOIN claims c ON c.owner = e.owner AND c.claim_id = e.claim_id
                    WHERE e.span_id = ANY($1::bigint[]) AND c.status = 'retracted'
                    ORDER BY e.span_id, c.claim_id
                    LIMIT 12""",
                wanted,
            ):
                lst = out[int(r["span_id"])]["retracted"]
                if len(lst) < 2:
                    lst.append({
                        "subject": r["subject"],
                        "verb": r["verb"],
                        "object": r["object"],
                    })
        return out

    async def current_and_previous_claims(
        self, owner: str, terms: Sequence[str], *, limit: int = 2,
    ) -> list[dict]:
        """Sprint 6 latest route: current grounded functional claims matching a term, each with
        its previous interval (same owner, subject and verb, closed at or before it began).

        Owner-scoped, read-only. Rows come current first, then that claim's previous one.
        Terms are matched as plain substrings of fact_text (no LIKE patterns); nothing from
        the terms is written anywhere.
        """
        words = [str(t).strip().lower() for t in terms if len(str(t).strip()) >= 3]
        words = list(dict.fromkeys(words))
        if not words or limit <= 0:
            return []
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                """
                WITH cur AS (
                    SELECT c.claim_id, c.owner, c.subject_id, c.verb, c.fact_text, c.valid_from
                      FROM claims c
                      JOIN verb v ON v.verb = c.verb AND v.functional
                     WHERE c.owner = $1 AND c.status = 'grounded' AND c.valid_to IS NULL
                       AND EXISTS (SELECT 1 FROM unnest($2::text[]) AS t(w)
                                    WHERE position(t.w IN lower(coalesce(c.fact_text, ''))) > 0)
                     ORDER BY c.valid_from DESC NULLS LAST, c.claim_id DESC
                     LIMIT $3
                )
                SELECT cur.claim_id AS of_claim_id, 0 AS ord, 'current' AS kind, cur.claim_id,
                       cur.fact_text, cur.valid_from, NULL::timestamptz AS valid_to, cur.valid_from AS sort_from
                  FROM cur
                UNION ALL
                SELECT cur.claim_id, 1, 'previous', p.claim_id, p.fact_text, p.valid_from, p.valid_to,
                       cur.valid_from
                  FROM cur
                  JOIN LATERAL (
                        SELECT q.claim_id, q.fact_text, q.valid_from, q.valid_to
                          FROM claims q
                         WHERE q.owner = cur.owner AND q.subject_id = cur.subject_id
                           AND q.verb = cur.verb AND q.status = 'grounded'
                           AND q.valid_to IS NOT NULL AND q.claim_id <> cur.claim_id
                           AND (cur.valid_from IS NULL OR q.valid_to <= cur.valid_from)
                         ORDER BY q.valid_to DESC, q.claim_id DESC
                         LIMIT 1
                  ) p ON true
                 ORDER BY sort_from DESC NULLS LAST, of_claim_id DESC, ord
                """,
                owner, words, int(limit),
            )
        return [
            {"kind": r["kind"], "claim_id": str(r["claim_id"]), "of_claim_id": str(r["of_claim_id"]),
             "fact_text": r["fact_text"], "valid_from": r["valid_from"], "valid_to": r["valid_to"]}
            for r in rows
        ]


# --- PR 3 ingestion write-path store methods (identical bodies) ------------

    async def set_drain_status(self, turn_id: int, status: str) -> None:
        """Stamp this drain's C–F outcome on an existing row (V11).

        Prospective. Not the V9 historical gap (row never got a passport).
        L1 insert failure has no row to stamp.
        """
        from ._write_outcome import DRAIN_STATUSES

        if status not in DRAIN_STATUSES:
            raise ValueError(f"invalid drain_status {status!r}")
        async with self.pool.acquire() as conn:
            await conn.execute(
                "UPDATE conversations SET drain_status = $2 WHERE id = $1",
                int(turn_id),
                status,
            )

    async def previous_conversation_id(self, session_id: str, conv_id: int) -> Optional[int]:
        async with self.pool.acquire() as conn:
            row = await conn.fetchval(
                """
                SELECT id FROM conversations
                 WHERE session_id = $1 AND id < $2
                 ORDER BY id DESC
                 LIMIT 1
                """,
                session_id,
                int(conv_id),
            )
        return int(row) if row is not None else None

    async def upsert_noun(self, label: str, type: str | None = None) -> int:
        async with self.pool.acquire() as conn:
            return await self._upsert_noun_on_conn(conn, label, type)

    async def _upsert_noun_on_conn(self, conn, label: str, type: str | None = None) -> int:
        from ._extract_nouns import _slug

        row = await conn.fetchrow(
            """
            INSERT INTO noun (label, type, slug)
            VALUES ($1, $2, $3)
            ON CONFLICT (label) DO UPDATE SET
              type = COALESCE(EXCLUDED.type, noun.type),
              slug = EXCLUDED.slug
            RETURNING id
            """,
            label,
            type,
            _slug(label),
        )
        return int(row["id"])

    async def bridge_turn(self, conv_id: int, vertex_id: int) -> None:
        """Bridge a conversation Turn vertex: conv_{id} -> Turn vertex."""
        chunk_id = f"conv_{int(conv_id)}"
        async with self.pool.acquire() as conn:
            try:
                await conn.execute(
                    """
                    INSERT INTO memory_chunk_nodes (chunk_id, source, vertex_id, graph_name)
                    VALUES ($1, $2, $3, $4)
                    ON CONFLICT (chunk_id, source, vertex_id) WHERE noun_id IS NULL DO NOTHING
                    """,
                    chunk_id,
                    "conversation",
                    int(vertex_id),
                    self.graph_name,
                )
            except Exception:
                logger.warning("bridge_turn failed", exc_info=True)

    async def write_passports(self, rows: list[dict]) -> None:
        if not rows:
            return
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                await self._write_passports_on_conn(conn, rows)

    async def _write_passports_on_conn(self, conn, rows: list[dict]) -> None:
        for row in rows:
            noun_id = row.get("noun_id")
            if noun_id is None:
                raise ValueError("conversation passports require noun_id")
            await conn.execute(
                """
                INSERT INTO memory_chunk_nodes
                    (chunk_id, source, noun_id, vertex_id, session_id, turn_id, conf, graph_name)
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
                ON CONFLICT (chunk_id, source, noun_id) WHERE noun_id IS NOT NULL
                DO UPDATE SET
                  conf = EXCLUDED.conf,
                  vertex_id = COALESCE(memory_chunk_nodes.vertex_id, EXCLUDED.vertex_id),
                  session_id = EXCLUDED.session_id
                """,
                row["chunk_id"],
                row["source"],
                int(noun_id),
                row.get("vertex_id"),
                row.get("session_id"),
                row.get("turn_id"),
                row.get("conf"),
                row.get("graph_name") or self.graph_name,
            )

    async def write_noun_passports(
        self,
        mentions: Sequence[Any],
        *,
        chunk_id: str,
        source: str,
        vertex_id: int | None,
        session_id: str,
        turn_id: int,
        graph_name: str | None = None,
    ) -> list[int]:
        """D+E in one transaction: upsert nouns then passports."""
        if not mentions:
            return []
        ids: list[int] = []
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                passport_rows: list[dict] = []
                for m in mentions:
                    nid = await self._upsert_noun_on_conn(
                        conn, m.label, getattr(m, "type", None),
                    )
                    ids.append(nid)
                    passport_rows.append({
                        "chunk_id": chunk_id,
                        "source": source,
                        "noun_id": nid,
                        "vertex_id": vertex_id,
                        "session_id": session_id,
                        "turn_id": turn_id,
                        "conf": float(getattr(m, "conf", 0.3)),
                        "graph_name": graph_name or self.graph_name,
                    })
                await self._write_passports_on_conn(conn, passport_rows)
        return ids

    async def upsert_mentions_chain(
        self,
        pairs: list[tuple[int, int]],
        *,
        turn_id: int,
        turn_vec: list[float],
        src_vecs: dict[int, list[float]],
        confs: dict[tuple[int, int], float],
    ) -> None:
        if not pairs or turn_vec is None:
            return
        turn_lit = vec_to_literal(turn_vec)
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                for src, tgt in pairs:
                    src_vec = src_vecs.get(src)
                    if not src_vec:
                        continue
                    conf = float(confs.get((src, tgt), 0.3))
                    if conf <= 0:
                        continue
                    existing = await conn.fetchrow(
                        """
                        SELECT e_tgt_vec, magnitude, provenance_turns
                          FROM semantic_edge
                         WHERE src_noun=$1 AND tgt_noun=$2 AND verb_type='mentions'
                        """,
                        int(src),
                        int(tgt),
                    )
                    if existing is None:
                        await conn.execute(
                            """
                            INSERT INTO semantic_edge (
                                src_noun, tgt_noun, verb_type,
                                e_src_vec, e_tgt_vec, magnitude, polarity,
                                last_active_turn, last_active_ts, provenance_turns
                            )
                            VALUES (
                                $1, $2, 'mentions',
                                $3::vector, $4::vector, $5, 1,
                                $6, now(), ARRAY[$6]::bigint[]
                            )
                            """,
                            int(src),
                            int(tgt),
                            vec_to_literal(src_vec),
                            turn_lit,
                            min(8.0, conf),
                            int(turn_id),
                        )
                        continue
                    mag = min(8.0, float(existing["magnitude"]) + conf)
                    alpha = min(0.4, max(0.05, conf))
                    old_tgt = _parse_pgvector(existing["e_tgt_vec"])
                    if len(old_tgt) != len(turn_vec):
                        raise ValueError(
                            "semantic_edge dim mismatch: stored "
                            f"{len(old_tgt)} vs turn {len(turn_vec)} "
                            f"(src_noun={src} tgt_noun={tgt})"
                        )
                    ema = [(1.0 - alpha) * o + alpha * t for o, t in zip(old_tgt, turn_vec)]
                    prov = list(existing["provenance_turns"] or [])
                    if int(turn_id) not in prov:
                        prov.append(int(turn_id))
                    prov = prov[:32]
                    await conn.execute(
                        """
                        UPDATE semantic_edge
                           SET magnitude = $3,
                               e_tgt_vec = $4::vector,
                               last_active_turn = $5,
                               last_active_ts = now(),
                               provenance_turns = $6::bigint[]
                         WHERE src_noun=$1 AND tgt_noun=$2 AND verb_type='mentions'
                        """,
                        int(src),
                        int(tgt),
                        mag,
                        vec_to_literal(ema),
                        int(turn_id),
                        prov,
                    )

    async def passports_for_conversations(self, conv_ids: Sequence[int]) -> list[dict]:
        if not conv_ids:
            return []
        keys = [f"conv_{int(i)}" for i in conv_ids]
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT p.chunk_id, p.source, p.noun_id, p.vertex_id, p.session_id,
                       p.turn_id, p.conf, p.graph_name, n.label, n.type
                  FROM memory_chunk_nodes p
                  JOIN noun n ON n.id = p.noun_id
                 WHERE p.chunk_id = ANY($1::text[])
                   AND p.source = 'conversation'
                   AND p.noun_id IS NOT NULL
                """,
                keys,
            )
        return [dict(r) for r in rows]

    async def previous_turn_before(self, agent_identity: str, session_id: str, ts: str) -> int | None:
        """Latest stored turn for this owner and session captured before ``ts``.

        Event time, not insertion order: a replayed older turn links to the turn
        that preceded it, not to whatever landed last.
        """
        async with self.pool.acquire() as conn:
            value = await conn.fetchval(
                "SELECT id FROM conversations WHERE agent_identity = $1 AND session_id = $2 "
                "AND ts < $3::text::timestamptz ORDER BY ts DESC, id DESC LIMIT 1",
                agent_identity, session_id, ts,
            )
        return int(value) if value is not None else None

    async def owned_turn_ids(self, ids: Sequence[int], agent_identity: str) -> set[int]:
        """Subset of ``ids`` whose conversation row belongs to ``agent_identity``.

        Graph tables (noun, semantic_edge, passports) are not owner-scoped, so an
        edge's provenance can name another owner's turns. Expansion keeps only
        provenance this owner wrote.
        """
        wanted = sorted({int(i) for i in ids})
        if not wanted:
            return set()
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT id FROM conversations WHERE id = ANY($1::bigint[]) AND agent_identity = $2",
                wanted, agent_identity,
            )
        return {int(r["id"]) for r in rows}

    async def fetch_noun_labels(self) -> list[str]:
        async with self.pool.acquire() as conn:
            rows = await conn.fetch("SELECT label FROM noun")
        return [r["label"] for r in rows]

    async def fetch_noun_labels_for_slugs(self, slugs: Sequence[str]) -> list[str]:
        """Issue #123: the per-turn hot path's version of fetch_noun_labels().

        Filters on the generated+indexed `noun.slug` column (V24) instead of
        reading the whole table, so lookup time stops scaling with the
        database's total noun count. `slugs` is the output of
        extract_nouns.candidate_label_slugs(text) -- the set of slugs this
        turn's text could possibly resolve against -- not the raw surfaces.
        """
        if not slugs:
            return []
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT label FROM noun WHERE slug = ANY($1::text[])",
                list(dict.fromkeys(slugs)),
            )
        return [r["label"] for r in rows]

    async def previous_turn(
        self, session_id: str, conv_id: int, *, role: str = "assistant"
    ) -> dict | None:
        """Latest in-session turn before conv_id with the given role (time order)."""
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                SELECT id, content FROM conversations
                 WHERE session_id = $1 AND role = $2
                   AND agent_identity = (SELECT agent_identity FROM conversations WHERE id = $3)
                   AND (ts, id) < (SELECT ts, id FROM conversations WHERE id = $3)
                 ORDER BY ts DESC, id DESC LIMIT 1
                """,
                session_id, role, int(conv_id),
            )
        return dict(row) if row is not None else None

    @staticmethod
    def _graph(rows) -> tuple[dict[str, str], dict[str, tuple]]:
        """Build (amap, meta) from live alias rows on an already-held connection."""
        amap: dict[str, str] = {}
        meta: dict[str, tuple] = {}
        for r in rows:
            amap[r["surface_norm"]] = r["canon_id"]
            key = (r["created_at"], int(r["alias_id"]))
            if r["canon_id"] not in meta or key < meta[r["canon_id"]]:
                meta[r["canon_id"]] = key
        return amap, meta

    @staticmethod
    def _elect(members: list[str], meta: dict[str, tuple] | None) -> str:
        """Cycle survivor: oldest canon birth wins; short slugs lose to longer
        live aliases; never lexicographic (lex elects nicknames). Slugs with
        no canon birth (surface-only) sort as newest."""
        from datetime import datetime, timezone

        pool = [m for m in members if len(m) >= 4] or list(members)
        if not meta:
            return pool[0]
        far = (datetime.max.replace(tzinfo=timezone.utc), 10**18)
        return min(pool, key=lambda m: meta.get(m, far))

    @staticmethod
    def _resolve(
        text: str, amap: dict[str, str], meta: dict[str, tuple] | None = None
    ) -> tuple[str, bool]:
        """Canon for text through the live map. Returns (canon, cycled).

        Transitive with a depth cap. A cycle collapses via _elect (oldest
        equation, short slugs demoted — never lex). Unresolved names fall
        back to their own normalization: distinct surfaces stay distinct,
        never forged equal.
        """
        from ._reception import normalize_surface

        cur = normalize_surface(text)
        seen = [cur]
        for _ in range(8):
            nxt = amap.get(cur)
            if nxt is None or nxt == cur:
                return cur, False
            if nxt in seen:
                return _StorageContext._elect(seen[seen.index(nxt):] + [nxt], meta), True
            seen.append(nxt)
            cur = nxt
        return cur, False

    async def write_uptake(
        self, prior_span_id: int, next_span_id: int, value: str
    ) -> None:
        """Write reception once (no downgrade).

        A later pass may only upgrade unknown → repaired, never the reverse
        without a new user span.
        """
        async with self.pool.acquire() as conn:
            inserted = await conn.fetchrow(
                """
                INSERT INTO uptakes (prior_span_id, next_span_id, value)
                VALUES ($1, $2, $3)
                ON CONFLICT (prior_span_id, next_span_id) DO NOTHING
                RETURNING uptake_id
                """,
                int(prior_span_id), int(next_span_id), value,
            )
            if inserted is None and value == "repaired":
                await conn.execute(
                    """UPDATE uptakes SET value = 'repaired'
                        WHERE prior_span_id = $1 AND next_span_id = $2
                          AND value = 'unknown'""",
                    int(prior_span_id), int(next_span_id),
                )

    async def stamp_claims_status(self, conv_id: int, status: str) -> None:
        async with self.pool.acquire() as conn:
            await conn.execute(
                "UPDATE conversations SET claims_status = $1 WHERE id = $2",
                status, int(conv_id),
            )

    async def fetch_pending_reception(self, limit: int = 50) -> list[dict]:
        """Spans orphaned between insert_turn and the reception stage (crash)."""
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                """SELECT id, session_id, role, content FROM conversations
                    WHERE claims_status = 'pending' ORDER BY id LIMIT $1""",
                int(limit),
            )
        return [dict(r) for r in rows]

    async def ensure_flower_labels(self) -> None:
        """Session / Turn / NEXT / IN_SESSION only. No Concept or ABOUT."""
        async with self.pool.acquire() as conn:
            await self.load_age(conn)
            try:
                async with conn.transaction():
                    for idx, (kind, label) in enumerate(
                        [
                            ("v", "Turn"),
                            ("v", "Session"),
                            ("e", "NEXT"),
                            ("e", "IN_SESSION"),
                        ]
                    ):
                        sp = savepoint_name(f"flower_{label.lower()}", idx)
                        await conn.execute(f"SAVEPOINT {sp}")
                        try:
                            if kind == "v":
                                await conn.execute(
                                    "SELECT create_vlabel($1, $2)", self.graph_name, label
                                )
                            else:
                                await conn.execute(
                                    "SELECT create_elabel($1, $2)", self.graph_name, label
                                )
                            await conn.execute(f"RELEASE SAVEPOINT {sp}")
                        except Exception as exc:
                            try:
                                await conn.execute(f"ROLLBACK TO SAVEPOINT {sp}")
                            except asyncpg.PostgresError:
                                pass
                            try:
                                await conn.execute(f"RELEASE SAVEPOINT {sp}")
                            except asyncpg.PostgresError:
                                pass
                            if "already exists" not in str(exc).lower():
                                logger.warning("ensure flower label %s failed", label, exc_info=True)
            except Exception:
                logger.warning("ensure_flower_labels transaction error", exc_info=True)

    async def replace_memory_entries(
        self,
        agent_identity: str,
        target: str,
        old_text: str,
        content: str,
        vec_literal: Optional[str],
        metadata: Dict[str, Any] | None = None,
    ) -> "ReplaceOutcome":
        """Correct one memory entry, refusing to guess.

        Matches are rows whose content contains ``old_text``. Rule:
        - exactly one exact match (content == old_text): rewrite it;
        - otherwise exactly one match: rewrite it;
        - two or more matches with no exact one: write nothing, result ``rejected``. The caller
          must give a more specific old text. Silently picking one is a custody risk.
        Never deletes. If ``content`` already exists in the target: ``present``, no write.
        """
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT id, content FROM memory_entries
                 WHERE agent_identity = $1 AND target = $2 AND content LIKE $3 ESCAPE '\\'
                 ORDER BY (content = $4) DESC, id ASC
                """,
                agent_identity,
                target,
                f"%{_escape_like(old_text)}%",
                old_text,
            )
            matched = len(rows)
            if matched == 0:
                try:
                    await conn.execute(
                        """
                        INSERT INTO memory_entries
                            (agent_identity, target, content, embedding, metadata,
                             embed_model, embed_dim)
                        VALUES ($1, $2, $3, $4::vector, $5::jsonb, $6, $7)
                        """,
                        agent_identity,
                        target,
                        content,
                        vec_literal,
                        json.dumps(metadata or {}),
                        self.embed_model,
                        self.embed_dim,
                    )
                    return ReplaceOutcome(updated=0, matched=0, result="inserted")
                except asyncpg.exceptions.UniqueViolationError:
                    return ReplaceOutcome(updated=0, matched=0, result="present")
            exact = [r for r in rows if r["content"] == old_text]
            if len(exact) == 1 or matched == 1:
                chosen = exact[0]["id"] if exact else rows[0]["id"]
            else:
                return ReplaceOutcome(updated=0, matched=matched, result="rejected")
            try:
                await conn.execute(
                    """
                    UPDATE memory_entries
                       SET content = $1, embedding = $2::vector, updated_at = now()
                     WHERE id = $3
                    """,
                    content,
                    vec_literal,
                    chosen,
                )
            except asyncpg.exceptions.UniqueViolationError:
                return ReplaceOutcome(updated=0, matched=matched, result="present")
            return ReplaceOutcome(updated=1, matched=matched, result="applied")

    async def remove_memory_from_write(
        self,
        agent_identity: str,
        target: str,
        content: Any,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> "RemoveOutcome":
        """Apply one remove request (live or replayed from the outbox) by the rules in
        plan_memory_removal. Only rows of this owner and target are considered.
        Logs counts only, never note text."""
        mode, text = plan_memory_removal(content, metadata)
        if mode == "none":
            logger.info("memory remove ignored: no usable note text (owner scoped)")
            return RemoveOutcome(deleted=0, matched=0, result="no_text")
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                if mode == "exact":
                    rows = await conn.fetch(
                        "SELECT id FROM memory_entries WHERE agent_identity = $1 "
                        "AND target = $2 AND content = $3 FOR UPDATE",
                        agent_identity, target, text,
                    )
                else:
                    rows = await conn.fetch(
                        "SELECT id FROM memory_entries WHERE agent_identity = $1 "
                        "AND target = $2 AND content LIKE $3 ESCAPE '\\' FOR UPDATE",
                        agent_identity, target, f"%{_escape_like(text)}%",
                    )
                matched = len(rows)
                if mode == "unique" and matched != 1:
                    logger.info(
                        "memory remove by search text skipped: matched=%d (needs exactly 1)",
                        matched,
                    )
                    return RemoveOutcome(
                        deleted=0, matched=matched,
                        result="not_found" if matched == 0 else "ambiguous",
                    )
                if matched == 0:
                    return RemoveOutcome(deleted=0, matched=0, result="not_found")
                status = await conn.execute(
                    "DELETE FROM memory_entries WHERE id = ANY($1::bigint[]) "
                    "AND agent_identity = $2 AND target = $3",
                    [r["id"] for r in rows], agent_identity, target,
                )
        try:
            deleted = int(str(status).rsplit(" ", 1)[-1])
        except (TypeError, ValueError):
            deleted = 0
        return RemoveOutcome(deleted=deleted, matched=matched, result="applied")

    async def remove_memory_entries(
        self, agent_identity: str, target: str, content_substr: str
    ) -> int:
        """Delete matching entries; returns how many rows were removed (decision ``n_targets``)."""
        if _blank(content_substr):
            return 0  # empty or whitespace-only text never deletes
        async with self.pool.acquire() as conn:
            status = await conn.execute(
                """
                DELETE FROM memory_entries
                 WHERE agent_identity = $1 AND target = $2 AND content LIKE $3 ESCAPE '\\'
                """,
                agent_identity,
                target,
                f"%{_escape_like(content_substr)}%",
            )
        try:
            return int(str(status).rsplit(" ", 1)[-1])  # asyncpg status: "DELETE <n>"
        except (TypeError, ValueError):
            return 0

    async def ensure_entity(self, owner: str, surface: str, type_: str = "other") -> int:
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                return await ensure_entity(conn, owner, surface, type_)

    async def resolve_entity(self, owner: str, surface: str) -> Optional[int]:
        async with self.pool.acquire() as conn:
            return await resolve_entity(conn, owner, surface)

    async def record_rule_claims(self, span_id: int, claims: Sequence[dict], *,
                                 extractor: str = RULES_EXTRACTOR, version: str = RULES_VERSION,
                                 speaker: str | None = None, seg_start: int | None = None,
                                 seg_end: int | None = None) -> list[int]:
        """Publish one span's extracted claims as evidence and rebuild their timelines.

        One transaction (spec §5.2 step 3, Phase 1 inline form). Abstained
        surfaces and unknown verbs are skipped; a re-run adds nothing. Before
        any evidence is placed, the distinct timeline locks for the batch are
        taken in sorted (owner, subject_id, verb) order, so two spans naming
        the same keys in opposite order do not deadlock. The retry on a
        Postgres deadlock abort is only a backstop, not the ordering mechanism.
        """
        for attempt in range(3):
            try:
                return await self._record_rule_claims_once(
                    span_id, claims, extractor, version, speaker, seg_start, seg_end)
            except asyncpg.exceptions.DeadlockDetectedError:
                if attempt == 2:
                    raise
        return []

    async def _record_rule_claims_once(self, span_id, claims, extractor, version,
                                       speaker=None, seg_start=None, seg_end=None) -> list[int]:
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                return await record_rule_claims_on_conn(
                    conn, span_id, claims, extractor, version,
                    speaker=speaker, seg_start=seg_start, seg_end=seg_end)

    async def record_repair(self, prior_span_id: int, repair_span_id: int, *, deictic: bool,
                            new_claims: Sequence[dict] = ()) -> int:
        """User retract evidence for the prior span's claims this repair contradicts.

        Deictic: every claim the prior span asserted. Otherwise: prior-span
        claims with the same subject, verb and object as a new claim and the
        opposite polarity. Same owner only; idempotent by the evidence key.
        Distinct timeline locks are taken in sorted (owner, subject_id, verb)
        order before any evidence or placeholder is written.
        """
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                info = await span_info(conn, repair_span_id)
                prior = await span_info(conn, prior_span_id)
                if info.role != "user" or prior.owner != info.owner:
                    return 0
                rows = await conn.fetch(
                    "SELECT DISTINCT subject_id, verb, object_key, polarity, subject_surface, object_surface "
                    "FROM claim_evidence WHERE owner = $1 AND span_id = $2 AND state = 'live' AND act = 'assert'",
                    info.owner, int(prior_span_id))
                if not deictic:
                    contradicted = set()
                    for c in new_claims:
                        sid = await resolve_entity(conn, info.owner, str(c.get("subject") or ""))
                        vrec = await verb_row(conn, str(c.get("verb") or ""))
                        okey = await object_key_for(conn, info.owner, str(c.get("object") or ""))
                        if sid is None or vrec is None or okey is None:
                            continue
                        flipped = "negative" if (c.get("polarity") or "positive") == "positive" else "positive"
                        contradicted.add((sid, vrec["verb"], okey, flipped))
                    rows = [r for r in rows if (int(r["subject_id"]), r["verb"], r["object_key"], r["polarity"])
                            in contradicted]
                for owner, subject_id, verb in sorted({(info.owner, int(r["subject_id"]), r["verb"])
                                                       for r in rows}):
                    await lock_timeline(conn, owner, subject_id, verb)
                written, keys = 0, []
                for r in rows:
                    vrec = await verb_row(conn, r["verb"])
                    await lock_timeline(conn, info.owner, int(r["subject_id"]), r["verb"])
                    holder = await placeholder_claim(conn, info.owner, int(r["subject_id"]), r["verb"],
                                                     r["object_key"], r["polarity"], repair_span_id)
                    ev = await conn.fetchval(
                        "INSERT INTO claim_evidence (owner, claim_id, span_id, speaker, act, polarity, "
                        "subject_surface, object_surface, subject_id, verb, object_key, extractor, "
                        "extractor_version, event_time) VALUES ($1, $2, $3, 'user', 'retract', $4, $5, $6, $7, "
                        "$8, $9, $10, $11, $12) ON CONFLICT (owner, span_id, extractor, extractor_version, "
                        "subject_id, verb, object_key, polarity, act) WHERE state = 'live' DO NOTHING RETURNING id",
                        info.owner, holder, int(repair_span_id), r["polarity"], r["subject_surface"],
                        r["object_surface"], int(r["subject_id"]), r["verb"], r["object_key"],
                        RULES_EXTRACTOR, RULES_VERSION, info.ts)
                    if ev is not None:
                        written += 1
                    keys.append(timeline_key(info.owner, int(r["subject_id"]), vrec, r["object_key"]))
                await rebuild_keys(conn, keys)
                return written

    async def record_alias_equation(self, span_id: int, canon_surface: str, alias_surface: str) -> bool:
        """Explicit user "X aka Y" (spec §4.1). Attach Y to X; merge when Y names another entity.

        The newer entity merges into the older. The merge is justified by a live
        equation row (merged.name_norm -> survivor); restating an equation moves
        that row to the newer span, so deleting the newer span un-merges.
        """
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                info = await span_info(conn, span_id)
                if info.role != "user" or is_abstained(canon_surface) or is_abstained(alias_surface):
                    return False
                canon_id = await ensure_entity(conn, info.owner, canon_surface)
                other = await resolve_entity(conn, info.owner, alias_surface)
                await upsert_alias(conn, info.owner, normalize_name(alias_surface), canon_id, "equation",
                                   span_id, info.ts)
                if other is None or other == canon_id:
                    return True
                types = {r["id"]: r["type"] for r in await conn.fetch(
                    "SELECT id, type FROM entity WHERE owner = $1 AND id = ANY($2::bigint[])",
                    info.owner, [canon_id, other])}
                if "self" in types.values():
                    return True
                survivor, merged = sorted((canon_id, other))
                merged_norm = await conn.fetchval(
                    "SELECT name_norm FROM entity WHERE owner = $1 AND id = $2", info.owner, merged)
                await upsert_alias(conn, info.owner, merged_norm, survivor, "equation", span_id, info.ts)
                await conn.execute("UPDATE entity SET merged_into = $3 WHERE owner = $1 AND id = $2",
                                   info.owner, merged, survivor)
                await rebuild_keys(conn, await reresolve(conn, info.owner, {merged, survivor}))
                return True

    async def job_add(self, owner: str, kind: str, op_id: str, payload: Dict[str, Any], *,
                      claimed_by: Optional[str] = None, lease_s: float = CAPTURE_LEASE_S,
                      session_id: Optional[str] = None, event_time=None, priority: int = 0):
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                "INSERT INTO durable_job (owner, kind, op_id, payload, session_id, event_time, priority, "
                "status, claimed_by, lease_expires_at, fence) VALUES ($1, $2, $3, $4::jsonb, $5, "
                "coalesce($6, now()), $7, CASE WHEN $8::text IS NULL THEN 'pending' ELSE 'leased' END, $8, "
                "CASE WHEN $8::text IS NULL THEN NULL ELSE now() + make_interval(secs => $9) END, "
                "CASE WHEN $8::text IS NULL THEN 0 ELSE 1 END) "
                "ON CONFLICT (owner, kind, op_id) DO NOTHING RETURNING id, fence",
                owner, kind, op_id, json.dumps(payload), session_id, event_time, int(priority),
                claimed_by, float(lease_s))
            if row is None:
                row = await conn.fetchrow(
                    "SELECT id, fence FROM durable_job WHERE owner = $1 AND kind = $2 AND op_id = $3 "
                    "AND status <> 'done'", owner, kind, op_id)
        return (int(row["id"]), int(row["fence"])) if row is not None else None

    async def job_add_model_batch(self, owner: str, session_id: str, span_id: int, *,
                                  event_time=None) -> None:
        """Append a user span to the latest pending session batch, or create one."""
        span = int(span_id)
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                row = await conn.fetchrow(
                    "SELECT id, payload FROM durable_job WHERE owner = $1 AND kind = 'extract_model' "
                    "AND session_id = $2 AND status = 'pending' ORDER BY created_at DESC, id DESC "
                    "LIMIT 1 FOR UPDATE",
                    owner, session_id,
                )
                if row is not None:
                    payload = _payload(row["payload"])
                    span_ids = [int(value) for value in payload.get("span_ids", [])]
                    if span in span_ids:
                        return
                    if len(span_ids) < MODEL_BATCH_SIZE:
                        span_ids.append(span)
                        payload["span_ids"] = span_ids
                        await conn.execute(
                            "UPDATE durable_job SET payload = $2::jsonb, created_at = now() "
                            "WHERE id = $1 AND status = 'pending'",
                            int(row["id"]), json.dumps(payload),
                        )
                        return

                payload = {
                    "span_ids": [span],
                    "extractor": "model",
                    "version": "1",
                    "usage": {"calls": 0},
                }
                op_id = f"{session_id}:window:{span}:1"
                await conn.execute(
                    "INSERT INTO durable_job (owner, kind, op_id, payload, session_id, event_time, "
                    "priority, status, fence) VALUES ($1, 'extract_model', $2, $3::jsonb, $4, "
                    "coalesce($5, now()), 0, 'pending', 0) ON CONFLICT (owner, kind, op_id) DO NOTHING",
                    owner, op_id, json.dumps(payload), session_id, event_time,
                )
                await conn.execute(
                    "UPDATE durable_job SET payload = jsonb_set(payload, '{batch_started_at}', "
                    "to_jsonb(now()::text), true) WHERE owner = $1 AND kind = 'extract_model' "
                    "AND op_id = $2 AND payload->>'batch_started_at' IS NULL",
                    owner, op_id,
                )

    async def job_add_model_batch_paired(self, owner: str, session_id: str, span_id: int, *,
                                         paired_with: int, event_time=None) -> None:
        """Append ``span_id`` to whatever batch contains ``paired_with``, even
        if that batch is already at MODEL_BATCH_SIZE or has left 'pending'
        (claimed/flushed). Spec 4 T4.1: a user turn and its assistant reply
        must stay in the same model-extraction prompt; append-by-arrival-order
        (job_add_model_batch) cannot guarantee that across a full-batch or
        flush race between the two enqueue calls.

        If the paired batch is still 'pending', the reply is appended
        directly, bypassing the MODEL_BATCH_SIZE cap for this one append
        (the pair is one semantic unit). If the paired batch already left
        'pending', a fresh batch is created containing both span ids --
        re-including ``paired_with`` is safe: claim identity is keyed by
        (subject, verb, object, polarity), not job id, so re-extracting an
        already-processed span cannot duplicate a claim, only re-run the
        model call.
        """
        span = int(span_id)
        paired = int(paired_with)
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                row = await conn.fetchrow(
                    "SELECT id, status, payload FROM durable_job WHERE owner = $1 "
                    "AND kind = 'extract_model' AND payload -> 'span_ids' @> $2::jsonb "
                    "ORDER BY created_at DESC, id DESC LIMIT 1 FOR UPDATE",
                    owner, json.dumps([paired]),
                )
                if row is not None and row["status"] == "pending":
                    payload = _payload(row["payload"])
                    span_ids = [int(value) for value in payload.get("span_ids", [])]
                    if span not in span_ids:
                        span_ids.append(span)
                        payload["span_ids"] = span_ids
                        await conn.execute(
                            "UPDATE durable_job SET payload = $2::jsonb, created_at = now() "
                            "WHERE id = $1 AND status = 'pending'",
                            int(row["id"]), json.dumps(payload),
                        )
                    return

                # Paired batch is gone (claimed/flushed) or never existed yet
                # (e.g. the user span was never eligible for model batching
                # on its own) -- start a fresh paired batch with both spans.
                payload = {
                    "span_ids": [paired, span],
                    "extractor": "model",
                    "version": "1",
                    "usage": {"calls": 0},
                }
                op_id = f"{session_id}:pair:{paired}:{span}:1"
                await conn.execute(
                    "INSERT INTO durable_job (owner, kind, op_id, payload, session_id, event_time, "
                    "priority, status, fence) VALUES ($1, 'extract_model', $2, $3::jsonb, $4, "
                    "coalesce($5, now()), 0, 'pending', 0) ON CONFLICT (owner, kind, op_id) DO NOTHING",
                    owner, op_id, json.dumps(payload), session_id, event_time,
                )
                await conn.execute(
                    "UPDATE durable_job SET payload = jsonb_set(payload, '{batch_started_at}', "
                    "to_jsonb(now()::text), true) WHERE owner = $1 AND kind = 'extract_model' "
                    "AND op_id = $2 AND payload->>'batch_started_at' IS NULL",
                    owner, op_id,
                )

    async def job_add_model_batch_standalone(self, owner: str, session_id: str, span_id: int, *,
                                             event_time=None) -> None:
        """Always start a fresh batch containing only ``span_id`` -- never
        append to an existing pending batch for this session.

        Spec 4: an assistant reply with no known paired user turn (its
        preceding user turn was dropped as noise, so there is no
        previous_conversation_id to pin against) must not fall back to
        job_add_model_batch's "append to the latest pending session batch"
        heuristic -- that could silently glom it onto a different, unrelated
        user turn's accumulating batch. It either gets its own batch (this
        method) or is skipped; it never shares a batch by arrival-order luck.
        """
        span = int(span_id)
        payload = {
            "span_ids": [span],
            "extractor": "model",
            "version": "1",
            "usage": {"calls": 0},
        }
        op_id = f"{session_id}:orphan:{span}:1"
        async with self.pool.acquire() as conn:
            await conn.execute(
                "INSERT INTO durable_job (owner, kind, op_id, payload, session_id, event_time, "
                "priority, status, fence) VALUES ($1, 'extract_model', $2, $3::jsonb, $4, "
                "coalesce($5, now()), 0, 'pending', 0) ON CONFLICT (owner, kind, op_id) DO NOTHING",
                owner, op_id, json.dumps(payload), session_id, event_time,
            )
            await conn.execute(
                "UPDATE durable_job SET payload = jsonb_set(payload, '{batch_started_at}', "
                "to_jsonb(now()::text), true) WHERE owner = $1 AND kind = 'extract_model' "
                "AND op_id = $2 AND payload->>'batch_started_at' IS NULL",
                owner, op_id,
            )

    async def job_flush_model_batches(self, owner: str, session_id: str) -> int:
        """Make pending batches for a session claimable when its conversation closes."""
        async with self.pool.acquire() as conn:
            status = await conn.execute(
                "UPDATE durable_job SET payload = jsonb_set(payload, '{flush}', 'true'::jsonb, true) "
                "WHERE owner = $1 AND kind = 'extract_model' AND session_id = $2 "
                "AND status = 'pending'",
                owner, session_id,
            )
        return _count(status)

    async def job_claim(self, kind: str, worker: str, limit: int, *, lease_s: float,
                        min_age_s: float = 0.0, max_attempts: int = JOB_MAX_ATTEMPTS,
                        session_ordered: bool = False,
                        defer_backfill: bool = False,
                        ready_model_batch: bool = False) -> list[tuple[int, int, dict]]:
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute(
                    "UPDATE durable_job SET status = 'failed', claimed_by = NULL, lease_expires_at = NULL "
                    "WHERE kind = $1 AND attempts >= $2 AND (status IN ('pending', 'retryable') "
                    "OR (status = 'leased' AND lease_expires_at < now()))", kind, int(max_attempts))
                rows = await conn.fetch(
                    f"""
                    UPDATE durable_job j
                       SET status = 'leased', claimed_by = $2,
                           lease_expires_at = now() + make_interval(secs => $3),
                           fence = j.fence + 1, attempts = j.attempts + 1
                     WHERE j.id IN (
                           SELECT c.id FROM durable_job c
                            WHERE c.kind = $1 AND c.attempts < $5
                              AND (c.status = 'pending'
                                   OR (c.status = 'retryable' AND c.next_attempt_at <= now())
                                   OR (c.status = 'leased' AND c.lease_expires_at < now()))
                              AND c.created_at < now() - make_interval(secs => $4)
                              AND (NOT $9::boolean OR c.kind <> 'extract_model' OR
                                   coalesce(jsonb_array_length(c.payload->'span_ids'), 0) >= $10 OR
                                   c.payload->>'flush' = 'true' OR
                                   c.created_at < now() - make_interval(secs => $11) OR
                                   coalesce((c.payload->>'batch_started_at')::timestamptz,
                                            c.created_at) < now() - make_interval(secs => $12))
                              AND (NOT $6::boolean OR NOT EXISTS (
                                    SELECT 1 FROM durable_job e
                                     WHERE e.owner = c.owner AND e.kind = c.kind
                                       AND e.session_id = c.session_id AND e.status IN {_LIVE}
                                       AND (e.event_time, e.id) < (c.event_time, c.id)))
                              AND (NOT $8::boolean OR c.priority = 0 OR NOT EXISTS (
                                    SELECT 1 FROM durable_job l
                                     WHERE l.kind = c.kind AND l.priority = 0
                                       AND l.status IN {_LIVE}))
                            ORDER BY c.priority, c.event_time NULLS LAST, c.id
                            LIMIT $7
                            FOR UPDATE SKIP LOCKED)
                    RETURNING j.id, j.fence, j.payload
                    """,
                    kind, worker, float(lease_s), float(min_age_s), int(max_attempts),
                    bool(session_ordered), int(limit), bool(defer_backfill),
                    bool(ready_model_batch), MODEL_BATCH_SIZE,
                    MODEL_BATCH_IDLE_S, MODEL_BATCH_MAX_WAIT_S)
        return [(int(r["id"]), int(r["fence"]), _payload(r["payload"])) for r in rows]

    async def job_record_model_call(self, job_id: int, fence: int) -> bool:
        async with self.pool.acquire() as conn:
            status = await conn.execute(
                "UPDATE durable_job SET payload = jsonb_set(payload, '{usage,calls}', "
                "to_jsonb(coalesce((payload->'usage'->>'calls')::int, 0) + 1), true) "
                "WHERE id = $1 AND fence = $2 AND status = 'leased'",
                int(job_id), int(fence),
            )
        return _count(status) == 1

    async def job_record_model_tokens(self, job_id: int, fence: int, prompt_tokens: Optional[int],
                                      completion_tokens: Optional[int]) -> bool:
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                exists = await conn.fetchval(
                    "SELECT 1 FROM durable_job WHERE id = $1 AND fence = $2 "
                    "AND status = 'leased' FOR UPDATE",
                    int(job_id), int(fence),
                )
                if exists is None:
                    return False
                for path, value in (
                    (["usage", "prompt_tokens"], prompt_tokens),
                    (["usage", "completion_tokens"], completion_tokens),
                ):
                    if value is not None:
                        await conn.execute(
                            "UPDATE durable_job SET payload = jsonb_set(payload, $3::text[], "
                            "to_jsonb(coalesce((payload #>> $3::text[])::bigint, 0) + $4), true) "
                            "WHERE id = $1 AND fence = $2 AND status = 'leased'",
                            int(job_id), int(fence), path, int(value),
                        )
        return True

    async def model_extraction_usage(self) -> dict[str, Optional[int | float]]:
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT count(*) FILTER (WHERE status = 'done')::int AS batches_completed, "
                "coalesce(sum((payload->'usage'->>'calls')::int), 0)::int AS calls, "
                "sum((payload->'usage'->>'prompt_tokens')::bigint)::bigint AS prompt_tokens, "
                "sum((payload->'usage'->>'completion_tokens')::bigint)::bigint AS completion_tokens, "
                "coalesce(sum((payload->'usage'->>'calls')::int) FILTER "
                "(WHERE status = 'done'), 0)::int AS completed_calls, "
                "sum((payload->'usage'->>'prompt_tokens')::bigint) FILTER "
                "(WHERE status = 'done')::bigint AS completed_prompt_tokens, "
                "sum((payload->'usage'->>'completion_tokens')::bigint) FILTER "
                "(WHERE status = 'done')::bigint AS completed_completion_tokens "
                "FROM durable_job WHERE kind = 'extract_model'"
            )
        prompt = int(row["prompt_tokens"]) if row["prompt_tokens"] is not None else None
        completion = (
            int(row["completion_tokens"]) if row["completion_tokens"] is not None else None
        )
        completed_prompt = (
            int(row["completed_prompt_tokens"])
            if row["completed_prompt_tokens"] is not None else None
        )
        completed_completion = (
            int(row["completed_completion_tokens"])
            if row["completed_completion_tokens"] is not None else None
        )
        batches = int(row["batches_completed"] or 0)
        return {
            "batches_completed": batches,
            "calls": int(row["calls"] or 0),
            "prompt_tokens": prompt,
            "completion_tokens": completion,
            "total_tokens": prompt + completion if prompt is not None and completion is not None else None,
            "calls_per_completed_batch": int(row["completed_calls"] or 0) / batches if batches else None,
            "prompt_tokens_per_completed_batch": (
                completed_prompt / batches if completed_prompt is not None and batches else None
            ),
            "completion_tokens_per_completed_batch": (
                completed_completion / batches if completed_completion is not None and batches else None
            ),
        }

    async def job_heartbeat(self, job_id: int, fence: int, lease_s: float) -> bool:
        async with self.pool.acquire() as conn:
            status = await conn.execute(
                "UPDATE durable_job SET lease_expires_at = now() + make_interval(secs => $3) "
                "WHERE id = $1 AND fence = $2 AND status = 'leased'", int(job_id), int(fence), float(lease_s))
        return _count(status) == 1

    async def job_done(self, job_id: int, fence: int, *, delete: bool = False) -> bool:
        async with self.pool.acquire() as conn:
            if delete:
                status = await conn.execute("DELETE FROM durable_job WHERE id = $1 AND fence = $2",
                                            int(job_id), int(fence))
            else:
                status = await conn.execute(
                    "UPDATE durable_job SET status = 'done', claimed_by = NULL, lease_expires_at = NULL "
                    "WHERE id = $1 AND fence = $2 AND status = 'leased'", int(job_id), int(fence))
        return _count(status) == 1

    async def job_release(self, job_id: int, fence: int, error: Optional[str] = None) -> bool:
        async with self.pool.acquire() as conn:
            status = await conn.execute(
                "UPDATE durable_job SET status = 'pending', claimed_by = NULL, lease_expires_at = NULL, "
                "last_error = coalesce($3, last_error) WHERE id = $1 AND fence = $2 AND status = 'leased'",
                int(job_id), int(fence), error)
        return _count(status) == 1

    async def job_retry(self, job_id: int, fence: int, error: str) -> str:
        async with self.pool.acquire() as conn:
            row = await conn.fetchval(
                f"UPDATE durable_job SET status = CASE WHEN attempts >= $4 THEN 'failed' ELSE 'retryable' END, "
                f"next_attempt_at = now() + make_interval(secs => {_BACKOFF_SQL}), claimed_by = NULL, "
                f"lease_expires_at = NULL, last_error = $3 "
                f"WHERE id = $1 AND fence = $2 AND status = 'leased' RETURNING status",
                int(job_id), int(fence), error, JOB_MAX_ATTEMPTS)
        return row or "stale"

    async def job_release_worker(self, worker: str) -> int:
        async with self.pool.acquire() as conn:
            status = await conn.execute(
                "UPDATE durable_job SET status = 'pending', claimed_by = NULL, lease_expires_at = NULL "
                "WHERE claimed_by = $1 AND status = 'leased'", worker)
        return _count(status)

    async def job_counts(self) -> dict[str, dict[str, int]]:
        async with self.pool.acquire() as conn:
            rows = await conn.fetch("SELECT kind, status, count(*)::int AS n FROM durable_job GROUP BY 1, 2")
        out: dict[str, dict[str, int]] = {}
        for r in rows:
            out.setdefault(r["kind"], {})[r["status"]] = int(r["n"])
        return out

    async def write_quantities_on_conn(self, conn, span_id: int, rows, **kwargs):
        """Store-method facade for the module-level quantity writer below
        (legacy store_quantities.write_quantities_on_conn, identical body);
        runs on the caller's connection/transaction."""
        return await write_quantities_on_conn(conn, span_id, rows, **kwargs)

    async def outbox_add(self, agent_identity: str, item: Dict[str, Any], claimed_by: str, op_id: str):
        return await self.job_add(agent_identity, "capture", op_id, item, claimed_by=claimed_by,
                                  lease_s=CAPTURE_LEASE_S)

    async def outbox_counts(self) -> dict[str, int]:
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                f"SELECT count(*) FILTER (WHERE status IN {_LIVE} AND attempts < $1)::int AS pending, "
                f"count(*) FILTER (WHERE status = 'failed' OR (status IN {_LIVE} AND attempts >= $1))::int "
                f"AS parked FROM durable_job WHERE kind = 'capture'", JOB_MAX_ATTEMPTS)
        return {"pending": int(row["pending"]), "parked": int(row["parked"])}

    async def outbox_done(self, outbox_id: int, fence: int) -> bool:
        return await self.job_done(outbox_id, fence, delete=True)

    async def outbox_unclaim(self, outbox_id: int, fence: int, error: Optional[str] = None) -> bool:
        return await self.job_release(outbox_id, fence, error)

    async def outbox_release(self, claimed_by: str) -> int:
        return await self.job_release_worker(claimed_by)

    async def outbox_claim_stale(self, claimed_by: str, limit: int, *, min_age_s: float = 30.0,
                                 stale_claim_s: float = CAPTURE_LEASE_S,
                                 max_attempts: int = JOB_MAX_ATTEMPTS) -> list[tuple[int, int, dict]]:
        return await self.job_claim("capture", claimed_by, limit, lease_s=stale_claim_s,
                                    min_age_s=min_age_s, max_attempts=max_attempts)

    async def work_event_capture_batch(self, events: List[Dict[str, Any]]) -> int:
        """Insert each event; a replayed (owner, session_id, source_event_id)
        is a silent no-op (ON CONFLICT DO NOTHING), not an error -- retrying
        the same durable job must never duplicate captured events. Returns
        the count of rows actually inserted (new, not replayed)."""
        if not events:
            return 0
        inserted = 0
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                for event in events:
                    row = await conn.fetchrow(
                        "INSERT INTO work_event "
                        "(owner, session_id, span_id, source_event_id, tool, status_code, "
                        " summary, content_hash, refs) "
                        "VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9::jsonb) "
                        "ON CONFLICT (owner, session_id, source_event_id) DO NOTHING "
                        "RETURNING id",
                        event["owner"], event["session_id"], event.get("span_id"),
                        event["source_event_id"], event["tool"], event.get("status_code"),
                        event["summary"], event["content_hash"],
                        json.dumps(event.get("refs") or {}),
                    )
                    if row is not None:
                        inserted += 1
        return inserted

    async def retract_work_item(self, owner: str, topic_key: str) -> bool:
        """Spec 5 T5.4: an explicit, separate USER operation -- never
        inferred from conversation text by the rules/model extractor
        (see work_status.py: a phrase that merely LOOKS like a retraction
        classifies as 'abandoned', not 'retracted'). Marks the current
        item 'retracted' and restores its predecessor as current if one
        exists, clearing the predecessor's own superseded_by so it is
        genuinely current again, not still pointing forward. Returns
        False (a no-op) when the topic has no current item at all.

        T5.7 (documented 2026-11-21, no code change): this never touches
        the retracted item's work_artifact rows. They are never
        re-verified once their parent item is retracted, so a retracted
        item's content_hash/exists_now stays frozen at whatever it was
        at the last real verification -- even if the underlying file
        changes afterward. A retracted item's artifact hashes are a
        historical record, not a live guarantee."""
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute(
                    "SELECT pg_advisory_xact_lock(hashtextextended($1, 0))",
                    f"work_item_current|{owner}|{topic_key}",
                )
                current = await conn.fetchrow(
                    "SELECT work_item_id FROM work_item_current WHERE owner = $1 AND topic_key = $2",
                    owner, topic_key,
                )
                if current is None:
                    return False
                current_id = int(current["work_item_id"])
                await conn.execute(
                    "UPDATE work_item SET status = 'retracted' WHERE id = $1 AND owner = $2",
                    current_id, owner,
                )
                predecessor = await conn.fetchrow(
                    "SELECT id FROM work_item WHERE owner = $1 AND superseded_by = $2",
                    owner, current_id,
                )
                if predecessor is not None:
                    predecessor_id = int(predecessor["id"])
                    await conn.execute(
                        "UPDATE work_item SET superseded_by = NULL WHERE id = $1 AND owner = $2",
                        predecessor_id, owner,
                    )
                    await conn.execute(
                        "UPDATE work_item_current SET work_item_id = $1 "
                        "WHERE owner = $2 AND topic_key = $3",
                        predecessor_id, owner, topic_key,
                    )
                else:
                    await conn.execute(
                        "DELETE FROM work_item_current WHERE owner = $1 AND topic_key = $2",
                        owner, topic_key,
                    )
        return True

    async def verify_work_artifacts(
        self, owner: str, work_item_id: int, repo_roots: list,
        hmac_key: Optional[bytes] = None,
    ) -> tuple:
        """Spec 5 T5.5: verify every work_artifact row for this item
        against the allowlisted repo_roots, using work_artifact_verify's
        real, local, network-free checks. Returns (verified, skipped)
        counts. An unverifiable artifact (checked=False) is left
        exactly as-is -- kept in the table, exists_now/content_hash/
        verified_at untouched -- never dropped and never written as
        passed. hmac_key gates file content_hash exactly like
        work_event's -- no key, no hash, never an unkeyed fallback."""
        from ._work_artifact_verify import verify_one_artifact

        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT id, kind, ref, repo FROM work_artifact "
                "WHERE owner = $1 AND work_item_id = $2",
                owner, work_item_id,
            )
            verified = 0
            skipped = 0
            for row in rows:
                checked, exists_now, content_hash = verify_one_artifact(
                    kind=row["kind"], ref=row["ref"], repo=row["repo"], repo_roots=repo_roots,
                    hmac_key=hmac_key,
                )
                if not checked:
                    skipped += 1
                    continue
                await conn.execute(
                    "UPDATE work_artifact SET exists_now = $1, content_hash = $2, "
                    "verified_at = now() WHERE id = $3 AND owner = $4",
                    exists_now, content_hash, int(row["id"]), owner,
                )
                verified += 1
        return verified, skipped

    async def merge_vertices_batched(
        self, items: Iterable[Tuple[str, Dict[str, Any]]], batch_size: int = 50
    ) -> List[Optional[str]]:
        """MERGE vertices on minimal unique key {name}; batch >=50 per txn.

        Each statement is SAVEPOINT-guarded so one failure never poisons the
        batch's transaction. Returns STRINGIFIED vertex ids (None on failure).
        """
        results: List[Optional[str]] = []
        items = list(items)
        graph = self.graph_name

        for start in range(0, len(items), batch_size):
            chunk_items = items[start : start + batch_size]
            async with self.pool.acquire() as conn:
                await self.load_age(conn)
                try:
                    async with conn.transaction():
                        for idx, (label, props) in enumerate(chunk_items):
                            sp = _savepoint_name("merge_v", idx)
                            await conn.execute(f"SAVEPOINT {sp}")
                            try:
                                name = props.get("name") or props.get("path")
                                if not name:
                                    results.append(None)
                                    await conn.execute(f"RELEASE SAVEPOINT {sp}")
                                    continue
                                key_prop = "path" if "path" in props else "name"
                                non_key = {k: v for k, v in props.items() if k != key_prop}
                                # AGE 1.6 has no ON CREATE SET / ON MATCH SET.
                                # MERGE on the minimal key, then SET mutable props.
                                # weight/created_at keep the first value (coalesce).
                                # String values are agtype parameters, not inlined.
                                body, params = vertex_merge_body(
                                    label,
                                    key_prop,
                                    name,
                                    non_key,
                                    mode="assign",
                                    coalesce_keys=frozenset({"weight", "created_at"}),
                                )
                                sql, args = cypher_statement(graph, body, "id agtype", params)
                                row = await conn.fetchrow(sql, *args)
                                await conn.execute(f"RELEASE SAVEPOINT {sp}")
                                if row is not None:
                                    raw = row["id"]
                                    vid = str(raw).strip('"')
                                    try:
                                        results.append(str(int(vid)))  # stringify at boundary
                                    except ValueError:
                                        results.append(None)
                                else:
                                    results.append(None)
                            except Exception as exc:
                                try:
                                    await conn.execute(f"ROLLBACK TO SAVEPOINT {sp}")
                                except asyncpg.PostgresError:
                                    pass
                                try:
                                    await conn.execute(f"RELEASE SAVEPOINT {sp}")
                                except asyncpg.PostgresError:
                                    pass
                                logger.warning("vertex MERGE failed %s", props, exc_info=True)
                                note_graph_write_failed(exc)
                                results.append(None)
                except Exception as exc:
                    logger.warning("batch txn failed wholesale", exc_info=True)
                    # Pad only the remainder of THIS chunk (items before the txn's
                    # first failure may already have appended results).
                    expected = start + len(chunk_items)
                    missing = expected - len(results)
                    for _ in range(missing):
                        note_graph_write_failed(exc)
                    if missing:
                        results.extend([None] * missing)
        return results

    async def merge_edges_batched(
        self, edges: Iterable[Tuple[str, int, int]], batch_size: int = 50,
        edge_props: Optional[Dict[Tuple[str,int,int], Dict[str, Any]]] = None,
    ) -> int:
        """MERGE edges on (start, end, label); SAVEPOINT-guarded, batched.

        edge_props optional map (label,src,dst) -> {weight, cosine, ...}
        merged via SET e += props (AGE 1.6 MERGE then SET).
        """
        done = 0
        edges = list(edges)
        graph = self.graph_name
        for start in range(0, len(edges), batch_size):
            chunk_edges = edges[start : start + batch_size]
            async with self.pool.acquire() as conn:
                await self.load_age(conn)
                try:
                    async with conn.transaction():
                        for idx, (label, src, dst) in enumerate(chunk_edges):
                            sp = _savepoint_name("merge_e", idx)
                            await conn.execute(f"SAVEPOINT {sp}")
                            try:
                                props = (edge_props or {}).get((label, src, dst), {})
                                body, params = edge_merge_body(label, src, dst, props)
                                sql, args = cypher_statement(graph, body, "id agtype", params)
                                row = await conn.fetchrow(sql, *args)
                                await conn.execute(f"RELEASE SAVEPOINT {sp}")
                                if row is not None:
                                    done += 1
                            except Exception as exc:
                                try:
                                    await conn.execute(f"ROLLBACK TO SAVEPOINT {sp}")
                                except asyncpg.PostgresError:
                                    pass
                                try:
                                    await conn.execute(f"RELEASE SAVEPOINT {sp}")
                                except asyncpg.PostgresError:
                                    pass
                                logger.warning("edge MERGE failed", exc_info=True)
                                note_graph_write_failed(exc)
                except Exception as exc:
                    logger.warning("edge batch txn failed", exc_info=True)
                    note_graph_write_failed(exc)
        return done

    async def delete_spans(self, owner: str, span_ids: Sequence[int]) -> int:
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                return await delete_spans_on_conn(conn, owner, span_ids)

    async def librarian_health(self) -> Dict[str, int]:
        """Librarian-scoped health counts — file-backed rows only (issue #17).

        The naive query ``WHERE metadata->>'hash' IS NULL`` false-positives on
        user prefs written via the generic memory tool (no file_path, no hash
        by design — e.g. ids 1799-1801). Correct scope is file-backed only:

            WHERE metadata->>'file_path' IS NOT NULL
              AND (metadata->>'hash' IS NULL OR metadata->>'doc_type' IS NULL)

        Returns ``{"total_file_backed": N, "missing_hash": H, "missing_doc_type": D}``.
        Callers should assert H==0 and D==0; user prefs are excluded by design.
        """
        async with self.pool.acquire() as conn:
            total = await conn.fetchval(
                "SELECT count(*) FROM memory_entries WHERE metadata->>'file_path' IS NOT NULL"
            )
            missing_hash = await conn.fetchval(
                "SELECT count(*) FROM memory_entries WHERE metadata->>'file_path' IS NOT NULL AND metadata->>'hash' IS NULL"
            )
            missing_doc = await conn.fetchval(
                "SELECT count(*) FROM memory_entries WHERE metadata->>'file_path' IS NOT NULL AND metadata->>'doc_type' IS NULL"
            )
            return {
                "total_file_backed": int(total or 0),
                "missing_hash": int(missing_hash or 0),
                "missing_doc_type": int(missing_doc or 0),
            }

# --- CAP-031 Part 2: quantity aggregate store reads (identical bodies) -------
# Raw turn text is read in memory only by the latest/date_diff paths below;
# nothing is stored or logged.

_ITEM_MATCH = "string_to_array(item_canon, ' ') && $2::text[]"


_CANDIDATES = (
    "SELECT span_id, item_canon, summary, count_value, amount, unit, mention, event_date, event_time, "
    "string_to_array(item_canon, ' ') && $2::text[] AS item_hit "
    "FROM quantity_span WHERE owner = $1 AND state = 'live' AND {unit_sql} "
    "AND (string_to_array(item_canon, ' ') && $2::text[] "
    "OR regexp_split_to_array(lower(summary), '[^a-z0-9]+') && $2::text[]) "
    "ORDER BY event_time, id")


_UNIT_SQL = {
    "count": "count_value IS NOT NULL",
    "money": "unit = 'usd' AND currency = 'USD' AND amount IS NOT NULL",
    "duration": "unit IN ('minute', 'hour', 'day', 'week') AND amount IS NOT NULL",
}


_TURN_K = 12


_INSERT_EVENT = """
INSERT INTO quantity_span (owner, span_id, session_id, slice_start, item_canon, count_value, amount,
                           unit, currency, event_date, summary, slice_hash, extractor,
                           extractor_version, event_time, mention)
VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15, $16)
ON CONFLICT DO NOTHING
RETURNING id
"""


async def write_quantities_on_conn(conn, span_id: int, rows: Sequence[dict], *,
                                   extractor: str = QUANTITY_EXTRACTOR,
                                   version: str = QUANTITY_RULES_VERSION,
                                   seg_start: Optional[int] = None,
                                   seg_end: Optional[int] = None) -> dict[str, int]:
    """Write one span's quantities on the caller's transaction. Returns counts only (no text).

    Event rows go to quantity_span (idempotent under uq_quantity_span_event).
    Older-version live rows of the same span and extractor are withdrawn first
    (re-extraction supersedes, v0.5.1 section 5.2.5). State rows become claims
    on the attribute entity with the amount_is / count_is functional verbs.
    Only user turns write anything.
    """
    out = {"added": 0, "withdrawn": 0, "states": 0}
    info = await span_info(conn, span_id)
    if info.role != "user":
        return out
    status = await conn.execute(
        "UPDATE quantity_span SET state = 'withdrawn' WHERE owner = $1 AND span_id = $2 "
        "AND extractor = $3 AND extractor_version <> $4 AND state = 'live'",
        info.owner, int(span_id), extractor, version)
    out["withdrawn"] = int(str(status).split()[-1])
    base = int(seg_start or 0)
    for r in rows:
        if r.get("kind") != "event":
            continue
        new_id = await conn.fetchval(
            _INSERT_EVENT, info.owner, int(span_id), info.session_id, base + int(r["slice_start"]),
            r["item_canon"], r.get("count_value"), r.get("amount"), r.get("unit"), r.get("currency"),
            r.get("event_date"), r["summary"], r["slice_hash"], extractor, version, info.ts,
            r.get("mention") or "event")
        if new_id is not None:
            out["added"] += 1
    states = [{"subject": r["subject"], "verb": r["verb"], "object": r["object"], "polarity": "positive"}
              for r in rows if r.get("kind") == "state"]
    if states:
        ids = await record_rule_claims_on_conn(conn, span_id, states, RULES_EXTRACTOR, RULES_VERSION,
                                               seg_start=seg_start, seg_end=seg_end)
        out["states"] = len(ids)
    return out


async def _matched_rows(conn, owner: str, query: AggregateQuery, unit_class: str) -> list[dict]:
    """Candidate rows share a token with the question; select_rows keeps the ones that name one of
    its items, collapses restatements, and returns [] when the total would be partial (Sprint 4b)."""
    rows = await conn.fetch(_CANDIDATES.format(unit_sql=_UNIT_SQL[unit_class]), owner, candidate_tokens(query))
    return select_rows(query, [dict(r) for r in rows])


def _empty(query: AggregateQuery, unit: Optional[str]) -> AggregateResult:
    return AggregateResult(route=query.route, item=query.item, value=None, unit=unit, rows=0)


def _as_date(d: Any, ts: Any) -> Optional[date]:
    if d is not None:
        return d
    if isinstance(ts, datetime):
        return ts.astimezone(timezone.utc).date()
    return None


async def aggregate_quantities_on_conn(conn, owner: str, query: AggregateQuery) -> AggregateResult:
    """One owner-scoped aggregate over live rows. A miss is an empty result, never a zero."""
    route = query.route
    tokens = list(query.item_tokens)
    if route == "count":
        if not tokens:
            return _empty(query, "count")
        kept = await _matched_rows(conn, owner, query, "count")
        return _sum_result(query, kept, "count", lambda r: r["count_value"])
    if route == "sum" and query.unit_class == "money":
        if not tokens:
            return _empty(query, "usd")
        kept = await _matched_rows(conn, owner, query, "money")
        return _sum_result(query, kept, "usd", lambda r: r["amount"])
    if route == "sum" and query.unit_class == "duration":
        target = query.target_unit or "hour"
        if not tokens:
            return _empty(query, target)
        kept = await _matched_rows(conn, owner, query, "duration")
        if not kept:
            return _empty(query, target)
        if query.target_unit is None:
            # "how long ... in total" names no unit: report in the largest unit the rows used.
            target = max((r["unit"] for r in kept), key=lambda u: MINUTES_PER[u])
        minutes = _sum_result(query, kept, target, lambda r: r["amount"] * MINUTES_PER[r["unit"]])
        if minutes.value is None:
            return minutes
        return AggregateResult(route, query.item, minutes.value / MINUTES_PER[target], target, minutes.rows,
                               minutes.span_ids)
    if route == "date_diff":
        target = query.target_unit or "day"
        if len(query.items) != 2 or not all(query.items):
            return _empty(query, target)
        found = []
        for item in query.items:
            r = await conn.fetchrow(
                f"SELECT span_id, event_date, event_time FROM quantity_span WHERE owner = $1 AND state = 'live' "
                f"AND {_ITEM_MATCH} ORDER BY COALESCE(event_date, event_time::date), id LIMIT 1",
                owner, list(item))
            if r is None:
                return _empty(query, target)
            found.append((int(r["span_id"]), _as_date(r["event_date"], r["event_time"])))
        (s1, d1), (s2, d2) = found
        if d1 is None or d2 is None:
            return _empty(query, target)
        value, unit = date_diff_value(d1, d2, target, same_turn=s1 == s2)
        if not value:
            return _empty(query, unit)
        return AggregateResult(route, query.item, value, unit, 2, (s1, s2))
    if route == "latest":
        if not tokens:
            return _empty(query, None)
        verbs = ["amount_is"] if query.unit_class == "money" else ["count_is", "amount_is"]
        r = await conn.fetchrow(
            "SELECT c.amount, c.unit, c.span_id, e.name_norm, cv.ts FROM claims c JOIN entity e "
            "ON e.owner = c.owner AND e.id = c.subject_id LEFT JOIN conversations cv ON cv.id = c.span_id "
            "WHERE c.owner = $1 AND c.verb = ANY($3::text[]) AND c.status = 'grounded' "
            "AND c.valid_to IS NULL AND c.amount IS NOT NULL "
            "AND string_to_array(e.name_norm, ' ') && $2::text[] "
            "ORDER BY c.valid_from DESC NULLS LAST, c.claim_id DESC LIMIT 1", owner, tokens, verbs)
        if r is None:
            return _empty(query, None)
        if r["unit"] == "count" and r["ts"] is not None:
            # Sprint 4c: a later turn that restates the count supersedes a stale claim; an unclear
            # later number holds the line back (spec decision 27). Turn text is read, never stored.
            later = await _later_turns_naming(conn, owner, r["name_norm"], r["ts"])
            decision, value, idx = newer_state_value(r["name_norm"], r["amount"], [t["content"] for t in later])
            if decision == "abstain":
                return _empty(query, None)
            if decision == "replace" and idx is not None:
                return AggregateResult(route, query.item, value, "count", 1, (int(later[idx]["id"]),))
        return AggregateResult(route, query.item, r["amount"], r["unit"], 1, (int(r["span_id"]),))
    return _empty(query, None)


_LATER_TURNS = (
    "SELECT id, content FROM conversations WHERE agent_identity = $1 AND role = 'user' AND ts > $2 "
    "AND content ~* $3 ORDER BY ts DESC, id DESC LIMIT 50")


async def _later_turns_naming(conn, owner: str, subject: str, after) -> list:
    words = [t for t in normalize_surface(subject or "").split() if t]
    if not words:
        return []
    variants = token_variants([words[-1]])
    pattern = "\\m(?:" + "|".join(sorted(variants, key=len, reverse=True)) + ")\\M"
    return list(await conn.fetch(_LATER_TURNS, owner, after, pattern))


def _sum_result(query: AggregateQuery, kept: list[dict], unit: str, value_of) -> AggregateResult:
    if not kept:
        return _empty(query, unit)
    total = sum((Decimal(value_of(r)) for r in kept), Decimal(0))
    spans = tuple(dict.fromkeys(int(r["span_id"]) for r in kept))
    return AggregateResult(query.route, query.item, total, unit, len(kept), spans)


async def date_diff_from_turns_on_conn(conn, owner: str, query: AggregateQuery,
                                       vec_literals: Sequence[str]) -> AggregateResult:
    """date_diff from the two named events' own turns (spec 3.4), not only turns with a number.

    For each event phrase: owner-scoped ANN over that owner's user turns (top 12), then the
    candidate that shares the most event tokens (at least one; ties keep the nearer turn). Its
    date is a date phrase in the sentence naming the event, else the turn's timestamp. Turn
    text is read in memory only; nothing is stored or logged.
    """
    target = query.target_unit or "day"
    if len(query.items) != 2 or len(vec_literals) != 2:
        return _empty(query, target)
    found: list[tuple[int, date]] = []
    async with conn.transaction():
        await conn.execute("SET LOCAL hnsw.ef_search = 100")
        await conn.execute("SET LOCAL hnsw.iterative_scan = relaxed_order")
        for tokens, vec in zip(query.items, vec_literals):
            rows = await conn.fetch(
                "SELECT id, content, ts FROM conversations WHERE agent_identity = $1 AND role = 'user' "
                "AND embedding IS NOT NULL ORDER BY embedding <=> $2::vector LIMIT $3", owner, vec, _TURN_K)
            wanted = set(tokens)
            best, best_score = None, 0
            for r in rows:
                score = len({_stem(t) for t in wanted & set(normalize_surface(r["content"] or "").split())})
                if score > best_score:
                    best, best_score = r, score
            if best is None:
                return _empty(query, target)
            ts = best["ts"]
            anchor = ts if isinstance(ts, datetime) else datetime.now(timezone.utc)
            found.append((int(best["id"]), event_date_from_turn(best["content"] or "", tokens, anchor=anchor)))
    (s1, d1), (s2, d2) = found
    value, unit = date_diff_value(d1, d2, target, same_turn=s1 == s2)
    if not value:
        return _empty(query, unit)
    return AggregateResult(query.route, query.item, value, unit, 2, (s1, s2))
