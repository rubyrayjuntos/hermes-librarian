# HM-00B · Memory core contract v0.1

**Approved MVP lifecycle amendment:** [#310](https://github.com/rubyrayjuntos/hermes-librarian/issues/310) requires complete host-independent core, session and turn lifecycle, configuration and typed outcomes; [CAP mapping](../../../reports/castellan-capability-parity.md). Existing v0.1 exchange schema remains a historical draft, not an operation-count constraint; no silent schema redesign. #353 Hermes adapter and cutover occur only after independent API acceptance. Existing provider remains operational.

**Proposed D2 MVP API design (after #343 inventory acceptance):** [HM-00B capability-derived contract](../../fragments/HM-00B.md). Review the proposed full logical interface and N/B crosswalk there; this historical draft and its exchange fixtures remain compatibility evidence, not a coverage ceiling. No signature or schema is frozen by the proposed fragment.

**Draft for review · 17 December 2026** · [ADR-001](../../../decisions/ADR-001-independent-memory-core.md) · [ADR-002](../../../decisions/ADR-002-memory-custody.md) · [ADR-004](../../../decisions/ADR-004-information-fidelity.md) · [K1–K9](../../../../VISION_TRACKER.md)

This is a draft exchange contract for an in-process library. No new runtime, service, database migration or model dependency is introduced. Hermes keeps its current callbacks and output contract; core owns memory packing, budgeting and rendering. The isolated MCP experiment remains subject to [§§7 and 10](../../HERMES_MEMORY_SPEC.md).

Embedded lifecycle (HM-00C, original provisional slice): see [embedded-lifecycle.md](embedded-lifecycle.md).

## Boundary

A trusted application binds one principal, owner and scope when opening a handle. The principal identifies the integration. It never grants access. Host configuration supplies credentials and storage settings outside the exchange. A client cannot set the owner through a query or tool argument. An adapter maps an opaque handle to local state and never serializes a credential into evidence or logs.

Use separate stores for separate trust domains while shared graph influence persists. A valid handle is no guarantee of full database isolation. Do not expose privileged inspector operations.

### Authority on every call

[ADR-003](../../../decisions/ADR-003-identity-and-authority.md) governs both deployments. The open fixture describes a binding after trusted identity resolution. Its fields cannot authenticate a caller. Bind the handle privately to the verified subject and integration. Check current grants for the operation and owner scope on each use, including receipt access. Reject a copied handle from another caller and deny the next call after revocation. Preserve custody of accepted writes during internal cleanup.

Test with two clients, then repeat with missing authority, forged owner, revoked grant and a copied handle. Compare unauthorized status and get responses for hidden and nonexistent records. Verify no mutation or disclosure, including through counts and ranking. Schema validation cannot establish these properties.

## Operations

Historical v0.1 exchange draft, not the MVP functional coverage limit. [#310](https://github.com/rubyrayjuntos/hermes-librarian/issues/310) requires all reviewed existing core capabilities via authorized API use-cases; reconcile current D2 implementation against existing behavior, without silently editing the closed schema or adding new capabilities.

The [schema](exchange.schema.json) describes request and response pairs for testing. The [examples](examples.json) are independent synthetic cases. The operation names describe logical calls, with no transport or async convention implied.

| Call | Guarantee |
|---|---|
| open(version, principal, owner, scope) | Validate nonblank identity and permission before memory access. Return an opaque handle, exact supported version and optional capabilities. Refuse unsupported versions explicitly. |
| remember(handle, key, source, origin, text, at) | Use an immutable source reference, speaker or origin and UTC or offset timestamp. Bind the retry key to owner and scope across sessions and restarts. Preserve the submitted `text` value as source within its authorized retention period; transformations must not silently replace or discard it. |
| status(handle, receipt) | Resolve a write receipt without replaying content. Require a currently authorized handle in the original owner and scope. |
| recall(handle, query, max_items, max_bytes) | Return authorized evidence in rank order with a policy revision. Count UTF-8 text bytes, excluding metadata. Take the longest whole-item prefix within both positive limits. Flag omissions. If the first item cannot fit, return budget_exhausted. |
| get(handle, ref) | Check authorization again. Missing, inaccessible and removed references share the same not_found response. Never reveal a foreign owner or existence. |
| flush(handle, timeout_ms) | Wait through a fixed submission boundary with a positive deadline. Keep the handle open. |
| close(handle, timeout_ms) | Stop accepting new work, drain until the deadline and invalidate the handle. Report drained or list disjoint pending and failed receipt IDs. Zero means observe immediately. |

### Writes and recovery

```mermaid
flowchart TD
    A[Submitted] --> B{Policy permits?}
    B -->|No| C[Declined]
    B -->|Yes| D{Custody outcome}
    D -->|Known refusal| E[Rejected]
    D -->|Unknown| F[Unconfirmed]
    D -->|Recoverable queue| G[Accepted with receipt]
    D -->|Direct commit| H[Canonical record committed]
    G --> H
    G --> I[Processing failed]
    H --> J[Indexed]
    J --> K[Eligible for authorized recall]
```

Return **accepted** only after the payload, scoped retry binding and receipt can survive process restart. A volatile queue alone cannot qualify. **Durable** is the direct committed response with a receipt and reference. Neither response promises immediate searchability. After acceptance, expose subsequent failure through status and recovery procedures. Never downgrade an accepted write to a rejection.

Use **declined** for intentional policy refusal and **rejected** for known capacity refusal or key conflict. Neither creates a new record. Use **unconfirmed** if the write may have succeeded. A lost reply has the same uncertainty. If a receipt is known, query status. Otherwise retry with exactly the same scoped key and decoded fields, excluding the handle. Concurrent identical retries converge on one receipt and at most one record. A changed payload under a bound key returns key_conflict.

Receipt lookup survives restart under a newly authorized handle. It exposes no content. Missing, expired, foreign and inaccessible receipts share not_found. An unavailable store returns an error, never evidence of absence. Separate original durable custody from current persistence, retrieval eligibility and extraction. A failed processing result preserves the receipt. Deletion remains unsupported pending a retention and replay policy that prevents resurrection.

### Information fidelity and transformations

[ADR-004](../../../decisions/ADR-004-information-fidelity.md) governs transformations of received information. The `text` value after request decoding and validation is the source representation. Preserve it unchanged while it is retained; correction and erasure follow the owner's authorized policy.

Normalization, truncation, sanitization, embedding, extraction, summarization, and rendering create derived representations, not replacements for the source. Keep derived claims distinct from quoted text and link each derived result to its source. Lossy changes and inference require an applicable explicit policy, and their effects must be visible to authorized callers. A budgeted response reports omissions or truncation using the contract fields; it does not silently shorten the source.

If a value cannot be represented safely in a downstream format, use a content-preserving representation where available or fail that view explicitly. Do not strip or rewrite source characters. A failure after durable custody preserves the source and receipt; it does not imply successful indexing, retrieval, or rendering. Exact transform and receipt fields remain a design task for HM-00E.1 and must not be added silently to the closed v0.1 schema.

Assistant-originated speech and model-derived claims remain attributed and unconfirmed unless explicit user uptake or a separately accepted promotion policy applies. Erasure policy covers source and derived artifacts; receipts remain subject to ADR-002.

### Audit and flush

The receipt is a provider assertion. Read it independently of the optional audit sink. Capture describes the receipt event or flush window. Chain integrity describes the checked chain, and coverage describes instrumented paths. Unknown evidence stays unknown. A valid chain can coexist with missing events. An invalid chain disqualifies claims based on that log even if storage succeeded. Use independent probes for correctness and human assessment for appropriateness.

Freeze a handle-scoped watermark at entry. Include all earlier writes, outbox replays and their causally related decision events, even when emitted during the drain. Later submissions cannot prolong the wait. Track gaps in the accepted sequence so later completions cannot mask a missing earlier write. Never sleep for a guessed duration or infer completion from unrelated row counts.

Report nonnegative pending counts by stage, failed writes, timeout and audit health. Counts may overlap. **Settled** requires no pending or failed work, no timeout and confirmed decision capture through the watermark. Missing, disabled or discarded capture makes the evidence barrier **unsettled** even if every write committed. This strict barrier does not block normal recall or undo a successful receipt. The barrier excludes background extraction and does not certify search readiness. Timeout never discards work. Close reports operational write drain only. Call flush before close when audit settlement matters.

### Exposure and presentation

The core limits compute and applies owner policy before returning evidence. The core owns token packing, budget enforcement and evidence rendering, accessible through the API; the adapter may only narrow disclosure and apply host-only placement/envelope. Counts use items. Requested equals max_items, selected counts eligible ranked candidates before packing, authorized counts those allowed by exposure policy and delivered counts the returned items. Selection may exceed the requested cap. Count host delivery separately when the adapter shortens or removes evidence.

Never count foreign records. When internal counts or policy reasons would disclose hidden data, project them to caller-visible counts before constructing the response. If no evidence may be shown, use the same empty response as no match, with zero selected, authorized and delivered. Report exposure_policy only when safe. Use undisclosed only if omission itself may be revealed. Otherwise omit any signal of hidden material. The schema describes the safe projected view. Test it against a control with no hidden records.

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

### Additional runtime checks for ADR-002

- Kill the process after acceptance but before persistence. Recover the same receipt under a new authorized handle. Check replay, capacity refusal, policy refusal, concurrent retries and foreign receipt indistinguishability.
- Race a late submission against flush. Delay an earlier write, trigger outbox replay, trip the breaker and simulate a timeout. Confirm that a successful write remains verifiable with an unsettled log. Test slow extraction independently.
- Compare restricted and absent controls across payloads, counts and reasons. Include multibyte text and a host that shortens the delivered result.

### Additional runtime checks for ADR-004

- Verify source preservation at the configured input-length boundary and immediately below and above it.
- Render synthetic XML-invalid control characters. Confirm content-preserving encoding or explicit view failure, with no silent source mutation.
- Inject embedding and extraction failures and confirm durable custody remains distinct from indexing and derived-result status.
- Preserve assistant origin and unconfirmed status until an explicit uptake or accepted promotion policy.
- Trace each shortened, omitted, or inferred result to its source and report its transformation status without leaking unauthorized records.

The validator checks fixture structure and selected cross-field invariants only. It cannot verify actual durability, authorization, truthfulness or watermark ordering. The previous draft's volatile pending response is invalid in this unreleased revision. Do not silently translate it to accepted.

Behavior baseline for the existing Hermes provider (HM-00D.1, observation only): [hermes-behavior-baseline.md](hermes-behavior-baseline.md).
