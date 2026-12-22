"""Core extraction jobs: settings, worker, publish orchestration (PR 4a).

Extracted from the legacy extraction worker/publish/model-client/work
cluster under #310/#334. Bodies are identical modulo disclosed
adaptations: ``provider.config`` is the frozen
:class:`_ExtractionSettings`, provider attributes (store, embedder,
model callable, worker identity, HMAC key) are engine parameters,
model URL/model strings and credentials stay host-side (settings carry
configured-or-not booleans and the core receives a ``ModelFn | None``
callable), decision/diagnostic emission is diagnostics-out
(``engine.decisions``), and session-end thread bridging stays
host/adapter-side (core methods are async-native). Semantics are
legacy-exact: at-least-once delivery with lease/fence checks and
idempotent sinks -- no exactly-once claim. Private service; no public
binding in this slice.
"""
from __future__ import annotations

import asyncio
import datetime
import inspect
import logging
import os
import socket
import uuid
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Optional, Sequence

from ._extract_publish import publish_model, publish_rules
from ._model_extract import ModelBatchInput, grounded_claims
from ._turn_filter import _is_noise
from ._work_status import classify_verdict, infer_status


@dataclass(frozen=True)
class _ExtractionSettings:
    """Frozen extraction settings; defaults are legacy config.py defaults.

    ``extract_url_configured``/``extract_model_configured`` are
    configured-or-not booleans: URL/model strings and credentials stay
    host-side; the core needs only the enqueue/model gate decisions.
    ``work_verify_repo_roots`` is a tuple (legacy config holds a list;
    frozen settings must be hashable/immutable).
    """

    extract_mode: str = "rules_only"
    extract_model_schema: str = "json_object"
    extract_timeout_s: float = 60.0
    extract_assistant_replies: bool = False
    quantity_aggregate: bool = False
    work_capture: bool = False
    work_verify_repo_roots: tuple[str, ...] = ()
    extract_url_configured: bool = False
    extract_model_configured: bool = False

    def __post_init__(self) -> None:
        if self.extract_mode not in ("rules_only", "rules_then_model"):
            raise ValueError(
                f"invalid extract_mode {self.extract_mode!r}; "
                "expected 'rules_only' or 'rules_then_model'")
        if self.extract_model_schema not in ("json_object", "json_schema"):
            raise ValueError(
                f"invalid extract_model_schema {self.extract_model_schema!r}; "
                "expected 'json_object' or 'json_schema'")
        # Normalize a legacy-style list of repo roots to the frozen tuple.
        object.__setattr__(
            self, "work_verify_repo_roots",
            tuple(str(p) for p in self.work_verify_repo_roots))


@dataclass(frozen=True)
class JobOutcome:
    """Per-job outcome of one extraction pass (diagnostics-out).

    ``status`` is one of done | retry | failed | stale-fence | empty.
    ``empty`` means no job of that kind was claimable this pass.
    """

    kind: str
    status: str
    job_id: int | None = None
    detail: str = ""


@dataclass(frozen=True)
class ExtractionResult:
    """One ``run_once`` pass: per-kind finished counts + per-job outcomes."""

    rules: int = 0
    model: int = 0
    work: int = 0
    outcomes: tuple[JobOutcome, ...] = field(default_factory=tuple)

    @property
    def finished(self) -> int:
        return self.rules + self.model + self.work

logger = logging.getLogger(__name__)

RULES_LEASE_S = 60.0
MODEL_LEASE_S = 120.0
WORK_LEASE_S = 120.0
IDLE_INTERVAL_S = 5.0
WORK_VERSION = "1"  # versions.py, identical value

# 2026-11-24, Spec 7 status-window fix: how far past a segment's own
# last_span_id the status-inference pass may look for the user's first
# real reply (find_status_lookahead_spans stops at and includes it, or
# returns nothing within this many rows). Chosen generously enough to
# cross a few assistant/tool turns of narration before the user's next
# message, without scanning deep into what is very likely a separate,
# unrelated later segment if nothing shows up this soon.
_STATUS_LOOKAHEAD_CAP = 40

# 2026-11-20 fix: a compaction/handoff summary, or other synthetic
# scaffolding row (background-process notice, async delegation complete,
# skill-invocation notice, planning-state marker, etc.), is injected
# verbatim as a user-role span and strip_memory_blocks does not remove
# it (it is reference material, not injected memory). Picking one as
# ask_span made the "ask" of a work_item a boilerplate marker instead of
# what the user actually asked in that session. Prefix list mirrors
# hermes-agent's own _SYNTHETIC_USER_ROW_PREFIXES
# (agent/context_compressor.py) -- same convention, no cross-repo import
# (this package has none).
_SYNTHETIC_USER_ROW_PREFIXES = (
    "[System:", "[CONTEXT", "[PRIOR CONTEXT", "[IMPORTANT:", "[Your active task list",
    "[Planning state preserved", "[ASYNC DELEGATION", "[OUT-OF-BAND", "Cronjob Response:",
)


def _is_synthetic_user_row(text: str) -> bool:
    head = (text or "")[:200].lstrip()
    return head.startswith(_SYNTHETIC_USER_ROW_PREFIXES)

ModelFn = Callable[[ModelBatchInput], Any]
EmbedFn = Callable[[Sequence[str]], Awaitable[list]]

async def _load_model_batch_input(conn, span_ids: Sequence[int], owner: str, *,
                                  allow_assistant: bool = False) -> Optional[ModelBatchInput]:
    from ._reception import extract_assertions, extract_self_assertions
    from ._turn_filter import segment_turn, strip_memory_blocks

    allowed_roles = ("user", "assistant") if allow_assistant else ("user",)
    turns = []
    rule_findings = []
    for span_id in span_ids:
        span = await conn.fetchrow(
            "SELECT id, session_id, content, role FROM conversations "
            "WHERE id = $1 AND agent_identity = $2",
            int(span_id), owner,
        )
        if span is None or span["role"] not in allowed_roles or not (span["content"] or "").strip():
            continue
        role = str(span["role"])
        # T4.3: the stripper runs before anything else touches the text --
        # an injected <memory>/<PAST_CONTEXT>/<grounded_facts>/
        # <supporting_turns> block must never feed back into extraction
        # (would otherwise let the system confirm its own injected memory).
        text = strip_memory_blocks(str(span["content"]))
        authored = "".join(
            text[seg.start:seg.end] for seg in segment_turn(text) if seg.kind == "authored"
        )
        if not authored.strip():
            continue
        previous = await conn.fetchrow(
            "SELECT content FROM conversations "
            "WHERE session_id = $1 AND agent_identity = $2 AND id < $3 "
            "ORDER BY id DESC LIMIT 1",
            span["session_id"], owner, int(span_id),
        )
        turns.append({
            "span_id": int(span_id),
            "text": authored,
            "context": str(previous["content"]) if previous and previous["content"] else "",
            "speaker": role,
        })
        if role == "user":
            # Site 1 invariant: rules stay user-only, including the
            # rule_findings hints passed alongside the model prompt.
            rule_findings.extend(
                {"span_id": int(span_id), **claim} for claim in extract_assertions(authored)
            )
            # SPEC2: extract_self_assertions after extract_assertions (authored segments only)
            rule_findings.extend(
                {"span_id": int(span_id), **claim} for claim in extract_self_assertions(authored)
            )
    if not turns:
        return None
    verbs = {r["verb"] for r in await conn.fetch("SELECT verb FROM verb")}
    return ModelBatchInput(turns=turns, rule_findings=rule_findings, verbs=verbs)

async def _settle_failure(store, job_id: int, fence: int, kind: str, exc: Exception) -> str:
    """Legacy _settle_failure, adapted to return the outcome status
    (retry | failed | stale-fence) for ExtractionResult diagnostics.
    Retry via job_retry with the truncated error; never raises."""
    logger.warning("extraction %s job %s failed: %s", kind, job_id, exc, exc_info=True)
    try:
        status = await store.job_retry(job_id, fence, f"{type(exc).__name__}: {exc}"[:500])
    except Exception:
        logger.warning("extraction %s job %s retry settle failed", kind, job_id, exc_info=True)
        return "retry"
    return {"retryable": "retry", "failed": "failed"}.get(status, "stale-fence")


def _done_outcome(kind: str, job_id: int, settled: bool) -> JobOutcome:
    return JobOutcome(kind, "done" if settled else "stale-fence", int(job_id))

async def _run_rules(store, worker: str, embed: EmbedFn, *, quantities: bool = False) -> JobOutcome:
    claimed = await store.job_claim("extract_rules", worker, 1, lease_s=RULES_LEASE_S,
                                    session_ordered=True, defer_backfill=True)
    if not claimed:
        return JobOutcome("extract_rules", "empty")
    job_id, fence, _payload = claimed[0]
    try:
        async with store.pool.acquire() as conn:
            await publish_rules(conn, embed, job_id, fence, quantities=quantities)
            # publish_rules settles inside its transaction; a stale fence
            # wrote nothing and left the job leased to its new holder.
            status = await conn.fetchval(
                "SELECT status FROM durable_job WHERE id = $1", int(job_id))
    except Exception as exc:
        outcome = await _settle_failure(store, job_id, fence, "extract_rules", exc)
        return JobOutcome("extract_rules", outcome, int(job_id))
    return _done_outcome("extract_rules", job_id, status == "done")

async def _run_model(store, worker: str, model: ModelFn, embed: EmbedFn, *,
                     allow_assistant: bool = False) -> JobOutcome:
    claimed = await store.job_claim("extract_model", worker, 1, lease_s=MODEL_LEASE_S,
                                    session_ordered=True, defer_backfill=True,
                                    ready_model_batch=True)
    if not claimed:
        return JobOutcome("extract_model", "empty")
    job_id, fence, payload = claimed[0]
    try:
        # Read everything the model needs, then release the connection: a slow
        # model must not pin a pool connection that prefetch also uses.
        async with store.pool.acquire() as conn:
            owner_row = await conn.fetchrow(
                "SELECT owner, payload FROM durable_job WHERE id = $1", int(job_id)
            )
            span_ids = payload.get("span_ids", [payload.get("span_id")])
            loaded = await _load_model_batch_input(
                conn, [int(span_id) for span_id in span_ids if span_id is not None],
                owner_row["owner"], allow_assistant=allow_assistant,
            )
        if loaded is None:
            return _done_outcome("extract_model", job_id, await store.job_done(job_id, fence))
        record_call = getattr(store, "job_record_model_call", None)
        if callable(record_call) and not await record_call(job_id, fence):
            return JobOutcome("extract_model", "stale-fence", int(job_id))
        raw = model(loaded)
        if inspect.isawaitable(raw):
            raw = await raw
        turn_text_by_id = {int(turn["span_id"]): str(turn["text"]) for turn in loaded.turns}
        turn_speaker_by_id = {
            int(turn["span_id"]): str(turn.get("speaker") or "user") for turn in loaded.turns
        }
        claims = []
        raw_claims = raw.get("claims", []) if isinstance(raw, dict) else []
        for candidate in raw_claims if isinstance(raw_claims, list) else []:
            if not isinstance(candidate, dict):
                continue
            span_id = candidate.get("span_id")
            if not isinstance(span_id, int) or isinstance(span_id, bool):
                continue
            turn = turn_text_by_id.get(span_id)
            if turn is None:
                continue
            speaker = turn_speaker_by_id.get(span_id, "user")
            accepted = grounded_claims(
                {"claims": [candidate]}, turn, [], loaded.verbs, speaker=speaker,
            )
            claims.extend({**claim, "span_id": span_id} for claim in accepted)
        usage = raw.get("_usage") if isinstance(raw, dict) else None
        if isinstance(usage, dict):
            prompt_tokens = usage.get("prompt_tokens")
            completion_tokens = usage.get("completion_tokens")
            if not isinstance(prompt_tokens, int) or isinstance(prompt_tokens, bool):
                prompt_tokens = None
            if not isinstance(completion_tokens, int) or isinstance(completion_tokens, bool):
                completion_tokens = None
            record_tokens = getattr(store, "job_record_model_tokens", None)
            if callable(record_tokens) and not await record_tokens(
                job_id, fence, prompt_tokens, completion_tokens
            ):
                return JobOutcome("extract_model", "stale-fence", int(job_id))
        async with store.pool.acquire() as conn:
            await publish_model(conn, embed, claims, job_id, fence)
        # publish_model embeds but does not settle; a stale fence makes this False.
        return _done_outcome("extract_model", job_id, await store.job_done(job_id, fence))
    except Exception as exc:
        outcome = await _settle_failure(store, job_id, fence, "extract_model", exc)
        return JobOutcome("extract_model", outcome, int(job_id))

_SUMMARY_CHARS = 300

def _bounded_excerpt(text: str) -> str:
    """Spec 5 T5.6: ask_summary/outcome_summary are rule-based extractive
    summaries (whole leading sentences, never cut mid-word/mid-sentence),
    not pasted text and not a model's -- gate G3's precedent (stay on
    rules until a model wins a bake-off) applies here too. Delegates to
    _work_summarize.extractive_summary; kept under this name so call
    sites below didn't need to change."""
    from ._work_summarize import extractive_summary
    return extractive_summary(text, _SUMMARY_CHARS)

async def _run_work(
    store, worker: str, repo_roots: Optional[list] = None, hmac_key: Optional[bytes] = None,
) -> JobOutcome:
    """Spec 5 T5.3+T5.4+T5.5: claim and process one `extract_work` job.
    Strips memory blocks before anything else touches the text, infers
    status via work_status.infer_status's priority order, supersedes an
    existing current item under an owner/topic lock, and (T5.5) runs
    verify_work_artifacts against repo_roots for whatever work_artifact
    rows already exist for the resulting item -- outside the DB
    transaction, since verification does its own filesystem/subprocess
    I/O. Idempotent on the job's own op_id via
    ON CONFLICT (owner, source_op_id) DO NOTHING. Never raises."""
    from ._turn_boundaries import find_status_lookahead_spans
    from ._turn_filter import segment_turn, strip_memory_blocks

    claimed = await store.job_claim("extract_work", worker, 1, lease_s=WORK_LEASE_S,
                                    session_ordered=True)
    if not claimed:
        return JobOutcome("extract_work", "empty")
    job_id, fence, payload = claimed[0]
    try:
        async with store.pool.acquire() as conn:
            job_row = await conn.fetchrow(
                "SELECT owner, op_id FROM durable_job WHERE id = $1", int(job_id),
            )
            if job_row is None:
                return _done_outcome("extract_work", job_id, await store.job_done(job_id, fence))
            owner = str(job_row["owner"])
            op_id = str(job_row["op_id"])
            session_id = str(payload.get("session_id") or "")
            first_id = payload.get("first_span_id")
            last_id = payload.get("last_span_id")
            if not session_id or first_id is None or last_id is None:
                return _done_outcome("extract_work", job_id, await store.job_done(job_id, fence))

            spans = await conn.fetch(
                "SELECT id, role, content FROM conversations "
                "WHERE agent_identity = $1 AND session_id = $2 AND id BETWEEN $3 AND $4 "
                "ORDER BY id",
                owner, session_id, int(first_id), int(last_id),
            )
            if not spans:
                return _done_outcome("extract_work", job_id, await store.job_done(job_id, fence))

            # T4.3: strip injected memory blocks before anything else
            # touches the text, so a reply quoting its own injected
            # memory can never feed back into a work item.
            authored_by_span: dict[int, str] = {}
            for span in spans:
                stripped = strip_memory_blocks(str(span["content"] or ""))
                authored = "".join(
                    stripped[seg.start:seg.end]
                    for seg in segment_turn(stripped) if seg.kind == "authored"
                )
                if authored.strip():
                    authored_by_span[int(span["id"])] = authored

            if not authored_by_span:
                return _done_outcome("extract_work", job_id, await store.job_done(job_id, fence))

            user_spans = [s for s in spans if s["role"] == "user" and int(s["id"]) in authored_by_span]
            assistant_spans = [
                s for s in spans if s["role"] == "assistant" and int(s["id"]) in authored_by_span
            ]
            # Prefer the first genuine (non-synthetic) user span as the
            # ask; fall back to the marker itself only if that is all
            # there is, so a session with nothing else still gets an ask.
            non_synthetic_user_spans = [
                s for s in user_spans
                if not _is_synthetic_user_row(authored_by_span.get(int(s["id"]), ""))
            ]
            ask_span = (
                non_synthetic_user_spans[0] if non_synthetic_user_spans
                else user_spans[0] if user_spans
                else spans[0]
            )
            ask_span_id = int(ask_span["id"])
            ask_summary = _bounded_excerpt(authored_by_span.get(ask_span_id, ""))

            outcome_span = assistant_spans[-1] if assistant_spans else None
            outcome_span_id = int(outcome_span["id"]) if outcome_span is not None else None
            outcome_summary = (
                _bounded_excerpt(authored_by_span[outcome_span_id])
                if outcome_span_id is not None else None
            )

            # T5.4: status-source priority -- an explicit, unambiguous
            # user verdict span outranks eval/test status in work_event,
            # which outranks 'unknown'. Self-reports (assistant-only
            # accounts, even success-sounding ones like "tests pass")
            # never appear in user_verdicts at all -- only USER spans do.
            # The LAST matching user span wins (chronological override:
            # a later turn can always reverse an earlier abandon/confirm).
            reason_span_id: Optional[int] = None
            reason_event_id: Optional[int] = None
            status = "unknown"
            reason: Optional[str] = None
            matched_user_span_id: Optional[int] = None
            for user_span in user_spans:
                span_id = int(user_span["id"])
                verdict = classify_verdict(authored_by_span[span_id])
                if verdict is not None:
                    matched_user_span_id = span_id
                    status, reason = verdict, f"explicit user verdict: {verdict}"
            if matched_user_span_id is not None:
                reason_span_id = matched_user_span_id
            else:
                # Spec 7 status-window fix: the confirmation (if any) may
                # live in the NEXT segment -- the one the user's own real
                # reply opens. Look past this segment's own end, up to and
                # including that first real reply, capped at
                # _STATUS_LOOKAHEAD_CAP rows so this never scans deep into
                # an unrelated later part of the session.
                lookahead_rows = await conn.fetch(
                    "SELECT id, role, content FROM conversations "
                    "WHERE agent_identity = $1 AND session_id = $2 AND id > $3 "
                    "ORDER BY id LIMIT $4",
                    owner, session_id, int(last_id), _STATUS_LOOKAHEAD_CAP,
                )
                lookahead_candidates = find_status_lookahead_spans(
                    lookahead_rows, cap=_STATUS_LOOKAHEAD_CAP,
                )
                for candidate in lookahead_candidates:
                    candidate_id = int(candidate["id"])
                    stripped = strip_memory_blocks(str(candidate["content"] or ""))
                    authored = "".join(
                        stripped[seg.start:seg.end]
                        for seg in segment_turn(stripped) if seg.kind == "authored"
                    )
                    if not authored.strip():
                        continue
                    verdict = classify_verdict(authored)
                    if verdict is not None:
                        matched_user_span_id = candidate_id
                        status, reason = verdict, f"explicit user verdict: {verdict}"
                if matched_user_span_id is not None:
                    reason_span_id = matched_user_span_id

            if matched_user_span_id is None:
                event_rows = await conn.fetch(
                    "SELECT id, status_code FROM work_event "
                    "WHERE owner = $1 AND session_id = $2 AND span_id BETWEEN $3 AND $4 "
                    "ORDER BY id",
                    owner, session_id, int(first_id), int(last_id),
                )
                codes = [row["status_code"] for row in event_rows if row["status_code"] is not None]
                status, reason = infer_status(user_verdicts=[], work_event_status_codes=codes)
                if status == "failed":
                    # A success code alone never reaches here (infer_status
                    # leaves it 'unknown' -- see work_status.py) -- only a
                    # genuine failure code needs a reason_event_id.
                    representative = next(
                        (row for row in event_rows if row["status_code"] not in (None, 0)),
                        None,
                    )
                    if representative is not None:
                        reason_event_id = int(representative["id"])

            # T5.6 gap (closed 2026-11-21): outcome_summary is built from
            # leading sentences of conversation text, which includes the
            # assistant's own turns -- those can carry the same
            # false-claim risk as a bare "I fixed X, tests pass." self-
            # report. When status settles at 'unknown' (no independent
            # confirmation at all from either tier), label the outcome
            # explicitly as the assistant's own account rather than let
            # it read as settled fact. ask_summary never needs this: it
            # is always drawn from a USER span (see ask_span above), so
            # it is already "the user's own words," not a self-report.
            if status == "unknown" and outcome_summary:
                outcome_summary = f"(assistant's account, unconfirmed) {outcome_summary}"

            # Spec 7 T7.3: segment-scoped, not session-scoped, so distinct
            # segments of the same session never supersede each other --
            # supersession still means "a later attempt at the same
            # topic_key," which is now "the same segment position," not
            # "the same session." first_id is the segment's own first
            # span id (stable, order-preserving), set by T7.2's caller.
            topic_key = f"session:{session_id}:{first_id}"
            resulting_item_id: Optional[int] = None
            async with conn.transaction():
                # T5.3: "under an owner/topic lock, insert the successor,
                # upsert work_item_current, and mark the predecessor
                # superseded in the same transaction." Same advisory-lock
                # convention as store_claims.py's timeline lock.
                await conn.execute(
                    "SELECT pg_advisory_xact_lock(hashtextextended($1, 0))",
                    f"work_item_current|{owner}|{topic_key}",
                )
                predecessor = await conn.fetchrow(
                    "SELECT work_item_id FROM work_item_current WHERE owner = $1 AND topic_key = $2",
                    owner, topic_key,
                )
                item_row = await conn.fetchrow(
                    "INSERT INTO work_item (owner, session_id, topic_key, source_op_id, "
                    "ask_summary, outcome_summary, status, reason, reason_span_id, "
                    "reason_event_id, ask_span_id, outcome_span_id, extractor_version) "
                    "VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13) "
                    "ON CONFLICT (owner, source_op_id) DO NOTHING "
                    "RETURNING id",
                    owner, session_id, topic_key, op_id, ask_summary, outcome_summary,
                    status, reason, reason_span_id, reason_event_id,
                    ask_span_id, outcome_span_id, WORK_VERSION,
                )
                if item_row is not None:
                    new_id = int(item_row["id"])
                    resulting_item_id = new_id
                    predecessor_id = int(predecessor["work_item_id"]) if predecessor else None
                    if predecessor_id is not None and predecessor_id != new_id:
                        await conn.execute(
                            "UPDATE work_item SET superseded_by = $1 WHERE id = $2 AND owner = $3",
                            new_id, predecessor_id, owner,
                        )
                    await conn.execute(
                        "INSERT INTO work_item_current (owner, topic_key, work_item_id) "
                        "VALUES ($1, $2, $3) "
                        "ON CONFLICT (owner, topic_key) DO UPDATE SET work_item_id = EXCLUDED.work_item_id",
                        owner, topic_key, new_id,
                    )
                else:
                    # Retry of an already-settled job: still need the
                    # item's id for T5.5 verification below.
                    existing = await conn.fetchrow(
                        "SELECT id FROM work_item WHERE owner = $1 AND source_op_id = $2",
                        owner, op_id,
                    )
                    resulting_item_id = int(existing["id"]) if existing is not None else None
        # T5.5: verification is deliberately outside the DB transaction
        # above -- it runs real subprocess/filesystem I/O, which must
        # never hold a DB transaction open. "Never at prefetch" is
        # satisfied structurally: this only runs from inside _run_work.
        if resulting_item_id is not None and repo_roots:
            await store.verify_work_artifacts(owner, resulting_item_id, list(repo_roots), hmac_key)
        return _done_outcome("extract_work", job_id, await store.job_done(job_id, fence))
    except Exception as exc:
        outcome = await _settle_failure(store, job_id, fence, "extract_work", exc)
        return JobOutcome("extract_work", outcome, int(job_id))


async def run_extraction_once(
    store, *, embed: EmbedFn, model: Optional[ModelFn],
    settings: _ExtractionSettings | None = None, worker: str = "extraction",
    hmac_key: Optional[bytes] = None,
) -> ExtractionResult:
    """Claim and settle at most one rules, one model and one work job.

    Legacy ``run_extraction_once(provider, store, ...)`` adapted:
    provider config/attributes are the frozen settings + parameters.
    With ``model=None`` the model tier is skipped and its jobs stay
    queued; the work tier runs only when ``settings.work_capture``.
    Never raises; per-job outcomes are returned, not just a count.
    """
    config = settings or _ExtractionSettings()
    outcomes: list[JobOutcome] = []
    steps = (
        lambda: _run_rules(store, worker, embed,
                           quantities=config.quantity_aggregate),
        (lambda: _run_model(store, worker, model, embed,
                            allow_assistant=config.extract_assistant_replies))
        if model is not None else None,
        (lambda: _run_work(store, worker, list(config.work_verify_repo_roots),
                           hmac_key))
        if config.work_capture else None,
    )
    for step in steps:
        if step is None:
            continue
        try:
            outcomes.append(await step())
        except Exception:
            logger.warning("extraction step failed", exc_info=True)
    done = {o.kind: 1 for o in outcomes if o.status == "done"}
    return ExtractionResult(
        rules=done.get("extract_rules", 0),
        model=done.get("extract_model", 0),
        work=done.get("extract_work", 0),
        outcomes=tuple(outcomes),
    )


async def extraction_loop(engine: "ExtractionEngine") -> None:
    """Poll for extraction work until cancelled (legacy extraction_loop,
    provider adapted to the engine). Runs off the prompt path."""
    while True:
        finished = 0
        try:
            finished = (await engine.run_once()).finished
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning("extraction loop iteration failed", exc_info=True)
        await asyncio.sleep(0 if finished else IDLE_INTERVAL_S)


def _extract_work_op_id(session_id: str, first_span_id: int, last_span_id: int) -> str:
    """Legacy provider._extract_work_op_id, identical body: deterministic
    from the session's span range, so a repeated session-end enqueue is
    a silent ON CONFLICT no-op."""
    return f"extract_work:{session_id}:{first_span_id}-{last_span_id}"


def _extract_work_payload(owner: str, session_id: str, first_span_id: int,
                          last_span_id: int) -> dict[str, Any]:
    """Legacy provider._extract_work_payload, identical body (ids only)."""
    return {
        "owner": owner, "session_id": session_id,
        "first_span_id": first_span_id, "last_span_id": last_span_id,
    }


class ExtractionEngine:
    """Extraction worker engine: enqueue, flush, one pass, poll loop.

    ``embed`` is an embed-texts callable (or an embedder object with
    ``embed_texts``); ``model`` is a ``ModelFn | None`` callable whose
    endpoint/credentials the host owns; ``hmac_key`` is key bytes, a
    callable returning them (re-read per pass, legacy rotation
    semantics), or None (no artifact content hash). ``decisions`` is
    the diagnostics-out sink (host binding is a later slice).
    """

    def __init__(
        self,
        store: Any,
        embed: Any,
        settings: _ExtractionSettings | None = None,
        *,
        model: Optional[ModelFn] = None,
        worker: str | None = None,
        hmac_key: Any = None,
    ) -> None:
        self.store = store
        self.embed = embed.embed_texts if hasattr(embed, "embed_texts") else embed
        self.config = settings or _ExtractionSettings()
        self.model = model
        self.worker = worker or (
            f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:8]}")
        self._hmac_key = hmac_key
        self.decisions: list[dict] = []
        self._task: Optional[asyncio.Task] = None

    def _artifact_hmac_key(self) -> Optional[bytes]:
        key = self._hmac_key() if callable(self._hmac_key) else self._hmac_key
        return key if isinstance(key, (bytes, bytearray)) else None

    async def run_once(self) -> ExtractionResult:
        result = await run_extraction_once(
            self.store, embed=self.embed, model=self.model,
            settings=self.config, worker=self.worker,
            hmac_key=self._artifact_hmac_key())
        for outcome in result.outcomes:
            self.decisions.append({
                "kind": "extraction_job", "job_kind": outcome.kind,
                "status": outcome.status, "job_id": outcome.job_id})
        return result

    async def start(self) -> None:
        """Start the 5s poll loop (legacy extraction_loop task)."""
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(extraction_loop(self))

    async def stop(self, deadline_s: float = 5.0) -> bool:
        """Cancel the poll loop; True when it joined within the deadline.

        A job mid-pass keeps its lease and is retried after expiry
        (at-least-once); stop never settles a job it did not finish.
        """
        task, self._task = self._task, None
        if task is None or task.done():
            return True
        task.cancel()
        try:
            await asyncio.wait_for(asyncio.shield(task), deadline_s)
        except asyncio.CancelledError:
            return task.done()
        except asyncio.TimeoutError:
            return False
        return True

    async def enqueue_for_turn(
        self, owner: str, session_id: str, span_id: int, *,
        role: str = "user", content: str = "",
        previous_conversation_id: int | None = None,
        event_time: Any = None,
    ) -> None:
        """Enqueue id-only extraction jobs for one stored turn. Never raises.

        Body adapted from the core ingestion stage
        (``_ingest.WriteEngine._enqueue_extraction_jobs``, itself the
        legacy provider enqueue): rules job always; model batch only
        when mode + configured booleans + role gate pass, assistant
        replies paired/standalone, user turns gated by
        ``should_enqueue_model`` against recent session texts. Batch
        accumulation itself is the existing core store code.
        """
        store = self.store
        job_add = getattr(store, "job_add", None)
        if not callable(job_add):
            return
        try:
            from ._extraction_jobs import job_specs

            if isinstance(event_time, str):
                event_time = datetime.datetime.fromisoformat(
                    event_time.replace("Z", "+00:00"))
            for kind, op_id, payload in job_specs(int(span_id)):
                await job_add(
                    owner, kind, op_id, payload,
                    session_id=session_id, event_time=event_time, priority=0)
        except Exception:
            logger.warning("extraction job enqueue failed", exc_info=True)
            return

        config = self.config
        extract_assistant = bool(config.extract_assistant_replies)
        if (
            config.extract_mode != "rules_then_model"
            or not config.extract_url_configured
            or not config.extract_model_configured
            or (role != "user" and not (role == "assistant" and extract_assistant))
        ):
            return
        add_batch = getattr(store, "job_add_model_batch", None)
        if not callable(add_batch):
            logger.error("model extraction batch storage is unavailable")
            return
        try:
            session = str(session_id or "default")
            if role == "assistant":
                if not content.strip() or _is_noise(content, role="assistant"):
                    return
                add_batch_paired = getattr(store, "job_add_model_batch_paired", None)
                if previous_conversation_id and callable(add_batch_paired):
                    await add_batch_paired(
                        owner, session, int(span_id),
                        paired_with=int(previous_conversation_id),
                        event_time=event_time)
                else:
                    add_standalone = getattr(
                        store, "job_add_model_batch_standalone", None)
                    if callable(add_standalone):
                        await add_standalone(
                            owner, session, int(span_id), event_time=event_time)
                return

            from ._extraction_jobs import should_enqueue_model

            recent_texts = []
            pool = getattr(store, "pool", None)
            if pool is not None and owner and session:
                async with pool.acquire() as conn:
                    rows = await conn.fetch(
                        "SELECT content FROM conversations WHERE agent_identity = $1 "
                        "AND session_id = $2 AND role = 'user' AND id <> $3 "
                        "ORDER BY ts DESC, id DESC LIMIT 20",
                        owner, session, int(span_id),
                    )
                recent_texts = [row["content"] or "" for row in rows]
            if not should_enqueue_model(content, recent_texts):
                return
            await add_batch(owner, session, int(span_id), event_time=event_time)
        except Exception:
            logger.warning("model extraction batch enqueue failed", exc_info=True)

    async def flush_session(self, owner: str, session_id: str) -> dict[str, int]:
        """Session-close flush (legacy on_session_end, async-native).

        Makes pending model batches claimable, then -- when work
        capture is on -- enqueues one extract_work job per detected
        task segment (legacy ``_aenqueue_extract_work`` body adapted:
        pre-segmentation whole-session items are left alone, op_ids
        are range-deterministic). Thread bridging and write-queue join
        stay host-side. Never raises.
        """
        out = {"flushed": 0, "work_jobs": 0}
        store = self.store
        flush = getattr(store, "job_flush_model_batches", None)
        if not callable(flush):
            logger.error("model extraction session flush is unavailable")
            return out
        try:
            out["flushed"] = int(await flush(owner, session_id))
        except Exception:
            logger.warning(
                "model extraction session flush failed; idle flush remains available",
                exc_info=True)
        if not self.config.work_capture:
            return out
        job_add = getattr(store, "job_add", None)
        if not callable(job_add):
            return out
        from ._turn_boundaries import find_segment_boundaries
        try:
            pool = getattr(store, "pool", None)
            if pool is None:
                return out
            async with pool.acquire() as conn:
                legacy_item = await conn.fetchval(
                    "SELECT 1 FROM work_item WHERE owner = $1 AND session_id = $2 "
                    "AND topic_key = $3 LIMIT 1",
                    owner, session_id, f"session:{session_id}",
                )
                if legacy_item:
                    return out
                spans = await conn.fetch(
                    "SELECT id, role, content FROM conversations "
                    "WHERE agent_identity = $1 AND session_id = $2 ORDER BY id",
                    owner, session_id,
                )
            if not spans:
                return out
            segments = find_segment_boundaries(
                [{"id": s["id"], "role": s["role"], "content": s["content"]}
                 for s in spans])
            for seg in segments:
                op_id = _extract_work_op_id(
                    session_id, seg.first_span_id, seg.last_span_id)
                payload = _extract_work_payload(
                    owner, session_id, seg.first_span_id, seg.last_span_id)
                await job_add(owner, "extract_work", op_id, payload,
                              session_id=session_id)
                out["work_jobs"] += 1
        except Exception:
            logger.warning("extract_work enqueue failed", exc_info=True)
        return out
