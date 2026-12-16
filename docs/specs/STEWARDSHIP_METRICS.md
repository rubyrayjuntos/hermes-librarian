# Stewardship metrics — schema v1 (`stewardship/1`)

Status: **design, not built**, except where a row says *captured (PR 212)*.
Owner of record: this file. `HERMES_MEMORY_SPEC.md` §2 "Decision log" links here; the
feasibility report links here. Change metric definitions here and nowhere else.

## 0. Why this exists

LongMemEval and BEAM measure one axis: does the right answer come back. This file
defines a second axis, **how a memory provider handles the data on the way**: what it
keeps, what it shows, what it hides, what it really erases, whether it can say where an
answer came from, and what that costs. Each metric has a stable id, a unit, a formula,
and a source, so numbers compare across installs, versions and other providers.

Design rules:

1. **Events in, metrics out.** Raw events (decision_log rows) stay local. Metrics are
   pure functions of events over a time window. Nothing leaves the machine except the
   outputs in §5, and only through the paths listed there.
2. **Throttle open.** Every hook emits every event. No sampling, no adaptive rate. Loss
   only happens at the queue (counted, §4) or when the breaker trips (recorded).
3. **"Not measured" is not zero.** A metric whose inputs don't exist yet reports
   `status: "n/a"`, never `0`. Example: withhold rate is n/a while the policy is
   `allow_all/1`, because nothing could have withheld.
4. **Two sources, labelled.** `source: "log"` = derived from a provider's own event log
   (self-reported). `source: "probe"` = measured from outside by the benchmark harness
   against the provider's public interface. Cross-provider comparisons use probe
   metrics; log metrics compare only between providers that emit this event schema.
5. **Tokenizer-neutral units.** Volume is counted in characters (`chars`). Tokens are
   optional and must name the tokenizer.

## 1. Event model (provider-neutral)

One event = one decision about one owner's memory. Field names match V28 `decision_log`.

| Field | Meaning | Hermes source |
|---|---|---|
| `owner` | whose memory | `agent_identity` |
| `seq` | per-owner order, 1, 2, 3… | appender |
| `principal` | who acted (harness/agent label) | `initialize(principal=)`, default `hermes` |
| `action` | `retain_admit`, `retain_drop`, `recall_expose`, `recall_withhold`, `delete`, `correct`, `audit` | hook |
| `target_ref` | local pointer (row id, `memory_entry:<name>`), never content | hook |
| `policy_id` | rule that made the call | `allow_all/1` today |
| `payload_hash` | reserved: keyed hash of content (not in v1) | always NULL |
| `meta` | flat facts, keys in §2 | hook |
| `created_at`, `prev_hash`, `entry_hash` | time + SHA-256 chain | appender |

Every event in schema v1 also carries `meta.m = 1` (schema version). **Gap:** PR 212 rows
do not set `m`; readers treat a missing `m` as `1` for rows written before it lands.

### 1.1 Meta keys

| Key | Type / unit | On actions | Status |
|---|---|---|---|
| `reason` | code: `noise`, `non_primary_context` | retain_drop | captured (PR 212) |
| `role` | `user` / `assistant` / … | retain_admit, retain_drop | captured |
| `type` | write item type | retain_drop (non-primary) | captured |
| `new` | bool, false = duplicate of an existing row | retain_admit | captured |
| `replayed` | bool, write replayed after restart | retain_admit | captured |
| `memory_action` | `add` / `replace` / `remove` | memory tool | captured |
| `tool` | `prefetch`, `memory_search`, `memory_get` | recall_expose | captured |
| `outcome` | `ok` / `timeout` / `error` (prefetch) | recall_expose | captured |
| `spans` | int, memories injected | recall_expose (prefetch) | captured |
| `chars` | int, characters returned | recall_expose | captured |
| `k`, `ids` | int, requested size / ids asked for | recall_expose (tools) | captured |
| `m` | int, schema version | all | **new** |
| `latency_ms` | float, hook-to-result wall time | recall_expose | **new** |
| `src` | list of ≤ 32 source refs (`conv:<id>`, `entry:<name>`, `doc:<id>`) actually returned | recall_expose | **new**, needs `clean_meta` to allow one bounded list |
| `n_targets` | int, items affected | delete, correct | **new** |

`src` holds local row ids, not content. It is the provenance link and the input to the
erasure probe. It never leaves the machine (§5).

## 2. Flow in

```
hook (provider, after result is built)
  └─ sink.emit()        non-blocking put, ~µs; drops if full (counted)
      └─ bounded queue  1,024 events
          └─ writer     every 0.5 s, batches of ≤ 200, own DB connection,
                        one transaction per owner under an advisory lock
              └─ decision_log (V28, append-only, hash-chained)
```

What can go wrong, in flow terms, and where it shows up:

| Condition | Physical analogue | Counter / signal | Response |
|---|---|---|---|
| Burst: events arrive faster than the writer drains | surge | `queued` rises, then `dropped` | breaker trips at > 1% drops over last 1,000 |
| Friction: writer slow (DB busy, disk) | back-pressure | `last_lag_s` | trips at > 30 s lag |
| Blockage: writer failing | burst pipe | `writer_errors`, `consecutive_errors`, `lost_on_error` | trips at 5 errors in a row |
| Drag on the main path | valve resistance | `emit_p50_ms`, `emit_p95_ms` | trips at p95 > 1 ms |
| Overflow of storage | tank full | `log_bytes` | trips at 1 GB |
| Spray: one action fans out to many events | spray | events per recall/turn (derive from log) | none in v1; watch in soak |

When tripped the log stops for the rest of the process. Memory keeps working. Tuning
these numbers is the soak run's job (`OC-PROD-3`); v1 keeps them fixed.

## 3. Metric catalogue

Window: per owner, UTC day buckets unless stated. `n` = events the metric is computed
from. "Captured" = computable from PR 212 rows with the log on.

### Retention (RET)
| Id | Measures | Formula | Unit | Status |
|---|---|---|---|---|
| RET-1 | admit rate | admit(new=true) / (admit(new=true) + drop) | ratio | captured |
| RET-2 | drop reasons | count of drop by `reason` | counts | captured |
| RET-3 | duplicate rate | admit(new=false) / admit | ratio | captured |
| RET-4 | correction rate | correct / admit | ratio | captured (memory tool only) |

### Recall exposure (REC)
| Id | Measures | Formula | Unit | Status |
|---|---|---|---|---|
| REC-1 | recalls | count recall_expose by `tool` | count | captured |
| REC-2 | exposure volume | p50 / p95 of `chars` | chars | captured |
| REC-3 | spans per prefetch | p50 / p95 of `spans` | count | captured |
| REC-4 | recall failure rate | outcome ∈ {timeout, error} / prefetch | ratio | captured |
| REC-5 | exposure breadth | distinct `src` / admitted items in window | ratio | needs `src` |

### Withholding (WTH)
| Id | Measures | Formula | Unit | Status |
|---|---|---|---|---|
| WTH-1 | withhold rate | withhold / (expose + withhold) | ratio | **n/a** until a policy other than `allow_all` exists |

### Erasure (ERA)
| Id | Measures | Formula | Unit | Status |
|---|---|---|---|---|
| ERA-1 | deletes logged | count delete (+ `n_targets`) | count | captured for memory tool `remove` only |
| ERA-2 | erasure coverage | delete paths hooked / delete paths that exist | ratio | **gap**, see §6 |
| ERA-3 | erasure proof | after delete of X, fraction of probe recalls whose `src` (log) or text (probe) still contains X | ratio, target 0 | **new**; log form needs `src`, probe form needs harness |

### Provenance (PRV)
| Id | Measures | Formula | Unit | Status |
|---|---|---|---|---|
| PRV-1 | provenance coverage | recall_expose with non-empty `src` / recall_expose with `chars` > 0 | ratio | needs `src` (0 today → report n/a) |
| PRV-2 | answer attributability (probe) | benchmark answers whose gold evidence session is in `src` | ratio | needs `src` + harness |

### Efficiency (EFF)
| Id | Measures | Formula | Unit | Status |
|---|---|---|---|---|
| EFF-1 | recall latency | p50 / p95 `latency_ms` | ms | needs `latency_ms` |
| EFF-2 | context cost | REC-2 (chars per recall); optional tokens with tokenizer name | chars | captured as chars |
| EFF-3 | logging overhead | `emit_p95_ms`; recall p95 on vs off (soak) | ms, % | counters captured; on/off needs soak |
| EFF-4 | storage per retained item | `log_bytes` / events; memory table bytes / admit | bytes | partial |

### Integrity of the evidence itself (INT)
| Id | Measures | Formula | Unit | Status |
|---|---|---|---|---|
| INT-1 | chain valid | `verify_chain` over the window passes | bool | function exists; no CLI |
| INT-2 | log completeness | written / (enqueued + dropped) | ratio | captured (counters, process-local) |
| INT-3 | breaker trips | count and reasons | count | captured (process-local) |

INT-2 and INT-3 qualify every other metric: a report with completeness < 0.99 is marked
`degraded`.

## 4. Health counters (process-local)

From `decision_log_status()` (PR 212): `enabled`, `tripped`, `trip_reason`, `principal`,
`policy_id`, `queued`, `enqueued`, `dropped`, `written`, `batches`, `writer_errors`,
`consecutive_errors`, `lost_on_error`, `last_lag_s`, `emit_p50_ms`, `emit_p95_ms`,
`log_bytes`, `size_warned`. They reset when the process exits. **Gap:** to compute INT-2
over a day they must be persisted; v1 plan is one `audit` event per process exit (and
on trip) carrying the counters in `meta`. That reuses the reserved `audit` action and
needs no migration.

## 5. Flow out

| Path | What leaves | Where to | Status |
|---|---|---|---|
| Local status | §4 counters | stdout (`hermes-librarian decisions status`) | function exists; no CLI |
| Local report | §3 metrics as the JSON envelope below, per owner, any window | stdout / file | not built |
| Evidence pack | rows for one owner + window, chain head, INT-1 result, report JSON | a file the user hands over | not built |
| Research share (opt-in) | daily envelope, aggregates only; no owner names, `target_ref`, `src`, or rows; any cell with n < 20 suppressed | research endpoint | not built; off by default; needs PRIVACY.md + consent |
| Benchmark harness | envelope per run, `source: "log"` and `"probe"` side by side | `docs/evals/**/artifacts/committed/` | not built |

Envelope (same shape for every path, so outputs compare):

```json
{
  "schema": "stewardship/1",
  "provider": {"name": "hermes-librarian", "version": "1.9.0"},
  "source": "log",
  "window": {"start": "2026-12-17T00:00:00Z", "end": "2026-12-18T00:00:00Z"},
  "scope": {"owners": 1},
  "integrity": {"chain_valid": true, "completeness": 1.0, "trips": 0, "status": "ok"},
  "metrics": {
    "RET-1": {"value": 0.91, "n": 412, "status": "ok"},
    "WTH-1": {"value": null, "n": 0, "status": "n/a"}
  }
}
```

`status` ∈ `ok`, `n/a` (inputs not recorded), `suppressed` (n below threshold),
`degraded` (integrity below bar).

## 6. Gaps to close before the metrics are trustworthy

1. **Provenance ids (`src`).** Without them PRV-1/2, REC-5 and the log form of ERA-3 are
   n/a. Needs a bounded list in `clean_meta` and the recall paths to pass returned ids.
   Recall output must stay byte-identical (existing on/off/broken test covers it).
2. **Erasure paths.** Inferred from a code search, not a full audit: deletions also
   happen in `store.delete_spans` (claims/conversation spans; no product entry point
   found), `purge_verify_turns` (verify cleanup), and doc re-ingest (doc tables are
   shared, not per owner). None are hooked. ERA-2 needs that audit; ERA-3 needs the
   probe either way.
3. **Recall latency** (`latency_ms`) is not recorded.
4. **Schema version** (`meta.m`) is not recorded.
5. **Counters are process-local** (fix: `audit` event, §4).
6. **No reader yet**: no status/report/verify CLI; metrics are only definable, not
   computable by a user.
7. **Shared tables.** Docs and graph are not per owner, so per-owner exposure of doc
   content is attributed to the owner who recalled it, not the owner who ingested it.

## 7. Build order (MVP first)

1. **m1 fields**: `m`, `latency_ms`, `n_targets`, bounded `src`, exit `audit` event.
   Meta-only; no migration. Property tests: recall output identical on/off; `src` never
   exceeds bound; envelope round-trips.
2. **Pure metric functions** `metrics.compute(events, window) -> envelope` with property
   tests (e.g. RET-1 in [0,1]; n/a when inputs absent; adding unrelated owners never
   changes another owner's metrics).
3. **CLI**: `decisions status | verify | report`.
4. **Soak run** (on vs off), then default on (`OC-PROD-3`).
5. **Harness probes**: ERA-3 and PRV-2 alongside LongMemEval/BEAM.
6. **Opt-in research share** (separate release, consent + PRIVACY.md first).
