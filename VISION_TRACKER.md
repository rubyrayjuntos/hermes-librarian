# Vision tracker

**Controlling MVP scope (maintainer-approved 2026-12-21):** [#310](https://github.com/rubyrayjuntos/hermes-librarian/issues/310) defines the sprint, MVP-AC-01–11; the [version-controlled contract](docs/reports/Castellan-MVP-Sprint-Contract-Reconciliation.md) and companion inventory/evidence hydrate it. `RELEASE_CRITERIA.md` owns acceptance status. The independent castellan-mem preserves all existing memory functionality (including embedding, ingestion, graph construction, retrieval, packing, evidence rendering, durability, stewardship and optional paths). castellan-api is the thin authorized functional port covering the complete core inventory, not a fixed operation count. Core owns resource, session and turn lifecycle with typed outcome/config/authority contracts. The new Hermes adapter and host cutover are separate post-MVP initiative #353; legacy provider remains operational, and MVP verifies existing memory behavior independently through the API. Host-only registration/translation/placement is deferred; all underlying memory functions remain mandatory. No new integrations, network transport, schema redesign or algorithm changes. This is the approved target, not evidence of implementation or release acceptance. Existing figures, denominators and exclusions are historical; measure complete authorized-operation coverage against the reviewed inventory, not seven calls. No KPI claim from this change.

[Vision](VISION.md) → key performance indicators (KPIs) → [roadmap](ROADMAP.md#outcome-map) → [issues](https://github.com/rubyrayjuntos/hermes-librarian/issues) → verification → updated measurements

**Initial assessment · 16 December 2026 · [Source baseline](https://github.com/rubyrayjuntos/hermes-librarian/blob/5a649cd7eade8ceb88c28554d06d233c5bfef1e0/docs/specs/HERMES_MEMORY_SPEC.md)**

The current product is a Hermes Agent provider for one local operator. Standalone Python use is an accepted objective. Only the isolated local MCP experiment is authorized early. Neither is claimed as delivered. The [decision register](docs/decisions/README.md) records their status. Separate stores remain appropriate for independent trust domains while graph influence persists.

## Two questions for every baseline

**How well did the system work?** Report task success, latency and resources alongside the simplest credible alternative. **Did it handle the memory responsibly?** Test what it should retain, withhold, disclose and correct. These questions apply across all six outcomes and ten KPIs.

Use the [baseline review](docs/evals/guardian-baselines.md) to record both findings side by side. K8 counts generative calls only. K6 measures source resolution only. Neither establishes overall efficiency or trustworthiness. Record qualitative judgments with the scenario, evidence and reviewer rationale. No combined trust score.

## Scorecard

The six [vision outcomes](VISION.md#what-people-should-be-able-to-count-on) map to K1–K3 (freedom to change tools), K4–K5 (control), K6–K7 (evidence), K9 (context), K8 (computation) and K10 (contribution).

Each KPI measures one aspect of a vision outcome. Targets guide controlled evaluations. They do not change [release criteria](RELEASE_CRITERIA.md). Maturity describes available capabilities. Only the observed column records performance. A missing result is unknown, even where a known counterexample already rules out a perfect score.

| KPI | Vision outcome | Measure | Evaluation target | Observed | Maturity |
|---|---|---|---|---|---|
| K1 | Application independence | Standalone cases that persist and resolve a source after restart without Hermes / all standalone cases | 100% | Unmeasured | Foundational |
| K2 | Open interoperability | Matched requests returning equivalent authorized evidence across two clients / all paired requests | 100% | Unmeasured | Defined |
| K3 | Knowledge continuity | Tool-switch cases preserving the current fact, exception and sources / all tool-switch cases | 100% | Unmeasured | Partial |
| K4 | Ownership | Isolation cases with unauthorized content or influence on ranking / all isolation cases | 0% | Unmeasured | Partial |
| K5 | Verifiable forgetting | Deletion cases matching a clean rebuild across supported projections / all deletion cases | 100% | Unmeasured | Partial |
| K6 | Provenance | Delivered spans resolving to an authorized source at delivery / all delivered spans | 100% | Unmeasured | Partial |
| K7 | Explainable recall | Sampled recalls with independently reproducible selection reasons and delivered references / all sampled recalls | 100% | Unmeasured | Foundational |
| K8 | Purposeful computation | Observed generative requests during default writes and retrievals / 1,000 operations of each type | 0 per 1,000 for each | Unmeasured | Partial |
| K9 | Purpose-aware memory | Correct current preference and scope / all labeled preference scenarios, including exceptions | ≥85% on ≥100 cases | Unmeasured | Foundational |
| K10 | Modular extensibility | Interchangeable implementations passing one shared contract without core edits | ≥2 | Unmeasured | Partial |

## Current evidence and next checks

| KPI | Evidence and remaining work | Proposed work ID |
|---|---|---|
| K1 | The [provider](https://github.com/rubyrayjuntos/hermes-librarian/blob/5a649cd7eade8ceb88c28554d06d233c5bfef1e0/src/hermes_librarian/provider.py) has a fallback import. Embedded open/close is documented below. Standalone persistence and source resolution remain unmeasured. | HM-00C/E |
| K2 | [ADR-001](docs/decisions/ADR-001-independent-memory-core.md) defines parity checks. The [MCP design](https://github.com/rubyrayjuntos/hermes-librarian/blob/5a649cd7eade8ceb88c28554d06d233c5bfef1e0/docs/superpowers/specs/2026-12-15-harness-agnostic-mcp-design.md) remains a proposal. | HM-00F/G |
| K3 | [Persistent storage](https://github.com/rubyrayjuntos/hermes-librarian/blob/5a649cd7eade8ceb88c28554d06d233c5bfef1e0/src/hermes_librarian/store.py) supports recall within the provider. Test a correction across clients. | HM-00E/F |
| K4 | [ISO-F1/F2](https://github.com/rubyrayjuntos/hermes-librarian/blob/5a649cd7eade8ceb88c28554d06d233c5bfef1e0/tests/property/test_owner_leakage.py#L266-L307) document cross-owner influence. Add missing-owner refusal cases for ISO-F4. | HM-03/05 |
| K5 | [ISO-F3](https://github.com/rubyrayjuntos/hermes-librarian/blob/5a649cd7eade8ceb88c28554d06d233c5bfef1e0/tests/property/test_owner_leakage.py#L314-L322) identifies residual graph influence. Include graph scores in comparisons. | HM-04 |
| K6 | [Graph provenance](https://github.com/rubyrayjuntos/hermes-librarian/blob/5a649cd7eade8ceb88c28554d06d233c5bfef1e0/src/hermes_librarian/provider.py#L2019-L2049) covers part of the path. Trace final delivered spans, including truncations. | HM-06 |
| K7 | [Recall events](https://github.com/rubyrayjuntos/hermes-librarian/blob/5a649cd7eade8ceb88c28554d06d233c5bfef1e0/src/hermes_librarian/provider.py#L2592-L2609) record counts. Include capture failures in the denominator. Host answer attribution needs separate evidence. | HM-07/08 |
| K8 | [Rules are the default](https://github.com/rubyrayjuntos/hermes-librarian/blob/5a649cd7eade8ceb88c28554d06d233c5bfef1e0/src/hermes_librarian/config.py#L59-L69). The [benchmark field](https://github.com/rubyrayjuntos/hermes-librarian/blob/5a649cd7eade8ceb88c28554d06d233c5bfef1e0/docs/evals/longmemeval/500_run/scripts/lme_gap_ladder.py#L354) is a constant. Instrument calls and report embedding cost and retrieval quality separately. | HM-09/10/11 |
| K9 | [Claim handling](https://github.com/rubyrayjuntos/hermes-librarian/blob/5a649cd7eade8ceb88c28554d06d233c5bfef1e0/docs/specs/HERMES_MEMORY_SPEC.md#L352-L369) provides a starting point. Score scoped corrections separately from reader accuracy. | HM-12/13 |
| K10 | The [module contract](https://github.com/rubyrayjuntos/hermes-librarian/blob/5a649cd7eade8ceb88c28554d06d233c5bfef1e0/CONTRIBUTING.md) defines a starting point. Verify substitution and disabled behavior. | HM-14 |

## Stewardship and performance baseline

These companion observations qualify every relevant KPI. No paired baseline has been recorded here yet. Existing measurements retain their original scope.

| Question | Evidence to record | Related KPIs | Paired result |
|---|---|---|---|
| Fast and useful? | Correct outcomes, p50 and p95 latency, failures and timeouts | K1–K3, K8 | Pending |
| Efficient and simple? | Resource use per correct outcome and review of a simpler alternative | K8, K10 | Pending |
| Cautious and helpful? | Inappropriate retention, inappropriate exposure and unnecessary withholding counted separately | K3–K5, K9 | Pending |
| Transparent? | Can a person verify the source, scope and uncertainty, including an unsupported claim? | K6, K7 | Pending |
| Responsive to correction? | Independent check after correction, restart and deletion, with residual effects disclosed | K3–K5, K9 | Pending |

## Authority checks

[ADR-003](docs/decisions/ADR-003-identity-and-authority.md) adds supporting checks to the existing scorecard. All are **unmeasured**. Report counts and denominators separately per mode with synthetic fixtures. Empty samples remain unmeasured.

| Promise | Check | Target |
|---|---|---|
| Yours · K4 | Operations with an observed authority decision / all attempted operations across the approved functional API inventory (historical seven-call measurement scope retained in prior records) | 100% |
| Yours · K4 | Unauthorized disclosures, ranking influences and mutations across negative cases | 0 each |
| Accountable · K6–K7 | Privileged successes with authorized, attributable evidence / all privileged successes | 100% |
| Yours · K1 | External identity services required by a clean local install | 0 |

## Supporting evidence from core work

[Reconciliation #224](https://github.com/rubyrayjuntos/hermes-librarian/issues/224) preserves the initial scorecard. None of the following tests measures its full KPI denominator.

| KPI | Evidence accumulated | Missing check |
|---|---|---|
| K1, K4 | [Embedded lifecycle at d15b574](https://github.com/rubyrayjuntos/hermes-librarian/blob/d15b57401d5e47262c338e08b9ee4442f1743db5/docs/specs/memory-core/v0.1/embedded-lifecycle.md) covers open and close, release on exit, grant denial before storage access, revocation before the next protected call, copied-handle rejection and schema-failure release (integration and property tests). An import-level check (`test_open_path_imports_no_host_or_model_dependency`) is not a clean-wheel install test. | Restart with durable writes and source resolution (K1 unmeasured). Lifecycle tests do not measure cross-owner ranking. The ISO-F1–F3 strict xfails in `tests/property/test_owner_leakage.py` remain known failures on main. Profile boundaries (#9, #14) are untested. |
| K2, K6, K7 | [Baseline merged at 7fb854c](https://github.com/rubyrayjuntos/hermes-librarian/blob/7fb854c9cf256ce2982431a144bb3a7d0b769014/docs/specs/memory-core/v0.1/hermes-behavior-baseline.md) describes one adapter, evidence bins and empty rendering. It does not measure matched clients (K2), delivered-span source resolution (K6) or recall reasons (K7). | Compare clients on matched input. Independently resolve delivered references and reconstruct decisions. |
| K8 | [#223](https://github.com/rubyrayjuntos/hermes-librarian/pull/223) instruments one extractor class under default configuration. It is not a system-wide count. | Count every generative route for the specified writes and retrievals. Report local inference separately. |

Source commits: `d15b574` (main after #222), `5a649cd` (tracker baseline), `7fb854c` (main after #223), `f39318d` (final baseline revision). Exclusions: non-extractor generative clients (K8); profile-scoped identity (#9, #14); assistant provenance beyond the golden fixture; partial degradation, which the core does not yet define; and the historical Hermes adapter rendering exclusion; core-owned rendering is now in the MVP inventory.

No performance result is recorded for core work. Token-budget tests check renderer output size and are not performance evidence. For stewardship, NULL embedding persistence, known write loss and expected isolation failures must remain visible separately. A green suite with expected failures cannot establish custody or isolation.

## Recording a measurement

Use a versioned, nonempty test set. Record expected outcomes before running it. Include errors and dropped cases, identify exclusions, and report absolute failures alongside rates. A single unauthorized disclosure requires investigation regardless of the aggregate. For K8 report writes and recalls separately with actual operation counts. For K10 name each implementation and the contract version.

At each relevant delivery, append a dated row below and update the observed value with a link to that evidence. Preserve earlier rows. A reviewer checks that the evidence supports the stated outcome and records regressions. When a definition changes, version it and establish a comparable baseline before claiming improvement.

| Date | KPI and definition version | Revision and fixture | Counts and result | Evidence and limitations | Issue or PR |
|---|---|---|---|---|---|

Maturity terms apply to the stated scope. **Envisioned** means an outcome is described. **Defined** adds acceptance checks. **Foundational** means supporting mechanisms exist. **Partial** means some intended behavior works. **Implemented** covers all declared behavior. **Validated** requires reproducible evidence meeting the agreed target.
