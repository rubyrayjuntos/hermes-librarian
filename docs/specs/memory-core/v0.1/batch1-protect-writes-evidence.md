# Castellan-mem Batch 1 · Protect writes · evidence

**Scope** · #119 fix, #226 fix, and investigations #227, #228, #230 under the Batch 1 brief on issue #242 (comment 7798173836).
**Base** · `main` at `c64047e` (PR #240 merged). **Branch** · `fix/242-castellan-batch1-protect-writes`.
**Status** · Evidence for review. Not merged. Final acceptance rests with the maintainer.

Commits, in order:

| SHA | Item | Kind |
|---|---|---|
| `bae84ea` | #119 | Production fix (log level and attribution), replay tests, xfail conversion |
| `ef8bfed` | #226 | Production fix (join-based drain, ordered teardown), schedule tests, xfail retired |
| `fa3f138` | #226 | Type narrowing only (mypy). No behavior change |
| `7c29b52` | #227, #228, #230 | Investigation tests only. No production change |

## Environment and isolation

- Database: throwaway container `hermes-pg-test` from `hermes-memory-postgres:ci`, bound to `127.0.0.1:5432`, database `hermes_test`. Verified before use. Ports 5450 and 5452 were not touched.
- Password: generated per container and never written to disk. Read from the container's own config at run time. A DSN that reached pytest output once was redacted from the log, and the container was rotated.
- No external inference, paid service, personal data or credentials in artifacts. No schema, CI, identity, release metadata, rendering or public API change.

## Per-item results

| Issue | Observed result | Evidence | Remaining risk | Disposition |
|---|---|---|---|---|
| **#119** silent drop under QueueFull | Irrecoverable drops are now ERROR and name the lost `op_id` and outbox state. Confirmed loss (no outbox record) is distinguished from unconfirmed (a timed-out record may still commit). Confirmed-outbox rows replay exactly once. A timed-out commit is recovered, not lost. No queue pressure gives no ERROR. | `bae84ea`; `tests/characterization/test_write_path.py`; `tests/characterization/test_queue_full_outbox_replay.py`; `tests/integration/test_queue_full_drop_bug.py` | **Loss is still possible in process.** The fix makes a drop loud, not durable. A `QueueFull` with no outbox record is still lost for that process. The synchronous path also logs WARNING `enqueue failed` on every QueueFull, including recovered ones. | Safe to merge. Recommend a durability decision as a separate issue. |
| **#226** shutdown skips pool close | Drain completion comes from `join()`, not `empty()`. The pool closes on the sentinel-queued schedule. Background tasks are cancelled and awaited before the pool closes. The pool reference clears only after the close. The loop thread is joined. A repeated shutdown returns at once. Probe, pre-fix vs fixed: pool skipped 4/20 vs 0/20. | `ef8bfed`, `fa3f138`; `tests/characterization/test_recall_and_lifecycle.py`; `tests/characterization/test_shutdown_schedules.py`; `evidence-242/probe-226-fixed.log` and `evidence-242/probe-226-pre-fix.log` | Probe sample is small (20 runs per arm). Schedules are forced, not natural races. The in-flight drain timeout test relies on a 3 s embedder delay. | Safe to merge. |
| **#227** deferred outbox failure unobserved | A failed `outbox_unclaim` is **invisible**: no log, counter or ledger. The row stays leased until lease expiry (600 s in production). Expiry recovers it and it replays once. A lost fence is refused and its result discarded. No loss shown. | `tests/characterization/test_defer_outbox_investigation.py` (4 tests, with a successful-unclaim control) | Possible parking if a row is abandoned repeatedly: each claim increments attempts and `JOB_MAX_ATTEMPTS = 5` parks it. **Not demonstrated.** | Confirmed reporting defect, not loss. Not escalated to P0. Next decision: report failed defers at ERROR. |
| **#228** concurrent duplicate inserts | Same `op_id` concurrently → 1 row (idempotent). Sequential identical long text → 1 row (dedupe works). **Concurrent identical long text with distinct `op_id`s → 8, 5, 8, 8, 8 rows out of 8** (5 repeats). Short text and distinct owners are never merged. | `tests/integration/test_insert_turn_concurrency.py` | **Confirmed race against the store's own dedupe contract.** Not reachable through the in-process provider, which drains with a single consumer. It is reachable from concurrent callers such as other workers, replays or direct Store use, and this batch did not test those. No schema change proposed. | Investigation complete. Next decision: a non-schema serialization fix (advisory lock or transaction), to be chosen separately. |
| **#230** cancelled open | Interrupted before handoff (1 ms, 3 ms): `StorageUnavailable`, no handle, 0 sessions, no task delta. Longer timeouts gave a handle. Schema failure after connect and cancellation after handoff both released every session. | `tests/integration/test_castellan_open_cancellation.py` | **Cannot observe** a handshake in flight before its backend appears in `pg_stat_activity`. The sweep covers 5 deadlines. "No leak claimed" holds for this sample only. | Investigation complete. No leak found. |

## Commands and counts

Environment: Python 3.13, venv at `/home/claude/venv`. Integration runs use `--migrate --dsn <hermes_test>`, with `HERMES_LIBRARIAN_DSN` set. The DSN is redacted from all logs.

| Suite | Baseline (`c64047e`) | Final (`7c29b52` plus `fa3f138`) |
|---|---|---|
| Default `pytest tests` | 2140 passed, 7 skipped | 2140 passed, 7 skipped (new tests are integration-marked and deselected) |
| Property `pytest tests/property` | 284 passed | 284 passed |
| Characterization + integration | 306 passed, **3 xfailed** (#119 ×2, #226 ×1) | **326 passed, 0 xfailed** |
| `mypy` (configured files, 16 sources) | clean | clean |
| `ruff check` on changed files | clean | clean |

Baseline integration alone was 269 passed and 1 xfailed. The earlier baseline run failed `test_verify_pipeline` because `HERMES_LIBRARIAN_DSN` was not set. The DSN was added and the failure disappeared, so it is environmental.

Strict xfails: 3 in the baseline, all retired. Each is now a passing invariant. Obsolete snapshots were inverted and the history kept in the docstrings.

Negative controls: each fixed item was run against its pre-fix code. #119 pre-fix: 4 failed. #226 pre-fix: 6 failed and 1 error. The replay and control tests passed on both sides, as expected, because replay behavior already existed.

## Teardown warnings

`pytest -W default` on characterization and integration shows `ResourceWarning: unclosed event loop` in `test_model_publish` and `test_noun_label_scoped_lookup`. The same warning appears in the base run (`c64047e`). It is pre-existing, not caused by this batch, and not fixed here. No `never awaited` or `Task was destroyed` warnings appear in the final run.

## Causal probe for #226 (logs in `evidence-242/`)

`tests/characterization/shutdown_race_probe.py`, 20 runs each, on a clean shutdown with zero writes.

- Pre-fix (`bae84ea`): pool close skipped in **4/20** runs. The "still busy" warning appeared in those runs.
- Fixed (`fa3f138`): pool close skipped in **0/20** runs.

Caveat: the probe's `empty()` spy now records calls made by `asyncio.Queue.get()` in the drain, not a shutdown check, because the shutdown no longer calls `empty()`. The outcome columns (`pool_closed`, `still_busy_warning`) are the causal measures.

## False-pass review

1. **#119 attribution** is satisfied by an ERROR that contains the op_id. The test also checks that no content is logged. A test could still pass if the log merely contains the op_id in an unrelated ERROR. The attribution helper requires an ERROR at or above ERROR level, and the message is checked for the op_id, so this is covered, but it is not an independent check of which operation the ERROR refers to.
2. **#226** is verified by database state (`pending` or `leased` rows, rows persisted), not by the provider's counters alone. The in-flight test asserts every acknowledged `op_id` is either persisted or held. That is a real invariant, but it is weak for duplicates. A duplicate row for one op would still pass.
3. **#227 and #228** are observations. They pin current behavior and assert only deterministic facts. The #228 race is asserted only as `1 <= rows <= N`, so the observed duplicates do not fail the suite. A fix would not be detected by that test.
4. **#230** uses a monitor connection filtered by unique application_name. A session from a different test could be miscounted only if names collided, which the UUID suffix prevents.
5. **Thresholds**: the 1 ms, 3 ms and 3 s values are chosen to exercise interruption points. They are not calibrated against observed latency.

## Residual risks and blocked items

- **Safe to merge:** #119 (`bae84ea`), #226 (`ef8bfed`, `fa3f138`), and the investigation tests (`7c29b52`) as evidence. The investigation tests change no production code.
- **Blocked, needs decision:** durability of a dropped write (#119 residual), reporting of failed defers (#227 fix), and serialization of duplicate inserts (#228 fix). Each needs a separate decision before code.
- **Not claimed:** no KPI is changed. No "zero loss" guarantee. No benchmark. The probe is a sample of 20 runs.

## Decisions needed

1. **Durability for in-process drops.** Should a `QueueFull` with no outbox record stay loud-only, or block briefly, or fail the caller? The brief excludes a public API change, so this is a maintainer decision.
2. **Failed defer reporting (#227).** Confirm that a failed `outbox_unclaim` should log at ERROR and count, without changing retry behavior.
3. **Duplicate inserts (#228).** Choose a non-schema serialization approach, or accept that cross-worker duplicates are out of scope for Batch 1 and record that.
