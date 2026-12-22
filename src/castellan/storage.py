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
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional

from ._entities import normalize_surface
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
class _StorageContext(_StoreMergeMixin):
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

    async def load_age(self, conn) -> None:
        await conn.execute("LOAD 'age';")
        await conn.execute("SET search_path = ag_catalog, public;")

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
