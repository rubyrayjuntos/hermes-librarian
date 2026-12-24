# Release criteria: Castellan MVP, the 2.0.0 Beta, and historical Hermes evidence

**Controlling MVP scope (maintainer-approved 2026-12-21):** [#310](https://github.com/rubyrayjuntos/hermes-librarian/issues/310) defines the sprint, MVP-AC-01–11; the [version-controlled contract](docs/reports/Castellan-MVP-Sprint-Contract-Reconciliation.md) and companion inventory/evidence hydrate it. `RELEASE_CRITERIA.md` owns acceptance status. The independent castellan-mem preserves all existing memory functionality (including embedding, ingestion, graph construction, retrieval, packing, evidence rendering, durability, stewardship and optional paths). castellan-api is the thin authorized functional port covering the complete core inventory, not a fixed operation count. Core owns resource, session and turn lifecycle with typed outcome/config/authority contracts. The new Hermes adapter and host cutover are separate post-MVP initiative #353; legacy provider remains operational, and MVP verifies existing memory behavior independently through the API. Host-only registration/translation/placement is deferred; all underlying memory functions remain mandatory. No new integrations, network transport, schema redesign or algorithm changes. This is the approved target, not evidence of implementation or release acceptance.

See [lifecycle hydration and scope amendment](docs/reports/castellan-capability-parity.md). No Hermes adapter delivery/cutover required for MVP; #353 remains blocked until acceptance.

The package on this tree is `pyproject.toml` `1.9.0`. This identifies the current package version. Castellan MVP acceptance was recorded separately by the maintainer on #350/#351 (2026-12-22); it is not Beta publication or a new release — no `v1.9.0` tag exists yet, and Beta remains gated (below).

## Binding MVP acceptance status

All 11 criteria must be Met at one candidate SHA with required evidence and Ray's explicit acceptance. **Status (2026-12-22): Met — the maintainer accepted the Castellan MVP on #350/#351.** The acceptance candidate is `dbfa067a9b72dfc4bab5394cd8548418e41cf935` (main after #330 set version 1.9.0). D5 parity was called on #345 at `9a29df58`; the only delta from `9a29df58` to the acceptance candidate is the #330 version-only change (10 files, verified under #349), so the parity call carries to the candidate. Retrieval parity rests on the paired proto-benchmark proxy (canary 30/30, full 500/500 exact pairs, $0 paid calls) per the maintainer's 2026-12-22 ruling; no new judged LongMemEval run was made or is required. Apply DEFINITION_OF_DONE (level 6 for user-facing work). Beta publication is a separate maintainer decision, requires matching tag/version/changelog/install pin and protected checks, and is gated on the post-MVP fast-follow sprint (sprint AD, #378 — B-12/B-17) and the Hermes adapter #353; Beta is not part of MVP acceptance. Production quality floors and new visualizer/control are not MVP gates. No paid evaluation without separate approval.

| ID | Criterion | Verification and denominator | Owner | Status / candidate evidence |
|---|---|---|---|---|
| MVP-AC-01 | Complete existing capability accounting | Review baseline and main source ledger, runtime flags, migrations, all consumer/CLI surfaces, optional modules and benchmark fixtures. 100% classified source files and discovered functional groups; zero unresolved ownership/disposition; approve core capability denominator N, core-facing behavior cases B, host-only M and excluded non-memory tools with rationale. Initial inventory CAP-001–059. | D5 #316/#343 + #243; maintainer approves before API design/production extraction.  | Met — CAP-001–059 inventory; B/B matrix classifies 45/45 cases; N=54/B=45/M=8 denominators approved by the maintainer in the D5 parity decision (#345). |
| MVP-AC-02 | Complete functional preservation | N/N independently verified core capability rows; B/B matched existing core-facing consumer behavior cases via independent API; M/M host-only cases classified/mapped to #353 (not runtime-validated); positive and prohibited case, both defaults and flags, actual runtime behavior/side effects; no silent removal. See matrix CAP-001–059. | D3/D4/D5 #314/#315/#316; tests and real-store records.  | Met — B/B matrix 39 Matched / 4 Partial / 2 Gap at the candidate, every non-Matched item dispositioned by the maintainer on #345: B-04 deferred to #353; B-12 and B-17 assigned to the fast-follow sprint (#378); B-29 verification; B-43 extract/expose; B-44 ownership/quarantine. No silent removal. |
| MVP-AC-03 | Independent memory core | Zero reverse dependencies on Hermes application/adapter/config namespace across import and runtime paths. Clean isolated install/import, open/bootstrap, ingest all supported sources, real embeddings, construction, persist/restart, search, pack, get, audit/maintenance/session-end/close with no Hermes process/home/config. 100% relevant dependency and runtime probes pass. | D3 #334–337.  | Met — boundary audit (static + runtime) and standalone lifecycle evidence at the candidate (PR 7, #377); full CI green at the candidate SHA; zero reverse dependencies in the new path. |
| MVP-AC-04 | Complete functional API coverage | Map every N approved core row to API use-case, input/output, lifecycle, configuration, authority scope, typed error/outcome and verification. N/N covered (direct or documented orchestration); zero unreachable capability, no unrestricted protected operations. Run real consumer-independent contract and integration tests across authority scopes. | D2 #313/#322–325 and D5.  | Met — API coverage via extraction PRs 1–6 plus conformance suites; B-43 (re-extraction comparison) had no core binding at assessment and is dispositioned on #345 as extract/expose (post-MVP), not silently dropped. |
| MVP-AC-05 | Thin API boundary | 100% API functions traced to existing core responsibilities; zero duplicate/new retrieval, embedding, packing or persistence algorithm to satisfy boundary; permitted translation/authority only. No extra overhead claim without measurement. | D2/D3/D5 #324/#344.  | Met — boundary audit forbids legacy Store construction / reverse imports in the new path; the API delegates to the extracted core only; no duplicate retrieval/embedding/packing/persistence algorithm; no overhead claim made. |
| MVP-AC-06 | No stranded/duplicated memory logic | Inventory all current consumers incl plugin callbacks, tools, CLI, graph data and maintenance paths. Zero new-path direct store calls outside core or duplicate memory algorithms; zero bypass in static imports and runtime call-path evidence. Legacy provider remains operational as comparator; host integration/cutover and runtime host-only checks deferred to #353. | D4 #338/#344.  | Met — zero new-path direct legacy store calls (audit); legacy provider remains operational as comparator; host consumers classified to #353. |
| MVP-AC-07 | No unauthorized behavioral changes | 100% predeclared matched regression/characterization cases preserve source refs, ordering, outcomes, writes/graph state, exact output where expected, defaults, errors and optional modes. 0 unexplained differences. Main approved #319 changes are named exceptions to tag parity, not candidate exceptions. Discovered defect fixes use governance. | D1/D3/D4/D5.  | Met — matched byte/row parity suites per extraction PR, frozen golden parity, drift refresh (#319); only the #319 maintainer-accepted differences stand; paired proto-benchmark 500/500 exact pairs at `9a29df58`. |
| MVP-AC-08 | Benchmark validity preserved | Matched source snapshot/owner/config and baseline fixture; 100% relevant ordered reference and packed-output comparisons, default vector mode, tiered on, 8×400, span_window match, token cap; benchmark path diff dispositioned. Offline 403/500 and 331/500 artifact check (historical runs, distinct conditions) and preserve 369/500 alternative arm. Hypothesis prior to future benchmark. No new score unless separately authorized. | D1 #319/#321 and D4 #339/#340.  | Met — offline artifact check reproduces 403/500 and 331/500 and preserves the 369/500 arm; shipped defaults re-verified; parity judged on the proto-benchmark proxy per maintainer ruling 2026-12-22 (500/500 exact pairs); no new judged LongMemEval run, no new score claimed. |
| MVP-AC-09 | Stewardship/provenance preserved | 100% tested allowed source refs independently resolve; zero unauthorized tested disclosures, loss of source/role/uptake, silent transforms or false audit/call claims. Preserve off/on/broken decision log, pseudonymization, metrics n/a, known isolation caveats; keep K4/K6/K7/K8 numbers unmeasured unless actual defined denominators tested. | D2 #325, D3, D5; CAP-002/013/018–024/035–038/040/045–049.  | Met — PR 5 audit/flush matched evidence (settled only on barrier; off/on/broken states preserved); K4/K6/K7/K8 remain unmeasured as contracted. |
| MVP-AC-10 | Durability preserved | Real migrated DB, every tested admitted/committed/replayed operation reconciles to expected rows/receipts and explicit outcome; zero unexplained lost acknowledged writes/duplicate retry records; #119/#226 regression, lost reply/outbox/refusal/embedding failure/restart/shutdown cases; distinguish custody/search readiness/audit. Resolve #333/#234 obligations explicitly; no claiming unsettled as settled. | D3 #335, D2 #323, D5 #345.  | Met — PR 3 outbox/replay/crash-recovery and PR 5 close evidence at the candidate; #333/#234 resolved explicitly by the maintainer on #345 under option (a): cross-process receipt race accepted as a documented limitation, exactly-once not claimed, receipt migration post-MVP. |
| MVP-AC-11 | Documentation consistency | 100% active docs/issues use same contract, ownership and scope; each legacy criterion dispositioned (not silently Met). Zero conflicting sprint definitions, API quotas or packing owners, unresolved scope expansion, stale handoffs. Link all evidence to final candidate SHA and obtain explicit maintainer MVP decision. | #331 + D6 #348/#347/#350.  | Met — evidence matrix links all rows to the candidate; version 1.9.0 set by #330 and verified across all sites (#349); maintainer MVP decision recorded on #350/#351 (2026-12-22). Beta gated on #378 + #353, separate from this acceptance. |

## Beta acceptance: Castellan-mem 2.0.0

This section lists what the Castellan-mem 2.0.0 Beta must show, taken from the Sprint AD issues. It does not change the MVP verdict above. **Status (2026-12-23): every Beta row is Open.** No row below has been assessed at a Beta candidate, and no Beta evidence has been run. Beta publication, the v2.0.0 tag, the GitHub repository rename and live Hermes cutover each need Ray's separate authorization ([#378](https://github.com/rubyrayjuntos/hermes-librarian/issues/378)).

| ID | Criterion | Source | Status |
|---|---|---|---|
| BETA-01 | Remote embedding through the independent Castellan API matches the legacy path against an authorized, zero-cost local endpoint (B-12). An unavailable endpoint is reported as blocked, not simulated. | [#388](https://github.com/rubyrayjuntos/hermes-librarian/issues/388) | Open, not run |
| BETA-02 | A bounded session-end operation ends one session without closing the core runtime, pool or unrelated sessions (B-17), with allowed, denied, repeat and new-session cases. | [#387](https://github.com/rubyrayjuntos/hermes-librarian/issues/387) | Open, not run |
| BETA-03 | An independently installable castellan-mem core wheel and source package, imported as `castellan_mem`, with no Hermes dependency; from the installed package, one command creates, upgrades and checks a disposable database, and opening Castellan never changes the database. The API exposes every public core operation, and the core refuses any operation the caller has no grant for, with note removal granted separately from adding notes. | [#382](https://github.com/rubyrayjuntos/hermes-librarian/issues/382) | Open, not run |
| BETA-04 | A standalone Hermes adapter, all new code, that uses only the public API, opens no database connection, and is tested end to end in an isolated Hermes. It passes the caller's identity to the core and supports everything the current plugin does through Hermes, working on first install with no owner action: saving conversation turns, prompt recall, session end, note add, replace and remove, and the two lookup tools `memory_get` and `memory_search` (optional, tied to the same tiered-injection setting as today). Note removal keeps its own permission in the core and is on for Hermes from the start; the owner can turn it off, and only then does the adapter report the refusal. Removing a note removes only the note Hermes named, never others. Deleting conversation history and maintenance stay off for the adapter. Each command the current plugin installs needs a named replacement or Ray's recorded decision to drop it. Each known core gap listed in #353 is fixed or has Ray's recorded acceptance. | [#353](https://github.com/rubyrayjuntos/hermes-librarian/issues/353) | Open, not run |
| BETA-05 | One installer that asks for the interface first (Python core-only, or core plus Hermes), sets up the database through the core's command, gives each interface (including Python) its own identity and starting permissions, and adds an interface later without recreating the database. Documentation and CLI help match the installed product. | [#383](https://github.com/rubyrayjuntos/hermes-librarian/issues/383) | Open, not run |
| BETA-06 | Active naming moves to Castellan-mem while existing data, configuration and supported aliases are preserved; upgrade, rollback and an independent backup restore are verified. | [#389](https://github.com/rubyrayjuntos/hermes-librarian/issues/389) | Open, not run |
| BETA-07 | No benchmark runs on a pull request or in the merge queue. Before the Beta is cut, one proto-benchmark on the exact final candidate is compared with the frozen comparator 9a29df58, with verified MLflow evidence and reproduction instructions. | [#378](https://github.com/rubyrayjuntos/hermes-librarian/issues/378), [#381](https://github.com/rubyrayjuntos/hermes-librarian/issues/381) | Open, not run |
| BETA-08 | Release artifacts (core wheel, core source package, Hermes adapter, checksums) are attached to the GitHub Release for an approved tag, and the same tested files are published to PyPI. Publishing happens only with Ray's separate release authorization; 2.0.0 is stated to be a beta. | [#382](https://github.com/rubyrayjuntos/hermes-librarian/issues/382), [#378](https://github.com/rubyrayjuntos/hermes-librarian/issues/378) | Open, not run |
| BETA-09 | Ray records the acceptance verdict on one dossier for the final candidate, listing unmet, blocked or not-claimed requirements. | [#378](https://github.com/rubyrayjuntos/hermes-librarian/issues/378) | Open |

Undecided, and not settled by this table: whether Castellan uses its own database or shares one (proposed in #382, still a proposal); who supplies Postgres; and whether the current hermes-librarian plugin keeps shipping.

## Legacy criterion dispositions

- D-MVP-1/2/3/5/6/7: retained durability, schema/boot, write-path, install and provenance commitments under AC-03/07/09/10. Historical evidence does not transfer automatically.
- D-MVP-4 / RQ-MVP-1: preserve actual scoring mechanisms under AC-02/05/07/08; no scoring redesign or consolidation authorized by #306.
- D-MVP-8: preserve optional model extraction, eligibility, grounding, metrics under AC-02/07/09; historical Open not Met and no new paid run mandated.
- RQ-MVP-2: preserve mechanism smoke plus matched real-store parity under AC-02/07/08, not a new quality score.
- OC-MVP-1/2: preserved existing source-derived data/inspection and honest telemetry under AC-02/06/09; no new UI. OC-MVP-3/4: deferred visualizer improvements, not Met.
- Production rows remain distinct and unchanged in intent; install evidence remains historical and relevant to AC-02/07/10. Every legacy evidence row must be reviewed against candidate obligations by D6.

---

## Tracks (do not collapse)

| Track | Question | Evidence this thread already treats them as separate |
|-------|----------|-----------------------------------------------------|
| **Delivery** | Did the write happen, survive restart/crash, get deployed, stay observable? | Fail-loud policy, boot-gate migrations, `drain_status`, CI write-path tests, mypy on store/provider/`graph_runtime`. |
| **Retrieval Quality** | Did the *right* memory come back for a given query? | One substantive event: four formulas collapsed to `beam_score`. The thing that would validate whether that formula is *good* (live-shaped, human-judged golden set) is still unbuilt and must stay ungated while V9-gap turns remain. |
| **Observability & Control** (derived) | Can a human *see* Delivery and RQ facts from source, and later *act* without inventing a third truth? | Pane sits on the seam. Telemetry ≠ control. `docs/plans/visual-pane.md` “Command & Control Drawer” (CRUD) is Production-OC and must not ride in on view work. |

Delivery work can keep landing while Retrieval Quality sits at “mechanism locked, quality unproven.” That is sequencing, not maturity of the product as a whole.

**Historical sequencing: view first; control is a later bar** (`OC-PROD-*`) with its own auth
decision. Loopback “anyone on the machine” is not that decision. Diagnostic
telemetry is most of the *view* half; it is not 75% of a view-and-control pane.

---

## Historical Delivery / RQ / OC criteria and Production backlog

Status column is a **snapshot against `origin/main` @ `58e2662` (2026-09-08)** (merges #75–#81). Delivery Met *landing* evidence for `D-MVP-5/6/7` remains `207e635`. Installed-pin table below records pin `8c3e0de` on `:5452` as of 2026-09-07; the live install is now a bundled build (see `~/.hermes/plugins/hybrid-age/.hermes-memory-version`). Documents `:5450` / `hermes_memory` for the large graph.
Re-check before treating a row as closed. Execution state, not opinion.
Narrative (why a row exists) is [`docs/specs/HERMES_MEMORY_SPEC.md`](docs/specs/HERMES_MEMORY_SPEC.md) §5;
Historical verdicts below are preserved at their recorded SHAs; not current MVP verdicts. `*-PROD-*` remains Production-only.

| ID | Track | Bar | Criterion | Why it is a row (already surfaced) | Status @ 58e2662 |
|----|-------|-----|-----------|------------------------------------|------------------|
| `D-MVP-1` | Delivery | MVP | **Turn-drain writes** fail loud **or** are durably marked. L0 never raises. L1 = no row + process `writes_failed` (accepted loss). L2 = row + `embed_null`. L3 = row + `drain_status='graph_degraded'`. Scope is `insert_turn` / flower / nouns / mentions. Mentions dim-mismatch and ingest stamps are `D-MVP-6` / `D-MVP-7`. | Silent loss was the original lie. | **Met** for this narrowed drain. Installed path: 4/4 turns `drain_status='complete'`; `/api/health` `writes_failed=0` `embed_null=0` `graph_degraded=0`. The two named holes are **Met** at `207e635` (`D-MVP-6`/`D-MVP-7`). Note (2026-11-14, `e1f2e53`): failed turn inserts are now retried from the V16 `write_outbox` (up to 5 replay attempts, then the row is parked); "accepted loss" in the L1 clause no longer describes the behavior. Status unchanged. |
| `D-MVP-2` | Delivery | MVP | Boot refuses to start on schema drift (`apply_pending_migrations` then `Store.require_schema_head`). | Compose init is first-boot only; live migrate is a backstop. | **Met.** Installed plugin has no copied `sql/` tree. Head check is `CONSUMER_HEAD_VERSIONS` vs live `migration_history` (`8c3e0de`). |
| `D-MVP-3` | Delivery | MVP | CI on every merge runs the write-path tests (L1/L3 names collectable; `integration or store or idempotent` including `test_drain_status`). | A red `main` with “36 passed” is not a green write path until the failure is opened. | **Met** on `origin/main` `207e635` — CI [34187637800](https://github.com/rubyrayjuntos/hermes-librarian/actions/runs/34187637800) success (ruff+mypy, property 3.11/3.12, integration). PR CI for #76: [34183424291](https://github.com/rubyrayjuntos/hermes-librarian/actions/runs/34183424291). |
| `D-MVP-4` | Delivery | MVP | One scoring function in-tree (`beam_score`). No dead competing formulas. | Four-formula split-brain. | **Met** (also `RQ-MVP-1`) |
| `D-MVP-5` | Delivery | MVP | **Ship-blocker ([#74](https://github.com/rubyrayjuntos/hermes-librarian/issues/74)).** After an explicit dotenv load, a missing `HYBRID_AGE_DSN` (or yaml-named `dsn_env`) must **raise**. It must not fall back to `_DEFAULT_DSN` `:5450/hermes_memory` while that container still answers. | Same failure shape as I-INSTALL-1, one layer out. | **Met** at `207e635` (`config.py` `load_config` / `dotenv_paths`). Clone `.env` first. Documents `.env` names `:5450/hermes_memory`. TCP connect to that DB succeeded (869 conversations). Issue comment on #74.
| `D-MVP-6` | Delivery | MVP | **[#70](https://github.com/rubyrayjuntos/hermes-librarian/issues/70).** Dim mismatch on an existing `semantic_edge` UPDATE must fail loud or stamp `graph_degraded` / LEDGER — not `continue`. | Same invariant as `D-MVP-1`, on the mentions EMA path that `D-MVP-1` no longer pretends to cover. | **Met** at `207e635`, verified `store.py:623-628`. Raises `ValueError`; drain maps to `graph_degraded`. Issue comment on #70. |
| `D-MVP-7` | Delivery | MVP | **[#71](https://github.com/rubyrayjuntos/hermes-librarian/issues/71).** Ingest stamps `embed_model`/`embed_dim` on `doc_chunks` and file-backed `memory_entries`. `trust_nomic_768` stays legacy-NULL only. | New NULL rows keep growing the “legacy” set. | **Met** at `207e635`, verified `ingest.py:516-529` and `:554-576`. Issue comment on #71. |
| `D-MVP-8` | Delivery | MVP | Model extraction is explicitly opt-in (`rules_only` default; `rules_then_model` requires a separately configured OpenAI-compatible endpoint). Only eligible, non-duplicate user turns are batched (8 turns, 10-minute idle, or session close); rule extraction remains per-turn and independently ordered. Claims must be grounded to their declared source turn. Health reports disabled-mode pending jobs and durable model calls/token usage. Evidence must include live processing and human inspection because grounding does not prove relationship entailment. | The provider previously never supplied a model callable, leaving all model jobs pending while the spec described model extraction as active; users also need a clear frequency/cost/data-transfer choice. | **Open — implementation and focused tests are in progress locally; live batch processing, published-claim verification, relationship inspection, and release-commit CI evidence remain required.** |
| `D-PROD-1` | Delivery | Production | Fleet-safe: revisit `DEPLOY_TOPOLOGY.rolling_deploy` vs `head_check=expected_not_applied_only`. Topology today is one provider + optional pane, not a rolling fleet. | Flipping one without the other is a known foot-gun (`AGENTS.md`). | **Open** — current topology is loopback / single-node by design. |
| `D-PROD-2` | Delivery | Production | CD runs migrations against live, not boot-time backstop only. | GitHub CD does not migrate live. | **Open** |
| `D-PROD-3` | Delivery | Production | Auth on the ports that are not loopback-only; secrets handling remains file-local (no `.env` in git). | Alpha binds `127.0.0.1:5450` / `:7890`. Loopback is not an auth story. | **Open** as Production. Loopback bind is an Alpha control, not this row. |
| `D-PROD-4` | Delivery | Production | Versioned release tags whose changelog matches `pyproject.toml`. | Tags `v0.1.0` (2026-08-24) and `v0.9.0`; `v0.9.0` matches `pyproject.toml` version `0.9.0` and its changelog section. `main` has commits after `v0.9.0` (CHANGELOG `[Unreleased]`). | **Open** — changelog exists; version/tag have not caught `main`. |
| `RQ-MVP-1` | Retrieval Quality | MVP | One named, documented scoring function (`beam_score` in walk / architecture / manifold spec). | Same split-brain as `D-MVP-4`. | **Met.** [#72](https://github.com/rubyrayjuntos/hermes-librarian/issues/72) (adjacent-only mention chains + `MAX_NOUNS=5`) is an RQ *construction* ceiling, **not** an MVP ship-blocker and **not** a second scoring formula. Do not promote #72 into Delivery/OC because it has an issue number. |
| `RQ-MVP-2` | Retrieval Quality | MVP | Synthetic ANN / verify path passes in CI (`hermes-librarian-verify`, walk/score tests). This proves the *pipe*, not that recall is good. | Needed so Delivery hardening cannot ship a broken retriever unnoticed. | **Met** as mechanism smoke on `207e635` CI [34187637800](https://github.com/rubyrayjuntos/hermes-librarian/actions/runs/34187637800). **Not** a quality floor. Installed-path recall: `/api/librarian/search?q=Nightingale` on `:5452` returned conv 5–8. |
| `RQ-PROD-1` | Retrieval Quality | Production | Live-shaped golden set with human-judged expected memories, a defined bar, enforced in CI. | Spec Injection-Hit ≥ 0.85 is advisory until that set exists (≥50 was the sprint gate). `assert_live_shaped_eval_allowed` must keep refusing while the V9 gap remains. | **Open** — must not be locked yet. |
| `RQ-PROD-2` | Retrieval Quality | Production | Documented, measured behavior for the V9-gap window (passport anti-join, not `drain_status`). | Historical unpassported turns vs this-drain C–F are two facts. | **Documented**; gap **not closed**. Closing the gap is backfill work, not a formula merge. |
| `RQ-PROD-3` | Retrieval Quality | Production | Measured (not hedged) tokenizer accuracy for at least the dominant Hermes profile. | tiktoken `cl100k_base` is used for budget *counting*; that is not a measured match to Hermes’ tokenizer. | **Open** |
| `OC-MVP-1` | Observability & Control | MVP | Pane is **read-only** and renders live `drain_status` aggregates, `LEDGER.snapshot()` / `LEDGER.counts()`, current `beam_score` inputs/outputs, and `hnsw.ef_search` / budget usage **directly from source**. No independent “degraded” or score formula. No stale field names. | A drifted pane is a false picture that looks authoritative. | **Met** (honesty). Installed path `:5452`. `GET /api/health` + `/api/librarian/graph/stats` + `/api/librarian/pane` 200. CI green at `8c86181` [34181809245](https://github.com/rubyrayjuntos/hermes-librarian/actions/runs/34181809245). Field-audit artifact: [`docs/archive/reports/pane-level6-2026-09-05.md`](docs/archive/reports/pane-level6-2026-09-05.md). Does **not** close `OC-MVP-3` or `OC-MVP-4`. |
| `OC-MVP-2` | Observability & Control | MVP | Every pane-rendered value is traced to one real field (audit table). Integrity / “healthy” / “drifted” must not mean `GRAPH_DEGRADED` or V9-gap. | Same split-brain class, one layer up. | **Met** for status/health/stats checked on `:5452` (`drain_status` buckets, `unpassported_count=0`). `verify_readonly` still reuses ingest `integrity.healthy` — named leftover, not a Met-breaker. CI green at `8c86181`. |
| `OC-MVP-3` | Observability & Control | MVP | **Given** a session with ≥3 turns mentioning ≥2 named entities each, **when** that session is opened in the pane’s live graph view, **then**: (a) at least one node per mentioned entity, labeled from `noun.label`; (b) at least one edge between two of them, and hover/click shows real source `magnitude` / `beam_score`; (c) layout is not the Session/Turn flower; (d) a human can say what the conversation was about from the graph alone. | Honesty is not meaning. | **Open.** Evidence attached, not a Met: Nightingale session on `:5452` (4 turns, 9 nouns, 7 mentions; search returned conv 5–8). That is level-5 API proof the graph is populated, **not** a [`DEFINITION_OF_DONE.md`](DEFINITION_OF_DONE.md) level-6 graph-view artifact for (a)–(d). Hover/click in (b) is `OC-MVP-4`. [#72](https://github.com/rubyrayjuntos/hermes-librarian/issues/72) can hide an entity (Atlas on turn 5). |
| `OC-MVP-4` | Observability & Control | MVP | Pane implements [`docs/PANE_INTERACTION_SPEC.md`](docs/PANE_INTERACTION_SPEC.md) **§§1–3**: hover identity (no invented score), click 1-hop with real neighbors / provenance / explicit empty reasons, search funnel always visible, seed vs expanded distinction. Spec §5 dual-space (vectors never create edges) is already a CORRECTIONS fact; inferred-edge UI is deferred with that experiment. | A pane that does not lie but does nothing on click cannot be how an operator trusts the data. Multiple real bugs were caught only in the UI. | **Open — historical MVP gate; visualizer enhancement now deferred.** The active frontend is Graph Explorer (`ui/graph-explorer`, built assets in `docs/graph/explorer`); prior level-6 artifacts concern the retired Fountain UI and do not demonstrate this frontend. Keep Open until the required interactions are mapped to Graph Explorer and a fresh level-6 pass demonstrates them. |
| `OC-PROD-1` | Observability & Control | Production | Authenticated access to the pane when it is not loopback-only. | Bound to `D-PROD-3`. Loopback bind is Alpha, not auth. | **Open** |
| `OC-PROD-2` | Observability & Control | Production | Control actions (backfill trigger, golden-set rerun, migration status/apply) require explicit confirmation, are authorized, and write their own audit trail. Mutating routes stay 501 until this row. | `visual-pane.md` CRUD / Cypher studio / re-embed. Unauthenticated writes would reintroduce silent failure. | **Open** — `match_route` already 501s POST/PATCH/DELETE. Keep it that way until this row. |
| `OC-PROD-3` | Observability & Control | Production | The local decision log (`decision_log`, V28; spec §2 "Decision log") is **on by default**: append-only, hash-chained per owner, metadata only, fail-open, with a circuit breaker. Before the default flips: a soak run on a real database shows recall output byte-identical and p95 latency up less than 5% with it on versus off, and the breaker thresholds are tuned. | Retain/recall/delete decisions are the evidence a stewardship benchmark needs, but only if logging can never slow or break recall. | **Open.** v1.9 stub landed off by default: V28, `decision_log.py`, hooks, kill switch, breaker, unit/property/integration tests. Not yet: soak run, `verify`/pack command, default on. |

---

## Installed-path evidence (2026-09-07) — `:5452` / `hermes_memory_installed`

Pin `8c3e0de` (`~/.hermes/plugins/hybrid-age/.hermes-memory-version`, `ref=origin/main`, `installed_at=2026-09-07T21:15:53Z`) at the time of this table. The live install has since been replaced by a bundled build; for its current pin see `~/.hermes/plugins/hybrid-age/.hermes-memory-version`. Fresh install, not an editable clone. `pip show` → site-packages. Pane on `127.0.0.1:7890`.

| Check | Result |
|-------|--------|
| Conversations on `:5452` | 4, all `drain_status='complete'` |
| Pane `GET /api/health` | 200, `ok`, `drain_status.complete=4`, `unpassported_count=0` |
| Pane `GET /api/librarian/graph/stats` | 200, `manifold.turns=4` `nouns=9` `mentions=7` (not `:5450`) |
| Pane `GET /api/librarian/pane` | 200, Fountain shell |
| Pane `GET /api/librarian/search?q=Nightingale` | 200, conv 5–8 (install-proof + follow-up) |
| File ingest on this DB | `doc_chunks=0`, `memory_entries=0` — tonight’s “ingest” was live turns, not librarian files |
| Dead tables | `sessions`/`messages`/`librarian_chunks` exist, 0 rows — prune deferred |

CI on docs commit `8c86181`: [34181809245](https://github.com/rubyrayjuntos/hermes-librarian/actions/runs/34181809245) green. Pin `8c3e0de`: [34162339003](https://github.com/rubyrayjuntos/hermes-librarian/actions/runs/34162339003) green. Fail-loud merge `207e635`: [34187637800](https://github.com/rubyrayjuntos/hermes-librarian/actions/runs/34187637800) green.

**MVP cut is not Met.** Open MVP rows: `OC-MVP-3` (meaning bar, needs level-6 graph artifact), `OC-MVP-4` (interaction landed; level-6 + [#80](https://github.com/rubyrayjuntos/hermes-librarian/issues/80) still open). [#73](https://github.com/rubyrayjuntos/hermes-librarian/issues/73) is naming only — does not gate any row.

---

## Pane audit (2026-09-05) — evidence for `OC-MVP-1` / `OC-MVP-2`

Honesty only. Does **not** close `OC-MVP-3` (meaning / human-readable session graph).

Opened `docs/graph/fountain.html`, `graph_http.py`, `graph_runtime.py`,
`graph_view.pack_search`, `provider_helpers.format_injection`. Not a redesign.

| What the human sees | What it actually reads | Real field today | Verdict |
|---------------------|------------------------|------------------|---------|
| Cockpit hint | `LEVEL_DEF[4]` | Walker `beam_score`; missing score is unavailable | **Updated on `9428da0`** |
| Mentions edge tooltip `score=` | `l.score` if present, else `score=unavailable` | Walker slot 6; no local mixer | **Updated on `9428da0`** |
| Injection debug `w=` `c=` `decay=` `score=` | `/api/librarian/search` paths + `retrieval.hnsw_ef_search` | `ef_search` is live from `clamp_hnsw_ef_search(store)`. `score` is walker score when present. Pane does not show `sim` / `prov_boost` / `magnitude` | **Partial** — ANN knob live; score decomposition is old mixer language |
| Prompt-debug sibling in Python | `format_injection` has no mixer. `format_debug_injection` prints `score={bs}` only. JoinedStr scan in `test_score_contract`. | Case **1** label deleted on `9428da0`. | **In tree; CI not yet for OC rows** |
| VECTOR metric caption `composite × (magnitude / 8)` | Caption only; value is `stats.vector.chunks` = `count(memory_entries)` | Caption matches `beam_score` last step; count is not ANN quality | **Caption closer than tooltip** |
| Status badge | Fountain `GET /api/health` | `LEDGER` + `drain_status` + `unpassported_count` | **Wired on `9428da0`** — not ingest `isolated_files` |
| `verify_readonly` PASS/FAIL | Reuses `integrity.healthy` | Same file-hash fact. Does **not** run `hermes-librarian-verify` | **Name collision leftover** |
| Catalog / ghost / search | GET `/graph/3d`, `/graph/stats`, `/graph/ghost`, `/search` | Live graph + ANN path | **Mechanism view works**; scoring overlay does not |
| Control (backfill, migrate, CRUD) | POST/PATCH/DELETE → `501 read-only viz API` | Intended Alpha | **Correct for MVP** — do not “complete” `visual-pane.md` Issues C–D as MVP |

`CORS` allows GET (+ OPTIONS). Handler methods for POST exist only to 501.
That is the right MVP shape.

---

## How a future session uses this

1. Classify the change: **Delivery**, **Retrieval Quality**, or **Observability & Control** (derived — then say which source field the pane must read).
2. Classify the bar: **MVP** or **Production**. View vs control: control is `OC-PROD-*`.
3. In the PR / claims table / review, write `closes D-MVP-3` or `RQ-PROD-1, out of MVP scope` or `OC-MVP-1 (read path only)`.
4. Keep **this session** vs **origin/main CI** as separate evidence columns when claiming a row is Met.
5. Packaging, install docs, and out-of-scope UI chrome still go to `AGENTS.md` out-of-scope — not a fourth track. The pane is in-scope only as the seam that *displays* Delivery and RQ facts.

### Claims-table template (keep)

| Claim | This session | origin/main CI |
|-------|--------------|----------------|
| … | ran / not run | green / red / not in suite |

A local pytest pass is not a repository claim. A green PR is not a green `main`.

---

## Explicit non-goals for MVP

- Human-judged live-shaped eval as a merge blocker.
- Rolling-deploy / multi-tenant / RLS.
- Durable process ledger across restart (product change; ledger stays process-local).
- Persisting L1 failures as rows (contradicts accepted-loss policy).
- A fifth `counts()` key or `READ_FAILED` Kind for prefetch (bad read ≠ bad write).
- Treating `docs/archive/plans/board.md` “production-ready” as current.
- Pane control actions, Cypher studio writes, or re-embed triggers (`visual-pane.md` Issues C–D).
- Letting the pane (or `format_injection`) recompute a score instead of showing `beam_score` output.
- Treating ingest `integrity.healthy` as write-path `graph_degraded` or as `hermes-librarian-verify`.
- Treating `OC-MVP-1`/`OC-MVP-2` (pane does not lie) as `OC-MVP-3` (a human can read the session from the graph). A non-null `/graph/3d` body is not (d).
- Treating `OC-MVP-1`/`OC-MVP-2` as `OC-MVP-4`. Honesty is not hover/click/funnel. The interaction spec was a historical MVP gate; enhancement is now deferred.
- Promoting [#72](https://github.com/rubyrayjuntos/hermes-librarian/issues/72) into an MVP Delivery or OC ship-blocker. It is RQ construction, named on `RQ-MVP-1`.
- [#73](https://github.com/rubyrayjuntos/hermes-librarian/issues/73) as an MVP row. Naming/hygiene only.


## Disposable release-gate readiness

`python scripts/release_gate.py` runs the non-integration suite, the CI Ruff
scope plus the gate script, the declared mypy scope, and offline wheel build,
metadata and provider-registration checks in copied source with generated
`HOME`/Hermes home. It invokes no live lifecycle commands. Command status is
reported; arbitrary child output is withheld to avoid publishing credentials.

That static command is also the `release gate (static)` job in
`.github/workflows/ci.yml` (pull requests, pushes to `main`, and `v*` tags;
not the daily cron). The job does not pass `--live`. The live `--execute`
path stays an operator command. No Open/Met row changes because the job exists.

This supports review of `D-MVP-3` (test coverage) and `D-PROD-4` (packaging
readiness); it does not replace merged CI evidence, version/tag work, or any
user-facing demonstration. No Open/Met row changes follow from the local gate.

`--live --dsn ... --embed-url ... --execute` runs the install → verify →
hermes-status → uninstall `--keep-db` → reinstall → verify → hermes-status →
full uninstall lifecycle in a temporary venv and HOME, against a derived
`hermes_release_gate_*` Docker database and an isolated loopback Ollama. The
operator's Hermes home, `:5450`, `:5452` and `:11434` are not targeted.

Automated run on 2026-11-13 (uncommitted working tree, staged snapshot): 28 of
28 lifecycle checks passed, exit 0. Evidence: automated transcript only. Not
level 6 under DEFINITION_OF_DONE.md: no human observed it, and
Hermes recall of seeded facts across restart is not covered. No Open/Met row
changes from this run. Remaining evidence: a human-observed, redacted
transcript of the same sequence, and recall through Hermes.

The run found and fixed four defects in the lifecycle path: verify cleanup
deleted synthetic conversations still referenced by claims (`RESTRICT`
foreign keys); uninstall's `compose down` failed because the recorded compose
file requires `HERMES_PG_PASSWORD`; uninstall called a nonexistent
`hermes restart`, so every uninstall reported incomplete; and the installer
had no isolated-target mode. Each fix has a regression test where the test
suite can express it; the verify cleanup fix is covered only by the live run.

## Install, dependency and memory-scope evidence (2026-11-14)

The snapshot table above predates this work. Rows below are current evidence for
the install path, not Open/Met changes.

| Area | Evidence | Level |
|---|---|---|
| No-clone install (`pip install git+...@<tag-or-commit>`, `hermes-memory-install`) | Live reinstall from a wheel, verify 7/7 with embeddings; `--keep-db` uninstall and reinstall without a password in the environment | 5 (automated) |
| Plugin dependencies admitted by Hermes (`plugin.yaml` `pip_dependencies`) | Gateway-shaped provider load passes; gateway logs `activated` with no `no provider instance found` after restart | 5 (automated) |
| Shared memory per profile (`hybrid_age.memory_scope`, default `shared`) | Cross-session recall through the provider; completed Grok turn stored both sides; new session recalled it | 5 (automated) |
| Source distribution and checkout provenance | sdist -> wheel keeps the pinned commit; dirty builds stay refused | 4 (automated) |

Not evidence of Met for any user-facing row. Level 6 needs a human-observed
transcript (`DEFINITION_OF_DONE.md`). Remaining release blockers:

- No human-observed transcript of a clean install on a machine without a prior Hermes runtime.
- Resolved: tag `v0.9.0` contains the bundled installer (PRs #87–#89). `v0.1.0` predates it (`D-PROD-4`).
- `OC-MVP-3` and `OC-MVP-4` remain Open and need level-6 artifacts.

## Document changelog

| Version | Created | Modified | Author | Notes |
|---------|---------|----------|--------|-------|
| 1.1 | 2026-09-05 | 2026-11-13 | Codex | Add disposable release-gate readiness and explicit live isolation blocker; no criteria status changes. |
| 1.2 | 2026-09-05 | 2026-11-13 | Claude | Record the automated isolated lifecycle run and its defect fixes; no criteria status changes. |
| 1.3 | 2026-09-05 | 2026-11-14 | Claude | Add current install, dependency and memory-scope evidence and list remaining release blockers; no status changes. |
| 1.4 | 2026-09-05 | 2026-11-14 | Claude | Note V16 outbox retry under `D-MVP-1`; record tag `v0.9.0` (matches `pyproject.toml` 0.9.0) under `D-PROD-4` and in the blocker list; point the installed pin at the bundled build's version file. No status changes. |
| 1.5 | 2026-09-05 | 2026-11-27 | Claude | Add a note that `v1.0.0` means "stable for a single local operator," not a Production claim. No criteria status changes. |
| 1.6 | 2026-09-05 | 2026-12-03 | Cursor Agent | Note that the static release gate also runs in Actions. No criteria status changes. |
