# Castellan memory API · spec · v0.1 (revised after decisions)

**Status** · Proposed. Reviewer: Ray (maintainer).
**Baseline** · Source at `c64047e` (main). Batch 1 state at `1b4f5ba`. Items #119, #226 and #227 are described at that state.
**Goal** · Every consumer of the memory core reaches it through one API. Hermes becomes one such consumer, and the codebase no longer depends on Hermes Agent.
**Principle** · Connect the existing functionality. Do not improve it. Anything the API needs that the core does not already provide is a gap to record, not a feature to build here.

---

## 0. Decisions added 2026-12-17

- **Distribution renamed** from `hermes-librarian` to `castellan-mem` (`pyproject.toml`). Import paths are unchanged (`hermes_librarian`, `castellan`). Hermes entry-point ids (`hermes-librarian`, `hybrid-age`), the plugin manifest name and the `hermes-librarian-*` console commands are unchanged, so existing installs keep working.
- **The database runs in a Docker image** built from the repo (`docker/Dockerfile`, `docker-compose.yml`). The image is the supported way to get Postgres with AGE and pgvector. The package does not try to build that combination itself.
- **The initial install script builds the image.** This is new scope for the castellan-mem install, not the Hermes plugin installer deferred under H-D3. Not built yet.
- **Migrations are applied by the install step against the image.** The package verifies the schema on `open()` and fails closed with a clear message if it is missing or out of date. It does not apply migrations itself. This reverses the earlier proposal, because the image makes the question simpler.

## 1. Decisions

| ID | Question | Decision | Consequence |
|---|---|---|---|
| D1 | Make receipts durable? | **No.** Receipts report what the existing path does. | `accepted_queued` is in-process only, and its `reason` says so. A restart returns `unknown`. This matches current behavior, so it is acceptable. |
| D2 | Size limit on `remember` | **No cap in the API.** The 8,000-character slice is a Hermes conversation-path limit. The API passes content through. Format and limits belong to the model interface. | The Hermes adapter keeps its existing slice. The API does not inherit it. The embedder may still reject oversized input. That error is surfaced, not hidden (see §3). |
| D3 | Remaining decision on status | None, once D1 is settled. Status reports in-process state. No retention work. | ADR-002 retention is not required for v0.1. |
| D4 | Document chunks | **Keep as-is.** Out of the API for now. | `doc_chunks` does exist: `ingest.py` writes it, and `store.py`, `provider.py` and `provider_helpers.py` read it. It is shared across owners, so it stays out until isolation is proven. |
| D5 | Replace and remove | **Defer to the next batch.** | Explicit memory mutation is not in this API. |
| D6 | What happens on a full queue with no outbox record? | **Keep the existing behavior.** The write is dropped and an ERROR is logged, with its op_id. | The receipt says `rejected` with the reason. The API does not block the caller or raise, and it does not change the core. This is what the core does today. |

---

## 2. Operation mapping

Each operation wraps existing code. "Minimal extraction" means moving a line or two so the result is available to the caller. It changes no behavior.

| Operation | Wraps | Change | Notes |
|---|---|---|---|
| `open` | `open_castellan` (`src/castellan/lifecycle.py`) | None to the core | Already provisional (HM-00C). |
| `close` | `CastellanHandle._invalidate`, `shutdown()` (#226) | Return the `complete` or `incomplete` state | Resource release does not prove settlement. `flush` does. |
| `remember` | `insert_turn` path: write queue (`_put_nowait`) and outbox (`outbox_add`) | Return a receipt from the outcome that already happens | The noise filter (`turn_filter._is_noise`) and the 8,000 slice stay in the Hermes adapter, not in the API. |
| `recall` | `_aprefetch` (`provider.py`), `vector_search`, `lexical_search`, fusion, `format_injection` | Minimal extraction: return the ordered hits next to the rendered text | Output is the same text the Hermes adapter returns today. |
| `get` | `conversations_by_ids` (`store.py`) | Pass `agent_identity=owner` explicitly. Conversation refs only. | Missing and foreign refs return one identical not-found result. |
| `status` | In-process receipt record | New, minimal | Reports `accepted_queued`, `accepted_outboxed`, `rejected`, `unconfirmed`, or `unknown`. |
| `flush` | Write-queue join (`_drain_then_stop`) and outbox settlement for this process | New, minimal | Waits up to `timeout_s`. Returns `settled` only when this process has nothing queued and holds no outbox claims. |

**Receipt states.** `accepted_outboxed` means an outbox row exists. `accepted_queued` means the write is in process only. `rejected` means the queue was full with no outbox row, or the noise filter dropped it. `unconfirmed` means `outbox_add` raised, so the row may or may not exist.

**Authorization.** Every operation calls `CastellanHandle.revalidate(caller)` before storage access. Every operation that reads or writes requires a non-empty `owner`.

---

## 3. Known gaps to record, not fix

- **The core still defaults `agent_identity` to `None`** in several `Store` methods (`conversations_by_ids` and others). The API guards its own surface. Closing the default is ISO-F4 and is out of scope here.
- **Embedding size.** The embedder rejects very large input (`ingest.py` notes roughly 6–7k characters). The API will return that as `unavailable` with the cause, not hide it. Whether the core should handle it is a separate question.
- **Receipts are in-process.** `status` cannot answer for a receipt issued before a restart. Callers must check by `op_id`.
- **#119 and #228 remain open** under their own tickets. This spec does not change either.

---

## 4. Hermes removal inventory

The API alone does not remove Hermes from the codebase. Four areas remain. Counts are from `c64047e`.

| Area | What it is | Size | Action |
|---|---|---|---|
| **A. Hermes Agent plugin contract** | `provider.py` imports `agent.memory_provider.MemoryProvider`. `__init__.py` exposes `register(ctx)` and `ctx.register_memory_provider(...)`. | 2 files | **Keep this as the Hermes consumer adapter.** Move it out of the core package into a separate adapter module that depends on the API, not on `Store`. |
| **B. Hermes test dependency** | `tests/test_hermes_messages_contract.py` imports `agent.message_metadata` and `agent.message_sanitization`. It skips without a Hermes checkout. | 1 file | Keep it in the adapter's tests. Not in core tests. |
| **C. Hermes home conventions** | `~/.hermes` and `HERMES_HOME` are read in about 25 places: config, `.env` discovery, pid files, cache, install and upgrade paths. | ~25 references in `src/` | A decision is needed on the config home (see H-D1). The paths are install-time conventions, not API behavior. |
| **D. Installer and lifecycle tools** | `install_cli`, `upgrade_cli`, `uninstall_cli`, `migrate_cli`, `rename_migration`, `librarian_install`, `preinstall`, `scripts/ci_install_lifecycle.py`, `scripts/c9_prod_test.py`. | ~10 modules and scripts | These build and test the Hermes plugin layout. They move with the adapter, or are retired. |
| **E. Naming and artifacts** | Package `hermes_librarian` (81 files under `src/`), the deprecated `hermes_memory` import shim, `skills/hermes-librarian*`, `sandbox/hermes-beta`, `hermes_build_info.py`, and `docs/hermes-*`. | ~306 files mention "hermes" across `src`, `scripts` and `tests` | A decision is needed on the package name (see H-D2). Castellan imports `hermes_librarian.store` and `hermes_librarian.schema_guard`, so renaming touches the API too. |

### H-decisions for you

- **H-D1.** Where should the config and state live once `~/.hermes` is no longer the home? Options: a neutral directory with a one-time migration, or keep `~/.hermes` as a deployment path only.
- **H-D2.** Rename `hermes_librarian` to a neutral name, or keep it as the storage package and treat the name as historical? Renaming is mechanical but touches about 81 files and every import of Castellan.
- **H-D3.** Retire or keep the installer and lifecycle tools (area D).

---

## 5. Verification

| Gate | Test | Pass condition |
|---|---|---|
| Owner required | Every read or write with an empty owner | `invalid_argument`. No storage call. |
| Authorization | Revoked or out-of-scope caller | `unauthorized` before any storage call. |
| Remember truth | Full queue with no outbox; outbox raising after commit | `rejected` and `unconfirmed` respectively, checked against the database. |
| Remember parity | Same turn through the Hermes adapter and the API | Same ordered rows. The only difference is the adapter's 8,000 slice. |
| Recall parity | Same query through `_aprefetch` and the API | Same hits and byte-identical rendered text. |
| Get isolation | Foreign owner, removed row, missing id | One identical `found=False`. |
| Flush | Pending writes; a short timeout | `settled` only when nothing is queued and no claims are held. |
| Close | Failing pool close, then retry | `incomplete`, then `complete`. |
| Property | Random owners and refs | No cross-owner data in any result. |

All gates run against `hermes_test` on a disposable container, with the Batch 1 redaction procedure. Benchmarks are not part of this spec.

---

## 6. Delivery

1. **P1. Open, close, owner guard, authorization gate.**
2. **P2. `get`** (conversation refs only).
3. **P3. `remember`** with receipts, wrapping the existing write path unchanged.
4. **P4. `recall`** with minimal extraction and the parity gate.
5. **P5. `flush` and `status`** in process.
6. **H1. Move the Hermes adapter** (area A) out of the core, behind the API. Requires only P1 to P4.
7. **H2. Move tests and installer tools** (areas B and D), per H-D3.
8. **H3. Config home and package name** (areas C and E), per H-D1 and H-D2.

Each phase is a separate commit. The Hermes path is unchanged until H1, so each phase can be reverted without affecting current behavior.

---

## 7. Evidence

- Verified at `c64047e`: every file and symbol named above, the `doc_chunks` readers and writers, the Castellan imports of `hermes_librarian`, and the `agent.*` imports in tests and the adapter.
- Not verified: runtime behavior of the new wrappers (none is implemented yet), and the full set of `Store` parameters.
- Static review only. No tests were run for this revision.
