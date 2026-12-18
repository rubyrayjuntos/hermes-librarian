# Memory that stays with its owner

## Vision statement

People should be able to change applications, agents and models without losing the knowledge they have built or surrendering control of it.

Our aim is an open, local-first memory core that lets people carry knowledge across tools, trace it to its sources and correct it wherever it is used. Developers should be able to build on that core with the simplest computation that serves the task.

## A trustworthy guardian of memory

People should be able to trust a memory system with the limits of what they tell it. A fact may be accurate, relevant and still inappropriate to keep or share. A careful system honors those boundaries, makes uncertainty visible and gives people a practical way to correct its mistakes.

We judge progress by how well the system serves its owner and how responsibly it handles what the owner entrusts to it. Speed, efficiency and simple design matter alongside restraint, transparency and recovery when something goes wrong.

## What continuity should feel like

Imagine a team tells a coding agent, “Use PostgreSQL for this project.” A week later, someone adds, “Use SQLite for the offline demo.” Then a developer opens a different tool and asks which database the project uses.

A useful memory system should preserve the original decision, the exception and the source of each. A tool authorized to read the project’s history should be able to show when the exception applies. If the scope is unclear, the system should surface that uncertainty. A later correction should follow the evidence into every authorized view.

The developer should be able to change tools without reconstructing the project’s history or giving the new tool access to unrelated conversations.

## What people should be able to count on

1. **V1 · Freedom to change tools.** Applications can use memory independently, exchange evidence through an open contract and preserve decisions across sessions.
2. **V2 · Control over information.** Owners choose what to share and can verify what remains after forgetting.
3. **V3 · Understandable evidence.** People can see where information came from, why it was selected and where interpretation begins. If an answer cannot be traced to its evidence, that limit is visible.
4. **V4 · Memory that respects context.** A temporary exception, a durable preference and a project decision keep their distinct scope and meaning.
5. **V5 · Proportionate computation.** People can understand the cost of an operation and use essential memory functions without paying for unnecessary inference.
6. **V6 · Room to contribute.** Developers can extend memory through documented interfaces and demonstrate the value of a change with reproducible examples.

[Vision tracker](VISION_TRACKER.md) · [Principles](PRINCIPLES.md) · [Roadmap](ROADMAP.md) · [Decision register](docs/decisions/README.md)
