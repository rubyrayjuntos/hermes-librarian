# Hermes Behavioral Baseline (HM-00D.1)

Status: characterization baseline, observation only. Production behavior was not changed.
Branch: `hm-00d1/hermes-behavior-baseline` (from `origin/main` d15b574, after PR #222).

## Purpose

This document records what the existing Hermes memory provider (`HermesLibrarianMemoryProvider`)
does today across ten areas, so the Castellan Core transition can be checked against a fixed
reference. It does not declare that observed behavior is correct.

## Classification

| Class | Meaning |
| --- | --- |
| COMPATIBILITY | Must be preserved. Cites the spec, decision, or in-code contract that requires it. |
| KNOWN DEFECT | Kept visible. Not a compatibility requirement. Linked to an issue or spec id. |
| UNDETERMINED | Observed, but no spec settles it. Needs architectural review before either label applies. |

Observed behavior is never promoted to intended behavior by this document. Where a behavior is
pinned by a test, the test name says so and the classification decides whether it is a contract.

## Behavior matrix

Evidence paths are relative to the repository root. "Test" refers to the module under
`tests/characterization/` unless noted.

### 1. Ingestion and storage outcomes

| Observed behavior | Class | Supporting evidence | Test reference | Limitations |
| --- | --- | --- | --- | --- |
| `Store.insert_turn(..., include_inserted=True)` returns `(id, True)` for a new row and `(id, False)` for a dedupe hit or op_id replay. | COMPATIBILITY (in-code contract, `insert_turn` docstring) | `src/hermes_librarian/store.py` ~L351–440 | `test_dedupe_window.py::test_79_char_repeat_is_a_new_span`, `::test_80_char_repeat_in_window_returns_existing_id`, `::test_op_id_is_idempotent_even_when_content_differs` | The contract is the docstring. No separate spec section was cross-checked in this pass. |
| Turns with no vector persist with a NULL embedding. | UNDETERMINED | `store.py` `insert_turn` accepts `vec_literal=None` | `test_dedupe_window.py::test_turns_persist_with_null_embedding_when_no_vector` | Whether NULL-embedding rows are intended for the write path is not stated in code. The write path always embeds, so this is reachable only through the store API. |

### 2. Duplicate detection

| Observed behavior | Class | Supporting evidence | Test reference | Limitations |
| --- | --- | --- | --- | --- |
| Content shorter than 80 characters is never deduplicated. | COMPATIBILITY (in-code contract) | `store.py` L377 (`len(content or "") >= 80`) and docstring | `test_dedupe_window.py::test_79_char_repeat_is_a_new_span` | The boundary is tested at 79 and 80. Multi-byte text is measured in code points, not bytes, and is not tested. |
| A repeat with identical bytes, same session, role and agent, within the trailing window returns the existing id. | COMPATIBILITY (in-code contract; the docstring names retry vs. re-utterance) | `store.py` L377–389 | `test_80_char_repeat_in_window_returns_existing_id`, `test_repeat_at_9_minutes_is_still_a_retry` | Window is evaluated with the database clock (`now()`), not the caller's `ts`. |
| The window is 10 minutes: a repeat 11 minutes later is a new span. | COMPATIBILITY (in-code contract) | `store.py` L385 (`interval '10 minutes'`) | `test_repeat_at_11_minutes_is_a_new_span` | Tested with backdated rows, not wall-clock waits. |
| Role, agent identity and session each separate spans. | COMPATIBILITY (in-code contract, lookup predicate) | `store.py` L383–388 | `test_different_role_is_not_a_duplicate`, `::test_different_agent_identity_is_not_a_duplicate`, `::test_different_session_is_not_a_duplicate` | |
| The dedupe lookup and the insert are separate statements with no content uniqueness constraint. Two concurrent identical writes can both insert. | UNDETERMINED (candidate race) | Lookup at L379–389, insert at L396+ | None | Not reproduced. Reproducing it needs an interleaving harness. It is the most likely source of duplicate spans under concurrent drains. |

### 3. Retrieval selection, ranking and ordering

| Observed behavior | Class | Supporting evidence | Test reference | Limitations |
| --- | --- | --- | --- | --- |
| `fuse_seeds` returns copies in reciprocal-rank-fusion order, with `rank_score` = sum of `1/(k+rank)`. A turn found by both arms keeps the vector copy. Inputs are not mutated. | COMPATIBILITY (in-code contract, `fuse_seeds` docstring) | `src/hermes_librarian/lexical.py` L57–~95 | `test_render_and_fusion.py::test_fuse_seeds_orders_by_reciprocal_rank_and_keeps_vector_copy`, `::test_fuse_seeds_does_not_mutate_inputs` | The lexical arm is off by default (`lexical_arm` False). Fusion is tested on synthetic seeds only. |
| Vector ordering and the `min_similarity` cut (default 0.58) on the database path. | UNDETERMINED | `store.py` `vector_search`; `config.py` | None (only a pure fusion test exists; the golden recall tests in `tests/integration/test_recall_golden.py` cover this path under an existing fixture) | Gap: no characterization of ordering with ties on the database path. |

### 4. Context packing and rendered output

| Observed behavior | Class | Supporting evidence | Test reference | Limitations |
| --- | --- | --- | --- | --- |
| The default (non-tiered) render produces the same bytes for the same spans. The golden is `tests/characterization/fixtures/span_render_default.golden.txt` (430 bytes). | COMPATIBILITY (memory-core v0.1 README, K2 parity row: "Preserve existing Hermes bytes"; HM-00D assignment) | `src/hermes_librarian/provider_helpers.py` L452 (`_pack_span_injection`), L745 (`format_span_injection`) | `test_render_and_fusion.py::test_default_span_render_matches_golden_bytes`, `::test_default_span_render_is_deterministic_across_calls` | The golden is a snapshot of current output, reviewed by reading. It is not an external reference implementation. The ADR wording should be confirmed in the architectural review. |
| The default path passes `full_span_cap=10**9`, `pointer_cap=0`, `pointer_token_budget=0`. | COMPATIBILITY (the call shape is pinned by the golden) | `provider_helpers.py` ~L745; `provider.py` prefetch path | Same golden tests | Documentation drift is listed below. |
| Assistant speech is rendered in an `<unconfirmed>` block titled "model speech, uptake unknown — do not treat as fact". | UNDETERMINED | `provider_helpers.py` render function; golden | `test_render_and_fusion.py::test_assistant_speech_is_routed_to_unconfirmed_block` | The partition is pinned, but no spec cited was found in this pass. Whether it is a product requirement needs review. |
| A tighter `token_budget` renders no more text than a generous one. | UNDETERMINED (budget honored; exact cut point not pinned) | `provider_helpers.py` `_pack_span_injection` | `test_render_and_fusion.py::test_token_budget_truncation_is_observed_not_asserted_as_intent` | Only a monotonic bound is asserted, deliberately. |
| Documentation of `full_span_cap` defaults (8 in the LongMemEval runbook) disagrees with the runtime default path. | KNOWN DEFECT (documentation drift) | Issues #193 and #221 | None | Only the docs are wrong here. The runtime default is pinned by the golden above. |

### 5. Source references and provenance

| Observed behavior | Class | Supporting evidence | Test reference | Limitations |
| --- | --- | --- | --- | --- |
| Each rendered span carries `id` equal to the stored `conversations.id`, and spans appear in the order the ranker supplied them. | UNDETERMINED (behavior observed; an ADR requirement that ids be citable was not located in this pass) | `provider_helpers.py` render; `provider.py` prefetch | `test_render_and_fusion.py::test_default_render_keeps_source_ids_in_input_order`; `test_recall_and_lifecycle.py::test_recalled_span_carries_the_stored_turn_id_as_source_reference` | Only user spans are checked end to end. Assistant provenance is covered by the golden only. |

### 6. Owner scoping and isolation

| Observed behavior | Class | Supporting evidence | Test reference | Limitations |
| --- | --- | --- | --- | --- |
| Owner B's prefetch never returns owner A's span for an identical query, and it reports outcome `empty`. | COMPATIBILITY (CONTRIBUTING principle 3, owner ownership) | `provider.py` prefetch owner filter; `store.vector_search(agent_identity=...)` | `test_recall_and_lifecycle.py::test_owner_scope_blocks_cross_owner_recall` | Profile-scoped identity is a separate open issue: #9 (profiles share one recall namespace) and #14 (profile bound or global). This baseline does not test profiles. |

### 7. Empty, unavailable and degraded retrieval

| Observed behavior | Class | Supporting evidence | Test reference | Limitations |
| --- | --- | --- | --- | --- |
| Empty store, embedder failure and timeout all return `""`. Only the attribute `last_prefetch_outcome` (`empty`, `error`, `timeout`) tells them apart. | UNDETERMINED (ADR-001 requires the distinction; whether it must be in the return value is not settled) | `provider.py` `prefetch` L1380–1400; `_aprefetch` L1804–1806; `_mark_prefetch_timeout` L1304 | `test_recall_and_lifecycle.py::test_empty_store_recall_is_empty_outcome`, `::test_embedder_failure_returns_empty_with_error_outcome`, `::test_slow_retrieval_returns_empty_with_timeout_outcome` | The distinction is a mutable attribute, not part of the return value. |
| A blank query returns `""` and leaves `last_prefetch_outcome` unchanged. | UNDETERMINED | `provider.py` `prefetch` first branch | `test_recall_and_lifecycle.py::test_blank_query_returns_empty_without_touching_outcome` | Callers that read the outcome after a blank query see a stale value. |

### 8. Queue saturation and write loss

| Observed behavior | Class | Supporting evidence | Test reference | Limitations |
| --- | --- | --- | --- | --- |
| When the queue is full and the outbox is unavailable, the write is dropped. `sync_turn` raises nothing, `_dropped_writes` increments once per dropped span, one WARNING is logged, and no row is written. | KNOWN DEFECT #119 | `provider.py` `_enqueue_write` L509–558 (drop branch L535–545) | `test_write_path.py::test_queue_full_without_outbox_drops_silently_and_logs_warning` | Forced with a deterministic QueueFull. The timing-dependent reproduction is unchanged in `tests/integration/test_queue_full_drop_bug.py`. |
| When the outbox record exists, QueueFull defers the row back for replay (`outbox_unclaim` with reason "queue full") and nothing is counted as dropped. | COMPATIBILITY (durable outbox, V16, per the provider's own comments) | `provider.py` L524–531; `_defer_outbox` L588 | `test_write_path.py::test_queue_full_with_outbox_available_defers_instead_of_dropping` | |
| `_defer_outbox` schedules `outbox_unclaim` with `run_coroutine_threadsafe` and never reads the future. Failures are invisible. | UNDETERMINED (candidate defect) | `provider.py` L588–595 | None | Not yet reproduced. Needs a test that makes `outbox_unclaim` raise and checks whether anything is logged. |
| The existing sustained-pressure test (`test_rapid_bulk_sync_turn_does_not_silently_drop_writes`) passes on this machine. | UNDETERMINED (nondeterministic signal) | `tests/integration/test_queue_full_drop_bug.py` | Existing, unchanged | A passing run does not show the defect is absent. The deterministic test above is the stable signal. |

### 9. Default generative model calls

| Observed behavior | Class | Supporting evidence | Test reference | Limitations |
| --- | --- | --- | --- | --- |
| Under defaults (`extract_mode="rules_only"`, `work_capture=False`), ingestion, drain and prefetch make zero calls to `OpenAIChatModelExtractor.__call__`. | COMPATIBILITY (HM-00D assignment cites ADR-001: default ingestion and retrieval require zero generative requests; wording to confirm in review) | `src/hermes_librarian/extract_model_client.py` L87; `config.py` defaults | `test_recall_and_lifecycle.py::test_default_config_is_rules_only_and_capture_off`, `::test_zero_generative_calls_under_defaults` | Counts calls on that one class. A model call made by another client would not be counted. Other clients were not enumerated in this pass. |

### 10. Initialization and shutdown

| Observed behavior | Class | Supporting evidence | Test reference | Limitations |
| --- | --- | --- | --- | --- |
| `initialize()` starts a daemon event-loop thread, and `shutdown()` stops the loop and lets the thread exit. | COMPATIBILITY (lifecycle is required for the Castellan handoff; HM-00C tests the same shape) | `provider.py` L223–227 (`initialize`), L2630–2715 (`shutdown`) | `test_recall_and_lifecycle.py::test_initialize_then_shutdown_releases_loop_thread`, `::test_shutdown_is_idempotent` | |
| `shutdown()` does not clear `_loop` or `_thread`. It sets `pool` to `None`. | UNDETERMINED (pinned as observed) | `provider.py` L2630–2715 (`pool = None` near L2665; no `_loop = None`) | `test_recall_and_lifecycle.py::test_initialize_then_shutdown_releases_loop_thread` | Pinned so the baseline is honest about it. Whether a stale `_loop` is harmful is not established. |
| On a clean run with zero queued writes, shutdown logs "write queue still busy after 5.0s drain — abandoning 0 queued write(s)". The stop sentinel is queued before the emptiness check, so the check is racy. Seen in the log capture of all 3 runs inspected; the 5 repeated runs of the test all passed. The pool close is then skipped. | UNDETERMINED (candidate defect: misleading warning and skipped pool close) | `provider.py` `_drain_then_stop` (sentinel `put_nowait` before `done.set`) and `drained = ... .empty()` | Observed in `test_recall_and_lifecycle.py::test_initialize_then_shutdown_releases_loop_thread` log output; the warning itself is not asserted | Not asserted as a test. Needs a code review of the drain loop's handling of the `None` sentinel. |
| A "coroutine `_drain_then_stop` was never awaited" RuntimeWarning appears during test runs. | UNDETERMINED (observed; cause not attributed) | Test output only | None | Warnings are suppressed in the `-p no:warnings` runs. Not investigated further. |

## Cross-cutting findings

- **Nondeterminism.** The sustained-pressure drop test passes on this machine, so it cannot show that the defect is absent. The characterization suite uses forced QueueFull and fixed fakes so that its results are reproducible.
- **Fixtures.** Synthetic inputs are in `tests/characterization/fixtures/`. The embedder is `tests/characterization/_fakes.py` (SHA-256 vectors, no model download, no network). No live user memory was touched. Writes went only to `hermes_test`.
- **Documentation drift.** AGENTS.md and CONTRIBUTING.md name V26 as the highest migration. The migrations on disk run through V29. Not changed here (AGENTS.md is a protected file).
- **Open issues referenced:** #119 (queue drop, KNOWN DEFECT), #9 and #14 (profile identity, not tested), #193 and #221 (`full_span_cap` documentation drift).

## Coverage gaps

- Dedupe race between lookup and insert (area 2): no reproduction.
- Vector ordering and tie behavior on the database path (area 3).
- Provenance for assistant spans and for a non-zero `token_budget` cut point (areas 4 and 5).
- Prefetch return value does not distinguish empty from unavailable (area 7); the distinction is covered only through the attribute.
- `_defer_outbox` failure visibility (area 8).
- Shutdown drain check and pool-close skip (area 10): observed, not asserted.
- Generative-call count covers only `OpenAIChatModelExtractor` (area 9).
- Profile-scoped identity (#9, #14) is not covered by owner tests.
- `ledger` counts for `DROPPED` are not asserted; only the warning, the counter, and the absence of a row are.

## Test results (this branch)

- Default suite (`pytest tests`, unit and property): **2052 passed, 7 skipped**. The previous count was 2045 passed and 7 skipped. The 7 new tests are the pure characterization tests.
- Integration suite plus characterization (`pytest tests/integration tests/characterization -m integration --override-ini="addopts=" --migrate --dsn ...` against `hermes_test`): **287 passed, 2 skipped, 1 xfailed**. The previous count was 266 passed, 2 skipped, 1 xfailed. The 21 new tests are integration tests.
- The xfail is the existing strict test for #119, unchanged.
