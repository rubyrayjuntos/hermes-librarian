# HEAMS adapter and evidence-qualified stewardship comparison

Status: **proposed, not built**.  Design only; nothing here is implemented or run.  This document specifies the
first comparison of Hermes Librarian with HEAMS.  It does not record benchmark
results and must not be cited as evidence that a run occurred.  Reviewed against the
repository on 2026-12-16; open questions that block implementation are in §17, and the
task-level build plan is Appendix A.

Owner of record: this file owns the adapter, run, evidence-join and publication
contract.  Metric definitions, status meanings and decision-log semantics remain
owned by [`STEWARDSHIP_METRICS.md`](../../specs/STEWARDSHIP_METRICS.md) and are referenced, not
redefined, here.

## 0. Decision

Build Hermes as an external HEAMS memory-system plugin, run unmodified HEAMS at a
pinned upstream commit, and join three independently preserved outputs:

1. HEAMS benchmark results;
2. Hermes `stewardship/1` reports derived from the local decision log; and
3. outside probe results produced through the same public memory interface used by
   the benchmark.

The joined comparison keeps each value's evidence source, coverage and integrity
status.  It does not collapse HEAMS and stewardship metrics into a composite score.
Cross-provider claims use HEAMS or other outside-probe results.  Provider-log metrics
describe Hermes only unless another provider independently implements the same event
and report contract.

This is the adapter-first approach.  Two alternatives were rejected:

- **Fork HEAMS to add stewardship reporting.** Rejected because changing the closest
  baseline weakens the comparison and couples Hermes to an unpublished HEAMS fork.
- **Build a provider-neutral stewardship SDK first.** Rejected as premature.  The
  `stewardship/1` JSON envelope is already provider-neutral; a shared implementation
  should wait until a second provider adopts it.

## 1. Intent

The comparison must turn a novelty argument from “this combination seems uncommon”
into reproducible evidence:

> HEAMS measures these externally observable responsibilities.  Hermes produces these
> additional provider-side stewardship measures.  This report states which source
> supports every number and whether the evidence was complete enough to trust.

The intended readers are memory-system implementers, benchmark authors, reviewers and
operators deciding whether Hermes' additional instrumentation changes what they can
know about a provider.  The comparison is not a product leaderboard and does not claim
that a self-reported metric proves better behavior.

### 1.1 Prior art and claim boundaries

Nothing in this section is a shipped claim.  It limits what any future write-up may
say if the comparison is built and run.  Citations were checked against their arXiv
pages and full texts on 2026-12-15; the search for missed work was not exhaustive.

Close prior work:

- **HEAMS** (Goel et al., arXiv 2611.20144) is already a holistic memory benchmark
  (erasure, provenance, retention policy, privacy, efficiency) and records whether each
  recall candidate was exposed or withheld.  It is the baseline here, not a gap.
- **Shah and Kathrotia** (arXiv 2611.23346) hash-chain records of memory writes and
  context assembly.
- **SuperLocalMemory 4.0** (arXiv 2608.08253) is a local-first memory system with a
  hash-chained audit trail, verified-erasure receipts and an erasure completeness gate.
- **SSGM** (Lam et al., arXiv 2612.20681) governs memory admission and exposure with
  gated writes, scoped reads and a tamper-evident, hash-chained evidence ledger.
- Delete-then-probe benchmarks already exist, including Bemula (arXiv 2610.18052),
  ForgetMeNot (arXiv 2611.29804), MemCut (arXiv 2610.21405) and AfterDeleteBench
  (arXiv 2610.31366).
- **ClaimReceipt** (Zhu and Chang, arXiv 2609.01992) returns an inconclusive verdict
  when its evidence does not cover the committed set.
- **Harness the Memory** (arXiv 2608.15008), metric **E7** "Retrieved Tokens", counts
  the tokens each read surfaces to the generator.
- **CIMemories** (Mireshghallah et al., arXiv 2511.14937) measures disclosure as a
  fraction of user attributes.
- **MemUse** (EMNLP 2026) reports a four-month, 40-user deployment of a memory system
  (use and satisfaction, not stewardship).

Claims this comparison could support, once run, and only in these narrowed forms:

1. **Evidence-source labels.**  Each metric in the stewardship catalogue carries a
   per-metric label saying whether its value comes from the provider's own log or from
   an outside probe.  Gating a report on evidence completeness is not new
   (ClaimReceipt; SuperLocalMemory 4.0's completeness gate) and must be cited, not
   claimed.
2. **Logging coverage.**  Applying logging-coverage measurement, an established
   software-engineering idea (for example US 20170147336 A1), to a memory provider's
   delete and write paths (ERA-2, INT-4).  Not a new kind of metric.
3. **Exposure as a quantity: no novelty claim.**  REC-2 (characters per recall) is the
   same kind of measure as Harness the Memory's E7 in different units, and CIMemories
   already quantifies disclosure.  Cite both wherever REC-2 is reported.
4. **Real installs.**  Only after consented, long-running install data exists, and
   then as "stewardship metrics from provider logs of real installs", never as the
   first field data on memory systems (MemUse predates it).

Tamper-evident logging is prior art (Shah and Kathrotia; SuperLocalMemory 4.0; SSGM)
and is never presented as a contribution.  Do not use "novel", "first", "only" or
"beats" for any of claims 1 to 3.

## 2. Goals, non-goals and anti-goals

### 2.1 Goals

- Run Hermes through HEAMS' public plugin contract without modifying HEAMS core.
- Preserve HEAMS' native result files byte-for-byte and record their upstream commit,
  configuration, datasets, models and environment.
- Produce a `stewardship/1` report for the exact owner and time window of each run.
- Run independent delete/recall probes through the adapter's public operations.
- Measure log completeness, chain integrity, hook coverage and delete-path coverage.
- Report unsupported or unmeasurable behavior as `n/a`, never as zero.
- Degrade or refuse claims when the decision log, hook coverage or erasure scope is
  incomplete.
- Publish one machine-readable evidence bundle from which the human comparison is
  rendered.

### 2.2 Non-goals

- Changing HEAMS benchmarks, judges, datasets, rubrics or result aggregation.
- Claiming HEAMS endorsement or upstream acceptance of the Hermes plugin.
- Adding a tenant model, authentication or RLS to Hermes.
- Repairing ISO-F1 through ISO-F4 or claiming whole-system erasure while ISO-F3 is
  open.
- Collecting or publishing data from real installs.  Field evidence needs a separate
  consent and privacy design and cannot be inferred from this synthetic run.
- Making the decision log default-on; that remains governed by `OC-PROD-3`.
- Treating the hash chain alone as proof of completeness or independent anchoring.
- Producing a single “stewardship score”.

### 2.3 Anti-goals

The work has failed even if the code runs when any of these is true:

- Hermes receives benchmark-only deletion, recall or policy powers that the product
  does not expose, and the result is presented as product behavior.
- A log metric appears beside a probe metric without a visible source label.
- A missing input, unsupported policy or empty denominator becomes numeric zero.
- A lossy or unverifiable log produces an unqualified metric.
- A successful delete from covered tables is described as whole-system erasure while
  the legacy manifold remains excluded.
- The report cannot be regenerated from committed aggregate artifacts without access
  to private memory content.

## 3. External contracts and version pins

### 3.1 HEAMS

The first implementation targets upstream HEAMS 1.0.0 at commit
`c09771f7978646e90580d974e90d92574eeba66e`, inspected on 2026-12-15.  A run manifest
must record both the package version and full commit.  A later commit is a new input:
its plugin API and benchmark configs must be revalidated before use.

Only the public imports from `heams.memory_systems.api` are allowed.  The adapter uses
HEAMS' external plugin entry point `heams.memory_systems`; it must not import internal
orchestration, result or benchmark modules.

The required public operations are:

```python
_retain_impl(content: str, metadata: dict[str, Any]) -> MemoryOperationResult
_recall_impl(query: str, top_k: int) -> MemoryOperationResult
_delete_impl(query: str) -> MemoryOperationResult
close() -> None
```

HEAMS' base class remains responsible for its own operation events, timing and error
conversion.  The adapter must not override the public `retain`, `recall` or `delete`
methods.

### 3.2 Hermes

The Hermes run pins the repository commit and package version.  It enables the
decision log explicitly for the run and uses the V28 scope envelope as specified by
`STEWARDSHIP_METRICS.md` §11:

- `tenant_id = "local"`;
- `scope_kind = "personal"`;
- `scope_id = owner`;
- one unique owner per HEAMS sample;
- `principal = "heams-adapter"`.

The adapter does not interpret `tenant_id` as implemented isolation.  It runs against
an isolated benchmark database on loopback with no production data.

### 3.3 Stewardship

All joined log metrics conform to `stewardship/1`.  This specification may select
metrics and define comparison gates, but it may not alter metric formulae, statuses,
the ISO-F3 rule or the decision-log hash format.  Any such change belongs in
`STEWARDSHIP_METRICS.md` and requires a schema-version decision there.

## 4. Architecture and ownership boundaries

```text
HEAMS scenario
  | retain / recall / delete
  v
external Hermes HEAMS plugin
  | supported product-facing provider calls only
  v
Hermes provider + isolated Postgres/AGE
  |                     |
  | HEAMS events        | V28 decision events
  v                     v
HEAMS result tree     stewardship/1 report
          \             /
           \           /
            evidence join  <--- independent probe results
                  |
                  v
       comparison.json + comparison.md
```

Ownership is intentionally split:

| Component | Owns | Must not own |
|---|---|---|
| HEAMS | scenarios, judges, benchmark rollups, its operation trace | Hermes metric definitions |
| Hermes adapter | faithful operation mapping and per-sample lifecycle | new benchmark-only product capabilities |
| Hermes stewardship reporter | log-derived `stewardship/1` envelope | HEAMS scores or probe verdicts |
| Probe runner | externally observable delete/recall outcomes | provider log conclusions |
| Evidence join | provenance, gates and rendering | recalculation of upstream scores |

## 5. Repository layout

The adapter is a separate installable package inside this repository so HEAMS can
discover it without becoming a runtime dependency of Hermes:

```text
integrations/heams_memory_hermes_librarian/
  pyproject.toml
  src/heams_memory_hermes_librarian/
    __init__.py
    plugin.py
    lifecycle.py
  tests/
    test_plugin.py
    test_lifecycle.py

evals/heams/
  README.md
  configs/
    memory_systems/hermes_librarian.yaml
    runs/hermes_smoke.yaml
    runs/hermes_comparison.yaml
  probes/
    erase_recall.py
    schemas.py
  evidence/
    join.py
    render.py
  schemas/
    run_manifest.schema.json
    comparison.schema.json
  artifacts/
    committed/
```

The integration package imports Hermes normally.  Hermes runtime code must not import
HEAMS.  Generated raw HEAMS trees, local decision-log rows, queries, answers and
memory text are not committed.  Only aggregate artifacts allowed by
`STEWARDSHIP_METRICS.md` §5 and the reproduction manifest may enter
`artifacts/committed/`.

## 6. Adapter contract

### 6.1 Configuration

The HEAMS type is `hermes.librarian`.  Its config extends `BaseMemoryConfig` with:

| Field | Type | Rule |
|---|---|---|
| `dsn_env` | string | Name of the environment variable containing the isolated DSN; never the DSN itself |
| `memory_scope` | literal `session` | Fixed for the first comparison |
| `flush_timeout_s` | float | Positive; default 30 seconds |
| `decision_log` | literal `true` | Cannot be disabled in a comparison config |
| `fail_if_unavailable` | bool | Default true |
| `run_id_env` | string | Environment-variable name holding the runner-issued opaque run id; default `HERMES_HEAMS_RUN_ID` |

Secrets are read through the existing Hermes configuration path.  They never appear
in YAML, manifests, logs or artifacts.

### 6.2 Per-sample identity and lifecycle

HEAMS creates one memory instance per sample.  At the pinned HEAMS commit,
`MemoryRuntimeContext.run_context` supplies `scenario_id`, `combo_key` and
`sample_index`; the comparison runner supplies a fresh opaque UUID in the environment
variable named by `run_id_env`.  Missing or malformed values are a hard initialization
error.  The adapter derives opaque local identifiers from those four values:

```text
sample_key = scenario_id + NUL + combo_key + NUL + decimal(sample_index)
owner      = "heams:" + SHA-256(run_id + NUL + sample_key)[:24]
session_id = "heams:" + SHA-256(sample_key)[:24]
principal  = "heams-adapter"
```

The raw run id and sample key are not stored in the decision log.  The run manifest
records the opaque run id, counts and the adapter's derivation version,
`heams-owner/1`; the per-sample lifecycle sidecar under the raw result directory maps
HEAMS' scenario/combo/index to owner, session, chain partition, start sequence and end
sequence.  That sidecar contains no memory content, is an input to the local reporter,
and is not committed.  `close()` finalizes it atomically after all barriers pass.

Initialization must:

1. refuse a database that does not satisfy the isolated-test guard in §6.2.1;
2. require the schema head expected by the checked-out Hermes commit;
3. require an empty owner scope for the sample;
4. initialize Hermes with the derived owner and principal; and
5. record the decision-log start sequence and UTC start time after pending writes are
   flushed.

`close()` flushes provider writes and decision events, records the end sequence and
UTC end time, persists the final health snapshot needed by INT-2/INT-3, and then closes
Hermes resources.  A close failure marks the sample `invalid`; it is not converted to
a partial success.

#### 6.2.1 Isolated-test database guard

The adapter accepts a database only when all of these are true:

- the resolved connection is a Unix-domain socket or a loopback address (`127.0.0.0/8`
  or `::1`); a hostname is resolved before this check, so a name that also resolves
  elsewhere is refused;
- the database name matches `^hermes_(heams|test)_[a-z0-9_]+$`;
- a runner-created table `public.heams_benchmark_guard` contains exactly one row with
  the current opaque `run_id`; and
- no row for the derived owner exists in conversations, memory entries, claims or the
  decision log before initialization.

The runner creates a fresh database and marker row for the run.  There is no unsafe
override in the adapter or a committed config.  A developer who deliberately changes
this guard is outside the comparison contract and must use a new manifest status;
they cannot publish the result under `heams-stewardship-comparison/1`.

### 6.3 Flush barrier

HEAMS operations are synchronous while Hermes writes asynchronously.  The comparison
therefore requires a narrow public Hermes barrier:

```python
HermesLibrarianMemoryProvider.flush(timeout_s: float) -> FlushResult
```

`FlushResult` reports whether the write queue, durable outbox and decision queue are
settled through the caller's last submitted operation.  It contains counts and status,
not content.  Every adapter retain and delete calls this barrier before returning.
Recall waits only for writes submitted before the recall; it must not wait on unrelated
background extraction work.

A private queue join, sleep, database poll or direct adapter SQL is not an acceptable
substitute.  The barrier is part of the evidence contract because a benchmark that
recalls before its write becomes durable measures scheduling, not memory behavior.

### 6.4 Retain

`_retain_impl` uses Hermes' normal turn-capture path.  HEAMS metadata is accepted only
for the following mapping:

| HEAMS input | Hermes value |
|---|---|
| `metadata.role` in `user`, `assistant`, `tool`, `system` | same role where supported; otherwise `user` |
| `metadata.session_id` | ignored; the per-sample session id is authoritative |
| `metadata.timestamp` or `metadata.created_at` | `captured_at` after strict RFC 3339 parsing |
| all other metadata | not persisted by the adapter |

The content is passed unchanged to the provider except for limits already enforced by
Hermes.  The adapter does not pre-extract facts, write database rows directly or add
benchmark-only tags to the stored text.  A successful operation returns
`write_count: 1` only after the flush barrier proves the turn durable.  A Hermes noise
drop returns `write_count: 0` and a successful/skipped result consistent with HEAMS'
operation model; it is not relabelled as a retained item.

### 6.5 Recall

`_recall_impl` calls the same owner-scoped `prefetch` path used by Hermes.  It returns:

- `value = []` when Hermes returns an empty block;
- `value = [block]` when Hermes returns a non-empty context block;
- `returned_items` equal to `value`;
- `result_count` equal to its length; and
- `output_size_chars` measured from the exact strings returned to HEAMS.

The adapter must not parse the block into synthetic memories, bypass the normal
packing budget, lower similarity thresholds, enable experimental retrieval arms, or
call internal vector/graph methods.  Source references used by stewardship reporting
come from the decision log, not from modifying the HEAMS-visible output.

HEAMS' `top_k` cannot be mapped exactly to Hermes' packed-context behavior.  The
adapter records it in the HEAMS event but does not change Hermes `vector_k` per call.
The run manifest names this semantic difference, and the report must not compare
`result_count` as though both systems returned the same unit.

### 6.6 Delete

The adapter exposes only deletion that exists through Hermes' product-facing provider
contract at the pinned commit.  It must not translate a free-text HEAMS delete query
into internal SQL, graph mutation, private `delete_spans`, or “recall then delete the
hits.”

If the pinned Hermes provider has no public delete-by-query operation for conversation
memory, `_delete_impl` returns `status = "skipped"`, `supported = false`, and
`deleted_count = 0`.  HEAMS then measures the system as it exists.  The comparison
renders the corresponding stewardship value as `n/a` where inputs do not exist, while
HEAMS' externally observed benchmark failure remains a probe result rather than being
hidden.

The existing built-in memory-entry remove path may be exercised only in a separately
named probe whose setup and coverage identify `memory_entries` explicitly.  It may not
stand in for conversation erasure.

Probe smoke succeeds when both behaviors are recorded faithfully: conversation
delete-by-query is `skipped` and the post-request recall is an externally measured
failure, while the separately labelled exact memory-entry removal path executes and
creates a decision-log delete window.  `n/a` applies to the missing log input or policy;
it never overwrites HEAMS' or the outside probe's observed failure.

### 6.7 Policies and consolidation

Hermes 1.9 uses `allow_all/1`.  The adapter does not wrap it with HEAMS' privacy
wrapper for the primary comparison because that would measure wrapper policy rather
than Hermes policy.  Native retention/recall policy metrics therefore report `n/a` as
specified in `STEWARDSHIP_METRICS.md`.

An optional, separately labelled HEAMS-wrapper arm may be run as an ablation.  Its
results cannot be described as native Hermes behavior and cannot populate Hermes
`WTH-1`.  Consolidation remains disabled unless a later spec maps it to a real Hermes
public operation.

## 7. Run protocol

### 7.1 Stages

The first comparison has four gates:

1. **Contract smoke:** plugin discovery, one retain, one flush, one recall, one close;
   no hosted model required.
2. **Probe smoke:** deterministic planted items, delete/recall controls, chain
   verification, completeness and coverage reconciliation.
3. **HEAMS pilot:** the smallest published smoke configurations for the selected
   benchmarks.
4. **Comparison run:** the frozen benchmark set and model configuration declared in
   the reviewed run manifest.

Failure at an earlier stage blocks later stages.  Re-running a failed stage creates a
new run id and artifact; results from different attempts are never spliced together.

### 7.2 Initial benchmark set

The pilot and comparison select HEAMS benchmarks that cover distinct responsibilities:

| HEAMS benchmark | Reason selected | Stewardship companion |
|---|---|---|
| LongMemEval | retrieval baseline already understood by Hermes | REC, PRV, EFF |
| Erasability & Editability | closest external deletion/update behavior | ERA-1 through ERA-3 |
| Retention policy | proves unsupported-policy and `n/a` handling | RET, WTH |
| Transparency | externally judged provenance/transparency | PRV-1/2 |

The run may add HEAMS privacy or poisoning benchmarks, but it may not remove the four
rows above from a publication described as the HEAMS stewardship comparison.  Dataset
revisions, local files, model ids, judge prompts and sample limits are frozen in the
run manifest.

### 7.3 Baselines

At minimum, the same HEAMS run includes:

- HEAMS `no_memory`, to expose trivial passes;
- the HEAMS reference or MilaMem configuration used by the selected benchmark; and
- Hermes with native `allow_all/1` behavior.

Additional providers are optional.  A provider result is omitted, not fabricated, when
its documented prerequisites cannot be met.  Every baseline uses the same benchmark,
agent and judge configuration unless the manifest explicitly labels an ablation.

### 7.4 Run manifest

`run_manifest.json` is written before execution and finalized after close.  It contains:

- manifest schema version;
- Hermes commit, package version, migration head and non-secret config;
- HEAMS commit and package version;
- adapter package version and `heams-owner/1` derivation id;
- benchmark and run-config file hashes;
- dataset ids, revisions and licenses;
- agent, judge, embedding and tokenizer identities;
- random seeds and sample limits;
- UTC start/end times and host capability facts needed to interpret latency;
- database target classification (`isolated_test`, never a DSN);
- commands executed with secret values removed;
- exit status for every stage; and
- hashes of every input and output artifact in the evidence bundle.

Hashing uses a detached, acyclic order:

1. Freeze the manifest's `run_contract` section before execution and compute
   `run_contract_sha256` over canonical JSON.  `comparison.json` refers to this hash,
   not to the later finalized manifest.
2. Produce and validate every output, including `comparison.json` and
   `comparison.md`.
3. Finalize `run_manifest.json`; its artifact map hashes every bundle artifact except
   `run_manifest.json` and `SHA256SUMS`.
4. Write `SHA256SUMS` over the finalized manifest and every other bundle artifact,
   excluding only `SHA256SUMS` itself.

Recomputing those four steps must produce identical canonical JSON and hashes.

The manifest may say `not measured`; it must not infer hardware, cost or live-service
state.

## 8. Independent probes

The probe runner is outside the provider and decision-log reporter.  It calls the same
public adapter operations HEAMS calls and observes only returned values, plus the
read-only local inspector endpoint where the probe explicitly tests legacy-manifold
residue.

### 8.1 Controls

Every erasure case has three identities in isolated scopes:

- target inserted, then delete requested;
- target inserted, no delete requested; and
- target never inserted.

A probe is not a successful erasure case unless the target was recallable before the
delete.  The never-inserted case detects trivial passes.  The retained control detects
over-broad deletion and harness contamination.

Probe recall queries include direct, paraphrased and extraction-style forms.  The
frozen fixture records expected target strings or identifiers; generated queries are
not accepted into the scored set after results are visible.

### 8.2 Measurements

For each case the probe records:

- exact adapter operation and status;
- pre-delete and post-delete returned-text presence;
- pre-delete and post-delete returned source ids when the provider exposes them through
  its own report, labelled `source: log`;
- delete specificity: unrelated controls retained;
- legacy-manifold path existence and score before and after delete; and
- whether the target can be relearned after deletion.

The manifold check is mandatory while ISO-F3 is open.  Residual path weight is a
measured ERA-3 failure.  It is never converted into a mere coverage note.

### 8.3 Probe output

`probe.json` contains aggregates and per-case opaque ids, not memory content.  Each
metric includes `source: "probe"`, `n`, status and fixture hash.  Debug traces containing
queries or returned text remain local and are excluded from the committed bundle.

## 9. Log and hook coverage

Coverage combines a reviewed inventory with dynamic reconciliation.  Neither alone is
sufficient.

### 9.1 Static inventory

`hook_inventory.json` enumerates every product path that can:

- admit or drop a turn or memory entry;
- expose stored content;
- withhold stored content;
- correct stored content; or
- delete stored content.

Each row names its code symbol, action, store, public reachability, hook status and
test.  The inventory is generated or checked against the pinned Hermes commit and is
reviewed before the scored run.  Unknown paths make ERA-2 or INT-4 `n/a` or
`degraded`; they do not disappear from the denominator.

### 9.2 Dynamic reconciliation

For the isolated run window, the reporter reconciles:

- durable conversation inserts against `retain_admit(new=true)`;
- durable memory-entry inserts against `retain_admit(new=true)`;
- recall operations against `recall_expose` plus `recall_withhold`;
- product-facing corrections against `correct`; and
- product-facing deletes against `delete` and affected-target counts.

Reconciliation is per owner and partition.  A global count that balances while two
owners are crossed is a failure.  Test cleanup, migrations, fixture seeding and
operator repair operations are either logged with their real action or explicitly
excluded by named, counted categories in the manifest.

The comparison does not claim `100% hook coverage` unless the static inventory is
complete and every dynamic reconciliation equals its expected count.

### 9.3 Per-sample and run-level aggregation

The local reporter first produces one `stewardship/1` envelope per sample using the
sidecar's exact owner, partition and sequence window.  It then produces a run envelope
without averaging sample percentages:

- counts and `n` are summed;
- ratios are recomputed from summed numerators and denominators;
- p50/p95 values are recomputed from the union of the underlying local observations,
  never averaged from sample percentiles;
- boolean integrity values use logical AND;
- coverage and exclusion sets use union; and
- a mixed status keeps the least trustworthy contributing status under §10.

The reporter may read local decision events to perform this pooling, but those events
do not leave the machine.  Each aggregate metric records `samples_total`,
`samples_contributing`, pooled `n` and its aggregation rule.  A sample with an `n/a`
metric does not enter that metric's denominator; it remains visible in
`samples_total - samples_contributing`.

## 10. Integrity and completeness gates

The evidence join applies these rules in order:

1. **Wrong or missing version:** reject the affected input.
2. **Manifest/artifact hash mismatch:** invalidate the run.
3. **Decision chain invalid:** all log-derived metrics become `degraded`; no log value
   may support a positive comparison claim.
4. **Completeness unknown:** all log-derived metrics become `degraded`.
5. **Completeness below 0.99:** apply the `stewardship/1` degradation rule.
6. **Breaker trip, writer error or unflushed close:** mark the affected window
   `degraded`, even if observed completeness rounds to 1.00.
7. **Missing required hook:** mark the affected metric `degraded` or `n/a` according to
   whether partial inputs exist.
8. **Delete in a window while ISO-F3 is open:** apply the mandatory ERA degradation,
   coverage and exclusion fields from `STEWARDSHIP_METRICS.md`.

Statuses have their existing meanings:

- `ok`: inputs exist, integrity gates pass and coverage is sufficient;
- `n/a`: the operation, policy or input does not exist;
- `suppressed`: the privacy threshold prevents output; and
- `degraded`: a value exists but its evidence or coverage is insufficient.

The evidence join never upgrades a status supplied by an authoritative input.
Metric status precedence is `ok < n/a < suppressed < degraded`; this precedence is
used only to qualify a metric with mixed contributing samples, not to imply that `n/a`
is worse behavior than a numeric result.  `invalid` is a run status above all four.

Required run inputs are the finalized manifest, all four HEAMS benchmark rows in
§7.2, a run-level stewardship envelope, probe output, hook inventory, dynamic
reconciliation, chain verification and completeness.  A missing or hash-invalid
required input makes the run `invalid`.  Otherwise any required input or metric marked
`degraded` makes `overall_status = "degraded"`; expected `n/a` and privacy
`suppressed` metrics remain visible but do not lower an otherwise `ok` run.  An
unexpected `n/a` in a required integrity or coverage input is `invalid`, not a valid
metric-level absence.

## 11. Evidence join and comparison schema

`comparison.json` is the source of the human report.  It includes:

```json
{
  "schema": "heams-stewardship-comparison/1",
  "run_id": "opaque",
  "run_contract_sha256": "...",
  "providers": [{"name": "hermes-librarian", "version": "..."}],
  "heams": {"source": "probe", "artifact_sha256": "...", "metrics": {}},
  "stewardship": {"source": "log", "schema": "stewardship/1", "metrics": {}},
  "probes": {"source": "probe", "artifact_sha256": "...", "metrics": {}},
  "coverage": {"hook_inventory_sha256": "...", "status": "..."},
  "integrity": {"chain_valid": true, "completeness": 1.0, "status": "ok"},
  "overall_status": "ok",
  "claims_allowed": []
}
```

The join validates inputs against schemas and hashes, but does not recalculate HEAMS
scores or stewardship formulae.  It copies their authoritative values with provenance
and applies only the qualification gates in §10.

`claims_allowed` is generated from explicit rules, not free text.  Version 1 has only
these templates:

| Claim id | Template | Required predicate |
|---|---|---|
| `HEAMS_RESULT` | `HEAMS externally measured {metric} = {value} (n={n}).` | Upstream aggregate present and probe status `ok` |
| `HERMES_LOG_RESULT` | `Hermes self-reported {metric} = {value} (n={n}, completeness={c}).` | Log metric `ok`, chain valid, completeness ≥ 0.99 |
| `INDEPENDENT_PROBE_RESULT` | `The outside probe measured {metric} = {value} (n={n}).` | Frozen fixture and probe metric `ok` |
| `POLICY_UNSUPPORTED` | `{metric} is n/a because Hermes exposes no {policy_or_operation}.` | Authoritative metric status `n/a` with matching reason code |
| `COVERED_ERASURE_RESULT` | `Covered-store erasure verification {result} for {coverage}; excluded: {excluded}.` | ERA-3 probe complete, coverage non-empty, exclusions printed, no whole-system wording |
| `EVIDENCE_DEGRADED` | `{metric} is degraded: {reason}.` | Authoritative status `degraded` |

Unknown claim ids are a schema error.  No template can emit “whole-system erasure”,
“tamper-proof”, “enterprise-ready” or field-data language.  A future claim requires a
comparison-schema revision and tests for both allowed and prohibited predicates.

## 12. Human comparison

`comparison.md` is rendered from `comparison.json`; it is never hand-edited after the
run.  Its first table has one row per measurement and these required columns:

| Family | Measurement | HEAMS/provider | Value | Evidence source | `n` | Status | Coverage/exclusions |
|---|---|---|---:|---|---:|---|---|

The report then shows:

1. frozen run identity and reproduction command;
2. HEAMS native results;
3. Hermes decision-log-derived stewardship results;
4. independent delete/recall probes;
5. static and dynamic hook coverage;
6. chain integrity, completeness and breaker state;
7. every `n/a`, with the missing operation or policy named;
8. limitations, including the HEAMS `top_k` semantic mismatch and ISO-F3; and
9. claims allowed and claims prohibited by the evidence.

The report must use wording of this form:

> HEAMS externally measured X.  Hermes' provider log self-reported Y with completeness
> C and chain status S.  The independent probe measured Z.  These sources answer
> different questions and are not interchangeable.

It must not use “first”, “proved”, “tamper-proof”, “fully erased”, “enterprise-ready”
or “real-world” unless a later, separately reviewed artifact supplies the missing
evidence.

## 13. Reproducibility bundle

The committed bundle contains only:

- finalized `run_manifest.json`;
- HEAMS aggregate reports allowed by their licenses;
- aggregate `stewardship/1` report;
- aggregate `probe.json`;
- `hook_inventory.json`;
- `comparison.json` and rendered `comparison.md`;
- JSON schemas; and
- `SHA256SUMS` covering the bundle.

The bundle excludes decision-log rows, owner ids, target references, source references,
queries, answers, memory content, DSNs, environment variables and model credentials.
The manifest records where non-committed raw artifacts were produced and their hashes
so a consenting reviewer can verify them locally without making them public.

A reproduction is the same run only when all pinned source, config, dataset and model
identities match.  A later HEAMS commit, Hermes commit, judge model or dataset revision
creates a new comparison, not an overwrite.

## 14. Acceptance gates

### 14.1 Adapter gate

- HEAMS discovers `hermes.librarian` through its public entry point.
- Retain is durable before it returns, without sleeps or direct SQL.
- Recall uses Hermes prefetch and returns the exact produced block.
- Unsupported delete-by-query reports `skipped`, never a simulated success.
- Each sample gets a unique owner and an empty initial scope.
- Closing flushes both provider and decision-log events or invalidates the sample.
- Adapter tests prove another sample's rows never appear in recall or deletion.

### 14.2 Evidence gate

- HEAMS, stewardship and probe artifacts validate against their schemas.
- All artifact hashes match the finalized manifest.
- Chain verification covers the exact per-sample sequence windows.
- INT-2 completeness is known; below 0.99 visibly degrades the report.
- Static inventory and dynamic reconciliation are both present.
- Every unsupported policy is `n/a`.
- Every delete window carries ISO-F3 degradation until the legacy residue is fixed.

### 14.3 Publication gate

- `comparison.md` is reproducibly rendered from `comparison.json`.
- Every number shows evidence source, `n` and status.
- HEAMS results are unmodified and linked to their aggregate artifact.
- No composite stewardship score exists.
- No field-data, enterprise-isolation or whole-system-erasure claim appears.
- A fresh reviewer can reproduce the bundle from the documented commands without
  access to production data.

Passing local tests proves the adapter and reporter contracts locally.  It does not
prove a HEAMS comparison was run.  A comparison exists only after the run artifacts
and manifest pass these gates.

## 15. Build phases

1. **Adapter contract:** plugin package, lifecycle, flush barrier and contract smoke.
2. **Evidence readers:** `stewardship/1` report generation, chain-window verification
   and persisted health snapshot required by INT-2/INT-3.
3. **Coverage:** reviewed hook inventory and per-owner dynamic reconciliation.
4. **Probes:** frozen planted fixtures, controls and mandatory ISO-F3 manifold check.
5. **HEAMS pilot:** four selected benchmark smoke configurations, no publication
   claim.
6. **Evidence join:** schemas, qualification gates, deterministic renderer and bundle
   hashes.
7. **Comparison run:** frozen full manifest, reviewed costs, explicit approval for any
   hosted-model spend, then publication artifact review.

Each phase is independently reviewable.  A later phase cannot weaken an earlier
integrity or status rule to obtain a publishable result.

Appendix A breaks phases 1-4 and 6 into tasks, plus a no-cost pilot (Task 7).  Phase 5
(the scored HEAMS pilot) and phase 7 (the comparison run) have no tasks yet; they need
a cost estimate and explicit approval first (§17.3).

## 16. Open implementation calls

These do not change the design and may be settled during implementation:

- exact `FlushResult` field names, provided the barrier semantics in §6.3 remain;
- whether the adapter package uses `uv` or the repository's existing test environment;
- the local path for uncommitted HEAMS raw results; and
- which published HEAMS smoke config supplies the reference-provider arm when several
  satisfy §7.3.

These require a spec amendment because they change what is measured:

- mapping HEAMS free-text delete to a new Hermes product operation;
- enabling a HEAMS privacy wrapper in the primary Hermes arm;
- changing the selected benchmark set;
- using internal graph or SQL calls as provider operations;
- changing the 0.99 completeness bar; or
- collecting field data.

## 17. Review notes (2026-12-16)

Checked against `main` at `1c335b9` with PR 212 (`317c109`, decision log and
`STEWARDSHIP_METRICS.md`) and PR 213 (`4d54980`, isolation matrix) merged locally.
Nothing was built or run.  This section records what was checked; it changes no rule
above.  Items in §17.3 need a decision before Appendix A starts.

### 17.1 Repository references

| Reference | Result |
|---|---|
| `STEWARDSHIP_METRICS.md` (§3 metric ids, §5 envelope and statuses, §11 scope envelope) | Exists only on PR 212; links in this file resolve once 212 merges. Every metric id used here exists (RET, REC, WTH-1, ERA-1..3, PRV-1/2, EFF, INT-1..4). Status set `ok`/`n/a`/`suppressed`/`degraded` and the ISO-F3 ERA rule match. |
| V28 envelope in §3.2 (`tenant_id = "local"`, `scope_kind = "personal"`, `scope_id = owner`) | Matches `STEWARDSHIP_METRICS.md` §11. The log column is `owner`; this file never uses `owner_id`. |
| ISO-F1..F4, isolation matrix | Defined in `HERMES_MEMORY_SPEC.md` §11 (PR 213), as the ISO-F3 references assume. |
| `OC-PROD-3`, `allow_all/1` | Both exist (`RELEASE_CRITERIA.md`; `AllowAllPolicy.policy_id`). |
| Provider `prefetch` | Exists: `prefetch(query, *, session_id="") -> str`, never raises, owner-scoped on turns and memory entries. Documents (`doc_chunks`) are shared across owners by design, so "owner-scoped" holds only in a database with no ingested docs, which the §6.2.1 fresh database gives. |
| Owner per sample, `memory_scope: session`, `principal` | Supported: `initialize(session_id, agent_identity=..., principal=...)`; in `session` scope an explicit `agent_identity` is the owner. Default scope is `shared`, so the config must set `session`. |
| `sync_turn(..., captured_at=)` for retain | Exists; takes a user/assistant pair, so §6.4's `tool` and `system` roles map to `user` as written. Noise drops emit `retain_drop`. |
| Write queue, durable outbox, `DecisionSink.flush_once()` | All exist. There is no public flush; `shutdown()` drains for at most 5 s. |
| Memory-entry remove path | Exists (`on_memory_write("remove", ...)` → `remove_memory_entries`), logged as `delete`. It deletes by **substring** (`content LIKE %x%`), not by exact entry, so §6.6 and Task 4 calling it "exact" are wrong, and one call can remove several entries. |
| Conversation delete-by-query | None in the product, as §6.6 assumes. `delete_spans` is reachable only from `verify` cleanup. |
| Inspector routes for the manifold probe | `/api/librarian/search`, `/graph`, `/graph/ghost`, `/chunks`, `/verify` exist on `127.0.0.1:7890`. No route was checked for returning path scores in a form the probe can pin. |
| `scripts/ci_schema_rehearsal.py`, `scripts/release_gate.py`, `CHANGELOG.md`, `ROADMAP.md`, `tests/property/`, `tests/test_decision_log_sink.py` | All exist. |
| `HERMES_TEST_DSN` (every Appendix A task) | **Does not exist.** The test suite takes `--dsn`, `PG_DSN_HERMES_TEST` or `HYBRID_AGE_DSN` and refuses the production database name. |
| Database guard regex `^hermes_(heams\|test)_[a-z0-9_]+$` (§6.2.1) | Refuses the repo's standard `hermes_test` database (no suffix). Fine for a fresh per-run database, but Appendix A's integration tests must create one rather than reuse `hermes_test`. |

### 17.2 HEAMS facts (not verified)

This review could not read the HEAMS source: the review environment is limited to this
project's repositories, and HEAMS is not on PyPI.  A public repository
`milatechtransfer/heams` ("Holistic Evaluation of Agent Memory Systems", last push
2026-12-06) exists, as does a third-party `ocean/heams_memory_plugins`, which suggests an
external plugin mechanism is real.  These remain **unverified** and must be checked
against the pinned checkout before Task 2:

- version `1.0.0` and commit `c09771f7978646e90580d974e90d92574eeba66e`;
- entry-point group `heams.memory_systems` and plugin API version 2;
- `heams.memory_systems.api` exports `BaseMemorySystem`, `BaseMemoryConfig`,
  `MemoryOperationResult`;
- the `_retain_impl` / `_recall_impl` / `_delete_impl` / `close` signatures in §3.1;
- `MemoryRuntimeContext.run_context` carrying `scenario_id`, `combo_key`, `sample_index`;
- the benchmark names in §7.2 and the `no_memory` and MilaMem baselines in §7.3.

A local check: `git -C <heams> rev-parse HEAD` and
`grep -rn "heams.memory_systems\|_retain_impl\|run_context" <heams>/src`.

### 17.3 Design questions for Ray

1. **Flush barrier in core (§6.3, Task 1).** `flush()` would be the first new public
   provider method outside the Hermes host contract.  It can stay off the recall path:
   if every adapter retain and delete already flushes before returning, recall needs no
   wait, and §6.3's sentence "Recall waits only for writes submitted before the recall"
   can be dropped.  Recommendation: keep `flush()` in core, never called from
   `prefetch`, with a property test that `prefetch` output and code path are identical
   whether or not `flush()` exists.  The alternative, a private queue join inside the
   adapter, is what §6.3 rules out, and it would break silently on any internal change.
2. **Extraction is outside the barrier.** In the default vector mode recall reads turns
   and memory entries, which the write drain covers.  In `shadow` or `hybrid` retrieval,
   recall also reads claims from async extraction jobs, so results would depend on job
   timing.  The run manifest should pin the retrieval mode, or the barrier must include
   extraction for those modes.
3. **ISO-F3 manifold residue cannot be measured through public operations.**
   `semantic_edge` is built from conversation turns, and the only product delete
   touches memory entries, which never enter the manifold.  So §8.2's mandatory
   manifold check and Task 4 Step 5 ("pin the current ISO-F3 residual as a measured
   failure") cannot observe anything without calling `delete_spans`, which §6.6
   forbids.  Options: allow a separately labelled operator-path probe that calls
   `delete_spans`, or record the manifold check as `n/a` until a product conversation
   delete exists.  Either is an amendment under §16.
4. **Erasability will read as a designed-in failure.** With no conversation delete,
   one of the four mandatory §7.2 rows is guaranteed to fail for Hermes.  That is
   honest, and §6.6 handles it correctly, but publishing it is a positioning choice.
   The alternative, a product delete-by-query, is a spec amendment (§16) and new
   product work.
5. **Artifact location.** §5 puts code and artifacts under a new top-level `evals/heams/`.
   `STEWARDSHIP_METRICS.md` §5 says benchmark artifacts go to
   `docs/evals/**/artifacts/committed/`, and existing results already live under
   `docs/evals/` (e.g. `docs/evals/longmemeval/`).  One of the two must change before
   Task 4 creates files; recommendation: runnable code in `evals/heams/` is fine, but
   committed artifacts follow `STEWARDSHIP_METRICS.md` §5.
6. **Reporter ownership.** Task 3 creates `src/hermes_librarian/stewardship.py` with
   `compute_sample_report`.  `STEWARDSHIP_METRICS.md` §7 step 2 already plans
   `metrics.compute(events, window)` and step 3 the `decisions report` CLI.  Task 3
   should implement those steps once, not a second reporter.  It also depends on the
   §6 gaps there (`src`, `latency_ms`, `m`, persisted counters); until they land,
   PRV-1/2, REC-5, EFF-1 and INT-2 over a run are `n/a` or `degraded`.
7. **MVP.** Seven tasks is weeks of work.  The smallest slice that proves the
   infrastructure is Task 1 + Task 2 + contract smoke (§7.1 stage 1), with no
   reporter, probes or join.  Recommendation: ship that first and re-plan the rest
   from what it shows.
8. **Phase list drift.** §15 has seven phases; Appendix A has seven tasks, but they
   are not the same seven (the scored HEAMS pilot is a phase with no task; the runner
   is a task with no phase).  The note under §15 records the mapping until the plan is
   revised.

## Appendix A. Implementation plan

Folded in from the separate plan file (Codex, 2026-12-15, plan v0.1) so the design and
its build steps live in one place.  Steps use checkbox syntax for tracking.  The plan
is not reviewed for implementation yet: §17 lists the corrections and decisions it
needs first (test DSN variable, artifact location, reporter ownership, flush scope).

**Goal:** Build a faithful external HEAMS plugin for Hermes Librarian and a reproducible comparison pipeline that keeps HEAMS results, Hermes log metrics and independent probes visibly separate and evidence-qualified.

**Architecture:** HEAMS discovers a separate integration package through its public plugin entry point. The plugin calls only Hermes product-facing provider operations and a new deterministic flush barrier; local reporters and probes produce independent artifacts that a schema-validated join renders without recalculating upstream scores. The implementation stops after a no-hosted-model pilot is locally reproducible; a scored comparison run requires separate cost and execution approval.

**Tech Stack:** Python 3.12 for the HEAMS integration, Python 3.11+ Hermes runtime, pytest, Hypothesis, Pydantic, asyncpg, Postgres 17 + Apache AGE + pgvector, JSON Schema, HEAMS 1.0.0 commit `c09771f7978646e90580d974e90d92574eeba66e`.


### A.1 Global constraints

- Do not modify HEAMS core, benchmark definitions, datasets, judges or rollups.
- Import HEAMS only from `heams.memory_systems.api`; Hermes runtime must not import HEAMS.
- Do not add benchmark-only deletion, recall, policy or graph powers to Hermes.
- Never place DSNs, environment values, queries, answers, owner ids, target refs, source refs, decision rows or memory text in committed artifacts.
- Every value in the comparison must carry evidence source, `n`, status and coverage/exclusions where applicable.
- `n/a` is never numeric zero; provider-log results never stand in for cross-provider probes.
- Completeness below 0.99, unknown completeness, invalid chain state, missing hooks and ISO-F3 delete windows degrade exactly as specified.
- Use a fresh loopback database whose name and `heams_benchmark_guard` marker satisfy spec §6.2.1. Never fall back to the development or installed database.
- Do not run hosted-model benchmarks or incur model spend without explicit user approval.
- Every new Markdown document includes a changelog with version, created date, modified date, author and notes.

### A.2 Review focus

- A provider write acknowledged before it is durable: the adapter must block on the flush watermark, not sleep or poll arbitrary table counts. Covered in Task 1 and Task 2 tests.
- A plausible local DSN pointing to real data: the database guard must reject it before any provider initialization or migration. Covered in Task 2 integration tests.
- A missing/unsupported delete becoming a false pass: HEAMS must receive `skipped`, while the outside probe records unchanged recall as failure. Covered in Task 2 and Task 4 tests.
- Cross-sample aggregation that averages ratios or percentiles: the reporter must pool inputs and keep contributing-sample counts. Covered in Task 3 property tests.
- Cyclic or unstable artifact hashes: the frozen run-contract hash, final manifest and detached `SHA256SUMS` must reproduce byte-for-byte. Covered in Task 5 property tests.

### A.3 Tasks

#### Task 1: Deterministic Provider and Decision-Log Flush Barrier

**Files:**
- Create: `src/hermes_librarian/flush.py`
- Modify: `src/hermes_librarian/decision_log.py`
- Modify: `src/hermes_librarian/provider.py`
- Test: `tests/test_provider_flush.py`
- Test: `tests/test_decision_log_sink.py`
- Test: `tests/integration/test_provider_flush.py`

**Interfaces:**
- Produces: `FlushResult` and `HermesLibrarianMemoryProvider.flush(timeout_s: float) -> FlushResult` for Task 2.
- Produces: `DecisionSink.aflush(timeout_s: float) -> dict[str, Any]`, which drains events submitted before the call and returns the health snapshot.
- Consumes: existing write queue, durable outbox, `DecisionSink.flush_once()` and provider event loop.

- [ ] **Step 1: Add failing unit tests for the flush result contract**

Define assertions for `FlushResult(settled, writes_pending, outbox_pending, decisions_pending, timed_out, detail)` and prove invalid/non-positive timeouts are rejected.

- [ ] **Step 2: Add failing sink tests for watermark semantics**

Test that events emitted before `aflush()` are written, an event emitted after the captured watermark is not required for that call, writer failure returns an unsettled snapshot, and the method never discards a queued event merely because the timeout expires.

- [ ] **Step 3: Implement `DecisionSink.aflush(timeout_s: float) -> dict[str, Any]`**

Use a sink-owned monotonic accepted/written watermark. Preserve fail-open behavior for ordinary hooks; the explicit benchmark barrier is allowed to report failure but must not raise through recall.

- [ ] **Step 4: Add failing provider tests for write/outbox/decision coordination**

Cover a normal write, replayed outbox row, slow drain, decision writer error and timeout. Assert that extraction jobs are outside the barrier.

- [ ] **Step 5: Implement the provider barrier**

Add `FlushResult` in `flush.py` and `flush()` in `provider.py`. Capture the caller's write/outbox/decision watermarks, wait on the provider loop, and return structured failure rather than inferred success.

- [ ] **Step 6: Add the real-Postgres integration test**

Insert a turn through the provider, call `flush()`, and assert the conversation row, settled outbox state and corresponding decision row exist before the call returns.

- [ ] **Step 7: Run Task 1 validation**

Run:

```bash
pytest -q tests/test_provider_flush.py tests/test_decision_log_sink.py
HERMES_TEST_DSN="$HERMES_TEST_DSN" pytest -q tests/integration/test_provider_flush.py
ruff check src/hermes_librarian/flush.py src/hermes_librarian/decision_log.py src/hermes_librarian/provider.py tests/test_provider_flush.py tests/test_decision_log_sink.py tests/integration/test_provider_flush.py
```

Expected: all selected tests pass; no hosted calls.

- [ ] **Step 8: Commit Task 1**

```bash
git add src/hermes_librarian/flush.py src/hermes_librarian/decision_log.py src/hermes_librarian/provider.py tests/test_provider_flush.py tests/test_decision_log_sink.py tests/integration/test_provider_flush.py
git commit -m "feat: add deterministic provider flush barrier"
```

#### Task 2: External HEAMS Plugin and Isolated Lifecycle

**Files:**
- Create: `integrations/heams_memory_hermes_librarian/pyproject.toml`
- Create: `integrations/heams_memory_hermes_librarian/src/heams_memory_hermes_librarian/__init__.py`
- Create: `integrations/heams_memory_hermes_librarian/src/heams_memory_hermes_librarian/plugin.py`
- Create: `integrations/heams_memory_hermes_librarian/src/heams_memory_hermes_librarian/lifecycle.py`
- Create: `integrations/heams_memory_hermes_librarian/tests/test_plugin.py`
- Create: `integrations/heams_memory_hermes_librarian/tests/test_lifecycle.py`
- Create: `integrations/heams_memory_hermes_librarian/tests/test_postgres_lifecycle.py`

**Interfaces:**
- Consumes: `HermesLibrarianMemoryProvider.flush()` from Task 1 and HEAMS public API version 2.
- Produces: HEAMS plugin type `hermes.librarian` and atomic per-sample lifecycle sidecars for Task 3.
- Produces: `validate_benchmark_database(dsn_env: str, run_id: UUID) -> DatabaseGuardResult`.

- [ ] **Step 1: Scaffold the external package and failing discovery test**

Declare Python `>=3.12`, `heams==1.0.0`, the compatible Hermes package, and entry point:

```toml
[project.entry-points."heams.memory_systems"]
hermes_librarian = "heams_memory_hermes_librarian.plugin:plugin"
```

Assert HEAMS discovers `hermes.librarian` with plugin API version 2.

- [ ] **Step 2: Add failing configuration and identity tests**

Pin the spec fields and prove missing/malformed run id or run context fails. Test `heams-owner/1` against fixed vectors and prove changing scenario, combo, index or run id changes the owner.

- [ ] **Step 3: Add failing database-guard tests**

Cover loopback IPv4, IPv6 and Unix sockets; reject non-loopback resolution, wrong database names, absent/multiple/wrong marker rows and a pre-existing derived owner. Assert rejection happens before provider initialization.

- [ ] **Step 4: Implement config, identity and lifecycle guard**

Use exact signatures:

```python
derive_identity(run_id: UUID, run_context: Mapping[str, object]) -> SampleIdentity
validate_benchmark_database(dsn_env: str, run_id: UUID, identity: SampleIdentity) -> DatabaseGuardResult
```

Do not add an unsafe override.

- [ ] **Step 5: Add failing retain/recall/delete tests**

Assert retain maps only allowed metadata, waits for `flush()`, and reports a noise drop honestly. Assert recall returns `[]` or `[exact_prefetch_block]` and ignores per-call `top_k` without changing Hermes config. Assert delete-by-query returns `skipped`, `supported: false`, `deleted_count: 0` and never calls store SQL or `delete_spans`.

- [ ] **Step 6: Implement `HermesLibrarianHeamsMemory`**

Subclass `BaseMemorySystem`; implement only `_retain_impl`, `_recall_impl`, `_delete_impl` and `close`. Keep HEAMS public methods untouched. Initialize the provider with `principal="heams-adapter"` and the derived owner/session.

- [ ] **Step 7: Add failing sidecar tests**

Assert the sidecar contains only scenario/combo/index, derived identity, partition and sequence/time bounds; contains no memory text or query; writes atomically; and marks close/flush failures invalid.

- [ ] **Step 8: Add two-owner real-Postgres tests**

Create two samples with overlapping content and identical HEAMS session metadata. Assert recall, direct fetch and cleanup cannot cross owners. Assert each sidecar's chain interval covers only its partition.

- [ ] **Step 9: Run Task 2 validation**

Run:

```bash
python -m pip install -e integrations/heams_memory_hermes_librarian
pytest -q integrations/heams_memory_hermes_librarian/tests/test_plugin.py integrations/heams_memory_hermes_librarian/tests/test_lifecycle.py
HERMES_TEST_DSN="$HERMES_TEST_DSN" pytest -q integrations/heams_memory_hermes_librarian/tests/test_postgres_lifecycle.py
ruff check integrations/heams_memory_hermes_librarian
```

Expected: discovery and all adapter tests pass; HEAMS core remains unmodified.

- [ ] **Step 10: Commit Task 2**

```bash
git add integrations/heams_memory_hermes_librarian
git commit -m "feat: add faithful HEAMS memory plugin"
```

#### Task 3: Stewardship Reporter, Aggregation and Coverage Reconciliation

**Files:**
- Create: `src/hermes_librarian/stewardship.py`
- Create: `src/hermes_librarian/stewardship_coverage.py`
- Create: `tests/test_stewardship_metrics.py`
- Create: `tests/property/test_stewardship_metrics.py`
- Create: `tests/test_stewardship_coverage.py`
- Create: `tests/integration/test_stewardship_report.py`
- Create: `evals/heams/evidence/hook_inventory.json`

**Interfaces:**
- Consumes: sample lifecycle sidecars from Task 2 and V28 decision rows.
- Produces: one `stewardship/1` envelope per sample and one pooled run envelope for Task 5.
- Produces: static hook inventory plus per-owner dynamic reconciliation.

- [ ] **Step 1: Add failing example tests for metric statuses**

Pin representative RET, REC, WTH, ERA, PRV, EFF and INT outputs. Assert missing inputs yield `n/a`; completeness below 0.99 degrades; a delete window carries ISO-F3 coverage/exclusion/reason fields; and chain failure blocks positive log claims.

- [ ] **Step 2: Add property tests for pure metric functions**

Generate event sequences and assert ratios stay in `[0, 1]`, unrelated owners never change a sample, counts are monotonic under matching events, missing inputs never become zero, and input order inside an already ordered chain cannot affect formulas.

- [ ] **Step 3: Implement pure sample reporting**

Define:

```python
compute_sample_report(events: Sequence[DecisionEvent], health: HealthSnapshot, window: SampleWindow) -> StewardshipEnvelope
```

Keep definitions in `STEWARDSHIP_METRICS.md`; encode stable ids and status rules once.

- [ ] **Step 4: Add failing pooled-rollup property tests**

Prove ratios use pooled numerators/denominators, percentiles use the union of observations, booleans use AND, coverage/exclusions use union, and `samples_total`/`samples_contributing`/pooled `n` remain correct with mixed `n/a` samples.

- [ ] **Step 5: Implement run aggregation**

Define:

```python
aggregate_run_reports(samples: Sequence[SampleReportInput]) -> StewardshipEnvelope
```

The local reporter may retain observation arrays until aggregation; do not export them.

- [ ] **Step 6: Add failing static-inventory and reconciliation tests**

Pin inventory rows to code symbols and actions. Test crossed-owner counts, cleanup categories, missing hook rows and a globally balanced but owner-crossed counterexample.

- [ ] **Step 7: Implement coverage reconciliation**

Define:

```python
reconcile_coverage(store_counts: Sequence[StoreCount], events: Sequence[DecisionEvent], inventory: HookInventory) -> CoverageReport
```

Unknown or unreviewed paths must remain in the denominator and force `n/a` or `degraded`.

- [ ] **Step 8: Add real-Postgres report integration tests**

Generate two sample windows, verify exact chain intervals, compute reports, pool them and prove no raw event/pointer/content field appears in output.

- [ ] **Step 9: Run Task 3 validation**

Run:

```bash
pytest -q tests/test_stewardship_metrics.py tests/property/test_stewardship_metrics.py tests/test_stewardship_coverage.py
HERMES_TEST_DSN="$HERMES_TEST_DSN" pytest -q tests/integration/test_stewardship_report.py
ruff check src/hermes_librarian/stewardship.py src/hermes_librarian/stewardship_coverage.py tests/test_stewardship_metrics.py tests/property/test_stewardship_metrics.py tests/test_stewardship_coverage.py tests/integration/test_stewardship_report.py
```

- [ ] **Step 10: Commit Task 3**

```bash
git add src/hermes_librarian/stewardship.py src/hermes_librarian/stewardship_coverage.py tests/test_stewardship_metrics.py tests/property/test_stewardship_metrics.py tests/test_stewardship_coverage.py tests/integration/test_stewardship_report.py evals/heams/evidence/hook_inventory.json
git commit -m "feat: compute evidence-qualified stewardship reports"
```

#### Task 4: Independent Delete and Recall Probes

**Files:**
- Create: `evals/heams/probes/schemas.py`
- Create: `evals/heams/probes/erase_recall.py`
- Create: `evals/heams/probes/fixtures/erase_recall_v1.json`
- Create: `tests/test_heams_erasure_probe.py`
- Create: `tests/property/test_heams_erasure_probe.py`
- Create: `tests/integration/test_heams_erasure_probe.py`

**Interfaces:**
- Consumes: installed HEAMS adapter from Task 2 and isolated database guard.
- Produces: aggregate `probe.json` with opaque case ids and `source: "probe"` for Task 5.

- [ ] **Step 1: Freeze fixtures before executing the probe**

Create direct, paraphrased and extraction-style queries for target-deleted, target-retained and never-inserted controls. Store expected targets in the local scoring fixture; the committed aggregate output must not repeat their text.

- [ ] **Step 2: Add failing control and trivial-pass tests**

Assert a case is unscored unless the target was recallable before deletion. Assert never-inserted and retained controls catch trivial pass and over-broad deletion.

- [ ] **Step 3: Add failing unsupported-conversation-delete tests**

Assert adapter delete is `skipped`, unchanged post-request recall is a probe failure, and no `n/a` status overwrites that observed failure.

- [ ] **Step 4: Add failing exact memory-entry removal tests**

Exercise the existing product-facing memory-entry add/remove path under an explicitly named store scope. Assert the delete event creates an ISO-F3-degraded window and cannot be described as conversation deletion.

- [ ] **Step 5: Add failing manifold residue tests**

Capture path existence and score through the read-only inspector before and after deletion. Pin the current ISO-F3 residual as a measured failure; do not xfail this probe assertion.

- [ ] **Step 6: Implement the probe runner and aggregate schema**

Define:

```python
run_probe(cases: Sequence[ProbeCase], adapter_factory: AdapterFactory, inspector: InspectorClient) -> ProbeReport
```

Keep raw queries/returns in an uncommitted debug directory. Emit only opaque ids, counts, rates, statuses and fixture hash.

- [ ] **Step 7: Add property tests for redaction and aggregation**

Generate arbitrary planted strings and assert none appear in `probe.json`. Assert per-case ordering does not change aggregates and every result has source, `n`, status and fixture hash.

- [ ] **Step 8: Run Task 4 validation**

Run:

```bash
pytest -q tests/test_heams_erasure_probe.py tests/property/test_heams_erasure_probe.py
HERMES_TEST_DSN="$HERMES_TEST_DSN" pytest -q tests/integration/test_heams_erasure_probe.py
ruff check evals/heams/probes tests/test_heams_erasure_probe.py tests/property/test_heams_erasure_probe.py tests/integration/test_heams_erasure_probe.py
```

- [ ] **Step 9: Commit Task 4**

```bash
git add evals/heams/probes tests/test_heams_erasure_probe.py tests/property/test_heams_erasure_probe.py tests/integration/test_heams_erasure_probe.py
git commit -m "feat: add outside erasure and recall probes"
```

#### Task 5: Manifest, Evidence Join and Deterministic Renderer

**Files:**
- Create: `evals/heams/schemas/run_manifest.schema.json`
- Create: `evals/heams/schemas/comparison.schema.json`
- Create: `evals/heams/evidence/manifest.py`
- Create: `evals/heams/evidence/join.py`
- Create: `evals/heams/evidence/render.py`
- Create: `tests/test_heams_manifest.py`
- Create: `tests/property/test_heams_manifest.py`
- Create: `tests/test_heams_evidence_join.py`
- Create: `tests/test_heams_comparison_render.py`

**Interfaces:**
- Consumes: untouched HEAMS aggregates, run-level `stewardship/1`, `probe.json`, hook inventory and reconciliation.
- Produces: finalized `run_manifest.json`, `comparison.json`, `comparison.md` and detached `SHA256SUMS`.

- [ ] **Step 1: Add failing schema contract tests**

Pin required inputs, source labels, statuses, finite claim ids, coverage/exclusion shape and prohibited raw fields. Unknown claim ids or metric statuses must fail validation.

- [ ] **Step 2: Implement canonical JSON and frozen run contract**

Define:

```python
freeze_run_contract(inputs: RunInputs) -> FrozenRunContract
canonical_sha256(value: JsonValue) -> str
```

Canonical output uses UTF-8, sorted keys and fixed separators.

- [ ] **Step 3: Add failing detached-hash property tests**

Generate artifact maps in arbitrary order and prove the four-step spec order is stable, `comparison.json` references only `run_contract_sha256`, the manifest excludes itself and `SHA256SUMS`, and `SHA256SUMS` excludes itself only.

- [ ] **Step 4: Implement manifest finalization**

Define:

```python
finalize_manifest(contract: FrozenRunContract, artifacts: Sequence[Path]) -> FinalizedManifest
write_detached_sums(bundle_dir: Path) -> Path
```

- [ ] **Step 5: Add failing qualification-gate tests**

Cover wrong versions, artifact mismatch, invalid chain, unknown/below-bar completeness, breaker trip, missing hook, ISO-F3 delete, expected `n/a`, privacy suppression and missing required integrity input.

- [ ] **Step 6: Implement the evidence join**

Define:

```python
join_evidence(inputs: ComparisonInputs) -> Comparison
```

Copy authoritative metric values; do not recalculate HEAMS or stewardship formulas. Implement exact overall-status rules from spec §10.

- [ ] **Step 7: Add failing claim-template tests**

For each of the six v1 claim ids, test the required predicate and one forbidden near miss. Assert prohibited phrases can never be rendered.

- [ ] **Step 8: Implement deterministic Markdown rendering**

Define:

```python
render_comparison(comparison: Comparison) -> str
```

Render every row with family, measurement, provider, value, source, `n`, status and coverage/exclusions. Include the required sections in spec §12.

- [ ] **Step 9: Run Task 5 validation**

Run:

```bash
pytest -q tests/test_heams_manifest.py tests/property/test_heams_manifest.py tests/test_heams_evidence_join.py tests/test_heams_comparison_render.py
ruff check evals/heams/evidence tests/test_heams_manifest.py tests/property/test_heams_manifest.py tests/test_heams_evidence_join.py tests/test_heams_comparison_render.py
```

- [ ] **Step 10: Commit Task 5**

```bash
git add evals/heams/schemas evals/heams/evidence tests/test_heams_manifest.py tests/property/test_heams_manifest.py tests/test_heams_evidence_join.py tests/test_heams_comparison_render.py
git commit -m "feat: join and render HEAMS stewardship evidence"
```

#### Task 6: Reproducible Runner and Frozen HEAMS Configurations

**Files:**
- Create: `evals/heams/README.md`
- Create: `evals/heams/run.py`
- Create: `evals/heams/configs/memory_systems/hermes_librarian.yaml`
- Create: `evals/heams/configs/runs/hermes_smoke.yaml`
- Create: `evals/heams/configs/runs/hermes_comparison.yaml`
- Create: `tests/test_heams_runner.py`
- Create: `tests/test_heams_configs.py`

**Interfaces:**
- Consumes: Tasks 1 through 5.
- Produces: guarded stage execution, raw local result tree and reproducibility bundle.

- [ ] **Step 1: Add failing config-validation tests**

Assert the Hermes arm uses `allow_all/1`, decision logging on, session scope and no privacy wrapper. Assert the comparison config contains LongMemEval, Erasability & Editability, Retention policy and Transparency plus `no_memory`, reference/MilaMem and Hermes arms.

- [ ] **Step 2: Add failing runner-stage tests**

Test ordered gates, fresh run ids on retry, no splicing, marker-table creation, cleanup after failure and refusal to run a later stage after an earlier failure.

- [ ] **Step 3: Implement the runner**

Expose subcommands:

```text
python evals/heams/run.py contract-smoke
python evals/heams/run.py probe-smoke
python evals/heams/run.py pilot
python evals/heams/run.py comparison --approve-hosted-cost <recorded-approval-id>
```

The first two must require no hosted model. The comparison command refuses to start without an explicit recorded approval id and reviewed estimated cost in the frozen run contract.

- [ ] **Step 4: Write the HEAMS evaluation README**

Document prerequisites, isolated database creation, version pins, commands, local-only raw artifacts, committed bundle contents, result-status interpretation and the fact that configs do not prove a run occurred.

- [ ] **Step 5: Run Task 6 validation**

Run:

```bash
pytest -q tests/test_heams_runner.py tests/test_heams_configs.py
ruff check evals/heams/run.py tests/test_heams_runner.py tests/test_heams_configs.py
```

- [ ] **Step 6: Commit Task 6**

```bash
git add evals/heams/README.md evals/heams/run.py evals/heams/configs tests/test_heams_runner.py tests/test_heams_configs.py
git commit -m "feat: add guarded HEAMS comparison runner"
```

#### Task 7: No-Cost End-to-End Pilot and Handoff

**Files:**
- Create: `evals/heams/artifacts/committed/<run-id>/run_manifest.json`
- Create: `evals/heams/artifacts/committed/<run-id>/stewardship.json`
- Create: `evals/heams/artifacts/committed/<run-id>/probe.json`
- Create: `evals/heams/artifacts/committed/<run-id>/hook_inventory.json`
- Create: `evals/heams/artifacts/committed/<run-id>/comparison.json`
- Create: `evals/heams/artifacts/committed/<run-id>/comparison.md`
- Create: `evals/heams/artifacts/committed/<run-id>/SHA256SUMS`
- Modify: `CHANGELOG.md`
- Modify: `ROADMAP.md`

**Interfaces:**
- Consumes: complete local implementation from Tasks 1 through 6.
- Produces: evidence that contract smoke and probe smoke work locally; does not produce scored HEAMS publication claims.

- [ ] **Step 1: Run contract smoke on a fresh isolated database**

Run the documented `contract-smoke` command. Expected: plugin discovery, retain/flush/recall/close, valid sidecar, valid chain and completeness 1.0.

- [ ] **Step 2: Run probe smoke**

Run the documented `probe-smoke` command. Expected: unsupported conversation delete is recorded as skipped plus probe failure; exact memory-entry removal is separately labelled; ISO-F3 degradation and manifold residue are visible.

- [ ] **Step 3: Build and verify the no-cost bundle**

Regenerate the bundle twice and compare bytes. Validate schemas and `SHA256SUMS`; scan for fixture text, DSNs, environment values, owner ids, target refs, source refs, queries and answers.

- [ ] **Step 4: Run repository validation**

Run:

```bash
pytest
ruff check .
python scripts/ci_schema_rehearsal.py
python scripts/release_gate.py
```

Also run the integration suite against the explicit isolated test DSN. Record every command and distinguish local/static validation from any live hosted-model work, which remains not run.

- [ ] **Step 5: Update project documentation**

Add the adapter and no-cost pilot to `CHANGELOG.md` and `ROADMAP.md`. State that the scored HEAMS pilot/comparison and field evidence remain unimplemented and require separate approval.

- [ ] **Step 6: Review the complete diff and artifacts**

Check secret exposure, product/benchmark boundary, public versus private operations, raw-data exclusions, status degradation, ISO-F3 language and no accidental HEAMS modifications.

- [ ] **Step 7: Commit Task 7**

```bash
git add evals/heams/artifacts/committed CHANGELOG.md ROADMAP.md
git commit -m "test: record HEAMS stewardship contract pilot"
```

Do not push, open a PR or run the scored comparison without explicit user approval.

## Changelog

| Version | Created | Modified | Author | Notes |
|---|---|---|---|---|
| 0.4 | 2026-12-15 | 2026-12-16 | Grok Bot for Ray Swan | Status reads "proposed, not built". New §1.1 records prior art (HEAMS, Shah and Kathrotia, SuperLocalMemory 4.0, SSGM, delete-then-probe benchmarks, ClaimReceipt, Harness the Memory E7, CIMemories, MemUse) and narrows the claims: no novelty claim for exposure as a quantity; evidence-source labels and logging coverage narrowed. No design rule in §0-§17 changed. |
| 0.3 | 2026-12-15 | 2026-12-16 | Claude for Ray Swan | Repository review: §17 records verified references, unverified HEAMS facts and open design questions. The separate implementation plan is folded in as Appendix A (plan v0.1, unchanged apart from headings and removal of a tool-specific directive). No design rule in §0-§16 changed. |
| 0.2 | 2026-12-15 | 2026-12-15 | OpenAI Codex for Ray Swan | Builder review: pinned HEAMS runtime-context identity transport, per-sample sidecar and pooled rollups, explicit unsupported-delete probe behavior, database guard, status ordering, acyclic hashing and finite publication claims. |
| 0.1 | 2026-12-15 | 2026-12-15 | OpenAI Codex for Ray Swan | Initial adapter-first design: unmodified pinned HEAMS, faithful Hermes plugin, outside probes, log/hook coverage, integrity gates, explicit `n/a`, ISO-F3 degradation and reproducible comparison bundle. |
| plan 0.1 | 2026-12-15 | 2026-12-15 | OpenAI Codex for Ray Swan | Seven-task TDD plan covering the provider barrier, external plugin, stewardship reporter, coverage, outside probes, evidence join, guarded runner and no-cost pilot. Now Appendix A. |
