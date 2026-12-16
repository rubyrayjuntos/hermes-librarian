# How Hermes Librarian makes decisions

Ray Swan maintains the project, sets priorities, accepts architecture decisions and merges releases and pull requests. Contributors can propose changes, reproduce results and challenge decisions with new evidence. See the [code of conduct](CODE_OF_CONDUCT.md) and use the [private reporting process](SECURITY.md) for security concerns.

## Where to start

| If you want to… | Start here |
|---|---|
| Understand the direction | [Vision](VISION.md) and [principles](PRINCIPLES.md) |
| Find an unmet need | [Vision tracker](VISION_TRACKER.md) and [roadmap outcomes](ROADMAP.md#outcome-map) |
| Discuss a design or share a synthetic memory scenario | [Discussions](https://github.com/rubyrayjuntos/hermes-librarian/discussions) |
| Report a defect or propose a feature | [Search existing issues](https://github.com/rubyrayjuntos/hermes-librarian/issues) before [opening one](https://github.com/rubyrayjuntos/hermes-librarian/issues/new/choose) |
| Understand a tradeoff or challenge it | [Decision register](docs/decisions/README.md) and [ADR template](docs/decisions/TEMPLATE.md) |
| Verify a shipping claim | [Release criteria](RELEASE_CRITERIA.md), [evaluations](docs/evals/README.md) and [changelog](CHANGELOG.md) |

## How a request becomes work

1. **Describe the problem.** Use a fictional example. For a feature, connect the expected benefit to a vision outcome, KPI and roadmap objective. Maintainers help with missing mappings. Bugs can enter directly.
2. **Triage manually.** The maintainer links duplicates, checks existing commitments and records a reason for priority or deferral. A feature request creates no automatic score, commitment or release assignment.
3. **Define readiness.** Record the scope, dependencies, acceptance checks and evidence location in the issue. For a memory change include both an allowed and a prohibited case. Changes to public contracts, ownership, data exposure or release policy need an explicit decision record.
4. **Review the evidence.** Use the [contribution guide](CONTRIBUTING.md) and [definition of done](DEFINITION_OF_DONE.md). A reviewer checks the original requirement against the result, including failures and exclusions. Link the revision and reproducible evidence. Unverified work stays visible.
5. **Close the loop.** Record the disposition in the issue. Update the tracker for measured changes, the decision register for changed direction and the changelog for shipped behavior. A merged design establishes intent. Implementation and release each need their own evidence.

## Review depth

| Change | Evidence to supply |
|---|---|
| Documentation | Check links, terminology and agreement with authoritative sources. |
| Behavior | Provide a reproducible fixture, regression tests and recovery steps. For scope or deletion changes, check unauthorized access and residual influence independently. |
| Retrieval or compute default | Compare matched baseline and candidate runs. Include resource costs, simpler alternatives, regressions and [stewardship checks](docs/evals/guardian-baselines.md). Keep experiments off by default until reviewed. |
| Release | Follow [RELEASING.md](RELEASING.md). Report actual CI outcomes and required human evidence. Never infer a release from version strings. |

These are review responsibilities. Automated checks are defined in the workflows. Only [RELEASE_CRITERIA.md](RELEASE_CRITERIA.md) records binding gate status.

## Continuity

Use the [maintainer guide](docs/ops/community-triage.md) for priority, workflow and project views. When revisiting a decision, link the earlier record, the new evidence and the replacement. Preserve minority concerns and unresolved risks without publishing private conversations.
