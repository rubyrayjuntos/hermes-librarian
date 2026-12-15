# Gap ladder: where the LongMemEval-S gap comes from (design, fixed before any run)

Status: runner built (`docs/evals/longmemeval/500_run/scripts/lme_gap_ladder.py`), **not run**. No money spent.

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
[span width](2026-12-15-span-width-design.md)), reported as `span_w400_f8` − `main`. Hermes rungs `main`,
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
