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
| `tenant_id` | which deployment/organization (§11) | `local` in v1.9 |
| `subject_id` | authenticated user or service that acted (§11) | NULL in v1.9 (no auth) |
| `owner` | whose memory | `agent_identity` |
| `scope_kind`, `scope_id` | sharing scope: `personal`, `workspace`, `organization`, `shared_library` | `personal`, owner |
| `chain_partition_id` | SHA-256 of (tenant, scope kind, scope); one chain each | appender |
| `event_id` | UUID, unique across installs (export, merge, dedupe) | `emit()` |
| `seq` | per-partition order, 1, 2, 3… | appender |
| `principal` | who acted (harness/agent label) | `initialize(principal=)`, default `hermes` |
| `action` | `retain_admit`, `retain_drop`, `recall_expose`, `recall_withhold`, `delete`, `correct`, `audit` | hook |
| `target_ref` | local pointer (row id, `memory_entry:<name>`), never content | hook |
| `policy_id` | rule that made the call | `allow_all/1` today |
| `payload_hash` | reserved: keyed hash of content (not in v1) | always NULL |
| `meta` | flat facts, keys in §2 | hook |
| `created_at`, `prev_hash`, `entry_hash` | time + SHA-256 chain | appender |
| `key_version` | which pseudonym key produced `owner`/`subject_id`/`scope_id`; NULL = stored raw | 1 |
| `anchor_epoch` | which external anchoring round covers this row | NULL in v1.9 |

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
| `m` | int, schema version | all | captured (m1): stamped on every row, control rows too |
| `latency_ms` | float, hook-to-result wall time | recall_expose (prefetch, memory_get, memory_search) | captured (m1) |
| `src` | list of ≤ 32 source refs, exactly the ids `memory_get` resolves: a bare conversation id (`123`), `mem:<id>` (memory entry), `doc:<id>` (doc chunk); row ids, never content | recall_expose (prefetch: seed spans chosen for the prompt; memory_get: bodies found and rendered; memory_search: hits returned) | captured (m1) |
| `n_targets` | int, items affected | delete (rows removed); correct (matched rows updated; 0 for an insert) | captured (m1) |

`src` holds local row ids, not content. It is the provenance link and the input to the
erasure probe. It never leaves the machine (§5).

## 2. Flow in

```
hook (provider, after result is built)
  └─ sink.emit()        non-blocking put, ~µs; drops if full (counted)
      └─ bounded queue  1,024 events
          └─ writer     every 0.5 s, batches of ≤ 200, own DB connection,
                        one transaction per chain partition under an advisory lock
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

**Erasure scope (ISO-F3, `HERMES_MEMORY_SPEC.md` §11).** A delete that removes turns,
memory entries and claims is not full system erasure: `delete_spans` leaves the deleted
turns' contribution in the legacy manifold (`semantic_edge` magnitude,
`last_active_turn`, `provenance_turns`), so shared edge weight still reflects them.
Until that residue is removed, every ERA metric:

- names the stores it covers in `coverage` (today: `conversations`, `memory_entries`,
  `claims`), and lists `legacy_manifold` under `excluded`;
- reports `status: "degraded"` with `reason: "ISO-F3 legacy manifold not erased"` when the
  window contains any delete, never `ok`;
- is never summarized as "erased" or "complete erasure" in any report, README or paper.

Reports keep three claims apart and never merge them: **deletion executed** (a `delete`
event exists), **covered-store erasure verified** (ERA-3 passes on the stores in
`coverage`), and **whole-system erasure** (not established while anything is in
`excluded`).

The ERA-3 probe must test the legacy manifold too (path scores before and after a
delete), so the residue shows up as a measured failure, not an omission.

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
| INT-4 | hook coverage | per day: rows inserted in `conversations` / `memory_entries` vs `retain_admit(new=true)`, deletes vs `delete` | ratio, target 1 | **new** |

INT-2 and INT-3 qualify every other metric: a report with completeness < 0.99 is marked
`degraded`.

## 4. Health counters (process-local)

From `decision_log_status()`: `enabled`, `tripped`, `trip_reason`, `principal`, `meta_dropped`,
`discarded_on_trip` (queued events thrown away when the breaker trips, so
`enqueued = written + lost_on_error + discarded_on_trip + queued` always holds),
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
`degraded` (integrity below bar, or known incomplete coverage such as ISO-F3; a
`degraded` metric carries `reason`, `coverage` and `excluded`).

## 6. Gaps to close before the metrics are trustworthy

1. **Provenance ids (`src`).** Done (m1): prefetch, memory_get and memory_search. Without them PRV-1/2, REC-5 and the log form of ERA-3 were
   n/a. Needs a bounded list in `clean_meta` and the recall paths to pass returned ids.
   Recall output must stay byte-identical (existing on/off/broken test covers it).
2. **Erasure paths.** Inferred from a code search, not a full audit: deletions also
   happen in `store.delete_spans` (claims/conversation spans; no product entry point
   found), `purge_verify_turns` (verify cleanup), and doc re-ingest (doc tables are
   shared, not per owner). None are hooked. ERA-2 needs that audit; ERA-3 needs the
   probe either way.
3. **Recall latency** (`latency_ms`) is recorded on prefetch, memory_get and memory_search (m1).
4. **Schema version** (`meta.m`) is recorded on every row (m1).
5. **Counters are process-local** (fix: `audit` event, §4).
6. **No reader yet**: no status/report/verify CLI; metrics are only definable, not
   computable by a user.
7. **Shared tables.** Docs and graph are not per owner, so per-owner exposure of doc
   content is attributed to the owner who recalled it, not the owner who ingested it.

## 7. Build order (MVP first)

0. **Capture hygiene** (§8): meta allowlist and owner pseudonym. Done (V29).
1. **m1 fields**: `m`, `latency_ms`, `n_targets`, bounded `src`, exit `audit` event. Done on all recall tools and on delete and correct; the exit `audit` shape landed with durable gap state (#247). Gap-ack landed: one explicit `ack` audit row (`ack_through` = highest gap row id it covers); later gap rows still count, and a running sink clears its own persisted gaps. Not a workflow. Open: `src` entry form is `entry:<row id>`, the spec says `entry:<name>` (needs sign-off). Correct rule: one exact match or one match is rewritten; two or more matches with no exact one are rejected (nothing written, the decision records `replace: rejected` and `matched`). Nothing is ever deleted to resolve a correct.
   Meta-only; no migration. Property tests: recall output identical on/off; `src` never
   exceeds bound; envelope round-trips.
2. **Pure metric functions** `metrics.compute(events, window) -> envelope` with property
   tests (e.g. RET-1 in [0,1]; n/a when inputs absent; adding unrelated owners never
   changes another owner's metrics).
3. **CLI**: `decisions status | verify | report`.
4. **Soak run** (on vs off), then default on (`OC-PROD-3`). Before the soak: V30 (partial index on audit rows) is in place; the boot checks drop from ~1 s per start to ~0.2 ms on 2M rows (measured; index used for all three queries). Emit p95 measured at ~0.008 ms over 50k emits with no concurrent writer, under the 1 ms breaker. Re-measure both during the soak on the production host, with the writer running.
5. **Harness probes**: ERA-3 and PRV-2 alongside LongMemEval/BEAM.
6. **Opt-in research share** (separate release, consent + PRIVACY.md first).

## 8. Minimize at capture, anonymize at outflow

The local log is an audit record: it must still join to the memory tables (reconcile
counts, prove a delete, build an evidence pack). So capture keeps **pointers** and
drops **meaning**; outflow drops the pointers.

At capture (the local `decision_log` row):

| Field | Rule | Status |
|---|---|---|
| content, queries, memory text | never recorded | done (PR 212) |
| `meta` | **allowlist**: only the keys in §1.1, and string values only from fixed enums (`reason`, `role`, `tool`, `outcome`, `memory_action`, `type`). Anything else is dropped at `clean_meta`, not stored, and counted in `meta_dropped`. | done (`META_SCHEMA`; property and state-machine tests) |
| `owner` | **pseudonymized**: `"p1:" + HMAC-SHA256(install key, [tenant, salt, owner])`, with a random per-(tenant, owner) salt in V29 `decision_log_owner_salt`, whose rows are keyed by `HMAC(install key, [tenant, owner])`, so that table holds no raw owner either; `key_version` records which key (1 today). The same pseudonym goes in `scope_id` for personal scopes and, later, in `subject_id`. Lookups and reconciliation hash the owner the same way, so joins still work. Deleting an owner's salt makes that owner's log rows unlinkable (crypto-shredding), which answers an erasure request without breaking the chain. | done in the provider (`Pseudonymizer`, `forget_owner`). The install key is `HERMES_LIBRARIAN_DECISION_KEY` or `<Hermes home>/hermes-librarian/decision_log.key` (0600, created on first use), outside the database: owners are low-entropy (`default`, profile names, chat keys), so a key stored next to the rows would let anyone with the dump re-identify them. Privacy fails closed: no key, no log. Losing the key (uninstall removes that folder) unlinks earlier rows and starts new chains. |
| `target_ref` | local row ids and fixed store names only (`memory_entry:memory` / `:user`), never names or text | done |
| `created_at` | full precision locally (needed for lag and ordering checks) | done |
| `principal` | harness label, not a person | done |

Must land before the log is on by default. Rows written earlier by someone who opted in
by hand keep raw owners with `key_version` NULL (§11 rule 4: never rewritten).

At outflow (everything in §5 except the evidence pack, which the owner hands over
knowingly): no `owner`, `target_ref`, `src`, `seq` or hashes; times coarsened to UTC
days; cells with n < 20 suppressed; no stable install id (a fresh random id per shared
report, plus a deletion token the user keeps).

## 9. Risk register

"Visible in telemetry" says whether the system can see the risk happen.

| Id | Risk | Visible in telemetry | Mitigation | Status |
|---|---|---|---|---|
| R1 | Text leaks into `meta` through a new hook | partly: `meta_dropped` | meta allowlist at capture (§8); property test: random hook input never yields a non-enum string | done |
| R2 | Owner identifies a person or chat | no | owner pseudonym (§8); state-machine test: no raw owner in any stored row or snapshot | done |
| R3 | Exported counts or timings re-identify a user | no | §8 outflow rules; review before research share ships | designed |
| R4 | Drop bias: metrics computed on a lossy log look better or worse than reality | yes: INT-2, INT-3 | completeness shown next to every report; `degraded` below 0.99 | designed |
| R5 | Disk growth (append-only, no retention) | yes: `log_bytes` | breaker at 1 GB today; later: retention by checkpoint (write an `audit` row with the chain head, then drop the older prefix through an admin function the trigger allows) | gap |
| R6 | Logging slows recall | yes: `emit_p95_ms`, soak on/off | breaker at 1 ms p95; soak run before default on | stub done, soak open |
| R7 | A path decides but has no hook (silent gaps) | partly: new INT-4 | INT-4 reconciliation: per day, rows inserted in `conversations` / `memory_entries` vs `retain_admit(new=true)`; deletes found in code (§6.2) get hooks | gap |
| R8 | Metric meaning drifts between versions | yes: `meta.m`, envelope `schema` | version both; a definition change bumps `stewardship/N`; contract test pins §3 ids | designed |
| R9 | Consent and legal (GDPR erasure vs append-only log) | no | PRIVACY.md; unticked opt-in; erasure via salt deletion (§8); legal read before research share | gap |
| R10 | Log edited or truncated | yes: INT-1 | hash chain, `UNIQUE(owner, seq)`, triggers; `DROP TABLE` still possible, so external anchoring of chain heads later | stub done |
| R11 | Clock jumps reorder events | partly | order by `seq`, never by `created_at`; lag uses a monotonic clock | done |
| R12 | Self-reported metrics flatter a provider | n/a | cross-provider claims use `probe` metrics only (§0 rule 4) | designed |
| R13 | Health exporter exposes data on the network | n/a | §10: off by default, loopback only, counters only | designed |
| R14 | Crash check reads a pid from another host as dead, or reuses a pid, and records a false unclean exit | yes: `history has N recorded gap(s)` | one host per database is assumed (decision_log docstring). Breaks with two hosts: boot markers then need a stable `install_id`/`host_id` | assumed, documented |
| R15 | An ack covers a gap row another process committed under a lower id after the ack read it, so it is acked unseen | no | operator action only; the ack is explicit and never automatic | accepted |

## 10. Optional health export (OpenTelemetry / Prometheus)

Off-the-shelf telemetry tools fit the **health counters** (§4), not the decision log.
They aggregate and drop by design and are not tamper-evident, so they can't be the
audit record. They are good at "is the pipe healthy right now" dashboards.

- **What:** the §4 counters and breaker state as gauges/counters, prefixed
  `hermes_librarian_decision_log_*`. No owner, no target, no per-event data, no labels
  beyond `principal` and `policy_id` (bounded cardinality).
- **How:** a Prometheus text endpoint via `prometheus_client`, as an optional extra
  (`hermes-librarian[metrics]`). Prometheus scrapes it directly, and the OpenTelemetry
  Collector's Prometheus receiver can scrape the same endpoint, so one exporter serves
  both ecosystems without the OTel SDK as a dependency.
- **Safety:** off by default (`HERMES_LIBRARIAN_METRICS_PORT` unset = no server); binds
  127.0.0.1 only; read-only; if the extra isn't installed, it logs one warning and does
  nothing. It never pushes anywhere.
- **Not in PR 212.** Follow-up release, after 212 merges, with its own tests (endpoint
  never lists owner values; server absent when unset; recall unaffected when the port is
  taken).

The research share (§5) is a separate path and does not use these tools: general
analytics SDKs collect device and user identifiers by default, which §8 forbids.

## 11. Scope envelope (reserved in V28, before 1.9 is tagged)

Tenant, subject, owner and sharing scope are four different dimensions. The log keeps
them in four places so that a future tenant model is a change of *values*, not of the
stored format, and so `owner` never quietly turns into a tenant id.

| Column | v1.9 value | Later |
|---|---|---|
| `tenant_id` | `local` (NOT NULL, default) | deployment/organization id, set by an authenticated layer above the provider |
| `subject_id` | NULL | authenticated user or service that caused the decision (pseudonymized) |
| `owner` | memory owner (`agent_identity`) | unchanged; pseudonymized per §8 |
| `scope_kind` | `personal` | `workspace`, `organization`, `shared_library` (e.g. tenant-shared documents) |
| `scope_id` | = owner | workspace/organization/library id |
| `chain_partition_id` | SHA-256 of `["dl-partition/1", tenant_id, scope_kind, scope_id]` | same rule |
| `event_id` | UUID v4 | same |
| `key_version` | 1 from the provider (keyed pseudonym); NULL = raw ids | rotation bumps it |
| `anchor_epoch` | NULL | external anchoring round (chain heads published per tenant) |

Rules:

1. **One chain per partition** = (tenant, scope kind, scope). The advisory lock and
   `UNIQUE (chain_partition_id, seq)` are per partition, so tenants and scopes never
   serialize on one global chain, and each can be exported, verified, anchored or
   crypto-shredded on its own.
2. **Every envelope column is hashed**, NULLs included (canonical format `dl/1`), so
   filling a column later is visible tampering, not a silent format change.
3. **`verify_chain` checks one partition** and refuses rows whose partition id does not
   match their tenant/scope.
4. **`key_version` is forward-only.** When pseudonymization ships, *new* events carry
   `key_version` ≥ 1 from that point on. Rows already written keep `key_version` NULL
   and their raw ids forever: they are never updated, backfilled or re-hashed. The table
   refuses UPDATE/DELETE/TRUNCATE by trigger, and because `key_version` (NULL included)
   is inside `entry_hash`, an in-place edit that got past the trigger would fail
   `verify_chain` (tested: `test_backfilling_key_version_in_place_fails_verification`,
   `test_key_version_cannot_be_updated_in_place`). A chain may therefore hold a raw prefix
   followed by keyed rows; readers use each row's own `key_version`, and raw rows are
   never presented as anonymized.

   **Remediation of raw history.** If raw historical identifiers ever need fixing, it is
   done in one of two ways, never by changing the original rows:
   - a **replacement chain**: a new partition holding re-keyed copies, whose first row is
     an `audit` event recording the original partition id, its head `entry_hash` and the
     covered `seq` range, so the link is itself hashed and verifiable; or
   - a **retention operation**: retention by checkpoint (§9 R5), which records the chain
     head in an `audit` row and then drops the older prefix as a whole.
   Either way the original chain stays verifiable up to the point it was retired.
5. **No tenant logic in v1.9.** Nothing reads `tenant_id` or `subject_id`; there is no
   authentication, RLS or principal-to-scope binding. The spec §10 non-goal stands. The
   envelope only stops the log from needing a rewrite when that work starts.
6. **Before any of it is used**, the scope model and an adversarial leakage suite come
   first (isolation matrix, `HERMES_MEMORY_SPEC.md` §11), not `tenant_id` on every table.

Isolation matrix: see `HERMES_MEMORY_SPEC.md` §11 "Isolation Matrix and Trust Boundary" (the single copy).
