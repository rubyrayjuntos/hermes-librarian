---
spec_id: HM-00B
title: Castellan MVP capability-derived API contract
status: proposed
vision_outcome: V3
primary_kpi: K6 · Provenance
roadmap_objective: Core and local service
issues: [310, 313, 322, 323, 324, 325, 327, 343, 344, 387]
release_rows: [MVP-AC-04, MVP-AC-05, MVP-AC-09, MVP-AC-10, BETA-02]
supersedes: []
superseded_by:
---

# HM-00B — Castellan MVP capability-derived API contract

**Design proposal for Ray's review, 2026-12-21; not a stable implementation or acceptance verdict.** [#310](https://github.com/rubyrayjuntos/hermes-librarian/issues/310) is controlling. [#343](https://github.com/rubyrayjuntos/hermes-librarian/issues/343) accepted N=54, B=45, M=8 and archived-only CAP-060; [#354](https://github.com/rubyrayjuntos/hermes-librarian/pull/354) merged the [verification ledger](../../reports/castellan-capability-parity.md). Design pin [3723f0281c1b3cdaec970646b9a57fb9914b677d](https://github.com/rubyrayjuntos/hermes-librarian/commit/3723f0281c1b3cdaec970646b9a57fb9914b677d); source pins in ledger. Historical [HM-00B draft](../memory-core/v0.1/README.md), [HM-00C lifecycle](../memory-core/v0.1/embedded-lifecycle.md), [exchange schema](../memory-core/v0.1/exchange.schema.json) and examples remain available. This fragment proposes the complete additional logical surface; does not replace/change historical v0.1 exchange schemas or freeze a version/signature without review. [ADR-001](../../decisions/ADR-001-independent-memory-core.md), [002](../../decisions/ADR-002-memory-custody.md), [003](../../decisions/ADR-003-identity-and-authority.md), [004](../../decisions/ADR-004-information-fidelity.md), [005](../../decisions/ADR-005-spec-fragments-generated-views.md). Trace K6 (D2's inherited KPI per #333), supporting K1/K3/K4/K7/K8/K10; [ROADMAP](../../../ROADMAP.md#core-and-local-service), [#313](https://github.com/rubyrayjuntos/hermes-librarian/issues/313), [#327](https://github.com/rubyrayjuntos/hermes-librarian/issues/327).

## 1. Public port and ownership

- In-process Python package, retain existing `castellan` import (replaced for the 2.0.0 beta by `castellan_mem`, see [CASTELLAN-PACKAGE](CASTELLAN-PACKAGE.md)) and opaque authorized handle/Subject interface. Use async-first calls compatible with existing `open_castellan` context manager and explicit observable orderly close; an adapter may later bridge sync hooks. No new service/HTTP transport, new adapter, dependency on Hermes home/config/provider, DB schema, wire schema, or new ranking/capture algorithms.
- One API boundary with separately granted ordinary memory, trusted operator inspection and trusted maintenance capabilities. These are authority classes, not three services/packages. Public consumers use only this boundary. Core implements work from inventory, owns pool, migration guard, models/cache, ordered queue/outbox, graph/SQL, session state, budgets, interpretation/packing/rendering, audit, recovery, cleanup. Thin API authenticates/binds, validates typed inputs, dispatches existing use-cases and projects safe typed results. No direct SQL from API or client; no raw store/pool/connection handle, arbitrary SQL/Cypher/command or untyped method router exposed.
- A capability can be exercised via an orchestration (embedding, scoring, extraction, packing, graph math) rather than its own public function. Standalone consumers must be able to trigger and observe each N/B path, including optional flags, on authorized data. No endpoint-count target. M-01–08 are host-only obligations of #353, not runtime gates; existing graph HTTP/UI, CLI presentation and evaluation/scoring wrappers remain untouched as consumers/comparators; their underlying memory operations are covered. CAP-060 remains archived-only.
- **Existing implementation is not complete:** [src/castellan/operations.py](https://github.com/rubyrayjuntos/hermes-librarian/blob/3723f0281c1b3cdaec970646b9a57fb9914b677d/src/castellan/operations.py) already exposes direct-commit key-based remember/status, lexical recall/get over Castellan-tagged memory_entries, unsettled flush; no embedding on remember, no durable cross-process retry proof, no decision capture, no extraction. [lifecycle.py](https://github.com/rubyrayjuntos/hermes-librarian/blob/3723f0281c1b3cdaec970646b9a57fb9914b677d/src/castellan/lifecycle.py) opens pre-migrated store and invalidates handle on exit; pool hard-close fallback is not legacy retryable drain semantics. [packing.py](https://github.com/rubyrayjuntos/hermes-librarian/blob/3723f0281c1b3cdaec970646b9a57fb9914b677d/src/castellan/packing.py) is shared renderer wrapper, not entire prefetch. Reuse valid portions; neither characterize these as full parity nor remove their existing observable behavior.

## 2. Proposed interface, inputs and outcomes

Names below describe typed use-cases and distinguish legacy compatibility lanes; actual Python binding names, dataclass member names and overloads are proposed for review, not a new exchange format. Every data-bearing call takes the opaque scoped handle and verified caller (or a bound session/turn token plus caller); the API never trusts owner/profile fields supplied by a model. Settings and operation-specific request records use existing fields/defaults and explicitly distinguish unspecified from false/zero. Configuration resolves in trusted host bootstrap; no raw host dictionary passed into core, no mandatory config file. Existing secret settings stay redacted. No caller-provided identity override. Optional modules remain off by default.

### 2.1 Resource, session and turn lifecycle

| Operation | Input | Output / guarantee | Authority / delivery |
|---|---|---|---|
| configure | Typed resolved configuration and existing option schema/defaults; DSN secret, graph, embedding settings/model/dimension, retrieval/budget/mode/extraction/queue/audit knobs; preserve existing precedence before binding | Validated settings or typed configuration/unsupported dependency error; secret-safe option descriptors; no automatic host config persistence | trusted bootstrap; no credentials in diagnostics |
| availability | resolved configuration/dependency check | available/unavailable + safe reason; no network check claimed | trusted bootstrap; no ambient Hermes |
| open | existing config, policy, caller, version, principal, owner, scope; owner/scope verified by policy | opaque handle, supported capability/config view; schema/version/migration readiness check; actual pool/model warmup ownership; failure cleanup | open grant; existing context manager retained, explicit close contract below |
| readiness / health | handle or authorized resource probe with bounded deadline; configuration availability distinct | ready/not_ready/unavailable/timeout; live health describes storage, model readiness, queue and audit only as observable; privileged diagnostics separate | ordinary readiness safe subset, operator detailed health |
| start_session | verified scope + existing session identifier and allowed generic provenance metadata | opaque session binding; preserve owner/shared/session settings, initialized state, no new pool for each session; explicit invalid/closed/outcome | bound owner/scope; session IDs never authority |
| start_turn | session, existing turn identifier/number and message where applicable | reset configured tool-call quota, no carry-over; no admission/write side effect | authorized session |
| end_session | bound session, existing final event/messages only where consumed, bounded timeout | observed drain result, scoped batch flush and optional work-segment scheduling; timeout/degraded/idle fallback visible; does not close runtime | authorized session; preserve runtime queue join boundary (not promise session-only queue) |
| close / shutdown | bound resource, deadline; explicit close even if authorization revoked for cleanup | complete/incomplete or typed pending/failed/unknown; stop admission, drain, release replay claims, close pool/loop/model resources; retry incomplete cleanup; no false audit settlement | owner of resource; no new content access on revoked grant; context manager exit invokes cleanup |

Source: [provider initialization/availability](https://github.com/rubyrayjuntos/hermes-librarian/blob/3723f0281c1b3cdaec970646b9a57fb9914b677d/src/hermes_librarian/provider.py#L186-L333), [warmup](https://github.com/rubyrayjuntos/hermes-librarian/blob/3723f0281c1b3cdaec970646b9a57fb9914b677d/src/hermes_librarian/provider.py#L1363-L1430), [session end](https://github.com/rubyrayjuntos/hermes-librarian/blob/3723f0281c1b3cdaec970646b9a57fb9914b677d/src/hermes_librarian/provider.py#L2178-L2236), [turn quota](https://github.com/rubyrayjuntos/hermes-librarian/blob/3723f0281c1b3cdaec970646b9a57fb9914b677d/src/hermes_librarian/provider.py#L2324-L2373), [shutdown](https://github.com/rubyrayjuntos/hermes-librarian/blob/3723f0281c1b3cdaec970646b9a57fb9914b677d/src/hermes_librarian/provider.py#L2705-L2851). Session start/turn/end are generic lifecycle operations, not Hermes event hooks. Session switch/reinitialize and rolling query state must be characterized under B-03/05/20 before freezing state ownership; no new session policy or cross-owner leakage permitted.

### 2.2 Ingestion, custody and explicit mutations

| Operation | Input | Result and compatibility |
|---|---|---|
| record_turn | session; user_content and assistant_content (or typed existing role event sequence), optional existing captured_at and actual message/tool-event payload only where work_capture consumes it | per-role outcome and existing operation/ref IDs where available; ordered user then assistant, blank/noise filtering and existing capture bounds; current previous-turn tracking, rolling topics, canonical persistence, embedding, graph flower/nouns/passports/reception, claims/extraction jobs and optional work event capture; typed admitted/committed/known refusal/unconfirmed/filtered with durable/search readiness distinct |
| mutate_memory | handle/session; action add/replace/remove, target user/memory, content, existing metadata (old_text/replaces, file/session/taxonomy where used) | current enqueue, taxonomic defaults, hash, scope and storage/graph effects; replace without old text follows existing ordinary upsert branch, not broad deletion; unsupported target/action refused without work; no arbitrary record deletion API |
| remember | exact existing key, source, origin, text, at (offset/UTC) | preserve current HM-00B tagged-source behavior and result classes; actual direct commit is durable only with resolved receipt/ref; same key/payload retry, key_conflict or unconfirmed. Do not use this provisional path as substitute for existing conversation/mutation ingestion |
| write_status / status | write op ID or existing receipt ID as distinct typed selector; no caller owner override | observable admission, custody, persistence, embedding/search readiness, extraction, audit capture/chain/coverage separately; missing/foreign/revoked hidden or typed authorization failure as applicable; unknown/unconfirmed where evidence absent. Existing status(receipt) shape preserved |
| flush | fixed authorized submission boundary and deadline; existing timeout_ms for compatibility | pending / failed by stage, timeout, audit outcome, observable watermark only when real; strict settled only as ADR-002; missing audit = unsettled, even if storage done. Does not promise background extraction complete; operational drain may be complete independently. |
| index_documents | trusted operator selects existing file/directory/repo input or existing CLI indexing mode and exact ignore/update/prune options; no arbitrary upload service | preserve current chunk IDs/hashes, metadata, graph links, incremental update/pruning, real embeddings and failure summaries; destructive choices require equivalent permission and safety guard |

Source [capture/mutation/admission](https://github.com/rubyrayjuntos/hermes-librarian/blob/3723f0281c1b3cdaec970646b9a57fb9914b677d/src/hermes_librarian/provider.py#L439-L708), [mutation branches](https://github.com/rubyrayjuntos/hermes-librarian/blob/3723f0281c1b3cdaec970646b9a57fb9914b677d/src/hermes_librarian/provider.py#L710-L808), [write and graph](https://github.com/rubyrayjuntos/hermes-librarian/blob/3723f0281c1b3cdaec970646b9a57fb9914b677d/src/hermes_librarian/provider.py#L809-L1354), ledger B-05–18/B-37/B-39/B-42. No claim that volatile queue admission is durable; #119 accounting and #226 retry cleanup are requirements. Preserve originals when retained and disclose existing bounded/noise admission; no new silent transformations. #333/#234 receipt scope, #228 distinct-op handling outstanding; do not promise cross-process retry convergence or receipt-index/schema changes that cannot be evidenced. No generalized erasure or replay resurrection contract before policy decision; existing explicit remove/correction remains supported with its actual residual caveats.

### 2.3 Retrieval and evidence

| Operation | Input | Result and compatibility |
|---|---|---|
| prefetch | bound session; scalar query; existing resolved retrieval/budget options (optional narrowing only if existing behavior supports it) | EvidenceResult with actual ordered authorized selections, delivered refs and exact rendered_evidence; preserve current enrichment/ANN, optional lexical/fusion/hybrid with default no graph walk, adaptive depth/quantity/neighbor selection, token cap, tiered/untiered, secret filter, source-role/uptake/correction bins; blank/empty distinct from timeout/unavailable/budget exhaustion |
| memory_search | bound turn; query, k (default 5, configured max default 10) | typed search evidence plus exact rendered block and existing no matches/error compatibility projection; same embedding/vector search as prefetch, not lexical v0.1 recall; source-qualified refs, role/uptake overlays; shared per-turn tool quota with get, tiered mode gate |
| memory_get | bound turn; ids array, offset (existing character continuation; configured max default 10) | source-qualified conversation bare number, `mem:<n>`, `doc:<id>`, original order/duplicates/invalid-vs-not-found and existing pagination, token bound, per-ID truncation next_offset and omitted list; structured authorized bodies plus exact fetched block; no incorrect source substitution; foreign vs missing indistinguishable |
| recall | existing query, max_items, max_bytes | preserve existing lexical tagged-row v0.1 compatibility lane, ordered whole-item UTF-8 budget, exact status/count/truncation semantics; not a replacement for semantic prefetch or search |
| get | existing ref | preserve v0.1 tagged-ref lookup and safe absence. Do not silently reinterpret old receipt/ref IDs as legacy numeric refs; compatibility memory_get covers existing conversation/memory_entry/doc_chunk access. |
| pack_injection | existing explicit authorized ranked evidence and existing budget/config (trusted benchmark/compatibility use-case) | existing shared renderer output, no bypass of authorization, no independent algorithm or client-side repacking; direct API retrieval already returns packed result |

Source [prefetch](https://github.com/rubyrayjuntos/hermes-librarian/blob/3723f0281c1b3cdaec970646b9a57fb9914b677d/src/hermes_librarian/provider.py#L1431-L1902), [existing tools](https://github.com/rubyrayjuntos/hermes-librarian/blob/3723f0281c1b3cdaec970646b9a57fb9914b677d/src/hermes_librarian/provider.py#L2270-L2569), [packing wrapper](https://github.com/rubyrayjuntos/hermes-librarian/blob/3723f0281c1b3cdaec970646b9a57fb9914b677d/src/castellan/packing.py). Embedding generation/cache/batch/version/null failure/fallback owned inside ingest/retrieve/index paths, local and configured remote behavior preserved; no mandatory raw-vector public endpoint. Scope for shared documents/graph must reflect actual trust domain; ordinary owner grant cannot be interpreted as unrestricted global doc/graph access. Authorization for source-qualified refs is resolved before lookup; do not silently remove supported authorized doc retrieval. Deny arbitrary unscoped operator access; existing trusted shared-domain mode must have explicit permission, not per-user isolation claim.

**Typed EvidenceResult proposal** (not a replacement JSON schema):

- outcome: success, empty, timeout, unavailable, budget_exhausted; policy/validation failures typed separately; optional paths and degraded partial output indicated only where observed, not falsely successful. Preserve current legacy return projection (empty string on prefetch failure; no matches / tool error JSON) as later adapter translation.
- items: ordered authorized evidence items, each source-qualified ref, source kind, authorized text/span, actual timestamp, origin/role, basis/validity/uptake, selection reasons/score only when known and safely shareable. No raw hidden candidates or secret material. Preserve provenance, grounded/unconfirmed distinction and superseded markers. Do not invent reason/model scores or back-fill unknown as fact.
- rendered_evidence: exact existing core-rendered bytes (including existing evidence bins/tags; host-only system notice/placement outside). selected/delivered mappings distinguish retrieval selection from actual returned spans/pointers; continuation and omissions explicit; caller-visible counts only, truncation/offset and actual budget units (tokens vs bytes vs items). A complete body may be absent if represented by a pointer. Existing traces of selected refs are not proof all were delivered.
- safe diagnostics: outcome, existing stage health, elapsed/budget only if measured; no secret/owner existence/raw text leakage. Internal diagnostics authorized separately. No new tokenization or rendering policy; #229 invalid XML characters remains a decision gate; do not silently strip/rewrite source or assert XML validity. Preserve the core output in the historical benchmark mode (tiered, 8×400, match window, configured cap), not a new default.

### 2.4 Trusted operator port

These are closed, typed request variants for current operations, not a generic SQL/Cypher/command interface. Existing consumer graph transport and CLI remain operational; no new adapter/transport. Each variant consumes its existing parameters, result shape and guardrails; user-granted memory search is not operator permission. Underlying operations execute in core. Use trusted grants, explicit allowed target/store, redacted diagnostics and positive/prohibited cases per ledger.

| Operation | Existing request variants / parameters | Output / restrictions |
|---|---|---|
| inspect_graph | catalog(label,limit), ghost(k,threshold,limit), chunks(file_path,limit), search(q,k,hops,owner when trusted), noun_hop(noun_id), node(vertex_id), audit(vertex_id), owners(), snapshot(owner,limit) | existing nodes/edges/refs/counts/scoring, inferred vs persisted edges, exact graph runtime limits and absence; owner enumeration and cross-owner views only under trusted scope; no mutation, no new arbitrary query |
| inspect_modules | existing manifest + optional runtime row counts | flags and text available without pool, counts unknown vs present; no production enablement method; preserve disabled defaults and eval-only doctor enable/install behavior |
| inspect_stats / health | current operational counts, queue/drain/outbox/job/audit status, usage; explicit trusted detail selector | existing health/librarian_health and stats, real counts, redacted; no metrics claims from missing data |
| verify | existing read-only verify versus actual existing layered verification/CLI mode that writes (separate grant and disposable target) | actual results/errors; never perform writes on read-only request; preserve command target guards |
| inspect_audit | current decision-log health, capture/chain/coverage verification, stewardship/usage reports and allowed shadow diagnostics | pseudonyms, no raw query/turn/secret, missing is n/a/unknown; existing metric definitions/denominators and trace; capture intrinsic to memory calls, not optional client burden |
| maintenance | closed typed variants: existing preview/prune/compact/dedupe, graph/reception catch-up, outbox replay, noun/about and claim backfill/rebuild, schema migrations, module doctor, shadow replay, model comparison/re-extraction and privileged historical pin/audit utility | preserve each existing command's inputs, defaults, explicit write/preview mode and guard; result counts/errors from actual work, no arbitrary execution, no migration/new DDL by this design; module doctor only throwaway `*_eval`, no live port/DB; model calls require separate authorization. Historical pin utility not implicit default ranking. |

Source [graph HTTP dispatcher](https://github.com/rubyrayjuntos/hermes-librarian/blob/3723f0281c1b3cdaec970646b9a57fb9914b677d/src/hermes_librarian/graph_http.py#L74-L184), [graph runtime](https://github.com/rubyrayjuntos/hermes-librarian/blob/3723f0281c1b3cdaec970646b9a57fb9914b677d/src/hermes_librarian/graph_runtime.py), [module doctor](https://github.com/rubyrayjuntos/hermes-librarian/blob/3723f0281c1b3cdaec970646b9a57fb9914b677d/src/hermes_librarian/module_doctor.py), existing CLI/support files in ledger appendix B-29–45. Before coding each maintenance variant, #323/#334 must copy the exact current source parameter/default/guard/result contract from CAP matrix/ledger; split adjacent existing work via governance if required, not an omnibus rewrite. Do not expose pin/audit scripts' unrelated webhook/git/generation functionality.

## 3. Authority and outcome model

- Preserve existing [AuthorityPolicy, Subject, AccessContext](https://github.com/rubyrayjuntos/hermes-librarian/blob/3723f0281c1b3cdaec970646b9a57fb9914b677d/src/castellan/authority.py), verify caller/issuer and operation-specific current grant on every call, including readiness diagnostic detail, write, status/flush, session/turn state, and admin selector. Open does not grant all operations. Revalidate before exposure or mutable action; cleanup of already accepted work may proceed without granting new access. Reject copied/closed/revoked handles and forged owner values. No added auth service.
- Resource owns pools/config; authorized handle owns owner/scope; session and turn are bound state, no raw object or owner/ID passed to arbitrary APIs; session and turn transitions retain existing sequential capture/quota behavior. Do not change legacy idempotency or concurrent policy until characterized and decided. Quota is core policy, shared search/get on a turn, no banked calls; existing mode-off/unknown-tool/budget/over-limit behavior matched, including which validation failures consume a call. Do not charge prefetch as explicit tool call. Cross-session state isolation must be tested.
- Validate before storage side effects, using existing supported values and compatibility coercion where required; ordinary argument/authority failures use typed errors (InvalidRequest, AccessDenied/Revoked, HandleClosed, UnsupportedVersion, ConfigError); dependency failures return typed unavailable/timeout or boot/schema errors as appropriate; no unknown -> success, no failed search -> empty at core boundary. Legacy compatibility output generated only from typed results. No raw stack/credentials.
- Resource lifecycle deadlines and audit barriers are different. Fixed flush boundary cannot wait on indefinitely later submissions; do not equate settled with operational drain, extraction, or retrieval. Report unknown when current mechanisms cannot establish status. Maintain #119/#226; no new receipt migration.
- No redaction/authorization after-the-fact that leaks hidden counts, refs, scores, timing diagnostics, or existence. A shared doc/graph trust domain needs explicit trusted scope and matched allowed/prohibited tests; separate stores where required by ADR-003. Current limitations recorded, not declared solved.

## 4. Exhaustive coverage crosswalk (proposal)

This is a design allocation, not a second inventory. Each row refers to the accepted ledger for source references, existing behavioral contract, paired verification cases, API requirements, issue/AC and test references. Operation variants in section 2 derive from B groups; all N groups have at least one reachable path. Run the exact ledger cases, not merely import/method existence. All 45 B groups are required; no M host runtime acceptance in MVP.

| B case | Existing behavior | Proposed operation(s) | Ledger CAP references |
|---|---|---|---|
| B-01 | Configuration / import | configure, open | CAP-001, CAP-003, CAP-048, CAP-049 |
| B-02 | Availability / boot | availability, readiness, health, open | CAP-003, CAP-004, CAP-010, CAP-043 |
| B-03 | Session authority | start_session, open | CAP-002, CAP-003, CAP-005, CAP-048 |
| B-04 | Turn start/tool quota | start_turn, memory_search, memory_get | CAP-036, CAP-037 |
| B-05 | Turn capture and context enrichment | record_turn, prefetch | CAP-005, CAP-012, CAP-032, CAP-054 |
| B-06 | Queue admission and outbox | record_turn, mutate_memory, write_status, flush | CAP-011, CAP-013, CAP-044 |
| B-07 | Turn durable persistence | record_turn, write_status, memory_get | CAP-009, CAP-012, CAP-013, CAP-014 |
| B-08 | Explicit add | mutate_memory, write_status | CAP-006, CAP-009, CAP-011 |
| B-09 | Explicit replace | mutate_memory | CAP-006, CAP-040, CAP-045 |
| B-10 | Explicit remove | mutate_memory | CAP-006, CAP-040, CAP-045 |
| B-11 | Local embedding | configure, open, record_turn, mutate_memory, index_documents, prefetch, memory_search | CAP-007, CAP-009, CAP-010, CAP-057 |
| B-12 | Configured remote embedding | configure, record_turn, mutate_memory, index_documents, prefetch, memory_search | CAP-008, CAP-009 |
| B-13 | Graph flower / nouns | record_turn, inspect_graph, maintenance | CAP-014, CAP-015, CAP-016, CAP-017 |
| B-14 | Reception and grounded evidence | record_turn, prefetch, memory_get, maintenance | CAP-018, CAP-019, CAP-020 |
| B-15 | Extraction orchestration | record_turn, end_session, write_status, maintenance | CAP-021, CAP-022 |
| B-16 | Work event / artifact | record_turn, end_session, maintenance | CAP-023, CAP-024 |
| B-17 | Session end | end_session, flush | CAP-011, CAP-021, CAP-022, CAP-023, CAP-044 |
| B-18 | Document indexing | index_documents, inspect_graph | CAP-025, CAP-009, CAP-017 |
| B-19 | ANN vector recall | prefetch, memory_search, inspect_graph | CAP-026, CAP-009, CAP-057 |
| B-20 | Default prefetch/timeout | prefetch | CAP-032, CAP-026, CAP-034, CAP-035 |
| B-21 | Optional lexical/recency | prefetch (configured fusion) | CAP-027, CAP-032 |
| B-22 | Optional hybrid | prefetch (configured hybrid) | CAP-028, CAP-029, CAP-032 |
| B-23 | Adaptive depth | prefetch (adaptive depth) | CAP-030, CAP-032, CAP-034 |
| B-24 | Quantity aggregates/routing | prefetch (quantity routing) | CAP-031, CAP-032 |
| B-25 | Neighbor expansion | prefetch (neighbor window) | CAP-033, CAP-014, CAP-034 |
| B-26 | Packing and rendering | prefetch, memory_search, memory_get, pack_injection | CAP-034, CAP-035, CAP-050 |
| B-27 | Tool search | memory_search | CAP-036, CAP-026, CAP-035 |
| B-28 | Tool get/continuation | memory_get | CAP-037, CAP-035 |
| B-29 | Shadow retrieval | prefetch, inspect_audit, maintenance | CAP-038, CAP-045 |
| B-30 | Graph catalog | inspect_graph(catalog) | CAP-042, CAP-043 |
| B-31 | Graph ghost | inspect_graph(ghost) | CAP-042, CAP-029 |
| B-32 | Graph chunks/search | inspect_graph(chunks/search) | CAP-042, CAP-025, CAP-026 |
| B-33 | Graph noun/node/audit | inspect_graph(noun_hop/node/audit) | CAP-042, CAP-045 |
| B-34 | Graph explorer owners/snapshot | inspect_graph(owners/snapshot) | CAP-042, CAP-048 |
| B-35 | Module manifest and counts | inspect_modules, maintenance(module_doctor) | CAP-041, CAP-043 |
| B-36 | Operational health and stats | health, inspect_stats, verify | CAP-043, CAP-013, CAP-044 |
| B-37 | Maintenance & repair | maintenance (preview/prune/compact/replay/backfill/catch_up) | CAP-039, CAP-040, CAP-058, CAP-015, CAP-020 |
| B-38 | Migrations | open, maintenance(migrate/module_doctor) | CAP-004, CAP-009, CAP-041, CAP-058 |
| B-39 | Shutdown/restart | close/shutdown, flush, open | CAP-044, CAP-011, CAP-013, CAP-003 |
| B-40 | Audit decision capture | inspect_audit, flush, write_status (capture is intrinsic) | CAP-045, CAP-046, CAP-048 |
| B-41 | Stewardship metrics | inspect_audit, inspect_stats (stewardship/usage) | CAP-047, CAP-045, CAP-046 |
| B-42 | Provisional operation contracts | remember, status, recall, get, flush, open/close | CAP-049, CAP-048, CAP-050 |
| B-43 | Model re-extraction comparison | maintenance(compare/rebuild claims) | CAP-055, CAP-019, CAP-020, CAP-022 |
| B-44 | Standalone pin/audit utilities | maintenance (privileged pin/audit utilities) | CAP-059, CAP-029, CAP-045 |
| B-45 | Reference integrity and graph math | prefetch, memory_search, memory_get, inspect_graph | CAP-057, CAP-017, CAP-035 |

Reverse lookup for N/N design coverage (each CAP maps to the B row above, then operation, contract, scope/outcome and source/verification in ledger; preserve every B path listed, not merely one).
 
| N capability | B cases |
|---|---|
| CAP-001 · Runtime configuration and defaults | B-01 |
| CAP-002 · Owner/profile/session binding | B-03 |
| CAP-003 · Core bootstrap and resource lifecycle | B-01, B-02, B-03, B-39 |
| CAP-004 · Migration/schema guard | B-02, B-38 |
| CAP-005 · Turn acquisition and role handling | B-03, B-05 |
| CAP-006 · Explicit memory add/replace/remove | B-08, B-09, B-10 |
| CAP-007 · Embedding local model and cache | B-11 |
| CAP-008 · Remote embedding and ordered batch fallback | B-12 |
| CAP-009 · Embedding persistence and compatibility | B-07, B-08, B-11, B-12, B-18, B-19, B-38 |
| CAP-010 · Warm embedding and DB/prefetch | B-02, B-11 |
| CAP-011 · Durable ingress queue/outbox | B-06, B-08, B-17, B-39 |
| CAP-012 · Canonical turn persistence and dedupe | B-05, B-07 |
| CAP-013 · Write stage ledger and drain status | B-06, B-07, B-36, B-39 |
| CAP-014 · Session/turn graph flower and bridge | B-07, B-13, B-25 |
| CAP-015 · Noun/concept extraction and ABOUT | B-13, B-37 |
| CAP-016 · Passports/mentions/semantic edges | B-13 |
| CAP-017 · AGE graph write safety and batching | B-13, B-18, B-45 |
| CAP-018 · Reception/grounding/aliases/uptake/repair | B-14 |
| CAP-019 · Entity and claim construction | B-14, B-43 |
| CAP-020 · Temporal claim rebuild and supersession | B-14, B-37, B-43 |
| CAP-021 · Durable extraction job orchestration | B-15, B-17 |
| CAP-022 · Optional model extraction and verification | B-15, B-17, B-43 |
| CAP-023 · Work-event capture and extraction | B-16, B-17 |
| CAP-024 · Work artifact verification/retraction | B-16 |
| CAP-025 · Document/code indexing and change tracking | B-18, B-32 |
| CAP-026 · ANN semantic retrieval across sources | B-19, B-20, B-27, B-32 |
| CAP-027 · Lexical and recency retrieval fusion | B-21 |
| CAP-028 · Hybrid retrieval and claim graph | B-22 |
| CAP-029 · Graph expansion, scoring and decay | B-22, B-31, B-44 |
| CAP-030 · Adaptive-k selection | B-23 |
| CAP-031 · Quantity extraction and aggregate routing | B-24 |
| CAP-032 · Prefetch end-to-end orchestration | B-05, B-20, B-21, B-22, B-23, B-24 |
| CAP-033 · Session neighbor expansion | B-25 |
| CAP-034 · Token counting and tiered packing | B-20, B-23, B-25, B-26 |
| CAP-035 · Evidence rendering and disclosure | B-20, B-26, B-27, B-28, B-45 |
| CAP-036 · Existing memory_search tool semantics | B-04, B-27 |
| CAP-037 · Existing memory_get tool semantics | B-04, B-28 |
| CAP-038 · Shadow retrieval instrumentation | B-29 |
| CAP-039 · Compaction, dedup and graph maintenance | B-37 |
| CAP-040 · Deletion, correction and residual influence | B-09, B-10, B-37 |
| CAP-041 · Module declaration and optional capabilities | B-35, B-38 |
| CAP-042 · Read-only graph inspection and data queries | B-30, B-31, B-32, B-33, B-34 |
| CAP-043 · Operational health, statistics and verification | B-02, B-30, B-35, B-36 |
| CAP-044 · Shutdown/drain/retry resource close | B-06, B-17, B-36, B-39 |
| CAP-045 · Decision log capture and privacy | B-09, B-10, B-29, B-33, B-40, B-41, B-44 |
| CAP-046 · Decision log durability, breaker and barrier | B-40, B-41 |
| CAP-047 · Stewardship metric computation | B-41 |
| CAP-048 · Embedded identity and authority | B-01, B-03, B-34, B-40, B-42 |
| CAP-049 · Provisional structured API operations | B-01, B-42 |
| CAP-050 · Shared packing wrapper | B-26, B-42 |
| CAP-055 · Model re-extraction comparison | B-43 |
| CAP-057 · Vector helper semantics | B-11, B-19, B-45 |
| CAP-058 · Operational maintenance and replay tools | B-37, B-38 |
| CAP-059 · Historical architect audit and pin-memory utilities | B-44 |

Static allocation check: 54/54 N entries have mapped B use-cases; 45/45 B groups mapped; M=8 retained as classified in #353; 0 runtime passes claimed. CAP-051/052/053/054/056 external/mixed preserved via core behaviors and existing external wrappers; archived CAP-060 explicitly excluded. Existing graph transport remains read-only. This mapping does not claim that runtime can currently exercise all paths.

## 5. Decisions before implementation and contract freeze

| Decision | Recommendation / consequence | Existing issue |
|---|---|---|
| Existing v0.1 compatibility vs semantic API | retain existing lexical/receipt functions as compatibility lane, new typed Python use-case records only for source-backed capabilities; do not silently broaden old exchange schema or relabel lexical result as semantic parity. Review exact naming/result projections before implementation. | #313, #322, #324 |
| Custody and retry identity | preserve existing legacy admission/outbox/replay and v0.1 honest outcomes; no receipt table/index creation or cross-process guarantee. #234/#333 maintainer must resolve whether stronger durable retry commitments require architecture decision before claiming them; missing embedding on remember must be resolved with real existing embedding path without schema redesign; no false settled or search-ready response. | #234/#333, #323 |
| Concurrent identical writes | characterize same-key vs distinct IDs/sequential/concurrent existing behavior and decide expected count; no new dedup algorithm by default; until resolved no stronger claim. | #228 |
| XML/control-character view | preserve original source and existing benchmark-rendered bytes; decide safe representability/failure/transformation contract where invalid; no silent source stripping. | #229 |
| Scope/state | preserve owner/session mapping and shared-domain authorized doc/graph access, characterize rolling state and queue boundary; no unauthorized copy/owner influence; if defect confirmed record before change. | #325, #335, #343 |
| Packaging/transport | reuse castellan import, no new server, service, Hermes plugin, MCP integration or cutover; name choice is proposed, no new package split required. | #334, #341, #353 |

Ray accepts or revises design and resolves blocking policies before affected implementation; separate issues already exist, not new loopholes to scope. No assignment or closure by this design PR. No production changes, tests, data or paid run. Existing CI failures require separate reconciliation, not a release waiver.

## 6. Implementation and verification handoff

1. #322 (D2-T1) first: design conformance cases based on existing contracts and ledger, retain historical exchange validation, add typed Python contract checks for all B groups; tests must exercise real implementation/store/actual local embeddings for runtime claims, no stubs/fake-only tests. Establish property tests before benchmark: allowed vs prohibited, exact order/ref/scope, budget invariants, no fabrication, receipt/side-effect accounting. Mark real optional model variants not run until separately authorized.
2. #325 (D2-T4) authority boundary in parallel design / before data-bearing behavior: caller binding, revocation, copied handle, foreign-vs-missing, cross-tenant counts/ranking, session switch and shared trust-domain negative cases. #334 independence path and #344 no bypass; no new adapter; reuse existing ticket scope.
3. #323 (D2-T2) lifecycle/write/status/flush/mutation/index/maintenance delegated to actual core; #334/#335 extraction and real store integration. Resolve affected issue policies first; no new DDL. Test partial failure, queue overflow, lost response, replay, restart, embed failure, session-end and close retry; compare actual durable rows and receipts, separate capture/audit.
4. #324 (D2-T3) prefetch/semantic memory_search/get and core packing/rendering, every configured existing mode; preserve v0.1 recall/get and shared helper. #334/#335 extraction; prove actual embedding/vector/graph path and exact selection/delivery/ref/continuation. Privileged inspection/maintenance variants implemented by owning core tasks then API conformance; #313 owns complete coverage, not only 5 provisional methods. If existing ticket scope is insufficient, explicit linked issue disposition per governance, not omission.
5. #327 D2 acceptance requires N/N actual authorized API coverage and no competing memory algorithm. #336/#338–342 D3/D4 matched B/B real consumer-equivalent cases; #344/#345/#346 D5 boundary and evidence. Existing baseline #319/#321 and historical 403/500, 331/500 distinct conditions, 369/500 alternative arm retained; no new judged score or paid benchmark. Hypothesis before any separately authorized benchmark. #310 AC-01 inventory already approved, AC-04 design mapping only; no release criteria verdict. Record one final candidate SHA, source identity/model/config/budgets, actual case IDs and variants, counts/exclusions, commands/artifacts, ordered refs/render bytes, database/graph/audit outcomes, negative cases and reviewer disposition. Every N/B tested and accounted, 0 unexplained deviations; any exception must be explicit and Ray-approved.
6. #353 only after D2 stable contract and D6 #317 explicitly accepted. Existing legacy provider operational and comparator unchanged.

## Examples

- Allowed: authorized session prefetch with existing default vector mode returns ordered evidence and exact packed block; actual source-qualified ID can be fetched via tiered tool when enabled, with next_offset under budget. Optional graph mode runs only when configured. Actual embedding failure yields honest degraded/unavailable or legacy fallback, not a fabricated vector.
- Prohibited: an ordinary agent uses graph owner enumeration, passes a different owner ID to memory_get, requests unrestricted graph mutation, claims a foreign receipt, or bypasses quota by calling another public path. No unauthorized content/counts, no side effects.
- Allowed: record_turn then end_session, flush and close; session end may schedule extraction but not shut down runtime; failed audit stays unsettled even when write durable; retry close after incomplete cleanup. Prohibited: volatile queue acceptance masquerades as durable receipt or timeout terminates unrelated session.
- Allowed: trusted operator runs existing read-only graph inspector and explicit migration/maintenance action with existing target safety guards. Prohibited: arbitrary SQL, production enablement using eval-only doctor, new endpoint/transport, automatic schema rewrite.
 
**Acceptance of this document is design approval only.** No N/B runtime case or KPI/release row is marked Met. All source citations are pinned or by existing approved ledger; implementation remains unverified.
