---
spec_id: CASTELLAN-EVALUATION
title: Pull request checks and final benchmark evidence
status: proposed
vision_outcome: V3
primary_kpi: K6 · Provenance
roadmap_objective: Core and local service
issues: [381, 378, 388]
release_rows: [BETA-01, BETA-07]
supersedes: []
superseded_by:
---

# CASTELLAN-EVALUATION — Pull request checks and final benchmark evidence

Ray decided the check tiers and benchmark timing on [2026-12-23](https://github.com/rubyrayjuntos/hermes-librarian/issues/394#issuecomment-7980008478).

## Contract

### Pull request checks (decided)

| Tier | Changed files | Checks |
|---|---|---|
| 0 | Prose and specifications only | Fast classifier and spec index |
| 1 | Isolated static, unit or non-runtime tooling | Lint and unit tests, plus the router's own tests when routing or workflows change |
| 2 | Anything that affects behavior, and anything unknown | Everything: installed package, disposable migrated database and integration tests |

- No benchmark runs on a pull request or in the merge queue.
- The changed paths decide the tier; labels never do. A mixed change takes the strictest tier. An unknown, missing or ambiguous change takes tier 2.
- One stable required check reports the result. It passes checks that do not apply, and fails if an applicable check failed, was cancelled or did not report.
- Pull request workflows never hold benchmark or MLflow credentials.

### Final benchmark (decided)

- One proto-benchmark runs on the exact final candidate, against the frozen version `9a29df58`: 30 canary questions and all 500 question pairs. Failed, stale or missing evidence blocks the release.
- The frozen and candidate paths run independently. The candidate is never compared with itself.
- Every question stays in the denominator and every failure is recorded. The comparison covers ordered references, rendered text, status and source.
- Each record names the commit, model, dataset, settings and package hashes. A changed candidate is measured again.
- No paid model or judge is used.

### Quality measurements

- Retrieval quality is measured separately from exact parity, against independently checked labels. The contaminated 0.222 development figure is never a target.
- Metrics define rank, duplicate, miss, empty and mismatched-ID cases, their k and their denominators, and name the stage where a miss happened.
- A quality threshold blocks nothing until Ray approves its baseline and tolerance.

### MLflow and public evidence

- Castellan uses its own MLflow, with its own database and artifact store. Every attempt is recorded, including failures, and read back before it counts.
- A failed MLflow write fails the final benchmark run. Projected scores are labeled as projections.
- Untrusted code never reaches MLflow credentials or private data.
- The public gets a sanitized, read-only export, never access to the server. It holds no dataset text, private memory or credential.
- Someone using only the public instructions can repeat the run on a clean machine. The instructions give checksums, download size, disk space and rebuild time as well as run time.
- *Undecided:* how long evidence is kept, who cleans it up, and where the export is published.

### Remote embedding parity

The configured HTTP embedding path is compared with the legacy path as defined by B-12 in the [capability ledger](../../reports/castellan-capability-parity.md). An unavailable endpoint is reported as blocked, never simulated.

## Examples

- Allowed: a prose-only change runs only the classifier and spec index.
- Prohibited: a renamed migration under `docs/` takes the prose tier.
- Prohibited: a question that failed is left out of the total.

## Failure behavior

A blocker is reported as a blocker, not as a pass. If a required measurement cannot be made, the release waits.

## Evidence

Router test runs for documentation, code, unknown, cancelled and missing-check cases; the final run's MLflow records and file hashes; and an independent repeat on a clean machine. Feeds BETA-01 and BETA-07.
