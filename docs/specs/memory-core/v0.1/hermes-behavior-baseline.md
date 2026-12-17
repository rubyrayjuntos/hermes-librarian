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
| KNOWN DEFECT | Kept visible. Not a compatibility requirement. Linked to an issue or spec id. Reproduced by a test that pins current behavior, plus a strict xfail for the desired invariant. |
| UNDETERMINED | Observed, but no spec settles it. Needs architectural review before either label applies. |
| UNVERIFIED CANDIDATE | A suspected defect from code reading that has not been reproduced. Not a finding. |

Observed behavior is never promoted to intended behavior by this document. A test that pins
current behavior is a characterization, not a requirement, unless the row says COMPATIBILITY.

Spec citations refer to `docs/specs/HERMES_MEMORY_SPEC.md` unless noted.

## Behavior matrix

Evidence paths are relative to the repository root. "Test" refers to the module under
`tests/characterization/` unless noted.

### 1. Ingestion and storage outcomes

| Observed behavior | Class | Supporting evidence | Test reference | Limitations |
| --- | --- | --- | --- | --- |
| `Store.insert_turn(..., include_inserted=True)` returns `(id, True)` for a new row and `(id, False)` for a dedupe hit or op_id replay. | COMPATIBILITY (in-code contract, `insert_turn` docstring) | `src/hermes_librarian/store.py` ~L351–440 | `test_dedupe_window.py::test_79_char_repeat_is_a_new_span`, `::test_80_char_repeat_in_window_returns_existing_id`, `::test_op_id_is_idempotent_even_when_content_differs` | The contract is the docstring. No separate spec section was cross-checked in this pass. |
| A turn whose embedding fails is still inserted, with a NULL vector and `drain_status='embed_null'`. | COMPATIBILITY (spec, layer table L2: "NULL vector is first-class"; "SQL insert still happens") | `HERMES_MEMORY_SPEC.md` line 134 (L2). Provider: `provider.py` `_awrite_turn` L1004–1025 catches the embed exception, sets `vec=None`, and proceeds to `insert_turn`; `drain_status` is stamped at L1094. | `test_write_path.py::test_turn_embedding_failure_persists_null_vector_with_embed_null_status` (provider-level, fault-injected embedder) | No divergence from L2 was found. Store-level NULL persistence is also covered: `test_dedupe_window.py::test_turns_persist_with_null_embedding_when_no_vector`. |

### 2. Duplicate detection

| Observed behavior | Class | Supporting evidence | Test reference | Limitations |
| --- | --- | --- | --- | --- |
| Content shorter than 80 characters is never deduplicated. | COMPATIBILITY (in-code contract) | `store.py` L377 (`len(content or "") >= 80`) and docstring | `test_dedupe_window.py::test_79_char_repeat_is_a_new_span` | The boundary is tested at 79 and 80. Length is measured in code points, not bytes; multi-byte text is not tested. |
| A repeat with identical bytes, same session, role and agent, within the trailing window returns the existing id. | COMPATIBILITY (in-code contract; the docstring names retry vs. re-utterance) | `store.py` L377–389 | `test_80_char_repeat_in_window_returns_existing_id`, `test_repeat_at_9_minutes_is_still_a_retry` | The window uses the database clock (`now()`), not the caller's `ts`. |
| The window is 10 minutes: a repeat 11 minutes later is a new span. | COMPATIBILITY (in-code contract) | `store.py` L385 (`interval '10 minutes'`) | `test_repeat_at_11_minutes_is_a_new_span` | Tested with backdated rows, not wall-clock waits. |
| Role, agent identity and session each separate spans. | COMPATIBILITY (in-code contract, lookup predicate) | `store.py` L383–388 | `test_different_role_is_not_a_duplicate`, `::test_different_agent_identity_is_not_a_duplicate`, `::test_different_session_is_not_a_duplicate` | |
| The dedupe lookup and the insert are separate statements with no content uniqueness constraint. Two concurrent identical writes may both insert. | UNVERIFIED CANDIDATE | Lookup L379–389, insert L396 onward | None | Not reproduced. Reproducing it needs an interleaving harness. Recorded as an investigation item only. |

### 3. Retrieval selection, ranking and ordering

| Observed behavior | Class | Supporting evidence | Test reference | Limitations |
| --- | --- | --- | --- | --- |
| `fuse_seeds` returns copies in reciprocal-rank-fusion order, with `rank_score` = sum of `1/(k+rank)`. A turn found by both arms keeps the vector copy. Inputs are not mutated. | COMPATIBILITY (in-code contract, `fuse_seeds` docstring) | `src/hermes_librarian/lexical.py` L57 onward | `test_render_and_fusion.py::test_fuse_seeds_orders_by_reciprocal_rank_and_keeps_vector_copy`, `::test_fuse_seeds_does_not_mutate_inputs` | The lexical arm is off by default. Fusion is tested on synthetic seeds only. |
| Vector ordering and the `min_similarity` cut (default 0.58) on the database path. | UNDETERMINED | `store.py` `vector_search`; `config.py` | None. The existing golden recall test `tests/integration/test_recall_golden.py` exercises this path under its own fixture. | No characterization of tie ordering on the database path. |

### 4. Context packing and rendered output

| Observed behavior | Class | Supporting evidence | Test reference | Limitations |
| --- | --- | --- | --- | --- |
| The default (non-tiered) render produces the same bytes for the same spans. The golden is `tests/characterization/fixtures/span_render_default.golden.txt` (430 bytes). | COMPATIBILITY (memory-core v0.1 README, K2 parity row: "Preserve existing Hermes bytes"; HM-00D assignment) | `provider_helpers.py` L452 (`_pack_span_injection`), L745 (`format_span_injection`) | `test_render_and_fusion.py::test_default_span_render_matches_golden_bytes`, `::test_default_span_render_is_deterministic_across_calls` | The golden is a snapshot of current output, reviewed by reading. It is not an external reference implementation. |
| Assistant speech is rendered in an `<unconfirmed>` block, titled "model speech, uptake unknown — do not treat as fact". User speech is rendered in `<grounded>`. | COMPATIBILITY (spec, "Provenance-first packing": `<grounded>` holds user/doc speech; `<unconfirmed>` holds assistant speech whose uptake is unknown, labeled as model speculation) | `HERMES_MEMORY_SPEC.md` lines 340–345; `provider_helpers.py` render function; golden | `test_render_and_fusion.py::test_assistant_speech_is_routed_to_unconfirmed_block` | The golden pins the exact label text. The spec states the bin contract, not the label wording. |
| The default path passes `full_span_cap=10**9`, `pointer_cap=0`, `pointer_token_budget=0`. | COMPATIBILITY (the call shape is pinned by the golden) | `provider_helpers.py` ~L745; `provider.py` prefetch path | Same golden tests | Documentation drift is listed below. |
| A tighter `token_budget` renders no more text than a generous one. | UNDETERMINED (budget honored; exact cut point not pinned) | `provider_helpers.py` `_pack_span_injection` | `test_render_and_fusion.py::test_token_budget_truncation_is_observed_not_asserted_as_intent` | Only a monotonic bound is asserted, deliberately. |
| Documentation of `full_span_cap` defaults (8 in the LongMemEval runbook) disagrees with the runtime default path. | KNOWN DEFECT (documentation drift) | Issues #193 and #221 | None | Only the docs are wrong here. The runtime default is pinned by the golden above. |

### 5. Source references and provenance

| Observed behavior | Class | Supporting evidence | Test reference | Limitations |
| --- | --- | --- | --- | --- |
| Each rendered span carries `id` equal to the stored `conversations.id`, and spans appear in the order the ranker supplied them. | UNDETERMINED (behavior observed; no spec line requiring citable ids was located in this pass) | `provider_helpers.py` render; `provider.py` prefetch | `test_render_and_fusion.py::test_default_render_keeps_source_ids_in_input_order`; `test_recall_and_lifecycle.py::test_recalled_span_carries_the_stored_turn_id_as_source_reference` | Only user spans are checked end to end. Assistant provenance is covered by the golden only. |

### 6. Owner scoping and isolation

| Observed behavior | Class | Supporting evidence | Test reference | Limitations |
| --- | --- | --- | --- | --- |
| Owner B's prefetch never returns owner A's span for an identical query, and it reports outcome `empty`. | COMPATIBILITY (CONTRIBUTING principle 3, owner ownership) | `provider.py` prefetch owner filter; `store.vector_search(agent_identity=...)` | `test_recall_and_lifecycle.py::test_owner_scope_blocks_cross_owner_recall` | Profile-scoped identity is a separate open issue: #9 (profiles share one recall namespace) and #14 (profile bound or global). This baseline does not test profiles. |

### 7. Empty, unavailable and degraded retrieval

The core contract and the Hermes adapter answer different questions, and this baseline keeps them separate.

- **Core operational semantics** (independent contract): `docs/specs/memory-core/v0.1/README.md` line 76: "Empty means a completed search found no eligible matches. A failed search returns unavailable." Line 56: "An unavailable store returns an error, never evidence of absence." `exchange.schema.json` enumerates both `empty` and `unavailable`. `src/castellan/errors.py` defines `StorageUnavailable`.
- **Adapter rendering** (Hermes, this provider): `HERMES_MEMORY_SPEC.md` layer table, row L0: Hermes `prefetch` must never raise and returns `""`. The adapter therefore returns `""` for empty, error and timeout alike.

**Two interfaces, documented separately (review decision 1).**

- **Public Hermes boundary (L0, spec layer table).** Hermes `prefetch` returns a `str` and never raises. For Hermes this is the only return channel, so empty, unavailable and timeout all arrive as `""`. This is what the adapter must keep emitting.
- **Core per-call outcome (integration target, not implemented by this provider).** The core returns, with each call, a structured result that distinguishes `empty` from `unavailable`. The adapter can render both as `""` while keeping the distinction internally. Hermes-visible bytes therefore do not change.
- **Attribution.** The adapter's `last_prefetch_outcome` is shared instance state. It cannot attribute an outcome to a call under concurrent use, so it is not an attribution mechanism and is not offered as the integration path. The per-call result above is.
- **Status.** This section records the integration target. It is not a claim that today's adapter consumes the new core. Partial degradation remains unresolved and is not decided here.

| Observed behavior | Class | Supporting evidence | Test reference | Limitations |
| --- | --- | --- | --- | --- |
| The adapter's `prefetch` returns `""` for an empty store, an embedder failure and a timeout. It never raises. | COMPATIBILITY (adapter rendering: spec layer table L0, "prefetch returns ''"; the HM-00D assignment requires preserving the existing rendered output) | `HERMES_MEMORY_SPEC.md` layer table L0; `provider.py` `prefetch` L1380–1400 | `test_recall_and_lifecycle.py::test_empty_store_recall_is_empty_outcome`, `::test_embedder_failure_returns_empty_with_error_outcome`, `::test_slow_retrieval_returns_empty_with_timeout_outcome` | This is adapter behavior. It is not evidence about core semantics, which are not exercised by this adapter. |
| The adapter's `last_prefetch_outcome` attribute reports `empty`, `error` or `timeout` for the same three cases. | UNDETERMINED. Shared instance state; it cannot attribute an outcome to a call under concurrent use. The integration path is the per-call core result (section above). | `provider.py` `_aprefetch` L1804–1806; `_mark_prefetch_timeout` L1304 | The three tests above | Shared mutable attribute, adapter-level only. Not an attribution mechanism. |
| A blank query returns `""` and leaves `last_prefetch_outcome` unchanged. | UNDETERMINED | `provider.py` `prefetch` first branch | `test_recall_and_lifecycle.py::test_blank_query_returns_empty_without_touching_outcome` | A caller that reads the outcome after a blank query sees a stale value. |
| Partial degradation (some sources available, others not; or budget exhaustion) has no defined semantics. | UNDETERMINED: UNRESOLVED. The core contract lists "budget exhaustion" among distinguishable outcomes (K6, K7) but does not define it. | `HERMES_MEMORY_SPEC.md` K6/K7 row; memory-core README K6/K7 | None | Deliberately left open. No test pins a partial-degradation result. |

### 8. Queue saturation and write loss

| Observed behavior | Class | Supporting evidence | Test reference | Limitations |
| --- | --- | --- | --- | --- |
| When the queue is full and the outbox is unavailable, the write is dropped. `sync_turn` raises nothing, `_dropped_writes` increments once per dropped span, one WARNING is logged, and no row is written. | KNOWN DEFECT #119. Not a compatibility requirement. Reproduced by a test that pins the current behavior. | `provider.py` `_enqueue_write` L509–558 (drop branch L535–545); spec layer table L1 states that loss is "no longer accepted" under V16 | Reproduction: `test_write_path.py::test_reproduction_queue_full_without_outbox_drops_with_warning_only`. Desired invariant: `test_write_path.py::test_no_silent_loss_when_queue_full_and_outbox_unavailable`, strict xfail. The invariant passes only if the lost turn is persisted or an ERROR-level record names its op_id (`tests/characterization/_attribution.py`, unit-tested in `test_attribution.py`). WARNING records and ERRORs about other turns do not satisfy it. Observed failure: `persisted=0, no ERROR naming the lost op_id(s)`. | The reproduction is forced by replacing `_put_nowait`, so it is deterministic. When #119 is fixed, the reproduction must be inverted or removed. The strict xfail must then have its marker removed. |
| When the outbox record exists, QueueFull defers the row back for replay (`outbox_unclaim` with reason "queue full") and nothing is counted as dropped. | COMPATIBILITY (spec layer table L1: "replay retries it… No longer accepted loss (V16)"; provider comments on the durable outbox) | `provider.py` L524–531; `_defer_outbox` L588 | `test_write_path.py::test_queue_full_with_outbox_available_defers_instead_of_dropping` | |
| `_defer_outbox` schedules `outbox_unclaim` with `run_coroutine_threadsafe` and never reads the future. A failure there would be invisible. | UNVERIFIED CANDIDATE | `provider.py` L588–595 | None | Not reproduced. Recorded as an investigation item only. |
| The existing sustained-pressure test `test_rapid_bulk_sync_turn_does_not_silently_drop_writes` passes on this machine. | UNDETERMINED (nondeterministic signal) | `tests/integration/test_queue_full_drop_bug.py` | Existing, unchanged | A passing run does not show the defect is absent. The forced tests above are the stable signal. |

### 9. Default generative model calls

Scope of the evidence: the instrumentation counts calls to `OpenAIChatModelExtractor.__call__` only. That establishes one fact: the extractor client class is not invoked under defaults. It does **not** establish that the system makes zero generative calls. Any other generative client, or a model call that bypasses this class, goes uncounted. Enumerating all generative clients was not done in this pass.

| Observed behavior | Class | Supporting evidence | Test reference | Limitations |
| --- | --- | --- | --- | --- |
| Under defaults (`extract_mode="rules_only"`, `work_capture=False`), ingestion, drain and prefetch do not invoke `OpenAIChatModelExtractor.__call__`. | COMPATIBILITY, for the extractor class only. The requirement is `docs/decisions/ADR-001-independent-memory-core.md` line 71: "Default ingestion and retrieval must require zero generative model requests. Measure those requests separately from local embedding inference. Keep optional inference explicit and disclose where data is processed." This row measures only the extractor class. | `src/hermes_librarian/extract_model_client.py` L87; `config.py` defaults | `test_recall_and_lifecycle.py::test_default_config_is_rules_only_and_capture_off`, `::test_extractor_client_not_invoked_under_defaults` | Instrumentation is kept as is. A system-wide zero-call claim is NOT substantiated by this test. |
| No system-wide zero-generative-call claim is made. | Not a behavior. A scope statement. | This section | None | Closing this requires enumerating every generative client and instrumenting each. Out of scope for this PR. |

### 10. Initialization and shutdown

| Observed behavior | Class | Supporting evidence | Test reference | Limitations |
| --- | --- | --- | --- | --- |
| `initialize()` starts a daemon event-loop thread, and `shutdown()` stops the loop and lets the thread exit. | COMPATIBILITY (lifecycle is required for the Castellan handoff; HM-00C tests the same shape) | `provider.py` L223–227 (`initialize`), L2630–2715 (`shutdown`) | `test_recall_and_lifecycle.py::test_initialize_then_shutdown_releases_loop_thread` | The first shutdown is characterized. A second shutdown is not a no-op (next row). |
| `shutdown()` does not clear `_loop` or `_thread`. It sets `pool` to `None`. | UNDETERMINED (pinned as observed) | `provider.py` L2630–2715 (`pool = None`; no `_loop = None`) | `test_recall_and_lifecycle.py::test_initialize_then_shutdown_releases_loop_thread` | Whether a stale `_loop` is harmful is not established. |
| Shutdown's emptiness check races with the stop sentinel. The check can see the sentinel still queued, in which case shutdown logs "write queue still busy after 5.0s drain — abandoning 0 queued write(s)" and skips `_pool_close`. Or it can see an empty queue, in which case the pool closes. | UNDETERMINED: KNOWN DEFECT CANDIDATE. Treated as a defect candidate per review. Not yet confirmed as a production defect. | `provider.py` `shutdown` L2630–2715: `_drain_then_stop` queues the `None` sentinel and sets `done`; `drained = ... .empty()` is evaluated after `done.wait`. | Deterministic branch tests: `test_recall_and_lifecycle.py::test_reproduction_sentinel_queued_skips_pool_close` (pins the skip), `::test_shutdown_closes_pool_when_queue_looks_empty` (pins the clean path), and `::test_shutdown_must_not_skip_pool_close_when_only_sentinel_is_queued` (strict xfail, the invariant "close pool" from the `shutdown` docstring). | **Measured race rate** from `tests/characterization/shutdown_race_probe.py` (manual; not collected): session 1, pool close skipped in 3 of 8 runs; session 2, 5 of 8. The rate varies between sessions, so it is not a fixed property. |
| The `still busy` warning is logged with "abandoning 0 queued write(s)" when the queue had nothing to abandon. | UNDETERMINED (message wording and condition; a symptom of the row above) | `provider.py` L2660–2670 | `test_reproduction_sentinel_queued_skips_pool_close` asserts the message on the forced branch | The warning is misleading on a clean shutdown. |
| A second `shutdown()` is not a no-op. It schedules `_drain_then_stop` on the stopped loop; the call blocks for the full drain window (measured 5.00 s) and the coroutine is never awaited, which yields the RuntimeWarning "never awaited" in the attribution below. | KNOWN DEFECT CANDIDATE, pinned as observed. Not yet confirmed as a production defect. | `provider.py` `shutdown` L2630–2715 | `test_recall_and_lifecycle.py::test_second_shutdown_blocks_for_the_drain_window_observed` (measures the block; captures the warning inside `catch_warnings`; test-owned cleanup clears `loop._ready` and closes the loop) | The test uses private asyncio state (`loop._ready`) for its own cleanup only. |
| Teardown warnings, with HYPOTHESIZED causes. These are hypotheses, not proof of cause. No retained reproducer supports them; the probe scripts were removed. (a) Unclosed loops and asyncpg sockets disappeared after test teardown released pools skipped on the defective branch. This is an observed disappearance after cleanup, not proof of cause. (b) "never awaited": hypothesis that the second `shutdown()` schedules `_drain_then_stop` on the stopped loop. (c) "Event loop is closed" (unraisable): hypothesis that the drain consumer `_awrite_drain` stays pending on the drained branch, where `shutdown` cancels `_drain_task` only when the queue is not drained. (d) `unfinished_tasks == 1`: hypothesis that the sentinel is consumed without `task_done`. | UNDETERMINED. Causes (b)–(d) are hypotheses to be confirmed or refuted; no production change is proposed. Tracked in #226. | Forced-branch tests only; no retained probe | `test_recall_and_lifecycle.py::test_reproduction_sentinel_queued_skips_pool_close` (asserts `drain.done()` and `unfinished == 1` on the forced branch, a pin of current state, not proof of the hypothesized cause); `::test_shutdown_closes_pool_when_queue_looks_empty` (asserts `not drain.done()`) | The forced tests pin the branch state. They do not prove why the warnings appear in production shutdown. The pytest-asyncio `asyncio_default_fixture_loop_scope` deprecation is repository configuration, pre-existing and out of scope. |
| Shutdown characterization depends on private asyncio state and on timing. Private state: `loop._ready` (cleared by the second-shutdown test's own cleanup) and `queue._unfinished_tasks` (asserted on the forced branch). Timing: the real race rate is intermittent (measured 3 of 8 and 5 of 8 in the manual probe). | UNDETERMINED. Dependency record, not a behavior claim. | `tests/characterization/test_recall_and_lifecycle.py` | Those tests themselves | A Python or asyncio upgrade can break these tests without changing production behavior. Tracked in #226. |

## Cross-cutting findings

- **Nondeterminism.** The sustained-pressure drop test (#119) passes on this machine, so it cannot show the defect is absent. The shutdown race is intermittent. The characterization suite pins each branch by forcing the check, so its results are reproducible. The race rate is measured separately by the manual probe.
- **Fixtures.** Synthetic inputs are in `tests/characterization/fixtures/`. The embedder is `tests/characterization/_fakes.py` (SHA-256 vectors, no model download, no network). The `RaisingEmbedder` there injects embedding failure. No live user memory was touched. Writes went only to `hermes_test`.
- **Documentation drift.** CONTRIBUTING.md names V26 as the highest migration. AGENTS.md does not name a version. The migrations on disk run through V29. Not changed here: AGENTS.md is a protected file, and migration documentation is out of scope for this PR.
- **Related findings tracked:** #119 (queue loss, P0 KNOWN DEFECT); #226 (shutdown race, private asyncio dependency and timing; hypotheses in area 10); #227 and #228 (outbox and dedupe investigations, UNVERIFIED CANDIDATES); #229 (rendering semantics, control characters); #9 and #14 (profile identity, not tested); #193 and #221 (`full_span_cap` documentation drift). Retrospective register: #225. Governance: #224.

## Unverified investigation candidates (not findings)

These come from code reading and have not been reproduced. They are recorded so they are not lost. No production change is proposed here.

1. **Dedupe race.** The lookup and insert in `insert_turn` are separate statements with no content uniqueness constraint. Concurrent identical writes may both insert.
2. **Outbox failure invisibility.** `_defer_outbox` never reads the future from `run_coroutine_threadsafe`, so an `outbox_unclaim` failure would leave no trace.

## Coverage gaps

- Dedupe race between lookup and insert (area 2): no reproduction.
- Vector ordering and tie behavior on the database path (area 3).
- Provenance for assistant spans, and the `token_budget` cut point (areas 4 and 5).
- Partial degradation has no defined semantics and no tests (area 7). The core-level distinction is not exercised by this adapter.
- `_defer_outbox` failure visibility (area 8).
- Shutdown race: reproduced by forced branches and measured by a manual probe, but not reproduced deterministically through the real race (area 10).
- Generative-call count covers only `OpenAIChatModelExtractor` (area 9). No system-wide claim.
- Profile-scoped identity (#9, #14) is not covered by owner tests.
- Ledger counts for `DROPPED` are not asserted. Only the warning, the counter, and the absence of a row are.

## Property-based coverage (HM-00D.1, Hypothesis)

Pure properties live in `tests/property/test_span_render_properties.py` and run by default. The
database-backed dedup property lives in `tests/integration/test_dedupe_boundary_property.py`.
Both use the repository's Hypothesis setup. Explicit boundary examples, goldens and
deterministic defect reproductions are kept and not replaced.

**Added (passing):**

- Budget: the rendered block's `count_tokens` never exceeds `token_budget`; an empty span list renders nothing at any budget. The budget is checked with the same counter the renderer uses. Absolute counts depend on whether tiktoken's encoding loads (character fallback otherwise), so the invariant is self-consistent rather than a fixed token count.
- Determinism: identical inputs render identical bytes; the renderer does not mutate its input.
- Bin separation: each span in the output lands in the bin the rule assigns (user/doc, or accepted/used assistant, grounded; other assistant unconfirmed). An earlier sample (49 grounded-only, 4 unconfirmed-only, 53 both in 120 draws) is diagnostic only; the explicit witnesses are the evidence.
- Forged markup: bin markup inside content cannot create extra grounded or unconfirmed blocks.
- Unicode: control-free content renders as well-formed markup; Unicode letters survive rendering unchanged.
- `parse_span_ref`: never raises; returns a known shape; round-trips for conversation, memory and doc refs; rejects negative conversation ids.
- Fusion: output is the unique union with non-increasing scores; each score equals the sum of reciprocal unique ranks; deterministic; inputs unmutated.
- Dedup boundary (integration, hermes_test): an identical repeat is a dedupe hit iff `len(content) >= 80` in code points, over Unicode letters, with explicit 79/80 cases including multi-byte text.

**Deterministic witnesses (review decision 2).** Explicit inputs show each interesting case is reachable without relying on generator frequencies: both bins in one output; grounded only; unconfirmed only; accepted assistant speech routed to grounded; a binding budget (the untruncated output exceeds the budget, and the truncated output is within it); and overlapping fusion inputs (the vector copy is kept, and the score is the sum of both reciprocal ranks). Generated properties are unchanged. No percentage floor is asserted. A fixed seed or a sampled percentage would show reach, not correctness. Diagnostic only, from one earlier run with example persistence disabled: 122 of 200 renders non-empty, 55 with both bins, 102 budget-binding. These counts informed no threshold and are not asserted.

**Reused (existing, unchanged):** `tests/property/test_owner_leakage.py` for owner-scoped filtering across retrieval, `memory_get`, deletes and graph paths. Its three strict xfails (ISO-F1 to F3) remain.

**Deferred and why:**

- A new owner-scope property: the renderer is owner-agnostic, and owner filtering is store SQL. `test_owner_leakage` already covers it, so a second property would duplicate it.
- A 10-minute window property: requires clock control. The 9- and 11-minute examples in `test_dedupe_window.py` cover it.
- `op_id` idempotency as a property: the explicit example covers the replay path.
- Pointer tier (`pointer_cap`, `pointer_token_budget`) budget properties: not generated in this pass. The default path sets `pointer_cap=0`.
- Redaction (`_redact_secrets`) properties: the redaction contract is not specified in the material reviewed, so no property was written.

**Observed rendering limitation (not encoded as a property):** C0 control characters in span content (`\x00`, `\x01`) are emitted raw. `html.escape` does not remove them, and the block is then not well-formed XML. The well-formedness property excludes control characters with a comment, and the observation is pinned in `tests/characterization/test_render_and_fusion.py::test_control_characters_are_emitted_unescaped_observed`. A separate assignment will establish the rendering and transformation contract. This PR does not fix production rendering.

No other counterexample was found in the property runs.

## Test results (this branch)

- Default suite (`pytest tests`): **2080 passed, 7 skipped** on the code in this commit. It includes the 22 property tests in the render and fusion module (16 generated, 6 deterministic witnesses), the 5 attribution unit tests and the pinned control-character observation. The pre-HM-00D.1 count was 2045 passed, 7 skipped.
- Integration tier including DB-backed properties (`pytest tests/property tests/integration tests/characterization -m integration --override-ini="addopts=" --migrate --dsn ...`, with `HERMES_LIBRARIAN_DSN` exported, against a freshly created `hermes_test` with 27 migrations applied): **296 passed, 2 skipped, 6 xfailed**. The 6 xfails are the 3 existing strict ISO-F xfails in `test_owner_leakage`, the existing #119 test, and the two new strict invariants. Without `HERMES_LIBRARIAN_DSN`, `test_smoke::test_verify_pipeline` refuses to run (by design; it does not fall back to :5450).
- Characterization suite alone on the same database: **24 passed, 2 xfailed** (the two strict invariants). Run with `--runxfail`, both fail for the stated reasons: #119 `persisted=0, no ERROR naming the lost op_id(s)`; shutdown `[] == [1]` (pool close skipped).
- Ruff on `tests/characterization` and `tests/property`: clean.
- Manual shutdown race probe (not part of pytest): skipped pool close in 3 of 8 runs (session 1) and 5 of 8 runs (session 2).
- Teardown warnings from shutdown are attributed in area 10. The remaining warning is the pytest-asyncio fixture-loop-scope deprecation, which is repository configuration and out of scope.
