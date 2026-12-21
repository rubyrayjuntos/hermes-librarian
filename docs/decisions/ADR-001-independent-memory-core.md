# ADR-001 — Establishing an Independent Memory Core and Open Integration Architecture

**Status** · Accepted by Ray Swan on 16 December 2026 · [Review #216](https://github.com/rubyrayjuntos/hermes-librarian/pull/216)

**Date** · 16 December 2026

**Decision owner** · Project maintainer

**Scope** · Product boundary, integration contracts, compatibility and launch evidence

**Evidence baseline** · [rubyrayjuntos/hermes-librarian at 5a649cd7](https://github.com/rubyrayjuntos/hermes-librarian/commit/5a649cd7eade8ceb88c28554d06d233c5bfef1e0)

[Product vision](../../VISION.md) · [Principles](../../PRINCIPLES.md) · [Decision register](README.md)

## Decision

Build a local-first memory backend that applications can use independently of Hermes Agent. Keep **Hermes Librarian** as the first supported integration. Expose the complete existing independent core through a thin, capability-derived in-process Python port. The previously accepted isolated MCP experiment is retained as a separate exception, not an MVP deliverable.

The core decides which evidence an authorized caller may receive and why it qualifies; it owns embeddings, packing, budget enforcement and evidence rendering. Each adapter translates host inputs and places/delivers authorized output, including any host-only envelope; it must not recreate memory behavior. The host remains responsible for the answer it generates.

Keep one repository, one implementation of memory policy and the existing PostgreSQL storage stack. Start with an in-process library. A separate service, new product name and repository migration are independent decisions.

## Why decide now?

The existing [provider](https://github.com/rubyrayjuntos/hermes-librarian/blob/5a649cd7/src/hermes_librarian/provider.py) combines host callbacks, persistence, retrieval and prompt construction. Its fallback outside Hermes makes standalone execution plausible. That fallback alone gives other developers no stable contract for using memory.

The [MCP proposal, §§2–4](https://github.com/rubyrayjuntos/hermes-librarian/blob/5a649cd7/docs/superpowers/specs/2026-12-15-harness-agnostic-mcp-design.md) identifies a low-cost route through the provider. Adopting that route as the public API would make future clients depend on Hermes session assumptions and prompt formatting. Establishing the boundary now lets us retain working behavior while the interface is still inexpensive to change.

Presentation deserves its own tests. In the [LongMemEval-S comparison](https://github.com/rubyrayjuntos/hermes-librarian/blob/5a649cd7/docs/evals/longmemeval/500_run/artifacts/committed/2026-12-15-gap-ladder.json), changing from four 600-character spans to eight 400-character spans raised uncapped Sonnet accuracy from 365/500 to 403/500. Mean estimated context grew from 966.6 to 984.8 tokens. This result applies to that reader and configuration. It gives us a reason to preserve the Hermes formatter while making its inputs available to other callers.

## Architectural boundaries

Dependencies run from adapters through the public contract into the core. The core may use storage and inference components. It must never import a host adapter, require a Hermes profile or depend on an MCP session.

| Component | Owns | Boundary |
|---|---|---|
| Memory core | Write receipts, scope enforcement, persistence, extraction, ranking, embedding, evidence selection, packing, budgeting, rendering, validity and provenance | Returns structured records, existing rendered evidence and explicit outcomes. Host-only envelope and placement stay outside. |
| Python interface | Versioned request and response types, lifecycle, configuration and errors | Applications can open and close a local instance without installing an agent. |
| Hermes adapter | Plugin registration, profile mapping, automatic turn capture, prefetch invocation, host placement and shutdown callbacks | Preserves existing supported behavior and uses the same core policy as other callers. |
| MCP adapter | Local transport, tool schemas, input validation and capability discovery | Exposes only configured operations. A tool call provides no visibility into unsubmitted conversation turns. |
| Host application | Consent, capture policy, prompt placement and answer generation | May report which sources support an answer only when it has evidence for that attribution. |

### What crosses the boundary

The following historical starting contract is not a coverage quota. #310 requires full functional coverage derived from the reviewed inventory. Operation names below describe required behavior. Exact signatures belong in the API specification.

| Operation | Minimum contract |
|---|---|
| Open | Bind a trusted caller, owner, allowed scope and configuration. Reject missing or unauthorized scope before reading or writing. |
| Remember | Accept content, source reference, speaker or origin, event time and retry identifier. Return a receipt distinguishing pending, durable and rejected writes. Repeating a successful request must not duplicate the memory. |
| Recall | Accept a query, authorized scope and budget. Return ordered evidence, source references, validity when known, selection reasons, policy version and an explicit outcome. Distinguish no matches from unavailable retrieval. |
| Get | Resolve an authorized evidence reference. A missing or inaccessible record must not reveal another owner's data. |
| Close | Drain pending work within a declared time limit and report outstanding or failed writes. |

Correction, forgetting, history and explanation remain explicit capabilities. Advertise each only when its semantics and tests exist. Unsupported operations must return a clear capability error. No integration may silently substitute a weaker operation.

Document contract versions independently of product releases. Additive optional fields may appear within a compatible version. Changing field meaning, scope behavior or durability guarantees requires a new contract version and migration guidance.

### Evidence selected, evidence delivered, conclusions drawn

For a fixed request, the core returns ranked evidence with stable references. Core packing enforces the requested budget and renders evidence. An adapter may narrow disclosure for host delivery, without repacking or changing the memory algorithm. It must preserve the mapping from delivered spans to source references and identify omissions or truncation when tracing is enabled. Shared selection rules belong in the core.

For example, a user first says “Use the office address” and later says “Use my home address for this delivery.” A caller needs both the source and the limited scope of the exception. If the system cannot establish a permanent preference change, it must preserve that uncertainty. A trace can show which statements the host received. Establishing why a generated answer chose one requires additional evidence from the host.

The [current recall hook](https://github.com/rubyrayjuntos/hermes-librarian/blob/5a649cd7/src/hermes_librarian/provider.py#L2592-L2609) records counts. Those counts cannot reconstruct delivered evidence. Keep detailed manifests access-controlled and separate from routine operational logs. Preserve [capture-time pseudonymization](https://github.com/rubyrayjuntos/hermes-librarian/commit/692e3c5d). Report missing trace coverage explicitly.

## Trust and resource constraints

- Keep the first deployment local and single-operator. Bind the authorized owner through trusted application configuration. A caller label identifies the integration and grants no access. Ignore or reject attempts to override ownership through model-generated arguments.
- Treat sharing across applications as an explicit operator choice. Until the [§11 isolation findings](https://github.com/rubyrayjuntos/hermes-librarian/blob/5a649cd7/docs/specs/HERMES_MEMORY_SPEC.md#L533-L590) are resolved, use separate stores for independent trust domains. Do not promise complete erasure while deleted graph contributions can still affect retrieval.
- Default ingestion and retrieval must require zero generative model requests. Measure those requests separately from local embedding inference. Keep optional inference explicit and disclose where data is processed.
- Keep the MCP experiment local over standard input and output. Exclude remote listeners, administrative operations and autonomous transcript collection. Document the difference between explicit tool use and automatic Hermes callbacks.

## Accepted exception to release sequencing

Only an opt-in, disabled-by-default local MCP experiment over standard input and output is permitted early. Use synthetic data in an isolated evaluation store, require a trusted explicit owner and reject caller overrides. Exclude live memory, remote listeners, administration and automatic transcript capture. General MCP release still requires Phase 1 Production clearance. See [the governing specification, §§7 and 10](../specs/HERMES_MEMORY_SPEC.md). No other Phase 2 or Phase 3 work is exempt.

The standalone Python example can establish independence before MCP is ready. Integrity fixes proceed in parallel. The experiment cannot waive any [release criterion](https://github.com/rubyrayjuntos/hermes-librarian/blob/5a649cd7/RELEASE_CRITERIA.md).

## Migration and verification

The [#310](https://github.com/rubyrayjuntos/hermes-librarian/issues/310) amendment controls MVP sequencing and acceptance: complete inventory first, full core/API parity via standalone direct API; host integration delivery and cutover deferred to #353. HM-00 milestones below retain engineering/evidence intent, not a second release gate. No new integration or service is required.

Capture current behavior before extraction. Move one operation at a time behind the new interface. Keep the existing provider operational and unchanged as comparator until the separately approved #353 integration cutover. Avoid writing the same turn through both paths.

| Work | Evidence required for completion |
|---|---|
| HM-00A · Record the decision | Maintainer records acceptance and date. The specification, roadmap and MCP proposal agree on the exception and its limits. |
| HM-00B · Define the contract | Publish versioned schemas, errors and examples covering successful, empty, unavailable, pending, rejected and unauthorized outcomes. |
| HM-00C · Remove host dependencies | CI installs and opens the core without Hermes Agent, an MCP SDK, a Hermes home directory or host configuration. An import check prevents reverse dependencies. |
| HM-00D · Preserve Hermes behavior | MVP: compare frozen legacy provider behavior with standalone API on matched fixtures using real migrated stores; #353 separately verifies the new Hermes provider. Require identical rendered bytes, selected references and ordering under the same configuration. Review intentional changes separately. |
| HM-00E · Prove standalone persistence | A Python process stores a unique fact and confirms durability. A fresh process recalls it and resolves the original source. Retry the write and confirm one stored record. Observe zero generative calls. |
| HM-00F · Prove common semantics | MVP: compare independent API to the frozen legacy Hermes behavior with matched owner, snapshot, budget and policy; #353 later repeats through the new Hermes adapter. Compare ordered references before rendering. Require zero unexplained differences and zero unauthorized records. |
| HM-00G · Validate MCP experimentally | An independent client repeats the persistence and scope tests without Hermes installed. Missing owner fails at startup. A supplied owner override cannot expand access. Document which lifecycle events the client supplies. |
| HM-00H · Protect existing installations | MVP: verify isolated core package and persistence/restart; preserve existing installs. #353 separately verifies Hermes adapter install, upgrade and rollback on disposable data. Preserve plugin ID, configuration, source identifiers and stored memories. Confirm the advertised install reference resolves. |

For each check, retain the revision, environment, fixture version, command and result. If parity fails, keep the existing Hermes path active and isolate the failing change. Rehearse restoration from backup before any irreversible schema change. The first extraction should require no database migration.

### Launch decision

Resume broad publicity for an **independent backend** once the #310 standalone gate is accepted with required HM-00 evidence and applicable release blockers resolved. Include a runnable standalone example and known trust boundaries; new Hermes adapter claims await #353. Claim experimental MCP compatibility only after HM-00G passes under the approved exception. A production MCP announcement requires its separate release gate.

## Alternatives and consequences

| Alternative | Advantage | Reason for declining now |
|---|---|---|
| Keep Hermes as the sole product | Lowest maintenance cost | Other callers must adopt host-specific lifecycle and presentation assumptions. |
| Wrap the provider directly in MCP | Fastest interoperability demonstration | Makes a host adapter the dependency of another adapter and leaves evidence tied to prompt output. |
| Start with a standalone network service | Centralizes access for multiple applications | Adds deployment, authorization and operational work before a second caller has validated the contract. |

The chosen design adds a compatibility suite, API maintenance and explicit lifecycle handling. It lets contributors improve retrieval once for every integration and test presentation independently. We accept the cost of maintaining the Python contract while limiting the initial implementation to two callers.

## Reconsideration

Revisit the boundary if equivalent operations repeatedly require host-specific branches in the core, if measured overhead exceeds the agreed release budget, or if independent applications require concurrent service access that the in-process model cannot safely provide. Record the failing scenario and compare alternatives before changing the contract.

A new brand, repository split, HTTP service, multi-tenant hosting, additional storage engines and a module marketplace remain separate decisions. Acceptance establishes architectural direction. Implementation status belongs in the linked work items and release evidence.
