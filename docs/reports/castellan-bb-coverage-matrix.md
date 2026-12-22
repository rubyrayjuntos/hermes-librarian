# B/B coverage matrix — Castellan MVP candidate evidence (#334, D4 #338/#339, D5 #345)

Date: 2026-12-22. Candidate base: `main` `761eea5` (PR #376 merge)
plus this PR's branch. Denominator: the 45 core-facing behavior cases
B-01–B-45 in `docs/reports/castellan-capability-parity.md` (N=54 core
CAP rows; M=8 host-only cases are classified/mapped to #353 there and
are not runtime-verified by the MVP).

Status vocabulary, used strictly:

- **Matched** — a real-store integration test compares the core API
  path against the legacy behavior on the same disposable database
  (row-for-row or byte-for-byte), or a frozen golden pins the bytes.
- **Unit/property** — differential or property tests against the
  legacy implementation without a live store.
- **Partial** — some contract aspects verified; the named remainder is
  not. Partial is not a pass.
- **Gap** — no core verification yet; named for D5 disposition.

This matrix assembles existing evidence; it does not create passes.
Integration tests execute in CI (no Postgres on the authoring
machine); statuses below describe what the tests assert, verified by
reading them, plus the local non-integration results in the PR 7
evidence record.

| Case | Core API surface | Verification | Status |
|---|---|---|---|
| B-01 Configuration / import | `CastellanConfig`, `open_castellan` | `tests/test_castellan_imports.py`; `tests/test_castellan_boundary_audit.py` (PR 7); `tests/property/test_castellan_config.py` | Matched (unit + runtime probe) |
| B-02 Availability / boot | `open_castellan`, `health` | `tests/integration/test_castellan_lifecycle.py` (schema/availability failures); PR 5 `verify` | Matched |
| B-03 Session authority | handle + `AuthorityPolicy` | `tests/integration/test_castellan_real_conformance.py` denials; `tests/property/test_castellan_authority.py` | Matched |
| B-04 Turn start / tool quota | `search_memory`/`get_memory` caps | PR 6 caps in `tests/integration/test_castellan_graph_tools.py`; per-turn quota/reset is host registration (#353) | Partial — quota lifecycle host-side |
| B-05 Turn capture / enrichment | `record_turn`, `prefetch` | `tests/integration/test_castellan_ingest.py`; `tests/integration/test_castellan_prefetch.py` matrix | Matched |
| B-06 Queue admission / outbox | `record_turn` admission outcomes | PR 3 ingest matched test (QueueFull defer, replay, crash recovery) | Matched |
| B-07 Turn durable persistence | `record_turn`/`status`/`get` | PR 3 ingest matched row-for-row | Matched |
| B-08 Explicit add | `remember`, `mutate_memory` | `tests/integration/test_castellan_api_prefetch.py` (embed-on-remember); PR 3 mutate branch | Matched |
| B-09 Explicit replace | `mutate_memory` correct | PR 3 ingest memory branch; #319 accepted semantics in legacy characterization | Matched |
| B-10 Explicit remove | `mutate_memory`, `delete_spans` | PR 5 `tests/integration/test_castellan_stewardship.py` (owned-only, foreign survive) | Matched |
| B-11 Local embedding | embedder via ingest/retrieve | `tests/integration/test_castellan_embedding.py`; `tests/integration/test_castellan_warmup.py` | Matched |
| B-12 Configured remote embedding | embedder HTTP lane | `tests/test_castellan_embedding_http.py` (unit, existing endpoint shape only); no authorized live remote run | Partial — live remote inference unverified |
| B-13 Graph flower / nouns | ingestion stages | PR 3 ingest matched (flower/nouns/mentions rows) | Matched |
| B-14 Reception / grounded evidence | ingestion reception stage | PR 3 ingest matched claims/evidence rows | Matched |
| B-15 Extraction orchestration | `ExtractionEngine` | `tests/integration/test_castellan_extraction.py` (fence/retry/batch) | Matched |
| B-16 Work event / artifact | work capture/verify ops | PR 4a extraction matched test (real temp git repo, allowlist) | Matched |
| B-17 Session end | `close(deadline)` composition | PR 5 close incomplete→retry; no separate session-end operation exists in the API | Partial — mapped to close semantics, D5 to confirm |
| B-18 Document indexing | `index_documents` | `tests/integration/test_castellan_document_indexing.py` matched vs legacy Ingestor | Matched |
| B-19 ANN vector recall | store vector search via `prefetch`/`search_memory` | `tests/integration/test_castellan_vector_storage.py`; PR 1 prefetch matrix | Matched |
| B-20 Default prefetch / timeout | `prefetch` | `tests/integration/test_castellan_prefetch.py` 17-case matrix, byte-identical; `tests/integration/test_castellan_api_prefetch.py` | Matched |
| B-21 Optional lexical / recency | `prefetch` flags | `tests/integration/test_castellan_lexical.py`; matrix lexical cases | Matched |
| B-22 Optional hybrid | `prefetch` hybrid mode | `tests/integration/test_castellan_retrieve_hybrid.py`; matrix hybrid cases | Matched |
| B-23 Adaptive depth | `prefetch` adaptive flags | `tests/property/test_castellan_prefetch.py`; matrix adaptive gap/sessions cases | Matched |
| B-24 Quantity aggregates / routing | `prefetch` quantity routes | `tests/integration/test_castellan_quantity_store.py`; matrix quantity cases | Matched |
| B-25 Neighbor expansion | `prefetch` window/flower; `expand_paths` | matrix radius/flower cases; PR 6 expansion matched test | Matched |
| B-26 Packing and rendering | `pack_injection`, `prefetch` | `tests/characterization` golden (legacy); `tests/test_castellan_frozen_parity.py` (PR 7: public API = golden bytes); `tests/property/test_castellan_rendering.py` | Matched |
| B-27 Tool search | `search_memory` | PR 6 graph-tools matched (rendered text byte-identical) | Matched |
| B-28 Tool get / continuation | `get_memory` | PR 6 graph-tools matched (ids, offset, caps, not-found) | Matched |
| B-29 Shadow retrieval | shadow recording via prefetch diagnostics | legacy `tests/test_shadow_prefetch.py`/`test_shadow_replay.py` (comparator); PR 5 shadow unit/property | Partial — core recording extracted; end-to-end sampled compare not re-run through API |
| B-30 Graph catalog | `inspect_graph` (trusted) | PR 6 inspection matched test | Matched |
| B-31 Graph ghost | `inspect_graph` | PR 6 inspection matched test | Matched |
| B-32 Graph chunks / search | `inspect_graph` | PR 6 inspection matched test | Matched |
| B-33 Graph noun / node / audit | `inspect_graph` | PR 6 inspection matched test | Matched |
| B-34 Graph owners / snapshot | `inspect_graph` | PR 6 inspection matched test | Matched |
| B-35 Module manifest / counts | module ops (trusted maintenance) | PR 6 modules matched test; legacy `tests/test_module_manifest*.py` | Matched |
| B-36 Operational health / stats | `health`, `verify` | PR 5 stewardship matched test | Matched |
| B-37 Maintenance & repair | `delete_spans`, `compact_concepts`, backfill | PR 5 maintenance matched test | Matched |
| B-38 Migrations | core schema verification V1–V30 | `tests/property/test_castellan_schema_parity.py`; CI schema rehearsal; lifecycle schema tests | Matched |
| B-39 Shutdown / restart | `close`, reopen | PR 5 close test; PR 7 `tests/integration/test_castellan_standalone_lifecycle.py` (open→ingest→close→reopen→search) | Matched |
| B-40 Audit decision capture | `flush`, `inspect_audit` | PR 5 audit/flush matched test (settled only on barrier; gaps→unsettled; capture off→unsettled) | Matched |
| B-41 Stewardship metrics | `inspect_audit` | PR 5 metrics vs legacy `compute` on real chain; `tests/test_metrics_compute.py` | Matched |
| B-42 Provisional operation contracts | `remember`/`status`/`recall`/`get`/`flush` | `tests/integration/test_castellan_real_conformance.py` | Matched (lexical lane as contracted; #333/#234 disposition is D5's) |
| B-43 Model re-extraction comparison | — (no core binding) | legacy `tests/test_extraction_diff.py` only (comparator unit) | **Gap** — CAP-055 comparison not bound in core; D5 disposition required |
| B-44 Standalone pin / audit utilities | — (scripts) | legacy `tests/test_architect.py` (comparator) | **Gap** — CAP-059 utilities remain scripts-side; D5 disposition required (core vs #353 host utility) |
| B-45 Reference integrity / graph math | core `_walk`, `_expand`, vector parse | `tests/property/test_castellan_graph_tools.py`, `test_castellan_vector_storage.py`; PR 6 expansion matched | Matched |

## Summary

- **Matched: 39** — B-01, 02, 03, 05, 06, 07, 08, 09, 10, 11, 13, 14,
  15, 16, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 30, 31, 32, 33,
  34, 35, 36, 37, 38, 39, 40, 41, 42, 45.
- **Partial: 4** — B-04 (host quota lifecycle), B-12 (live remote
  inference), B-17 (session-end mapped to close), B-29 (shadow
  end-to-end compare).
- **Gap: 2** — B-43, B-44, both named for explicit D5 disposition;
  neither is silently dropped.

The denominator is fully accounted: 39 + 4 + 2 = 45/45 classified.
"Matched" here is evidence assembled for the maintainer's D5/D6
assessment, not acceptance.
