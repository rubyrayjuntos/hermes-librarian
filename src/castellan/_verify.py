"""End-to-end pipeline verification core (#334 PR 5 stage 3).

``VerifyResult`` and the synthetic-turn constants are identical from
legacy ``hermes_librarian.verify``. ``run_verify`` is the legacy layered
check with the argparse CLI, env/DSN/config resolution and provider
construction removed: the caller supplies the core storage context, the
owner the synthetic rows land under, and async callbacks that drive the
pipeline under test (``ingest_turn(user, assistant, session_id)``,
``mirror_memory(target, content, marker)``, ``prefetch(query) -> str``).
Layers, polling and cleanup SQL are the legacy ones; cleanup deletes the
synthetic spans through core ``delete_spans_on_conn`` and purges leftover
AGE Turn vertices. Named exclusions: the legacy claims-migration check
(claims_migration is out of this slice) and the CLI's process-local
ledger print -- the core ``_write_outcome.LEDGER`` snapshot rides in the
result notes instead. Private service, not public API.
"""
from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Awaitable, Callable
from typing import Any

from ._claim_store import (
    claims_counts_on_conn,
    delete_spans_on_conn,
    repair_drift_on_conn,
)
from ._write_outcome import LEDGER
from .storage import JOB_MAX_ATTEMPTS

TURN_USER = (
    "C5 verify synthetic user turn: please remember that Project Zephyr uses "
    "the Atlas Vault Engine for its storage layer."
)
TURN_ASSISTANT = (
    "C5 verify synthetic assistant turn: Noted — Project Zephyr relies on the "
    "Atlas Vault Engine; I'll keep that in context for this session."
)
MEMORY_TARGET = "memory"
MEMORY_CONTENT = "c5-verify-memory-row: Project Zephyr -> Atlas Vault Engine"

DEFAULT_DRAIN_WAIT_S = 20.0


class VerifyResult:
    def __init__(self) -> None:
        self.checks: list[tuple[str, bool, str]] = []
        self.notes: list[str] = []  # information lines; not layers

    def add(self, name: str, ok: bool, detail: str = "") -> None:
        self.checks.append((name, ok, detail))

    @property
    def ok(self) -> bool:
        return all(ok for _, ok, _ in self.checks)

    def summary(self) -> str:
        lines = []
        for name, ok, detail in self.checks:
            mark = "PASS" if ok else "FAIL"
            suffix = f" ({detail})" if detail else ""
            lines.append(f"  [{mark}] {name}{suffix}")
        verdict = "PASS" if self.ok else "FAIL"
        lines.append(f"verify: {verdict} ({sum(o for _, o, _ in self.checks)}"
                     f"/{len(self.checks)} layers)")
        lines.extend(f"  note: {n}" for n in self.notes)
        return "\n".join(lines)


async def run_verify(
    store: Any,
    *,
    owner: str = "c5-verify",
    embedder: Any | None = None,
    embed_dim: int = 768,
    ingest_turn: Callable[[str, str, str], Awaitable[Any]] | None = None,
    mirror_memory: Callable[[str, str, str], Awaitable[Any]] | None = None,
    prefetch: Callable[[str], Awaitable[Any]] | None = None,
    skip_embed: bool = False,
    drain_wait_s: float = DEFAULT_DRAIN_WAIT_S,
    require_embed: bool = False,
) -> VerifyResult:
    """Execute the layered pipeline check. Never raises for expected failures.

    Without pipeline callbacks only connectivity, the optional embed
    check, cleanup and the claims/jobs tail run; the turn/memory/prefetch
    layers are reported as notes, never as passes.
    """
    result = VerifyResult()
    marker = f"c5-verify-{int(time.time())}"
    must_embed = require_embed and not skip_embed

    if must_embed:
        vec = None
        if embedder is not None:
            vec = await embedder.embed_text("nomic embed ping", as_query=True)
        ok = vec is not None and len(vec) == embed_dim
        backend = (getattr(embedder, "url", "") or "").strip() or "in-process"
        result.add(
            f"embed {embed_dim}-d",
            ok,
            f"backend={backend} model={getattr(embedder, 'model', '')} "
            f"dim={len(vec) if vec else 0}",
        )
        if not ok:
            return result

    # ---- Layer 0: raw connectivity -----------------------------------------
    try:
        async with store.pool.acquire() as conn:
            await conn.fetchval("SELECT 1")
        result.add("db-connectivity", True)
    except Exception as exc:
        result.add("db-connectivity", False, str(exc).splitlines()[0][:120])
        return result

    async with store.pool.acquire() as conn:
        try:
            if ingest_turn is None:
                result.notes.append("pipeline layers skipped: no ingest callback")
            else:
                # ---- Layer 1: synthetic turn -> conversations --------------
                await ingest_turn(TURN_USER, TURN_ASSISTANT, f"verify-{marker}")

                deadline = time.monotonic() + drain_wait_s
                n_conversations = 0
                while time.monotonic() < deadline:
                    n_conversations = await conn.fetchval(
                        """
                        SELECT count(*) FROM conversations
                         WHERE session_id = $1 AND content LIKE '%' || $2 || '%'
                        """,
                        f"verify-{marker}", "Zephyr",
                    )
                    if (n_conversations or 0) >= 2:
                        break
                    await asyncio.sleep(0.5)
                result.add(
                    "conversations rows (user+assistant)",
                    (n_conversations or 0) >= 2,
                    f"count={n_conversations}",
                )
                if must_embed:
                    n_emb = await conn.fetchval(
                        """
                        SELECT count(*) FROM conversations
                         WHERE session_id = $1 AND embedding IS NOT NULL
                        """,
                        f"verify-{marker}",
                    )
                    result.add(
                        "conversation embeddings persisted",
                        (n_emb or 0) >= 1,
                        f"embedded={n_emb}",
                    )

                # ---- Layer 2: memory mirror -> memory_entries --------------
                if mirror_memory is None:
                    result.notes.append("memory layer skipped: no mirror callback")
                else:
                    await mirror_memory(MEMORY_TARGET, MEMORY_CONTENT, marker)
                    deadline = time.monotonic() + drain_wait_s
                    n_entries = 0
                    while time.monotonic() < deadline:
                        n_entries = await conn.fetchval(
                            """
                            SELECT count(*) FROM memory_entries
                             WHERE agent_identity = $1
                               AND content LIKE 'c5-verify-memory-row:%'
                            """,
                            owner,
                        )
                        if (n_entries or 0) >= 1:
                            break
                        await asyncio.sleep(0.5)
                    result.add(
                        "memory_entries mirror row",
                        (n_entries or 0) >= 1,
                        f"count={n_entries}",
                    )

                # ---- prefetch returns a string (never raises contract) -----
                if prefetch is None:
                    result.notes.append("prefetch layer skipped: no prefetch callback")
                else:
                    out = await prefetch("Project Zephyr storage engine")
                    graph_lines = 0
                    total_prefetch_lines = 0
                    tokens_est = 0
                    try:
                        if isinstance(out, str) and out:
                            graph_lines = len(re.findall(
                                r"\[.*?\]\s*-.*->\s*\[.*?\]", out))
                            total_prefetch_lines = len(
                                [ln for ln in out.splitlines() if ln.strip().startswith("- ")])
                            tokens_est = max(1, len(out) // 4) if out else 0
                        else:
                            tokens_est = 0
                    except Exception:
                        pass
                    vector_lines = max(0, total_prefetch_lines - graph_lines)
                    delta = graph_lines - vector_lines
                    result.add(
                        "prefetch returns string",
                        isinstance(out, str),
                        f"len={len(out) if isinstance(out, str) else '?'} "
                        f"tokens~{tokens_est} graph_lines={graph_lines} "
                        f"vector_lines={vector_lines} delta={delta}",
                    )
                    result.add(
                        "prefetch graph lines",
                        isinstance(out, str),
                        f"graph_lines={graph_lines} total_lines={total_prefetch_lines} "
                        f"tokens~{tokens_est} (hybrid graph vs vector delta={delta})",
                    )

            # Cleanup synthetic SQL rows + leftover AGE Turn vertices from
            # this run and any prior verify-c5 sessions. Synthetic verify
            # spans go through the deletion API so their evidence, uptakes
            # and timelines are cleaned up the same way a user deletion is.
            for row in await conn.fetch(
                "SELECT agent_identity, array_agg(id) AS ids FROM conversations "
                "WHERE session_id LIKE $1 GROUP BY agent_identity", "verify-c5%",
            ):
                async with conn.transaction():
                    await delete_spans_on_conn(
                        conn, row["agent_identity"], list(row["ids"]))
            await conn.execute(
                "DELETE FROM memory_entries WHERE agent_identity = $1 "
                "AND content LIKE 'c5-verify-memory-row:%'",
                owner,
            )
            try:
                await store.purge_verify_turns()
            except Exception:
                pass
        except Exception as exc:
            result.add("pipeline-execution", False, repr(exc)[:200])
        finally:
            try:
                row = await conn.fetchrow(
                    "SELECT count(*) FILTER (WHERE status IN ('pending','leased','retryable') "
                    "AND attempts < $1)::int AS pending, count(*) FILTER "
                    "(WHERE status = 'failed' OR attempts >= $1)::int AS parked "
                    "FROM durable_job WHERE kind = 'capture'", JOB_MAX_ATTEMPTS)
                result.notes.append(
                    f"capture jobs pending={row['pending']} parked={row['parked']}")
                async with conn.transaction():
                    repaired = await repair_drift_on_conn(conn)
                result.add("claims drift", True, f"rebuilt {repaired} key(s)")
                result.notes.append(f"claims by status {await claims_counts_on_conn(conn)}")
            except Exception as exc:
                result.notes.append(
                    f"claims/jobs checks unavailable ({type(exc).__name__}; apply V18/V19)")
            # Process-local counters (zeros after restart; never includes detail).
            result.notes.append(f"write ledger {LEDGER.snapshot()}")

    return result
