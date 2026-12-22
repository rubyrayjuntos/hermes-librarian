"""Private core storage context and extracted vector/lexical operations (#334).

The SQL, dimension guard, dedupe, ANN and owner-scoped lexical (CAP-027)
paths come from the existing Store.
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

