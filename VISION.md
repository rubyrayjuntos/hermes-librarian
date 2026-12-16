# A memory core that works across applications

**Product vision · Draft for review · 16 December 2026**

We are building an open-source, local-first memory backend for agents and applications. Our aim is for people to keep control of what their software remembers, even when they change the software they use.

The memory core is the product. Hermes Librarian is its first integration. A Python application, an MCP client or a future interface should be able to use the same memory capabilities without installing Hermes Agent. Each application gets access only to the information its operator has chosen to share.

Our first audience is developers who use several tools on the same long-running project and want to keep their records locally. The first test of value is whether they can switch tools, check the source of a decision and correct it once within an explicitly shared scope.

See the [seven principles](PRINCIPLES.md) and [decision register](docs/decisions/README.md) for how we evaluate changes.

## What continuity should feel like

Imagine a team tells a coding agent, “Use PostgreSQL for this project.” A week later, someone adds, “Use SQLite for the offline demo.” Then a developer opens a different tool and asks which database the project uses.

A useful memory system should preserve the original decision, the exception and the source of each. A tool authorized to read the project’s history should be able to show when the exception applies. If the scope is unclear, the system should surface that uncertainty. A later correction should follow the evidence into every authorized view.

The developer should be able to change tools without reconstructing the project’s history or giving the new tool access to unrelated conversations.

## What belongs in the core

**One set of memory rules.** The core handles persistence, ownership, correction, retrieval and the history of derived information. It returns structured evidence with source references, validity and reasons for selection. An application can use that evidence directly, render it for a person or include it in a model’s context.

**Different ways to participate.** A native plugin can capture turns and request context automatically. An MCP client can request specific operations. A Python application can use the library directly. Each integration must make clear what it captures, what it sends and what it leaves out. Access to a search tool alone cannot guarantee conversational continuity.

**Open interfaces and explicit permissions.** Developers should be able to implement an integration from a documented, versioned contract and test it against shared examples. Connecting an application must never silently grant it access to another application’s history. Sharing is an operator decision.

## What people should be able to ask

| Question | Evidence the system should provide |
|---|---|
| Where did this come from? | The source, speaker or author, time and relevant passage. |
| Was this stated or inferred? | The original assertion or the derivation and supporting sources, with uncertainty made visible. |
| Why did this come back now? | The applicable scope, selection reason and evidence actually delivered to the application. |
| What changed? | Corrections, exceptions and earlier claims that have been superseded. |
| What did forgetting remove? | The records and derived effects removed, plus any remaining limitations. |
| What did this operation cost? | Local computation, model requests, latency and context consumed, with estimates identified. |

We can account for the evidence a host received. Showing that a particular conclusion follows from it requires a further link between the answer and its supporting sources. When that link is missing, the system should say so.

## How we choose what to build

Use the simplest method that meets the requirement. For an explicit correction, that may be a database update with a history record. For semantic similarity, it may be a local embedding model. For ambiguous interpretation, a specialized model may earn a place through a measured improvement.

Default ingestion and retrieval should work without generative model calls. Evaluate added complexity against a simpler baseline on the same examples. Record quality, resource cost, failure cases and effects on provenance. A result showing that a component adds little value is worth sharing.

Contributors can help by providing synthetic cases where memory fails, reproducing measurements, challenging design choices or implementing another integration. A useful test case tells us what the system should remember, what it should withhold and why.

## Where we are and what comes first

The existing product is a Hermes Agent memory provider for a single local operator. The independent core and MCP adapter are proposed work. Known limitations include shared graph influence across owners and residual graph effects after deletion. Until those are resolved, separate trust domains should use separate stores.

The first demonstration of independence is deliberately small. A standalone Python application stores a fact, closes, starts again and retrieves the fact with its original source, without Hermes installed. The Hermes integration must preserve its existing behavior on the same controlled examples. A local MCP experiment can then test whether the contract holds for another client.

We can establish this architecture in one repository using the current database. A new brand, network service, hosted platform and marketplace can wait. The measure of progress is whether a second application can use the same memory rules while the person who owns the information retains control.

## Design references

- [Current architecture and isolation findings](https://github.com/rubyrayjuntos/hermes-librarian/blob/5a649cd7/docs/specs/HERMES_MEMORY_SPEC.md)
- [Proposed MCP integration modes](https://github.com/rubyrayjuntos/hermes-librarian/blob/5a649cd7/docs/superpowers/specs/2026-12-15-harness-agnostic-mcp-design.md)
- [ADR-001](docs/decisions/ADR-001-independent-memory-core.md) — Establishing an Independent Memory Core and Open Integration Architecture (proposed). Defines the migration, compatibility checks and evidence required before launch.
