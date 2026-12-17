# Castellan memory API · design and implementation spec · v0.1

**Status** · Proposed. Not accepted. Reviewer: Ray (maintainer). Decision records: ADR-002 (custody), ADR-003 (authority).
**Baseline** · Source inspected at `c64047e` (main, PR #240 merged). Batch 1 state at `1b4f5ba` (`fix/227-defer-outbox-observability`). Items #119, #226 and #227 are described at that state, not at `main`.
**Scope** · An independent client interface, `castellan`, that exposes the memory core without importing Hermes. This spec defines the seven operations, maps each to existing code, and names the new development where no match exists.
**Out of scope** · Changing the Hermes write path, the 8,000-character limit on `sync_turn`, the #119 durability decision, the #228 duplicate-insert race, shutdown races (#226, #230), schema migrations, and benchmarks.

---

## 1. Principles

1. **Fail closed.** Every operation revalidates the caller's authority before any storage access. An unknown, revoked, or unauthorized caller gets a refusal, never partial data.
2. **Owner is explicit.** Every operation that reads or writes requires a non-empty `owner`. No `None` default reaches storage. This addresses the fail-open defaults on `Store.conversations_by_ids` and related calls (`ISO-F4`, ADR-002 `HM-05`).
3. **Receipts report what is true.** A write is reported as accepted only when the core has either queued it in process or recorded it in the outbox. A drop is reported as rejected. An uncertain outcome is reported as unconfirmed. Internal counters are never presented as client receipts.
4. **Reuse before rebuild.** Each operation wraps an existing code path. New code is limited to a typed boundary, the authority gate, receipts, and the seams the boundary needs.
5. **Parity is proven, not assumed.** A wrapped operation must produce the same ordered writes, the same rows, and the same rendered output as the Hermes path on an identical snapshot, owner, policy, and config. Historical benchmark scores do not transfer until that equivalence is shown.

---

## 2. Public surface (proposed)

All operations are asynchronous and take an `AccessContext`-bearing `caller`. The handle is returned by `open()`.

```python
async with open_castellan(config=..., policy=..., caller=subject,
                          version="0.1", principal=..., owner=..., scope=...) as mem:
    receipt = await mem.remember(owner=owner, session_id=sid, role="user",
                                 content=text, op_id=op_id, caller=subject)
    result  = await mem.recall(owner=owner, query=q, char_budget=4000, caller=subject)
    item    = await mem.get(owner=owner, ref=ref, caller=subject)
    state   = await mem.status(owner=owner, receipt_id=receipt.receipt_id, caller=subject)
    done    = await mem.flush(timeout_s=5.0, caller=subject)
    closed  = await mem.close(caller=subject, timeout_s=5.0)
```

### 2.1 Types

| Type | Fields | Notes |
|---|---|---|
| `Receipt` | `receipt_id: str`, `op_id: str`, `state: "accepted_queued" \| "accepted_outboxed" \| "rejected" \| "unconfirmed"`, `reason: str \| None`, `issued_at: datetime` | `receipt_id` is generated per call. `op_id` is caller-supplied and is the idempotency key. |
| `RecallResult` | `outcome: "ok" \| "empty" \| "unavailable" \| "budget_exhausted"`, `hits: list[Hit]`, `text: str` | `text` is produced by the existing formatter. Raw hits are returned alongside it. |
| `Hit` | `ref: str`, `kind: "conversation" \| "memory_entry"`, `score: float`, `owner: str` | Never includes `doc_chunks` in v0.1. |
| `GetResult` | `found: bool`, `content: str \| None`, `ref: str` | `found=False` is the only response for missing, removed, and foreign refs. |
| `ReceiptStatus` | `receipt_id: str`, `state: Receipt.state \| "unknown"` | `"unknown"` covers receipts that predate a restart (see §4.4). |
| `FlushResult` | `settled: bool`, `queued_remaining: int`, `outbox_pending: int` | Scope is this process only (see §4.5). |
| `CloseResult` | `state: "complete" \| "incomplete"`, `pool_released: bool`, `loop_stopped: bool` | Mirrors the #226 shutdown state. |
| `ApiError` | `code: "unauthorized" \| "invalid_argument" \| "too_large" \| "not_found" \| "unavailable" \| "closed"`, `message: str` | `message` never contains content or secrets. |

---

## 3. Operation mapping

Classification: **Expose** (existing operation, typed wrapper only), **Adapt** (existing operation plus a seam or result change), **New** (no existing match).

### 3.1 Summary

| Operation | Class | Existing match (verified at `c64047e`) | New development | Status in v0.1 |
|---|---|---|---|---|
| `open` | Expose | `open_castellan` (`src/castellan/lifecycle.py`), `CastellanHandle`, `REQUIRED_MIGRATION_VERSIONS` | Caller-facing error mapping only | Provisionally implemented (HM-00C) |
| `remember` | Adapt | `Store.insert_turn` (`store.py:351`), write queue `_put_nowait`, `outbox_add` (`store_jobs.py:401`), `job_add` (`store_jobs.py:45`) | `Receipt` type; truthful accept or reject; explicit-memory path excluded | In scope (MVP) |
| `recall` | Adapt | `_aprefetch` (`provider.py:1468`), `vector_search` (`store.py:1428`), `lexical_search` (`store.py:1507`), fusion, `format_injection` (`provider_helpers.py:245`) | Seam that returns the ordered selection before rendering; outcome enum | In scope (MVP) |
| `get` | Adapt | `_amemory_get` (`provider.py:2349`), `conversations_by_ids` (`store.py:765`) | Conversation-only wrapper; owner required; uniform `not_found` | In scope (MVP) |
| `status` | New | Internal only: `drain_status` (V11), `write_outbox` (V16, V17), `durable_job` (V19), `decision_log` (V28, V29) | Receipt registry (in process); durable receipts blocked on ADR-002 | In-process only (post-MVP) |
| `flush` | New | Queue join (`_drain_then_stop`), outbox settlement, `decision_log.flush_once` (`decision_log.py:633`) | Non-closing watermark for this process | In-process only (post-MVP) |
| `close` | Expose (corrected) | `CastellanHandle._invalidate`, `shutdown()` state machine (#226) | Return `CloseResult`; retry contract | In scope (MVP) |

### 3.2 Per-operation detail

**open.** The wrapper accepts only `version in SUPPORTED_VERSIONS` (`("0.1",)`), a non-blank principal, owner and scope, and a `Subject` issued by `AuthorityPolicy`. It refuses before any storage access when the grant is revoked, the identity is blank, the version is unsupported, or a configured port is in the refused set (`5450`, `5452`). It then runs the migration check against `REQUIRED_MIGRATION_VERSIONS` (V1–V29 excluding V4 and V5; the migration directory has no V4 or V5 files).
*Gap:* none in the core. *Check:* refusal tests for each fail-closed case, each run before a pool is created.

**remember (conversation).** The wrapper takes one turn (`role`, `content`), an `owner`, a `session_id`, and a caller-supplied `op_id`.

- Path: the wrapper builds the same item that `sync_turn` builds, minus the noise filter (see below), then calls `_put_nowait`. If the outbox is configured, it calls `outbox_add` first, so the write is durable before the caller sees `accepted_outboxed`.
- Receipt rules:
  - `accepted_outboxed`: an outbox row exists.
  - `accepted_queued`: queued in process with no outbox row. The write is lost if the process dies. The receipt says so in `reason`.
  - `rejected`: the queue is full and there is no outbox row. This is a truthful refusal. The existing Hermes path drops silently to an ERROR log; the API returns the refusal instead.
  - `unconfirmed`: `outbox_add` raised after a possible commit. Replay may still write the row. The `op_id` keeps replay idempotent.
- Size: content over the existing 8,000-character limit returns `too_large`. It is **not** silently truncated. The API does not carry the `content[:8000]` behavior forward. Lifting or chunking the limit is a separate decision (see §7, D2).
- Noise filter: `_is_noise` is applied as in the Hermes path. A filtered turn is intentionally not stored, so it returns `rejected` with `reason="filtered_noise"`. It is never reported as accepted. Owner and role validation are new.

**Explicit memory (`on_memory_write`).** Excluded from v0.1. `replace` and `remove` are not mapped onto append, and no deletion is introduced (see §7, D5).

**Document ingestion (`Ingestor`).** Excluded. File indexing does not establish custody of original bytes, has no universal input limit, and its embedding can fail independently of hashing. Documents are not exposed through `remember`.

**recall.** The existing pipeline is embedding, `vector_search`, `lexical_search`, fusion, and walk expansion, followed by `format_injection`. The seam:

1. Extract the selection stage from `_aprefetch` into a function that returns the ordered hits and the outcome, before any text is rendered.
2. `RecallResult.hits` is that ordered selection. `RecallResult.text` is `format_injection(hits, char_budget)`.
3. Outcome rules: `unavailable` if the embedding or store is unreachable; `empty` if the selection is empty; `budget_exhausted` if hits were dropped by the budget; otherwise `ok`.
4. The Hermes adapter keeps returning `""` on `unavailable` and `empty`, so prompt behavior is unchanged.

*Equivalence:* on an identical snapshot, owner, and config, the ordered `hits` and the rendered `text` must match the Hermes path byte for byte. Raw search hits alone do not count as delivered evidence.

**get (conversation only).** Wraps `conversations_by_ids` with `agent_identity=owner` passed explicitly, after the authority check. Only `conversations` refs are accepted in v0.1.

- `memory_entries` refs are deferred. Their owner scoping needs the same check and its own tests.
- `doc_chunks` are withheld. They are shared across owners (`HERMES_MEMORY_SPEC.md` §11), so they stay out of v0.1 until isolation is proven.
- Missing, removed, and foreign-owner refs return the same `GetResult(found=False)` and the same timing class as far as practical. Owner-isolation tests check this.

**status (New).** Returns the state of a receipt issued by this process. Receipts live in an in-process registry with a bounded retention window. An unknown receipt returns `ReceiptStatus(state="unknown")`. The internal counters (`drain_status`, job IDs) are not exposed: job rows are deleted on completion, so they cannot back a receipt. Durable status depends on ADR-002 receipt retention (see §7, D3).

**flush (New).** Waits, up to `timeout_s`, until every write this process has accepted is either persisted or released back to the outbox. It returns `settled=True` only when `queued_remaining == 0` and this process holds no outbox claims. It does not cover other processes and does not cover asynchronous extraction jobs, which are excluded from any watermark by ADR-002. It does not close the handle.

**close (corrected).** Wraps `CastellanHandle._invalidate` and the #226 shutdown state machine. It returns `CloseResult`, so callers see `incomplete` rather than assuming release. A repeated call after `complete` returns at once. A call after `incomplete` retries the unfinished steps. Resource release alone does not prove that writes settled; `flush` is the settlement operation.

---

## 4. Cross-cutting design

### 4.1 Authorization

- Every operation calls `CastellanHandle.revalidate(caller)` before touching storage. A revoked or re-scoped grant fails the call with `unauthorized`.
- The owner is checked against the grant's scope. A caller cannot name an owner outside its scope, even when the storage call would accept it.

### 4.2 Error model

- `invalid_argument`: blank owner, unknown role, malformed ref.
- `unauthorized`: revoked, unknown, or out-of-scope caller.
- `too_large`: content over the limit.
- `not_found`: the only refusal for `get` on missing, removed, or foreign refs.
- `unavailable`: storage or embedding unreachable. Recall returns `outcome="unavailable"` rather than raising where a degraded result is meaningful.
- `closed`: the handle has been closed or invalidated.

Messages never include content, owner salts, or credentials.

### 4.3 Concurrency

The wrapper does not add a write path. Writes go through the existing single consumer (`_awrite_drain`), so the #228 race is not reachable through this API. Any caller that bypasses the handle, or runs replay in another process, is outside this spec.

### 4.4 Receipt lifetime

Receipts are held in process only in v0.1, with a bounded retention window. After a restart, `status` returns `unknown`, and the caller must treat an unknown receipt as "check by `op_id`," not "lost." Durable receipts require a retention decision that ADR-002 has not yet made.

### 4.5 Flush scope

Flush covers one process. A caller that needs cross-process settlement must wait for the outbox to drain through replay, which is outside v0.1.

---

## 5. Verification plan

| Gate | Test | Pass condition | Negative control |
|---|---|---|---|
| Fail-closed open | Invalid grant, blank identity, unsupported version, refused port | Refusal before any pool is created | Same inputs on the old open path must show the gap |
| Owner required | Every operation with `owner=None` or `""` | `invalid_argument`, no storage call | Mock storage must record zero calls |
| Remember parity | Same turn through `sync_turn` and `remember` on identical snapshot | Same ordered item and same rows | Differences expected only at the size limit |
| Remember truth | Queue full, outbox absent, outbox raising after commit | `rejected`, `accepted_outboxed`, `unconfirmed` respectively; DB checked independently | Old path returns no receipt |
| Recall parity | Identical query through `_aprefetch` and the new selection | Same hits and byte-identical `text` | Stub embedder must fail the check |
| Get isolation | Foreign owner, removed row, missing id | Identical `found=False` | Old `_amemory_get` cross-owner read must be shown |
| Get scope | `doc_chunks` ref | `invalid_argument` | None |
| Flush | Pending writes; timeout | `settled` only when queue empty and no claims | Timeout with in-flight writes must return `settled=False` |
| Close | Failing pool close, repeated close | `incomplete` then `complete`; repeated call immediate | Reuse the #226 close-failure tests |
| Property | Random owners and refs | No cross-owner data in any result | `tests/property/test_owner_leakage.py` runs paired |

Each gate runs against `hermes_test` only, on a disposable container, with the same redaction procedure as Batch 1. Benchmarks are not part of this spec.

---

## 6. Delivery plan (MVP first)

1. **P0. Decisions.** Resolve D1 through D5 in §7. Confirm the #119 scope (accepted and rejected states depend on it only at the in-process level).
2. **P1. Gate and errors.** `open`, `close` wrappers, the authority gate, owner validation, error model. Verification gates 1 and 2 and the close gate.
3. **P2. Scoped get.** Conversation-only `get`. Isolation and property gates.
4. **P3. Remember with receipts.** In-process receipts, `too_large`, truthful rejection. Remember gates.
5. **P4. Recall seam.** Extract selection, add outcomes, equivalence gate.
6. **P5. Flush (in process).** Watermark and timeout gate.
7. **P6. Status (in process).** Receipt registry and `unknown` after restart.

**MVP** is P1 through P4: a usable, fail-closed, owner-scoped interface with truthful receipts and proven recall parity. P5 and P6 follow. Durable receipts, cross-process flush, memory-entry `get`, document access, and explicit memory mutation are later items, each gated on its own decision.

**Rollback.** Each phase is a separate commit. The Hermes path is unchanged throughout, so the API can be removed without affecting existing behavior.

---

## 7. Open decisions

| ID | Decision | Options | Recommendation |
|---|---|---|---|
| D1 | Receipt durability in v0.1 | (a) in-process receipts with `unknown` after restart; (b) durable receipts now | (a). Durable receipts need ADR-002 retention, and retention is undecided. |
| D2 | Size limit on `remember` | (a) `too_large` above 8,000 characters; (b) chunk like the document path; (c) raise the limit | (a) for MVP, so nothing is silently truncated. Lifting the limit is a separate decision about the conversation path. |
| D3 | Status and receipt retention | Tied to ADR-002 (`#234`) | Defer. In-process status only until retention is decided. |
| D4 | Doc-chunk access | Withhold until isolation is proven, or expose with owner filter | Withhold in v0.1 (`HERMES_MEMORY_SPEC.md` §11). |
| D5 | Explicit memory mutation | Map `replace`/`remove` now, or exclude | Exclude in v0.1. No deletion without versioned semantics. |
| D6 | Durability of in-process drops (#119 residual) | Loud-only, block briefly, or fail the caller | Maintainer decision. The API reports `rejected` truthfully either way, so the API does not depend on this choice. |

---

## 8. Risks

- **Receipt semantics drift from the core.** A receipt that says `accepted_outboxed` must never be issued before `outbox_add` has committed. Covered by the remember truth gate.
- **Recall parity is fragile.** Extracting the selection stage can change ordering. The equivalence gate is the protection, and it must run on every change to `_aprefetch`.
- **Fail-open defaults remain in the core.** `Store` methods still default `agent_identity` to `None`. The wrapper protects the API surface only. Closing the core default is a separate change under `ISO-F4`.
- **Stale evidence.** Parity results apply only to the snapshot and config they were run on.
- **Scope creep.** Explicit memory, documents, and durable status are each tempting. Each stays out of MVP until its decision is recorded.

---

## 9. Evidence and status

- Verified at `c64047e`: every file and symbol cited in §3, the migration set, and the `None` owner defaults.
- Not verified by this spec: runtime behavior of each wrapper (none is implemented), signatures of every `Store` parameter beyond those named, and the behavior of `format_injection` under budget.
- Static review only. No tests were run for this document.
