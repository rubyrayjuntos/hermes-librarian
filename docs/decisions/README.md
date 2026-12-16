# Product and architecture decisions

Start here to resume a decision. The [product vision](../../VISION.md) describes the destination. The [vision tracker](../../VISION_TRACKER.md) records measures and evidence. The [principles](../../PRINCIPLES.md) guide tradeoffs. The [governing specification](../specs/HERMES_MEMORY_SPEC.md) describes the current architecture and [release criteria](../../RELEASE_CRITERIA.md) own release status.

| Decision | Status | Next decision for the maintainer |
|---|---|---|
| [Product identity](../../VISION.md) | Proposed | Adopt a local-first memory backend for developers working across tools, with Hermes Librarian as the first integration. |
| [Evidence and ownership across integrations](../../PRINCIPLES.md#applying-the-principles-across-integrations) | Proposed clarification | Apply the existing seven principles to every interface. |
| [ADR-001 · Independent memory core](ADR-001-independent-memory-core.md) | Proposed | Decide the core boundary and the local MCP exception separately. The core can proceed without the exception. |

## How to keep a decision

When a discussion changes product direction, update the relevant document and this index in the same pull request. Record the owner, decision date, alternatives, evidence, unresolved questions and next action. Link the review or superseding record. Keep private conversations and operational data out of the repository.

The maintainer records acceptance or rejection explicitly. A proposal does not change the governing contract. When accepting a change, update affected specifications in the same review. Preserve superseded reasoning and link forward. Track implementation and verification separately in issues and release evidence.
