# Castellan-mem roadmap

[Current direction](#current-direction) · [Outcome map](#outcome-map) · [Vision tracker](VISION_TRACKER.md) · [Governance](GOVERNANCE.md) · [Decision register](docs/decisions/README.md) · [Release criteria](RELEASE_CRITERIA.md)

This is the public plan. Earlier sprint detail (sprint plans, estimates, dates, backlog, earlier open decisions and the honesty log) is kept in the [roadmap history](docs/archive/roadmap-history-through-mvp.md) and is not a current commitment.

## Current direction

**Castellan MVP: accepted.** The maintainer accepted the Castellan MVP on #350/#351 (2026-12-22) at candidate dbfa067, package version 1.9.0 ([RELEASE_CRITERIA.md](RELEASE_CRITERIA.md)).

- **Current as of 2026-12-21.** **Controlling MVP scope (maintainer-approved 2026-12-21):** [#310](https://github.com/rubyrayjuntos/hermes-librarian/issues/310) defines the sprint, MVP-AC-01–11; the [version-controlled contract](docs/reports/Castellan-MVP-Sprint-Contract-Reconciliation.md) and companion inventory/evidence hydrate it. `RELEASE_CRITERIA.md` owns acceptance status. The independent castellan-mem preserves all existing memory functionality (including embedding, ingestion, graph construction, retrieval, packing, evidence rendering, durability, stewardship and optional paths). castellan-api is the thin authorized functional port covering the complete core inventory, not a fixed operation count. Core owns resource, session and turn lifecycle with typed outcome/config/authority contracts. The new Hermes adapter and host cutover are separate post-MVP initiative #353; legacy provider remains operational, and MVP verifies existing memory behavior independently through the API. Host-only registration/translation/placement is deferred; all underlying memory functions remain mandatory. No new integrations, network transport, schema redesign or algorithm changes. This is the approved target, not evidence of implementation or release acceptance. D1–D6 #312–#317 replace #258–#262; #331/#348 define the gate now, D5 inventory first, D3 core extraction and D2 port, D4 standalone functional and benchmark parity, D5 verification, D6 verdict. Visualizer enhancement and OC-MVP-3/4 deferred. Post-MVP prompt optimization/router and breaker telemetry remain proposals; v1.8.0 remains frozen. Dated roadmap sections below are historical forecasts/evidence, not current commitments.

**Now: Castellan-mem 2.0.0 Beta, Sprint AD.** [#378](https://github.com/rubyrayjuntos/hermes-librarian/issues/378) is the sprint contract. Its workstreams:

| Workstream | Issue |
|---|---|
| Verify local remote-embedding compatibility (B-12) | [#388](https://github.com/rubyrayjuntos/hermes-librarian/issues/388) |
| Separate session end from core shutdown (B-17) | [#387](https://github.com/rubyrayjuntos/hermes-librarian/issues/387) |
| Standalone Castellan distribution and release artifacts, including PyPI publishing | [#382](https://github.com/rubyrayjuntos/hermes-librarian/issues/382) |
| Hermes adapter: public API integration and compatibility | [#353](https://github.com/rubyrayjuntos/hermes-librarian/issues/353) |
| Single Castellan CLI and documentation | [#383](https://github.com/rubyrayjuntos/hermes-librarian/issues/383) |
| Product identity and data-preserving migration | [#389](https://github.com/rubyrayjuntos/hermes-librarian/issues/389) |
| Evaluation tooling, tiered CI and final candidate evidence | [#381](https://github.com/rubyrayjuntos/hermes-librarian/issues/381) |

PR checks in Sprint AD follow the decided tiers, and no benchmark runs on a pull request or in the merge queue; one proto-benchmark runs on the final candidate before the Beta release (#378, decision #394). Beta acceptance criteria are in [RELEASE_CRITERIA.md](RELEASE_CRITERIA.md#beta-acceptance-castellan-mem-200). The sprint board is GitHub Project 6.

### Sprints

Two-week sprints; Deliverable is the sprint unit (see [GOVERNANCE.md](GOVERNANCE.md#sprints)). Project 6 is the current sprint board.

| Sprint | Start | End | Deliverables | Release rows in play |
|---|---|---|---|---|
| Sprint 1 (MVP), accepted 2026-12-22 | 2026-12-19 | 2027-01-02 | #312–#317 | MVP-AC-01–11 (#310) |
| Sprint AD (2.0.0 Beta) | see #378 | see #378 | #353, #381, #382, #383, #387, #388, #389 | Beta rows in [RELEASE_CRITERIA.md](RELEASE_CRITERIA.md#beta-acceptance-castellan-mem-200) |

- **Open work, not a priority ranking:** rendering contract work [#229](https://github.com/rubyrayjuntos/hermes-librarian/issues/229) and the design-only custody review [#234](https://github.com/rubyrayjuntos/hermes-librarian/issues/234) must be resolved before related runtime work. The accepted information-fidelity policy is recorded in [#229](https://github.com/rubyrayjuntos/hermes-librarian/issues/229#issuecomment-7795549659).
- **Governance handoff:** use [Ready for implementation](CONTRIBUTING.md#ready-for-implementation) before coding and [Review and closure](CONTRIBUTING.md#review-and-closure) after implementation.
- **Later** — Evaluate purpose-aware extensions and interchangeable implementations. Defer automated prioritization, hosted multi-tenancy and a marketplace. Each needs a separate decision. The only early MCP work allowed is the [isolated experiment](docs/decisions/ADR-001-independent-memory-core.md#accepted-exception-to-release-sequencing).

## Undecided

Ray decides these; this roadmap does not settle them:

- whether the API takes only memory input and output, or also control operations;
- the Python import name of the standalone core;
- whether Castellan uses its own database or shares one (a proposal that it uses its own database is under review in #382);
- who supplies Postgres;
- whether the current hermes-librarian plugin keeps shipping.

The GitHub repository rename has not happened and waits for Ray's separate authorization (#389).

## Core and local service

**Planned for Castellan-mem.** [ADR-003](docs/decisions/ADR-003-identity-and-authority.md) separates the embedded Python interface from a later local service. Preserve [ADR-001 milestone IDs and release gates](docs/decisions/ADR-001-independent-memory-core.md#migration-and-verification).

1. **Embedded core · HM-00C–F.** Open without Hermes. Demonstrate remember, status, flush, close and fresh-process recall in `examples/first_memory.py`. Resolve the source and receipt, retry without duplication and observe zero generative calls. Compare Hermes output and ordered references. Run the [authority checks](VISION_TRACKER.md#authority-checks).
2. **Local service pilot.** After embedded conformance and transport review, start separate application and database containers with one Compose command. Verify no published database port or client database credentials. Compare authorized evidence across both modes. Record paired latency and resource use.
3. **Client and recovery tests.** Give two clients different grants. Revoke one and deny its next operation while preserving the other's access. Replace the application container, then separately restore a backup into an isolated store. Verify source and receipt continuity, deny inherited client access and require explicit reauthorization before recall.

These tests use disposable synthetic data. The pilot grants no additional MCP or production clearance.

### Core work and decision points

[Reconciliation #224](https://github.com/rubyrayjuntos/hermes-librarian/issues/224) records the sequence below. Work IDs subdivide ADR-001 without changing release criteria. A proposal needs a recorded review decision before implementation.

| Work | Disposition | Required evidence |
|---|---|---|
| HM-00C | [#220](https://github.com/rubyrayjuntos/hermes-librarian/issues/220) implemented by [#222](https://github.com/rubyrayjuntos/hermes-librarian/pull/222) | Embedded open and close only. Investigate cancellation in #230 and migration guidance in #231. |
| HM-00D.1 | [#223](https://github.com/rubyrayjuntos/hermes-librarian/pull/223) merged as `7fb854c` (final baseline revision `f39318d`). [#225](https://github.com/rubyrayjuntos/hermes-librarian/issues/225) is the retrospective register. | Review compatibility fixtures, known defects and unverified candidates separately. HM-00D.2 (actual parity) stays open. |
| HM-00E.1 | [#234](https://github.com/rubyrayjuntos/hermes-librarian/issues/234) is a design-only review. It authorizes no runtime work and no release clearance. | Agree on commits, scoped replay, receipt recovery and failure disclosure before any coding. |
| HM-00E.2–4 | Proposed after review | E.2 remember/status, E.3 authorized get/recall, E.4 flush and restart demonstration. Test distinct keys with identical text and same-key retries. These split the combined HM-00C–F item 1 for tracking; item 1 keeps its wording and scope. |
| HM-00D.2 and HM-00F | Proposed after baseline and core operations | Compare old and new Hermes bytes, then ordered authorized references across clients. Preserve the L0 public fallback while carrying per-request outcomes to the adapter. |

#### Evidence labels

Each item is labeled by what the evidence supports. A label is not a priority.

| Item | Label | Basis |
|---|---|---|
| [#119](https://github.com/rubyrayjuntos/hermes-librarian/issues/119) queue loss | Confirmed defect | Deterministic reproduction pins the current drop; strict invariant fails for the stated reason; timing-dependent integration reproduction exists. |
| [#226](https://github.com/rubyrayjuntos/hermes-librarian/issues/226) shutdown skips pool close | Observed; defect candidate | Forced branch reproduces the skipped close. The production race rate came from a manual probe that is not retained. |
| Shutdown warning causes (never-awaited, unraisable, unfinished count) | Hypothesis | Named in [#226](https://github.com/rubyrayjuntos/hermes-librarian/issues/226). No retained reproducer. |
| [#227](https://github.com/rubyrayjuntos/hermes-librarian/issues/227) outbox failure visibility | Unverified hypothesis | Code reading only. |
| [#228](https://github.com/rubyrayjuntos/hermes-librarian/issues/228) concurrent duplicate inserts | Unverified hypothesis | Code reading only. |
| [#229](https://github.com/rubyrayjuntos/hermes-librarian/issues/229) XML-invalid characters | Observed; decision pending | Raw U+0000 and U+0001 are emitted by the renderer. The contract is undecided. |
| [#230](https://github.com/rubyrayjuntos/hermes-librarian/issues/230) cancelled open cleanup | Unmeasured | Residual named in the lifecycle limits. |
| [#231](https://github.com/rubyrayjuntos/hermes-librarian/issues/231) migration guidance | Observed documentation drift | CONTRIBUTING.md names V26; migrations run through V29. |

Keep [#119](https://github.com/rubyrayjuntos/hermes-librarian/issues/119) as the queue-loss record. P0 is the priority stated in the #224 reconciliation; the #119 body does not state a priority. Follow the shutdown defect candidate in [#226](https://github.com/rubyrayjuntos/hermes-librarian/issues/226) (P1 per its body), outbox and duplicate investigations in [#227](https://github.com/rubyrayjuntos/hermes-librarian/issues/227) and [#228](https://github.com/rubyrayjuntos/hermes-librarian/issues/228), and rendering semantics in [#229](https://github.com/rubyrayjuntos/hermes-librarian/issues/229). Review the PR template, readiness and property policy in [#232](https://github.com/rubyrayjuntos/hermes-librarian/issues/232) before the shadow-mode trial in [#233](https://github.com/rubyrayjuntos/hermes-librarian/issues/233). No automatic promotion to required checks.

## Outcome map

Start each new feature with a [vision outcome](VISION.md#what-people-should-be-able-to-count-on). Use the [tracker](VISION_TRACKER.md) to identify the performance gap or missing measurement. Choose a roadmap objective below before defining implementation work. These proposed work IDs group related tasks. The [governing specification](docs/specs/HERMES_MEMORY_SPEC.md) defines the MCP boundary.

| Objective | KPIs | First evidence to seek | Related work |
|---|---|---|---|
| Make knowledge portable | K1, K2, K3 | Restart a standalone client, then compare authorized evidence after switching tools. | [ADR-001](docs/decisions/ADR-001-independent-memory-core.md), HM-00C–G |
| Protect ownership and forgetting | K4, K5 | Reproduce graph influence and compare deletion with a clean rebuild. | HM-03–05, [profile scope](https://github.com/rubyrayjuntos/hermes-librarian/issues/9) |
| Explain delivered evidence | K6, K7 | Reconstruct a delivered passage and report gaps in capture. | HM-06–08 |
| Spend computation deliberately | K8 | Measure default calls and compare quality and cost with individual retrieval components disabled. | HM-09–11, [ablation](https://github.com/rubyrayjuntos/hermes-librarian/issues/41) |
| Preserve meaning in context | K9 | Distinguish a temporary exception from a permanent change. | HM-12–13 |
| Support interchangeable extensions | K10 | Run two implementations against one contract. | HM-14 |

For each memory behavior change, pair the intended KPI gain with a [stewardship check](docs/evals/guardian-baselines.md). Identify one action the system should take and one it should decline. Preserve both findings in the issue and tracker.

For example, a request to carry a project exception into a second editor starts with freedom to change tools. K3 measures whether the exception and sources survive. The portability objective leads to a fixture that writes a project default and a demo exception in one client, then checks both scopes in another. The issue records the expected evidence, and the resulting PR links the measured outcome back to K3.

## How to use this file

- Only Ray reorders workstreams, changes sprint scope or changes exit criteria. An agent may propose a change in the PR body and does not apply it.
- Every reported number cites its source file; otherwise write not run or unknown.
- The linked GitHub issue owns scope, dependencies, acceptance checks and evidence; this file owns sequencing and release intent. [RELEASE_CRITERIA.md](RELEASE_CRITERIA.md) is the only Open/Met table.
- Tests first (RED then GREEN). Red CI blocks merge.

For the issue handoff, follow [Ready for implementation](CONTRIBUTING.md#ready-for-implementation) and [Review and closure](CONTRIBUTING.md#review-and-closure).

## Horizons

Three horizons sit on top of the sprints. They do not move a date, drop an item, or change a must-be-green cell in the date table.

**I — The product.** A useful core one person can install and trust. Sprint 0, the visualizer page (item V), and the core accuracy track through v1.6.0 (items 3 and 5–8). Optional modules stay off. The principles are [PRINCIPLES.md](PRINCIPLES.md).

**II — The platform.** The contract other people build on, without editing the core: the module manifest, the extension interface, one small reference module, the eval harness, and contributor docs. That is Sprint 1 (items 1, 2, and 4). The reference module is item 1's fixture, documented so someone can copy it. Contributor onboarding is item 4, not a note that waits until after the sprint. The field list is [the manifest contract](docs/superpowers/specs/2026-12-04-module-manifest-contract.md). The harness records the accessibility metrics; the table in [docs/evals/accessibility-and-efficiency.md](docs/evals/accessibility-and-efficiency.md) records each figure with its source file, and a metric with no file stays not measured yet.

**III — The ecosystem.** Modules and maintainers who are not this repository. No sprint and no date. It starts only after the readiness rule. Items 9–12 stay this repository's optional track. They are not handed to outside maintainers by this section.

## Readiness

Before this project actively recruits contributors, all three of these exist:

1. A useful core (Horizon I). The v1.0.2 install path is the minimum a new person can run.
2. A stable documented module contract. The contract document is the spec above. Stable means the Sprint 1 loader reads it, not only that the spec is merged.
3. A reproducible eval (item 2's harness). A plan is not a run.

Writing [PRINCIPLES.md](PRINCIPLES.md), the contract, or this file is not recruiting. Issues and GitHub Discussions stay open. Asking people to build modules waits until the three lines above are true.

## Success milestones

**Goals, not forecasts.** Nothing in this list is a date or a promise. The sprint table is the calendar. These are how we will know the platform worked.

- **Headline.** The first module built outside this repository installs, migrates, disables, and removes through the manifest, with no change to core code.
- A new contributor follows CONTRIBUTING and the manifest contract and opens a pull request that only adds a module.
- The zero-extra-LLM-calls baseline, and one optional module, each have a cited file on the reference hardware. A machine that was not run is **not measured yet** in that file.
- The installer and the visualizer show resource and data-exposure text taken from the module manifest, not from a hardcoded claim.
