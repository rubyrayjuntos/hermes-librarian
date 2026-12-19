# Product and architecture decisions

Start here to resume a decision. The [product vision](../../VISION.md) describes the destination. The [vision tracker](../../VISION_TRACKER.md) records measures and evidence. The [principles](../../PRINCIPLES.md) guide tradeoffs. The [governing specification](../specs/HERMES_MEMORY_SPEC.md) describes the current architecture and [release criteria](../../RELEASE_CRITERIA.md) own release status.

Ray Swan accepted the following decisions on 16 December 2026 in [PR #216](https://github.com/rubyrayjuntos/hermes-librarian/pull/216). These decisions establish direction. Delivery requires separate evidence.

| Decision | Status | Next action |
|---|---|---|
| [Product identity](../../VISION.md) | Accepted | Demonstrate continuity across tools with Hermes as the first integration. |
| [Principles](../../PRINCIPLES.md) and [tracker](../../VISION_TRACKER.md) | Accepted | Record paired performance and stewardship evidence. Keep unmeasured results explicit. |
| [ADR-001](ADR-001-independent-memory-core.md) | Accepted | Define the independent Python contract and verify Hermes parity. |
| [Early MCP experiment](ADR-001-independent-memory-core.md#accepted-exception-to-release-sequencing) | Limited approval | Test only with synthetic data and isolated local storage under §§7 and 10. |
| [Community governance](../../GOVERNANCE.md) | Adopted | Triage manually. Automated feature ranking is deferred. |

## Memory custody

Ray Swan accepted [ADR-002](ADR-002-memory-custody.md) as design direction on 16 December 2026 in [PR #217](https://github.com/rubyrayjuntos/hermes-librarian/pull/217). The exchange draft and runtime verification remain distinct. Resolve receipt retention before enabling deletion.

Use the [ADR template](TEMPLATE.md) for the next architectural decision.

## Ownership and access

[ADR-003](ADR-003-identity-and-authority.md) records the accepted embedded and standalone trust boundaries. Implementation and verification remain pending.

## Information fidelity

Ray Swan accepted [ADR-004](ADR-004-information-fidelity.md) on 17 December 2026. Preserve submitted source within its authorized retention period; transformations remain attributable derived work with explicit status. Define receipt fields and rendering behavior in [#229](https://github.com/rubyrayjuntos/hermes-librarian/issues/229) and [HM-00E.1 #234](https://github.com/rubyrayjuntos/hermes-librarian/issues/234) before runtime implementation.

## Spec ecosystem

[ADR-005](ADR-005-spec-fragments-generated-views.md) proposes ticket-sized
spec fragments under `docs/specs/fragments/` with generated index/matrix
views and machine-readable currency checks, replacing manual reconciliation
between issues and monolith specs. Status: proposed 2026-12-19, tracked in
[#289](https://github.com/rubyrayjuntos/hermes-librarian/issues/289);
maintainer acceptance pending.

## How to keep a decision

When a discussion changes product direction, update the relevant document and this index in the same pull request. Record the owner, decision date, alternatives, evidence, unresolved questions and next action. Link the review or superseding record. Keep private conversations and operational data out of the repository.

The maintainer records acceptance or rejection explicitly. A proposal does not change the governing contract. When accepting a change, update affected specifications in the same review. Preserve superseded reasoning and link forward. Track implementation and verification separately in issues and release evidence.
