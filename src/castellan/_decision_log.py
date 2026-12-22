"""castellan._decision_log — extracted identical from hermes_librarian.decision_log: append-only, hash-chained log of memory decisions.

v1.9 stub (feasibility report §14). Off by default (``decision_log: false``); when
off the provider never builds a sink and every hook is a no-op.

Durable gap state (STEWARDSHIP_METRICS §4). The sink writes process-level control rows
as ``audit`` rows in the ``_sink`` owner's chain: a ``boot`` marker (with pid) when the
writer starts, a ``gap`` row for each gap range (``gap_lo``, ``gap_hi``, ``gap_why``,
pid) once it is recorded, and an ``exit`` marker with the counters on clean close. On
start, a boot whose pid has no exit and is no longer alive is recorded as an
``unclean_exit`` gap and closed as ``recovered``. A recorded gap from any earlier
process keeps the barrier unsettled ("history has N recorded gap(s)"). Clearing that is
an explicit ``ack`` audit row (``ack_through`` = highest gap row id it covers), written by
``DecisionSink.acknowledge_gaps`` or ``acknowledge_history``. Gap rows at or below the
highest ack are no longer counted. The ack is not a workflow: no rule decides when to ack.
Pids are host-local, so the crash check assumes one host per database.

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
   reason codes only. ``payload_hash`` is reserved for a later keyed hash. ``meta`` is an
   allowlist (``META_SCHEMA``): fixed keys, and string values only from fixed enums;
   anything else is dropped at capture and counted (``meta_dropped``).
5. Owners are pseudonymized at capture when a ``Pseudonymizer`` is given (the provider
   always gives one): ``owner`` and ``scope_id`` hold ``HMAC-SHA256`` of the owner under
   the install key and a per-owner salt (V29 ``decision_log_owner_salt``), and rows carry
   ``key_version``. The key lives outside the database, so a database dump alone cannot
   re-identify owners. Deleting an owner's salt (``forget_owner``) makes their rows
   unlinkable. Privacy fails closed: if the key can't be loaded, the log stays off.

Scope envelope (reserved now so the stored format never changes; see
docs/specs/STEWARDSHIP_METRICS.md §11): every row carries ``tenant_id``, ``subject_id``,
``owner``, ``scope_kind``, ``scope_id``, ``chain_partition_id``, ``event_id``,
``key_version`` and ``anchor_epoch``. Tenant, subject (who acted), owner (whose memory)
and sharing scope are separate dimensions; owner is never reused as the tenant. v1.9
writes only the single-local-tenant personal scope: ``tenant_id='local'``,
``scope_kind='personal'``, ``scope_id=owner``, NULL subject and anchor_epoch, and (with
a ``Pseudonymizer``, as the provider always uses) the owner as a keyed pseudonym with
``key_version`` 1; NULL key_version means the owner is stored raw (tests, tools).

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
import hmac
import json
import logging
import os
import queue
import re
import secrets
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

# Schema version written as meta.m on every event (STEWARDSHIP_METRICS §1, §4): readers treat
# a missing m as 1 for rows written before m existed.
SCHEMA_VERSION = 1
SRC_REF_MAX = 32
# Source refs are exactly the ids memory_get resolves (span refs): a bare conversation id,
# mem:<id> (memory entry), doc:<id> (doc chunk). Local row ids only, never content.
_SRC_REF = re.compile(r"^([0-9]{1,18}|mem:[0-9]{1,18}|doc:[0-9]{1,18})$")

# Process-level control rows (boot / exit markers, persisted gaps) live in one chain owned
# by this raw name, pseudonymized like any owner. They are audit rows (spec §4).
SINK_OWNER = "_sink"
_GAP_WHY = {  # in-memory gap text -> stored enum
    "queue full": "queue_full",
    "discarded on trip": "discarded_on_trip",
    "lost on writer error": "lost_on_writer_error",
    "cancelled in flight": "cancelled_in_flight",
    "emit failed": "emit_failed",
}
_MARKERS_SQL = ("SELECT meta FROM decision_log WHERE tenant_id = $1 AND action = 'audit' "
                "AND (meta ? 'boot' OR meta ? 'exit') ORDER BY id")
# Gap rows at or below the highest acknowledged id are history the operator has accepted, so
# they no longer keep the barrier unsettled (spec STEWARDSHIP_METRICS §7, gap-ack).
_ACK_THROUGH = ("(SELECT COALESCE(max((meta->>'ack_through')::bigint), 0) FROM decision_log"
                " WHERE tenant_id = $1 AND action = 'audit' AND meta ? 'ack')")
_LAST_GAP_ID_SQL = ("SELECT COALESCE(max(id), 0) FROM decision_log WHERE tenant_id = $1 "
                    "AND action = 'audit' AND meta ? 'gap_why'")
_GAP_COUNT_SQL = ("SELECT count(*) FROM decision_log WHERE tenant_id = $1 "
                  "AND action = 'audit' AND meta ? 'gap_why' AND id > " + _ACK_THROUGH)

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


# -- meta allowlist (spec STEWARDSHIP_METRICS §1.1, §8) ---------------------------

# key -> allowed values (a frozenset of strings), or the allowed scalar type.
_REF_LIST = object()  # rule marker: a list of at most SRC_REF_MAX source refs

META_SCHEMA: Dict[str, Any] = {
    "reason": frozenset({"noise", "non_primary_context"}),
    "role": frozenset({"user", "assistant", "system", "tool"}),
    "type": frozenset({"turn", "memory"}),
    "memory_action": frozenset({"add", "replace", "remove"}),
    "tool": frozenset({"prefetch", "memory_search", "memory_get"}),
    "outcome": frozenset({"ok", "empty", "timeout", "error", ""}),
    "new": bool,
    "replayed": bool,
    "spans": int,
    "chars": int,
    "k": int,
    "ids": int,
    "m": int,
    "latency_ms": float,
    "src": _REF_LIST,
    "n_targets": int,
    "matched": int,
    "replace": frozenset({"applied", "rejected", "present", "inserted"}),
    # control rows (boot / exit / persisted gaps); counters are the exit snapshot
    "pid": int,
    "boot": frozenset({"start"}),
    "exit": frozenset({"clean", "recovered"}),
    "gap_why": frozenset({"queue_full", "discarded_on_trip", "lost_on_writer_error",
                          "cancelled_in_flight", "emit_failed", "unclean_exit"}),
    "gap_lo": int,
    "gap_hi": int,
    "ack": frozenset({"gap"}),
    "ack_through": int,
    "issued": int,
    "written_seq": int,
    "gaps": int,
    "written": int,
    "dropped": int,
    "lost_on_error": int,
    "discarded_on_trip": int,
    "emit_errors": int,
}


# -- owner pseudonyms (spec STEWARDSHIP_METRICS §8, §11 rule 4) -------------------

KEY_ENV = "HERMES_LIBRARIAN_DECISION_KEY"


def default_key_path() -> str:
    """``<Hermes home>/hermes-librarian/decision_log.key`` (shared by profiles, like the
    model cache; removed by uninstall, which makes earlier pseudonyms unlinkable)."""
    home = os.path.expanduser(os.environ.get("HERMES_HOME") or "~/.hermes")
    if os.path.basename(os.path.dirname(home)) == "profiles":
        home = os.path.dirname(os.path.dirname(home))
    return os.path.join(home, "hermes-librarian", "decision_log.key")


def load_or_create_key(path: Optional[str] = None) -> bytes:
    """Return the 32-byte install key. ``HERMES_LIBRARIAN_DECISION_KEY`` (64 hex chars)
    wins; otherwise read ``path``, creating it (0600, exclusive) on first use. Raises on
    any problem: callers keep the log off rather than log raw owners."""
    env = os.environ.get(KEY_ENV, "").strip()
    if env:
        key = bytes.fromhex(env)
        if len(key) != 32:
            raise ValueError(f"{KEY_ENV} must be 64 hex characters")
        return key
    path = path or default_key_path()
    try:
        with open(path, "r", encoding="ascii") as fh:
            key = bytes.fromhex(fh.read().strip())
    except FileNotFoundError:
        # Write a private temp file, then publish it with link(), which fails if the key
        # already exists: a concurrent reader sees no file or a complete one, never a
        # half-written one, and the first writer wins.
        directory = os.path.dirname(path)
        os.makedirs(directory, exist_ok=True)
        tmp = os.path.join(directory, f".decision_log.key.{os.getpid()}.{secrets.token_hex(4)}")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="ascii") as fh:
                fh.write(secrets.token_hex(32) + "\n")
                fh.flush()
                os.fsync(fh.fileno())
            try:
                os.link(tmp, path)
            except FileExistsError:
                pass  # another process published first; use theirs
        finally:
            os.unlink(tmp)
        return load_or_create_key(path)
    if len(key) != 32:
        raise ValueError(f"{path} does not hold a 32-byte hex key")
    return key


class Pseudonymizer:
    """Keyed owner pseudonyms. ``lookup_id`` finds an owner's salt row without storing the
    owner; ``pseudonym`` is what lands in ``owner``/``scope_id``."""

    def __init__(self, key: bytes, key_version: int = 1) -> None:
        if len(key) != 32:
            raise ValueError("key must be 32 bytes")
        if key_version < 1:
            raise ValueError("key_version starts at 1")
        self._key = key
        self.key_version = key_version

    def _mac(self, *parts: str) -> str:
        msg = json.dumps(list(parts), separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        return hmac.new(self._key, msg, hashlib.sha256).hexdigest()

    def lookup_id(self, tenant_id: str, owner: str) -> str:
        return self._mac("lookup/1", tenant_id, owner)

    def pseudonym(self, tenant_id: str, owner: str, salt: str) -> str:
        return "p1:" + self._mac("owner/1", tenant_id, salt, owner)


_SALT_INSERT_SQL = (
    "INSERT INTO decision_log_owner_salt (tenant_id, lookup_id, key_version, salt)"
    " VALUES ($1, $2, $3, $4) ON CONFLICT DO NOTHING"
)
_SALT_SELECT_SQL = (
    "SELECT salt FROM decision_log_owner_salt"
    " WHERE tenant_id = $1 AND lookup_id = $2 AND key_version = $3"
)
_SALT_DELETE_SQL = (
    "DELETE FROM decision_log_owner_salt WHERE tenant_id = $1 AND lookup_id = $2"
)


async def owner_salt(conn: Any, pz: Pseudonymizer, tenant_id: str, owner: str,
                     *, create: bool) -> Optional[str]:
    """The owner's salt for ``pz.key_version``; created when ``create`` and missing."""
    lookup = pz.lookup_id(tenant_id, owner)
    if create:
        await conn.execute(_SALT_INSERT_SQL, tenant_id, lookup, pz.key_version,
                           secrets.token_hex(16))
    row = await conn.fetchrow(_SALT_SELECT_SQL, tenant_id, lookup, pz.key_version)
    return None if row is None else str(row["salt"])


async def owner_scope_id(conn: Any, pz: Pseudonymizer, owner: str,
                         tenant_id: str = "local") -> Optional[str]:
    """The pseudonym an owner's rows are stored under, or None if they have no salt
    (never logged, or forgotten)."""
    salt = await owner_salt(conn, pz, tenant_id, owner, create=False)
    return None if salt is None else pz.pseudonym(tenant_id, owner, salt)


async def forget_owner(conn: Any, pz: Pseudonymizer, owner: str, tenant_id: str = "local") -> int:
    """Crypto-shred: delete the owner's salts (every key version). Their log rows stay,
    and still verify, but can no longer be linked to the owner. Returns rows deleted."""
    status = await conn.execute(_SALT_DELETE_SQL, tenant_id, pz.lookup_id(tenant_id, owner))
    try:
        return int(str(status).split()[-1])
    except (ValueError, IndexError):
        return 0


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


def _clean_value(rule: Any, value: Any) -> Any:
    """The stored form of ``value`` under ``rule``, or ``_DROP``."""
    if rule is _REF_LIST:
        if not isinstance(value, (list, tuple)) or len(value) > SRC_REF_MAX:
            return _DROP
        if not all(isinstance(v, str) and _SRC_REF.match(v) for v in value):
            return _DROP
        return list(value)
    if isinstance(rule, frozenset):
        return value if isinstance(value, str) and value in rule else _DROP
    if rule is bool:
        return value if isinstance(value, bool) else _DROP
    if rule is int:
        if isinstance(value, int) and not isinstance(value, bool) and abs(value) < 2**53:
            return value
        return _DROP
    if rule is float:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return _DROP
        f = float(value)
        # Finite and below 1e15 only: larger floats print in exponent form, which JSONB
        # hands back as an integer, and that would change the entry hash.
        return round(f, 3) if f == f and abs(f) < 1e15 else _DROP
    return _DROP


_DROP = object()


def clean_meta_counted(meta: Optional[Mapping[str, Any]]) -> tuple[Dict[str, Any], int]:
    """``clean_meta`` plus how many entries it dropped."""
    out: Dict[str, Any] = {}
    dropped = 0
    for key, value in (meta or {}).items():
        rule = META_SCHEMA.get(key) if isinstance(key, str) else None
        cleaned = _DROP if rule is None or value is None else _clean_value(rule, value)
        if cleaned is _DROP:
            dropped += 1
        else:
            out[key] = cleaned
    return out, dropped


def clean_meta(meta: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    """Keep only allowlisted keys (``META_SCHEMA``) with values of the allowed type, and
    strings only from their fixed enum. Everything else is dropped, so no hook can put
    text, ids of content, lists or nested objects into the log, and the JSONB round trip
    is exact."""
    return clean_meta_counted(meta)[0]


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
               principal: str, policy_id: str, *, key_version: Optional[int] = None,
               owner: Optional[str] = None) -> List[Dict[str, Any]]:
    """Link ``decisions`` onto ``head`` (``(seq, entry_hash)`` or None) in ``scope``. Pure.

    ``owner`` (the stored, possibly pseudonymized form) overrides each decision's raw
    owner; ``key_version`` says which key made it (None = raw)."""
    seq, prev = head if head is not None else (0, None)
    part = scope.partition_id
    rows: List[Dict[str, Any]] = []
    for d in decisions:
        seq += 1
        row: Dict[str, Any] = {
            "tenant_id": scope.tenant_id,
            "subject_id": None,
            "owner": d.owner if owner is None else owner,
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
            "key_version": key_version,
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
    seq: int = 0  # barrier sequence, assigned under the sink lock by emit()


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


def _pid_alive(pid: int) -> bool:
    """Best effort, same host only: a dead pid means its boot marker never got an exit."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:  # PermissionError: the process exists, we just cannot signal it
        return True
    return True


class DecisionSink:
    """Bounded, fail-open queue plus a background writer. See module docstring."""

    def __init__(
        self,
        connect: Connect,
        *,
        principal: str = "hermes",
        policy: Optional[DecisionPolicy] = None,
        pseudonymizer: Optional[Pseudonymizer] = None,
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
        # None = raw owners (tests, tools). The provider always passes one.
        self.pseudonymizer = pseudonymizer
        self._queue: "queue.Queue[Decision]" = queue.Queue(maxsize=max(1, int(maxsize)))
        self._batch = max(1, int(batch))
        self._interval_s = float(interval_s)
        self.thresholds = thresholds or Thresholds()
        self._clock = clock
        self._lock = threading.RLock()  # _trip() can run inside emit()'s locked section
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
            "meta_dropped": 0, "discarded_on_trip": 0, "emit_errors": 0,
        }
        self.last_lag_s = 0.0
        self.log_bytes: Optional[int] = None
        # Evidence barrier state (castellan v0.1 flush). Process-wide for now. A gap is a
        # (min_seq, max_seq, reason) range for entries that will never be written.
        self._issued = 0
        self._written_seq = 0
        self._queued_seq = 0         # highest seq accepted into the queue (never a dropped one)
        self._gaps: list[tuple[int, int, str]] = []
        # Durable gap state. _gaps[:_gaps_persisted] are in the log; _gaps[:_gaps_frozen]
        # are in flight or persisted and must not be coalesced into any more.
        self._gaps_persisted = 0
        self._gaps_frozen = 0
        self._persist_lock = asyncio.Lock()  # serializes gap writes with acknowledge_gaps
        self._pid = os.getpid()
        self._boot_checked = False
        self._booted = False
        self._history_gaps = 0       # gap rows in the log from earlier processes (+ new unclean)
        self._history_unknown = False  # the boot check could not read or write the log

    # -- caller's thread -------------------------------------------------------

    def emit(self, owner: str, action: str, target_ref: Any = None,
             meta: Optional[Mapping[str, Any]] = None) -> None:
        """Record one decision. Never raises, never blocks."""
        if not self.enabled:
            return
        start = time.perf_counter_ns()
        seq = 0          # set once this call holds a seq; a failure after that is a gap
        queued = False   # True once the decision is in the queue and will be written
        try:
            if action not in ACTIONS or not owner:
                return
            # Seq, cleaning and queue position are assigned under one lock, so queue order is
            # seq order and every accepted call holds a seq before anything can fail.
            with self._lock:
                self._issued += 1
                seq = self._issued
                cleaned, meta_dropped = clean_meta_counted(meta)
                cleaned["m"] = SCHEMA_VERSION
                cleaned["m"] = SCHEMA_VERSION
                decision = Decision(
                    owner=str(owner)[:256],
                    action=action,
                    target_ref=None if target_ref is None else str(target_ref)[:256],
                    meta=cleaned,
                    created_at=datetime.datetime.now(datetime.timezone.utc),
                    enqueued_mono=self._clock(),
                    event_id=str(uuid.uuid4()),
                    seq=seq,
                )
                try:
                    self._queue.put_nowait(decision)
                    queued = True
                    self._queued_seq = seq
                    dropped = False
                except queue.Full:
                    dropped = True
                    self._add_gap(seq, seq, "queue full")
                self.counters["dropped" if dropped else "enqueued"] += 1
                self.counters["meta_dropped"] += meta_dropped
                self._outcomes.append(dropped)
                self._emit_ns.append(time.perf_counter_ns() - start)
                self._check_emit_side()
        except Exception:  # fail-open backstop; counted, and a gap if a seq was issued
            with self._lock:
                self.counters["emit_errors"] += 1
                if seq and not queued:
                    self._add_gap(seq, seq, "emit failed")
            logger.debug("decision_log emit failed", exc_info=True)

    def _add_gap(self, lo: int, hi: int, why: str) -> None:
        """Caller holds the lock. Extends the last gap when it is the same reason and
        adjacent and not yet frozen (in flight or persisted), so a drop storm stays one
        range instead of one tuple per dropped decision."""
        if len(self._gaps) > self._gaps_frozen:
            plo, phi, pwhy = self._gaps[-1]
            if pwhy == why and phi + 1 == lo:
                self._gaps[-1] = (plo, hi, why)
                return
        self._gaps.append((lo, hi, why))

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
        discarded = 0
        lo = hi = None
        while True:
            try:
                item = self._queue.get_nowait()
            except queue.Empty:
                break
            discarded += 1
            lo = item.seq if lo is None else min(lo, item.seq)
            hi = item.seq if hi is None else max(hi, item.seq)
        # Counted so enqueued == written + lost_on_error + discarded_on_trip + queued holds.
        with self._lock:
            self.counters["discarded_on_trip"] += discarded
            if discarded and lo is not None and hi is not None:
                self._add_gap(lo, hi, "discarded on trip")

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
                "issued": self._issued,
                "written_seq": self._written_seq,
                "gaps": len(self._gaps),
                "gaps_persisted": self._gaps_persisted,
                "booted": self._booted,
                "history_gaps": self._history_gaps,
                "history_unknown": self._history_unknown,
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
        await self._boot()
        while self.enabled:
            try:
                await asyncio.sleep(self._interval_s)
                await self.flush_once()
                await self._persist_gaps()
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
        except asyncio.CancelledError:
            # aclose() cancelled us mid-append. The batch may or may not have committed;
            # count it as a gap so a later write cannot establish settlement over it.
            with self._lock:
                self.counters["lost_on_error"] += len(items)
                self._add_gap(min(d.seq for d in items), max(d.seq for d in items),
                              "cancelled in flight")
            raise
        except Exception as exc:
            await self._drop_conn()
            with self._lock:
                self.counters["writer_errors"] += 1
                self.counters["consecutive_errors"] += 1
                self.counters["lost_on_error"] += len(items)
                self._add_gap(min(d.seq for d in items), max(d.seq for d in items),
                              "lost on writer error")
                consecutive = self.counters["consecutive_errors"]
            logger.debug("decision_log batch failed: %s", type(exc).__name__)
            if consecutive >= self.thresholds.consecutive_errors:
                self._trip(f"{consecutive} writer errors in a row ({type(exc).__name__})")
            return 0
        with self._lock:
            self.counters["written"] += written
            self.counters["batches"] += 1
            self.counters["consecutive_errors"] = 0
            self._written_seq = max(self._written_seq, max(d.seq for d in items))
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
        # Every decision goes to its owner's personal chain in the local tenant.
        by_owner: Dict[str, List[Decision]] = {}
        for d in items:
            by_owner.setdefault(d.owner, []).append(d)
        conn = await self._connection()
        pz = self.pseudonymizer
        written = 0
        async with conn.transaction():
            stored: Dict[str, str] = {}
            for raw in sorted(by_owner):  # fixed order: concurrent salt inserts can't deadlock
                if pz is None:
                    stored[raw] = raw
                else:  # salt looked up per batch, never cached: forget_owner takes effect
                    salt = await owner_salt(conn, pz, self.tenant_id, raw, create=True)
                    if salt is None:
                        raise RuntimeError("owner salt missing after insert")
                    stored[raw] = pz.pseudonym(self.tenant_id, raw, salt)
            by_part: Dict[str, tuple[Scope, str, List[Decision]]] = {}
            for raw, decisions in by_owner.items():
                scope = Scope.personal(stored[raw], self.tenant_id)
                by_part[scope.partition_id] = (scope, stored[raw], decisions)
            for part in sorted(by_part):
                scope, owner_value, decisions = by_part[part]
                await conn.execute(_LOCK_SQL, LOCK_NAMESPACE + part)
                head_row = await conn.fetchrow(_HEAD_SQL, part)
                head = (int(head_row["seq"]), str(head_row["entry_hash"])) if head_row else None
                rows = chain_rows(scope, head, decisions, self.principal,
                                  self.policy.policy_id, owner=owner_value,
                                  key_version=None if pz is None else pz.key_version)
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

    # -- durable control rows (spec STEWARDSHIP_METRICS §4, §7 step 1) --------------

    def _control(self, meta: Dict[str, Any]) -> Decision:
        return Decision(
            owner=SINK_OWNER, action="audit", target_ref=None,
            meta=clean_meta({**meta, "m": SCHEMA_VERSION}),
            created_at=datetime.datetime.now(datetime.timezone.utc),
            enqueued_mono=self._clock(), event_id=str(uuid.uuid4()), seq=0,
        )

    async def _boot(self) -> None:
        """Read earlier processes' markers, record any unclean exit as a gap, then write this
        process's boot marker. A failure here makes the history unknown (barrier unsettled)."""
        if self._boot_checked:
            return
        try:
            conn = await self._connection()
            rows = await conn.fetch(_MARKERS_SQL, self.tenant_id)
            n_gaps = int(await conn.fetchval(_GAP_COUNT_SQL, self.tenant_id))
            pending: set[int] = set()
            for row in rows:
                meta = row["meta"]
                if isinstance(meta, str):
                    meta = json.loads(meta)
                pid = int(meta.get("pid", -1))
                if "boot" in meta:
                    pending.add(pid)
                elif "exit" in meta:
                    pending.discard(pid)
            dead = sorted(p for p in pending if p != self._pid and not _pid_alive(p))
            decisions: List[Decision] = []
            for p in dead:  # the gap is written first, then the boot is closed as recovered
                decisions.append(self._control({"gap_why": "unclean_exit", "pid": p}))
                decisions.append(self._control({"exit": "recovered", "pid": p}))
            decisions.append(self._control({"boot": "start", "pid": self._pid}))
            await self._append(decisions)
            self._booted = True
            self._history_gaps = n_gaps + len(dead)
        except Exception:
            await self._drop_conn()
            self._history_unknown = True
            logger.debug("decision_log boot check failed", exc_info=True)
        # Set only when the check ran to completion: a cancelled check (aclose before the
        # writer's first step) leaves it unset, so aclose runs it.
        self._boot_checked = True

    async def _persist_gaps(self) -> None:
        async with self._persist_lock:
            await self._persist_gaps_unlocked()

    async def acknowledge_gaps(self) -> int:
        """Explicit operator acknowledge: one audit row covering every gap row in the log up
        to the current highest id. Gaps still in memory are persisted first, so they are
        covered too. Clears this process's acknowledged gaps; returns the ``ack_through`` id,
        or 0 when there was nothing to acknowledge or the write failed.

        Accepted limit: the highest id is read, then the ack is written. A gap row from
        another process that committed under a lower id after that read, but was not yet
        visible, is acknowledged unseen. Operator action only, not a workflow."""
        async with self._persist_lock:
            await self._persist_gaps_unlocked()
            try:
                conn = await self._connection()
                through = int(await conn.fetchval(_LAST_GAP_ID_SQL, self.tenant_id))
            except Exception:
                await self._drop_conn()
                logger.debug("decision_log ack read failed", exc_info=True)
                return 0
            if through == 0:
                return 0
            try:
                await self._append([self._control({"ack": "gap", "ack_through": through})])
            except Exception:
                await self._drop_conn()
                logger.debug("decision_log ack write failed", exc_info=True)
                return 0
            with self._lock:
                n = self._gaps_persisted
                del self._gaps[:n]
                self._gaps_persisted = 0
                self._gaps_frozen = max(0, self._gaps_frozen - n)
                self._history_gaps = 0
            return through

    async def _persist_gaps_unlocked(self) -> None:
        """Write gaps not yet in the log as audit rows. Retried on the next call if the
        write fails; the in-memory gap stays, so the barrier stays unsettled meanwhile."""
        with self._lock:
            start = self._gaps_persisted
            pending = list(self._gaps[start:])
            self._gaps_frozen = len(self._gaps)
        if not pending:
            return
        decisions = [
            self._control({"gap_lo": lo, "gap_hi": hi, "gap_why": _GAP_WHY[why], "pid": self._pid})
            for lo, hi, why in pending
        ]
        try:
            await self._append(decisions)
        except Exception:
            await self._drop_conn()
            logger.debug("decision_log gap persist failed", exc_info=True)
            return
        with self._lock:
            self._gaps_persisted = start + len(pending)

    async def _exit_marker(self) -> None:
        if not self._booted:
            return
        with self._lock:
            meta = {
                "exit": "clean", "pid": self._pid,
                "issued": self._issued, "written_seq": self._written_seq,
                "gaps": len(self._gaps), "written": self.counters["written"],
                "dropped": self.counters["dropped"],
                "lost_on_error": self.counters["lost_on_error"],
                "discarded_on_trip": self.counters["discarded_on_trip"],
                "emit_errors": self.counters["emit_errors"],
            }
        try:
            await self._append([self._control(meta)])
        except Exception:
            await self._drop_conn()
            logger.debug("decision_log exit marker failed", exc_info=True)

    async def aclose(self, timeout_s: float = 1.0) -> None:
        """Best-effort: flush every queued batch, persist gaps and the exit marker within
        ``timeout_s``, then close. Never raises."""
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            try:
                await task
            except BaseException:
                pass

        async def _finish() -> None:
            await self._boot()
            while self.enabled and self._queue.qsize():
                if not await self.flush_once():
                    break  # writer failed (counted); don't spin on it
            await self._persist_gaps()
            await self._exit_marker()

        try:
            await asyncio.wait_for(_finish(), timeout=timeout_s)
        except BaseException:
            logger.debug("decision_log final flush skipped", exc_info=True)
        await self._drop_conn()

    async def barrier(self, timeout_s: float = 5.0, poll_s: float = 0.05) -> Dict[str, Any]:
        """Evidence barrier (castellan v0.1 ``flush``), process-wide for now.

        Freezes the watermark at entry and waits until every decision issued up to it is
        written. ``settled`` only if nothing up to the watermark was dropped, discarded or
        lost. Missing, disabled or discarded capture is ``unsettled``, and a timeout is too.
        Never discards queued work and never raises. Not called on the recall path.
        """
        with self._lock:
            watermark = self._issued
            # Writes owed: every seq queued up to the watermark. A dropped tail (queue full) is
            # never queued, so waiting for written_seq >= watermark would never settle, even
            # after the gap is acknowledged.
            queued_mark = min(watermark, self._queued_seq)
        deadline = time.monotonic() + max(0.0, float(timeout_s))
        while True:
            with self._lock:
                if not self.enabled:
                    return self._barrier_result("unsettled", f"capture off: {self.trip_reason}", watermark)
                for lo, hi, why in self._gaps:
                    if lo <= watermark:
                        return self._barrier_result("unsettled", f"seqs {lo}-{hi} {why}", watermark)
                # A started sink is not judged until its boot check has read the history.
                if self._task is None or self._boot_checked:
                    if self._history_unknown:
                        return self._barrier_result("unsettled", "history unknown: boot check failed", watermark)
                    if self._history_gaps:
                        return self._barrier_result("unsettled", f"history has {self._history_gaps} recorded gap(s)", watermark)
                    if self._written_seq >= queued_mark:
                        return self._barrier_result("settled", "", watermark)
            if time.monotonic() >= deadline:
                return self._barrier_result("unsettled", "timeout", watermark)
            await asyncio.sleep(poll_s)

    def _barrier_result(self, state: str, reason: str, watermark: int) -> Dict[str, Any]:
        with self._lock:
            return {"state": state, "reason": reason, "watermark": watermark,
                    "written_seq": self._written_seq}


def _pct_ms(samples: Iterable[int], q: float) -> float:
    data = sorted(samples)
    if not data:
        return 0.0
    idx = min(len(data) - 1, int(q * len(data)))
    return data[idx] / 1e6


def _p95_ms(samples: Iterable[int]) -> float:
    return _pct_ms(samples, 0.95)


async def fetch_chain(conn: Any, owner: str, tenant_id: str = LOCAL_TENANT) -> List[Dict[str, Any]]:
    """Read one personal chain in seq order (for verify and tests). ``owner`` is the
    stored form: the raw owner for raw rows, ``owner_scope_id(...)`` for pseudonymized."""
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


async def acknowledge_history(connect: Connect, pseudonymizer: Optional["Pseudonymizer"] = None) -> int:
    """Operator acknowledge for a database with no running sink (e.g. after an unclean exit).
    Writes one ``ack`` audit row through a throwaway sink. Returns ``ack_through``, or 0."""
    sink = DecisionSink(connect, pseudonymizer=pseudonymizer)
    try:
        return await sink.acknowledge_gaps()
    finally:
        await sink._drop_conn()
