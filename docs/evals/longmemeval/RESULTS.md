# LongMemEval-S results

The Hermes Librarian (package and provider `hermes-librarian`; the GitHub repository is still `hermes-memory`) is an unofficial community memory-provider plugin for [Hermes Agent](https://github.com/nousresearch/hermes-agent). It supplements Hermes's built-in memory and is not part of Hermes. The scores below are for this plugin only.

This page is the one place for The Hermes Librarian's LongMemEval-S scores. Every number on it cites a file in this repository. A number with no file is `not measured yet`.

## Judged runs

| Run | Accuracy | Answer model | Judge | Retrieval at the time | Injected tokens (mean, est.) | Source |
|---|---|---|---|---|---|---|
| **Gap ladder, today's default (8 spans × 400 chars), Sonnet, 2026-12-15** | **0.806 (403/500)** without the 500-token answer limit; 0.782 (391/500) with it | `anthropic/claude-sonnet-5`, temperature 0 | `openai/gpt-4o-2024-08-06`, official prompt | recall-first, `span_window: match`, `full_span_cap` 8, `span_chars` 400, cap 1080 | 985 | [`2026-12-15-gap-ladder.json`](500_run/artifacts/committed/2026-12-15-gap-ladder.json), rungs `span_w400_f8_uncut`, `span_w400_f8` |
| **Gap ladder, today's default, `gpt-4o` reader, 2026-12-15** | **0.738 (369/500)** | `openai/gpt-4o-2024-08-06` | same | same | 985 | same file, rung `span_w400_f8_gpt4o` |
| Gap ladder, previous default (4 spans × 600 chars), Sonnet, 2026-12-15 | 0.730 (365/500) without the limit; 0.716 (358/500) with it | `anthropic/claude-sonnet-5` | same | recall-first, `span_window: match`, `full_span_cap` 4, 600 chars, cap 1080 | 967 | same file, rungs `main_uncut`, `main` |
| Gap ladder, previous default, `gpt-4o` reader, 2026-12-15 | 0.690 (345/500) | `openai/gpt-4o-2024-08-06` | same | same | 967 | same file, rung `main_gpt4o` |
| Sprint 3 baseline, 2026-12-08 | 0.662 (331/500) | `anthropic/claude-sonnet-5`, temperature 0 | `openai/gpt-4o-2024-08-06`, official LongMemEval prompt | `tiered_on`, vector, `vector_k` 12, cap 1080, `min_similarity` 0.58 floor, `span_window: head` | 828 | [`2026-12-08-sprint3-baseline-gpt4o.json`](500_run/artifacts/committed/2026-12-08-sprint3-baseline-gpt4o.json) |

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

- **The Sprint 3 row is not today's build.** Recall-first packing, `span_window: match` and 8 spans × 400 characters all came after it. The gap-ladder rows are today's build: the shipped defaults render all 500 judged blocks byte for byte (`verification.shipped_default_vs_judged_w400_f8` in [`2026-12-15-gap-ladder.json`](500_run/artifacts/committed/2026-12-15-gap-ladder.json)).
- **The 500-token answer limit is a harness setting, not part of The Hermes Librarian.** Sonnet 5 on OpenRouter thinks by default, and the harness capped answers at 500 output tokens, thinking included: 49 of 500 answers on the previous default and 65 on today's hit the limit, a median of about 400 billed tokens never reached the reply (`rungs.*.output_limit`). Re-answering only those at 4000 tokens added +0.014 and +0.024 (paired, intervals above zero). The rows show both; the uncapped figure is the fair one. `gpt-4o` never came near the limit (longest answer 332 tokens).
- **Some baselines use a 200-question subset.** `oracle`, `oracle_gpt4o` and `cap_4000` ran on a fixed, type-stratified 200-question subset to save money; their comparisons are paired on those 200, so their intervals are wider. `no_memory` is all 500 (0.098).

## Per-question files

`500_run/scripts/lme_publish_results.py` turns a judged run into one file under [`500_run/artifacts/committed/results/`](500_run/artifacts/committed/results/). Each row holds the question id and type, the verdict, retrieval recall, injected-token estimate, the injected block's SHA-256, latency, tokens and cost. Rows are built from an allow-list, so they hold no question, answer, model reply or turn text. The file also carries a run manifest (commit, dataset SHA-256, judge prompt SHA-256, models, retrieval config), held to known keys and short one-line values, and a summary recomputed from the rows, with a bootstrap 95% interval.

| Run | Per-question file | Rows | Recomputed |
|---|---|---|---|
| Sprint 3 baseline | [`results/2026-12-08-sprint3-baseline.json`](500_run/artifacts/committed/results/2026-12-08-sprint3-baseline.json) | 500 | 331/500, matches every total in the aggregate file |
| Default rung `span_w400_f8_uncut` (`claude-sonnet-5` reader, PR #195) | [`results/2026-12-15-gap-ladder-span_w400_f8_uncut.json`](500_run/artifacts/committed/results/2026-12-15-gap-ladder-span_w400_f8_uncut.json) | 500 | 403/500 |
| Default rung `span_w400_f8_gpt4o` (`gpt-4o` reader, PR #195) | [`results/2026-12-15-gap-ladder-span_w400_f8_gpt4o.json`](500_run/artifacts/committed/results/2026-12-15-gap-ladder-span_w400_f8_gpt4o.json) | 500 | 369/500 |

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

The Hermes Librarian is built to be the local, auditable and cheap option, not the accuracy leader. This table puts accuracy next to what each answer costs to produce. The other rows are memory systems measured on the same benchmark, listed as accuracy reference points; the table does not say whether any of them works with Hermes Agent. Every competitor figure is taken from the linked page; a cell the source does not give is `not published`. "Self-reported" means the vendor ran its own system and no run files are public.

| System | LongMemEval-S accuracy | Answer model | Judge | LLM calls at ingest | Tokens given to the reader per question | Latency per question | Answer cost per question | Where it runs | Result status |
|---|---|---|---|---|---|---|---|---|---|
| **The Hermes Librarian, today's default** ([file](500_run/artifacts/committed/2026-12-15-gap-ladder.json), rung `span_w400_f8_gpt4o`) | 0.738 | `gpt-4o-2024-08-06` | `gpt-4o-2024-08-06` | 0 | 985 (mean) | 0.069 s p50, 0.090 s p95 (retrieval only) | $0.0031 ($1.55 / 500) | Local: Postgres + in-process embeddings, CPU-only works | Measured here |
| **The Hermes Librarian, today's default** ([file](500_run/artifacts/committed/2026-12-15-gap-ladder.json), rung `span_w400_f8_uncut`) | 0.806 | `claude-sonnet-5` | `gpt-4o-2024-08-06` | 0 | 985 (mean) | 0.074 s p50, 0.097 s p95 (retrieval only) | about $0.005 (capped run: $2.55 / 500) | same | Measured here |
| The Hermes Librarian, Sprint 3 baseline ([file](500_run/artifacts/committed/2026-12-08-sprint3-baseline-gpt4o.json)) | 0.662 | `claude-sonnet-5` | `gpt-4o-2024-08-06` | 0 | 828 (mean, estimate) | 0.071 s p50, 0.101 s p95 (retrieval only) | $0.0046 (answer model; $2.31 / 500) | same | Measured here; [per-question file](500_run/artifacts/committed/results/2026-12-08-sprint3-baseline.json) |
| Zep ([paper](https://arxiv.org/abs/2501.13956)) | 71.2% | `gpt-4o` | `gpt-4o` | Yes (graph extraction) | 1.6k (mean) | 2.58 s (end to end, incl. answer) | not published | Hosted service | Self-reported |
| Full context, same paper ([paper](https://arxiv.org/abs/2501.13956)) | 60.2% | `gpt-4o` | `gpt-4o` | 0 | ~115k | 28.9 s (end to end) | not published | n/a | Self-reported |
| Mastra RAG, top-k 20 ([Mastra](https://mastra.ai/research/observational-memory)) | 80.05% | `gpt-4o` | `gpt-4o` | 0 | 20 retrieved chunks (tokens not published) | not published | not published | Open-source framework | Self-reported |
| Mastra observational memory ([Mastra](https://mastra.ai/research/observational-memory)) | 84.23% | `gpt-4o` | `gpt-4o` | Yes (`gemini-2.5-flash` observer) | not published | not published | not published | Open-source framework, hosted LLM observer | Self-reported |
| Mem0, April 2026 algorithm ([Mem0](https://mem0.ai/blog/mem0-the-token-efficient-memory-algorithm)) | 94.4% | not published | not published | Yes | 6,787 (mean) | not published | not published | Managed platform (score uses features not in the open-source SDK) | Self-reported |
| Supermemory, Nov 2026 ([Supermemory](https://supermemory.ai/research/runs/longmemeval.md)) | 94.0% | `claude-sonnet-5.5` | `gpt-4o-2024-08-06` | Yes | not published | not published | not published | Hosted service | Self-reported |

How to read it:

- Only the `gpt-4o`-reader rows are like for like with each other. With `gpt-4o`, The Hermes Librarian scores 0.738 next to Zep's self-reported 71.2% and Mastra RAG's 80.05%. A single 500-question run carries about ±4 points, and the competitor figures are their own runs, so read 0.738 as close to Zep's self-reported 71.2%, not ahead of it, and not as close to Mastra RAG.
- The reader matters about as much as the memory on this benchmark: on the same blocks, `gpt-4o` scores 0.068 below uncapped Sonnet 5, and on the gold sessions themselves 0.120 below Sonnet (see the next section). Compare systems only at the same reader.
- Latency columns measure different things: The Hermes Librarian reports the retrieval call alone; Zep and full context report the whole question including the answer.
- The Hermes Librarian's misses are mostly retrieval, not the reader: 139 of 169 wrong answers have a gold session or gold turn missing from the block ([failure analysis](500_run/artifacts/committed/2026-12-14-sprint8-failure-analysis.json)).

## Where the gap comes from

The gap ladder (`500_run/scripts/lme_gap_ladder.py`, design in [2026-12-15 gap ladder](../../superpowers/specs/2026-12-15-gap-ladder-design.md)) changes one thing per rung and compares rungs paired on the same questions, judged by `openai/gpt-4o-2024-08-06` with the official prompt. The rungs were fixed before any run. Differences are not additive, so there is no "total" line. All of it cost $21.54 of OpenRouter credit (`spend` in the file).

What it says, each line from the paired table below:

- **Memory is worth about 62 points** over no memory (+0.618, 311 gained, 2 lost).
- **Today's default (8 spans × 400) beats the previous one (4 × 600)** by +0.066 with the answer limit and +0.076 without it; multi-session and temporal-reasoning gain most. With the limit no question type goes down; without it single-session-assistant goes from 47 to 45 of 56 (2 net), every other type is level or up. It became the default on this evidence (Ray, 2026-12-15). With a `gpt-4o` reader the same change gains +0.048 (0.690 → 0.738, from the rung table).
- **Retrieval still leaves room.** Sonnet with only the gold sessions scores +0.200 over the previous default on the same 200 questions; a 4000-token budget recovers +0.050 of that. Today's default already gains more than the 4000-token budget did, inside 1080 tokens.
- **The reader is a big factor.** `gpt-4o` scores 0.120 below Sonnet on the gold sessions themselves (preference: 3 of 12 vs 11 of 12), so a `gpt-4o` system's score is bounded near 0.80 here even with perfect retrieval.
- **The quantity aggregate (roadmap item 5) adds nothing measurable** on top of today's default (+0.002, interval spans 0); it stays off.
- **Abstention:** today's default answers 28 of the 30 abstention questions correctly with Sonnet (30 of 30 before).

Source: [`2026-12-15-gap-ladder.json`](500_run/artifacts/committed/2026-12-15-gap-ladder.json) (commit `4685d39`, judge `openai/gpt-4o-2024-08-06`). Columns are correct/total per question type: KU knowledge-update, MS multi-session, SSA single-session-assistant, SSP single-session-preference, SSU single-session-user, TR temporal-reasoning.

| Rung | Reader | Questions | Overall | KU | MS | SSA | SSP | SSU | TR | Context tokens (mean) | Answer cost | Judge cost | Capped or empty answers | Reused verdicts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| `no_memory` | `anthropic/claude-sonnet-5` | 500 | 49/500 = 0.098 | 6/78 | 12/133 | 16/56 | 2/30 | 7/70 | 6/133 | 0.0 | $1.13 | $0.38 | 23 | 0 |
| `main` | `anthropic/claude-sonnet-5` | 500 | 358/500 = 0.716 | 64/78 | 81/133 | 45/56 | 20/30 | 66/70 | 82/133 | 966.6 | $2.43 | $0.30 | 49 | 0 |
| `cap_4000` | `anthropic/claude-sonnet-5` | 200 | 153/200 = 0.765 | 28/31 | 36/53 | 18/23 | 8/12 | 28/28 | 35/53 | 2757.4 | $1.99 | $0.12 | 20 | 0 |
| `oracle` | `anthropic/claude-sonnet-5` | 200 | 183/200 = 0.915 | 31/31 | 44/53 | 23/23 | 11/12 | 28/28 | 46/53 | 5866.2 | $4.21 | $0.12 | 28 | 0 |
| `main_gpt4o` | `openai/gpt-4o-2024-08-06` | 500 | 345/500 = 0.690 | 62/78 | 77/133 | 46/56 | 15/30 | 68/70 | 77/133 | 966.6 | $1.52 | $0.25 | 0 | 0 |
| `oracle_gpt4o` | `openai/gpt-4o-2024-08-06` | 200 | 159/200 = 0.795 | 29/31 | 36/53 | 23/23 | 3/12 | 28/28 | 40/53 | 5866.2 | $3.05 | $0.11 | 0 | 0 |
| `span_w400_f8` | `anthropic/claude-sonnet-5` | 500 | 391/500 = 0.782 | 74/78 | 91/133 | 45/56 | 22/30 | 68/70 | 91/133 | 984.8 | $2.55 | $0.30 | 65 | 0 |
| `span_w400_f8_gpt4o` | `openai/gpt-4o-2024-08-06` | 500 | 369/500 = 0.738 | 67/78 | 89/133 | 44/56 | 16/30 | 68/70 | 85/133 | 984.8 | $1.55 | $0.25 | 0 | 0 |
| `stack_w400_f8_qa` | `anthropic/claude-sonnet-5` | 500 | 392/500 = 0.784 | 74/78 | 91/133 | 45/56 | 22/30 | 68/70 | 92/133 | 984.6 | $0.06 | $0.01 | 64 | 484 |
| `main_uncut` | `anthropic/claude-sonnet-5` | 500 | 365/500 = 0.730 | 65/78 | 82/133 | 47/56 | 23/30 | 66/70 | 82/133 | 966.6 | $0.45 | $0.05 | 0 | 451 |
| `span_w400_f8_uncut` | `anthropic/claude-sonnet-5` | 500 | 403/500 = 0.806 | 74/78 | 97/133 | 45/56 | 24/30 | 68/70 | 95/133 | 984.8 | $0.63 | $0.07 | 0 | 435 |

Paired differences (rung minus the other, on the questions both judged; 95% bootstrap interval):

| Decision | Rung − other | Questions | Delta | 95% CI | Gained | Lost | Per type (gained/lost) |
|---|---|---|---|---|---|---|---|
| memory_value | `main` − `no_memory` | 500 | +0.618 | [+0.576, +0.660] | 311 | 2 | KU +58/−0, MS +69/−0, SSA +31/−2, SSP +18/−0, SSU +59/−0, TR +76/−0 |
| token_budget | `cap_4000` − `main` | 200 | +0.050 | [+0.010, +0.095] | 15 | 5 | KU +3/−0, MS +4/−2, SSA +0/−0, SSP +0/−2, SSU +1/−0, TR +7/−1 |
| retrieval_and_format_headroom | `oracle` − `main` | 200 | +0.200 | [+0.140, +0.260] | 43 | 3 | KU +6/−0, MS +12/−2, SSA +5/−0, SSP +2/−1, SSU +1/−0, TR +17/−0 |
| reader_on_hermes_blocks | `main_gpt4o` − `main` | 500 | -0.026 | [-0.052, -0.002] | 13 | 26 | KU +1/−3, MS +2/−6, SSA +2/−1, SSP +1/−6, SSU +2/−0, TR +5/−10 |
| reader_on_oracle | `oracle_gpt4o` − `oracle` | 200 | -0.120 | [-0.170, -0.070] | 4 | 28 | KU +0/−2, MS +2/−10, SSA +0/−0, SSP +0/−8, SSU +0/−0, TR +2/−8 |
| span_w400_f8_vs_main | `span_w400_f8` − `main` | 500 | +0.066 | [+0.036, +0.094] | 46 | 13 | KU +10/−0, MS +16/−6, SSA +3/−3, SSP +3/−1, SSU +2/−0, TR +12/−3 |
| reader_on_w400_f8_blocks | `span_w400_f8_gpt4o` − `span_w400_f8` | 500 | -0.044 | [-0.074, -0.014] | 18 | 40 | KU +1/−8, MS +7/−9, SSA +1/−2, SSP +1/−7, SSU +1/−1, TR +7/−13 |
| quantity_aggregate_on_w400_f8 | `stack_w400_f8_qa` − `span_w400_f8` | 500 | +0.002 | [-0.004, +0.010] | 2 | 1 | KU +0/−0, MS +0/−0, SSA +0/−0, SSP +0/−0, SSU +0/−0, TR +2/−1 |
| output_limit_on_main | `main_uncut` − `main` | 500 | +0.014 | [+0.002, +0.026] | 8 | 1 | KU +1/−0, MS +1/−0, SSA +2/−0, SSP +3/−0, SSU +0/−0, TR +1/−1 |
| span_w400_f8_vs_main_uncut | `span_w400_f8_uncut` − `main_uncut` | 500 | +0.076 | [+0.048, +0.106] | 48 | 10 | KU +9/−0, MS +20/−5, SSA +2/−4, SSP +1/−0, SSU +2/−0, TR +14/−1 |
| output_limit_on_w400_f8 | `span_w400_f8_uncut` − `span_w400_f8` | 500 | +0.024 | [+0.010, +0.040] | 14 | 2 | KU +0/−0, MS +7/−1, SSA +1/−1, SSP +2/−0, SSU +0/−0, TR +4/−0 |
| reader_on_w400_f8_blocks_uncut | `span_w400_f8_gpt4o` − `span_w400_f8_uncut` | 500 | -0.068 | [-0.100, -0.038] | 13 | 47 | KU +1/−8, MS +4/−12, SSA +0/−1, SSP +1/−9, SSU +1/−1, TR +6/−16 |

Verification:
- `main`: 500 of 500 injected blocks byte-identical to `span_width_base.jsonl`.
- `main_gpt4o`: 500 of 500 injected blocks byte-identical to `span_width_base.jsonl`.
- `span_w400_f8`: 500 of 500 injected blocks byte-identical to `span_width_w400_f8.jsonl`.
- `span_w400_f8_gpt4o`: 500 of 500 injected blocks byte-identical to `span_width_w400_f8.jsonl`.
- Shipped defaults (`default-check`): 500 of 500 blocks byte-identical to the judged 8 × 400 arm.
- Spend recorded by the ladder ledgers: $21.54 (6454 billed calls).

One row is not measured on The Hermes Librarian: **LLM calls at ingest.** The Hermes Librarian makes none. The only estimate of what they buy is another system's self-reported pair, Mastra observational memory minus Mastra RAG top-20, both `gpt-4o`: +0.042 ([Mastra](https://mastra.ai/research/observational-memory)). It is an external estimate, not a The Hermes Librarian measurement.
