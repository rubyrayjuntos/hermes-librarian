"""hermes_librarian.decision_log — append-only, hash-chained log of memory decisions.

v1.9 stub (feasibility report §14). Off by default (``decision_log: false``); when
off the provider never builds a sink and every hook is a no-op.

Safety valves, each covered by tests/test_decision_log*.py:

1. Fail-open. ``DecisionSink.emit`` is the only call made on a caller's thread: a
   non-blocking put into a bounded ``queue.Queue`` inside ``try/except``. A full queue
   drops the entry and counts it. Recall, tools and the write drain never wait on the
   writer and never see its errors.
2. A dedicated database connection for the writer, so it can never take a pool
   connection from ``prefetch``.
3. A circuit breaker. Queue drops, writer errors, writer lag, time spent in ``emit``
   and log size are measured; crossing any threshold turns the sink off for the rest of
   the process (no flapping) with one warning. ``snapshot()`` says why.
4. No memory content, no query text, no content hashes. Entries carry ids, counts and
   reason codes only. ``payload_hash`` is reserved for a later keyed hash.

Scope envelope (reserved now so the stored format never changes; see
docs/specs/STEWARDSHIP_METRICS.md §11): every row carries ``tenant_id``, ``subject_id``,
``owner``, ``scope_kind``, ``scope_id``, ``chain_partition_id``, ``event_id``,
``key_version`` and ``anchor_epoch``. Tenant, subject (who acted), owner (whose memory)
and sharing scope are separate dimensions; owner is never reused as the tenant. v1.9
writes only the single-local-tenant personal scope: ``tenant_id='local'``,
``scope_kind='personal'``, ``scope_id=owner``, and NULL subject, key_version (= owner
stored raw, not pseudonymized) and anchor_epoch.

The chain: one per partition, ``chain_partition_id = partition_id(tenant_id, scope_kind,
scope_id)``; ``seq`` 1, 2, 3 ...; ``entry_hash`` is plain SHA-256 over the canonical row
(every envelope field included) plus ``prev_hash`` (``entry_hash()``), so anyone holding
the rows can verify it with ``verify_chain()`` and no key. Appends to one partition
serialize on a transaction-scoped advisory lock, so several processes (Hermes plugin plus
an MCP server) still produce one linear chain; ``UNIQUE (chain_partition_id, seq)`` turns
any fork into a failed insert rather than a silent one.

Policy seam: ``DecisionPolicy``. The stub ships ``AllowAllPolicy`` and only stamps its
id on each entry; it is never consulted on the recall path, so recall output cannot
change. A withhold/redact policy is a later release and needs its own eval arm.
"""
from __future__ import annotations

import asyncio
import datetime
import hashlib
import json
import logging
import queue
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Dict, Iterable, List, Mapping, Optional, Protocol

logger = logging.getLogger(__name__)

ACTIONS = frozenset({
    "retain_admit", "retain_drop", "recall_expose", "recall_withhold",
    "delete", "correct", "audit",
})

SCOPE_KINDS = frozenset({"personal", "workspace", "organization", "shared_library"})
LOCAL_TENANT = "local"
CANONICAL_FORMAT = "dl/1"  # bump if the hashed field list ever changes

LOCK_NAMESPACE = "hermes_librarian:decision:"

# Column order shared by the INSERT and by tests' fakes.
COLUMNS = (
    "tenant_id", "subject_id", "owner", "scope_kind", "scope_id", "chain_partition_id",
    "event_id", "seq", "principal", "action", "target_ref", "policy_id", "payload_hash",
    "meta", "created_at", "prev_hash", "entry_hash", "key_version", "anchor_epoch",
)
_INSERT_SQL = (
    "INSERT INTO decision_log (" + ", ".join(COLUMNS) + ") VALUES ("
    + ", ".join(f"${i}::jsonb" if c == "meta" else f"${i}"
                for i, c in enumerate(COLUMNS, start=1))
    + ")"
)
_HEAD_SQL = ("SELECT seq, entry_hash FROM decision_log WHERE chain_partition_id = $1"
             " ORDER BY seq DESC LIMIT 1")
_LOCK_SQL = "SELECT pg_advisory_xact_lock(hashtextextended($1, 0))"
_SIZE_SQL = "SELECT pg_total_relation_size('decision_log')"


# -- policy seam ----------------------------------------------------------------


class DecisionPolicy(Protocol):
    policy_id: str


class AllowAllPolicy:
    """Records every decision as allowed. Never consulted on the recall path."""

    policy_id = "allow_all/1"


# -- scope envelope ---------------------------------------------------------------


def partition_id(tenant_id: str, scope_kind: str, scope_id: str) -> str:
    """Opaque, fixed-length chain partition key for (tenant, scope kind, scope)."""
    body = json.dumps(["dl-partition/1", tenant_id, scope_kind, scope_id],
                      separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Scope:
    """Where a chain lives. v1.9 only builds ``Scope.personal(owner)``."""

    tenant_id: str
    scope_kind: str
    scope_id: str

    def __post_init__(self) -> None:
        if self.scope_kind not in SCOPE_KINDS:
            raise ValueError(f"unknown scope_kind {self.scope_kind!r}")
        if not self.tenant_id or not self.scope_id:
            raise ValueError("tenant_id and scope_id must be non-empty")

    @classmethod
    def personal(cls, owner: str, tenant_id: str = LOCAL_TENANT) -> "Scope":
        return cls(tenant_id=tenant_id, scope_kind="personal", scope_id=owner)

    @property
    def partition_id(self) -> str:
        return partition_id(self.tenant_id, self.scope_kind, self.scope_id)


# -- pure chain functions ---------------------------------------------------------


def _ts(value: datetime.datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=datetime.timezone.utc)
    return value.astimezone(datetime.timezone.utc).isoformat(timespec="microseconds")


def clean_meta(meta: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    """Keep only flat str/int/bool/None values (finite floats under 1e15, rounded to 3 places).

    Anything else is dropped, so a caller cannot put text blobs, lists of content or
    nested objects into the log by accident, and the JSONB round trip is exact.
    """
    out: Dict[str, Any] = {}
    for key, value in (meta or {}).items():
        if not isinstance(key, str) or len(key) > 64:
            continue
        if isinstance(value, bool) or value is None or isinstance(value, int):
            out[key] = value
        elif isinstance(value, float):
            # Finite and below 1e15 only: larger floats print in exponent form, which
            # JSONB hands back as an integer, and that would change the entry hash.
            if value == value and abs(value) < 1e15:
                out[key] = round(value, 3)
        elif isinstance(value, str):
            out[key] = value[:128]
    return out


def canonical(fields: Mapping[str, Any]) -> bytes:
    """The bytes ``entry_hash`` covers: every column except id and entry_hash.

    The envelope fields are hashed even while v1.9 leaves some of them NULL, so filling
    them later never changes how an existing row hashes.
    """
    body = [
        CANONICAL_FORMAT,
        fields["prev_hash"],
        int(fields["seq"]),
        fields["tenant_id"],
        fields.get("subject_id"),
        fields["owner"],
        fields["scope_kind"],
        fields["scope_id"],
        fields["chain_partition_id"],
        fields["event_id"],
        fields["principal"],
        fields["action"],
        fields.get("target_ref"),
        fields.get("policy_id"),
        fields.get("payload_hash"),
        fields.get("meta") or {},
        _ts(fields["created_at"]),
        fields.get("key_version"),
        fields.get("anchor_epoch"),
    ]
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def entry_hash(fields: Mapping[str, Any]) -> str:
    return hashlib.sha256(canonical(fields)).hexdigest()


def chain_rows(scope: Scope, head: Optional[tuple[int, str]], decisions: Iterable["Decision"],
               principal: str, policy_id: str) -> List[Dict[str, Any]]:
    """Link ``decisions`` onto ``head`` (``(seq, entry_hash)`` or None) in ``scope``. Pure."""
    seq, prev = head if head is not None else (0, None)
    part = scope.partition_id
    rows: List[Dict[str, Any]] = []
    for d in decisions:
        seq += 1
        row: Dict[str, Any] = {
            "tenant_id": scope.tenant_id,
            "subject_id": None,
            "owner": d.owner,
            "scope_kind": scope.scope_kind,
            "scope_id": scope.scope_id,
            "chain_partition_id": part,
            "event_id": d.event_id,
            "seq": seq,
            "principal": principal,
            "action": d.action,
            "target_ref": d.target_ref,
            "policy_id": policy_id,
            "payload_hash": None,
            "meta": d.meta,
            "created_at": d.created_at,
            "prev_hash": prev,
            "key_version": None,
            "anchor_epoch": None,
        }
        row["entry_hash"] = entry_hash(row)
        prev = row["entry_hash"]
        rows.append(row)
    return rows


def verify_chain(rows: Iterable[Mapping[str, Any]]) -> Dict[str, Any]:
    """Check one chain partition's rows, given in ``seq`` order.

    Returns ``{"ok": bool, "checked": n, "head": hash|None, "bad_seq": seq|None,
    "reason": str|None}``. Catches an edited field, a removed or reordered row, and a
    broken first link, rows from two partitions, and a partition id that doesn't match
    the row's tenant/scope.
    """
    prev: Optional[str] = None
    expected_seq = 1
    checked = 0
    part: Optional[str] = None
    for row in rows:
        seq = int(row["seq"])
        if part is None:
            part = row["chain_partition_id"]
        bad = None
        if row["chain_partition_id"] != part:
            bad = "mixed chain partitions"
        elif partition_id(row["tenant_id"], row["scope_kind"], row["scope_id"]) != part:
            bad = "chain_partition_id does not match tenant/scope"
        elif seq != expected_seq:
            bad = f"expected seq {expected_seq}"
        elif row.get("prev_hash") != prev:
            bad = "prev_hash does not match the previous entry"
        elif entry_hash(row) != row.get("entry_hash"):
            bad = "entry_hash does not match the row"
        if bad:
            return {"ok": False, "checked": checked, "head": prev, "bad_seq": seq, "reason": bad}
        prev = row["entry_hash"]
        expected_seq += 1
        checked += 1
    return {"ok": True, "checked": checked, "head": prev, "bad_seq": None, "reason": None}


# -- sink ----------------------------------------------------------------------------


@dataclass(frozen=True)
class Decision:
    owner: str
    action: str
    target_ref: Optional[str]
    meta: Dict[str, Any]
    created_at: datetime.datetime
    enqueued_mono: float
    event_id: str = ""  # uuid4, set by emit(); stable across retries of the same entry


@dataclass(frozen=True)
class Thresholds:
    """Circuit-breaker limits. Starting values from the report; tune in the soak run."""

    drop_rate: float = 0.01          # dropped / attempted over the last `window` emits
    window: int = 1000
    min_window: int = 200            # don't judge rates on fewer samples than this
    consecutive_errors: int = 5
    max_lag_s: float = 30.0          # oldest entry's wait when the writer picks it up
    emit_p95_ms: float = 1.0         # time spent inside emit(), caller's thread
    max_bytes: int = 1 << 30         # decision_log table size; warn at 80%
    size_check_s: float = 60.0


Connect = Callable[[], Awaitable[Any]]


class DecisionSink:
    """Bounded, fail-open queue plus a background writer. See module docstring."""

    def __init__(
        self,
        connect: Connect,
        *,
        principal: str = "hermes",
        policy: Optional[DecisionPolicy] = None,
        maxsize: int = 1024,
        batch: int = 200,
        interval_s: float = 0.5,
        thresholds: Optional[Thresholds] = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._connect = connect
        self.principal = (principal or "hermes")[:64]
        # Single local tenant until a tenant model exists (spec STEWARDSHIP_METRICS §11).
        self.tenant_id = LOCAL_TENANT
        self.policy: DecisionPolicy = policy or AllowAllPolicy()
        self._queue: "queue.Queue[Decision]" = queue.Queue(maxsize=max(1, int(maxsize)))
        self._batch = max(1, int(batch))
        self._interval_s = float(interval_s)
        self.thresholds = thresholds or Thresholds()
        self._clock = clock
        self._lock = threading.Lock()
        self._outcomes: deque[bool] = deque(maxlen=self.thresholds.window)  # True = dropped
        self._emit_ns: deque[int] = deque(maxlen=self.thresholds.window)
        self._since_check = 0
        self._conn: Any = None
        self._task: Optional[asyncio.Task] = None
        self._last_size_check = float("-inf")
        self.enabled = True
        self.trip_reason: Optional[str] = None
        self.size_warned = False
        self.counters: Dict[str, int] = {
            "enqueued": 0, "dropped": 0, "written": 0, "writer_errors": 0,
            "consecutive_errors": 0, "lost_on_error": 0, "batches": 0,
        }
        self.last_lag_s = 0.0
        self.log_bytes: Optional[int] = None

    # -- caller's thread -------------------------------------------------------

    def emit(self, owner: str, action: str, target_ref: Any = None,
             meta: Optional[Mapping[str, Any]] = None) -> None:
        """Record one decision. Never raises, never blocks."""
        if not self.enabled:
            return
        start = time.perf_counter_ns()
        try:
            if action not in ACTIONS or not owner:
                return
            decision = Decision(
                owner=str(owner)[:256],
                action=action,
                target_ref=None if target_ref is None else str(target_ref)[:256],
                meta=clean_meta(meta),
                created_at=datetime.datetime.now(datetime.timezone.utc),
                enqueued_mono=self._clock(),
                event_id=str(uuid.uuid4()),
            )
            try:
                self._queue.put_nowait(decision)
                dropped = False
            except queue.Full:
                dropped = True
            with self._lock:
                self.counters["dropped" if dropped else "enqueued"] += 1
                self._outcomes.append(dropped)
                self._emit_ns.append(time.perf_counter_ns() - start)
                self._check_emit_side()
        except Exception:  # pragma: no cover - fail-open backstop
            logger.debug("decision_log emit failed", exc_info=True)

    def _check_emit_side(self) -> None:
        t = self.thresholds
        self._since_check += 1
        n = len(self._outcomes)
        if n >= t.min_window and self._since_check >= 50:
            self._since_check = 0
            rate = sum(self._outcomes) / n
            if rate > t.drop_rate:
                self._trip(f"queue drops {rate:.1%} over the last {n} entries")
                return
            p95 = _p95_ms(self._emit_ns)
            if p95 > t.emit_p95_ms:
                self._trip(f"emit p95 {p95:.3f} ms over {t.emit_p95_ms} ms")

    def _trip(self, reason: str) -> None:
        if not self.enabled:
            return
        self.enabled = False
        self.trip_reason = reason
        logger.warning("decision_log turned itself off for this process: %s", reason)
        while True:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break

    def snapshot(self) -> Dict[str, Any]:
        """Health counters (process-local, like LEDGER), never content."""
        with self._lock:
            return {
                "enabled": self.enabled,
                "tripped": self.trip_reason is not None,
                "trip_reason": self.trip_reason,
                "principal": self.principal,
                "policy_id": self.policy.policy_id,
                "queued": self._queue.qsize(),
                **self.counters,
                "last_lag_s": round(self.last_lag_s, 3),
                "emit_p50_ms": round(_pct_ms(self._emit_ns, 0.50), 4),
                "emit_p95_ms": round(_p95_ms(self._emit_ns), 4),
                "log_bytes": self.log_bytes,
                "size_warned": self.size_warned,
            }

    # -- writer (provider's event loop) --------------------------------------------

    def start(self) -> None:
        """Schedule the writer on the running loop. Call from that loop."""
        if self._task is None or self._task.done():
            self._task = asyncio.get_running_loop().create_task(self._run())

    async def _run(self) -> None:
        while self.enabled:
            try:
                await asyncio.sleep(self._interval_s)
                await self.flush_once()
            except asyncio.CancelledError:
                raise
            except Exception:  # pragma: no cover - flush_once already contains errors
                logger.debug("decision_log writer loop error", exc_info=True)

    def _take(self) -> List[Decision]:
        items: List[Decision] = []
        while len(items) < self._batch:
            try:
                items.append(self._queue.get_nowait())
            except queue.Empty:
                break
        return items

    async def flush_once(self) -> int:
        """Write one batch. Never raises; a failed batch is counted and dropped."""
        if not self.enabled:
            return 0
        items = self._take()
        if not items:
            await self._maybe_check_size()
            return 0
        lag = self._clock() - min(d.enqueued_mono for d in items)
        self.last_lag_s = max(0.0, lag)
        try:
            written = await self._append(items)
        except Exception as exc:
            await self._drop_conn()
            with self._lock:
                self.counters["writer_errors"] += 1
                self.counters["consecutive_errors"] += 1
                self.counters["lost_on_error"] += len(items)
                consecutive = self.counters["consecutive_errors"]
            logger.debug("decision_log batch failed: %s", type(exc).__name__)
            if consecutive >= self.thresholds.consecutive_errors:
                self._trip(f"{consecutive} writer errors in a row ({type(exc).__name__})")
            return 0
        with self._lock:
            self.counters["written"] += written
            self.counters["batches"] += 1
            self.counters["consecutive_errors"] = 0
        if lag > self.thresholds.max_lag_s:
            self._trip(f"writer lag {lag:.1f} s over {self.thresholds.max_lag_s} s")
        await self._maybe_check_size()
        return written

    async def _connection(self) -> Any:
        if self._conn is None:
            self._conn = await self._connect()
        return self._conn

    async def _drop_conn(self) -> None:
        conn, self._conn = self._conn, None
        if conn is not None:
            try:
                await conn.close()
            except Exception:
                logger.debug("decision_log connection close failed", exc_info=True)

    async def _append(self, items: List[Decision]) -> int:
        # v1.9: every decision goes to its owner's personal chain in the local tenant.
        by_part: Dict[str, tuple[Scope, List[Decision]]] = {}
        for d in items:
            scope = Scope.personal(d.owner, self.tenant_id)
            by_part.setdefault(scope.partition_id, (scope, []))[1].append(d)
        conn = await self._connection()
        written = 0
        async with conn.transaction():
            for part in sorted(by_part):
                scope, decisions = by_part[part]
                await conn.execute(_LOCK_SQL, LOCK_NAMESPACE + part)
                head_row = await conn.fetchrow(_HEAD_SQL, part)
                head = (int(head_row["seq"]), str(head_row["entry_hash"])) if head_row else None
                rows = chain_rows(scope, head, decisions, self.principal,
                                  self.policy.policy_id)
                await conn.executemany(_INSERT_SQL, [
                    tuple(json.dumps(r["meta"]) if c == "meta" else r[c] for c in COLUMNS)
                    for r in rows
                ])
                written += len(rows)
        return written

    async def _maybe_check_size(self) -> None:
        now = self._clock()
        if now - self._last_size_check < self.thresholds.size_check_s:
            return
        self._last_size_check = now
        try:
            conn = await self._connection()
            size = int(await conn.fetchval(_SIZE_SQL))
        except Exception:
            await self._drop_conn()
            return
        self.log_bytes = size
        if size > self.thresholds.max_bytes:
            self._trip(f"decision_log is {size} bytes, over the {self.thresholds.max_bytes} cap")
        elif size > 0.8 * self.thresholds.max_bytes and not self.size_warned:
            self.size_warned = True
            logger.warning("decision_log is over 80%% of its size cap (%d bytes)", size)

    async def aclose(self, timeout_s: float = 1.0) -> None:
        """Best-effort: flush every queued batch within ``timeout_s``, then close. Never raises."""
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            try:
                await task
            except BaseException:
                pass
        async def _drain() -> None:
            while self.enabled and self._queue.qsize():
                if not await self.flush_once():
                    break  # writer failed (counted); don't spin on it

        try:
            await asyncio.wait_for(_drain(), timeout=timeout_s)
        except BaseException:
            logger.debug("decision_log final flush skipped", exc_info=True)
        await self._drop_conn()


def _pct_ms(samples: Iterable[int], q: float) -> float:
    data = sorted(samples)
    if not data:
        return 0.0
    idx = min(len(data) - 1, int(q * len(data)))
    return data[idx] / 1e6


def _p95_ms(samples: Iterable[int]) -> float:
    return _pct_ms(samples, 0.95)


async def fetch_chain(conn: Any, owner: str, tenant_id: str = LOCAL_TENANT) -> List[Dict[str, Any]]:
    """Read one owner's personal chain in seq order (for verify and tests)."""
    rows = await conn.fetch(
        "SELECT " + ", ".join(COLUMNS) + " FROM decision_log"
        " WHERE chain_partition_id = $1 ORDER BY seq",
        Scope.personal(owner, tenant_id).partition_id,
    )
    out = []
    for r in rows:
        d = dict(r)
        if isinstance(d.get("meta"), str):
            d["meta"] = json.loads(d["meta"])
        if d.get("event_id") is not None:
            d["event_id"] = str(d["event_id"])  # asyncpg returns a UUID object
        out.append(d)
    return out
