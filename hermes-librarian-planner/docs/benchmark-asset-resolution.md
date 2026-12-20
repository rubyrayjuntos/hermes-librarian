# Castellan planner benchmark asset resolution

This record resolves the inputs available before lifecycle implementation. It records evidence only; it does not claim that a rapid benchmark has run.

| Asset | Resolved source | Status |
| --- | --- | --- |
| Frozen dataset and reference answers | External `longmemeval_s_cleaned.json`, pinned by `docs/evals/longmemeval/500_run/config.json` to LongMemEval revision `9e0b455f4ef0e2ab8f2e582289761153549043fc` and SHA-256 `d6f21ea9d60a0d56f34a05b609c79c88a451d2ae03597821ea3d5a9678c3a442`; each canonical row supplies `question_id`, `question`, and frozen `answer` | Resolved contract; external file must be supplied through `LME_DATASET_PATH` |
| Fixed rapid question IDs | `docs/evals/longmemeval/dryrun_20_questions_frozen.json` is a seeded, stratified, frozen 20-question selection | Resolved for constructing explicit 1- and 10-question manifests; a 30-question frozen profile remains to be approved |
| Model configuration | `docs/evals/longmemeval/500_run/config.json` pins historical answer and official judge models; `lme_judge.py` supports the rapid judge | Resolved historically; every execution manifest must record the actually used identifiers |
| Ingestion and checkpoint | `lme_full_ingest.py`, `lme_paths.py`, and `lme_full_ingest_checkpoint.json` contract | Resolved |
| Generation and judging | `lme_generate.py`, `lme_generate_tiered.py`, and `lme_judge.py` | Resolved |
| Retrieval comparison | Current provider retrieval and `scripts/eval_sweep_arms.py` | Resolved |
| Property tests | `tests/property/`, especially owner leakage, passport isolation, span rendering, schema parity, and configuration properties | Resolved; benchmark-specific manifest/report properties are added in planner tests |
| Historical evidence | `docs/evals/longmemeval/500_run/artifacts/committed/` | Resolved, subject to complete fingerprint compatibility |
| Report template | `bot/lib/benchmark_report.md.tmpl` | Established as the planner's deterministic canonical-JSON report template for this implementation; it does not replace official LongMemEval evidence formats |
| Tier 1 promotion evidence | `bot/lib/retrieval_metrics.py`, `tier1-retrieval-result.json`, and `tier1-gate.json` | Implemented as zero-model Recall@8, nDCG@8, MRR, measurable exact-answer Window Hit, latency, and token gates before rapid/full model calls |
| Tier 3 authorization | Full execution manifest with 500 explicit IDs and `release_gate_authorized: true` | Enforced by the manifest validator; smaller or implicit full runs fail closed |
| Snapshot reuse | `checkpoint_policy=compatible_reuse` | Not implemented; the lifecycle refuses it rather than treating an unverified dump as compatible |
| MLflow tracking | No runtime dependency or configured tracking target | Not implemented; canonical JSON remains the source artifact and no MLflow or built-in LLM judge is invoked by Tier 1 |
| Proxy validation | Historical formal runs plus newly computed Tier 1 metrics | Not yet run; at least 3 comparable historical candidates are needed before claiming that Tier 1 preserves formal leaderboard order |

## Changelog

| Version | Created | Modified | Author | Notes |
| --- | --- | --- | --- | --- |
| 0.1.0 | 2026-12-18 | 2026-12-18 | OpenAI Codex | Initial pre-implementation asset resolution record |
| 0.2.0 | 2026-12-18 | 2026-12-19 | OpenAI Codex | Record implemented planner report template and lifecycle asset mapping |
| 0.3.0 | 2026-12-18 | 2026-12-19 | OpenAI Codex | Record Tier 1 promotion contract and explicit snapshot, MLflow, and proxy-validation boundaries |
