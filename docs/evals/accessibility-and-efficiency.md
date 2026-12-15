# Accessibility and efficiency

**Status:** plan, 2026-12-04. Table filled on 2026-12-13 from existing artifacts; each number cites its file, and a metric with no file stays **not measured yet**.

Accuracy stays the record in [README.md](README.md). A memory that is accurate only on a large GPU, a hosted model, or a machine with a lot of RAM is not the product this plan measures. Modest-hardware performance is a release metric starting with this plan.

A release records the metrics below for the baseline and for each module it turns on. A missing run is written **not measured yet**. A release does not fill the gap with a guess. This plan does not replace the accuracy exits already in [ROADMAP.md](../../ROADMAP.md).

## Metrics

Recorded beside accuracy, for the same questions and the same database.

| Metric | What it answers | Status |
|---|---|---|
| LLM calls per 100 turns | How often a general-purpose LLM was invoked for memory work | Baseline: 0 model calls at extraction (`model_calls_at_extraction` 0) over 500 questions, [`2026-12-08-sprint3-baseline-gpt4o.json`](longmemeval/500_run/artifacts/committed/2026-12-08-sprint3-baseline-gpt4o.json). The Hermes chat model that writes the reply is outside the provider and is not counted. |
| Cost per correct answer | What a right answer cost, when the API returns a price | Baseline answer cost $2.307908 for 331 correct of 500, about $0.00697 per correct answer (derived: 2.307908 / 331), plus judge cost $0.3014125, [`2026-12-08-sprint3-baseline-gpt4o.json`](longmemeval/500_run/artifacts/committed/2026-12-08-sprint3-baseline-gpt4o.json) (`arms[baseline]`). |
| Peak RAM | Resident memory at the high-water mark | Retrieval, whole runner process (embedder, provider and 500 prefetches): 2,480,656 KiB default env and 2,480,760 KiB CPU-only, [`2026-12-13-sprint1-cpu-only-retrieval.json`](longmemeval/500_run/artifacts/committed/2026-12-13-sprint1-cpu-only-retrieval.json). Ingest, per shard process: 2,551,136,256 to 2,551,918,592 bytes ([RUNBOOK](longmemeval/500_run/RUNBOOK.md), clean V25 run). The 8–16 GB machine test is descoped (decision 35) and stays not run. |
| Peak VRAM | GPU memory at the high-water mark | Retrieval on the T1000, default env, 3 fresh runs: runner process peak 1100, 1100 and 1136 MiB; device total peak 1107, 1107 and 1143 MiB; idle 7 MiB. CPU-only (CUDA hidden): device 7 MiB, no compute process. [`2026-12-13-sprint1-retrieval-vram-rerun.json`](longmemeval/500_run/artifacts/committed/2026-12-13-sprint1-retrieval-vram-rerun.json). |
| CPU-only behavior | Whether the same answers return with no GPU | Retrieval with CUDA hidden: all 500 injected blocks byte-identical to the judged baseline, so accuracy 0.662 is derived, not judged; prefetch p50 0.0769 s, p95 0.0986 s, [`2026-12-13-sprint1-cpu-only-retrieval.json`](longmemeval/500_run/artifacts/committed/2026-12-13-sprint1-cpu-only-retrieval.json). Measured on v1.3.0; the later packer fix re-packs 5 over-cap blocks (495/500 stay byte-identical, see CHANGELOG [Unreleased]). |
| Offline functionality | Whether recall works with the network off, after models that are needed are already local | Retrieval works offline. With the embedding model already local, the flag-off prefetch over all 500 questions ran inside `unshare -rn` (no route outside, curl to the internet fails) in 2 runs: exit 0, 0 error lines, and 500/500 injected blocks byte-identical to the Sprint 3 reference in each, [`2026-12-13-sprint1-offline-egress.json`](longmemeval/500_run/artifacts/committed/2026-12-13-sprint1-offline-egress.json) (`runs.run1`, `runs.run2`). Retrieval only; ingest was not run offline. Measured on v1.3.0; the later packer fix re-packs 5 over-cap blocks (495/500 stay byte-identical, see CHANGELOG [Unreleased]). |
| Retrieval latency | Time to build the memory block | Baseline prefetch p50 0.0706 s, p95 0.1005 s, [`2026-12-08-sprint3-baseline-gpt4o.json`](longmemeval/500_run/artifacts/committed/2026-12-08-sprint3-baseline-gpt4o.json). Flag-off prefetch p50 0.0485 s, p95 0.0805 s default env, [`2026-12-13-sprint1-cpu-only-retrieval.json`](longmemeval/500_run/artifacts/committed/2026-12-13-sprint1-cpu-only-retrieval.json). |
| Ingestion throughput | Time to store a known body of turns | Clean V25 full C3 ingest: `real=7402.552` s (about 2 h 3 m) for 500 questions, 121.6 to 122.6 ms per landed turn per shard ([RUNBOOK](longmemeval/500_run/RUNBOOK.md#clean-v25-full-c3-run-2026-12-05-ingest-baseline); also ROADMAP, Sprint 1 work order). |
| Bytes or data sent off the machine | What left, and how much | Retrieval: 0 bytes. Both offline runs of the flag-off prefetch over 500 questions finished with 0 non-loopback bytes received or transmitted in `/proc/net/dev` of the namespace, which had only `lo`, [`2026-12-13-sprint1-offline-egress.json`](longmemeval/500_run/artifacts/committed/2026-12-13-sprint1-offline-egress.json) (`bytes_sent_off_machine`). Covers retrieval only, not the chat model's answer call, the judge call, or ingest; those are not measured yet. |
| Per-module accuracy gain | Accuracy with that module on, minus the baseline | Typed quantities (`quantity_aggregate` on, default routes plus latest): 335/500 flag on against 331/500 flag off, +4; by type no drops, [`2026-12-13-sprint4c-latest-rejudge.json`](longmemeval/500_run/artifacts/committed/2026-12-13-sprint4c-latest-rejudge.json) (`all_500_total`). Baseline 0.662 (331/500), [`2026-12-08-sprint3-baseline-gpt4o.json`](longmemeval/500_run/artifacts/committed/2026-12-08-sprint3-baseline-gpt4o.json). |

Latency and throughput figures already cited from a file in [README.md](README.md) stay there. They are not copied here, and they are not a substitute for the rows above.

## Baseline: zero extra LLM calls

The baseline configuration is the one a release measures first. Its rule is that the memory provider adds no general-purpose LLM call.

Matching the v1.0.1 defaults in `src/hermes_librarian/config.py`:

- `retrieval_mode: vector`
- `extract_mode: rules_only`
- `HYBRID_AGE_EMBED_URL` unset, so embeddings stay in-process
- `HYBRID_AGE_EXTRACT_URL` and `HYBRID_AGE_EXTRACT_MODEL` unset
- every optional module off

Embeddings and deterministic rules are not a general-purpose LLM. The Hermes chat model that writes the reply is outside the provider. It is not counted as an extra memory call. The baseline records 0 model calls at extraction (`model_calls_at_extraction` 0) over 500 questions, [`2026-12-08-sprint3-baseline-gpt4o.json`](longmemeval/500_run/artifacts/committed/2026-12-08-sprint3-baseline-gpt4o.json) (see the table above). The name of the configuration is the rule. It is not a measured call count.

## One module at a time

After the baseline file exists, enable one optional module, leave the others off, and record the same metrics. The gain is that run minus the baseline. Do not enable two new modules in one arm.

The modules to isolate are the optional ones on the roadmap, in the order they become flag-off code: typed quantities, the lexical arm, question-type routing, adaptive k, cached query-time extraction, docs-as-memory, and each small model in its own patch. Each of those is planned. None has an accessibility file yet.

## Reference hardware

Three machines. A report names which one ran. A machine that did not run stays **not measured yet**.

| Machine | Role |
|---|---|
| Ray's Quadro T1000, 4 GB GPU | The GPU target already named in the Phase 2 notes. Retrieval latency on it is recorded: baseline prefetch p50 0.0706 s, p95 0.1005 s, [`2026-12-08-sprint3-baseline-gpt4o.json`](longmemeval/500_run/artifacts/committed/2026-12-08-sprint3-baseline-gpt4o.json); flag-off prefetch p50 0.0485 s, p95 0.0805 s default env, [`2026-12-13-sprint1-cpu-only-retrieval.json`](longmemeval/500_run/artifacts/committed/2026-12-13-sprint1-cpu-only-retrieval.json). Peak VRAM for retrieval is recorded: runner process peak 1100, 1100 and 1136 MiB over 3 fresh runs, [`2026-12-13-sprint1-retrieval-vram-rerun.json`](longmemeval/500_run/artifacts/committed/2026-12-13-sprint1-retrieval-vram-rerun.json). |
| A CPU-only machine | No GPU. The exact model is not named in this plan. |
| A machine with 8–16 GB of RAM | The modest-RAM target. The exact model is not named in this plan. Descoped from the Sprint 1 exit by Ray (decision 35, Dec 13, 2026); stays not run. |

Peak RAM on the 8–16 GB machine, peak VRAM on the T1000, and a CPU-only pass are all part of the release note once a module is a candidate to turn on. Until a log is in the repo, the release says **not measured yet**.
