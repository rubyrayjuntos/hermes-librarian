# Castellan-mem Batch 1 · Protect writes · evidence

**Scope** · #119 fix, #226 fix, and investigations #227, #228, #230 under the Batch 1 brief on issue #242 (comment 7798173836). Revised after the independent review on PR #244 (comment 7798774918).
**Base** · `main` at `c64047e` (PR #240 merged). **Branch** · `fix/242-castellan-batch1-protect-writes`.
**Status** · Evidence for review. Not merged. Final acceptance rests with the maintainer.

Commits, in order:

| SHA | Item | Kind |
|---|---|---|
| `bae84ea` | #119 | Production fix (log level and attribution), replay tests, xfail conversion |
| `ef8bfed` | #226 | Production fix (join-based drain, ordered teardown), schedule tests, xfail retired |
| `fa3f138` | #226 | Type narrowing only (mypy). No behavior change |
| `7c29b52` | #227, #228, #230 | Investigation tests only. No production change |
| `ecfe4fe`, `19527b8` | evidence | This report and redacted probe logs |
| revision (head of branch at this update) | #119, #226, evidence | Review corrections, described under "Review revisions" below |

## Environment and isolation

- Database: throwaway container `hermes-pg-test` from `hermes-memory-postgres:ci`, bound to `127.0.0.1:5432`, database `hermes_test`. Ports 5450 and 5452 were not touched.
- Password: generated per container and never written to disk. Read from the container's own config at run time. A DSN that reached pytest output once was redacted from the log, and the container was rotated. Logs in this report contain no DSN or password (checked).
- No external inference, paid service, personal data or credentials in artifacts. No schema, CI, identity, release metadata, rendering, public API, backpressure, transaction-architecture or content-deduplication change.

## Per-item results

| Issue | Observed result | Evidence | Remaining risk | Disposition |
|---|---|---|---|---|
| **#119** silent drop under QueueFull | Every irrecoverable in-process drop is an ERROR that names its own `op_id`. The label says whether the database outcome is known. With no outbox store configured the loss is confirmed for this process. Otherwise the label is `unconfirmed`, because a record may exist. Confirmed-outbox rows replay exactly once. A lost response after a commit is recovered, not lost. No queue pressure gives no ERROR. | `bae84ea`, revision; `tests/characterization/test_write_path.py`; `tests/characterization/test_queue_full_outbox_replay.py`; `tests/integration/test_queue_full_drop_bug.py` | **A drop is still lost in process.** The fix makes it loud and attributable, not durable. See "Residual loss versus logging". The synchronous path also logs WARNING `enqueue failed` on every QueueFull, including recovered ones. | Safe to review. Durability is a separate maintainer decision. |
| **#226** shutdown skips pool close | Drain completion comes from `join()`, not `empty()`. Background tasks are cancelled and awaited before the pool closes. The pool reference clears only after a confirmed close. The loop is stopped and its thread joined only after the pool is released. Shutdown reports `complete` only when both steps succeed. Otherwise it reports `incomplete`, and a later call retries. A repeated call after completion returns at once. Probe: pool skipped 4/20 before the fix, 0/20 after the first fix, and 0/20 after the revision. | `ef8bfed`, `fa3f138`, revision; `tests/characterization/test_shutdown_lifecycle.py`; `tests/characterization/test_shutdown_schedules.py`; `tests/characterization/test_recall_and_lifecycle.py`; `evidence-242/probe-226-{pre-fix,fixed,revised}.log` | Probe sample is 20 runs per arm, on a clean shutdown with zero writes. The in-flight drain test uses a 3 s embedder delay to force in-flight writes. The close-failure and join-timeout paths are injected, not observed in production. | Safe to review. |
| **#227** deferred outbox failure unobserved | Before the correction, a failed `outbox_unclaim` was invisible: no log, counter or ledger. Now the done callback observes every deferral and records exactly one outcome: released (silent), stale fence (INFO and `_stale_defers`), or failure (ERROR naming the outbox id, fence, stage and exception type, and `_failed_defers`). Retry state is unchanged: the row stays leased until lease expiry (600 s in production), then replays once. No loss shown. | Branch `fix/227-defer-outbox-observability` (based on `5397107`); `tests/characterization/test_defer_outbox_investigation.py` (5 tests: successful control, failed unclaim, scheduling failure, lease-expiry recovery, lost fence) | Parking after repeated abandonment (`JOB_MAX_ATTEMPTS = 5`) is still a hypothesis, not demonstrated. The negative control is partly weak (see below). | Reporting defect corrected. Not loss. Ready for review with the other items. |
| **#228** concurrent duplicate inserts | Same `op_id` concurrently → 1 row. Sequential identical long text → 1 row. **Concurrent identical long text with distinct `op_id`s → 8, 5, 8, 8, 8 rows out of 8** (5 repeats). Short text and distinct owners are never merged. | `tests/integration/test_insert_turn_concurrency.py` | **Confirmed race against the store's dedupe contract.** Not reachable through the in-process provider, which drains with a single consumer. Reachable from concurrent callers such as other workers, replays or direct Store use, which this batch did not test. No schema change proposed. | Investigation complete. Next decision: a non-schema serialization fix, chosen separately. |
| **#230** cancelled open | Interrupted before handoff (1 ms, 3 ms): `StorageUnavailable`, no handle, 0 sessions, no task delta. Longer timeouts gave a handle. Schema failure after connect and cancellation after handoff both released every session. | `tests/integration/test_castellan_open_cancellation.py` | **Cannot observe** a handshake in flight before its backend appears in `pg_stat_activity`. The sweep covers 5 deadlines. "No leak" holds for this sample only. | Investigation complete. No leak found. |

## Review revisions (PR #244, comment 7798774918)

The review was checked point by point against the code. All three points were valid.

1. **#226 shutdown completion (valid).** The committed code set `_shutdown_complete = True` unconditionally, even after a failed pool close or an unconfirmed thread join. The loop was stopped before the pool was confirmed closed, so no retry was possible. **Revision:** explicit `_shutdown_state` of `complete` or `incomplete`. A failed pool close keeps the pool and leaves the loop running for a retry. The loop is stopped, joined and closed only after the pool is released. Repeated calls retry unfinished steps. Tests: `test_failed_pool_close_is_incomplete_then_retry_completes`, `test_loop_thread_that_does_not_terminate_is_incomplete_then_recovers`, `test_repeated_shutdown_after_complete_is_terminal_and_quiet`.
2. **#119 attribution (valid).** The committed code labelled any non-timeout exception as `failed`, which means absent, and treated a `None` result as absent. A lost response after a commit can raise any exception type. **Revision:** only a missing outbox store is `absent`. Every attempted failure and every `None` result is `unconfirmed`. The drop message separates the certain local queue-full event from the unknown database outcome. The shutdown warning no longer implies that every queued write is replayable. Tests: late commit parametrized over `TimeoutError` and `ConnectionResetError` with exactly one op_id per ERROR and set equality; definitive outbox refusal with independent database checks (0 conversations, 0 outbox rows, replay finds nothing); per-op coverage in `test_no_silent_loss_when_queue_full_and_outbox_unavailable`.
3. **In-flight evidence strength (valid).** The old test asserted only that each op was persisted or held, so a duplicate would pass. **Revision:** the test waits until all six ops are enqueued, shuts down mid-flight, starts a second provider on the same owner, replays the held rows and drains. It then asserts exactly one `conversations` row per enqueued op and no leftover outbox rows.

Fixing the review also exposed one brittle test. `test_shutdown_stops_the_log_after_the_write_drain` in `tests/test_decision_log_provider.py` checked the source text for `loop.stop`. The shutdown now calls `live.stop`, so the check failed while the ordering it protects still held (`_drain_then_stop`, then `_stop_decision_log()`, then the loop stop). Only the expected spelling changed.

## Residual loss versus logging

These are separate facts, and the report keeps them apart.

- **Logging (fixed in this batch):** an in-process drop is always an ERROR that names its own `op_id`. The outbox label says whether the database outcome is known.
- **Loss (not fixed):** a `QueueFull` with no outbox record is lost for that process. The "unconfirmed" label is conservative. When the outbox refuses before any insert, the write is lost, and the database confirms 0 rows (tested). The label does not mean recovery is possible.
- **Shutdown:** writes without an outbox record cannot be replayed by this process after shutdown. The shutdown warning says so.

## Commands and counts

Environment: Python 3.13, venv at `/home/claude/venv`. Integration runs use `--migrate --dsn <hermes_test>` with `HERMES_LIBRARIAN_DSN` set and redacted from all logs.

| Suite | Baseline (`c64047e`) | Final (revision) |
|---|---|---|
| Default `pytest tests -m "not integration"` (same selection as the default addopts) | 2140 passed, 7 skipped | **2140 passed, 7 skipped** (one source-order assertion was updated mid-run; see above) |
| Property `pytest tests/property` | 284 passed (as recorded earlier) | **289 passed, 3 xfailed.** The 3 xfails are pre-existing ISO-F1 to ISO-F3 in `tests/property/test_owner_leakage.py`, not touched here. The earlier count of 284 was not reconciled against a fresh base run, and the difference is open. |
| Characterization + integration | 306 passed, 3 xfailed (#119 ×2, #226 ×1) | **331 passed, 0 xfailed** |
| `mypy` (configured files, 16 sources) | clean | **clean** |
| `ruff check` on changed files | clean | **clean** |

The earlier baseline integration run failed `test_verify_pipeline` because `HERMES_LIBRARIAN_DSN` was not set. The DSN was added, so the failure is environmental.

## Negative controls

- **#119 tests against `19527b8` (pre-revision attribution):** 2 failed, 7 passed. The two failures are the `ConnectionResetError` late-commit variant and the definitive-refusal test. The old code labels both `outbox=failed`, which is the gap the review named. The `TimeoutError` variant passes on the old code, as expected, because the old code already labelled timeouts unconfirmed.
- **Shutdown tests against `ef8bfed` (pre-revision shutdown):** 3 failed, all with `AttributeError: _shutdown_state`. **This is a weak control.** Those tests fail on a missing attribute, not on the behavior they assert. A behavior-level control would need the old code to expose the same state, and this batch did not build one. The shutdown tests are therefore verified by their behavior on the revised code, not by a discriminating negative control.
- Earlier controls, before the revision: #119 pre-fix 4 failed; #226 pre-fix 6 failed and 1 error.

## Teardown warnings

`pytest -W default` on characterization and integration showed `ResourceWarning: unclosed event loop` in `test_model_publish` and `test_noun_label_scoped_lookup` in the earlier run. The same warning appears on the base run (`c64047e`). It is pre-existing and not fixed here.

## Causal probe for #226 (logs in `evidence-242/`)

`tests/characterization/shutdown_race_probe.py`, 20 runs per arm, clean shutdown with zero writes. The script is not collected by pytest.

- Pre-fix (`bae84ea`): pool close skipped in **4/20** runs. The "still busy" warning appeared in those runs. (`probe-226-pre-fix.log`)
- Fixed (`fa3f138`): pool close skipped in **0/20** runs. (`probe-226-fixed.log`)
- Revised (this update): pool close skipped in **0/20** runs. (`probe-226-revised.log`)

Caveat: the probe's `empty()` spy records calls made by `asyncio.Queue.get()` in the drain, not a shutdown check, because the shutdown no longer calls `empty()`. The outcome columns (`pool_closed`, `still_busy_warning`) are the causal measures.

## False-pass review

1. **#119 attribution.** An ERROR containing the op_id satisfies the check. A test could still pass if the op_id appears in an unrelated ERROR. The revised tests reduce this by requiring exactly one op_id per ERROR and set equality with the enqueued ops. It is still a log-based check, so it does not prove which database row an ERROR refers to.
2. **#226.** Verified by database state (`pending` or `leased` rows, persisted rows), not by provider counters alone. The in-flight test now checks exact per-ID counts after recovery, so duplicates and omissions fail. The lifecycle tests check state, but the injected failures are simulated, not observed in production.
3. **#227 and #228** are observations. The #228 race is asserted only as `1 <= rows <= N`, so the observed duplicates do not fail the suite. A fix would not be detected by that test.
4. **#230** uses a monitor connection filtered by a unique application_name. A session from another test could be miscounted only if names collided, which the UUID suffix prevents.
5. **Thresholds.** The 1 ms, 3 ms, 3 s and 0.5 s values are chosen to exercise interruption points. They are not calibrated against observed latency.
6. **Negative control for shutdown** is weak (see above). Treat the shutdown revision as verified by behavior, not by a discriminating control.

## #227 correction

- Change: `_defer_outbox` keeps the scheduled future and observes it in a done callback. Exactly one outcome per deferral. SQL, lease and fence behavior are unchanged.
- Failures use only the exception type in the message, so database detail and content are never logged.
- Tests: the failed-unclaim and scheduling tests were flipped from pinning the defect to pinning the correction. The control and lost-fence tests now also assert the new counters.
- Verification on the branch: default 2140 passed and 7 skipped; characterization and integration 332 passed; property 289 passed and 3 xfailed (the pre-existing ISO tests); mypy and ruff clean.
- Negative control (`5397107` with the new tests): 4 of 5 fail. Three of those fail on the new counter attributes, which is a weak control. The scheduling test fails on the missing ERROR (0 records, expected 2), which is the discriminating case.

## Residual risks and blocked items

- **Reviewable on current evidence:** #119 (`bae84ea` and revision), #226 (`ef8bfed`, `fa3f138`, revision), and the investigation tests (`7c29b52`) as evidence. The investigation tests change no production code.
- **Blocked, needs decision:** durability of a dropped write (#119 residual), reporting of failed defers (#227 fix), and serialization of duplicate inserts (#228 fix). Each needs a separate decision before code.
- **Not claimed:** no KPI is changed. No "zero loss" guarantee. No benchmark. Probe samples are 20 runs each.

## Decisions needed

1. **Durability for in-process drops.** Should a `QueueFull` with no outbox record stay loud-only, block briefly, or fail the caller? The brief excludes a public API change, so this is a maintainer decision.
2. **Failed defer reporting (#227).** Approved and implemented on `fix/227-defer-outbox-observability`: failures log at ERROR and count once, stale fences are separate, and retry behavior is unchanged.
3. **Duplicate inserts (#228).** Choose a non-schema serialization approach, or accept that cross-worker duplicates are out of scope for Batch 1 and record that.
