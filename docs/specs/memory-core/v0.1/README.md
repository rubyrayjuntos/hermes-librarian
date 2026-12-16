# HM-00B · Memory core contract v0.1

**Draft for review · 16 December 2026** · [ADR-001](../../../decisions/ADR-001-independent-memory-core.md) · [K1–K7](../../../../VISION_TRACKER.md)

This is a proposed exchange contract for an in-process library. No new runtime, service, database migration or model dependency is introduced. Hermes keeps its current callbacks and formatter. The isolated MCP experiment remains subject to [§§7 and 10](../../HERMES_MEMORY_SPEC.md).

## Boundary

A trusted application binds one principal, owner and scope when opening a handle. The principal identifies the integration. It never grants access. Host configuration supplies credentials and storage settings outside the exchange. A client cannot set the owner through a query or tool argument. An adapter maps an opaque handle to local state and never serializes a credential into evidence or logs.

Use separate stores for separate trust domains while shared graph influence persists. A valid handle is no guarantee of full database isolation. Do not expose privileged inspector operations.

## Operations

The [schema](exchange.schema.json) describes request and response pairs for testing. The [examples](examples.json) are independent synthetic cases. The operation names describe logical calls, with no transport or async convention implied.

| Call | Guarantee |
|---|---|
| open(version, principal, owner, scope) | Validate nonblank identity and permission before memory access. Return an opaque handle, exact supported version and optional capabilities. Refuse unsupported versions explicitly. |
| remember(handle, key, source, origin, text, at) | Use an immutable source reference, speaker or origin and UTC or offset timestamp. Bind the retry key to owner and scope across sessions and restarts. |
| recall(handle, query, max_items, max_bytes) | Return authorized evidence in rank order with a policy revision. Count UTF-8 text bytes, excluding metadata. Take the longest whole-item prefix within both positive limits. Flag omissions. If the first item cannot fit, return budget_exhausted. |
| get(handle, ref) | Check authorization again. Missing, inaccessible and removed references share the same not_found response. Never reveal a foreign owner or existence. |
| close(handle, timeout_ms) | Stop accepting new work, drain until the deadline and invalidate the handle. Report drained or list disjoint pending and failed receipt IDs. Zero means observe immediately. |

### Writes and recovery

Pending means accepted for processing without proof of durable storage. Durable means the record and retry mapping survive a process restart. Search indexing may lag. A rejected request creates no new record. Reject capacity before acceptance when the queue cannot safely take more work.

Replay the same key and identical payload to resolve uncertainty. Concurrent retries must converge on one receipt and at most one record. Compare decoded field values exactly, excluding the handle. A different payload under a bound key returns key_conflict. After a timeout do not infer rejection or generate a new key. A new authorized handle can retry. Before enabling deletion, define retry retention and tombstones so a late replay cannot recreate deleted data.

### Evidence, errors and versioning

Every item carries its authorized source, memory reference, text, basis, validity and at least one selection reason. Use unknown when the source cannot establish classification. Keep derived claims distinct from quoted text. Resolve ties by stable reference for fixed inputs, policy and snapshot. Adapters preserve the reference mapping when formatting and account for omitted or shortened spans when tracing is enabled. A trace establishes what the host received. Answer attribution requires further evidence.

Empty means a completed search found no eligible matches. A failed search returns unavailable. Closed handles return closed. Denied scope at open returns access_denied. Schema-invalid requests are rejected before dispatch as invalid. Only schema-valid exchanges enter the fixture set. Unsupported optional operations return unsupported without attempting a substitute. Correction, forgetting, history and explanation require separate versioned semantics before advertisement.

Version 0.1 is independent of the package release number. Negotiate an exact supported version. Keep this schema closed. Publish additive optional fields in a new compatible schema with fixtures for older clients. Changes in meaning, scope or durability need a new incompatible version and migration guidance.

## Validation

From this directory run `python validate.py` with Python 3.11+ and jsonschema 4.x in a disposable development environment. The validator checks structure and sample outcomes only. Do not count these checks as measured KPI results.

| Runtime obligation | Demonstration required before claiming support |
|---|---|
| K1, K3 · Persistence | Write, restart without Hermes, replay the key and resolve one source. Inject a crash before acknowledgement and race two retries. |
| K2 · Parity | Match evidence order across clients with equal scope, snapshot, budget and policy. Preserve existing Hermes bytes. |
| K4, K5 · Boundaries | Deny missing owners, overrides and foreign gets. Independently compare derived state after deletion before claiming erasure. |
| K6, K7 · Explanation | Resolve delivered references, catch a valid but unrelated source and distinguish empty, unavailable and budget exhaustion. |
| K8 · Cost | Instrument default operations for generative calls and local inference separately. Pair latency with [stewardship checks](../../../evals/guardian-baselines.md). |

## Decisions for review

Should an accepted pending write require a durable queue entry? This draft permits volatile pending work with explicit uncertainty. Should clients have a separate receipt lookup? This draft requires replay. Should a host request token budgets? This draft keeps tokenizer-specific packing in the adapter. Resolve these before treating v0.1 as stable.
