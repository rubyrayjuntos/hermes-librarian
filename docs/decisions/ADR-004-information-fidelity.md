# ADR-004: Information Fidelity, Transformation, and Inference

**Status** · Accepted by Ray Swan on 2026-12-17 · Recorded in [#229](https://github.com/rubyrayjuntos/hermes-librarian/issues/229#issuecomment-7795549659)

**Owner** · Ray Swan (`@rubyrayjuntos`)

**Date** · 2026-12-17

**Related work** · Vision outcomes 3–5; K3, K6–K9; [ADR-002](ADR-002-memory-custody.md); [ADR-003](ADR-003-identity-and-authority.md); [#229](https://github.com/rubyrayjuntos/hermes-librarian/issues/229); [HM-00E.1 #234](https://github.com/rubyrayjuntos/hermes-librarian/issues/234)

## Context and evidence

When Castellan receives information, it must distinguish what it is authorized to retain from what it may transform, omit, or infer. Silent truncation, unsupported control characters, embedding failures, and unconfirmed assistant speech expose different parts of this same boundary.

[ADR-002](ADR-002-memory-custody.md) separates durable custody, persistence, retrieval readiness, extraction, and audit health. The [HM-00B contract](../specs/memory-core/v0.1/README.md) already distinguishes source text from derived claims and requires visible truncation for recall budgets. The characterization baseline records that embedding failure can leave a source persisted without a vector, assistant speech is unconfirmed by default, and C0 control characters can make rendered XML-like output invalid. Those observations do not by themselves define the transformation policy.

The source representation in this decision is the `text` value of a `remember` request after transport decoding and schema validation. This does not claim preservation of transport-level bytes or metadata that the request does not provide.

## Decision and boundaries

**Preserve source; make every transformation explicit.** Once durable custody is acknowledged, retain the submitted source representation within its authorized retention period. Transformations produce derived representations; they do not silently replace or discard the source.

1. The source remains unchanged by normalization, truncation, sanitization, embedding, extraction, summarization, and rendering. Corrections and erasure remain possible under owner-authorized policy; this ADR does not require indefinite retention.
2. A derived representation must retain provenance to its source and enough transformation identity and status to distinguish complete, partial, failed, and unavailable results. The exact receipt fields and schema version are left to HM-00E.1; do not silently extend the closed v0.1 exchange schema.
3. Lossless transformations may run only under the applicable processing and privacy policy and must not make the source unavailable. Lossy transformations, omissions, and inference require an explicit applicable policy and must disclose their effect to authorized callers. A budgeted view may omit information only with the contract's truncation/omission signal and a source reference.
4. If the source itself cannot be retained, do not acknowledge durable custody: return `rejected` for a known failure, `declined` for a policy refusal, or `unconfirmed` when the outcome cannot be established. If a derived operation fails after custody, retain the receipt and source, and report that operation's failure separately from persistence and retrieval readiness.
5. A representation that cannot safely encode a source value must use a safe representation where available or fail that view explicitly. It must not silently strip or rewrite source characters.
6. Preserve origin and evidential status. Assistant-authored speech and model-derived claims remain attributed and unconfirmed; they must not become owner-provided facts without explicit user uptake or a separately accepted promotion policy.
7. Retention and deletion apply to source and derived artifacts according to the owner-authorized erasure policy. Receipts and minimal audit records remain governed by ADR-002; this decision grants no blanket exemption from erasure.

This decision establishes policy, not implementation or a release claim. It does not choose the concrete XML/control-character encoding, receipt field names, embedding retry schedule, or deletion lifecycle. HM-00E.1 defines receipt and recovery behavior before HM-00E.2 implementation; #229 defines the rendering contract and tests.

## Alternatives and consequences

| Alternative | Consequence |
|---|---|
| Destructively normalize, truncate, or sanitize input before storage | Simpler storage and rendering, but loses evidence and makes later correction or reconstruction impossible. Rejected. |
| Reject every input that a downstream representation cannot encode | Avoids unsafe output but withholds otherwise retainable source and conflates custody with rendering availability. Rejected as the general policy; explicit source-level rejection remains valid when durable custody is impossible. |
| Retain the source and produce separately attributable derived representations | Requires provenance, status reporting, and storage discipline, but preserves recoverability and makes loss, inference, and failure visible. Accepted. |

Consequences include additional provenance and status requirements for future receipts and evidence responses. Embeddings and extracted claims are derived artifacts, not substitutes for source. A valid durable receipt does not imply indexing or rendering succeeded. Evaluation must report correctness, omissions, failures, compute, and stewardship separately; no composite score is authorized.

## Verification and rollback

Before claiming conformance, add synthetic tests that:

- preserve the submitted `text` across restart at the configured length boundary and just below and above it;
- exercise NUL and other XML-invalid control characters, proving either a safe, content-preserving rendering or an explicit view failure with no silent character loss;
- inject embedding and extraction failures, then verify durable source custody and separate processing/retrieval status;
- keep assistant-originated speech unconfirmed until explicit uptake or an accepted promotion policy, without rewriting its source attribution;
- verify every derived view can be traced to its source and reports partial or failed transformation status; and
- distinguish authorization-based omission from serialization failure and budget truncation without revealing hidden records.

Use synthetic data and record cases, counts, failures, exclusions, resource cost, and evidence location. The current issue bodies provide the initial cases; the design review in #234 must identify the concrete receipt schema and recovery checks. If an implementation violates this policy, disable or withhold the derived behavior while preserving the existing source and custody path. Do not silently fall back to destructive transformation.

No runtime, database, or release-criteria change is authorized by this ADR alone. Update the HM-00B contract and its fixtures through the reviewed implementation work before claiming support.

## Disposition and reconsideration

Ray Swan accepted this policy on 2026-12-17 in #229. The issue remains open for its concrete rendering representation and verification. HM-00E.1 must record how receipts distinguish custody from transformation and indexing outcomes before HM-00E.2 begins. Revisit this decision if the retention, erasure, or transport contract changes, or if evidence shows the source-plus-derived model cannot meet owner control or recovery requirements.
