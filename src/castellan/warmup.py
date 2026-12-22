"""Private model/database warm-up extracted from the legacy provider (#334).

Owns only the existing query warm-up and DB probe. Lifecycle/authority bind
the owner before calling this code; no public retrieval or readiness API.
The embedded v0.1 storage-only open path remains model-free.
"""
from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Callable

from .config import CastellanConfig, SecretStr
from .embedding import get_shared_embedder, vec_to_literal
from .storage import _StorageContext

logger = logging.getLogger(__name__)

# Existing provider's hung-load cap; the load overlaps database initialization.
EMBED_WARMUP_JOIN_S = 15.0
DB_INIT_TIMEOUT_S = 8.0  # legacy initialize's _ainit deadline


@dataclass(frozen=True)
class _WarmupSettings:
    """Resolved trusted configuration, not a host config resolver."""

    cache_dir: str
    embed_url: str = field(default="", repr=False)
    embed_key: SecretStr = field(default_factory=lambda: SecretStr("ollama"), repr=False)
    vector_k: int = 12


class _PrefetchWarmup:
    """One resource's existing model and scoped DB warm-up sequence."""

    def __init__(
        self, config: CastellanConfig, settings: _WarmupSettings,
        owner: str, reauthorize: Callable[[], int],
    ):
        self.embedder = get_shared_embedder(
            url=settings.embed_url, model=config.embed_model, dim=config.embed_dim,
            cache_dir=settings.cache_dir, api_key=settings.embed_key.reveal(),
        )
        self._owner = owner
        self._reauthorize = reauthorize
        self._vector_k = settings.vector_k
        self._embed_warm_task: asyncio.Task | None = None
        self._join_task: asyncio.Task | None = None
        self._warmup_vec: list | None = None
        self._warmup_embed_s = 0.0
        self.warmup_timing: dict[str, float] = {}
        # Observable stage facts, not an assertion that the whole service is ready.
        self.model_ready = False
        self.connection_ready = False
        self.search_ready = False
        self.timed_out = False
        self.embed_started_at: float | None = None
        self.embed_finished_at: float | None = None
        self.storage_started_at: float | None = None
        self.storage_ready_at: float | None = None

    async def _astart_embed_warm(self) -> None:
        """Queue the embedder load. Returns before the load finishes."""
        task = self._embed_warm_task
        if task is None or task.done():
            self._embed_warm_task = asyncio.create_task(self._awarm_embedder())

    async def _awarm_embedder(self) -> None:
        t0 = time.perf_counter()
        self.embed_started_at = t0
        vec = None
        try:
            vec = await self.embedder.embed_text("warmup", as_query=True)
            if vec is None:
                logger.warning("embedding warmup produced no vector")
        except Exception as exc:
            logger.warning("embedding warmup failed (%s)", type(exc).__name__)
        self._warmup_vec = vec
        self.model_ready = vec is not None
        self.embed_finished_at = time.perf_counter()
        self._warmup_embed_s = self.embed_finished_at - t0

    async def _awarm_db(self, store: _StorageContext) -> None:
        """Open a pool connection and run one vector probe before first prefetch."""
        try:
            async with store.pool.acquire() as conn:
                await conn.fetchval("SELECT 1")
            self.connection_ready = True
        except Exception as exc:
            logger.warning("connection warmup failed (%s)", type(exc).__name__)
        vec = self._warmup_vec
        if vec:
            # A join that finishes after a fail-open deadline still checks the
            # current grant immediately before its owner-scoped query.
            self._reauthorize()
            try:
                # Existing search, discard results; never disclose warm-up hits.
                await store.vector_search(
                    vec_to_literal(vec),
                    int(self._vector_k),
                    agent_identity=self._owner,
                )
                self.search_ready = True
            except Exception as exc:
                logger.warning("search warmup failed (%s)", type(exc).__name__)

    async def _awarm_prefetch(self, store: _StorageContext) -> None:
        """Finish the in-flight embed load, then warm connection and one search."""
        t0 = time.perf_counter()
        task = self._embed_warm_task
        if task is None:
            task = asyncio.create_task(self._awarm_embedder())
            self._embed_warm_task = task
        try:
            await task
        except Exception as exc:
            logger.warning("embedding warmup failed (%s)", type(exc).__name__)
        db_t = time.perf_counter()
        await self._awarm_db(store)
        db_s = time.perf_counter() - db_t
        self.warmup_timing = {
            "embed_s": float(self._warmup_embed_s),
            "db_s": db_s,
            "blocked_s": time.perf_counter() - t0,
        }
        logger.info(
            "castellan warmup embed_s=%.3f db_s=%.3f blocked_s=%.3f",
            self.warmup_timing["embed_s"],
            self.warmup_timing["db_s"],
            self.warmup_timing["blocked_s"],
        )

    async def finish(self, store: _StorageContext) -> None:
        # Legacy _run uses Future.result(timeout), leaving the in-flight work
        # running after timeout. Shield preserves that fail-open behavior.
        self._join_task = asyncio.create_task(self._awarm_prefetch(store))
        try:
            await asyncio.wait_for(asyncio.shield(self._join_task), EMBED_WARMUP_JOIN_S)
        except asyncio.TimeoutError:
            self.timed_out = True
            logger.warning("prefetch warmup timed out")
        except Exception as exc:
            logger.warning("prefetch warmup failed (%s)", type(exc).__name__)

    async def close(self, timeout_s: float) -> None:
        # Cancel and observe owned async work before releasing the pool. A
        # native ONNX load already dispatched to a thread can still complete
        # into the process-wide cache; never assert native thread termination.
        tasks = [t for t in (self._join_task, self._embed_warm_task) if t is not None]
        for task in tasks:
            if not task.done():
                task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        client = self.embedder.client
        if client is not None:
            # HTTP clients are not shared; local ONNX remains process-cached.
            try:
                await asyncio.wait_for(client.close(), timeout_s)
            except Exception as exc:
                logger.warning("embedding client close failed (%s)", type(exc).__name__)
