# LongMemEval-S results

This page is the one place for hermes-memory's LongMemEval-S scores. Every number on it cites a file in this repository. A number with no file is `not measured yet`.

## Judged runs

| Run | Accuracy | Answer model | Judge | Retrieval at the time | Injected tokens (mean, est.) | Source |
|---|---|---|---|---|---|---|
| Sprint 3 baseline, 2026-12-08 | **0.662 (331/500)** | `anthropic/claude-sonnet-5`, temperature 0 | `openai/gpt-4o-2024-08-06`, official LongMemEval prompt | `tiered_on`, vector, `vector_k` 12, cap 1080, `min_similarity` 0.58 floor, `span_window: head` | 828 | [`2026-12-08-sprint3-baseline-gpt4o.json`](500_run/artifacts/committed/2026-12-08-sprint3-baseline-gpt4o.json) |

The same answers judged by `openai/gpt-4o-mini` also give 331/500 ([`2026-12-08-sprint3-sweeps-mini-baseline.json`](500_run/artifacts/committed/2026-12-08-sprint3-sweeps-mini-baseline.json)). Extraction made 0 LLM calls at ingest (`model_calls_at_extraction`).

Abstention questions (the 30 `_abs` ids, counted inside their types below): 30/30 correct ([per-question file](500_run/artifacts/committed/results/2026-12-08-sprint3-baseline.json), `summary.abstention`).

By question type, same aggregate file:

| Question type | n | Correct | Accuracy |
|---|---|---|---|
| single-session-user | 70 | 64 | 0.914 |
| knowledge-update | 78 | 64 | 0.821 |
| single-session-assistant | 56 | 38 | 0.679 |
| single-session-preference | 30 | 20 | 0.667 |
| multi-session | 133 | 73 | 0.549 |
| temporal-reasoning | 133 | 72 | 0.541 |

The bootstrap 95% interval on 331/500 is 0.620 to 0.706, about ±4 points ([per-question file](500_run/artifacts/committed/results/2026-12-08-sprint3-baseline.json), `summary.accuracy_ci95_bootstrap`), so a difference of 1 to 3 points between two runs is not a result by itself. A paired comparison on the same 500 questions is.

## What these numbers are not

- **They are not today's `main`.** Two defaults changed after this run: recall-first packing (no `min_similarity` drop in vector mode) and `span_window: match`. On retrieval alone, recall-first packing puts every gold session in the spans for 381/500 questions instead of 353 ([`2026-12-14-recall-first-packing-exit.json`](500_run/artifacts/committed/2026-12-14-recall-first-packing-exit.json)). Judged accuracy for current `main` is `not measured yet`.
- **They are not reader-matched with most published systems.** Most public LongMemEval-S figures use `gpt-4o` as the answer model. A `gpt-4o`-reader run of hermes-memory is `not measured yet`.
- **The baselines are partial.** `no_memory` (0.094, 500/500) and `full_context` (0.800, 35 of a fixed 50-question subset) come from the older v1.0.1 run in [500_run/README.md](500_run/README.md), not from this build. An oracle run (gold sessions only) is `not measured yet`.

## Per-question files

`500_run/scripts/lme_publish_results.py` turns a judged run into one file under [`500_run/artifacts/committed/results/`](500_run/artifacts/committed/results/). Each row holds the question id and type, the verdict, retrieval recall, injected-token estimate, the injected block's SHA-256, latency, tokens and cost. Rows are built from an allow-list, so they hold no question, answer, model reply or turn text. The file also carries a run manifest (commit, dataset SHA-256, judge prompt SHA-256, models, retrieval config), held to known keys and short one-line values, and a summary recomputed from the rows, with a bootstrap 95% interval.

| Run | Per-question file | Rows | Recomputed |
|---|---|---|---|
| Sprint 3 baseline | [`results/2026-12-08-sprint3-baseline.json`](500_run/artifacts/committed/results/2026-12-08-sprint3-baseline.json) | 500 | 331/500, matches every total in the aggregate file |

To check it, with no database and no API key:

```bash
cd docs/evals/longmemeval/500_run/scripts
python3 lme_publish_results.py check ../artifacts/committed/results/2026-12-08-sprint3-baseline.json \
    --against ../artifacts/committed/2026-12-08-sprint3-baseline-gpt4o.json --arm baseline
```

To rebuild it from the maintainer's local, gitignored judged and trace files (they live under `artifacts/baseline-v25/`, so point `LME_ARTIFACT_DIR` there and write the result into the committed tree):

```bash
cd docs/evals/longmemeval/500_run/scripts
LME_ARTIFACT_DIR=../artifacts/baseline-v25 python3 lme_publish_results.py export --namespace tiered_on \
    --run-id 2026-12-08-sprint3-baseline \
    --answer-model anthropic/claude-sonnet-5 --git-sha cbe48696784b205981214de429611df7d69f117b \
    --machine "Quadro T1000 4 GB" --out-dir ../artifacts/committed/results
```

`check` exits 1 unless the file holds all 500 questions (`--expect-questions` changes that), no question id repeats, every row and the manifest pass the allow-lists, and the rows reproduce the stored summary and, with `--against`, the published aggregate (accuracy, every category's n and correct, gold-session coverage, recall, tokens, latency percentiles and answer cost). Anyone can run `check` and `summarize` on a committed file with no database and no API key. `tests/test_lme_publish_results.py` holds the property tests for the allow-list and the recomputation.

## Accuracy and efficiency next to other systems

hermes-memory is built to be the local, auditable and cheap option, not the accuracy leader. This table puts accuracy next to what each answer costs to produce. Every competitor figure is taken from the linked page; a cell the source does not give is `not published`. "Self-reported" means the vendor ran its own system and no run files are public.

| System | LongMemEval-S accuracy | Answer model | Judge | LLM calls at ingest | Tokens given to the reader per question | Latency per question | Answer cost per question | Where it runs | Result status |
|---|---|---|---|---|---|---|---|---|---|
| **hermes-memory, Sprint 3 baseline** ([file](500_run/artifacts/committed/2026-12-08-sprint3-baseline-gpt4o.json)) | 0.662 | `claude-sonnet-5` | `gpt-4o-2024-08-06` | 0 | 828 (mean, estimate) | 0.071 s p50, 0.101 s p95 (retrieval only) | $0.0046 (answer model; $2.31 / 500) | Local: Postgres + in-process embeddings, CPU-only works | Measured here; [per-question file](500_run/artifacts/committed/results/2026-12-08-sprint3-baseline.json) |
| Zep ([paper](https://arxiv.org/abs/2501.13956)) | 71.2% | `gpt-4o` | `gpt-4o` | Yes (graph extraction) | 1.6k (mean) | 2.58 s (end to end, incl. answer) | not published | Hosted service | Self-reported |
| Full context, same paper ([paper](https://arxiv.org/abs/2501.13956)) | 60.2% | `gpt-4o` | `gpt-4o` | 0 | ~115k | 28.9 s (end to end) | not published | n/a | Self-reported |
| Mastra RAG, top-k 20 ([Mastra](https://mastra.ai/research/observational-memory)) | 80.05% | `gpt-4o` | `gpt-4o` | 0 | 20 retrieved chunks (tokens not published) | not published | not published | Open-source framework | Self-reported |
| Mastra observational memory ([Mastra](https://mastra.ai/research/observational-memory)) | 84.23% | `gpt-4o` | `gpt-4o` | Yes (`gemini-2.5-flash` observer) | not published | not published | not published | Open-source framework, hosted LLM observer | Self-reported |
| Mem0, April 2026 algorithm ([Mem0](https://mem0.ai/blog/mem0-the-token-efficient-memory-algorithm)) | 94.4% | not published | not published | Yes | 6,787 (mean) | not published | not published | Managed platform (score uses features not in the open-source SDK) | Self-reported |
| Supermemory, Nov 2026 ([Supermemory](https://supermemory.ai/research/runs/longmemeval.md)) | 94.0% | `claude-sonnet-5.5` | `gpt-4o-2024-08-06` | Yes | not published | not published | not published | Hosted service | Self-reported |

How to read it:

- Only the `gpt-4o`-reader rows are like for like with each other. hermes-memory's row uses a different reader, so its gap to Zep and Mastra is not yet measured on equal terms. A `gpt-4o`-reader run of hermes-memory is `not measured yet`.
- Latency columns measure different things: hermes-memory reports the retrieval call alone; Zep and full context report the whole question including the answer.
- hermes-memory's misses are mostly retrieval, not the reader: 139 of 169 wrong answers have a gold session or gold turn missing from the block ([failure analysis](500_run/artifacts/committed/2026-12-14-sprint8-failure-analysis.json)).

## Where the gap comes from

The gap ladder (`500_run/scripts/lme_gap_ladder.py`, design in [2026-12-15 gap ladder](../../superpowers/specs/2026-12-15-gap-ladder-design.md)) measures one architecture decision per row, paired on the same 500 questions and the same `gpt-4o-2024-08-06` judge. The rows were fixed before any run. Rows are not additive, so there is no "total" line.

| Decision | Measured as | Delta (95% CI) | Status |
|---|---|---|---|
| Memory at all | `main` − `no_memory` | `not measured yet` | ladder |
| ~1k-token injection cap (1080) vs 4000 | `cap_4000` − `main` | `not measured yet` | ladder |
| Retrieval, packing and rendering vs the gold sessions | `oracle` − `main` | `not measured yet` | ladder |
| Sonnet 5 vs `gpt-4o` reader on hermes blocks | `main_gpt4o` − `main` | `not measured yet` | ladder |
| Sonnet 5 vs `gpt-4o` reader on gold sessions | `oracle_gpt4o` − `oracle` | `not measured yet` | ladder |
| No LLM calls at ingest | Mastra observational memory − Mastra RAG top-20, both `gpt-4o` | +0.042 | **External estimate**, another system's self-reported figures ([Mastra](https://mastra.ai/research/observational-memory)); not measured on hermes-memory |

`main_gpt4o` alone is the like-for-like hermes-memory number next to Zep and Mastra in the table above. Until it exists, that comparison stays `not measured yet`.
