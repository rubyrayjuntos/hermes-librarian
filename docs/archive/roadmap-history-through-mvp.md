# Roadmap history through the accepted Castellan MVP

Archived copy of ROADMAP.md as it stood on main at cad2703 (2026-12-23), kept for its earlier
sprint plans, estimates, dates, backlog, open decisions and honesty log. It is not the current
plan. The current plan is [ROADMAP.md](../../ROADMAP.md); binding status is in
[RELEASE_CRITERIA.md](../../RELEASE_CRITERIA.md).

---

# Hermes Librarian roadmap

[Outcome map](#outcome-map) · [Vision tracker](../../VISION_TRACKER.md) · [Governance](../../GOVERNANCE.md) · [Decision register](../decisions/README.md)

## Current direction

- **Current as of 2026-12-21.** **Controlling MVP scope (maintainer-approved 2026-12-21):** [#310](https://github.com/rubyrayjuntos/hermes-librarian/issues/310) defines the sprint, MVP-AC-01–11; the [version-controlled contract](../reports/Castellan-MVP-Sprint-Contract-Reconciliation.md) and companion inventory/evidence hydrate it. `RELEASE_CRITERIA.md` owns acceptance status. The independent castellan-mem preserves all existing memory functionality (including embedding, ingestion, graph construction, retrieval, packing, evidence rendering, durability, stewardship and optional paths). castellan-api is the thin authorized functional port covering the complete core inventory, not a fixed operation count. Core owns resource, session and turn lifecycle with typed outcome/config/authority contracts. The new Hermes adapter and host cutover are separate post-MVP initiative #353; legacy provider remains operational, and MVP verifies existing memory behavior independently through the API. Host-only registration/translation/placement is deferred; all underlying memory functions remain mandatory. No new integrations, network transport, schema redesign or algorithm changes. This is the approved target, not evidence of implementation or release acceptance. D1–D6 #312–#317 replace #258–#262; #331/#348 define the gate now, D5 inventory first, D3 core extraction and D2 port, D4 standalone functional and benchmark parity, D5 verification, D6 verdict. Visualizer enhancement and OC-MVP-3/4 deferred. Post-MVP prompt optimization/router and breaker telemetry remain proposals; v1.8.0 remains frozen. Dated roadmap sections below are historical forecasts/evidence, not current commitments.

### Sprints

Two-week sprints; Deliverable is the sprint unit (see
[GOVERNANCE.md](../../GOVERNANCE.md#sprints)). Project 6 is the current sprint
board.

| Sprint | Start | End | Deliverables | Release rows in play |
|---|---|---|---|---|
| Sprint 1 (MVP) | 2026-12-19 | 2027-01-02 | #312–#317 | MVP-AC-01–11 (#310); D6 #317 at one candidate SHA |

- **Open work, not a priority ranking:** rendering contract work [#229](https://github.com/rubyrayjuntos/hermes-librarian/issues/229) and the design-only custody review [#234](https://github.com/rubyrayjuntos/hermes-librarian/issues/234) must be resolved before related runtime work. The accepted information-fidelity policy is recorded in [#229](https://github.com/rubyrayjuntos/hermes-librarian/issues/229#issuecomment-7795549659).
- **Governance handoff:** use [Ready for implementation](../../CONTRIBUTING.md#ready-for-implementation) before coding and [Review and closure](../../CONTRIBUTING.md#review-and-closure) after implementation. These were added in [PR #237](https://github.com/rubyrayjuntos/hermes-librarian/pull/237). [#233](https://github.com/rubyrayjuntos/hermes-librarian/issues/233) remains advisory shadow-mode work; enforcement needs a separate review and decision.
- **Next, after those gates** — Demonstrate standalone persistence and evidence-backed recall. Measure efficiency and responsible handling together. The only early MCP work allowed is the [isolated experiment](../decisions/ADR-001-independent-memory-core.md#accepted-exception-to-release-sequencing).
- **Later** — Evaluate purpose-aware extensions and interchangeable implementations. Defer automated prioritization, hosted multi-tenancy and a marketplace. Each needs a separate decision.

Use these outcomes for new work. The detailed sprint plans below retain earlier estimates and evidence, but do not establish current release dates. Confirm release scope before assigning a version.

This is the public plan and the file dev agents work from. `main` stays a working plugin. Features ship as release updates. New behavior merges turned off until its own benchmark says to turn it on.

Rules for agents working on the maintainer's machine (contributors can skip this paragraph): the maintainer's installed DB is `hermes_memory_installed` on 5452. Make no writes there without a fresh `pg_dump -Fc` into `~/hermes-memory-backups/` and the maintainer's explicit yes after you've shown the counts. Never touch 5450. Evals run only on `*_eval` databases. Print no secrets. Agent workflow, branch rules and PR approval are governed by [GOVERNANCE.md](../../GOVERNANCE.md) and [CONTRIBUTING.md](../../CONTRIBUTING.md), not by this roadmap.

Also: tests first (RED then GREEN). Migrations take the next free V number (on 2026-12-03 the highest file in `sql/migrations/` is `V24`; V4 and V5 were never used; re-check `ls sql/migrations` at merge). Every reported number cites its source file, otherwise write `not run` or `unknown`. Red CI blocks merge.

Agents work on throwaway branches and open PRs composed of Deliverables; the maintainer approves against the release criteria issue, and merging purges the head branch (see [GOVERNANCE.md](../../GOVERNANCE.md#sprints)).

The version in `pyproject.toml` on `main` at the v1.0.1 tag is `1.0.1`. Sprint tags below start from that. They are the intended next tags, not tags that exist.

## Core and local service

**Planned for Castellan-mem.** [ADR-003](../decisions/ADR-003-identity-and-authority.md) separates the embedded Python interface from a later local service. Preserve [ADR-001 milestone IDs and release gates](../decisions/ADR-001-independent-memory-core.md#migration-and-verification).

1. **Embedded core · HM-00C–F.** Open without Hermes. Demonstrate remember, status, flush, close and fresh-process recall in `examples/first_memory.py`. Resolve the source and receipt, retry without duplication and observe zero generative calls. Compare Hermes output and ordered references. Run the [authority checks](../../VISION_TRACKER.md#authority-checks).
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

Start each new feature with a [vision outcome](../../VISION.md#what-people-should-be-able-to-count-on). Use the [tracker](../../VISION_TRACKER.md) to identify the performance gap or missing measurement. Choose a roadmap objective below before defining implementation work. These proposed work IDs group related tasks. The [governing specification](../specs/HERMES_MEMORY_SPEC.md) defines the MCP boundary.

| Objective | KPIs | First evidence to seek | Related work |
|---|---|---|---|
| Make knowledge portable | K1, K2, K3 | Restart a standalone client, then compare authorized evidence after switching tools. | [ADR-001](../decisions/ADR-001-independent-memory-core.md), HM-00C–G |
| Protect ownership and forgetting | K4, K5 | Reproduce graph influence and compare deletion with a clean rebuild. | HM-03–05, [profile scope](https://github.com/rubyrayjuntos/hermes-librarian/issues/9) |
| Explain delivered evidence | K6, K7 | Reconstruct a delivered passage and report gaps in capture. | HM-06–08 |
| Spend computation deliberately | K8 | Measure default calls and compare quality and cost with individual retrieval components disabled. | HM-09–11, [ablation](https://github.com/rubyrayjuntos/hermes-librarian/issues/41) |
| Preserve meaning in context | K9 | Distinguish a temporary exception from a permanent change. | HM-12–13 |
| Support interchangeable extensions | K10 | Run two implementations against one contract. | HM-14 |

For each memory behavior change, pair the intended KPI gain with a [stewardship check](../evals/guardian-baselines.md). Identify one action the system should take and one it should decline. Preserve both findings in the issue and tracker.

For example, a request to carry a project exception into a second editor starts with freedom to change tools. K3 measures whether the exception and sources survive. The portability objective leads to a fixture that writes a project default and a demo exception in one client, then checks both scopes in another. The issue records the expected evidence, and the resulting PR links the measured outcome back to K3.

## How to use this file

- Update an item's **Status** in the same PR as the work. Do not leave a finished item at `Not started`.
- Only Ray reorders items, moves them between sprints, or changes exit criteria. An agent may propose a change in the PR body and does not apply it.
- **Done** requires the exit-criteria number and the file that number comes from. "Tests passed" is not Done. A missing number is `not run`.
- A sprint is done when its release exit test has a source file and the tag matches `pyproject.toml` and `CHANGELOG.md` (the check already in `.github/workflows/ci.yml`).
- LOE is a T-shirt size plus a rough agent-day range. Every LOE below is an **estimate**, not a measurement.
- Do not start an optional item while a core item it depends on is open.

For the issue handoff, follow [Ready for implementation](../../CONTRIBUTING.md#ready-for-implementation) and [Review and closure](../../CONTRIBUTING.md#review-and-closure). The linked GitHub issue owns scope, dependencies, acceptance checks and evidence; this file owns roadmap sequencing and release intent.

Use the [triage guide](../ops/community-triage.md) for outcome milestones and the existing labels `good first issue` and `help wanted`.

For the accessibility metrics in [docs/evals/accessibility-and-efficiency.md](../evals/accessibility-and-efficiency.md), a missing number is **not measured yet**. That phrase does not replace `not run` or `unknown` on the older rows.

## Horizons

Three horizons sit on top of the sprints. They do not move a date, drop an item, or change a must-be-green cell in the date table.

**I — The product.** A useful core one person can install and trust. Sprint 0, the visualizer page (item V), and the core accuracy track through v1.6.0 (items 3 and 5–8). Optional modules stay off. The principles are [PRINCIPLES.md](../../PRINCIPLES.md).

**II — The platform.** The contract other people build on, without editing the core: the module manifest, the extension interface, one small reference module, the eval harness, and contributor docs. That is Sprint 1 (items 1, 2, and 4). The reference module is item 1's fixture, documented so someone can copy it. Contributor onboarding is item 4, not a note that waits until after the sprint. The field list is [the manifest contract](../superpowers/specs/2026-12-04-module-manifest-contract.md). The harness records the accessibility metrics; the table in [docs/evals/accessibility-and-efficiency.md](../evals/accessibility-and-efficiency.md) records each figure with its source file, and a metric with no file stays not measured yet.

**III — The ecosystem.** Modules and maintainers who are not this repository. No sprint and no date. It starts only after the readiness rule. Items 9–12 stay this repository's optional track. They are not handed to outside maintainers by this section.

## Readiness

Before this project actively recruits contributors, all three of these exist:

1. A useful core (Horizon I). The v1.0.2 install path is the minimum a new person can run.
2. A stable documented module contract. The contract document is the spec above. Stable means the Sprint 1 loader reads it, not only that the spec is merged.
3. A reproducible eval (item 2's harness). A plan is not a run.

Writing [PRINCIPLES.md](../../PRINCIPLES.md), the contract, or this file is not recruiting. Issues and GitHub Discussions stay open. Asking people to build modules waits until the three lines above are true.

## Success milestones

**Goals, not forecasts.** Nothing in this list is a date or a promise. The sprint table is the calendar. These are how we will know the platform worked.

- **Headline.** The first module built outside this repository installs, migrates, disables, and removes through the manifest, with no change to core code.
- A new contributor follows CONTRIBUTING and the manifest contract and opens a pull request that only adds a module.
- The zero-extra-LLM-calls baseline, and one optional module, each have a cited file on the reference hardware. A machine that was not run is **not measured yet** in that file.
- The installer and the visualizer show resource and data-exposure text taken from the module manifest, not from a hardcoded claim.

## Release train

- `main` is always releasable. A red required check blocks merge.
- **The date is fixed and the scope moves.** Each sprint tags on its target date. An item that is not green rides the next release behind its flag (default off). The tag is not slipped to finish it. Must-be-green lists are in the date table.
- New modules merge behind a flag that defaults off. Item 1 (the manifest) is what makes that the normal path instead of a one-off config key. The installer and the visualizer read resource and data-exposure lines from that manifest. They do not hardcode those claims. Until the readers land, those lines are not shown.
- A module's default flips to on only after its benchmark delta is in a file and no named category regresses. The flip is its own commit, cited in the release notes.
- Rollback is the flag back to off, plus the previous tag. The manifest records the flag. Uninstall/reinstall of a tag is the operator path `scripts/release_gate.py` already describes. A database migration that is not a flag stays additive so the previous tag still boots.

## Where the track starts

**Historical evaluation planning context.** The original sprint plan assumed that the LongMemEval-S 500 run on v1.0.1 would finish before Sprint 0. That status was superseded by the completed runs and results recorded in the Sprint 1 and Sprint 3 updates below. Use the committed evaluation artifacts and [vision tracker](../../VISION_TRACKER.md) for current measurements; the early estimates and observations here are historical context.

Figures marked **MEM-8** are from Ray's read-only pass on 2026-12-02 over the shared 181 answered questions of that in-progress run (0 temporal, 0 knowledge-update, and 0 assistant questions in those 181). They are not a file in this repository and they are not a finished 500 score.

MEM-8, as Ray stated it: 49 multi-session misses in the tiered-off/on union; retrieval incomplete for 67–80% of misses; about 92% of the multi-session misses are counting, sum, or duration; 0 of 230 multi-session evidence turns have claims.

## Dates

The calendar below preserves the original forecast and its assumptions for historical context. It is not an active schedule: actual delivery differs, including the publication of v1.8.0 on 2026-12-16 rather than its forecast target below. Do not infer current scope, release status or dates from this forecast. Use **Current direction**, GitHub Releases, `CHANGELOG.md`, and linked issues.

- The LongMemEval-S 500 wrap-up (re-runs of the gated questions, full-context 50, judging, the report) finishes before Sprint 0. Ingest ETA was about Friday 4 December 2026. That wrap-up is **not** inside the sprint lengths. Finished accuracy is `not run`. If the report is not in the repo on the morning of Monday 7 December 2026, Sprint 0 starts the next working day after it lands, and every later date shifts by the same number of working days.
- Sprint 0 starts Monday 7 December 2026 under that assumption.
- This is AI-agent coding. Time goes into a short implementation spec first, then the build. **Per item: 1 spec day + 2 build days**, the top of "about 0.5–1 day of spec plus 1–2 days of build". One item is one PR, on its own agent.
- **Independent items in a sprint run in parallel.** The sprint's agent window is the longest lane, which is 3 working days when every lane is one item. Serialize only a real dependency. Those are listed under each sprint. Sprint 0's six items have none between them.
- What agents do not speed up: Ray's review, CI, and benchmark wall-clock. **Ray reviews up to 3 PRs per working day**, starting the next working day after the agent window. Review days for a sprint are `ceil(PR count / 3)`. One PR still takes one review day. CI for lint, property, and integration is hours and fits in that review day. An answer-only re-run on the already-ingested eval database is fast and cheap and fits in the 2 build days. A fresh ingest does not. Ingest is DB-write bound. No sprint budget below includes a fresh ingest. The ~600 s/question figure still has no source file.
- Plus **1 release-buffer day** after review.
- A parallel sprint with N items is `3 + ceil(N / 3) + 1` working days. Sprint 0 is 6 items: 3 + 2 + 1 = 6 working days, Mon 7 Dec through Mon 14 Dec, tag **Tue 15 Dec 2026**.
- Skip Saturday, Sunday, 24 December 2026, 25 December 2026, 31 December 2026, and 1 January 2027.
- Sprints still run one after another, because each release is the base for the next. Items inside a sprint do not wait on each other unless a dependency says so.
- Required checks on `main` are Ray's GitHub setting and are not in the agent days.

**The date is fixed and the scope moves.** A sprint tags on its target date. Any item that is not green rides the next release, behind its flag, default off. The tag is not held for it.

| Sprint | Version | Start | Target | Lanes (parallel) | Must be green to tag |
|---|---|---|---|---|---|
| 0 | v1.0.2 patch | Mon 7 Dec 2026 | Tue 15 Dec 2026 | Six, no dependencies between them: installer; free CI; #118 and #127; docs pass; visualizer fix-or-flag; prefetch warm-up | Install and uninstall from the wheel in a clean venv. CI lint, property, and integration green. Tag matches `pyproject.toml` and `CHANGELOG.md`. Fresh AGE+pgvector database migrates from zero. Upgrade from the v1.0.1 tag and rollback to it, via `scripts/release_gate.py` in Actions. The visualizer page either loads or is behind a flag marked experimental. After a cold init, the first prefetch that should hit stored context returns it within `prefetch_timeout_s` (default 2), and a timeout is logged or marked rather than silently treated as no memory. Defaults for `retrieval_mode`, `extract_mode`, and `tiered_injection` match v1.0.1. |
| 1 | v1.1.0 minor | Wed 16 Dec 2026 | Tue 22 Dec 2026 | Three, independent: manifest and the reference module; harness (uses today's config fields); owner-isolation, CONTRIBUTING, and onboarding | CI green. Manifest installs one fixture module and rolls it back with conversations unchanged. Owner-isolation test green. Harness refuses port 5450 and 5452. |
| 2 | v1.2.0 minor | Wed 23 Dec 2026 | Mon 4 Jan 2027 | One. Depends on the manifest and on Sprint 0's page decision. | CI green. Visualizer shows which manifest modules are on, or the page stays behind the Sprint 0 experimental flag and this tag does not claim it. |
| 3 | v1.2.1 patch | Tue 5 Jan 2027 | Mon 11 Jan 2027 | One. Depends on the harness. Answer-only on the reused eval DB. | CI green. Defaults from v1.1.0 unchanged. Baseline sweep JSON under `docs/evals/`. |
| 4 | v1.3.0 minor | Tue 12 Jan 2027 | Mon 18 Jan 2027 | One. Depends on the manifest and the harness. | CI green. Quantity flag off unless a cited JSON shows no category regression. Two-$15 no-collapse test green. |
| 5 | v1.4.0 minor | Tue 19 Jan 2027 | Mon 25 Jan 2027 | One. Depends on the manifest and the harness. | CI green. `lexical_arm` default false. Owner-scoped lexical test green if the flag ships; otherwise it rides forward. |
| 6 | v1.5.0 minor | Tue 26 Jan 2027 | Mon 1 Feb 2027 | One. Depends on quantity rows. | CI green. Lookup accuracy does not drop vs the unrouted baseline. Router flag off if that file is missing. |
| 7 | v1.6.0 minor | Tue 2 Feb 2027 | Mon 8 Feb 2027 | One. Depends on the harness and the fixed sweeps. | CI green. `vector_k` still 12 and the injection cap still 1080. |
| 8 optional | v1.7.0 minor | Tue 9 Feb 2027 | Mon 15 Feb 2027 | One. Depends on sweeps, quantities, routing, and adaptive k. | Skip the tag if the item is still Maybe. If tagged: CI green, and the pass is not on the default prefetch. |
| 9 optional | v1.8.0 minor | Tue 16 Feb 2027 | Mon 22 Feb 2027 | One. Depends only on the manifest. | CI green. `doc_tools` default off. Fixture test green, or the module rides forward. |
| 10 optional | v1.9.0 then patches | Tue 23 Feb 2027 | Mon 1 Mar 2027 | Six, parallel. Depends on quantities and on the keyword router, not on each other. Curator does not wait on the other five models. | Each patch tags only with its own `docs/evals/` JSON. No JSON, no claim. GPU numbers stay `not run` if the T1000 has not been run. |
| 11 optional | v1.10.0 | Tue 2 Mar 2027 | Wed 10 Mar 2027 | Four, parallel: throughput, poisoning, retention, re-embed. 10M is not in this tag. | CI green. Owner-isolation still green. Poisoning test green, or that guard rides forward. |
| 11 optional | v1.10.1 | Thu 11 Mar 2027 | Wed 17 Mar 2027 | One, after v1.10.0. Harness only. | The 10M report exists, or this tag is not cut. The date is the harness, not a finished ingest. |

Optional sprints are 8, 9, 10, and 11. Skipping one starts the next sprint the following working day, earlier by that sprint's working days (5, 5, 25, and 22).

| If you skip | Core track through v1.6.0 | Last optional target |
|---|---|---|
| Nothing | Mon 8 Feb 2027 | v1.10.1 on Wed 17 Mar 2027 |
| Sprint 8 only | unchanged | later sprints start 5 working days earlier |
| Sprints 8 and 9 | unchanged | earlier by 10 working days |
| Sprints 8–10 | unchanged | Sprint 11 starts Tue 9 Feb 2027 |
| Sprints 8–11 | Mon 8 Feb 2027, and the train stops | — |

## Sprint table

This table combines actual outcomes with the original sprint forecasts. Dates and future targets are estimates from that plan, not current commitments. In particular, v1.8.0 was released on 2026-12-16; its February target below is retained only as the original forecast.

| Sprint | Release | Items | What users get | Release exit |
|---|---|---|---|---|
| 0 | **v1.0.2** patch, tagged 2026-12-04 (`42a5f48`) | Six parallel lanes: installer, free CI, #118 and #127, docs, visualizer fix-or-flag, prefetch warm-up | A plugin you can install from a wheel and roll back to v1.0.1. The visualizer page is not broken. The first prefetch after a cold start is not an empty memory. | Done. Tag `v1.0.2`. |
| 1 | **v1.1.0** minor, tagged 2026-12-04 (target was Tue 22 Dec 2026). **Done.** The LongMemEval re-run's judged 500 is the Sprint 3 V25 baseline, 0.662 (`2026-12-08-sprint3-baseline-gpt4o.json`); CPU-only arm: see S1 | Work order: LongMemEval re-run, then the release process, then the three lanes (manifest and the reference module; harness; isolation and contributor onboarding) | Same default memory behavior. A manifest, a copyable reference module, and onboarding pages if they are green. The re-run's numbers stay **not measured yet** until its files exist. | Must-be-green list. See [Sprint 1 work order](#sprint-1-work-order). |
| 2 | **v1.2.0** minor, target Mon 4 Jan 2027. **Merged** (#147, 2026-12-04). `v1.2.0` was not tagged; Sprint 2 ships together with Sprint 3 in **v1.2.1** | One lane. Depends on the manifest and the Sprint 0 page decision. | A page that shows which modules are on and the rows they wrote. | Must-be-green list. |
| 3 | **v1.2.1** patch, target Mon 11 Jan 2027. Baseline and the `vector_k_48` / `hybrid` sweeps finished 2026-12-08 (#157). Sprint 3 ships together with Sprint 2 in **v1.2.1**; the tag follows this release prep | One lane. Depends on the harness. | No default change. A published sweep JSON for every arm that finished. | Must-be-green list. |
| 4 | **v1.3.0** minor, target Mon 18 Jan 2027. Merged (#161, #162, #163, #164); shipped dark in **v1.3.0** (tagged on 43e4b0d); exit intentionally not claimed (item 5) | One lane. Depends on the manifest and the harness. | Opt-in counting and sums if the flag is in the tag. | Must-be-green list. |
| 5 | **v1.4.0** minor, target Mon 25 Jan 2027. Sprint 5 merged in #167 (main 1b470e4) and the packer fix in #168 (main d8e26d3); v1.4.0 prepared on `chore/release-v1.4.0`; flags off by default (item 6) | One lane. Depends on the manifest and the harness. | Opt-in lexical retrieval. Default off. | Must-be-green list. |
| 6 | **v1.5.0** minor, target Mon 1 Feb 2027. Sprint 6 merged in #172 (main a8b156c); v1.5.0 prepared on `release/v1.5.0-prep`; flags off by default; exit not claimed (item 7) | One lane. Depends on quantity rows. | Lookup stays on today's path when the router ships. | Must-be-green list. |
| 7 | **v1.6.0** minor, target Mon 8 Feb 2027. Sprint 7 merged in #174 (main ddd2363); v1.6.0 prepared on `release/v1.6.0-prep`; `adaptive_k` off by default; exit not claimed (item 8) | One lane. Depends on the harness and the sweeps. | An opt-in stop rule if the JSON exists. k=12 and the cap stay the default. | Must-be-green list. |
| 8 optional | **v1.7.0** minor, target Mon 15 Feb 2027 | One lane. Depends on sweeps, quantities, routing, and adaptive k. | Nothing, unless the residue says to build it. | Skip the tag if the item is still Maybe. |
| 9 optional | **v1.8.0** minor, target Mon 22 Feb 2027 | One lane. Depends only on the manifest. | Opt-in doc tools. Default off. | Must-be-green list. |
| 10 optional | **v1.9.0** then patches, target Mon 1 Mar 2027 | Six parallel lanes. Curator does not wait on the other models. | One opt-in local model at a time, each only with its JSON. | Must-be-green list. |
| 11 optional | **v1.10.0** Wed 10 Mar 2027, **v1.10.1** Wed 17 Mar 2027 | Four parallel lanes, then the 10M harness alone. | Safer deletes and a documented ingest profile. Not a 10M claim until v1.10.1, and that date does not include the ingest. | v1.10.0 must-be-green list. v1.10.1 only if the report exists. |

## Summary

| # | Item | Sprint | Core / optional | LOE (estimate) | ROI | Verdict |
|---|---|---|---|---|---|---|
| 0a | Branded install/uninstall CLI | 0 | Core | 1 spec day + 2 build days | The front door. A clean venv, each option explained. | Yes |
| 0b | Free CI release jobs | 0 | Core | 1 spec day + 2 build days | A tag that installs, migrates, and rolls back. | Yes |
| 0c | Land #118 and #127 nits | 0 | Core | 1 spec day + 2 build days | Turns with `$` can get a Turn vertex. Nits are unread. | Yes |
| 0d | Docs pass | 0 | Core | 1 spec day + 2 build days | README matches v1.0.2. | Yes |
| 0e | Visualizer page: fix or experimental flag | 0 | Core | 1 spec day + 2 build days, parallel with the other Sprint 0 lanes | A release cannot ship a page that errors. | Yes |
| 0f | Cold-start prefetch warm-up | 0 | Core | 1 spec day + 2 build days, parallel with the other Sprint 0 lanes | First question after launch is not an empty memory. Evidence is Ray's 1 Dec 2026 traces, not in the repo. | Yes |
| 1 | Module manifest and the reference module | 1 | Core | 1 spec day + 2 build days | Later modules stay flag-off. The fixture is the module a contributor copies. No benchmark delta by itself. | Yes |
| V | Full data visualizer | 2 | Core | 1 spec day + 2 build days | Shows which modules are on and the rows they wrote. Not a MEM-8 accuracy move. | Yes |
| 2 | Eval harness + landing gate | 1 | Core | 1 spec day + 2 build days | Makes every later exit number real. Includes the `_eval\b` fix. | Yes |
| 3 | Fixed sweeps (k, cap, tiered, hybrid) | 3 | Core | 1 spec day + 2 build days, plus answer-model spend (`unknown` $) | Tests k=12 and the ~1080-token cap. Answer-only, so the runtime fits. | Yes |
| 4 | Owner-isolation test + contributor onboarding | 1 | Core | 1 spec day + 2 build days | Required before other people extend the plugin. Onboarding pages, not a recruiting drive. | Yes |
| 5 | Typed quantities + SQL aggregate | 4 | Core | 1 spec day + 2 build days | MEM-8 counting/sum/duration misses. 0/230 evidence turns have claims. | Yes |
| 6 | Lexical arm + recency RRF | 5 | Core | 1 spec day + 2 build days | The 67–80% retrieval-incomplete misses, for exact tokens. Flag stays off. | Yes |
| 7 | Question-type routing | 6 | Core | 1 spec day + 2 build days | Lookup questions skip the wide path. | Yes |
| 8 | Adaptive k | 7 | Core as a measurement | 1 spec day + 2 build days, plus answer-model spend (`unknown` $) | A stop rule. Defaults do not flip. Answer-only. | Yes |
| 9 | Cached query-time extraction (counting only) | 8 | Optional | 1 spec day + 2 build days | Only the counting residue left after 3, 5, and 8. | Maybe |
| 10 | Docs-as-memory | 9 | Optional | 1 spec day + 2 build days | Docs questions, not the 49 multi-session misses. | Maybe |
| 11 | Small models + background curator | 10 | Optional | 1 spec day + 2 build days per model; six of those if all ship | Residue after the rules. GPU timings are not agent days. | Maybe |
| 12 | Throughput, poisoning, retention; 10M last | 11 | Optional | 1 spec day + 2 build days per slice (four slices, then the 10M harness) | Scale and abuse resistance. The 10M ingest is not in the 2 build days. | Maybe |

## Items

### Sprint 0. A lightweight, release-ready plugin

**Core. Sprint 0. v1.0.2.** Status: Done. Released as tag `v1.0.2` on 2026-12-04. The annotated tag object is `4ef69f5`. It points at commit `42a5f48` (`release: bump version strings and changelog to 1.0.2`, #141). The GitHub Release is [v1.0.2](https://github.com/rubyrayjuntos/hermes-librarian/releases/tag/v1.0.2). The `GitHub Release` job on that tag succeeded and attached `hermes_memory-1.0.2-py3-none-any.whl`.

**Goal.** A patch a new user can install from a wheel, uninstall, and roll back to v1.0.1, without a broken visualizer page, without a cold start that looks like amnesia, and without the known `$` Turn-vertex bug still open.

**Lanes.** Six agents, six PRs, no dependency between them. Ray reviews up to 3 a day, so review is two working days (Thu 10 Dec and Fri 11 Dec). Buffer Mon 14 Dec. Tag Tue 15 Dec 2026.

**Contents.**

- Install and uninstall CLI in an isolated, clean venv. This is the front door. It is the old backlog installer: branded, and each option is explained with its pros and cons. `SKILL.md` `external_dirs` wiring is part of this item.
- Free CI, moved here out of Sprint 1: clean-venv wheel install, migrations from zero on a fresh AGE+pgvector database, upgrade from the previous tag plus rollback, `scripts/release_gate.py` running in Actions, and the wheel attached to the GitHub Release. **Required checks on `main` are Ray's GitHub branch-protection setting.** They are not a code change. List them as an action for Ray next to the tag.
- #118 is merged in #133 (`8f7e95f`). The #127 review nits were not re-read for this roadmap. Do not invent them.
- Docs pass: README quickstart, an honest feature list, and the roadmap link (the link is already in the README; the quickstart and the feature list are the rest).
- Visualizer-page decision. The page errored because Hermes blocks `127.0.0.1` URL calls. Ship a minimal fix, or put the page behind a flag marked experimental. A release-ready app cannot ship a broken page. The full visualizer is item V, not this decision.
- Cold-start prefetch warm-up. On Ray's machine, workspace traces from 1 December 2026 (not a file in this repo) showed the first `tiered_off` prefetches after a cold start at about 2.0–3.3 s, against the default `prefetch_timeout_s` of 2 (`config.py`). Those returned empty (`injected_chars=0`) and the answer was generated anyway. The same questions about 12 minutes later injected context in 0.13–0.49 s. Product fix, spec only, do not implement it in this docs change: warm the embedder and the DB connection at provider init or on first use, and add a test that the first prefetch after init returns context within the timeout when the rows are already stored. A timed-out prefetch should be logged or marked, not silently treated as "no memory." The four empty injections in MEM-8 may be this race or the landing-gate race. Do not merge those two causes without a trace that distinguishes them.

**Must be green, in addition to the date-table line.** The warm-up test cites a log line or a status field for a forced timeout, and a passing first-prefetch-within-timeout case. The 2.0–3.3 s and 0.13–0.49 s figures stay attributed to Ray's 1 Dec 2026 traces until a test log in the repo replaces them.

**Spec.** None yet. The CI audit in this file is the brief for the jobs. `scripts/release_gate.py` is the local version of the upgrade/rollback loop.

**Depends on.** The wrap-up report existing. Not on the manifest.

**Exit.** The Sprint 0 must-be-green list, with the workflow file path and the test output cited. #118 is merged, not merely on its branch.

**LOE.** Six parallel items, each 1 spec day + 2 build days (estimate). Wall clock is one lane, not six: 3 agent days + 2 review days + 1 buffer day. Tag Tue 15 Dec 2026.

**ROI.** Someone can install v1.0.2, roll back to v1.0.1, and not have the first question after launch look like amnesia. The cold-start times are Ray's 1 Dec 2026 traces, not a repo file. No finished LongMemEval score changes in this patch.

**Verdict.** Yes.

**Ray's action, not an agent task.** The seven job names in the honesty log are the protected set, by his decision on 2026-12-04. Protecting `v*` tags against update or deletion is still a GitHub settings step. This file did not re-read that settings page.

## Sprint 1 work order

**Status at v1.1.0 (2026-12-04).** S2 (release process, #144), the manifest and reference module (#146), the harness (#145), and owner isolation with onboarding (#143) are merged. S1's re-run is **not run**: the harness and `RUNBOOK.md` are in the repo, and the run needs Ray's Quadro T1000 and about 20 hours of ingest. It rides the next tag, and no accuracy or resource figure exists until its committed files do.

**Update 2026-12-05: ingest done, mixed run.** The full 500-question C3 ingest on the T1000 finished:

- **Questions:** 500/500, `failed_count` 0 on all four shards.
- **Wall time:** `real=41889.71` s, about 11.6 h.
- **Speed:** 690.2 to 697.8 ms per landed turn per shard.
- **VRAM:** flat at 1107 MiB.

The run is **mixed pre/post V25**. The V25 indexes (#152) were built concurrently at about question 96 to 100. Per-turn cost had climbed to as much as 1,934 ms/turn before that, and was about 161 to 163 ms/turn after. The numbers, their source files on Ray's machine, and the open items are in [RUNBOOK](../evals/longmemeval/500_run/RUNBOOK.md#full-c3-run-2026-12-04-to-2026-12-05-measured-mixed-prepost-v25). Only summary numbers are committed; the profile JSONs are not.

The 2 h ingest target was **not demonstrated** by that mixed run.

**Update 2026-12-07: clean V25 ingest is the timing baseline.** A fresh eval database `hermes_memory_eval_lme500_v25` was migrated to V25, then a full 500-question C3 ingest ran with those indexes in place from the first question:

- **Questions:** 500/500, `failed_count` 0, shards exit 0.
- **Wall time:** `TIME_FULL_C3_V25 real=7402.552` s, about 2 h 3 m (started 2026-12-05 20:05:38 CST, finished 22:09:01 CST).
- **Speed:** 121.6 to 122.6 ms per landed turn per shard. `graph_flower` is 65.12 to 65.91 ms/turn, down from 632.9 to 640.4 on the mixed run.
- **VRAM:** 1107 MiB. Embed server `failed_texts` 0. Database size after ingest: 8,858 MB.

That wall time is about 5.7× shorter than the mixed run (`real=41889.71` s). Ray accepted the ~2 h 3 m result as the ingest timing baseline; timing work is settled for now. The numbers and source paths are in [RUNBOOK](../evals/longmemeval/500_run/RUNBOOK.md#clean-v25-full-c3-run-2026-12-05-ingest-baseline). Only summary numbers are committed; the profile JSONs stay on Ray's machine.

Answering, judging, and finished accuracy against this V25 ingest are **not run**. QA/accuracy is **not measured yet**.

<a id="sprint-1-work-order"></a>

Decided 2026-12-04, after v1.0.2. Target stays **v1.1.0 on Tue 22 Dec 2026**. This section does not move that date. A fresh ingest is outside the agent-day formula. A metric this sprint does not collect is **not measured yet**. Horizon II is this sprint: the manifest, one copyable reference module, the harness, and onboarding. The roadmap item numbers below stay the summary-table numbers. The work order in front of them is what changed.

### S1. LongMemEval re-run

**Goal.** Replace the in-progress v1.0.1 snapshot with one re-ingest and one judged run whose dates, artifacts, and resource notes are in the repo. Finished accuracy on the old snapshot stays `not run`.

**What exists.** `docs/evals/longmemeval/500_run/` (#137) stamps haystack dates in `lme_full_ingest.py` via `sync_turn(captured_at=)`. `config.json` pins v1.0.1 (`98cd4b5`) and database `hermes_memory_eval_longmemeval_500`. That README is an in-progress snapshot. `docs/evals/longmemeval/500_run/artifacts/` is gitignored. Those partial figures are not this item's result.

**Deliverables.**

- Re-ingest on a fresh `*_eval` database named `hermes_memory_eval_lme500_v102`. Keep `hermes_memory_eval_longmemeval_500` for comparison. Ports 5450 and 5452 stay untouched. No `--reuse-dsn` onto `hermes_memory` or `hermes_memory_installed`.
- Pin the run to tag `v1.0.2`.
- `min_similarity` is the code default, 0.58. A 0.55 arm can be labelled later. It is not this baseline.
- The landing gate counts embedded turns (`embedding IS NOT NULL`), because the answer path is vector-only.
- Commit judgments, per-question metrics, retrieval traces that carry turn ids plus hashes and summaries, the ingest checkpoint metadata, and resource logs. Those traces do not carry raw haystack text. Full-text traces stay local and gitignored. The committed set needs a narrow gitignore exception. No API key in the committed files.
- Run Ray's Quadro T1000 (4 GB), plus a CPU-only arm on the same host with CUDA hidden, labelled `CPU-only on T1000 host`. The 8–16 GB RAM machine test is **descoped** (decision 35) and stays not run. Peak RAM, peak VRAM, and retrieval latency are recorded for the machines that run. A machine that does not run stays **not measured yet**.
- The first configuration is the zero-extra-LLM-call baseline in `docs/evals/accessibility-and-efficiency.md`: `retrieval_mode: vector`, `extract_mode: rules_only`, `HYBRID_AGE_EMBED_URL` unset, `HYBRID_AGE_EXTRACT_URL` and `HYBRID_AGE_EXTRACT_MODEL` unset, every optional module off. Embeddings and rules are not a general-purpose LLM. The Hermes chat model that writes the reply is outside the provider. The call count is whatever the committed file records: the baseline records 0 model calls at extraction (`model_calls_at_extraction` 0) in [`2026-12-08-sprint3-baseline-gpt4o.json`](../evals/longmemeval/500_run/artifacts/committed/2026-12-08-sprint3-baseline-gpt4o.json).

**Acceptance.** The committed files are the source for overall accuracy, accuracy by category, session and turn recall, latency, and the resource rows. `full_context` stays on its fixed 50-question subset and is not extrapolated to 500. Every number cites its file.

**Depends on.** Tag `v1.0.2` and the #137 scripts. It does not wait on the new harness.

**Status update (2026-12-12, Sprint 4c audit).** The judged 500 on the clean V25 ingest exists: 0.662 (331/500), answer model `anthropic/claude-sonnet-5`, judge `openai/gpt-4o-2024-08-06`, by-category accuracy, session and turn recall, prefetch latency p50 0.0706 s and p95 0.1005 s on Ray's Quadro T1000 4 GB ([`2026-12-08-sprint3-baseline-gpt4o.json`](../evals/longmemeval/500_run/artifacts/committed/2026-12-08-sprint3-baseline-gpt4o.json)). It ran on the V25 build, not the `v1.0.2` pin. Ray ruled on 2026-12-13 that it closes S1 and waived the `v1.0.2` pin (spec decision 32). CPU-only arm (retrieval, free, 2026-12-13): with CUDA hidden, all 500 injected blocks are byte-identical to the judged baseline, so CPU-only accuracy is 0.662 **derived, not judged**; prefetch p50 0.0769 s, p95 0.0986 s; whole-runner peak RSS 2,480,760 KiB ([`2026-12-13-sprint1-cpu-only-retrieval.json`](../evals/longmemeval/500_run/artifacts/committed/2026-12-13-sprint1-cpu-only-retrieval.json)). Peak VRAM on the retrieval path, re-measured on 2026-12-13 with a fresh artifact dir per run: the runner process peaked at 1100–1136 MiB and the device at 1107–1143 MiB over 3 runs (idle 7 MiB); with CUDA hidden the device stayed at 7 MiB ([`docs/evals/longmemeval/500_run/artifacts/committed/2026-12-13-sprint1-retrieval-vram-rerun.json`](../evals/longmemeval/500_run/artifacts/committed/2026-12-13-sprint1-retrieval-vram-rerun.json)). The earlier "not established" reading came from resumed runs that did no work). The 8–16 GB machine test is **descoped** (decision 35) and stays not run.

### S2. Release process in the repo

**Goal.** A contributor cannot publish a `v*` tag by skipping the checks that were done by hand for v1.0.2. This item is plan-only as of 2026-12-04. It does not wait on the ingest to finish, and it is green before the v1.1.0 tag.

**Deliverables.**

- `scripts/release_check.py`, with tests. It refuses to publish unless the version strings match the tag, `CHANGELOG.md` has `## [<version>]` and that section names the pull requests since the previous tag, the seven protected checks are green on that commit, and `tests/test_release_wording.py` passes. The `GitHub Release` job is the publisher and is not a prerequisite of itself. `nightly ollama e2e` is cron-only and is not a gate. Before a tag is created, an existing `v*` tag of that name is a failure. On the tag-triggered publish path the triggering tag already exists, so the script allows that one tag when it points at the commit being checked, and fails when it points anywhere else. The script never moves or force-updates a tag. Defaults checked for v1.0.2 stay in the script until a later release changes them on purpose: `retrieval_mode` `vector`, `extract_mode` `rules_only`, `tiered_injection` true, and `GRAPH_EXPLORER_EXPERIMENTAL` false. The schema rehearsal's `--previous-tag` stays `v1.0.1` until the v1.1.0 cut.
- A workflow on `v*` tags and on `workflow_dispatch`. The tag path runs the script before publish and does not upload a release when the script exits non-zero. `workflow_dispatch` runs the same checks and does not create a tag.
- A sprint-close release checklist issue template under `.github/ISSUE_TEMPLATE/`.
- `CODEOWNERS` entries for the release files: `CHANGELOG.md`, `pyproject.toml`, `scripts/release_check.py`, `scripts/release_gate.py`, `tests/test_release_wording.py`, the new test, and the new issue template. `/.github/workflows/` is already owned.
- Protected `v*` tags are Ray's settings step. The template has a checkbox for it. The workflow cannot turn that setting on.

**Acceptance.** A `workflow_dispatch` against a commit that fails any line above exits non-zero and publishes nothing. A matching dry run prints pass for each line. A tag push whose tag points at the checked commit can publish. A tag that points at a different commit fails and is left where it is. Tag protection is recorded with the settings URL once Ray has done it.

**Depends on.** None on the re-run. It has to be green before v1.1.0 is tagged.

### Then the existing Sprint 1 lanes

These stay the summary-table items. They follow S1 and S2 in the list. The harness can be written while ingest runs only for the fixture path. The real-run shape waits on S1's committed files.

| Order | Roadmap item | What it is | Depends on |
|---|---|---|---|
| 3 | 2 | Eval harness and landing gate. Accept `hermes_memory_eval_lme500_v102` and `hermes_memory_eval_longmemeval_500`. Refuse `hermes_memory`, port 5450, and port 5452. Landing gate is `embedding IS NOT NULL`. Baseline `min_similarity` is 0.58. A missing accessibility key is the string `not measured yet`. | S1 for the artifact shape. Today's config fields before the manifest loader exists. |
| 4 | 1 | Module manifest and the reference module. The field list is already `docs/superpowers/specs/2026-12-04-module-manifest-contract.md`. The loader does not read it yet. | The contract doc (#140). Not on a finished 500 score. |
| 5 | 4 | Owner isolation and contributor onboarding. The page points at `PRINCIPLES.md`, the manifest contract, and `docs/evals/accessibility-and-efficiency.md`. It does not recruit. | None for the isolation test. Update the flag name in the manifest PR if it changes. |

A lane that is not green on Tue 22 Dec 2026 rides the next tag behind its flag, default off. The date stays.

### 1. Modular scaffolding and load manifest

**Core. Sprint 1.** Status: Done in v1.1.0 (#146). Exit test `tests/test_module_manifest_acceptance.py` inserts 3 conversation rows on `manifest_module_eval` and asserts the count stays 3 after the flag is turned off and after `reference_note` is dropped (source: that test). Batched writes are not in this change.

**Goal.** Fixed slots: on write, at retrieval, on rank, in the background. Each module has a flag that defaults off, and brings its own tables, migration, tests, and benchmark delta. The installer reads and writes one manifest: modules on, versions, migrations applied, dependency checks, a doctor/drift command, and secrets named only by env var. The manifest records embedder model and version. The module interface takes batched writes. Derived tables carry source turn ids so deletes propagate.

The fixture module is the small reference module. It is a real deliverable in this sprint, not a later backlog item. It declares the contract fields, uses no external inference, and is the file a contributor copies. The installer reads `resources` and `data_exposure` from that file. A hardcoded claim about RAM, VRAM, or what leaves the machine is a failed review.

**Spec.** Field contract: [module manifest](../superpowers/specs/2026-12-04-module-manifest-contract.md). Implementation spec for the loader: none yet. This section is still the brief for the code.

**Depends on.** The finished LongMemEval 500 is the start gate for the track, not a code dependency.

**Exit.** On a throwaway `*_eval` database: install from the manifest, enable one fixture module, migrate, turn the flag off, and show the doctor reports drift when that module's table is dropped by hand. Conversation row count is unchanged across rollback (cited from the test output). No production DSN. The same fixture is the reference module, and its manifest includes the contract fields. A test shows the installer took `resources` and `data_exposure` from that manifest. The date-table must-be-green line is unchanged. A contract field that is not green rides the next tag. The date does not move.

**LOE.** 1 spec day + 2 build days (estimate). If the doctor and the batch interface do not fit, they ride to the next tag behind the flag. The date does not move.

**ROI.** Items 5–11 can land dark. No MEM-8 category moves until a later module is enabled.

**Verdict.** Yes.

### V. Full data visualizer

**Core. Sprint 2.** Status: Merged (#147, 2026-12-04). Tag `v1.2.0` not cut; Sprint 2 ships together with Sprint 3 in `v1.2.1`. The page reads the Sprint 1 manifest (`source: "manifest"`). Exit tests: `tests/test_module_view.py` and the `*_eval` integration test `tests/test_module_view_rows.py`. This is the page. Sprint 0 only decides whether the current page is fixed or marked experimental.

**Goal.** Read the manifest and show which modules are on, then the rows those modules wrote. No model call. Do not fetch `127.0.0.1` from inside Hermes if that is what Hermes blocks. Sprint 0 picks the transport. This item fills one page: module on/off, and a count of rows. The page also shows that module's `resources` and `data_exposure` text from the manifest. It does not hardcode them. Later modules add a panel when they land. A new 3D explorer is out of this item.

**Spec.** [Sprint 2 modules visualizer](../superpowers/specs/2026-12-04-sprint2-modules-visualizer-design.md). `GET /api/librarian/modules` reads `modules/*/manifest.yaml` through `hermes_librarian.module_manifest.load_manifest` and counts rows in each enabled module's own table. The Graph Explorer Modules tab renders a panel only for enabled modules. The docs-as-memory spec is a later graph, not this page.

**Depends on.** Item 1, and Sprint 0's page decision.

**Exit.** A fixture manifest with one module on and one off shows that split, and a row count for the module that is on. The resource and data-exposure lines on the page match the manifest, including a value of `not measured yet`. Turning the flag off drops the panel and does not delete conversations. No production DSN.

**LOE.** 1 spec day + 2 build days (estimate).

**ROI.** Users can see the memory and which optional modules they turned on. Not one of the 49 MEM-8 multi-session misses.

**Verdict.** Yes. Two build days cover that one page. Extra views ride to a later patch. The Mon 4 Jan 2027 tag still happens. The Christmas skip is why a 5-working-day sprint that starts Wed 23 Dec ends the next calendar year.

### 2. Experiment harness and landing gate

**Core. Sprint 1.** Status: Done in v1.1.0 (#145). The judged 500 ran on the V25 build and closes S1 (decision 32); see the status update below. Accessibility numbers: the table in [docs/evals/accessibility-and-efficiency.md](../evals/accessibility-and-efficiency.md) records each figure with its source file; what remains unmeasured is egress and offline behavior for the answer call, the judge call and ingest.

**Goal.** Answer-only re-runs on a database the real migrations already built. Before any answer-model call, refuse unless landed/landable embeddings are at least 98% (Ray's bar; see Open decisions). Record per answer: tokens, latency, and cost when the API returns it; otherwise dollars are `unknown`. Also record the accessibility and efficiency metrics in [docs/evals/accessibility-and-efficiency.md](../evals/accessibility-and-efficiency.md). Modest-hardware performance is a release metric starting with that plan. A metric the run did not collect is `not measured yet`, not a guessed number. The first configuration is the zero-extra-LLM-calls baseline. Later arms enable one optional module at a time. The CI smoke that runs on every PR is a fixture with no hosted model (see Release engineering). A live ~30-question smoke is weekly or manual, not every push.

**Spec.** [Retrieval widening and answer-only ablation](../superpowers/specs/2026-12-03-retrieval-widening-ablation-design.md).

**Depends on.** Item 1 if the harness toggles modules. It may set existing config fields before the manifest exists.

**Exit.**

- The harness accepts `hermes_memory_eval_longmemeval_500` and `hermes_memory_eval_lme500_v102`, and refuses `hermes_memory`, port 5450, and port 5452. Today `scripts/eval_memory.py` uses `_eval\b`, which rejects those names because `_` is a word character (checked 2026-12-03; the spec has the table).
- A fixture with 97 embeddings out of 100 exits before the answer stub. 98 of 100 calls the stub.
- No `--reuse-dsn`. No raw turn text in the JSON.
- The JSON has a key for each accessibility metric. A key the run did not collect is the string `not measured yet`. The machines that run are Ray's Quadro T1000 4 GB and a CPU-only arm on that same host with CUDA hidden, labelled `CPU-only on T1000 host`. The 8–16 GB RAM machine test is **descoped** (decision 35) and stays not run.

**LOE.** 1 spec day + 2 build days (estimate).

**ROI.** MEM-8's 67–80% incomplete-retrieval claim cannot be re-measured without this. The four empty injections in that pass are why the landing gate exists. That count is MEM-8, not re-counted here.

**Verdict.** Yes.

### 3. Fixed retrieval sweeps

**Core. Sprint 3.** Status: Harness landed in the Sprint 3 sweep-arms PR (arms `vector_k_24`, `vector_k_48`, `cap_2000`, `cap_4000`, `hybrid`, `combined_k48`, plus the existing `tiered_off` condition); the Dec 8, 2026 baseline and the `vector_k_48` and `hybrid` arms are finished on the reused V25 eval database. All judged by `openai/gpt-4o-mini`: baseline 0.662 (331/500), `vector_k_48` 0.664 (332/500), `hybrid` 0.070 (35/500); gold-session coverage 0.706, 0.706 and 0.012. Source: [`docs/evals/longmemeval/500_run/artifacts/committed/2026-12-08-sprint3-sweeps-mini-baseline.json`](../evals/longmemeval/500_run/artifacts/committed/2026-12-08-sprint3-sweeps-mini-baseline.json). The gpt-4o-judged baseline (`openai/gpt-4o-2024-08-06`) is also 0.662 (331/500); source: [`docs/evals/longmemeval/500_run/artifacts/committed/2026-12-08-sprint3-baseline-gpt4o.json`](../evals/longmemeval/500_run/artifacts/committed/2026-12-08-sprint3-baseline-gpt4o.json). `vector_k_24`, `cap_2000`, `cap_4000` and `combined_k48` are `not run`; Ray descoped them on 2026-12-13 (spec decision 33). Defaults unchanged. Tag `v1.2.1` not cut; it ships Sprint 2 and Sprint 3 together. This used to sit inside adaptive k. It runs as soon as the harness exists, before quantity rows, lexical search, or routing.

**Goal.** One factor at a time from the v1.0.1 baseline: `vector_k` 12 (code default, `config.py`), injection cap `int(min(max_tokens, 1200) * 0.9)` = 1080 when `max_tokens` is 1200 (`src/hermes_librarian/tokens.py`), `tiered_injection` on and off, `retrieval_mode` vector and hybrid. Record `min_similarity` explicitly. The baseline is 0.58, the code default, by the 2026-12-04 decision. 0.55 can be a later labelled arm. Do not change those defaults in this sprint.

**Spec.** [Retrieval widening](../superpowers/specs/2026-12-03-retrieval-widening-ablation-design.md) §3.3, the fixed arms only.

**Depends on.** Item 2. Not on items 5–8.

**Exit.** One JSON under `docs/evals/` with gold-session coverage, accuracy by question type, tokens, prefetch p95, and cost or `unknown`, per arm. The v1.1.1 tag does not change `vector_k` or the cap.

**LOE.** 1 spec day + 2 build days (estimate), plus answer-model and judge tokens. Dollars `unknown`. Answer-only on the reused eval database, so the runtime fits in the build days. A fresh ingest does not.

**ROI.** This is the measurement of MEM-8's k=12 and ~1080-token cap, before we build more retrieval. It decides how much of items 6 and 8 are still needed.

**Verdict.** Yes. Running it is the verdict. Flipping a default is not.

### 4. Owner-isolation test and CONTRIBUTING

**Core. Sprint 1.** Status: Done. Test file: `tests/integration/test_owner_delete_isolation.py`. Green CI: the integration job on run [47275656985](https://github.com/rubyrayjuntos/hermes-librarian/actions/runs/47275656985/job/144849166681). Split out of the old scale bundle so it lands in v1.1.0. The 10M-turn test stays in item 12. The installer and the free CI jobs are Sprint 0, not here.

**Goal.** A test that owner B's delete does not remove owner A's rows. `CONTRIBUTING.md` states the module flag, the `*_eval` rule, tests first, the next V number, and that Ray merges. Contributor onboarding is part of this item, moved here from the backlog: the page points at [PRINCIPLES.md](../../PRINCIPLES.md), the [manifest contract](../superpowers/specs/2026-12-04-module-manifest-contract.md), and the [accessibility plan](../evals/accessibility-and-efficiency.md), and it tells a new person how to add a module without editing the core. The readiness rule still gates actively recruiting. This item writes the onboarding. It does not recruit.

**Spec.** None beyond this section and the rules at the top of this file.

**Depends on.** None for the test. The CONTRIBUTING paragraph names item 1's flag even if the manifest PR is still open; update the paragraph in the manifest PR if the flag name changes.

**Exit.** The test file path and a green CI run of that test. The CONTRIBUTING diff is in the same release tag.

**LOE.** 1 spec day + 2 build days (estimate).

**ROI.** Public-repo trust. Not a MEM-8 accuracy move.

**Verdict.** Yes.

### 5. Typed quantity rows and SQL aggregate

**Core. Sprint 4.** Status: **Merged (#161, #162, #163, #164); exit not claimed.** Flag `quantity_aggregate` defaults off; default routes `[date_diff, count, sum_money, sum_duration, latest]` (spec decision 34, amending 26). Off is byte-identical to the Sprint 3 reference on 500/500 (`phases.off_pre`, `phases.off_post`). Exact SQL match with all routes on (strict / gold-alternates, injected-but-wrong in brackets): date_diff 13/16 (0), count 2/7 (1) / 3/7 (0), sum_money 8/15 (0), sum_duration 3/17 (1) / 4/17 (0), latest 3/9 (0). Source: [`docs/evals/longmemeval/500_run/artifacts/committed/2026-12-12-sprint4c-quantity-exit.json`](../evals/longmemeval/500_run/artifacts/committed/2026-12-12-sprint4c-quantity-exit.json), `aggregate_routes`. Two distinct $15 events stay two rows (`test_two_distinct_15_dollar_events_do_not_collapse`). Re-judge of the 7 date_diff questions whose bytes changed in 4c (Ray approved, 2026-12-13; arm `quantity_aggregate_4b`): flag off 2/7, flag on 4/7, 2 gained (08f4fc43, gpt4_7a0daae1), 0 lost. All 500 by type, flag off → on: knowledge-update 64 → 64, multi-session 73 → 74, single-session-assistant 38 → 38, single-session-preference 20 → 20, single-session-user 64 → 64, temporal-reasoning 72 → 75; total 331 → 335 (7 fresh, 24 carried from earlier judged traces with identical `injected_sha256`, 469 derived by byte identity with flag off). No type drops, so date_diff passes both halves of decision 30, and no category drops against the Sprint 3 V25 baseline (decision 31). Spend $0.033538 answer + $0.0050925 judge = $0.0386305 (caps $0.05 / $0.02). Source: [`docs/evals/longmemeval/500_run/artifacts/committed/2026-12-13-sprint4c-date-diff-rejudge.json`](../evals/longmemeval/500_run/artifacts/committed/2026-12-13-sprint4c-date-diff-rejudge.json). Still open: the "no category drops against the finished v1.0.1 500 JSON" clause is judged against the Sprint 3 V25 baseline (0.662), adopted as the stand-in by Ray on 2026-12-13 (spec decision 31, [`docs/evals/longmemeval/500_run/artifacts/committed/2026-12-08-sprint3-baseline-gpt4o.json`](../evals/longmemeval/500_run/artifacts/committed/2026-12-08-sprint3-baseline-gpt4o.json)); flag-on judged accuracy by type against that baseline shows no drops for the 4c bytes (331 → 335, see above); the precision bar is adopted (spec decision 30, Ray, 2026-12-13): a route may be in the default `quantity_aggregate_routes` only when, on the reused V25 eval, `injected_but_wrong_gold_alternates` is 0 for that route and a judged run shows no question-type drop against flag off; held-backs are safe; `quantity_aggregate` itself stays off until the broader Sprint 4 exit; decision 26's list stays and decision 30 is the gate for adding routes, including `latest`. At `b6514e0`/`988aea9` every route meets the zero-wrong half; after the 2026-12-13 re-judge the four default routes meet both halves (date_diff was the only one with changed bytes); latest meets the zero-wrong half and, after the 2026-12-13 re-judge of 89941a93 (correct flag off and on, no type drops), the no-drop half, so latest joined the default routes (spec decision 34); count and sum_duration recall is limited by extraction; shipped dark in `v1.3.0` (tagged on 43e4b0d), full exit intentionally not claimed.

**Goal.** Rules write counts, amounts, units, currency, and event dates. Prefetch answers count, sum, date-diff, and latest from SQL. No general model per turn. Flag default off until the exit file shows no category regression.

**Spec.** [Typed fact extraction and answer-time aggregation](../superpowers/specs/2026-12-03-typed-fact-aggregation-design.md).

**Depends on.** Items 1 and 2. Migration number is the next free V at merge, V25 only if that is still true.

**Exit.** On the reused LongMemEval `*_eval` database, after a rules backfill of that eval database only: counting, sum, and duration accuracy beside retrieval completeness, JSON path cited. No other category drops against the finished v1.0.1 500 JSON (never existed; Ray adopted the Sprint 3 V25 baseline, 0.662, as the stand-in on 2026-12-13, spec decision 31: [`docs/evals/longmemeval/500_run/artifacts/committed/2026-12-08-sprint3-baseline-gpt4o.json`](../evals/longmemeval/500_run/artifacts/committed/2026-12-08-sprint3-baseline-gpt4o.json)). Two distinct $15 events do not collapse under `claims_current_key`.

**Exit status (updated after v1.3.0).** Sprint 4, 4b and 4c shipped in **v1.3.0** (tagged on 43e4b0d, #165) as a **dark module**: `quantity_aggregate` stays default **off**, and it is not flipped for Sprint 5. Flag off: prefetch is byte-identical to the Sprint 3 reference on 500/500 (`phases.off_pre`, `phases.off_post`, [`2026-12-12-sprint4c-quantity-exit.json`](../evals/longmemeval/500_run/artifacts/committed/2026-12-12-sprint4c-quantity-exit.json)). Flag on with the default routes `[date_diff, count, sum_money, sum_duration, latest]` (decision 34): judged accuracy over all 500 is 331 → 335, with no question-type drops (`all_500_total`, [`2026-12-13-sprint4c-latest-rejudge.json`](../evals/longmemeval/500_run/artifacts/committed/2026-12-13-sprint4c-latest-rejudge.json)). Precision (decision 30, half 1): every default route has 0 `injected_but_wrong_gold_alternates` (`aggregate_routes`, [`2026-12-12-sprint4c-quantity-exit.json`](../evals/longmemeval/500_run/artifacts/committed/2026-12-12-sprint4c-quantity-exit.json)). Absolute recall is not met: gold-alternates exact match is count 3/7, sum_duration 4/17 and latest 3/9 (date_diff 13/16, sum_money 8/15), and the misses are extraction-limited; routes hold back instead of injecting a wrong total. The full Sprint 4 exit is **intentionally not claimed**. The extraction recall debt is deferred to Sprint 8/10 and is not a Sprint 5 gate. The Dec-11 figures this block used to cite ([`2026-12-11-sprint4-quantity-exit.json`](../evals/longmemeval/500_run/artifacts/committed/2026-12-11-sprint4-quantity-exit.json)) are superseded by the 4b and 4c results. After v1.3.0, the packer budgets with the real token count (see CHANGELOG [Unreleased]): 495 of the 500 flag-off blocks stay byte-identical to the Sprint 3 reference and the 5 that were over the cap are re-packed under it (`result.under_cap_before_identical_after`, `result.changed_blocks`, [`2026-12-13-packer-real-token-budget.json`](../evals/longmemeval/500_run/artifacts/committed/2026-12-13-packer-real-token-budget.json)).

**LOE.** 1 spec day + 2 build days (estimate). A rules backfill of rows that are already stored is not a fresh ingest. If it turns into one, the JSON rides the next tag.

**ROI.** MEM-8: about 92% of multi-session misses are counting, sum, or duration, and 0 of 230 evidence turns have claims. SQL does not fix a turn the retriever never returned (items 3, 6, and 8).

**Verdict.** Yes.

### 5b. Sprint 4b: make sum/count/latest accurate enough to inject

**Follow-up to item 5. Bar met for the four default routes (judged, Sprint 4b). Sprint 4c (free): latest 3/9 with 0 injected-but-wrong, date_diff 13/16 with 0; see item 5 and [`2026-12-12-sprint4c-quantity-exit.json`](../evals/longmemeval/500_run/artifacts/committed/2026-12-12-sprint4c-quantity-exit.json).**

**Sprint 4b status (2026-12-12): steps 1–3 done; the no-drop bar passed on the judged run. Ray decided the default routes: `quantity_aggregate_routes` is now `[date_diff, count, sum_money, sum_duration]`; `quantity_aggregate` stays default off and `latest` stays excluded.** Branch `feat/sprint4b-quantity-routes`. Exact SQL match, before → after ([`2026-12-12-sprint4b-quantity-exit.json`](../evals/longmemeval/500_run/artifacts/committed/2026-12-12-sprint4b-quantity-exit.json), `previous_run.aggregate_routes` → `aggregate_routes`):

| Route | Exact match | Injected but wrong |
|---|---|---|
| count | 1/7 → 2/7 | 3 → 1 |
| sum_money | 6/16 → 8/15 | 8 → 0 |
| sum_duration | 1/17 → 3/17 | 11 → 1 |
| latest | 2/9 → 2/9 | 2 → 2 (not proposed) |

Proposed for the judged run: `quantity_aggregate_4b` (date_diff, count, sum_money, sum_duration). It answers and judges only the 6 questions with new bytes, estimate $0.0313 (`judged_accuracy_flag_on`). Every other question carries its existing judgment by `injected_sha256`. The default stays `[date_diff]` until that run shows no question type dropping.

**Judged result** (`judged_accuracy_flag_on.fresh_judged_4b` and `combined_65` in the exit JSON, spend $0.067908): the 15 count/sum questions that changed judge 13/15 flag off and 13/15 on (0 gained, 0 lost; per type unchanged). Combined 65: 41/65 flag off, 43/65 flag on, where only the 15 are freshly judged and the 16 date_diff and 34 lookup/latest are derived by byte identity. No type drops, so the bar is met. count/sum add no measured gain; the 2 extra correct answers are date_diff.

**Follow-up (free, 2026-12-12): one-word items match inflected forms** (spec decision 24). It fixes d851d5ba ($2,500 → the gold $3,750) and changes no other aggregate value; sum_money is 8/15 with 0 injected-but-wrong, as measured in the exit JSON (`inflection_followup`). **Re-judge of d851d5ba (2026-12-12, Ray's yes, spend $0.006708):** with the 3,750 injection d851d5ba judges correct; flag off it is wrong (`inflection_followup.rejudge_run`). Fresh 15 count/sum: 13/15 flag off, 14/15 on. Combined 65: 41/65 flag off, 44/65 on (15 fresh, 50 derived). By type (off → on) multi-session 19/32 → 20/32, temporal-reasoning 12/20 → 14/20, the rest equal. No type drops. Total 4b judged spend $0.074616.

**Default changed (Ray's decision, 2026-12-12; spec decision 26):** `quantity_aggregate_routes` default is now `[date_diff, count, sum_money, sum_duration]`. `quantity_aggregate` stays default off; `latest` stays excluded. Evidence: fresh 15 count/sum 14/15 flag on vs 13/15 flag off; combined 65 44/65 vs 41/65; no type drops. The full Sprint 4 exit is **not** claimed: latest is still 2/9 exact with 2 injected-but-wrong.

**Goal.** Make the count, sum (money), duration and latest routes (dormant when this item was written; all in the default routes since Sprint 4c, decision 34) accurate enough, and cover distinct-thing counts, implicit single events, and running totals of two different things.

**Exact SQL match at the time of writing** (all routes, [`docs/evals/longmemeval/500_run/artifacts/committed/2026-12-11-sprint4-quantity-exit.json`](../evals/longmemeval/500_run/artifacts/committed/2026-12-11-sprint4-quantity-exit.json), `previous_run.aggregate_routes`): count 1/7, sum_duration 1/17, sum_money 6/16, latest 2/9. Judged with all routes on: 40/65 against 41/65 flag off; multi-session 19/32 → 16/32 (`judged_accuracy_flag_on.all_routes_run`). Current figures are in the item 5 exit status above.

**Bar.** With those routes on, no judged regression on any question type against the flag-off baseline, with the JSON path cited. `quantity_aggregate` stays default off until then.

### 6. Lexical arm and recency as its own RRF list

**Core. Sprint 5.** Status: Merged in #167 (main 1b470e4); v1.4.0 prepared on `chore/release-v1.4.0`. `lexical_arm`, `lexical_match` and `recency_rrf` default off.

**Goal.** Postgres `tsvector` on the served vector path, `lexical_arm` default off, plus recency as its own RRF list. Not a revived weighted sum (`docs/CORRECTIONS.md` #8). `ts_rank_cd` is not Okapi BM25. Current-and-previous rendering for knowledge-update stays behind the same flag rule.

**Spec.** [Temporal signal, lexical retrieval, and supersession](../superpowers/specs/2026-12-03-temporal-lexical-retrieval-design.md).

**Depends on.** Items 1 and 2.

**Exit.** Flag on: a turn under `min_similarity` with an exact rare token is returned for that owner only. The block stays inside the cap. Coverage JSON against flag off. Lexical p95 is reported; the spec's 30 ms figure is a target (`not run`). The v1.4.0 default flag is false.

**Exit status (2026-12-13, free run, no model calls).** Flag on, owner only: the integration test `tests/integration/test_lexical_arm.py::test_rare_token_under_min_similarity_returned_for_that_owner_only` returns an orthogonal-embedding turn (similarity 0.0, `min_similarity` 0.5) carrying a rare token for its owner and not for another owner, and every injected turn in all four 500-question phases belongs to the asking owner (`phases.*.foreign_owner_turns` 0, [`2026-12-13-sprint5-lexical-exit.json`](../evals/longmemeval/500_run/artifacts/committed/2026-12-13-sprint5-lexical-exit.json)). Cap: 0 of 500 blocks over the 1080-token cap by `count_tokens` with `lexical_arm` on (`phases.lexical.over_cap`, max 1064 tokens), with `lexical_match: any` (`phases.lexical_any.over_cap`) and with `recency_rrf` on (`phases.recency.over_cap`). Flag off is byte-identical to the Sprint 3 reference on 500/500 (`phases.off.reference_identical`), and 5 of those flag-off blocks are over the cap (`phases.off.over_cap`, max 1741 tokens): a pre-existing packer estimate (len/4 per tag), not changed here because fixing it changes flag-off bytes. Fixed afterwards by budgeting with the real token count: flag off over the cap 5 → 0, 495/500 flag-off blocks byte-identical (`rerun_after_rebase.flag_off`, [`2026-12-13-packer-real-token-budget.json`](../evals/longmemeval/500_run/artifacts/committed/2026-12-13-packer-real-token-budget.json)). Coverage against flag off (`phases.*.completeness`): `lexical_arm` with `lexical_match: all` changes 35 injections, turn recall up on 3 questions and down on 0, mean turn recall 0.6992 → 0.7023, questions with every gold session injected 353 → 352. `lexical_match: any` changes all 500, up 28 and down 36, 353 → 369. `recency_rrf` changes 404, up 27 and down 68, 353 → 336. Lexical p95: 5.48 ms with `all` (`phases.lexical.lexical_ms.p95`) and 142.0 ms with `any` (`phases.lexical_any.lexical_ms.p95`), against the spec's 30 ms target. Judged (paid, Ray's yes 2026-12-13, $0.154632 total, `spend_usd`, [`2026-12-13-sprint5-lexical-judged.json`](../evals/longmemeval/500_run/artifacts/committed/2026-12-13-sprint5-lexical-judged.json)): the 35 questions `lexical_arm` changed were re-answered by claude-sonnet-5 and judged by gpt-4o-mini, against the Sprint 3 flag-off answers judged by the same cheap judge. Flag off 29/35, flag on 28/35 (`flag_off_correct`, `flag_on_correct`); 1 question flipped to right and 2 to wrong (`flips`). Knowledge-update dropped 12/13 → 10/13 and multi-session rose 3/5 → 4/5 (`by_type`); projected over all 500 with the cheap judge, 331 → 330 (`all_500_with_cheap_judge`). That is a question-type drop, so under the decision-30 rule `lexical_arm` stays off. The v1.4.0 default for every new flag is false. Current-and-previous rendering (spec §3.3) and a separate fourth list inside `retrieve_hybrid` are not built and ride forward.

**LOE.** 1 spec day + 2 build days (estimate).

**ROI.** MEM-8 retrieval incompleteness is 67–80% of misses. Names and amounts are exact tokens.

**Verdict.** Yes.

### 7. Question-type routing

**Core. Sprint 6.** Status: Merged in #172 (main a8b156c); v1.5.0 prepared on `release/v1.5.0-prep`. `question_routing` and `hybrid_excerpts` default off; free exit run; judged accuracy not run; no default changed; exit not claimed. Spec: [question-type routing v0.2](../superpowers/specs/2026-12-13-question-type-routing-design.md).

**Sprint 6 exit status (free, [`2026-12-13-sprint6-routing-exit.json`](../evals/longmemeval/500_run/artifacts/committed/2026-12-13-sprint6-routing-exit.json)).** Agreement with the frozen label file ([`route_labels_500.json`](../evals/longmemeval/500_run/route_labels_500.json), rubric `sprint6-route-rubric-v1`): 353/500 = 0.706 (`agreement`); the router under-calls count, date_diff and latest (recall 0.0759, 0.2667, 0.1429). No lookup drop: 436/436 router-lookup questions byte-identical to flag off (`phases.routing.router_lookup_identical_to_off`). Aggregate line (Sprint 4c run): 29 of 31 lines on labeled aggregate questions, 0 wrong, 163 of 192 labeled aggregate questions get no line (`aggregate_targeting`). Routed paths change 1 injection; the latest block renders on 0 of 9 router-latest questions on this database (`phases.routing`). Hybrid: the facts-only render was the bug (coverage 0.012); `hybrid_excerpts` brings it to 0.718 against 0.706 flag off, and the fourth lexical list in `retrieve_hybrid` is built (0.716) (`phases.hybrid_*`). Judged accuracy: not run, so nothing joins the defaults under decision 30.

**Label file v2 (Ray's rulings, 2026-12-13).** v2 ([`route_labels_500_v2.json`](../evals/longmemeval/500_run/route_labels_500_v2.json)) applies Ray's 9 rulings to the frozen v1 file; v1 is unchanged. Agreement on v2 is 362/500 = 0.724 (`agree`, [`2026-12-13-sprint6-route-agreement-v2.json`](../evals/longmemeval/500_run/artifacts/committed/2026-12-13-sprint6-route-agreement-v2.json)). The remaining gap is mostly the keyword router's narrow `count` and `date_diff` patterns, which is later router-widening work (item 11 or a later router widening), not a label problem.

**Goal.** Keyword routes: `count`, `sum`, `date_diff`, `latest`, `lookup`. Lookup keeps today's path. A learned router is item 11 and has to beat these keywords.

**Spec.** Routing section of the [typed-fact spec](../superpowers/specs/2026-12-03-typed-fact-aggregation-design.md) and the [competitor comparison](superpowers/specs/2026-12-03-competitor-memory-comparison.md) §4.3.

**Depends on.** Item 5 for the aggregate routes. Item 2 to score misroutes.

**Exit.** Agreement with a hand-labeled route file cut from the finished 500. No lookup accuracy drop versus unrouted. Counting questions are the ones that receive the aggregate line when the flag is on. Temporal and knowledge-update routes are `not run` on the MEM-8 181, which has none of those questions.

**LOE.** 1 spec day + 2 build days (estimate).

**ROI.** Stops lookup questions paying a wide path. No MEM-8 misroute count exists.

**Verdict.** Yes.

### 8. Adaptive k

**Core as a measurement. Sprint 7.** Status: Merged in #174 (main ddd2363); v1.6.0 prepared on `release/v1.6.0-prep`. Built behind `adaptive_k` (default off); free exit recorded ([`2026-12-13-sprint7-adaptive-k-exit.json`](../evals/longmemeval/500_run/artifacts/committed/2026-12-13-sprint7-adaptive-k-exit.json)); judged run of the sessions arm on its 154 changed questions: 96 to 99 correct (+3, 0 flips to wrong, temporal-reasoning only; [`2026-12-13-sprint7-adaptive-sessions-judged.json`](../evals/longmemeval/500_run/artifacts/committed/2026-12-13-sprint7-adaptive-sessions-judged.json), cheap judge, 0.64 USD); gap arm, judged on its 119 changed questions: 78 to 78 correct (1 wrong-to-right, 1 right-to-wrong, multi-session; [`2026-12-13-sprint7-adaptive-gap-judged.json`](../evals/longmemeval/500_run/artifacts/committed/2026-12-13-sprint7-adaptive-gap-judged.json), cheap judge, 0.49 USD); the 10k cell is `not run`. The exit is not claimed and no default changes. Spec: [adaptive k](../superpowers/specs/2026-12-13-adaptive-k-design.md) v0.2.

**Goal.** After the fixed sweeps, add a stop rule: raise k until the similarity gap falls or the last batch adds no new session. Tiered pointers hold the tail. Do not change the default k or cap in this sprint.

**Spec.** Adaptive-depth section of the [competitor comparison](superpowers/specs/2026-12-03-competitor-memory-comparison.md) §4.4. Same-session quantity packing, if used, waits on item 5.

**Depends on.** Items 2 and 3. The fixed arms are already recorded.

**Exit.** Adaptive-arm JSON with coverage, accuracy, tokens, and p95. An arm over the graph-layer 300 ms budget at 10k turns is reported and is not the default. The 10k cell is `not run` until that corpus exists.

**LOE.** 1 spec day + 2 build days (estimate), plus answer-model spend (`unknown` $). Answer-only, so the runtime fits.

**ROI.** A stopping rule instead of guessing another fixed k. Item 3 already answered "is 12 too small."

**Verdict.** Yes for the measurement. Not for a silent default change.

**Follow-up (2026-12-14): recall-first packing.** The Sprint 8 floor ladder showed the similarity floor, not k, deleted the evidence; at floors of 0.45 or lower every k from 12 to 48 is identical and the cap binds. On Ray's go, vector-mode prefetch and `memory_search` no longer drop hits under `min_similarity`; the top-k is packed by score into the cap (default change, no flag; hybrid unchanged). Free exit: every gold session in the spans 353 → 381, turn recall 28 up and 0 down, empty blocks 16 → 0, over_cap 0, p95 0.1326 s ([`2026-12-14-recall-first-packing-exit.json`](../evals/longmemeval/500_run/artifacts/committed/2026-12-14-recall-first-packing-exit.json), [spec](../superpowers/specs/2026-12-14-recall-first-packing-design.md)). The next binding limit is the 1080 cap (oracle 452 at k12 f0.45, `2026-12-14-sprint8-floor-ladder-exit.json`).

**Follow-up (2026-12-14, Sprint 8b, free).** Cap sweep on recall-first main: every gold session in the spans goes 381 (cap 1080) → 392 (2000) → 448 (4000). That is not monotonic: span turn recall goes down on 32 / 29 questions, likely because extra hits displace the ±1 neighbors (not verified) ([`2026-12-14-sprint8b-cap-sweep-exit.json`](../evals/longmemeval/500_run/artifacts/committed/2026-12-14-sprint8b-cap-sweep-exit.json)). Reader triage of the 24 evidence-in-block wrong answers: 12 have the answer past the 600-character span window, all single-session-assistant ([`2026-12-14-sprint8b-reader-triage.json`](../evals/longmemeval/500_run/artifacts/committed/2026-12-14-sprint8b-reader-triage.json)). Candidate free next step: a window centered on the query match instead of the first 600 characters.


**Follow-up (2026-12-14, Sprint 9, free).** The cap sweep's turn-recall losses (32 at 2000, 29 at 4000) came from the reserve slice growing with the budget and taking all 4 full-span slots in rank order; the reserve slice is now sized from at most the served cap, and after the fix the losses are 0 / 0 (crowding check, not a flower vote; [docs/evals/longmemeval/500_run/artifacts/committed/2026-12-14-sprint9-packer-flower-exit.json](../evals/longmemeval/500_run/artifacts/committed/2026-12-14-sprint9-packer-flower-exit.json), phase_a_crowding_check). Binary verdict, packer vs flower at cap 1080: flower +-2 and SQL +-2 injected identical blocks on 500/500, so AGE does not win and the flower stays pane/topology only; the SQL window is the expansion candidate (gold sessions in spans 381 -> 409, mean turn recall 0.7354 -> 0.7301). Scored on their own buckets: match window puts the answer inside the rendered window for 10 of the 12 past-window questions (2 at base) with no recall change; pointer promotion gets every gold session into the spans for 18 of the 21 pointer-only-gold questions (0 at base) but drops mean turn recall overall to 0.6653. All flags defaulted off at merge (#178). **Default changed (Ray, 2026-12-14: "you choose the best defaults, but I will be suspicious of neither"): `span_window` now defaults to `match`; `span_window: head` restores the first-600-character rendering. `neighbor_radius`, `neighbor_source`, `pointer_promote` and the other off-by-default flags stay off. combo_sqlk2_window was not chosen because single-session-assistant turn recall falls 0.8036 -> 0.7321 and single-session-user 0.9688 -> 0.9453; pointer_promote was not chosen (mean turn recall 0.7354 -> 0.6653) ([`2026-12-14-sprint9-packer-flower-exit.json`](../evals/longmemeval/500_run/artifacts/committed/2026-12-14-sprint9-packer-flower-exit.json), `phases`). Decision 30 free half holds for match_window: `injected_but_wrong_gold_alternates` is 0 by construction (it renders no aggregate line or current/previous block, the same reading as the adaptive_k judged summary), and per-type mean turn recall is unchanged with 0 questions down in every type: knowledge-update 0.8194, multi-session 0.6743, single-session-assistant 0.8036, single-session-preference 0.7444, single-session-user 0.9688, temporal-reasoning 0.6033 (same file, `phases.match_window.completeness_by_type` and `turn_recall_moves_by_type`). The answer falls inside the rendered window for 10 of the 12 past-window questions (2 at base); across all 500, 9 questions gain the answer in a rendered window and 0 lose it (same file, `phases.match_window`). **The judged-run half of Decision 30 is NOT run** (no paid judged run exists; no credits spent). It needs a cheap judged run on the 141 of 500 questions whose injected bytes change (traces sprint9_base vs sprint9_match_window), estimated at about $0.58-$0.59 (derived: $0.004147 per question from 2026-12-13-sprint7-adaptive-gap-judged.json, $0.493555/119; $0.004172 from 2026-12-13-sprint7-adaptive-sessions-judged.json, $0.642539/154) once Ray adds credits.
### 9. One cached query-time extraction pass, counting questions only

**Optional. Sprint 8.** Status: Not started.

**Goal.** If a counting question still has no quantity rows after rules and retrieval, one extraction pass over the candidate turns, SQL for the count, cache with the span ids scanned. Second pass: no model. Not lookup, sum, or temporal. Not the default prefetch. Whether this may exceed 300 ms is an open decision.

**Spec.** Retrieval spec §3.4, narrowed to counting. [Phase 2 notes](superpowers/specs/2026-12-03-phase2-small-models-design.md) if the pass is a small model.

**Depends on.** Items 2, 3, 5, 7, and 8. Start only if the sweep JSON shows a counting residue the rules did not fill.

**Exit.** First pass: model calls ≤ counting questions. Second pass over the same span ids: 0. A cached count does not cover spans that were not scanned.

**LOE.** 1 spec day + 2 build days (estimate). Model dollars `unknown`.

**ROI.** MEM-8: only 3 (tiered off) and 1 (tiered on) misses had every evidence turn and still failed. The residue may be small. That is why the sprint tag is skippable.

**Verdict.** Maybe.

### 10. Docs-as-memory

**Optional. Sprint 9.** Status: Not started.

**Goal.** Deterministic Doc/Section/Symbol/ConfigKey graph linked to today's File/Imports ingest. No LLM, no supersession, commit-stamped. `doc_tools` default off. This repo first.

**Spec.** [Docs as memory](superpowers/specs/2026-12-03-docs-as-memory-design.md).

**Depends on.** Item 1. Not on items 5–9.

**Exit.** Fixture `doc_config` returns path and commit, not another owner's conversation. No secret-like config value in graph properties. No LLM call in the test.

**LOE.** 1 spec day + 2 build days (estimate). If the parsers do not fit, extra labels ride to the next patch.

**ROI.** Not the 49 multi-session misses. Contributor-facing doc search.

**Verdict.** Maybe.

### 11. Phase 2 small models, one at a time, including the background curator

**Optional. Sprint 10.** Status: Not started. One model per patch.

**Goal.** Local ONNX on a T1000 (4 GB) plus CPU, beside nomic, only where rules lost. Order: router head only if it beats item 7; salience head only if it beats `_is_noise` without dropping short facts; GLiNER-small; MiniLM-L6 reranker; DeBERTa-v3-small NLI. `bge-reranker-v2-m3` is out (568M parameters, cited in the Phase 2 note).

The curator is last in this sprint. It runs in GPU idle time, never on the prompt path, and maintains a rebuildable derived table: orphan and broken-row repair (#118's missing Turn vertices are the example; that fix is merged in #133, `8f7e95f`; leftover rows were not re-counted), typed facts ahead of a question, supersession marks, session and topic summaries, dedupe, and decay. Each derived row has source turn ids, a rule or model version, and summary plus hash only. Letta sleep-time agents are the prior art and they use a general LLM ([competitor comparison](superpowers/specs/2026-12-03-competitor-memory-comparison.md) §2.3).

**Spec.** [Phase 2 small models](superpowers/specs/2026-12-03-phase2-small-models-design.md).

**Depends on.** Items 1, 2, and 5 before GLiNER or the curator writes quantity rows. Item 7 before a learned router replaces keywords.

**Exit.** Per patch, a `docs/evals/` JSON with device, p50/p95, RSS, and the delta against the rule. Blank latency stays blank. Curator: delete the derived table, rerun, row count matches; deleting a source turn deletes its derived rows; prefetch does not call the curator.

**LOE.** 1 spec day + 2 build days per model (estimate). Six of those if the curator ships too. GPU p95 is `not run` until a T1000 is actually run. That wait is not agent time, and it does not move the Mon 1 Mar 2027 end of the window. A patch without a JSON does not claim the model.

**ROI.** Residue after items 3, 5, 6, and 8. MEM-8 does not by itself justify five models.

**Verdict.** Maybe. The curator stays Maybe even if one reranker later becomes Yes.

### 12. Throughput, poisoning, retention, and the 10M-turn test

**Optional. Sprint 11.** Status: Not started. The 10M-turn test is the last checkbox. v1.10.0 can ship without it. The Wed 17 Mar 2027 date is agent time for the harness. It is not a loaded 10M corpus. Ingest at that scale is DB-write bound and is outside the 2 build days.

**Goal.**

- Write throughput. Ray describes ingest as DB-write bound at about 600 s per question. **No source file in this repo.** Confirm or replace it with a named profile log. Update 2026-12-05: the full C3 profiles (on Ray's machine, summarised in [RUNBOOK](../evals/longmemeval/500_run/RUNBOOK.md#full-c3-run-2026-12-04-to-2026-12-05-measured-mixed-prepost-v25)) show the cost is the per-turn graph write (`graph_flower`, about 633 to 640 of 685 to 693 ms/turn). Before V25, it grew with database size. Update 2026-12-07: the clean V25 baseline (summarised in [RUNBOOK](../evals/longmemeval/500_run/RUNBOOK.md#clean-v25-full-c3-run-2026-12-05-ingest-baseline)) measured `graph_flower` at 65.12 to 65.91 of 121.6 to 122.6 ms/turn. Per-question ms/turn still grows with database size (first-eight mean 79.5–82.9, last-eight mean 160.5–162.4). Work is batched writes and `COPY`, plus async graph and embed writes, on item 1's batch interface.
- Memory-poisoning guard. Extend `tests/test_prompt_injection_safety.py`. No spec yet; name the check in the PR.
- Deletion and retention, with the owner-isolation test from item 4 still green.
- Live re-embedding when `embed_model` changes. Item 1's manifest already records the version.
- HNSW tuning and owner partitioning. The 10M-turn p95 is the last exit, `not run` until the corpus and the machine are named. Graph-layer 10k-turn budget: [2026-11-14 graph layer](../superpowers/specs/2026-11-14-graph-layer-design.md) §6 and §9. That 10k number is a target, not a result in this file.

**Depends on.** Item 1 for batched writes. Item 4's isolation test must stay green.

**Exit.** v1.9.0: the profiled seconds-per-question log, the poisoning test, and retention docs. v1.9.1: the 10M report, or no tag.

**LOE.** 1 spec day + 2 build days per slice (estimate): throughput, poisoning, retention, re-embed, then a separate slice for the 10M harness. The ingest itself is `unknown` wall-clock.

**ROI.** Scale and abuse resistance, not the MEM-8 49 misses.

**Verdict.** Maybe. Do not block earlier releases on a corpus that does not exist.

### 13. Background memory review

**Proposed. Not scheduled.** Status: Not started. Doc only; nothing is built.

**Goal.** A process that runs outside the turn-based path (never inside prefetch or sync_turn) and keeps reviewing stored memory to find and fix mishaps: bad or missing extraction, stale or contradicted facts, and duplicates. It works on the owner's stored rows only, owner-scoped, and logs each fix with its source ids so it can be reviewed and undone.

**Relation.** Overlaps the background curator in item 11; scope and model choice are open decisions. Any write it makes follows the same rules as today's write path (secret filtering, no raw text in shadow tables).

**Exit.** Not defined yet. A first exit would be a free count of the mishaps it finds on the *_eval database, before any fix is applied.

## Release engineering / CI-CD

Audit date 2026-12-03, updated 2026-12-04 from `.github/workflows/ci.yml` and `.github/workflows/librarian-health.yml` after #131. The GitHub settings page was not re-read. Ray's decision the same day is that the seven job names in the honesty log are the protected set.

### What exists

| Piece | Where | What it does |
|---|---|---|
| CI on pull requests, on push to `main`, on tags `v*`, and a daily cron `17 3 * * *` | `.github/workflows/ci.yml` | Not on push to other branches. A PR from a feature branch still runs CI. |
| Lint | `ci.yml` job `lint`, check name `ruff + mypy` | `ruff check` on `src`, `tests`, and the CI helper scripts named in the workflow, a write-path log grep, and `mypy`. Install is `pip install -e ".[dev]"`. |
| Property tests | `ci.yml` job `property` | `pytest tests/property` on Python 3.11 and 3.12. Check names `property tests (py3.11)` and `property tests (py3.12)`. |
| Integration from a fresh database | `ci.yml` job `integration`, check name `integration (pgvector service)` | Builds `docker/Dockerfile` as `hermes-memory-postgres:ci` (the project's AGE + pgvector image), starts it empty as `hermes_test`, runs `scripts/migrate.py`, then `pytest --migrate` for integration, store, and idempotent tests. A grep refuses `hermes_memory` in two test files. |
| Nightly embed smoke | `ci.yml` job `nightly-ollama-e2e` | `if: github.event_name == 'schedule'` only. Installs Ollama, `ollama pull nomic-embed-text`, runs `hermes-memory-verify --require-embed`. No paid model API. It does spend runner minutes and a model download. |
| Clean-venv wheel | `ci.yml` job `wheel`, check name `wheel (clean venv)` | Added in #131. Builds the wheel and installs it in an empty venv. Uploads `dist/*.whl`. Runs on pull requests, pushes to `main`, and `v*` tags. Skips the daily cron. |
| Schema from zero, upgrade, rollback | `ci.yml` job `schema`, check name `schema (fresh AGE)` | Added in #131. Migrations from zero on the AGE image, then upgrade from tag `v1.0.1` and rollback. That previous-tag argument stays `v1.0.1` until the v1.1.0 cut. Same triggers as the wheel job. |
| Tag release | `ci.yml` job `release`, check name `GitHub Release` | On `refs/tags/v*`, after lint, property, integration, `wheel (clean venv)`, `schema (fresh AGE)`, and `release gate (static)`. Checks the tag equals `v` + `pyproject.toml` version and that `CHANGELOG.md` has `## [$VERSION]`. Publishes a GitHub Release and attaches `dist/*.whl` from the clean-venv job. It does not publish that wheel to a package index. |
| Daily health smoke | `.github/workflows/librarian-health.yml` | Cron `0 9 * * *` and `workflow_dispatch`. Builds `docker/Dockerfile` (AGE + pgvector) and migrates `hermes_ci_health` on `127.0.0.1:5432`. The job creates that database and throws it away. It is not the operator database on port 5452, and it is not port 5450. On failure it opens a GitHub issue with `secrets.GITHUB_TOKEN`. |
| Operator release gate | `scripts/release_gate.py`, `ci.yml` job `release_gate`, check name `release gate (static)` | Default is offline static checks. The static command is the CI job (#131) on pull requests, pushes to `main`, and `v*` tags. `--live --execute` installs, verifies, uninstalls, and reinstalls in a temporary venv and temporary `HOME` against a release-gate database. It refuses ports 5450 and 5452. The live mode is not a CI job. |
| Eval DSN guard | `scripts/eval_memory.py`, `scripts/eval_golden_conversation.py` | Refuse a DSN unless the name matches `_eval\b` or `hermes_release_gate_`. The `_eval\b` form rejects `hermes_memory_eval_longmemeval_500`. Item 2 fixes the new harness. These scripts are not a CI job. |
| Release criteria | `RELEASE_CRITERIA.md` | A destination table, not a workflow. Its status snapshot is `origin/main` at `58e2662` (2026-09-08). It says a human-judged golden set in CI is Production (`RQ-PROD-1`) and does not block an MVP cut. Re-read before treating a row as closed. |
| "Required checks" | `scripts/pr-wait-and-fix.sh` | The comment says wait for property and integration, and continue if the watch times out or the checks are not required. That is not proof of branch protection. |

Other workflows (`opencode-*.yml`, `pr-review-autofix.yml`) are review bots. They read `secrets.MODEL_API_KEY` and `secrets.GITHUB_TOKEN`. They are not the test gate. No workflow file contains a key value. The benchmark smoke, when it needs a model, should use the existing secret **name** `MODEL_API_KEY` and must not print it.

### Gaps

| Gap | LOE (estimate) | ROI | Verdict | Money |
|---|---|---|---|---|
| Protecting the seven job names on `main`, and protecting `v*` tags against update or deletion, are GitHub settings. The settings page was not re-read on 2026-12-04. Ray's decision that day names the seven jobs as the protected set. Tag protection is still his settings step. | S, Ray's click | Red CI blocks merge. An existing tag cannot be moved. | Yes | No runner cost. |
| CI on push to feature branches, not only PRs and `main`. `ci.yml` `push.branches` is `[main]` plus tags. | S, under 1 agent-day | Agents see red before opening a PR. Duplicates PR CI if both run. | Maybe | Doubles runner minutes on branches that also open PRs. Prefer PR CI plus the daily cron unless a branch sits unpushed as a PR. |
| ~30-question benchmark smoke. Not in CI. | M, 2–3 agent-days, mostly item 2 | A standing signal that retrieval did not fall over. | Yes, split in two | **The fixture smoke (stub model, no `MODEL_API_KEY`) is runner minutes and belongs on every PR. A live answer-model smoke reads `secrets.MODEL_API_KEY` and costs money per run. Do not put the live one on every push or PR.** Weekly schedule or `workflow_dispatch` only. |
| Nightly or weekly longer benchmark (the widening arms, not 30 questions). The existing nightly job is Ollama embed verify, not LongMemEval. | M, 2–4 agent-days | Trend on the MEM-8 categories without blocking a PR. | Maybe | **Live arms cost answer-model and judge tokens every night. Weekly `workflow_dispatch` default, not a nightly, until a dollar figure exists (`unknown` now).** The Ollama nightly already spends a model download and runner time; leave it. |

#131 landed the free gaps: clean-venv wheel, migrations from zero, upgrade from `v1.0.1` and rollback, `release gate (static)` in Actions, the health smoke on the AGE image, and the wheel attached to the GitHub Release. The previous-tag argument stays `v1.0.1` until the v1.1.0 cut. Protecting those seven check names, and protecting `v*` tags, remain Ray's settings steps. The paid smokes stay off the PR path. Item 3's sweeps are Sprint 3, not the every-PR smoke.

## Landed

**#118 agtype parameter binding.** Merged in #133 (`8f7e95f`). Graph string values are bound as an agtype map. MEM-8 said 1,587 of 5,047 turns containing `$` lacked a Turn vertex. That count was not re-queried. The Sprint 1 landing gate counts embeddings (`embedding IS NOT NULL`), because the answer path is vector-only. Item 11's curator may still repair leftovers. It does not replace the fix.

## Backlog

Unordered. Optional. LOE is an estimate. An agent does not start one unless Ray pulls it into a sprint.

| Item | LOE (estimate) | ROI | Verdict |
|---|---|---|---|
| Branded CLI installer in an isolated venv | Shipped in v1.0.2 (#138). `hermes-memory-install` is the front door. The manifest can teach it new flags later. | The front door for v1.0.2. | Done in Sprint 0 |
| Repo cleanup and folder reorg | S–M, 1–3 agent-days | `format_injection` is defined in `provider_helpers.py`; the served prefetch only mentions it as a revert. Confirm no other caller before deleting. | Maybe |
| Docs consolidation | S–M, 1–3 agent-days | `docs/README.md` already says archived plans are not status. | Maybe |
| Spec 7 PR, rebase `wip/spec7` | S, 1–2 agent-days | Work-item splitting ([dev spec](hermes-memory-dev-spec.md) Spec 7). Not a MEM-8 lever. `wip/spec7` was not on origin at ls-remote on 2026-12-03. | Maybe |
| G5 hand check of about 30 items | S, about 1 agent-day plus Ray's review | Work-memory gate. "About 30" is Ray's count, not re-counted. | Maybe |
| BEAM, 1M–10M, after LongMemEval | L, 5–10 agent-days | Scale. No BEAM number from this session. After item 2, and not before the 500 finishes. Sits next to item 12, not instead of the 10M exit. | Maybe |
| #127 review nits | S, 0.5–1 agent-day | Unknown until the review is re-read. Do not invent the nits. | Maybe |
| Dual graph-path write tax and drift; query-time entity linking misses | M, 2–4 agent-days | The served path still sets graph paths to `[]` (`provider.py`). Measure the write tax before deleting a writer. | Maybe |
| Backup hygiene | M, 2–4 agent-days | See the notes under this table. | Maybe |
| `legacy/scripts/graph_extractor.py` dollar-quoting | S, 0.5–1 agent-day | Legacy script builds `$$` Cypher and escapes quotes itself. Not the live provider path. Same class of bug as #118. | Maybe |
| Stop inlining strings in `age_props` | S–M, 1–2 agent-days | `age_cypher.py` interpolates via `age_str`, which does escape `'` and `$`. The work is parameters, not "there is no escaping." | Maybe |
| MERGE of an undeclared label creates the vlabel | S, 0.5–1 agent-day | `docs/age-quirks.md` says pre-declare. Ray reports MERGE creates the label. Reproduce on `*_eval` before editing the doc. | Maybe |
| Contributor onboarding and one reference module | Moved into Sprint 1. The reference module is item 1's fixture. Onboarding is item 4. No new lane, so the Tue 22 Dec 2026 date stays. Work that does not fit rides the next tag. Active recruiting still waits on the readiness rule. Use `good first issue` and `help wanted` (the labels that exist) once Ray wants them on cuts. | A person can copy a module and follow a page. | Yes, in Sprint 1 |
| A second public roadmap | — | This file is the public roadmap. Do not write another. | No |

**Backup-hygiene notes.**

- `pg_dump` restoring AGE with a stale namespace OID: Ray's report. Not re-tested. No source file.
- HTTP embed prefixes: `Embedder.embed_texts` applies `_nomic_prefix` before the local/HTTP split (`src/hermes_librarian/embed.py`). On this branch the HTTP request receives the prefixed string. Re-read before patching.
- `HYBRID_AGE_EMBED_URL`: `load_dotenv_files` does `setdefault` for every `HYBRID_AGE_*` key (`config.py`). Reproduce the miss before changing the loader.

## Open decisions

Ray decides these. Agents do not.

1. Landing gate: decided 2026-12-04. Use embedded turns (`embedding IS NOT NULL`), because the answer path is vector-only. Turn vertices are not the gate.
2. Baseline `min_similarity`: decided 2026-12-04. Use the code default, 0.58, so the benchmark reflects what users get. 0.55 can be a later labelled arm. The harness records 0.58 on the baseline.
3. May a query-time model on a counting question exceed the 300 ms prefetch budget? Item 9 assumes yes, as a separate arm, not the default path.
4. Does a bare `$` mean USD, and is "three times" one row with `count_value = 3`? The typed-fact spec drafts yes. That draft is not a decision.
5. Sprint 4 exit bar: decided 2026-12-13 by Ray, who adopted spec decision 30 as written. A route may sit in the default `quantity_aggregate_routes` only when both hold on the reused V25 eval: (1) `injected_but_wrong_gold_alternates` is 0 for that route; (2) a judged run shows no question-type drop against flag off. Held-backs (no line, or a miss line) are safe and do not fail the bar; half (1) uses the gold-alternates scorer, not the strict first-number scorer. `quantity_aggregate` stays off until the broader Sprint 4 exit. Decision 26's default list stays; decision 30 is the ongoing gate for adding routes, including `latest`.
6. Sprint 4 item 5 names "the finished v1.0.1 500 JSON", which never existed. Decided 2026-12-13 by Ray: the Sprint 3 V25 baseline (0.662) is the stand-in (spec decision 31, [`docs/evals/longmemeval/500_run/artifacts/committed/2026-12-08-sprint3-baseline-gpt4o.json`](../evals/longmemeval/500_run/artifacts/committed/2026-12-08-sprint3-baseline-gpt4o.json)).
7. Sprint 1 S1 pinned `v1.0.2`; the judged 500 ran on the V25 build. Does it close S1? Decided 2026-12-13 by Ray: yes, it closes S1; the `v1.0.2` pin is waived (spec decision 32).
8. Sprint 3 arms `vector_k_24`, `cap_2000`, `cap_4000` and `combined_k48`: decided 2026-12-13 by Ray: descoped, not run (spec decision 33).
9. Sprint 1's test on an 8–16 GB machine: decided Dec 13, 2026 by Ray: descoped from the exit and stays not run (decision 35).

## Honesty log

- Finished LongMemEval-S accuracy on all 500: measured on the reused V25 eval database (Dec 8, 2026), answer model `anthropic/claude-sonnet-5`. Baseline 0.662 (331/500) with both the gpt-4o-mini and the gpt-4o judge; `vector_k_48` 0.664 (332/500) and `hybrid` 0.070 (35/500), both gpt-4o-mini judged. Sources: [`docs/evals/longmemeval/500_run/artifacts/committed/2026-12-08-sprint3-sweeps-mini-baseline.json`](../evals/longmemeval/500_run/artifacts/committed/2026-12-08-sprint3-sweeps-mini-baseline.json) and [`docs/evals/longmemeval/500_run/artifacts/committed/2026-12-08-sprint3-baseline-gpt4o.json`](../evals/longmemeval/500_run/artifacts/committed/2026-12-08-sprint3-baseline-gpt4o.json).
- Ingest seconds per question: the ~600 s note is still unsourced. The clean V25 full C3 run (2026-12-05, baseline) measured 7,327.879 to 7,394.915 s of question wall time per shard for 125 questions, about 58.6 to 59.2 s per question per shard with four shards in parallel, and `TIME_FULL_C3_V25 real=7402.552` s overall (~2 h 3 m). The mixed pre/post-V25 run the same day measured 41,762 to 41,882 s of question wall time per shard (~334 to 335 s per question) and is not the baseline. Summaries are in [RUNBOOK](../evals/longmemeval/500_run/RUNBOOK.md#clean-v25-full-c3-run-2026-12-05-ingest-baseline) and [RUNBOOK](../evals/longmemeval/500_run/RUNBOOK.md#full-c3-run-2026-12-04-to-2026-12-05-measured-mixed-prepost-v25); the profile files stay on Ray's machine.
- 2 h full-ingest target: **met**, accepted by Ray on 2026-12-07. The clean V25 run finished in `real=7402.552` s (~2 h 3 m). Timing work is settled for now. QA and accuracy on that ingest are **not measured yet**.
- T1000 latencies: `not run`.
- Dollar cost of a sweep arm: answer-model cost per arm (`answer_cost_usd`, Dec 8, 2026): baseline $2.307908, `vector_k_48` $2.307616, `hybrid` $1.629144. Source: [`docs/evals/longmemeval/500_run/artifacts/committed/2026-12-08-sprint3-sweeps-mini-baseline.json`](../evals/longmemeval/500_run/artifacts/committed/2026-12-08-sprint3-sweeps-mini-baseline.json). A live 30-question smoke: `unknown`.
- Required checks: on 2026-12-04 Ray decided the seven CI job names are the protected set (`ruff + mypy`, `property tests (py3.11)`, `property tests (py3.12)`, `integration (pgvector service)`, `wheel (clean venv)`, `schema (fresh AGE)`, `release gate (static)`). This file did not re-read the GitHub settings page.
- LOE ranges: estimates, 2026-12-03. Not velocity data.
- Accessibility and efficiency metrics (LLM calls per 100 turns, cost per correct answer, peak RAM, peak VRAM, CPU-only, offline, retrieval latency, ingestion throughput, bytes off the machine, per-module accuracy gain): the table in [docs/evals/accessibility-and-efficiency.md](../evals/accessibility-and-efficiency.md) records each figure with its source file, and a metric with no file stays **not measured yet**. For offline behavior and bytes sent off the machine, retrieval is measured; what remains unmeasured is egress and offline behavior for the answer call, the judge call and ingest. The 8–16 GB machine test is descoped (decision 35) and stays not run. See [docs/evals/accessibility-and-efficiency.md](../evals/accessibility-and-efficiency.md).

## Core work and decision points before the MVP acceptance

[Reconciliation #224](https://github.com/rubyrayjuntos/hermes-librarian/issues/224) records the sequence below. Work IDs subdivide ADR-001 without changing release criteria. A proposal needs a recorded review decision before implementation.

| Work | Disposition | Required evidence |
|---|---|---|
| HM-00C | [#220](https://github.com/rubyrayjuntos/hermes-librarian/issues/220) implemented by [#222](https://github.com/rubyrayjuntos/hermes-librarian/pull/222) | Embedded open and close only. Investigate cancellation in #230 and migration guidance in #231. |
| HM-00D.1 | [#223](https://github.com/rubyrayjuntos/hermes-librarian/pull/223) merged as `7fb854c` (final baseline revision `f39318d`). [#225](https://github.com/rubyrayjuntos/hermes-librarian/issues/225) is the retrospective register. | Review compatibility fixtures, known defects and unverified candidates separately. HM-00D.2 (actual parity) stays open. |
| HM-00E.1 | [#234](https://github.com/rubyrayjuntos/hermes-librarian/issues/234) is a design-only review. It authorizes no runtime work and no release clearance. | Agree on commits, scoped replay, receipt recovery and failure disclosure before any coding. |
| HM-00E.2–4 | Proposed after review | E.2 remember/status, E.3 authorized get/recall, E.4 flush and restart demonstration. Test distinct keys with identical text and same-key retries. These split the combined HM-00C–F item 1 for tracking; item 1 keeps its wording and scope. |
| HM-00D.2 and HM-00F | Proposed after baseline and core operations | Compare old and new Hermes bytes, then ordered authorized references across clients. Preserve the L0 public fallback while carrying per-request outcomes to the adapter. |

### Evidence labels before the MVP acceptance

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
