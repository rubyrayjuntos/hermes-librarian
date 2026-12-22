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
from dataclasses import replace
from typing import AsyncIterator

from ._ingest import WriteEngine, _IngestSettings
from ._prefetch import _PrefetchSettings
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


class _EmbedderUnavailable(RuntimeError):
    """Embedding was requested but no embedder is configured on the handle."""


class CastellanHandle:
    """Opaque handle bound to one authorized context. Not constructed by callers.

    Retrieval settings are bound at open (``prefetch_settings``; legacy
    defaults when omitted) and never widened per call. The embedder is
    created lazily on first embedding-dependent operation, so public open
    stays model-free.
    """

    __slots__ = ("_config", "_context", "_embedder", "_ingest_settings",
                 "_policy", "_prefetch_settings", "_prefetch_timeouts",
                 "_state", "_store", "_write_engine")

    def __init__(
        self,
        context: AccessContext,
        policy: AuthorityPolicy,
        store: _StorageContext,
        *,
        config: CastellanConfig | None = None,
        prefetch_settings: _PrefetchSettings | None = None,
        ingest_settings: _IngestSettings | None = None,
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

    def _invalidate(self) -> None:
        self._state = _CLOSED
        self._store = None
        self._embedder = None
        self._write_engine = None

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
        handle = CastellanHandle(
            context, policy, store, config=config,
            prefetch_settings=prefetch_settings,
            ingest_settings=ingest_settings)
        if warm is not None:
            warm.storage_ready_at = time.perf_counter()
            await handle.revalidate(caller)
            await warm.finish(store)
            await handle.revalidate(caller)
        yield handle, warm
    finally:
        if handle is not None and handle._write_engine is not None:
            try:
                await handle._write_engine.stop(config.close_timeout_s)
            except Exception:
                pass
        if handle is not None:
            handle._invalidate()
        try:
            if warm is not None:
                await warm.close(config.close_timeout_s)
        finally:
            if pool is not None:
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
    ) as (handle, _):
        yield handle
