# LongMemEval-S results

This page is the one place for hermes-memory's LongMemEval-S scores. Every number on it cites a file in this repository. A number with no file is `not measured yet`.

## Judged runs

| Run | Accuracy | Answer model | Judge | Retrieval at the time | Injected tokens (mean, est.) | Source |
|---|---|---|---|---|---|---|
| Sprint 3 baseline, 2026-12-08 | **0.662 (331/500)** | `anthropic/claude-sonnet-5`, temperature 0 | `openai/gpt-4o-2024-08-06`, official LongMemEval prompt | `tiered_on`, vector, `vector_k` 12, cap 1080, `min_similarity` 0.58 floor, `span_window: head` | 828 | [`2026-12-08-sprint3-baseline-gpt4o.json`](500_run/artifacts/committed/2026-12-08-sprint3-baseline-gpt4o.json) |

The same answers judged by `openai/gpt-4o-mini` also give 331/500 ([`2026-12-08-sprint3-sweeps-mini-baseline.json`](500_run/artifacts/committed/2026-12-08-sprint3-sweeps-mini-baseline.json)). Extraction made 0 LLM calls at ingest (`model_calls_at_extraction`).

By question type, same file:

| Question type | n | Correct | Accuracy |
|---|---|---|---|
| single-session-user | 70 | 64 | 0.914 |
| knowledge-update | 78 | 64 | 0.821 |
| single-session-assistant | 56 | 38 | 0.679 |
| single-session-preference | 30 | 20 | 0.667 |
| multi-session | 133 | 73 | 0.549 |
| temporal-reasoning | 133 | 72 | 0.541 |

A 95% interval on 331/500 is about ±4 points, so a difference of 1 to 3 points between two runs is not a result by itself. A paired comparison on the same 500 questions is.

## What these numbers are not

- **They are not today's `main`.** Two defaults changed after this run: recall-first packing (no `min_similarity` drop in vector mode) and `span_window: match`. On retrieval alone, recall-first packing puts every gold session in the spans for 381/500 questions instead of 353 ([`2026-12-14-recall-first-packing-exit.json`](500_run/artifacts/committed/2026-12-14-recall-first-packing-exit.json)). Judged accuracy for current `main` is `not measured yet`.
- **They are not reader-matched with most published systems.** Most public LongMemEval-S figures use `gpt-4o` as the answer model. A `gpt-4o`-reader run of hermes-memory is `not measured yet`.
- **The baselines are partial.** `no_memory` (0.094, 500/500) and `full_context` (0.800, 35 of a fixed 50-question subset) come from the older v1.0.1 run in [500_run/README.md](500_run/README.md), not from this build. An oracle run (gold sessions only) is `not measured yet`.
- **Abstention accuracy** (the `_abs` questions) is not broken out in the aggregate file. It is computed in the per-question file below.

## Per-question files

`500_run/scripts/lme_publish_results.py` turns a judged run into one file under [`500_run/artifacts/committed/results/`](500_run/artifacts/committed/). Each row holds the question id and type, the verdict, retrieval recall, injected-token estimate, the injected block's SHA-256, latency, tokens and cost. Rows are built from an allow-list, so they hold no question, answer, model reply or turn text. The file also carries a run manifest (commit, dataset SHA-256, judge prompt SHA-256, models, retrieval config) and a summary recomputed from the rows, with a bootstrap 95% interval.

The per-question file for the Sprint 3 baseline is `not measured yet` in this repository: its judged and trace files live in the maintainer's local artifact tree. To produce it there:

```bash
cd docs/evals/longmemeval/500_run/scripts
python3 lme_publish_results.py export --namespace tiered_on \
    --run-id 2026-12-08-sprint3-baseline \
    --answer-model anthropic/claude-sonnet-5 --git-sha cbe48696784b205981214de429611df7d69f117b \
    --machine "Quadro T1000 4 GB"
python3 lme_publish_results.py check ../artifacts/committed/results/2026-12-08-sprint3-baseline.json \
    --against ../artifacts/committed/2026-12-08-sprint3-baseline-gpt4o.json --arm baseline
```

`check` exits 1 unless the rows reproduce the stored summary and the published aggregate (accuracy, every category's n and correct, gold-session coverage, recall, tokens, latency percentiles and answer cost). Anyone can run `check` and `summarize` on a committed file with no database and no API key. `tests/test_lme_publish_results.py` holds the property tests for the allow-list and the recomputation.

## Other systems

Published LongMemEval-S figures from other memory systems are mostly self-reported, with different answer models and sometimes different judges. They are not measured in this repository and are not placed in the table above. Examples, each with its own setup: Zep 71.2% with a `gpt-4o` reader and full context 60.2% on the same reader ([Zep paper](https://arxiv.org/abs/2501.13956)); Mastra's no-LLM-at-ingest RAG baseline (top-k 20) 80.05% with a `gpt-4o` reader ([Mastra](https://mastra.ai/research/observational-memory)). A fair comparison needs the `gpt-4o`-reader run above.
