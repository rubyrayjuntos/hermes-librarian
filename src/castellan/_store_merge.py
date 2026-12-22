"""Batched AGE MERGE (vertices/edges) — SAVEPOINT per statement (#334, PR 4b).

Core extraction of legacy ``hermes_librarian.store_merge.StoreMergeMixin``;
method bodies identical modulo the graph-write-failure ledger hook: legacy
records failures on the process-local write-outcome ledger (stewardship,
PR 5), so core exposes ``_graph_write_failed_hook`` for the host/adapter to
supply that recording. Default is no recording; failures still return
None/counts exactly as legacy. The mixin expects ``pool``, ``graph_name``
and ``load_age(conn)`` from the composing storage context.
"""
from __future__ import annotations

import logging
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

import asyncpg

from ._age_cypher import (
    _savepoint_name,
    cypher_statement,
    edge_merge_body,
    vertex_merge_body,
)

logger = logging.getLogger(__name__)


class _StoreMergeMixin:
    _graph_write_failed_hook: Optional[Callable[[BaseException], None]] = None

    def _note_graph_write_failed(self, exc: BaseException) -> None:
        hook = self._graph_write_failed_hook
        if hook is not None:
            hook(exc)

    # -- Batched MERGE (>=50 statements per transaction) ------------------------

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
                                self._note_graph_write_failed(exc)
                                results.append(None)
                except Exception as exc:
                    logger.warning("batch txn failed wholesale", exc_info=True)
                    # Pad only the remainder of THIS chunk (items before the txn's
                    # first failure may already have appended results).
                    expected = start + len(chunk_items)
                    missing = expected - len(results)
                    for _ in range(missing):
                        self._note_graph_write_failed(exc)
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
                                self._note_graph_write_failed(exc)
                except Exception as exc:
                    logger.warning("edge batch txn failed", exc_info=True)
                    self._note_graph_write_failed(exc)
        return done


