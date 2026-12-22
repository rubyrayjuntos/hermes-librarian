"""Private core storage context and extracted vector/lexical/claim operations (#334).

The SQL, dimension guard, dedupe, ANN, owner-scoped lexical (CAP-027) and
owner-scoped claim read (CAP-028) paths come from the existing Store.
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
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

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


@dataclass(frozen=True)
class _StorageContext:
    pool: Any
    graph_name: str
    embed_model: str
    embed_dim: int
    hnsw_ef_search: int

    def __post_init__(self) -> None:
        object.__setattr__(self, "graph_name", validate_graph_name(self.graph_name))
        object.__setattr__(self, "embed_dim", int(self.embed_dim))
        object.__setattr__(self, "hnsw_ef_search", clamp_hnsw_ef_search(self.hnsw_ef_search))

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
