# Castellan MVP evidence matrix — candidate assessment input (#334, D6 #347)

Date: 2026-12-22. Candidate: `main` `761eea5` (PR #376 merge) plus
PR 7 branch `refactor/334-acceptance-evidence` (head at time of
writing `201e9e4`; the final candidate SHA is this PR's merge commit
on main, and CI must be green at that SHA).

**This document assembles evidence. It does not accept the MVP.**
Acceptance is the maintainer's explicit D6 decision (#350) against
MVP-AC-01–11 at one candidate SHA; Beta is a further separate
decision. Every row below therefore remains **Open** in
`RELEASE_CRITERIA.md`, with candidate evidence recorded.

## Per-criterion evidence

| ID | Evidence assembled at candidate | Named gaps / maintainer actions |
|---|---|---|
| AC-01 Complete capability accounting | CAP-001–059 inventory in `docs/reports/castellan-capability-parity.md` (N=54 core / B=45 / M=8, #343); static accounting test `tests/test_castellan_mvp_conformance_inventory.py` green; B/B matrix (PR 7) classifies 45/45 cases | Maintainer approves N/B/M denominators (#345). B-43/B-44 gaps need explicit disposition (below) |
| AC-02 Complete functional preservation | B/B matrix: 39 Matched (real-store row-for-row or byte-for-byte), 4 Partial, 2 Gap | Partials B-04/B-12/B-17/B-29 and gaps B-43/B-44 are not passes; D5 dispositions them or they block |
| AC-03 Independent memory core | Boundary audit (PR 7): static AST + runtime import of every core submodule under a legacy blocker, zero attempts/leaks; standalone lifecycle test (open→ingest→close→reopen→search, HOME redirected, no Hermes tree) — integration, first executes in CI; wheel/install-lifecycle CI jobs | Integration evidence completes only when PR 7 CI is green |
| AC-04 Complete functional API coverage | API surface across PRs 1–6 (operations in `src/castellan/operations.py`); conformance suites unit + real-store (`test_castellan_real_conformance.py`, `test_castellan_operations.py`) | B-43 (model re-extraction comparison) has no core binding — coverage exception to disposition, not silently unreachable |
| AC-05 Thin API boundary | API delegates to extracted core only; boundary audit forbids legacy Store construction and reverse imports in the new path; packing/rendering single-owned by core (`castellan.packing` delegates to core renderer) | No overhead measurement claimed (none made) |
| AC-06 No stranded/duplicated logic | Legacy remains comparator only; new path has zero direct legacy store calls (audit); duplicated-renderer risk closed by frozen parity test | Host consumers still call legacy until #353 — classified host scope, not new-path bypass |
| AC-07 No unauthorized behavioral changes | Matched suites per PR (byte-identical prefetch matrix, row-for-row ingest/extraction/stewardship, frozen golden parity PR 7); drift refresh (PR 7): legacy changes since v1.8.0 fully classified; #319 exceptions (replace semantics, tool fields) are the only accepted differences | Any CI red at candidate reopens the affected rows |
| AC-08 Benchmark validity preserved | Offline artifact re-verification wired as `scripts/check_lme_artifacts.py` + default-suite test: 403/500, 331/500, 369/500 all recompute from committed rows (run 2026-12-22, exit 0); defaults re-verified (8×400, tiered on, vector mode); proto benchmarking (`scripts/proto_bench.py`) is the maintainer-ruled validation proxy — it requires a disposable `_eval` database + frozen corpus, neither present on the authoring machine, so no proto run is claimed here | No new judged LongMemEval run (maintainer ruling 2026-12-22, cost). Proto run, if wanted, is a maintainer-side execution against the eval DB |
| AC-09 Stewardship/provenance preserved | PR 5 audit/flush matched evidence (settled only on barrier; capture off/on/broken covered); source refs resolve in matched tests; metrics n/a denominators preserved | K4/K6/K7/K8 remain unmeasured, as contracted |
| AC-10 Durability preserved | PR 3 outbox/queue/replay/crash-recovery matched evidence; PR 5 close incomplete→retry; flush never claims unsettled as settled | #333/#234 obligations: receipt table deferred per contract amendment (deterministic receipts + documented cross-process race) — **maintainer must disposition explicitly in #345/#350**, not carried silently |
| AC-11 Documentation consistency | This matrix + B/B matrix + drift refresh link evidence to the candidate; RELEASE_CRITERIA rows updated with candidate evidence only (no row flipped to Met) | #330 (version 1.9.0) still open — version/changelog/tag/install-pin agreement completes only when the maintainer merges #330 and, separately, decides Beta/tag. #308 (historical Sprint 1 audits) dispositioned separately, not folded in |

## What PR 7 changed

- `tests/test_castellan_boundary_audit.py` — static + runtime
  boundary enforcement (D5 #344 completion).
- `tests/integration/test_castellan_standalone_lifecycle.py` —
  core-only lifecycle with restart (D3/D4).
- `tests/test_castellan_frozen_parity.py` — HM-00D.1 frozen
  fixtures through the public packing API (D4 #339).
- `docs/reports/castellan-bb-coverage-matrix.md` — B/B mapping.
- `scripts/check_lme_artifacts.py` +
  `tests/test_lme_artifact_check.py` — offline totals check (#340).
- Drift classification refresh (D1 #319/#321).
- This matrix + RELEASE_CRITERIA candidate-evidence updates (D6
  #347 input). RELEASE_CRITERIA rows were **not** flipped: Met
  requires the maintainer's explicit acceptance.

## Remaining maintainer decisions (not PR 7's)

1. D5 parity decision (#345): approve N/B/M; disposition B-43,
   B-44, the four Partials, and #333/#234.
2. D1 verdict (#326) at the candidate SHA.
3. Version: merge #330 (1.9.0) or fold elsewhere; no tag until
   the Beta decision.
4. D6 (#350): record MVP acceptance (or gaps) and the separate
   Beta decision. #353 eligibility follows acceptance only.
