# How Hermes Librarian makes decisions

Ray Swan maintains the project, sets priorities, accepts architecture decisions and merges releases and pull requests. Contributors can propose changes, reproduce results and challenge decisions with new evidence. See the [code of conduct](CODE_OF_CONDUCT.md) and use the [private reporting process](SECURITY.md) for security concerns.

## Authority stack and traceability

Every piece of work traces back to the vision through one chain:

**Vision outcome (V1–V6) → KPI (K1–K10) → roadmap objective → requirement or
release-criteria ID → Deliverable/Task issue → PR evidence → tracker, criteria
and roadmap updates.**

| Layer | Controlling document | Owns | Does not own |
|---|---|---|---|
| Why | [VISION.md](VISION.md), [PRINCIPLES.md](PRINCIPLES.md) | Outcomes V1–V6 and tradeoff rules | Current behavior or release status |
| How well | [VISION_TRACKER.md](VISION_TRACKER.md) | KPI definitions, targets, observed values, measurement log | Release gates |
| What next | [ROADMAP.md](ROADMAP.md), decision register (`docs/decisions/`) | Objectives, sequencing, accepted decisions (ADRs) | Open/Met status |
| What must be true | Governing spec NOW contracts, [RELEASE_CRITERIA.md](RELEASE_CRITERIA.md), [DEFINITION_OF_DONE.md](DEFINITION_OF_DONE.md) | Current contracts, the only Open/Met table, evidence levels | Vision or priority |
| Work and evidence | Issues, pull requests, `docs/evals/`, `docs/reports/` | Scope, dependencies, acceptance, artifacts | Redefining any layer above |

`main` plus tests describe what the machine currently does; the vision
describes where it is going. When documents disagree, the layer that owns the
question wins, and the disagreement is filed as doc drift (below) rather than
resolved by whichever file was read first. A project board tracks delivery; it
never overrides these documents. Archived and working-note documents
(`docs/archive/`, `docs/superpowers/`) are non-authoritative, and the wiki
carries human how-tos only — binding status lives in the repository.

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

1. **Describe the problem.** Use a fictional example. For a feature, connect the expected benefit to a vision outcome, KPI and roadmap objective. Maintainers help with missing mappings. Bugs can enter directly, but triage still classifies them (step 2).
2. **Classify and triage manually.** Every issue gets one classification, recorded in a comment with its trace fields (Spec ID, Spec URL, Primary KPI) or a documented exemption:

   | Classification | Test | Route |
   |---|---|---|
   | Defect | Observed behavior violates an accepted requirement, spec contract or release-criteria row | Link the requirement ID, affected KPI and release row; regression test required. If it touches a Met row, that row is re-reviewed, not left silently Met. |
   | Missing requirement | No accepted requirement covers the behavior | Spec/Governance issue and an ADR or spec amendment **before** implementation; Tasks spawn from the recorded decision. |
   | Ambiguous or conflicting requirement | A requirement exists but does not settle the case, or documents disagree on intent | Decision issue first; update the controlling document, then the work. |
   | Doc drift | Documentation and code disagree about current behavior | Decide which is intended; fix the other. Verified-wrong claims also land in `docs/CORRECTIONS.md`. |
   | Feature | New capability within the vision | Vision outcome → KPI → roadmap objective, ranked by the rubric below. |
   | Investigation | Cause or requirement status unknown | Carries an evidence label (hypothesis / observed / confirmed) and exits by reclassifying into one of the above. |

   The maintainer links duplicates, checks existing commitments, records
   explicit in-scope/out-of-scope decisions for adjacent issues touching a
   release gate, and records a reason for priority or deferral. A feature
   request creates no automatic score, commitment or release assignment.
   Ranking is manual, against: KPI gap, gate-blocking, stewardship risk,
   evidence confidence, and effort/dependencies — with the P0–P3 priority
   definitions in the [maintainer guide](docs/ops/community-triage.md).
   Pure doc-drift fixes, governance work and the release-gate Deliverable are
   exempt from Primary KPI; the exemption is recorded on the issue instead of
   forcing a KPI that means nothing.
3. **Define readiness.** Record the scope, dependencies, acceptance checks and evidence location in the issue. A Deliverable is decomposed into Task sub-issues — one per acceptance checklist item — before it leaves Backlog, so board progress is visible as sub-issue completion rather than checkboxes. For a memory change include both an allowed and a prohibited case. Changes to public contracts, ownership, data exposure or release policy need an explicit decision record.
4. **Review the evidence.** Use the [contribution guide](CONTRIBUTING.md) and [definition of done](DEFINITION_OF_DONE.md). A reviewer checks the original requirement against the result, including failures and exclusions. Link the revision and reproducible evidence. Unverified work stays visible.
5. **Close the loop.** Record the disposition in the issue. Update the tracker for measured changes, the decision register for changed direction and the changelog for shipped behavior. A merged design establishes intent. Implementation and release each need their own evidence.

## Spec fragments and generated views

Specifications are authored as ticket-sized fragments, one contract per file
under `docs/specs/fragments/<SPEC-ID>.md`, with trace frontmatter (vision
outcome, Primary KPI, roadmap objective, status, linked issues, release
rows, supersession). The spawning issue carries scope, acceptance and
evidence and links to the fragment through its Spec ID/Spec URL fields; the
fragment links back. Neither duplicates the other, and a missing-requirement
spawn creates the fragment stub with the Spec issue.

Readers never assemble a feature's specification by clicking through
issues: `scripts/spec_index.py` generates the spec index and traceability
matrix from fragment frontmatter, and generated views are never hand-edited.
Currency is checked, not remembered: `--check` validates frontmatter, ID
uniqueness, supersession and links, and `--check --json` emits a
machine-readable anomaly report for CI and repo-traversing agents. Checks
run in shadow mode until the maintainer promotes them to gates. A change to
governed behavior touches its fragment in the same PR or declares no
contract change. Migration from monolith specs is incremental: sections are
carved into fragments when a ticket touches them, replaced by a pointer,
never kept as a second copy. See
[ADR-005](docs/decisions/ADR-005-spec-fragments-generated-views.md) and
issue #289.

## Keeping controlling documents current

Controlling documents (vision, tracker, roadmap, governance, spec, release
criteria, definition of done, ADRs) carry an owner, a status, and a
last-verified date or revision, and name their review trigger — the event
that makes them stale. A pull request that changes behavior, scope, a gate or
a decision reconciles every controlling document it touches in the same PR, or
files the follow-up issue before merge. Currency is also checked on a
recurring reconciliation pass: open issues missing trace fields, roadmap
current-direction date, tracker measurements, criteria snapshot age, and
links/anchors. Until automated link and ID-reference checks land (shadow mode
first, per [PR validation](docs/ops/pr-validation.md)), that pass is manual
and its findings are filed as classified issues, not fixed silently.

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
