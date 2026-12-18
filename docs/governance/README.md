# Governance and release decisions

Start with the question you need to answer. Each link points to the maintained record.

| Question | Record |
| --- | --- |
| What outcome matters? | [Vision](../../VISION.md) and [KPI definitions](../../VISION_TRACKER.md) |
| Which commitment does this support? | [Roadmap](../../ROADMAP.md) and [decisions](../decisions/README.md) |
| How do we review a request? | [Governance](../../GOVERNANCE.md) and [community triage](../ops/community-triage.md) |
| What qualifies for Beta? | [Release criteria](../../RELEASE_CRITERIA.md#beta-entry-bar) and [Definition of Done](../../DEFINITION_OF_DONE.md) |
| What needs attention now? | [MVP board](https://github.com/users/rubyrayjuntos/projects/6/views/2) and [specification reviews](https://github.com/users/rubyrayjuntos/projects/6/views/6) |

## From request to release

1. Choose the native type based on the result. Feature proposes a capability. Bug describes a failure. Task delivers one piece of work. Spec defines a contract. Governance records a decision. Deliverable owns a milestone outcome.
2. During review, confirm the primary KPI from the form. Set KPI Alignment, Spec ID and Spec / Doc URL in Project 6 where applicable. The issue form records these answers in the issue body. A maintainer confirms the mapping. Keep secondary outcomes in the decision record. Leave cross-cutting audits unassigned.
3. Create a sub-issue when someone can independently complete and verify a piece of work. Leave acceptance checks on the parent. Related ideas stay in the backlog until separately accepted.
4. For a decision, lead with the question, recommendation and evidence link. Record acceptance or identify the gap and revisit condition. Mark Spec status Approved only after an explicit decision.
5. The milestone tracks work. Review every applicable release criterion at the candidate commit before approving a release.

## Publication boundary

This repository is public. Keep secrets and private memory records out of every directory. Before retiring the Wiki, inventory its pages, migrate current guides under `docs/public/`, reconcile duplicates with the documentation map, and verify inbound links. Keep historical decisions and evidence in version control. If Pages is enabled later, publish only reviewed output generated from the public guides.
