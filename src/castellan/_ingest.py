"""Core ingestion write path: admission, queue/outbox/drain, turn stages (PR 3).

Extracted from the legacy provider write path with stages included
(reception, extraction-job enqueue, work capture, flower, noun passports
and mention chain inline). Bodies are identical modulo disclosed
adaptations: ``self.config`` is the frozen :class:`_IngestSettings`,
provider state is engine state, decision-log emission is diagnostics-out
(``engine.decisions``), the write ledger is per-engine, model URL/model
strings stay host-side (settings carry configured-or-not booleans), the
work-event HMAC key is injected bytes-or-None, and admission is
async-native (thread bridging stays host/adapter-side). Semantics are
legacy-exact: outbox-first durable admission, single-consumer ordering,
at-least-once delivery with idempotent sinks (op_id conflict, 10-minute
dedupe window, fenced settle) -- no exactly-once claim. Content is never
logged. Quantity extraction is not here (PR 4a publish hook). Private
service; public binding is ``record_turn``/``mutate_memory`` in
:mod:`castellan.operations`.
"""
from __future__ import annotations

import asyncio
import datetime
import hashlib
import logging
import os
import socket
import uuid
from dataclasses import dataclass
from typing import Any, Dict, Optional

from ._session_kind import classify_session_kind
from ._turn_filter import _is_noise
from ._write_outcome import DRAIN_COMPLETE, Kind, Stage, WriteLedger, WriteOutcome
from .embedding import vec_to_literal

logger = logging.getLogger(__name__)

OUTBOX_ADD_TIMEOUT_S = 2.0
OUTBOX_REPLAY_INTERVAL_S = 30.0
SHUTDOWN_DRAIN_S = 5.0


def _is_missing_embed_version_schema(exc: BaseException) -> bool:
    name = type(exc).__name__.lower()
    msg = str(exc).lower()
    if "undefinedcolumn" in name:
        return True
    return "embed_model" in msg or "embed_dim" in msg


@dataclass(frozen=True)
class _IngestSettings:
    """Frozen ingestion settings; defaults are legacy config.py defaults.

    ``extract_url_configured``/``extract_model_configured`` are
    configured-or-not booleans: URL/model strings and credentials stay
    host-side; the core needs only the enqueue gate decision.
    """

    queue_maxsize: int = 256
    outbox_add_timeout_s: float = OUTBOX_ADD_TIMEOUT_S
    outbox_replay_interval_s: float = OUTBOX_REPLAY_INTERVAL_S
    work_capture: bool = False
    extract_mode: str = "rules_only"
    extract_assistant_replies: bool = False
    extract_url_configured: bool = False
    extract_model_configured: bool = False

    def __post_init__(self) -> None:
        if self.extract_mode not in ("rules_only", "rules_then_model"):
            raise ValueError(
                f"invalid extract_mode {self.extract_mode!r}; "
                "expected 'rules_only' or 'rules_then_model'")
        if int(self.queue_maxsize) < 1:
            raise ValueError("queue_maxsize must be >= 1")


@dataclass(frozen=True)
class AdmissionResult:
    """Durable-admission outcome for one item (not drain commit)."""

    status: str  # admitted | unconfirmed | refused | filtered
    op_id: str = ""
    reason: str = ""


@dataclass(frozen=True)
class DrainResult:
    joined: bool
    dropped_writes: int = 0
    pending: int = 0


def build_turn_items(
    owner: str,
    session_id: str,
    user_content: str,
    assistant_content: str,
    *,
    settings: _IngestSettings,
    messages: Any = None,
    captured_at: str | None = None,
    previous_conversation_id: int | None = None,
) -> tuple[list[dict], list[str]]:
    """Admission item construction for one turn pair (legacy sync_turn).

    Returns (items, filtered_roles). Noise/blank roles are filtered
    pre-enqueue exactly as legacy; content is capped at 8000 chars.
    """
    items: list[dict] = []
    filtered: list[str] = []
    for role, content in (("user", user_content), ("assistant", assistant_content)):
        if not content:
            continue
        if _is_noise(content, role=role):
            filtered.append(role)
            continue
        item = {
            "type": "turn",
            "session_id": session_id,
            "agent_identity": owner,
            "role": role,
            "content": content[:8000],
            "previous_conversation_id": previous_conversation_id,
        }
        if captured_at:
            item["captured_at"] = captured_at
        if settings.work_capture and messages is not None and role == "assistant":
            item["messages"] = messages
        items.append(item)
    return items, filtered


def build_memory_item(
    owner: str,
    session_id: str,
    action: str,
    target: str,
    content: str,
    metadata: Optional[Dict[str, Any]] = None,
) -> dict | None:
    """Admission item construction for a memory mutation (legacy
    on_memory_write, including taxonomy defaults). None = gated out."""
    if target not in ("memory", "user"):
        return None
    if action not in ("add", "replace", "remove"):
        return None
    meta = dict(metadata or {})
    meta.setdefault("session_id", session_id)
    if not meta.get("hash"):
        meta["hash"] = hashlib.sha256(content.encode("utf-8")).hexdigest()
    if not meta.get("doc_type"):
        meta["doc_type"] = (
            "user_preference" if not meta.get("file_path") else "api_reference"
        )
    if not meta.get("language"):
        meta["language"] = "Text"
    if not meta.get("indexed_at"):
        meta["indexed_at"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
    return {
        "type": "memory",
        "agent_identity": owner,
        "action": action,
        "target": target,
        "content": content,
        "metadata": meta,
    }


class _UnavailableEmbedder:
    """Embedder seam when none is configured: every embed fails, so rows
    commit with NULL vectors + ledger (legacy embed-failure semantics)
    instead of never persisting."""

    async def embed_text(self, text: str):
        raise RuntimeError("no embedder configured")

    async def embed_texts(self, texts):
        raise RuntimeError("no embedder configured")


class WriteEngine:
    """Queue/outbox/drain engine with turn stages inline.

    One engine per owner/handle. ``start()`` owns the drain + outbox
    replay tasks; ``stop(deadline)`` sends the sentinel and reports
    whether the drain joined (conservative, retryable -- PR 5 close
    composes this). Admission returns at durable admission (outbox
    recorded + queued), not drain commit, matching legacy custody.
    """

    def __init__(
        self,
        store: Any,
        embedder: Any,
        owner: str,
        settings: _IngestSettings | None = None,
        *,
        session_id: str = "",
        hmac_key: bytes | None = None,
    ) -> None:
        self.store = store
        self.embedder = embedder if embedder is not None else _UnavailableEmbedder()
        self.config = settings or _IngestSettings()
        self._agent_identity = owner
        self._session_id = session_id
        self._hmac_key = hmac_key
        self._primary_context = True
        self._write_queue: Optional[asyncio.Queue] = None
        self._drain_task: Optional[asyncio.Task] = None
        self._outbox_task: Optional[asyncio.Task] = None
        self._dropped_writes = 0
        self._outbox_owner = f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:8]}"
        self._last_turn_id: Dict[str, int] = {}
        self.ledger = WriteLedger()
        self.decisions: list[dict] = []

    def _decide(self, kind: Any, *, owner: Any = None, target_ref: Any = None,
                meta: dict | None = None) -> None:
        """Diagnostics-out decision record (host sink binds in PR 5)."""
        self.decisions.append(
            {"kind": str(kind), "owner": owner, "target_ref": target_ref,
             "meta": dict(meta or {})})

    @property
    def dropped_writes(self) -> int:
        return self._dropped_writes

    @property
    def pending(self) -> int:
        return self._write_queue.qsize() if self._write_queue is not None else 0

    async def start(self) -> None:
        if self._write_queue is None:
            self._write_queue = asyncio.Queue(maxsize=self.config.queue_maxsize)
        if self._drain_task is None or self._drain_task.done():
            self._drain_task = asyncio.create_task(self._awrite_drain())
        if self._outbox_task is None or self._outbox_task.done():
            self._outbox_task = asyncio.create_task(self._outbox_replay_loop())

    async def stop(self, deadline_s: float = SHUTDOWN_DRAIN_S) -> DrainResult:
        """Sentinel-stop the drain; conservative joined, retryable."""
        if self._outbox_task is not None:
            self._outbox_task.cancel()
            self._outbox_task = None
        q = self._write_queue
        if q is None or self._drain_task is None:
            return DrainResult(joined=True, dropped_writes=self._dropped_writes,
                               pending=self.pending)
        if self._drain_task.done():
            return DrainResult(joined=True, dropped_writes=self._dropped_writes,
                               pending=self.pending)
        await q.put(None)
        try:
            await asyncio.wait_for(asyncio.shield(self._drain_task), deadline_s)
            return DrainResult(joined=True, dropped_writes=self._dropped_writes,
                               pending=self.pending)
        except asyncio.TimeoutError:
            return DrainResult(joined=False, dropped_writes=self._dropped_writes,
                               pending=self.pending)

    async def enqueue(self, item: dict, *, admitted: bool = True) -> AdmissionResult:
        """Durable admission: outbox-first, then queue (legacy _enqueue_write).

        ``admitted`` is the host-passed primary-context gate. QueueFull
        defers to outbox replay when a durable row exists; otherwise the
        drop is counted and ERROR-logged naming the op_id (#119), with
        confirmed-vs-unconfirmed loss stated. Content is never logged.
        """
        if not admitted or not self._primary_context:
            self._decide(
                "retain_drop",
                owner=item.get("agent_identity"),
                meta={"reason": "non_primary_context",
                      "type": str(item.get("type") or "")},
            )
            return AdmissionResult(status="refused", reason="non_primary_context")
        if self._write_queue is None:
            await self.start()
        assert self._write_queue is not None
        item.setdefault("op_id", uuid.uuid4().hex)
        item.setdefault(
            "captured_at",
            datetime.datetime.now(datetime.timezone.utc).isoformat())
        await self._record_outbox(item)
        try:
            self._write_queue.put_nowait(item)
        except asyncio.QueueFull:
            if item.get("_outbox_id") is not None:
                await self._defer_outbox(item["_outbox_id"], item["_fence"], "queue full")
                logger.info(
                    "castellan write queue full; deferred outbox id=%s",
                    item["_outbox_id"])
                return AdmissionResult(status="admitted", op_id=str(item["op_id"]),
                                       reason="deferred_to_replay")
            self._dropped_writes += 1
            self.ledger.record(
                WriteOutcome(
                    Stage.ENQUEUE,
                    Kind.DROPPED,
                    session_id=str(item.get("session_id") or ""),
                )
            )
            state = item.get("_outbox_state", "absent")
            if state == "unconfirmed":
                verdict = (
                    "local queue full; database outcome unknown: an outbox record was "
                    "attempted and may exist, so replay may recover it and loss is not "
                    "confirmed"
                )
            else:
                verdict = (
                    "local queue full; no outbox store is configured, so the loss is "
                    "confirmed for this process"
                )
            logger.error(
                "castellan write queue full: dropped op_id=%s type=%s "
                "outbox=%s (dropped=%d); %s",
                item.get("op_id"), item.get("type"), state,
                self._dropped_writes, verdict,
            )
            return AdmissionResult(
                status="unconfirmed" if state == "unconfirmed" else "refused",
                op_id=str(item["op_id"]), reason="queue_full")
        if item.get("_outbox_state") == "unconfirmed":
            return AdmissionResult(status="unconfirmed", op_id=str(item["op_id"]),
                                   reason="outbox_unconfirmed")
        return AdmissionResult(status="admitted", op_id=str(item["op_id"]))

    async def _record_outbox(self, item: dict) -> None:
        """Persist the write before queuing it (async-native adaptation).

        If the database is unreachable the write stays in memory only and
        the failure is logged; absence is never claimed after an attempt.
        """
        store = self.store
        if store is None or not hasattr(store, "outbox_add"):
            item["_outbox_state"] = "absent"
            return
        payload = {k: v for k, v in item.items() if not str(k).startswith("_")}
        owner = item.get("agent_identity") or self._agent_identity or "default"
        try:
            recorded = await asyncio.wait_for(
                store.outbox_add(owner, payload, self._outbox_owner, item["op_id"]),
                timeout=self.config.outbox_add_timeout_s,
            )
        except Exception:
            item["_outbox_state"] = "unconfirmed"
            logger.warning("outbox record failed; write kept in memory only",
                           exc_info=True)
            return
        if recorded is not None:
            item["_outbox_id"], item["_fence"] = recorded
        else:
            item["_outbox_state"] = "unconfirmed"

    async def _defer_outbox(self, outbox_id: int, fence: int, reason: str) -> None:
        if self.store is None:
            return
        try:
            await self.store.outbox_unclaim(outbox_id, fence, reason)
        except Exception:
            logger.warning("outbox defer failed", exc_info=True)

    async def _awrite_drain(self) -> None:
        q = self._write_queue
        assert q is not None
        while True:
            item = await q.get()
            if item is None:
                q.task_done()  # the sentinel is bookkeeping too; leave no unfinished task
                break
            try:
                await self._awrite_item(item)
                await self._settle_outbox(item)
            except Exception as exc:
                await self._settle_outbox(item)
                if not item.get("_ledger_failed"):
                    stage = (
                        Stage.MEMORY_SQL if item.get("type") == "memory" else Stage.SQL_TURN
                    )
                    self.ledger.record(
                        WriteOutcome(
                            stage,
                            Kind.FAILED,
                            session_id=str(item.get("session_id") or ""),
                        ),
                        exc=exc,
                    )
                    item["_ledger_failed"] = True
                logger.warning("write item failed", exc_info=True)
            finally:
                q.task_done()

    async def _awrite_item(self, item: dict) -> None:
        store = self.store
        embedder = self.embedder
        if store is None or embedder is None:
            return

        if item["type"] == "turn":
            try:
                await self._awrite_turn(store, embedder, item)
            except Exception as exc:
                if not item.get("_ledger_failed"):
                    self.ledger.record(
                        WriteOutcome(
                            Stage.SQL_TURN,
                            Kind.FAILED,
                            session_id=str(item.get("session_id") or ""),
                        ),
                        exc=exc,
                    )
                    item["_ledger_failed"] = True
                logger.warning("turn write failed", exc_info=True)
            return

        embed_exc: BaseException | None = None
        try:
            vec = await embedder.embed_text(item["content"])
        except Exception as exc:
            logger.warning("memory embed failed", exc_info=True)
            vec = None
            embed_exc = exc
        if vec is None:
            self.ledger.record(
                WriteOutcome(
                    Stage.EMBED,
                    Kind.EMBED_NULL,
                    session_id=str(item.get("session_id") or ""),
                ),
                exc=embed_exc,
            )
        vec_literal = vec_to_literal(vec) if vec else None

        if item["type"] == "memory":
            action = item["action"]
            target = item["target"]
            n_targets: Optional[int] = None
            matched: Optional[int] = None
            replace_result: Optional[str] = None
            content = item["content"]
            metadata = item.get("metadata") or {}
            agent_identity = item.get("agent_identity") or self._agent_identity
            try:
                if action == "add":
                    await store.upsert_memory_entry(
                        agent_identity, target, content, vec_literal, metadata,
                    )
                elif action == "replace":
                    old_text = metadata.get("old_text") or metadata.get("replaces")
                    if old_text:
                        outcome = await store.replace_memory_entries(
                            agent_identity, target, old_text,
                            content, vec_literal, metadata,
                        )
                        # n_targets: rows this correct rewrote (0 or 1). matched: rows that
                        # contained old_text. matched > n_targets means the rest were left alone.
                        n_targets, matched = outcome.updated, outcome.matched
                        replace_result = outcome.result
                    else:
                        n_targets, matched = 0, 0  # nothing to correct: a plain insert
                        replace_result = "inserted"
                        await store.upsert_memory_entry(
                            agent_identity, target, content, vec_literal, metadata,
                        )
                elif action == "remove":
                    # Hermes sends content='' with old_text/previous_content in metadata;
                    # the store picks the one named note and never deletes on blank text.
                    removal = await store.remove_memory_from_write(
                        agent_identity, target, content, metadata,
                    )
                    n_targets, matched = int(removal.deleted), int(removal.matched)
                item["_persisted"] = True
                self._decide(
                    {"add": "retain_admit", "replace": "correct", "remove": "delete"}.get(
                        str(action), "retain_admit"),
                    owner=agent_identity,
                    target_ref=f"memory_entry:{target}",
                    meta={"memory_action": str(action),
                          **({"n_targets": n_targets} if n_targets is not None else {}),
                          **({"matched": matched} if matched is not None else {}),
                          **({"replace": replace_result} if replace_result else {})},
                )
            except Exception as exc:
                self.ledger.record(
                    WriteOutcome(
                        Stage.MEMORY_SQL,
                        Kind.FAILED,
                        session_id=str(item.get("session_id") or ""),
                    ),
                    exc=exc,
                )
                item["_ledger_failed"] = True
                logger.warning("memory write failed", exc_info=True)

    async def _reception_stage(
        self, store: Any, conv_id: int, session_id: str, role: str, content: str
    ) -> str:
        """Alias-on-write, user-span claims, uptake, and repair retraction.

        Never raises (caller guards too). Returns the claims_status stamp:
        ready|none. Assistant spans yield no claims here; model speech is
        evidence only through extraction jobs (Phase 2).
        """
        from ._reception import (
            classify_repair,
            extract_alias_equations,
            extract_assertions,
            extract_self_assertions,
            is_deictic_repair,
        )
        from ._turn_filter import segment_turn

        async def _stamp(status: str) -> str:
            try:
                await store.stamp_claims_status(conv_id, status)
            except Exception:
                logger.warning("claims_status stamp failed", exc_info=True)
            return status

        if role != "user" or not (content or "").strip():
            return await _stamp("none")
        segments = segment_turn(content)
        authored = "".join(
            content[seg.start:seg.end] for seg in segments if seg.kind == "authored"
        )
        wrote = False
        for surface, canon in extract_alias_equations(authored):
            try:
                if await store.record_alias_equation(conv_id, canon, surface):
                    wrote = True
            except Exception:
                logger.warning("alias write failed", exc_info=True)
        prior: dict | None = None
        try:
            prior = await store.previous_turn(session_id, conv_id, role="assistant")
        except Exception:
            logger.warning("previous turn lookup failed", exc_info=True)
        verdict = (
            classify_repair(str(prior.get("content") or ""), authored)
            if prior is not None
            else "unknown"
        )
        if prior is not None:
            try:
                await store.write_uptake(int(prior["id"]), conv_id, verdict)
                wrote = True
            except Exception:
                logger.warning("uptake write failed", exc_info=True)
        parsed: list[dict] = []
        try:
            for seg in segments:
                if seg.kind == "code":
                    continue
                piece = content[seg.start:seg.end]
                claims = extract_assertions(piece)
                if seg.kind == "authored":
                    # SPEC2: extract_self_assertions after extract_assertions (authored only)
                    claims.extend(extract_self_assertions(piece))
                if not claims:
                    continue
                extra: dict[str, object] = {"seg_start": seg.start, "seg_end": seg.end}
                if seg.kind == "authored":
                    parsed.extend(claims)
                else:
                    extra["speaker"] = "document"
                    extra["extractor"] = "rules_document"
                if await store.record_rule_claims(conv_id, claims, **extra):
                    wrote = True
        except Exception:
            logger.warning("claim write failed", exc_info=True)
        if prior is not None and verdict == "repaired":
            try:
                deictic = not parsed and is_deictic_repair(authored)
                if await store.record_repair(
                    int(prior["id"]), conv_id, deictic=deictic, new_claims=parsed
                ):
                    wrote = True
            except Exception:
                logger.warning("retract failed", exc_info=True)
        return await _stamp("ready" if wrote else "none")

    async def catch_up_reception(self, store: Any, limit: int = 200) -> int:
        """Reap spans left 'pending' by a crash between insert and stage."""
        try:
            rows = await store.fetch_pending_reception(limit)
        except Exception:
            logger.warning("reception catch-up lookup failed", exc_info=True)
            return 0
        done = 0
        for r in rows:
            try:
                await self._reception_stage(
                    store, int(r["id"]), str(r["session_id"]),
                    str(r.get("role") or "user"), str(r.get("content") or ""),
                )
            except Exception:
                logger.warning("reception catch-up item failed", exc_info=True)
                continue
            done += 1
        return done

    async def _resolve_previous_turn(self, store: Any, item: dict, session_id: str,
                                     owner: str | None) -> int | None:
        """The turn that preceded this one in time.

        Live items arrive in capture order, so the in-memory value is right for them.
        A replayed item may be older than turns already written, so it uses its own
        capture time: the latest stored turn captured before it.
        """
        if not item.get("_replayed"):
            prev = self._last_turn_id.get(session_id)
            if prev is not None:
                return prev
        lookup = getattr(store, "previous_turn_before", None)
        captured_at = item.get("captured_at")
        if not callable(lookup) or not owner or not captured_at:
            return None
        try:
            return await lookup(owner, session_id, captured_at)
        except Exception:
            logger.warning("previous turn lookup failed", exc_info=True)
            return None

    async def _enqueue_extraction_jobs(self, store: Any, conv_id: int, item: dict) -> None:
        """Enqueue id-only extraction jobs for a newly inserted turn. Never raises."""
        job_add = getattr(store, "job_add", None)
        if not callable(job_add):
            return
        try:
            from ._extraction_jobs import job_specs

            owner = item.get("agent_identity") or self._agent_identity
            event_time = item.get("captured_at")
            if isinstance(event_time, str):
                event_time = datetime.datetime.fromisoformat(event_time.replace("Z", "+00:00"))
            for kind, op_id, payload in job_specs(int(conv_id)):
                await job_add(
                    owner, kind, op_id, payload,
                    session_id=item.get("session_id"),
                    event_time=event_time,
                    priority=0,
                )
        except Exception:
            logger.warning("extraction job enqueue failed", exc_info=True)
            return

        config = getattr(self, "config", None)
        role = item.get("role", "user")
        extract_assistant = bool(getattr(config, "extract_assistant_replies", False))
        if (
            getattr(config, "extract_mode", "rules_only") != "rules_then_model"
            or not str("configured" if getattr(config, "extract_url_configured", False) else "" or "").strip()
            or not str("configured" if getattr(config, "extract_model_configured", False) else "" or "").strip()
            or (role != "user" and not (role == "assistant" and extract_assistant))
        ):
            return
        add_batch = getattr(store, "job_add_model_batch", None)
        if not callable(add_batch):
            logger.error("model extraction batch storage is unavailable")
            return
        try:
            content = str(item.get("content") or "")
            session_id = str(item.get("session_id") or self._session_id or "default")
            if role == "assistant":
                # Spec 4 T4.1: assistant replies skip should_enqueue_model
                # (that filter's first-person/self-assertion heuristics are
                # written for user text; speaker-aware filtering for
                # assistant text is T4.2/T4.3). Still skip trivial noise.
                if not content.strip() or _is_noise(content, role="assistant"):
                    return
                add_batch_paired = getattr(store, "job_add_model_batch_paired", None)
                paired_user_id = item.get("previous_conversation_id")
                if paired_user_id and callable(add_batch_paired):
                    await add_batch_paired(
                        owner, session_id, int(conv_id),
                        paired_with=int(paired_user_id), event_time=event_time,
                    )
                else:
                    # No known paired user turn (its user turn was dropped as
                    # noise, so there is no previous_conversation_id) -- start
                    # a standalone batch. Never fall back to
                    # job_add_model_batch's append-to-latest-pending
                    # heuristic here: that could silently attach this orphan
                    # to a different, unrelated user turn's batch.
                    add_standalone = getattr(store, "job_add_model_batch_standalone", None)
                    if callable(add_standalone):
                        await add_standalone(owner, session_id, int(conv_id), event_time=event_time)
                return

            from ._extraction_jobs import should_enqueue_model

            recent_texts = []
            pool = getattr(store, "pool", None)
            if pool is not None and owner and session_id:
                async with pool.acquire() as conn:
                    rows = await conn.fetch(
                        "SELECT content FROM conversations WHERE agent_identity = $1 "
                        "AND session_id = $2 AND role = 'user' AND id <> $3 "
                        "ORDER BY ts DESC, id DESC LIMIT 20",
                        owner, session_id, int(conv_id),
                    )
                recent_texts = [row["content"] or "" for row in rows]
            if not should_enqueue_model(content, recent_texts):
                return
            await add_batch(owner, session_id, int(conv_id), event_time=event_time)
        except Exception:
            logger.warning("model extraction batch enqueue failed", exc_info=True)

    async def _capture_work_events(self, store: Any, conv_id: int, item: dict) -> None:
        """Spec 5 T5.1: capture tool-digest work_event rows from `messages`,
        once per sync_turn call (on the assistant item -- the pair is
        already both queued durably by the time this runs). Never raises,
        never stores raw tool output."""
        config = getattr(self, "config", None)
        if not bool(getattr(config, "work_capture", False)):
            return
        if item.get("role") != "assistant":
            return
        messages = item.get("messages")
        if not isinstance(messages, list) or not messages:
            return
        capture_batch = getattr(store, "work_event_capture_batch", None)
        if not callable(capture_batch):
            return
        try:
            from ._work_capture import compute_work_events

            owner = item.get("agent_identity") or self._agent_identity
            session_id = str(item.get("session_id") or self._session_id or "default")
            events, skipped, reasons = compute_work_events(
                messages, owner=owner, session_id=session_id, span_id=int(conv_id),
                hmac_key=self._hmac_key,
            )
            if skipped:
                logger.info("work-event capture skipped %d occurrence(s): %s", skipped, reasons)
            if events:
                await capture_batch(events)
        except Exception:
            logger.warning("work-event capture failed", exc_info=True)

    async def _awrite_turn(self, store: Any, embedder: Any, item: dict) -> None:
        """Stages A–F. Never raises. B commits even if AGE / manifold fail."""
        from ._extract_nouns import candidate_label_slugs, extract_nouns

        session_id = item.get("session_id") or ""
        content = item.get("content") or ""
        # Drain overwrites enqueue hint so the second item in one sync_turn
        # sees the first item's id. C reads only this field (no SQL lookup).
        item["previous_conversation_id"] = await self._resolve_previous_turn(
            store, item, session_id, item.get("agent_identity") or self._agent_identity)
        embed_exc: BaseException | None = None
        try:
            vec = await embedder.embed_text(content)
        except Exception as exc:
            logger.warning("turn embed failed", exc_info=True)
            vec = None
            embed_exc = exc
        if vec is None:
            self.ledger.record(
                WriteOutcome(
                    Stage.EMBED,
                    Kind.EMBED_NULL,
                    session_id=session_id,
                ),
                exc=embed_exc,
            )
        vec_literal = vec_to_literal(vec) if vec else None

        try:
            inserted_turn = await store.insert_turn(
                session_id, item.get("agent_identity") or self._agent_identity,
                item.get("role") or "user", content, vec_literal,
                metadata={
                    "kind": classify_session_kind(session_id),
                    **({"op_id": str(item["op_id"])} if item.get("op_id") else {}),
                },
                include_inserted=True,
                ts=item.get("captured_at"),
            )
        except Exception as exc:
            if _is_missing_embed_version_schema(exc):
                logger.error(
                    "insert_turn failed: schema missing embed_model/embed_dim "
                    "(apply V10 before the next live insert)",
                    exc_info=True,
                )
            else:
                logger.warning("insert_turn failed", exc_info=True)
            self.ledger.record(
                WriteOutcome(
                    Stage.SQL_TURN,
                    Kind.FAILED,
                    session_id=session_id,
                ),
                exc=exc,
            )
            item["_ledger_failed"] = True
            return
        if inserted_turn is None:
            self.ledger.record(
                WriteOutcome(
                    Stage.SQL_TURN,
                    Kind.FAILED,
                    session_id=session_id,
                    detail="insert_turn returned None",
                )
            )
            item["_ledger_failed"] = True
            return
        # The row exists (new or deduplicated): the outbox entry can be cleared.
        item["_persisted"] = True
        if isinstance(inserted_turn, tuple):
            conv_id, inserted_new = inserted_turn
        else:
            conv_id, inserted_new = int(inserted_turn), True
        self._decide(
            "retain_admit",
            owner=item.get("agent_identity") or self._agent_identity,
            target_ref=conv_id,
            meta={"role": str(item.get("role") or "user"), "new": bool(inserted_new),
                  "replayed": bool(item.get("_replayed"))},
        )
        if not inserted_new:
            return
        if not item.get("_replayed"):
            self._last_turn_id[session_id] = int(conv_id)
        degraded = False
        await self._stamp_drain(
            store,
            int(conv_id),
            Kind.EMBED_NULL.value if vec is None else DRAIN_COMPLETE,
        )

        # Reception stage (spans/claims/uptake): never raises, never blocks drain.
        try:
            await self._reception_stage(
                store, int(conv_id), session_id, item.get("role") or "user", content
            )
        except Exception:
            logger.warning("reception stage failed", exc_info=True)

        await self._enqueue_extraction_jobs(store, int(conv_id), item)
        await self._capture_work_events(store, int(conv_id), item)

        vertex_id = None
        try:
            vertex_id = await self._link_turn_flower(
                store, int(conv_id), session_id, content,
                item.get("previous_conversation_id"),
            )
        except Exception as exc:
            logger.warning("flower MERGE failed", exc_info=True)
            self.ledger.record(
                WriteOutcome(
                    Stage.FLOWER,
                    Kind.GRAPH_DEGRADED,
                    session_id=session_id,
                    turn_id=int(conv_id),
                ),
                exc=exc,
            )
            degraded = True
            await self._stamp_drain(
                store, int(conv_id), Kind.GRAPH_DEGRADED.value,
            )
            vertex_id = None

        try:
            existing = []
            try:
                candidate_slugs = candidate_label_slugs(content)
                if candidate_slugs:
                    existing = await store.fetch_noun_labels_for_slugs(candidate_slugs)
            except Exception:
                logger.warning("fetch_noun_labels_for_slugs failed", exc_info=True)
            mentions = extract_nouns(
                content,
                existing_labels=existing,
                synthetic_session=str(session_id).startswith("verify-c5"),
            )
            noun_ids: list[int] = []
            if mentions:
                noun_ids = await store.write_noun_passports(
                    mentions,
                    chunk_id=f"conv_{int(conv_id)}",
                    source="conversation",
                    vertex_id=vertex_id,
                    session_id=session_id,
                    turn_id=int(conv_id),
                    graph_name=store.graph_name,
                )
        except Exception as exc:
            logger.warning("noun/passport write failed", exc_info=True)
            self.ledger.record(
                WriteOutcome(
                    Stage.NOUNS,
                    Kind.GRAPH_DEGRADED,
                    session_id=session_id,
                    turn_id=int(conv_id),
                ),
                exc=exc,
            )
            await self._stamp_drain(
                store, int(conv_id), Kind.GRAPH_DEGRADED.value,
            )
            return

        if vec is None or not mentions or len(noun_ids) < 2:
            if not degraded:
                await self._stamp_drain(
                    store,
                    int(conv_id),
                    Kind.EMBED_NULL.value if vec is None else DRAIN_COMPLETE,
                )
            return
        try:
            pairs: list[tuple[int, int]] = []
            src_vecs: dict[int, list[float]] = {}
            confs: dict[tuple[int, int], float] = {}
            # Batched (not one embed_text() call per mention -- found via
            # the LongMemEval ingest-timing profile: this loop was ~67%
            # of total ingest wall time, ~4.6 embed calls per landed
            # turn-item, see docs/evals/longmemeval/ingest_timing_profile.json).
            labels = [mentions[i].label for i in range(len(noun_ids) - 1)]
            try:
                batch_vecs = await embedder.embed_texts(labels)
            except Exception:
                batch_vecs = [None] * len(labels)
            for i in range(len(noun_ids) - 1):
                src_id, tgt_id = noun_ids[i], noun_ids[i + 1]
                pairs.append((src_id, tgt_id))
                confs[(src_id, tgt_id)] = float(mentions[i].conf)
                src_vec = batch_vecs[i] if i < len(batch_vecs) else None
                if src_vec:
                    src_vecs[src_id] = src_vec
            if pairs:
                await store.upsert_mentions_chain(
                    pairs,
                    turn_id=int(conv_id),
                    turn_vec=vec,
                    src_vecs=src_vecs,
                    confs=confs,
                )
        except Exception as exc:
            logger.warning("mentions chain failed", exc_info=True)
            self.ledger.record(
                WriteOutcome(
                    Stage.MENTIONS,
                    Kind.GRAPH_DEGRADED,
                    session_id=session_id,
                    turn_id=int(conv_id),
                ),
                exc=exc,
            )
            await self._stamp_drain(
                store, int(conv_id), Kind.GRAPH_DEGRADED.value,
            )
            return
        if not degraded:
            await self._stamp_drain(store, int(conv_id), DRAIN_COMPLETE)

    async def _stamp_drain(self, store: Any, turn_id: int, status: str) -> None:
        """Persist C–F outcome. Must not raise; stamp failure is not L1 FAILED."""
        try:
            await store.set_drain_status(turn_id, status)
        except Exception:
            logger.warning("drain_status stamp failed", exc_info=True)

    async def _link_turn_flower(
        self,
        store: Any,
        conv_id: int,
        session_id: str,
        content: str,
        previous_conversation_id: Any,
    ) -> int | None:
        try:
            await store.ensure_flower_labels()
        except Exception:
            logger.warning("ensure_flower_labels failed", exc_info=True)
        turn_content = (content or "")[:200]
        turn_props = {
            "name": f"turn_{conv_id}",
            "session_id": session_id,
            "turn_id": int(conv_id),
            "content": turn_content,
            "created_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        }
        try:
            vids_turn = await store.merge_vertices_batched([("Turn", turn_props)])
            turn_vid_str = vids_turn[0] if vids_turn else None
            if not turn_vid_str:
                return None
            turn_vid = int(turn_vid_str)
        except Exception:
            logger.warning("Turn vertex merge failed", exc_info=True)
            return None
        now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
        edges: list[tuple[str, int, int]] = []
        edge_props: dict[tuple[str, int, int], dict] = {}
        if session_id:
            try:
                sess_vids = await store.merge_vertices_batched(
                    [("Session", {
                        "name": session_id,
                        "kind": classify_session_kind(session_id),
                        "created_at": now_iso,
                    })]
                )
                sess_vid = int(sess_vids[0]) if sess_vids and sess_vids[0] else None
                if sess_vid:
                    edges.append(("IN_SESSION", turn_vid, sess_vid))
                    edge_props[("IN_SESSION", turn_vid, sess_vid)] = {
                        "weight": 1.0, "cosine": 1.0, "created_at": now_iso,
                    }
            except Exception:
                logger.warning("Session vertex merge failed", exc_info=True)
            prev_id = previous_conversation_id
            if prev_id:
                try:
                    prev_vids = await store.merge_vertices_batched(
                        [("Turn", {"name": f"turn_{int(prev_id)}"})]
                    )
                    prev_vid = int(prev_vids[0]) if prev_vids and prev_vids[0] else None
                    if prev_vid:
                        edges.append(("NEXT", prev_vid, turn_vid))
                        edge_props[("NEXT", prev_vid, turn_vid)] = {
                            "weight": 1.0, "cosine": 1.0, "created_at": now_iso,
                        }
                except Exception:
                    logger.warning("NEXT edge failed", exc_info=True)
        if edges:
            try:
                await store.merge_edges_batched(edges, edge_props=edge_props)
            except Exception:
                logger.warning("turn flower edge merge failed", exc_info=True)
        return turn_vid

    async def _settle_outbox(self, item: dict) -> None:
        """Delete the outbox row once the write landed; otherwise hand it back."""
        outbox_id = item.get("_outbox_id")
        if outbox_id is None or self.store is None:
            return
        fence = int(item.get("_fence") or 0)
        try:
            # Fenced: if this worker's lease expired and another claimed the row, these
            # are no-ops; the other worker settles it (its write is idempotent by op_id).
            if item.get("_persisted"):
                await self.store.outbox_done(outbox_id, fence)
            else:
                await self.store.outbox_unclaim(outbox_id, fence, "write not persisted")
        except Exception:
            logger.warning("outbox settle failed id=%s", outbox_id, exc_info=True)

    async def _replay_outbox(self, limit: int = 200) -> int:
        """Queue rows left by a full queue, a shutdown, or a crash."""
        store, q = self.store, self._write_queue
        if store is None or q is None or not hasattr(store, "outbox_claim_stale"):
            return 0
        free = max(0, q.maxsize - q.qsize() if q.maxsize else limit)
        if free == 0:
            return 0
        rows = await store.outbox_claim_stale(self._outbox_owner, min(limit, free))
        queued = 0
        for outbox_id, fence, payload in rows:
            payload["_outbox_id"], payload["_fence"], payload["_replayed"] = outbox_id, fence, True
            try:
                q.put_nowait(payload)
                queued += 1
            except asyncio.QueueFull:
                await store.outbox_unclaim(outbox_id, fence, "queue full on replay")
        if queued:
            logger.info("hermes-librarian outbox replay queued=%d", queued)
        return queued

    async def _outbox_replay_loop(self) -> None:
        while True:
            try:
                await self._replay_outbox()
            except Exception:
                logger.warning("outbox replay failed", exc_info=True)
            await asyncio.sleep(self.config.outbox_replay_interval_s)
