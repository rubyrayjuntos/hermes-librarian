# Gap ladder: where the LongMemEval-S gap comes from (design, fixed before any run)

Status: **run 2026-12-15** (Ray, $21.54 total). Results: [`2026-12-15-gap-ladder.json`](../../evals/longmemeval/500_run/artifacts/committed/2026-12-15-gap-ladder.json), summarized on [RESULTS.md](../../evals/longmemeval/RESULTS.md#where-the-gap-comes-from).

## Why

hermes-memory scores 0.662 on LongMemEval-S (Sprint 3 baseline, Sonnet 5 reader). Published systems report
0.71 to 0.94, mostly with a `gpt-4o` reader. A user choosing a memory system needs to know which part of that
gap comes from which architecture decision, and what each decision buys (cost, latency, locality). Today the
parts are estimates. The ladder measures them on the same 500 questions with the same judge.

## Rungs

Every rung answers all 500 questions and is judged by `openai/gpt-4o-2024-08-06` with LongMemEval's prompt.

| Rung | Context given to the reader | Reader | Changes one thing against |
|---|---|---|---|
| `no_memory` | question only | Sonnet 5 | (floor) |
| `main` | today's `main` prefetch block (recall-first, `span_window: match`, cap 1080) | Sonnet 5 | `no_memory`: the memory block |
| `cap_4000` | `main` with the injection cap at 4000 tokens (eval process only) | Sonnet 5 | `main`: the token budget |
| `oracle` | the question's gold sessions, full text (LongMemEval oracle prompt) | Sonnet 5 | `main`: retrieval, packing, rendering and budget together |
| `main_gpt4o` | the byte-identical blocks of `main` | `gpt-4o` | `main`: the reader |
| `oracle_gpt4o` | the byte-identical context of `oracle` | `gpt-4o` | `oracle`: the reader |

`main_gpt4o` is the row that is like for like with Zep (0.712) and Mastra (0.8005 / 0.8423).
The summary checks that the twin rungs saw the same context (`context_sha256` per question).

Experiment rung (not a ladder decision): `span_w400_f8` is `main` with 8 full spans at 400 characters (see
[span width](../../archive/superpowers/specs/2026-12-15-span-width-design.md)), reported as `span_w400_f8` − `main`. Hermes rungs `main`,
`main_gpt4o` and `span_w400_f8` must reproduce their free span-width traces byte for byte before any question is
sent, so the paid run answers exactly the blocks that were measured for free.

## Decomposition (paired deltas, 95% bootstrap interval, gained/lost counts)

- memory value = `main` − `no_memory`
- token budget = `cap_4000` − `main`
- retrieval and format headroom = `oracle` − `main`
- reader on hermes blocks = `main_gpt4o` − `main`
- reader on gold sessions = `oracle_gpt4o` − `oracle`

These are not additive: the budget delta sits inside the headroom delta, and reader effects can differ by
context. Each is reported on its own, never summed into a "total gap".

**Not a rung: LLM calls at ingest.** Building an LLM extractor is out of scope. That row stays an external
estimate, labelled as one: Mastra observational memory minus Mastra RAG top-20, same `gpt-4o` reader and judge,
0.8423 − 0.8005 = +0.0418. It is another system's number, not a hermes-memory measurement.

## Reading rules (fixed now)

- A delta whose 95% interval includes 0 is reported as "no measurable effect", not as a small gain or loss.
- The ladder does not change any default. A default change needs its own spec and its own rule.
- Every published number cites the committed summary JSON. Rungs not yet run show `not measured yet`.

## Budget and schedule (Ray, 2026-12-15: $14.92)

`run-schedule --confirm-spend` answers and judges each step in this order (priority), and stops cleanly before the
ladder's ledgers (answers and judging, all rungs) would pass $14.42 ($14.92 minus a $0.50 margin, so the key never
runs dry mid-call and records failed answers as wrong). Lower steps are cut first.

| Order | Rung | Questions | Question it answers |
|---|---|---|---|
| 1 | `main` | 500 | today's main accuracy (Sonnet 5) |
| 2 | `main_gpt4o` | 500 | like-for-like number next to Zep and Mastra |
| 3 | `span_w400_f8` | 500 | does 8 spans at 400 characters help (overrides span-width rule 3, Ray 2026-12-15) |
| 4 | `stack_w400_f8_qa` | 500 | does the built-but-off quantity aggregate help on top (identical blocks reuse rung 3's verdict) |
| 5 | `no_memory` | 500 | what memory is worth |
| 6 | `oracle` | 200 | retrieval and format headroom |
| 7 | `cap_4000` | 200 | the token-budget decision |
| 8 | `oracle_gpt4o` | 200 | reader effect on gold sessions |

The 200-question steps use a fixed, type-stratified, nested subset (`subset_ids`), and their deltas are paired on
the questions both rungs judged, so their intervals are wider (about ±5 points). The reranker is not in the
schedule: it has no served prefetch path yet, and its free check runs first.

## Output limit (found during the run, 2026-12-15)

About 1 in 10 Sonnet answers used all 500 output tokens (50 of 500 in `main`), a few with an empty reply; `gpt-4o`
peaked at 332. Sonnet 5 on OpenRouter reasons by default and the harness never sets `reasoning`, so thinking may
be spending the 500-token budget (unverified; `diagnose-output` reports billed tokens not in the reply). The same
limit applied to the Sprint 3 baseline (0.662). `main_uncut` and `span_w400_f8_uncut` keep every answer that
finished under the limit and re-answer only capped or empty ones at 4000 tokens on the identical block, so
`main_uncut` − `main` measures what the limit cost. Pass `--budget-usd` for steps run past the $14.92 schedule.

## Cost and safety

- `plan` is free and prints the estimated cost per rung. Earlier estimate: about $15 to $20 for all six rungs
  plus judging; the `oracle` rungs cost the most because gold sessions are long.
- `answer` and `judge` refuse without `--confirm-spend`; each rung has its own ledger (`ladder_<rung>`) and a
  `--max-usd` cap. A cap hit stops cleanly and a rerun resumes.
- Hermes rungs refuse a non-eval DSN before the provider starts. Provider init applies V26/V27, so restore the
  eval DB to V25 afterwards, as for every other runner.
- `summarize` writes aggregate numbers only (accuracy, counts, costs, latencies, hashes) and runs the
  aggregate-only guard before writing.

## Tests

`tests/test_lme_gap_ladder.py`: oracle prompt parity with `lme_generate.build_full_context_prompt`, each rung's
prompt, each rung differs from its partner in one field, spend refusal, `paired_delta` properties (hypothesis),
decomposition and `not measured yet` handling, aggregate-only summary.
