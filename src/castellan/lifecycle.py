"""Embedded open/close for Castellan Core (async-first, asyncpg).

Order of checks on open, each before the next:
  1. contract version, 2. nonblank principal/owner/scope, 3. authority (no storage touched),
  4. pool creation, 5. required-migration and embed-column verification.
Any failure after step 4 releases the pool. Public v0.1 open never applies migrations or
loads models. Private semantic runtime also owns the existing model/prefetch warm-up.
"""
from __future__ import annotations

import asyncio
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from typing import AsyncIterator

from ._decision_log import DecisionSink, Pseudonymizer
from ._ingest import WriteEngine, _IngestSettings
from ._prefetch import _PrefetchSettings
from ._stewardship import _StewardshipSettings
from .authority import AccessContext, AuthorityPolicy, Subject
from .config import CastellanConfig
from .embedding import Embedder, get_shared_embedder, is_local_embed_url
from .errors import (
    ConfigError,
    HandleClosed,
    InvalidRequest,
    SchemaNotReady,
    StorageUnavailable,
    UnsupportedVersion,
)
from .schema import missing_required, require_embed_version_columns
from .storage import _StorageContext
from .warmup import DB_INIT_TIMEOUT_S, _PrefetchWarmup, _WarmupSettings

SUPPORTED_VERSIONS: tuple[str, ...] = ("0.1",)

_OPEN = "open"
_CLOSED = "closed"


@dataclass(frozen=True)
class CloseResult:
    """Typed close outcome (CAP-044). ``complete`` only when drain joined,
    extraction stopped, sink closed and pool released; otherwise
    ``incomplete`` and close may be retried. Settled/complete here says
    nothing about extraction completeness beyond the stop outcome."""

    status: str  # complete | incomplete
    drain_joined: bool = False
    extraction_joined: bool = True
    sink_closed: bool = True
    pool_released: bool = False
    pending_writes: int = 0



class _EmbedderUnavailable(RuntimeError):
    """Embedding was requested but no embedder is configured on the handle."""


class CastellanHandle:
    """Opaque handle bound to one authorized context. Not constructed by callers.

    Retrieval settings are bound at open (``prefetch_settings``; legacy
    defaults when omitted) and never widened per call. The embedder is
    created lazily on first embedding-dependent operation, so public open
    stays model-free.
    """

    __slots__ = ("_close_result", "_config", "_context", "_decision_sink",
                 "_drain_outcome", "_embedder", "_extraction_engine",
                 "_ingest_settings", "_policy", "_pool",
                 "_prefetch_settings", "_prefetch_timeouts", "_shadow_busy",
                 "_shadow_secret", "_state", "_stewardship_settings",
                 "_store", "_write_engine")

    def __init__(
        self,
        context: AccessContext,
        policy: AuthorityPolicy,
        store: _StorageContext,
        *,
        config: CastellanConfig | None = None,
        prefetch_settings: _PrefetchSettings | None = None,
        ingest_settings: _IngestSettings | None = None,
        stewardship_settings: _StewardshipSettings | None = None,
        decision_sink: DecisionSink | None = None,
        shadow_secret: bytes | None = None,
        pool=None,
    ) -> None:
        if prefetch_settings is not None and not isinstance(
                prefetch_settings, _PrefetchSettings):
            raise ConfigError("prefetch_settings must be a _PrefetchSettings")
        if ingest_settings is not None and not isinstance(
                ingest_settings, _IngestSettings):
            raise ConfigError("ingest_settings must be a _IngestSettings")
        self._context = context
        self._policy = policy
        self._store: _StorageContext | None = store
        self._state = _OPEN
        self._config = config
        self._prefetch_settings = prefetch_settings or _PrefetchSettings()
        self._embedder: Embedder | None = None
        self._prefetch_timeouts = 0
        self._ingest_settings = ingest_settings or _IngestSettings()
        self._write_engine: WriteEngine | None = None
        if stewardship_settings is not None and not isinstance(
                stewardship_settings, _StewardshipSettings):
            raise ConfigError(
                "stewardship_settings must be a _StewardshipSettings")
        self._stewardship_settings = stewardship_settings or _StewardshipSettings()
        self._decision_sink = decision_sink
        self._shadow_secret = shadow_secret
        self._shadow_busy = False
        self._pool = pool
        self._extraction_engine = None
        self._drain_outcome: bool | None = None
        self._close_result: CloseResult | None = None

    def _get_embedder(self) -> Embedder:
        """Lazily create the shared embedder from the bound config.

        Raises _EmbedderUnavailable when embedding is not configured
        (no config, or in-process embedding without an explicit cache
        directory); callers degrade honestly rather than guessing a
        host path.
        """
        if self._embedder is not None:
            return self._embedder
        config = self._config
        if config is None:
            raise _EmbedderUnavailable("no embedder configured on this handle")
        if is_local_embed_url(config.embed_url) and not config.embed_cache_dir:
            raise _EmbedderUnavailable(
                "in-process embedding requires config.embed_cache_dir")
        self._embedder = get_shared_embedder(
            url=config.embed_url,
            model=config.embed_model,
            dim=config.embed_dim,
            cache_dir=config.embed_cache_dir,
            api_key=config.embed_key.reveal(),
        )
        return self._embedder

    def _get_write_engine(self) -> WriteEngine:
        """Lazily create the ingestion engine (owner from handle).

        Embedder is the handle's lazy shared embedder when configured;
        otherwise the engine commits NULL-vector rows honestly.
        """
        if self._write_engine is None:
            try:
                embedder = self._get_embedder()
            except _EmbedderUnavailable:
                embedder = None
            self._write_engine = WriteEngine(
                self._store, embedder, self.owner, self._ingest_settings)
        return self._write_engine

    @property
    def version(self) -> str:
        return self._context.version

    @property
    def principal(self) -> str:
        return self._context.principal

    @property
    def owner(self) -> str:
        return self._context.owner

    @property
    def scope(self) -> str:
        return self._context.scope

    @property
    def is_open(self) -> bool:
        return self._state == _OPEN

    async def revalidate(self, caller: Subject) -> int:
        """Lifecycle probe: re-evaluate current authority for this caller. Not a memory operation."""
        if self._state != _OPEN:
            raise HandleClosed("handle is closed")
        return self._policy.reauthorize(self._context, caller)

    def _decide(self, action: str, *, meta: dict | None = None) -> None:
        """Intrinsic decision emit; no-op off, never raises, no content."""
        sink = self._decision_sink
        if sink is None:
            return
        try:
            sink.emit(self.owner, action, None, meta)
        except Exception:
            pass

    async def close(self, deadline_s: float = 5.0) -> CloseResult:
        """Retryable close in legacy order: write drain (decided once),
        extraction stop, sink aclose, pool release. Thread/loop ownership
        stays host-side. Incomplete close may be retried; a complete
        close is idempotent."""
        if self._close_result is not None and \
                self._close_result.status == "complete":
            return self._close_result
        deadline = time.monotonic() + max(0.0, float(deadline_s))
        def remaining() -> float:
            return max(0.0, deadline - time.monotonic())
        if self._drain_outcome is None:
            joined = True
            if self._write_engine is not None:
                try:
                    result = await self._write_engine.stop(remaining())
                    joined = bool(result.joined)
                except Exception:
                    joined = False
            self._drain_outcome = joined
        extraction_joined = True
        if self._extraction_engine is not None:
            try:
                extraction_joined = bool(
                    await self._extraction_engine.stop(remaining()))
            except Exception:
                extraction_joined = False
        sink_closed = True
        if self._decision_sink is not None:
            try:
                await self._decision_sink.aclose(remaining())
            except Exception:
                sink_closed = False
        pool_released = True
        if self._pool is not None:
            try:
                await _release_pool(self._pool, remaining())
                self._pool = None
            except Exception:
                pool_released = False
        complete = bool(self._drain_outcome and extraction_joined
                        and sink_closed and pool_released)
        pending = (self._write_engine.pending
                   if self._write_engine is not None else 0)
        self._close_result = CloseResult(
            status="complete" if complete else "incomplete",
            drain_joined=bool(self._drain_outcome),
            extraction_joined=extraction_joined,
            sink_closed=sink_closed,
            pool_released=pool_released,
            pending_writes=pending)
        if complete:
            self._invalidate()
        return self._close_result

    def _invalidate(self) -> None:
        self._state = _CLOSED
        self._store = None
        self._embedder = None
        self._write_engine = None
        self._decision_sink = None
        self._extraction_engine = None
        self._pool = None

    def __repr__(self) -> str:
        return f"<CastellanHandle version={self.version!r} owner={self.owner!r} scope={self.scope!r} open={self.is_open}>"


async def _open_pool(config: CastellanConfig):
    import asyncpg

    failure = None
    pool = None
    try:
        pool = await asyncio.wait_for(
            asyncpg.create_pool(
                host=config.host,
                port=config.port,
                user=config.user,
                password=config.password.reveal(),
                database=config.database,
                min_size=1,
                max_size=2,
                server_settings={"application_name": config.application_name},
                command_timeout=config.open_timeout_s,
            ),
            timeout=config.open_timeout_s,
        )
    except asyncio.TimeoutError:
        failure = "deadline exceeded"
    except Exception as exc:  # driver messages may echo parameters; keep only the type name
        failure = type(exc).__name__
    if failure is not None:
        raise StorageUnavailable(f"could not open storage ({failure})")
    return pool


async def _verify_schema(pool, store: _StorageContext) -> None:
    failure = None
    rows = []
    try:
        async with pool.acquire() as conn:
            rows = await conn.fetch("SELECT version FROM migration_history")
    except Exception as exc:
        failure = type(exc).__name__
    if failure is not None:
        raise SchemaNotReady(f"migration history unavailable ({failure})")
    missing = missing_required(str(r["version"]) for r in rows)
    if missing:
        raise SchemaNotReady("missing required migrations: " + ", ".join(missing))
    try:
        await require_embed_version_columns(store.pool)
    except Exception as exc:
        raise SchemaNotReady(f"embed version columns unavailable ({type(exc).__name__})")


async def _release_pool(pool, timeout_s: float) -> None:
    try:
        await asyncio.wait_for(pool.close(), timeout=timeout_s)
    except Exception:  # includes TimeoutError: fall back to a hard close
        pool.terminate()


@asynccontextmanager
async def _open_runtime(
    *,
    config: CastellanConfig,
    policy: AuthorityPolicy,
    caller: Subject,
    version: str,
    principal: str,
    owner: str,
    scope: str,
    warmup: _WarmupSettings | None = None,
    prefetch_settings: _PrefetchSettings | None = None,
    ingest_settings: _IngestSettings | None = None,
    stewardship_settings: _StewardshipSettings | None = None,
    decision_key: bytes | None = None,
    shadow_secret: bytes | None = None,
) -> AsyncIterator[tuple[CastellanHandle, _PrefetchWarmup | None]]:
    """Private resource path: authorize first, then optionally warm the model."""
    if not isinstance(config, CastellanConfig):
        raise ConfigError("config must be a CastellanConfig")
    if version not in SUPPORTED_VERSIONS:
        raise UnsupportedVersion(f"unsupported version; supported: {', '.join(SUPPORTED_VERSIONS)}")
    for name, value in (("principal", principal), ("owner", owner), ("scope", scope)):
        if not isinstance(value, str) or not value.strip():
            raise InvalidRequest(f"{name} must be a nonblank string")

    context = policy.authorize(caller, principal=principal, owner=owner, scope=scope, action="open")
    context = replace(context, version=version)

    warm = None
    pool = None
    handle = None
    try:
        if warmup is not None:
            warm = _PrefetchWarmup(
                config, warmup, context.owner, lambda: policy.reauthorize(context, caller),
            )
            # Schedule before pool creation so the real model load overlaps DB init.
            await warm._astart_embed_warm()
            warm.storage_started_at = time.perf_counter()
        # The existing v0.1 path keeps its configured connect deadline.
        # Semantic startup also retains legacy initialize's bounded DB phase.
        try:
            async with asyncio.timeout(DB_INIT_TIMEOUT_S if warm is not None else None):
                pool = await _open_pool(config)
                store = _StorageContext(
                    pool,
                    graph_name=config.graph,
                    embed_model=config.embed_model,
                    embed_dim=config.embed_dim,
                    hnsw_ef_search=config.hnsw_ef_search,
                )
                await _verify_schema(pool, store)
        except TimeoutError:
            raise StorageUnavailable("could not open storage (deadline exceeded)") from None
        sink = None
        settings = stewardship_settings or _StewardshipSettings()
        if settings.decision_log and decision_key:
            # Privacy fails closed: no host-supplied key, no log. Core
            # never generates or reads key material itself.
            import asyncpg

            def _connect():
                return asyncpg.connect(
                    host=config.host, port=config.port, user=config.user,
                    password=config.password.reveal(),
                    database=config.database,
                    server_settings={
                        "application_name": config.application_name})
            try:
                sink = DecisionSink(
                    _connect, principal=principal,
                    pseudonymizer=Pseudonymizer(decision_key))
                sink.start()
            except Exception:
                sink = None
        handle = CastellanHandle(
            context, policy, store, config=config,
            prefetch_settings=prefetch_settings,
            ingest_settings=ingest_settings,
            stewardship_settings=settings,
            decision_sink=sink,
            shadow_secret=shadow_secret,
            pool=pool)
        if warm is not None:
            warm.storage_ready_at = time.perf_counter()
            await handle.revalidate(caller)
            await warm.finish(store)
            await handle.revalidate(caller)
        yield handle, warm
    finally:
        try:
            # Warm-up cancellation precedes pool release (pre-PR5 order):
            # the timed-out warm-up query must be cancelled before its
            # pool is released, or backend teardown outlives the handle.
            if warm is not None:
                await warm.close(config.close_timeout_s)
            if handle is not None:
                try:
                    await handle.close(config.close_timeout_s)
                except Exception:
                    pass
                handle._invalidate()
        finally:
            if pool is not None and (handle is None or handle._pool is not None):
                await _release_pool(pool, config.close_timeout_s)


@asynccontextmanager
async def open_castellan(
    *,
    config: CastellanConfig,
    policy: AuthorityPolicy,
    caller: Subject,
    version: str,
    principal: str,
    owner: str,
    scope: str,
    prefetch_settings: _PrefetchSettings | None = None,
    ingest_settings: _IngestSettings | None = None,
    stewardship_settings: _StewardshipSettings | None = None,
    decision_key: bytes | None = None,
    shadow_secret: bytes | None = None,
) -> AsyncIterator[CastellanHandle]:
    """Open an embedded Castellan handle for the duration of the async context.

    ``prefetch_settings`` binds retrieval settings for the handle's life
    (legacy defaults when omitted); there is no per-call widening. Open
    loads no embedding model: the embedder is created lazily on first
    prefetch/remember from the config's embed fields.

    Exiting the context invalidates the handle and releases every connection, whether or
    not the grant was revoked in the meantime.
    """
    async with _open_runtime(
        config=config, policy=policy, caller=caller, version=version,
        principal=principal, owner=owner, scope=scope,
        prefetch_settings=prefetch_settings,
        ingest_settings=ingest_settings,
        stewardship_settings=stewardship_settings,
        decision_key=decision_key,
        shadow_secret=shadow_secret,
    ) as (handle, _):
        yield handle
