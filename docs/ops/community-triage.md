# Community triage and repository maintenance

[Governance](../../GOVERNANCE.md) · [Issues](https://github.com/rubyrayjuntos/hermes-librarian/issues) · [Milestones](https://github.com/rubyrayjuntos/hermes-librarian/milestones) · [Projects](https://github.com/rubyrayjuntos/hermes-librarian/projects)

## Manual triage

Search for duplicates before creating work. Use one canonical issue for execution, with cross-links to related cases. Preserve existing labels used by workflows. Use GitHub’s existing `good first issue` for bounded tasks with accessible verification and `help wanted` for broader help. A first contribution should never require credentials, real memory data or changes to branch protection.

| Priority | Use when |
|---|---|
| P0 | Confirmed data loss, privacy failure, erasure defect or blocked installation requires immediate action. |
| P1 | The change advances the current objective or supplies evidence needed for a decision. |
| P2 | Planned improvement with dependencies or an experiment to run first. |
| P3 | Exploratory work awaiting a demonstrated need. |

Classify every issue at triage (defect / missing requirement / ambiguous / doc drift / feature / investigation) and set its trace fields or record a KPI exemption, per [governance](../../GOVERNANCE.md). Explain priority in the issue. Use impact, affected scope, reversibility, available evidence and dependencies. When evidence is missing, prioritize the investigation separately. Do not rank requests automatically.

## GitHub configuration checklist

This describes the intended configuration. Verify live settings before creating anything. Reuse equivalent fields and labels. Until a board is available, keep status and next action in the canonical issue.

- Use one priority field (P0–P3), existing bug, enhancement and documentation labels, and area labels for integrity, provenance, retrieval, compute, evaluation, modules and installation. Add an evidence label only when it helps find work awaiting reproduction, a benchmark, an ablation or human review.
- Link a public **Hermes Librarian Roadmap** project. Use Inbox → Needs definition → Ready → In progress → Review → Verification → Done. Deferred items need a reason and a reconsideration condition.
- Create views for active work by status, roadmap by milestone, community tasks by contributor labels and verification by evidence needed. Test that one sample item appears in the correct views and links to its original issue.
- Use outcome milestones for repository foundation, memory integrity, inspectable recall, compute and evaluation, and modular memory. Reserve version assignments for confirmed release scope.
- Keep design discussion, synthetic evaluation cases, usage questions and integration showcases easy to find in Discussions. Reuse existing categories. Remove secrets and personal content before posting.

## Reconciliation starting points

| Work | Check before changing status |
|---|---|
| [Profile identity #9](https://github.com/rubyrayjuntos/hermes-librarian/issues/9) and [scope #14](https://github.com/rubyrayjuntos/hermes-librarian/issues/14) | Compare active retrieval and the inspector separately against [the isolation matrix](../specs/HERMES_MEMORY_SPEC.md#11-isolation-matrix-and-trust-boundary). |
| [Promotion #21](https://github.com/rubyrayjuntos/hermes-librarian/issues/21), [CLI #28](https://github.com/rubyrayjuntos/hermes-librarian/issues/28) and [upgrade docs #194](https://github.com/rubyrayjuntos/hermes-librarian/issues/194) | Record the promotion decision, test the lifecycle and check documented upgrade steps independently. |
| [Ablation #41](https://github.com/rubyrayjuntos/hermes-librarian/issues/41) and [graph construction #72](https://github.com/rubyrayjuntos/hermes-librarian/issues/72) | Separate retrieval benefit from edge construction. Require a paired comparison before claiming a gain. |
| [Batch size #107](https://github.com/rubyrayjuntos/hermes-librarian/issues/107) and [runbook #193](https://github.com/rubyrayjuntos/hermes-librarian/issues/193) | Check cross-turn attribution and verify span defaults against the evaluated revision. |
| [Write loss #119](https://github.com/rubyrayjuntos/hermes-librarian/issues/119) | Reconcile unique inputs, durable writes, pending retries and explicit failures under pressure. |

Keep the [roadmap](../../ROADMAP.md) as the planning index. Preserve its sprint anchors, historical experiments and agent precautions during any later file moves. Check inbound links and keep redirects. For release audits extract IDs and requirement text directly from the [binding table](../../RELEASE_CRITERIA.md), then put interpretations in separate fields.
